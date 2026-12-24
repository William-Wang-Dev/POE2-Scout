"""Scout link/profile scorer for Test B (reuses scout.pack, scout.facts, scout.support).

Computes a link score for (main_skill, piece) purely from game entity text,
typed facts, named references, and combat profiles — never from ladder usage
or ablation data, and without artificial kind bonuses.
"""

from __future__ import annotations

import math
from collections import Counter, defaultdict
from typing import Any, Mapping, Sequence

from scout.facts import (
    EntityProfile,
    Fact,
    extract_facts,
    extract_profile,
    is_combat_charge,
)
from scout.pack import (
    _CASTER_WEAPON_SLOTS,
    _DELIVERY_EXPANSIONS,
    _ELEM_EXPANSIONS,
    _MARTIAL_WEAPON_SLOTS,
    _WEAPON_EXPANSIONS,
    _build_named_reference_index,
    _entity_bm25_tokens,
    _merge_profiles,
    _resolve_seed,
    _resource_variants,
)
from scout.support import (
    normalize_entity_uid,
    support_fits_skill,
    weapon_fits_seed,
)

_PRODUCER_OPS = frozenset({"produce", "inflict", "share", "gain_from_player"})
_PAYOFF_OPS = frozenset({"consume", "payoff_after", "scale_per", "require", "raise_max"})
_STRONG_PAYOFF_OPS = frozenset({"consume", "payoff_after", "scale_per"})


class LinkScorer:
    """Precomputed entity graph + BM25 + profile scorer for (main_skill, piece)."""

    def __init__(
        self,
        entities: Sequence[dict[str, Any]],
        facts_by_uid: Mapping[str, Sequence[Fact]] | None = None,
    ) -> None:
        self.entities: list[dict[str, Any]] = sorted(entities, key=lambda e: str(e.get("uid", "")))
        self.by_uid: dict[str, dict[str, Any]] = {}
        self.by_norm_uid: dict[str, dict[str, Any]] = {}
        self.skills_by_name: dict[str, list[str]] = defaultdict(list)
        self.skills_by_id: dict[str, str] = {}

        for ent in self.entities:
            uid = str(ent["uid"])
            self.by_uid[uid] = ent
            self.by_norm_uid.setdefault(normalize_entity_uid(uid), ent)
            if str(ent.get("kind", "")).startswith("skill:"):
                name = str(ent.get("name") or "").strip().lower()
                if name:
                    self.skills_by_name[name].append(uid)
                sid = str(ent.get("id") or "").strip()
                if sid:
                    self.skills_by_id.setdefault(sid.lower(), uid)

        # Facts (precomputed once)
        self.facts_by_uid: dict[str, list[Fact]] = {}
        self.by_res_op: dict[tuple[str, str], list[tuple[str, Fact]]] = defaultdict(list)
        self.granters_by_skill: dict[str, list[str]] = defaultdict(list)
        self.ally_creators: set[str] = set()
        self.ally_transfers: dict[str, list[str]] = defaultdict(list)
        combat_charges: set[str] = {"power_charge", "frenzy_charge", "endurance_charge"}
        res_df: Counter[str] = Counter()

        for ent in self.entities:
            uid = ent["uid"]
            if facts_by_uid is not None and uid in facts_by_uid:
                flist = list(facts_by_uid[uid])
            else:
                flist = extract_facts(ent)
            self.facts_by_uid[uid] = flist

            seen_res: set[str] = set()
            ally_scopes: set[str] = set()
            has_transfer = False
            for f in flist:
                if f.op == "grant_skill":
                    self.granters_by_skill[f.resource].append(uid)
                    continue
                self.by_res_op[(f.resource, f.op)].append((uid, f))
                seen_res.add(f.resource)
                if is_combat_charge(f.resource):
                    combat_charges.add(f.resource)
                if f.op == "produce" and f.resource in ("companion", "minion", "ally"):
                    self.ally_creators.add(uid)
                if f.op == "require" and f.resource in ("companion", "minion", "ally"):
                    ally_scopes.add(f.resource)
                if f.op in ("share", "gain_from_player"):
                    has_transfer = True
            if has_transfer:
                for sc in sorted(ally_scopes or {"ally"}):
                    self.ally_transfers[sc].append(uid)
            for r in seen_res:
                res_df[r] += 1

        extra_charges = sorted(combat_charges - {"power_charge", "frenzy_charge", "endurance_charge"})
        if extra_charges:
            for uid, f in list(self.by_res_op.get(("charge", "share"), ())):
                for ch in extra_charges:
                    self.by_res_op[(ch, "share")].append((uid, f))

        self.all_combat_charges = tuple(sorted(combat_charges))
        n_ent = max(len(self.entities), 1)
        self.res_idf: dict[str, float] = {
            r: math.log((n_ent + 1.0) / (cnt + 1.0)) + 1.0
            for r, cnt in res_df.items()
        }

        # Named references (precomputed once)
        self.refs_to_skill, self.refs_from_entity = _build_named_reference_index(self.entities)

        # Profiles + BM25 index (precomputed once)
        self.profiles_by_uid: dict[str, EntityProfile] = {}
        self.doc_tfs: dict[str, Counter[str]] = {}
        self.doc_lens: dict[str, int] = {}
        df_bm25: Counter[str] = Counter()
        total_len = 0
        for ent in self.entities:
            uid = ent["uid"]
            prof = extract_profile(ent)
            self.profiles_by_uid[uid] = prof
            toks = _entity_bm25_tokens(ent, prof)
            c = Counter(toks)
            self.doc_tfs[uid] = c
            dl = sum(c.values())
            self.doc_lens[uid] = dl
            total_len += dl
            for w in c:
                df_bm25[w] += 1
        self.avgdl = max(total_len / n_ent, 1.0)
        self.idf_bm25: dict[str, float] = {
            w: math.log((n_ent + 1.0) / (cnt + 0.5))
            for w, cnt in df_bm25.items()
        }

        self._seed_cache: dict[str, dict[str, Any]] = {}

    def resolve_seed(self, main_skill: str) -> dict[str, Any] | None:
        """Resolve main skill name, uid, or skillId to an entity (or None)."""
        if not main_skill or not main_skill.strip():
            return None
        q = main_skill.strip()
        if q in self.by_uid:
            return self.by_uid[q]
        ql = q.lower()
        if ql in self.skills_by_id:
            return self.by_uid[self.skills_by_id[ql]]
        if ql in self.skills_by_name:
            return self.by_uid[self.skills_by_name[ql][0]]
        try:
            return _resolve_seed(self.entities, q)
        except ValueError:
            return None

    def resolve_piece(self, piece_uid: str) -> dict[str, Any] | None:
        if piece_uid in self.by_uid:
            return self.by_uid[piece_uid]
        return self.by_norm_uid.get(normalize_entity_uid(piece_uid))

    def _seed_context(self, seed_ent: dict[str, Any]) -> dict[str, Any]:
        seed_uid = seed_ent["uid"]
        cached = self._seed_cache.get(seed_uid)
        if cached is not None:
            return cached

        # Counterpart active skill when seed is empty-text or support-triggered (mirrors scout/pack.py)
        seed_counterpart: dict[str, Any] | None = None
        seed_text_nonempty = any(
            isinstance(t, str) and t.strip() for t in (seed_ent.get("text") or ())
        )
        if (
            (not seed_text_nonempty or str(seed_ent.get("kind", "")).startswith("skill:sup_"))
            and seed_ent.get("name")
        ):
            snl = str(seed_ent["name"]).strip().lower()
            for cand_u in self.skills_by_name.get(snl, ()):
                if cand_u != seed_uid and str(self.by_uid[cand_u].get("kind", "")).startswith("skill:act_"):
                    seed_counterpart = self.by_uid[cand_u]
                    break

        seed_eff = seed_counterpart if seed_counterpart is not None else seed_ent
        seed_prof = self.profiles_by_uid[seed_uid]
        if seed_counterpart is not None:
            seed_prof = _merge_profiles(seed_prof, self.profiles_by_uid[seed_counterpart["uid"]])

        # 1. Graph link scores (1-hop + 2-hop unmet-need propagation from seed)
        graph_scores: dict[str, float] = {}

        def bump(uid: str, val: float) -> None:
            if uid == seed_uid:
                return
            if val > graph_scores.get(uid, 0.0):
                graph_scores[uid] = val

        seed_uids_for_graph = [seed_uid] + ([seed_counterpart["uid"]] if seed_counterpart else [])
        for suid in seed_uids_for_graph:
            sent = self.by_uid[suid]
            sname = str(sent.get("name") or "").strip().lower()

            # Direct named references
            for v_uid, _ in self.refs_to_skill.get(suid, ()):
                bump(v_uid, 8.5)
            for v_uid, _ in self.refs_from_entity.get(suid, ()):
                bump(v_uid, 8.5)

            # Direct grants
            if sname:
                for g_uid in self.granters_by_skill.get(sname, ()):
                    bump(g_uid, 9.0)
                counterpart_names = {sname}
                if sname.startswith("load "):
                    counterpart_names.add(sname[5:].strip())
                else:
                    counterpart_names.add("load " + sname)
                for cname in counterpart_names:
                    for c_uid in self.skills_by_name.get(cname, ()):
                        if c_uid != suid:
                            bump(c_uid, 7.5)

            # Direct mechanic fact interactions
            sfacts = self.facts_by_uid.get(suid, ())
            for sf in sfacts:
                if sf.op == "grant_skill":
                    for target_uid in self.skills_by_name.get(sf.resource, ()):
                        bump(target_uid, 8.5)
                    continue
                variants = _resource_variants(sf.resource, self.all_combat_charges)
                for vr in variants:
                    idf_r = self.res_idf.get(vr, 1.0)
                    if sf.op in _PAYOFF_OPS:
                        # Seed needs/pays off vr -> look for producers & raisers & shared payoffs
                        for op_other in _PRODUCER_OPS:
                            for v_uid, _ in self.by_res_op.get((vr, op_other), ()):
                                w = 3.2 if sf.op in _STRONG_PAYOFF_OPS else 2.4
                                bump(v_uid, w * idf_r)
                        for v_uid, _ in self.by_res_op.get((vr, "raise_max"), ()):
                            bump(v_uid, 2.3 * idf_r)
                        for op_same in _PAYOFF_OPS:
                            for v_uid, _ in self.by_res_op.get((vr, op_same), ()):
                                bump(v_uid, 1.1 * idf_r)
                    elif sf.op in _PRODUCER_OPS:
                        # Seed produces/inflicts vr -> look for payoffs & raisers & shared producers
                        for op_other in _PAYOFF_OPS:
                            for v_uid, _ in self.by_res_op.get((vr, op_other), ()):
                                w = 3.2 if op_other in _STRONG_PAYOFF_OPS else 2.2
                                bump(v_uid, w * idf_r)
                        for op_same in _PRODUCER_OPS:
                            for v_uid, _ in self.by_res_op.get((vr, op_same), ()):
                                bump(v_uid, 1.0 * idf_r)

            # Ally transfer bridge for companion/minion seeds
            if suid in self.ally_creators:
                for sc in ("companion", "minion", "ally"):
                    for t_uid in self.ally_transfers.get(sc, ()):
                        bump(t_uid, 6.5)

        # 2-hop unmet-need propagation through top 1-hop neighbors
        hop1_top = sorted(graph_scores.items(), key=lambda kv: (-kv[1], kv[0]))[:40]
        for mid_uid, mid_sc in hop1_top:
            for mf in self.facts_by_uid.get(mid_uid, ()):
                if mf.op in ("consume", "require") and mf.resource != "ally":
                    for vr in _resource_variants(mf.resource, self.all_combat_charges):
                        idf_r = self.res_idf.get(vr, 1.0)
                        for op_p in _PRODUCER_OPS:
                            for v_uid, _ in self.by_res_op.get((vr, op_p), ()):
                                if v_uid != mid_uid:
                                    bump(v_uid, 0.55 * min(mid_sc, 2.4 * idf_r))
                elif mf.op in ("share", "gain_from_player") and seed_uid in self.ally_creators:
                    for vr in _resource_variants(mf.resource, self.all_combat_charges):
                        idf_r = self.res_idf.get(vr, 1.0)
                        for op_s in ("scale_per", "raise_max", "produce"):
                            for v_uid, _ in self.by_res_op.get((vr, op_s), ()):
                                if v_uid != mid_uid:
                                    bump(v_uid, 0.65 * min(mid_sc, 2.6 * idf_r))

        # 2. BM25 query weights from seed (+ counterpart) and domain expansions
        q_weights: dict[str, float] = defaultdict(float)
        for w in set(self.doc_tfs.get(seed_uid, ())):
            q_weights[w] += 2.4
        if seed_counterpart is not None:
            for w in set(self.doc_tfs.get(seed_counterpart["uid"], ())):
                q_weights[w] += 2.2
        for el in seed_prof.elements:
            for kw in _ELEM_EXPANSIONS.get(el, ()):
                q_weights[kw] = max(q_weights[kw], 0.9)
        for weap in seed_prof.weapons:
            for kw in _WEAPON_EXPANSIONS.get(weap, ()):
                q_weights[kw] = max(q_weights[kw], 1.1)
        for dlv in seed_prof.delivery:
            for kw in _DELIVERY_EXPANSIONS.get(dlv, ()):
                q_weights[kw] = max(q_weights[kw], 0.8)

        ctx = {
            "seed_ent": seed_ent,
            "seed_eff": seed_eff,
            "seed_prof": seed_prof,
            "graph_scores": graph_scores,
            "q_weights": dict(q_weights),
        }
        self._seed_cache[seed_uid] = ctx
        return ctx

    def score_components(self, main_skill: str, piece_uid: str) -> dict[str, float]:
        """Return component scores and combined link_score for (main_skill, piece_uid)."""
        seed_ent = self.resolve_seed(main_skill)
        ent = self.resolve_piece(piece_uid)
        if seed_ent is None or ent is None:
            return {"graph": 0.0, "bm25": 0.0, "affinity": 0.0, "link_score": 0.0}
        if ent["uid"] == seed_ent["uid"]:
            return {"graph": 0.0, "bm25": 0.0, "affinity": 0.0, "link_score": 0.0}

        ctx = self._seed_context(seed_ent)
        seed_eff = ctx["seed_eff"]
        seed_prof: EntityProfile = ctx["seed_prof"]
        uid = ent["uid"]
        kind = str(ent.get("kind", ""))
        bkind = kind.split(":", 1)[0]

        # Compatibility gates (from scout/support.py)
        if bkind == "support" and not support_fits_skill(ent, seed_eff):
            return {"graph": 0.0, "bm25": 0.0, "affinity": 0.0, "link_score": 0.0}
        if bkind in ("skill", "unique") and not weapon_fits_seed(ent, seed_eff):
            return {"graph": 0.0, "bm25": 0.0, "affinity": 0.0, "link_score": 0.0}

        g_sc = float(ctx["graph_scores"].get(uid, 0.0))

        # BM25 score
        c = self.doc_tfs.get(uid)
        b_sc = 0.0
        if c:
            dl = self.doc_lens[uid]
            denom_base = 1.2 * (0.25 + 0.75 * dl / self.avgdl)
            for w, qw in ctx["q_weights"].items():
                tf = c.get(w)
                if tf:
                    b_sc += qw * self.idf_bm25[w] * (tf * 2.2) / (tf + denom_base)

        # Profile archetype affinity (mirrors scout/pack.py without kind-bonus bias)
        ep = self.profiles_by_uid[uid]
        seed_is_pure_spell = (
            "spell" in seed_prof.delivery
            and "attack" not in seed_prof.delivery
            and not (seed_prof.weapons - {"one_handed", "two_handed", "staff", "wand", "focus", "sceptre"})
        )
        seed_is_pure_attack = "attack" in seed_prof.delivery and "spell" not in seed_prof.delivery
        seed_specific_weaps = seed_prof.weapons - {"one_handed", "two_handed"}
        seed_has_elem = bool(seed_prof.elements & {"fire", "cold", "lightning"})
        seed_is_shield = "shield" in seed_prof.delivery or "shield" in seed_prof.weapons
        seed_specific_dels = seed_prof.delivery - {"attack", "spell", "area", "spirit_buff", "totemable"}

        a_sc = 0.0
        cand_specific_weaps = ep.weapons - {"one_handed", "two_handed"}
        if cand_specific_weaps & seed_specific_weaps:
            a_sc += 1.5
        if "two_handed" in seed_prof.weapons and "two_handed" in ep.weapons:
            a_sc += 0.8

        if seed_is_pure_spell:
            if bkind == "unique":
                slot = kind.split(":", 1)[1] if ":" in kind else ""
                if slot in _CASTER_WEAPON_SLOTS:
                    a_sc += 1.0
                elif slot in _MARTIAL_WEAPON_SLOTS:
                    a_sc -= 2.0
            elif bkind == "skill" and "attack" in ep.delivery and ent.get("weapons") and not ep.is_spirit_buff:
                a_sc -= 1.5
        elif seed_is_pure_attack:
            if bkind == "skill" and "spell" in ep.delivery and not ep.is_spirit_buff:
                if not (ep.delivery & {"curse", "mark", "aura", "meta", "banner", "warcry", "shield"}):
                    a_sc -= 1.0

        if seed_is_shield and ("shield" in ep.delivery or "shield" in ep.weapons):
            a_sc += 1.4

        el_overlap = ep.elements & seed_prof.elements
        if el_overlap:
            spec_el = el_overlap - {"physical"}
            if spec_el:
                denom_el = 1.4 if len(ep.elements & {"fire", "cold", "lightning"}) == 3 else 1.0
                a_sc += (1.15 * len(spec_el)) / denom_el
            if "physical" in el_overlap:
                a_sc += 0.35

        ail_overlap = ep.ailments & seed_prof.ailments
        if ail_overlap:
            a_sc += 1.1 * min(len(ail_overlap), 2)
        if seed_has_elem and ("elemental_ailment" in ep.ailments or "infusion" in ep.delivery):
            a_sc += 1.0

        cand_specific_dels = ep.delivery - {"attack", "spell", "area", "spirit_buff", "totemable"}
        del_overlap = cand_specific_dels & seed_specific_dels
        if del_overlap:
            a_sc += 1.15 * min(len(del_overlap), 3)
        if ("attack" in ep.delivery and "attack" in seed_prof.delivery) or (
            "spell" in ep.delivery and "spell" in seed_prof.delivery
        ):
            a_sc += 0.45

        if bkind == "skill":
            if "herald" in ep.delivery:
                el_fit = bool(el_overlap) or ("physical" in seed_prof.elements and "fire" in ep.elements)
                atk_fit = ("attack" in seed_prof.delivery) or ("poison" in seed_prof.ailments and "poison" in ep.ailments)
                if el_fit and atk_fit:
                    a_sc += 2.0
            elif "mark" in ep.delivery and ("attack" in seed_prof.delivery or bool(el_overlap) or bool(ail_overlap)):
                a_sc += 1.6
            elif "curse" in ep.delivery and (
                (el_overlap - {"physical"})
                or ("physical" in el_overlap and "armour_break" in ep.ailments)
                or "spell" in seed_prof.delivery
                or "dot" in seed_prof.delivery
            ):
                a_sc += 1.6
            elif ep.is_spirit_buff or "aura" in ep.delivery:
                if el_overlap or ail_overlap or del_overlap or (cand_specific_weaps & seed_specific_weaps):
                    a_sc += 1.5
            if "empower" in ep.delivery and (
                (cand_specific_weaps & seed_specific_weaps)
                or del_overlap
                or ("attack" in ep.delivery and "attack" in seed_prof.delivery)
                or ("spell" in ep.delivery and "spell" in seed_prof.delivery)
            ):
                a_sc += 1.3

        combined = 1.2 * math.log1p(max(0.0, g_sc)) + 0.8 * math.log1p(max(0.0, b_sc)) + 0.6 * max(-2.0, a_sc)
        return {
            "graph": g_sc,
            "bm25": b_sc,
            "affinity": a_sc,
            "link_score": combined,
        }

    def score(self, main_skill: str, piece_uid: str) -> float:
        return self.score_components(main_skill, piece_uid)["link_score"]
