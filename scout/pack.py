"""Evidence pack builder with budgeted retrieval, unmet-need expansion, and named references."""

from __future__ import annotations

import difflib
import math
import re
from collections import Counter, defaultdict
from dataclasses import dataclass
from typing import Any, Mapping, Sequence

from scout.facts import (
    ALL_CHARGE_RESOURCES,
    Fact,
    extract_facts,
    is_combat_charge,
    is_preserve_or_amplify,
)
from scout.support import (
    collapse_support_tiers,
    entity_quotable_strings,
    quote_is_verbatim,
    support_fits_skill,
    weapon_fits_seed,
)

MAX_HUB_CHAINS = 6

# Common mechanic words that should NOT trigger named-skill reference edges when single-word.
_COMMON_MECHANIC_WORDS = frozenset({
    "aftershock", "ally", "allies", "area", "armour", "attack", "aura", "axe",
    "banner", "barrier", "bleed", "bleeding", "blind", "blink", "block", "bolt",
    "bow", "buff", "chain", "channel", "chaos", "charge", "charm", "chill",
    "claw", "cold", "combo", "companion", "conduit", "cooldown", "corpse",
    "critical", "crossbow", "cull", "curse", "dagger", "damage", "dash", "daze",
    "deflect", "detonate", "dodge", "drain", "duration", "electrocute",
    "elemental", "energy", "evasion", "exposure", "fire", "flail", "flask",
    "fork", "freeze", "glory", "grenade", "guard", "hazard", "hinder", "hit",
    "ignite", "impale", "infusion", "intimidate", "leap", "leech", "life",
    "lightning", "mace", "maim", "mana", "mark", "maul", "melee", "minion",
    "nova", "offering", "onslaught", "parry", "physical", "pierce", "pin",
    "plant", "poison", "projectile", "pulse", "rage", "ranged", "remnant",
    "resonance", "sacrifice", "sceptre", "shade", "shapeshift", "shield",
    "shock", "shot", "shrine", "siphon", "slam", "spear", "spell", "spirit",
    "split", "sprint", "staff", "stance", "stealth", "strike", "stun", "sword",
    "tailwind", "taunt", "thorns", "totem", "trap", "trigger", "unarmed",
    "valour", "volatile", "wand", "warcry", "ward", "wave", "weapon", "wither",
})
_COMMON_MECHANIC_PHRASES = frozenset({"ready stance"})
_WORD_TOK_RE = re.compile(r"[A-Za-z][A-Za-z0-9'\-]*")


@dataclass(frozen=True)
class _Path:
    nodes: tuple[str, ...]
    edges: tuple[dict[str, Any], ...]
    score: float
    ally_mode: bool
    has_ally_creator: bool
    has_transfer: bool
    has_grants: bool
    resources: tuple[str, ...]


def _resolve_seed(entities: Sequence[dict[str, Any]], seed: str) -> dict[str, Any]:
    if not isinstance(seed, str) or not seed.strip():
        raise ValueError("Seed skill name must be a non-empty string.")
    q = seed.strip()
    ql = q.lower()

    for ent in entities:
        if ent.get("uid") == q:
            return ent

    exact = [e for e in entities if (e.get("name") or "") == q]
    if exact:
        exact.sort(key=lambda e: (0 if str(e.get("kind", "")).startswith("skill:") else 1, e["uid"]))
        return exact[0]

    ci = [e for e in entities if (e.get("name") or "").lower() == ql]
    if ci:
        ci.sort(key=lambda e: (0 if str(e.get("kind", "")).startswith("skill:") else 1, e["uid"]))
        return ci[0]

    skill_names = sorted({
        str(e["name"])
        for e in entities
        if str(e.get("kind", "")).startswith("skill:") and e.get("name")
    })
    all_names = skill_names or sorted({str(e["name"]) for e in entities if e.get("name")})
    suggestions = difflib.get_close_matches(q, all_names, n=5, cutoff=0.45)
    hint = f" Did you mean: {', '.join(suggestions)}?" if suggestions else ""
    raise ValueError(f"Unknown seed {seed!r}.{hint}")


def _resolve_ascendancy(entities: Sequence[dict[str, Any]], ascendancy: str) -> str:
    if not isinstance(ascendancy, str) or not ascendancy.strip():
        raise ValueError("Ascendancy name must be a non-empty string.")
    q = ascendancy.strip()
    ql = q.lower()

    asc_names = sorted({
        str(e["kind"]).split(":", 1)[1]
        for e in entities
        if str(e.get("kind", "")).startswith("asc:") and ":" in str(e.get("kind", ""))
    })
    for name in asc_names:
        if name == q:
            return name
    for name in asc_names:
        if name.lower() == ql:
            return name

    suggestions = difflib.get_close_matches(q, asc_names, n=5, cutoff=0.45)
    hint = f" Did you mean: {', '.join(suggestions)}?" if suggestions else ""
    raise ValueError(f"Unknown ascendancy {ascendancy!r}.{hint}")


def _kind_bonus(ent: Mapping[str, Any], asc_kind: str) -> float:
    kind = str(ent.get("kind", ""))
    if kind == asc_kind:
        return 0.9
    if kind == "keystone":
        return 0.85
    if kind.startswith("unique:"):
        return 0.75
    if kind.startswith("skill:"):
        return 0.55
    if kind.startswith("support:"):
        return 0.45
    return 0.0


def _first_quote(ent: Mapping[str, Any]) -> str:
    qs = entity_quotable_strings(ent)
    return qs[0] if qs else ""


def _reverse_edge(edge: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "from": edge["to"],
        "to": edge["from"],
        "type": edge["type"],
        "actor": edge["actor"],
        "from_quote": edge["to_quote"],
        "to_quote": edge["from_quote"],
        "why": edge["why"],
    }


def _edge_compatible(
    u_ent: Mapping[str, Any],
    v_ent: Mapping[str, Any],
    seed_ent: Mapping[str, Any],
    ally_mode: bool,
    is_transfer: bool,
) -> bool:
    u_kind = str(u_ent.get("kind", ""))
    v_kind = str(v_ent.get("kind", ""))
    if u_kind.startswith("support:") and v_kind.startswith("skill:"):
        if not support_fits_skill(u_ent, v_ent):
            return False
    elif v_kind.startswith("support:") and u_kind.startswith("skill:"):
        if not support_fits_skill(v_ent, u_ent):
            return False

    if not ally_mode and not is_transfer:
        if not weapon_fits_seed(v_ent, seed_ent):
            return False
    return True


def _named_ref_edge_type(line: str) -> str:
    if is_preserve_or_amplify(line):
        return "fix"
    if re.search(r"\b(?:inflict|apply|applies|grant|gain|generate|trigger|consume|create)\b", line, re.I):
        return "feed"
    return "scale"


def _build_named_reference_index(
    eligible: Sequence[dict[str, Any]],
) -> tuple[dict[str, list[tuple[str, str]]], dict[str, list[tuple[str, str]]]]:
    """Index exact whole-word case-sensitive skill name mentions in non-grant entity texts.

    Returns:
      - refs_to_skill[skill_uid] = [(mentioning_uid, quote_line), ...]
      - refs_from_entity[mentioning_uid] = [(skill_uid, quote_line), ...]
    """
    # Collect candidate skill names (exact case) -> skill uids
    exact_skill_uids: dict[str, list[str]] = defaultdict(list)
    for ent in sorted(eligible, key=lambda e: e["uid"]):
        if not str(ent.get("kind", "")).startswith("skill:"):
            continue
        name = str(ent.get("name") or "").strip()
        if len(name) < 4 or "{" in name or "}" in name:
            continue
        nl = name.lower()
        if " " not in name and nl in _COMMON_MECHANIC_WORDS:
            continue
        if nl in _COMMON_MECHANIC_PHRASES:
            continue
        exact_skill_uids[name].append(ent["uid"])

    if not exact_skill_uids:
        return {}, {}

    # Map n-gram length -> set of candidate skill names for fast scanning
    names_by_wc: dict[int, set[str]] = defaultdict(set)
    for name in exact_skill_uids:
        wc = len(_WORD_TOK_RE.findall(name))
        if 1 <= wc <= 5:
            names_by_wc[wc].add(name)
    max_wc = max(names_by_wc, default=1)

    # Scan non-skill entities (and other skills) for exact whole-word case-sensitive matches
    raw_hits_by_name: dict[str, list[tuple[str, str]]] = defaultdict(list)
    for ent in sorted(eligible, key=lambda e: e["uid"]):
        uid = ent["uid"]
        # Named refs are from items, passives, supports, keystones, ascendancy nodes (and other skills)
        seen_names_for_ent: set[str] = set()
        for line in ent.get("text") or ():
            if not isinstance(line, str) or not line.strip():
                continue
            if line.lower().startswith("grants skill:"):
                continue
            toks = _WORD_TOK_RE.findall(line)
            if not toks:
                continue
            n_toks = len(toks)
            for i in range(n_toks):
                for wc in range(1, min(max_wc, n_toks - i) + 1):
                    cand_set = names_by_wc.get(wc)
                    if not cand_set:
                        continue
                    phrase = " ".join(toks[i : i + wc])
                    if phrase in cand_set and phrase not in seen_names_for_ent:
                        if re.search(r"\b" + re.escape(phrase) + r"\b", line):
                            seen_names_for_ent.add(phrase)
                            raw_hits_by_name[phrase].append((uid, line))

    # Filter out single-word names that appear across >8 entities (likely mechanic terms)
    refs_to_skill: dict[str, list[tuple[str, str]]] = defaultdict(list)
    refs_from_entity: dict[str, list[tuple[str, str]]] = defaultdict(list)
    for name, hits in sorted(raw_hits_by_name.items()):
        if " " not in name and len(hits) > 8:
            continue
        sk_uids = exact_skill_uids[name][:1]
        for mention_uid, quote_line in hits:
            for sk_uid in sk_uids:
                if mention_uid == sk_uid:
                    continue
                refs_to_skill[sk_uid].append((mention_uid, quote_line))
                refs_from_entity[mention_uid].append((sk_uid, quote_line))

    return refs_to_skill, refs_from_entity


def _build_graph_index(
    eligible: Sequence[dict[str, Any]],
    seed_ent: dict[str, Any],
    asc_kind: str,
) -> dict[str, Any]:
    by_uid = {e["uid"]: e for e in eligible}
    facts_by_uid: dict[str, list[Fact]] = {}
    df: Counter[str] = Counter()

    by_res_op: dict[tuple[str, str], list[tuple[str, Fact]]] = defaultdict(list)
    skills_by_name: dict[str, list[str]] = defaultdict(list)
    granters_by_skill: dict[str, list[tuple[str, Fact]]] = defaultdict(list)
    ally_creators: dict[str, list[tuple[str, Fact]]] = defaultdict(list)
    ally_transfers: dict[str, list[tuple[str, Fact]]] = defaultdict(list)
    combat_charges_seen: set[str] = {"power_charge", "frenzy_charge", "endurance_charge"}

    for ent in sorted(eligible, key=lambda e: e["uid"]):
        uid = ent["uid"]
        flist = extract_facts(ent)
        facts_by_uid[uid] = flist

        if str(ent.get("kind", "")).startswith("skill:") and ent.get("name"):
            skills_by_name[str(ent["name"]).strip().lower()].append(uid)

        res_seen: set[str] = set()
        ally_scopes: set[str] = set()
        has_transfer_op = False
        transfer_facts: list[Fact] = []

        for f in flist:
            if f.op == "grant_skill":
                granters_by_skill[f.resource].append((uid, f))
                continue
            by_res_op[(f.resource, f.op)].append((uid, f))
            res_seen.add(f.resource)
            if is_combat_charge(f.resource):
                combat_charges_seen.add(f.resource)
            if f.op == "produce" and f.resource in ("companion", "minion", "ally"):
                ally_creators[f.resource].append((uid, f))
            if f.op == "require" and f.resource in ("companion", "minion", "ally"):
                ally_scopes.add(f.resource)
            if f.op in ("share", "gain_from_player"):
                has_transfer_op = True
                transfer_facts.append(f)

        if has_transfer_op:
            scopes = ally_scopes or {"ally"}
            for sc in sorted(scopes):
                for tf in transfer_facts:
                    ally_transfers[sc].append((uid, tf))

        for r in res_seen:
            df[r] += 1

    # Ensure share("charge") entities also index dynamically onto any combat charge type
    # (e.g., synthetic "frost_charge") so Share Charges covers EVERY combat charge type.
    extra_charges = sorted(combat_charges_seen - {"power_charge", "frenzy_charge", "endurance_charge"})
    if extra_charges:
        for uid, f in list(by_res_op.get(("charge", "share"), ())):
            for ch in extra_charges:
                by_res_op[(ch, "share")].append((uid, f))

    refs_to_skill, refs_from_entity = _build_named_reference_index(eligible)

    n_ent = max(len(eligible), 1)
    idf: dict[str, float] = {
        r: math.log((n_ent + 1.0) / (cnt + 1.0)) + 1.0
        for r, cnt in df.items()
    }

    all_combat_charges = tuple(sorted(combat_charges_seen))
    ally_creator_uids = {uid for uids in ally_creators.values() for uid, _ in uids}
    neighbor_cache: dict[tuple[str, bool], list[tuple[float, dict[str, Any], bool, str]]] = {}

    def get_neighbors(u_uid: str, ally_mode: bool) -> list[tuple[float, dict[str, Any], bool, str]]:
        cache_key = (u_uid, ally_mode)
        cached = neighbor_cache.get(cache_key)
        if cached is not None:
            return cached

        u_ent = by_uid[u_uid]
        u_facts = facts_by_uid.get(u_uid, ())
        best_by_v: dict[str, tuple[float, dict[str, Any], bool, str]] = {}

        def consider(
            v_uid: str,
            edge_type: str,
            actor: str,
            from_q: str,
            to_q: str,
            why: str,
            score: float,
            next_ally: bool,
            res_tag: str,
        ) -> None:
            if v_uid == u_uid:
                return
            v_ent = by_uid.get(v_uid)
            if v_ent is None:
                return
            is_transfer = edge_type == "transfer"
            if not _edge_compatible(u_ent, v_ent, seed_ent, ally_mode, is_transfer):
                return
            if not quote_is_verbatim(u_ent, from_q) or not quote_is_verbatim(v_ent, to_q):
                return
            edge = {
                "from": u_uid,
                "to": v_uid,
                "type": edge_type,
                "actor": actor,
                "from_quote": from_q,
                "to_quote": to_q,
                "why": why,
            }
            prev = best_by_v.get(v_uid)
            if prev is None or (score, edge_type, from_q, to_q) > (
                prev[0], prev[1]["type"], prev[1]["from_quote"], prev[1]["to_quote"]
            ):
                best_by_v[v_uid] = (score, edge, next_ally, res_tag)

        # 0. Named skill references (exact whole-word case-sensitive)
        u_q0 = _first_quote(u_ent)
        if u_q0:
            for v_uid, v_line in refs_to_skill.get(u_uid, ()):
                v_ent = by_uid[v_uid]
                consider(
                    v_uid,
                    _named_ref_edge_type(v_line),
                    "ally" if ally_mode else "player",
                    u_q0,
                    v_line,
                    f"Directly references skill {u_ent.get('name', u_uid)}",
                    8.5 + _kind_bonus(v_ent, asc_kind),
                    ally_mode,
                    "named_ref",
                )
        for v_uid, u_line in refs_from_entity.get(u_uid, ()):
            v_ent = by_uid[v_uid]
            v_q0 = _first_quote(v_ent)
            if v_q0:
                consider(
                    v_uid,
                    _named_ref_edge_type(u_line),
                    "ally" if ally_mode else "player",
                    u_line,
                    v_q0,
                    f"Directly references skill {v_ent.get('name', v_uid)}",
                    8.5 + _kind_bonus(v_ent, asc_kind),
                    ally_mode,
                    "named_ref",
                )

        # 1. Reverse grants: u is a skill granted by v
        if str(u_ent.get("kind", "")).startswith("skill:") and u_ent.get("name"):
            if u_q0:
                for v_uid, vf in granters_by_skill.get(str(u_ent["name"]).strip().lower(), ()):
                    v_ent = by_uid[v_uid]
                    bonus = 1.5 if v_ent.get("kind") == asc_kind else 0.0
                    consider(
                        v_uid,
                        "grants",
                        "player",
                        u_q0,
                        vf.quote,
                        f"Skill granted by {v_ent.get('name', v_uid)}",
                        6.8 + bonus + _kind_bonus(v_ent, asc_kind),
                        ally_mode,
                        "grants",
                    )

        u_ally_scopes = {
            f.resource
            for f in u_facts
            if f.op == "require" and f.resource in ("companion", "minion", "ally")
        }

        for uf in u_facts:
            res = uf.resource
            r_idf = idf.get(res, 2.0)

            # 2. Forward grants
            if uf.op == "grant_skill":
                for v_uid in skills_by_name.get(res, ()):
                    v_ent = by_uid[v_uid]
                    v_q = _first_quote(v_ent)
                    if v_q:
                        consider(
                            v_uid,
                            "grants",
                            "player",
                            uf.quote,
                            v_q,
                            f"Grants skill {v_ent.get('name', v_uid)}",
                            6.8 + _kind_bonus(v_ent, asc_kind),
                            ally_mode,
                            "grants",
                        )
                continue

            # 3. Ally creator <-> Ally transfer/share
            if uf.op == "produce" and res in ("companion", "minion"):
                for b in (res, "ally"):
                    exact_bonus = 1.5 if b == res else 0.0
                    for v_uid, vf in ally_transfers.get(b, ()):
                        v_ent = by_uid[v_uid]
                        v_idf = idf.get(vf.resource, 2.5)
                        consider(
                            v_uid,
                            "transfer",
                            "ally",
                            uf.quote,
                            vf.quote,
                            f"Creates {res} receiving transferred {vf.resource.replace('_', ' ')}",
                            3.0 + exact_bonus + 1.8 * v_idf + _kind_bonus(v_ent, asc_kind),
                            True,
                            vf.resource,
                        )

            if uf.op in ("share", "gain_from_player"):
                creator_buckets = (
                    ("companion",) if "companion" in u_ally_scopes
                    else (("minion",) if "minion" in u_ally_scopes else ("companion", "minion"))
                )
                for b in creator_buckets:
                    exact_bonus = 1.5 if b in u_ally_scopes else 0.0
                    for v_uid, vf in ally_creators.get(b, ()):
                        v_ent = by_uid[v_uid]
                        consider(
                            v_uid,
                            "transfer",
                            "ally",
                            uf.quote,
                            vf.quote,
                            f"Transfers {res.replace('_', ' ')} to {b} ally",
                            3.0 + exact_bonus + 1.8 * r_idf + _kind_bonus(v_ent, asc_kind),
                            True,
                            res,
                        )

            # 4. share <-> mechanic user on same resource (or any combat charge if share charge)
            if uf.op == "share":
                share_targets = all_combat_charges + ("charge",) if res == "charge" else (res,)
                for sr in share_targets:
                    sr_idf = idf.get(sr, r_idf)
                    for op2 in ("produce", "consume", "require", "scale_per", "payoff_after", "raise_max"):
                        for v_uid, vf in by_res_op.get((sr, op2), ()):
                            v_ent = by_uid[v_uid]
                            consider(
                                v_uid,
                                "transfer",
                                "ally",
                                uf.quote,
                                vf.quote,
                                f"Shares {sr.replace('_', ' ')} between player and ally",
                                2.8 + 1.8 * sr_idf + _kind_bonus(v_ent, asc_kind),
                                True,
                                sr,
                            )

            if uf.op in ("produce", "consume", "require", "scale_per", "payoff_after", "raise_max"):
                share_lookup = (res, "charge") if is_combat_charge(res) else (res,)
                for sr in share_lookup:
                    for v_uid, vf in by_res_op.get((sr, "share"), ()):
                        v_ent = by_uid[v_uid]
                        consider(
                            v_uid,
                            "transfer",
                            "ally",
                            uf.quote,
                            vf.quote,
                            f"Shares {res.replace('_', ' ')} between player and ally",
                            2.8 + 1.8 * r_idf + _kind_bonus(v_ent, asc_kind),
                            True,
                            res,
                        )

            # 5. gain_from_player <-> payoffs/scalers/feeders
            if uf.op == "gain_from_player":
                for v_uid, vf in by_res_op.get((res, "scale_per"), ()):
                    v_ent = by_uid[v_uid]
                    consider(
                        v_uid,
                        "scale",
                        "ally",
                        uf.quote,
                        vf.quote,
                        f"Ally gains player {res.replace('_', ' ')} to scale per {res.replace('_', ' ')}",
                        4.0 + 2.2 * r_idf + _kind_bonus(v_ent, asc_kind),
                        True,
                        res,
                    )
                for op2 in ("consume", "payoff_after", "require"):
                    for v_uid, vf in by_res_op.get((res, op2), ()):
                        v_ent = by_uid[v_uid]
                        consider(
                            v_uid,
                            "transfer",
                            "ally",
                            uf.quote,
                            vf.quote,
                            f"Transfers player {res.replace('_', ' ')} to ally",
                            2.4 + 1.7 * r_idf + _kind_bonus(v_ent, asc_kind),
                            True,
                            res,
                        )
                for op2 in ("produce", "raise_max"):
                    for v_uid, vf in by_res_op.get((res, op2), ()):
                        v_ent = by_uid[v_uid]
                        consider(
                            v_uid,
                            "feed",
                            "player",
                            uf.quote,
                            vf.quote,
                            f"Boosts player {res.replace('_', ' ')} transferred to ally",
                            1.2 + 1.4 * r_idf + _kind_bonus(v_ent, asc_kind),
                            ally_mode,
                            res,
                        )

            if uf.op in ("scale_per", "consume", "payoff_after", "produce", "raise_max"):
                for v_uid, vf in by_res_op.get((res, "gain_from_player"), ()):
                    v_ent = by_uid[v_uid]
                    etype = (
                        "scale" if uf.op == "scale_per"
                        else ("feed" if uf.op in ("produce", "raise_max") else "transfer")
                    )
                    consider(
                        v_uid,
                        etype,
                        "ally",
                        uf.quote,
                        vf.quote,
                        f"Connects via player-to-ally {res.replace('_', ' ')} transfer",
                        2.6 + 1.9 * r_idf + _kind_bonus(v_ent, asc_kind),
                        True,
                        res,
                    )

            if res == "ally":
                continue

            # 6. Complementary mechanic edges (specific matches strongly beat generic "charge")
            if res == "charge":
                res_variants = ("charge",) + all_combat_charges
            elif is_combat_charge(res):
                res_variants = (res, "charge")
            else:
                res_variants = (res,)

            for rv in res_variants:
                exact_match = (rv == res)
                rv_idf = idf.get(rv, r_idf)

                if uf.op in ("produce", "inflict"):
                    disc = 1.0 if exact_match else 0.55
                    for op2, mult in (("consume", 1.75), ("payoff_after", 1.55), ("require", 0.9)):
                        for v_uid, vf in by_res_op.get((rv, op2), ()):
                            v_ent = by_uid[v_uid]
                            actor = "ally" if ally_mode and uf.actor != "enemy" else (
                                vf.actor if vf.actor != "player" else uf.actor
                            )
                            consider(
                                v_uid,
                                "feed",
                                actor,
                                uf.quote,
                                vf.quote,
                                f"{uf.op}s {res.replace('_', ' ')} for {op2.replace('_', ' ')}",
                                disc * mult * rv_idf + _kind_bonus(v_ent, asc_kind),
                                ally_mode,
                                rv,
                            )
                    for op2, mult in (("scale_per", 1.75), ("raise_max", 1.35)):
                        for v_uid, vf in by_res_op.get((rv, op2), ()):
                            v_ent = by_uid[v_uid]
                            actor = "ally" if ally_mode and uf.actor != "enemy" else uf.actor
                            consider(
                                v_uid,
                                "scale",
                                actor,
                                uf.quote,
                                vf.quote,
                                f"Scales {res.replace('_', ' ')} mechanic",
                                disc * mult * rv_idf + _kind_bonus(v_ent, asc_kind),
                                ally_mode,
                                rv,
                            )
                    for v_uid, vf in by_res_op.get((rv, "downside"), ()):
                        v_ent = by_uid[v_uid]
                        consider(
                            v_uid,
                            "fix",
                            vf.actor,
                            uf.quote,
                            vf.quote,
                            f"Offsets {res.replace('_', ' ')} downside",
                            disc * 1.45 * rv_idf + _kind_bonus(v_ent, asc_kind),
                            ally_mode,
                            rv,
                        )

                elif uf.op in ("consume", "payoff_after", "require"):
                    feed_ops: tuple[tuple[str, float], ...] = (("produce", 1.8), ("inflict", 1.8))
                    if uf.op == "consume":
                        feed_ops = feed_ops + (("payoff_after", 1.65),)
                    elif uf.op == "payoff_after":
                        feed_ops = feed_ops + (("consume", 1.65),)
                    for op2, mult in feed_ops:
                        if uf.op == "require":
                            mult *= 0.72
                        disc = 1.0 if exact_match else 0.55
                        for v_uid, vf in by_res_op.get((rv, op2), ()):
                            v_ent = by_uid[v_uid]
                            actor = "ally" if ally_mode and uf.actor != "enemy" else (
                                uf.actor if uf.actor != "player" else vf.actor
                            )
                            consider(
                                v_uid,
                                "feed",
                                actor,
                                uf.quote,
                                vf.quote,
                                f"Supplies {res.replace('_', ' ')} via {op2}",
                                disc * mult * rv_idf + _kind_bonus(v_ent, asc_kind),
                                ally_mode,
                                rv,
                            )
                    if uf.op in ("consume", "require"):
                        for op2, mult in (("scale_per", 1.65), ("raise_max", 1.55)):
                            for v_uid, vf in by_res_op.get((rv, op2), ()):
                                v_ent = by_uid[v_uid]
                                preserve = is_preserve_or_amplify(vf.quote)
                                # Preserve/save/double/count-as-consuming items & supports work across charge types
                                disc = 1.0 if exact_match else (0.92 if preserve else 0.55)
                                etype = "fix" if preserve else "scale"
                                bonus = 1.8 if preserve else 0.0
                                actor = "ally" if ally_mode and uf.actor != "enemy" else uf.actor
                                consider(
                                    v_uid,
                                    etype,
                                    actor,
                                    uf.quote,
                                    vf.quote,
                                    f"Preserves or scales {res.replace('_', ' ')}",
                                    disc * mult * rv_idf + bonus + _kind_bonus(v_ent, asc_kind),
                                    ally_mode,
                                    rv,
                                )

                elif uf.op in ("scale_per", "raise_max"):
                    preserve_u = is_preserve_or_amplify(uf.quote)
                    mult = 1.7 if uf.op == "scale_per" else 1.45
                    for op2 in ("produce", "inflict", "consume", "require"):
                        disc = 1.0 if exact_match else (0.9 if preserve_u else 0.55)
                        for v_uid, vf in by_res_op.get((rv, op2), ()):
                            v_ent = by_uid[v_uid]
                            etype = "fix" if preserve_u and op2 in ("consume", "require") else "scale"
                            actor = "ally" if ally_mode and vf.actor != "enemy" else vf.actor
                            consider(
                                v_uid,
                                etype,
                                actor,
                                uf.quote,
                                vf.quote,
                                f"Preserves or scales with {res.replace('_', ' ')}",
                                disc * mult * rv_idf + (1.5 if preserve_u else 0.0) + _kind_bonus(v_ent, asc_kind),
                                ally_mode,
                                rv,
                            )
                    for v_uid, vf in by_res_op.get((rv, "downside"), ()):
                        v_ent = by_uid[v_uid]
                        disc = 1.0 if exact_match else 0.55
                        consider(
                            v_uid,
                            "fix",
                            vf.actor,
                            uf.quote,
                            vf.quote,
                            f"Mitigates {res.replace('_', ' ')} downside",
                            disc * 1.45 * rv_idf + _kind_bonus(v_ent, asc_kind),
                            ally_mode,
                            rv,
                        )

                elif uf.op == "downside":
                    disc = 1.0 if exact_match else 0.55
                    for op2 in ("produce", "raise_max", "payoff_after", "share", "gain_from_player"):
                        for v_uid, vf in by_res_op.get((rv, op2), ()):
                            v_ent = by_uid[v_uid]
                            consider(
                                v_uid,
                                "fix",
                                uf.actor,
                                uf.quote,
                                vf.quote,
                                f"Addresses or turns {res.replace('_', ' ')} downside into payoff",
                                disc * 1.5 * rv_idf + _kind_bonus(v_ent, asc_kind),
                                ally_mode or op2 in ("share", "gain_from_player"),
                                rv,
                            )

        # Rank deterministically with reserved slots per edge type so one type never starves others
        all_cands = sorted(
            best_by_v.values(),
            key=lambda x: (-x[0], x[1]["to"], x[1]["type"]),
        )
        picked_ids: set[str] = set()
        result: list[tuple[float, dict[str, Any], bool, str]] = []

        def take(pred: Any, cap: int) -> None:
            cnt = 0
            for c in all_cands:
                if cnt >= cap:
                    break
                v = c[1]["to"]
                if v in picked_ids:
                    continue
                if pred(c):
                    picked_ids.add(v)
                    result.append(c)
                    cnt += 1

        take(lambda c: c[3] == "named_ref", 10)
        take(lambda c: c[1]["type"] == "grants", 8)
        take(lambda c: c[1]["type"] == "fix", 10)
        take(lambda c: c[1]["type"] == "feed", 16)
        take(lambda c: c[1]["type"] == "scale", 12)
        take(lambda c: c[1]["type"] == "transfer", 10)
        take(lambda c: True, 12)

        result.sort(key=lambda x: (-x[0], x[1]["to"], x[1]["type"]))
        neighbor_cache[cache_key] = result
        return result

    return {
        "by_uid": by_uid,
        "facts_by_uid": facts_by_uid,
        "by_res_op": by_res_op,
        "idf": idf,
        "get_neighbors": get_neighbors,
        "ally_creator_uids": ally_creator_uids,
        "ally_creators": ally_creators,
        "ally_transfers": ally_transfers,
        "refs_to_skill": refs_to_skill,
        "refs_from_entity": refs_from_entity,
        "granters_by_skill": granters_by_skill,
        "skills_by_name": skills_by_name,
        "all_combat_charges": all_combat_charges,
    }


def _seed_needed_resources(seed_facts: Sequence[Fact]) -> list[tuple[str, Fact]]:
    """Return resources the seed consumes or requires, keeping specific charges over generic 'charge'."""
    raw: dict[str, Fact] = {}
    for f in seed_facts:
        if f.op in ("consume", "require") and f.resource != "ally":
            # Prefer consume over require as representative quote
            prev = raw.get(f.resource)
            if prev is None or (f.op == "consume" and prev.op != "consume"):
                raw[f.resource] = f

    has_specific_charge = any(is_combat_charge(r) for r in raw)
    if has_specific_charge and "charge" in raw:
        del raw["charge"]

    # Order deterministically: consume first, then by resource name
    return sorted(raw.items(), key=lambda kv: (0 if kv[1].op == "consume" else 1, kv[0]))


def _make_edge(
    u_ent: Mapping[str, Any],
    v_ent: Mapping[str, Any],
    etype: str,
    actor: str,
    from_q: str,
    to_q: str,
    why: str,
) -> dict[str, Any] | None:
    if not quote_is_verbatim(u_ent, from_q) or not quote_is_verbatim(v_ent, to_q):
        return None
    return {
        "from": u_ent["uid"],
        "to": v_ent["uid"],
        "type": etype,
        "actor": actor,
        "from_quote": from_q,
        "to_quote": to_q,
        "why": why,
    }


def _build_seed_needs_buckets(
    seed_ent: dict[str, Any],
    asc_kind: str,
    idx: dict[str, Any],
) -> dict[str, list[_Path]]:
    """Build the 4 fair-share sub-buckets of seed_needs:
      - producers: producers of seed needs + recursive unmet-need chains (inflictors, preservers, named refs)
      - raisers: non-support entities that raise max or preserve/save/count-as-consuming seed needs
      - payoffs: non-support entities that pay off after spending or scale per seed needs
      - supports: fitting supports for seed touching its needs + direct grants & named refs to seed
    """
    by_uid: dict[str, dict[str, Any]] = idx["by_uid"]
    facts_by_uid: dict[str, list[Fact]] = idx["facts_by_uid"]
    by_res_op: dict[tuple[str, str], list[tuple[str, Fact]]] = idx["by_res_op"]
    idf: dict[str, float] = idx["idf"]
    refs_to_skill: dict[str, list[tuple[str, str]]] = idx["refs_to_skill"]
    refs_from_entity: dict[str, list[tuple[str, str]]] = idx["refs_from_entity"]
    granters_by_skill: dict[str, list[tuple[str, Fact]]] = idx["granters_by_skill"]

    seed_uid = seed_ent["uid"]
    seed_facts = facts_by_uid.get(seed_uid, ())
    needed = _seed_needed_resources(seed_facts)

    producers: list[_Path] = []
    raisers: list[_Path] = []
    payoffs: list[_Path] = []
    supports: list[_Path] = []

    seed_q0 = _first_quote(seed_ent)

    # Direct grants to seed and named references to seed go into supports/direct bucket
    if seed_q0 and str(seed_ent.get("kind", "")).startswith("skill:") and seed_ent.get("name"):
        for g_uid, gf in granters_by_skill.get(str(seed_ent["name"]).strip().lower(), ()):
            if g_uid == seed_uid:
                continue
            g_ent = by_uid[g_uid]
            e = _make_edge(seed_ent, g_ent, "grants", "player", seed_q0, gf.quote, f"Skill granted by {g_ent.get('name', g_uid)}")
            if e:
                supports.append(_Path((seed_uid, g_uid), (e,), 9.5 + _kind_bonus(g_ent, asc_kind), False, False, False, True, ("grants",)))

        for m_uid, m_line in refs_to_skill.get(seed_uid, ()):
            if m_uid == seed_uid:
                continue
            m_ent = by_uid[m_uid]
            if not _edge_compatible(seed_ent, m_ent, seed_ent, False, False):
                continue
            e = _make_edge(seed_ent, m_ent, _named_ref_edge_type(m_line), "player", seed_q0, m_line, f"Directly references {seed_ent.get('name', seed_uid)}")
            if e:
                supports.append(_Path((seed_uid, m_uid), (e,), 10.5 + _kind_bonus(m_ent, asc_kind), False, False, False, False, ("named_ref",)))

    # Helper to expand a producer P's own unmet needs D (Point 3) and named references (Point 4)
    def expand_producer_unmet(p_ent: dict[str, Any], e1: dict[str, Any], base_score: float, need_res: str) -> list[_Path]:
        p_uid = p_ent["uid"]
        p_facts = facts_by_uid.get(p_uid, ())
        p_q0 = _first_quote(p_ent)
        chains_out: list[_Path] = []

        # Collect P's own unmet needs (consume/require on D != need_res)
        p_needs: dict[str, Fact] = {}
        for pf in p_facts:
            if pf.op in ("consume", "require") and pf.resource not in (need_res, "ally"):
                if pf.resource == "charge" and is_combat_charge(need_res):
                    continue
                prev = p_needs.get(pf.resource)
                if prev is None or (pf.op == "consume" and prev.op != "consume"):
                    p_needs[pf.resource] = pf

        # 1. Named references to producer P (e.g. Ring Dazer: "Makeone applies Daze on Hit")
        if p_q0:
            for x_uid, x_line in refs_to_skill.get(p_uid, ()):
                if x_uid in (seed_uid, p_uid):
                    continue
                x_ent = by_uid[x_uid]
                if not _edge_compatible(p_ent, x_ent, seed_ent, False, False):
                    continue
                e2 = _make_edge(
                    p_ent, x_ent, _named_ref_edge_type(x_line), "player",
                    p_q0, x_line, f"Directly references producer {p_ent.get('name', p_uid)}",
                )
                if e2:
                    sc = base_score + 11.0 + _kind_bonus(x_ent, asc_kind)
                    chains_out.append(_Path((seed_uid, p_uid, x_uid), (e1, e2), sc, False, False, False, False, (need_res, "named_ref")))

        # 2. For each unmet need D of producer P: inflictors, producers, preservers, count-as-consuming
        for d_res, d_fact in sorted(p_needs.items()):
            d_idf = idf.get(d_res, 2.5)
            d_variants = (d_res, "charge") if is_combat_charge(d_res) else (d_res,)

            # 2a. Preservers & count-as-consuming for D (VERY high priority — build-defining items!)
            for dv in d_variants:
                exact_d = (dv == d_res)
                for x_uid, xf in by_res_op.get((dv, "raise_max"), ()):
                    if x_uid in (seed_uid, p_uid):
                        continue
                    if not is_preserve_or_amplify(xf.quote):
                        continue
                    x_ent = by_uid[x_uid]
                    if not _edge_compatible(p_ent, x_ent, seed_ent, False, False):
                        continue
                    e2 = _make_edge(
                        p_ent, x_ent, "fix", d_fact.actor,
                        d_fact.quote, xf.quote, f"Preserves or counts as consuming {d_res.replace('_', ' ')}",
                    )
                    if e2:
                        disc = 1.0 if exact_d else 0.8
                        sc = base_score + disc * (5.5 + 2.0 * d_idf) + _kind_bonus(x_ent, asc_kind)
                        chains_out.append(_Path((seed_uid, p_uid, x_uid), (e1, e2), sc, False, False, False, False, (need_res, d_res)))

            # 2b. Inflictors & producers of D
            for dv in d_variants:
                exact_d = (dv == d_res)
                disc = 1.0 if exact_d else 0.55
                for op_sup in ("inflict", "produce"):
                    for x_uid, xf in by_res_op.get((dv, op_sup), ()):
                        if x_uid in (seed_uid, p_uid):
                            continue
                        x_ent = by_uid[x_uid]
                        if not _edge_compatible(p_ent, x_ent, seed_ent, False, False):
                            continue
                        e2 = _make_edge(
                            p_ent, x_ent, "feed", d_fact.actor,
                            d_fact.quote, xf.quote, f"Supplies producer's unmet need {d_res.replace('_', ' ')}",
                        )
                        if e2:
                            sc = base_score + disc * (3.5 + 1.8 * d_idf) + _kind_bonus(x_ent, asc_kind)
                            # Extra boost if X also mentions P by name
                            if any(mu == x_uid for mu, _ in refs_to_skill.get(p_uid, ())):
                                sc += 5.0
                            chains_out.append(_Path((seed_uid, p_uid, x_uid), (e1, e2), sc, False, False, False, False, (need_res, d_res)))

                            # 3rd hop: if X directly references a skill Y (e.g. notable naming a skill that inflicts D)
                            for y_uid, x_ref_line in refs_from_entity.get(x_uid, ()):
                                if y_uid in (seed_uid, p_uid, x_uid):
                                    continue
                                y_ent = by_uid[y_uid]
                                y_q0 = _first_quote(y_ent)
                                if not y_q0 or not _edge_compatible(x_ent, y_ent, seed_ent, False, False):
                                    continue
                                e3 = _make_edge(
                                    x_ent, y_ent, _named_ref_edge_type(x_ref_line), "player",
                                    x_ref_line, y_q0, f"Uses skill {y_ent.get('name', y_uid)} to supply {d_res.replace('_', ' ')}",
                                )
                                if e3:
                                    chains_out.append(_Path(
                                        (seed_uid, p_uid, x_uid, y_uid),
                                        (e1, e2, e3),
                                        sc + 2.5,
                                        False, False, False, False,
                                        (need_res, d_res, "named_ref"),
                                    ))

        # Keep top unmet-need expansions per producer so one producer doesn't flood
        chains_out.sort(key=lambda p: (-p.score, p.nodes))
        return chains_out[:6]

    # Build sub-buckets for each needed resource of the seed
    for need_res, seed_f in needed:
        r_idf = idf.get(need_res, 2.5)
        variants = (need_res, "charge") if is_combat_charge(need_res) else (need_res,)

        # --- (a) Producers + Recursive Unmet Needs ---
        prod_best: dict[str, tuple[float, dict[str, Any], dict[str, Any]]] = {}
        for rv in variants:
            exact = (rv == need_res)
            spec_mult = 1.0 if exact else 0.5
            for op_p in ("produce", "inflict"):
                for p_uid, pf in by_res_op.get((rv, op_p), ()):
                    if p_uid == seed_uid:
                        continue
                    p_ent = by_uid[p_uid]
                    if not _edge_compatible(seed_ent, p_ent, seed_ent, False, False):
                        continue
                    # Supports that fit seed are routed to supports sub-bucket (d) too,
                    # unless they are generators; let non-supports lead producers (a), supports in (d)
                    e1 = _make_edge(
                        seed_ent, p_ent, "feed", seed_f.actor,
                        seed_f.quote, pf.quote,
                        f"{op_p}s {need_res.replace('_', ' ')} needed by seed",
                    )
                    if not e1:
                        continue
                    sc = spec_mult * (3.0 + 2.0 * r_idf) + _kind_bonus(p_ent, asc_kind)
                    prev = prod_best.get(p_uid)
                    if prev is None or sc > prev[0]:
                        prod_best[p_uid] = (sc, e1, p_ent)

        # Rank producers and expand unmet needs on top producers
        ranked_prods = sorted(prod_best.values(), key=lambda x: (-x[0], x[2]["uid"]))
        for idx_p, (sc, e1, p_ent) in enumerate(ranked_prods):
            p_uid = p_ent["uid"]
            p_kind = str(p_ent.get("kind", ""))
            if p_kind.startswith("support:"):
                supports.append(_Path((seed_uid, p_uid), (e1,), sc + 1.0, False, False, False, False, (need_res,)))
                continue
            unmet_chains = expand_producer_unmet(p_ent, e1, sc, need_res) if idx_p < 20 else []
            if unmet_chains:
                producers.extend(unmet_chains)
            # Also add the direct 1-hop producer chain
            producers.append(_Path((seed_uid, p_uid), (e1,), sc, False, False, False, False, (need_res,)))

        # --- (b) Raisers & Preservers (non-supports) ---
        raiser_best: dict[str, tuple[float, _Path]] = {}
        for rv in variants:
            exact = (rv == need_res)
            for r_uid, rf in by_res_op.get((rv, "raise_max"), ()):
                if r_uid == seed_uid:
                    continue
                r_ent = by_uid[r_uid]
                if str(r_ent.get("kind", "")).startswith("support:"):
                    continue
                if not _edge_compatible(seed_ent, r_ent, seed_ent, False, False):
                    continue
                preserve = is_preserve_or_amplify(rf.quote)
                spec_mult = 1.0 if exact else (0.78 if preserve else 0.45)
                etype = "fix" if preserve else "scale"
                e = _make_edge(
                    seed_ent, r_ent, etype, seed_f.actor,
                    seed_f.quote, rf.quote,
                    f"Preserves or raises max {need_res.replace('_', ' ')}",
                )
                if not e:
                    continue
                sc = spec_mult * (3.5 + 1.9 * r_idf) + (2.5 if preserve else 0.5) + _kind_bonus(r_ent, asc_kind)
                path = _Path((seed_uid, r_uid), (e,), sc, False, False, False, False, (need_res,))
                prev = raiser_best.get(r_uid)
                if prev is None or sc > prev[0]:
                    raiser_best[r_uid] = (sc, path)
        raisers.extend(p for _, p in raiser_best.values())

        # --- (c) Payoffs after spending / Scalers (non-supports) ---
        payoff_best: dict[str, tuple[float, _Path]] = {}
        for rv in variants:
            exact = (rv == need_res)
            spec_mult = 1.0 if exact else 0.45
            for op_c, etype, bonus in (("payoff_after", "feed", 2.2), ("scale_per", "scale", 1.8)):
                for c_uid, cf in by_res_op.get((rv, op_c), ()):
                    if c_uid == seed_uid:
                        continue
                    c_ent = by_uid[c_uid]
                    if str(c_ent.get("kind", "")).startswith("support:"):
                        continue
                    if not _edge_compatible(seed_ent, c_ent, seed_ent, False, False):
                        continue
                    e = _make_edge(
                        seed_ent, c_ent, etype, seed_f.actor,
                        seed_f.quote, cf.quote,
                        f"Payoff or scaling for spending {need_res.replace('_', ' ')}",
                    )
                    if not e:
                        continue
                    sc = spec_mult * (2.5 + 1.9 * r_idf) + bonus + _kind_bonus(c_ent, asc_kind)
                    path = _Path((seed_uid, c_uid), (e,), sc, False, False, False, False, (need_res,))
                    prev = payoff_best.get(c_uid)
                    if prev is None or sc > prev[0]:
                        payoff_best[c_uid] = (sc, path)
        payoffs.extend(p for _, p in payoff_best.values())

        # --- (d) Supports that fit seed and touch this resource (keep, save, double, boost) ---
        sup_best: dict[str, tuple[float, _Path]] = {}
        for rv in variants:
            exact = (rv == need_res)
            for op_s in ("raise_max", "produce", "payoff_after", "scale_per", "consume", "require"):
                for s_uid, sf in by_res_op.get((rv, op_s), ()):
                    if s_uid == seed_uid:
                        continue
                    s_ent = by_uid[s_uid]
                    if not str(s_ent.get("kind", "")).startswith("support:"):
                        continue
                    if not support_fits_skill(s_ent, seed_ent):
                        continue
                    preserve = is_preserve_or_amplify(sf.quote)
                    # Specific resource beats generic, while preserve/save/double supports stay high!
                    spec_mult = 1.0 if exact else (0.9 if preserve else 0.55)
                    etype = "fix" if preserve else ("feed" if op_s in ("produce", "payoff_after") else "scale")
                    role_bonus = 3.8 if preserve else (2.0 if op_s in ("raise_max", "produce", "payoff_after") else 0.6)
                    e = _make_edge(
                        seed_ent, s_ent, etype, seed_f.actor,
                        seed_f.quote, sf.quote,
                        f"Fitting support touching {need_res.replace('_', ' ')}",
                    )
                    if not e:
                        continue
                    sc = spec_mult * (2.8 + 1.8 * r_idf) + role_bonus + _kind_bonus(s_ent, asc_kind)
                    path = _Path((seed_uid, s_uid), (e,), sc, False, False, False, False, (need_res,))
                    prev = sup_best.get(s_uid)
                    if prev is None or sc > prev[0]:
                        sup_best[s_uid] = (sc, path)
        supports.extend(p for _, p in sup_best.values())

    # If seed has no consume/require needs (e.g. a companion/summon skill), gather
    # fitting supports and direct scalers/raisers for seed's produced resources.
    if not needed:
        produced = [f for f in seed_facts if f.op in ("produce", "inflict") and f.resource != "ally"]
        for pf in produced:
            r_idf = idf.get(pf.resource, 2.0)
            for op2, target_list, etype in (
                ("raise_max", raisers, "scale"),
                ("scale_per", payoffs, "scale"),
                ("payoff_after", payoffs, "feed"),
            ):
                for v_uid, vf in by_res_op.get((pf.resource, op2), ()):
                    if v_uid == seed_uid:
                        continue
                    v_ent = by_uid[v_uid]
                    if not _edge_compatible(seed_ent, v_ent, seed_ent, False, False):
                        continue
                    e = _make_edge(seed_ent, v_ent, etype, pf.actor, pf.quote, vf.quote, f"Scales {pf.resource}")
                    if e:
                        p = _Path((seed_uid, v_uid), (e,), 2.0 + 1.5 * r_idf + _kind_bonus(v_ent, asc_kind), False, False, False, False, (pf.resource,))
                        if str(v_ent.get("kind", "")).startswith("support:"):
                            supports.append(p)
                        else:
                            target_list.append(p)
            for v_uid, vf in by_res_op.get((pf.resource, "require"), ()):
                if v_uid == seed_uid:
                    continue
                v_ent = by_uid[v_uid]
                if not str(v_ent.get("kind", "")).startswith("support:"):
                    continue
                if not support_fits_skill(v_ent, seed_ent):
                    continue
                e = _make_edge(seed_ent, v_ent, "scale", pf.actor, pf.quote, vf.quote, f"Fitting support for {pf.resource}")
                if e:
                    supports.append(_Path((seed_uid, v_uid), (e,), 2.2 + 1.4 * r_idf + _kind_bonus(v_ent, asc_kind), False, False, False, False, (pf.resource,)))

    for lst in (producers, raisers, payoffs, supports):
        lst.sort(key=lambda p: (-p.score, p.nodes))

    return {
        "producers": producers,
        "raisers": raisers,
        "payoffs": payoffs,
        "supports": supports,
    }


def _build_purposeful_ally_chains(
    seed_ent: dict[str, Any],
    asc_kind: str,
    idx: dict[str, Any],
) -> list[_Path]:
    """Build purposeful transfer/ally chains (Point 5).

    Two valid purposes:
      1. Seed IS an ally creator: ally receives something player has (gain_from_player / share)
         and scales/uses it on the ally (e.g. companion -> gain your stat -> per-stat item).
      2. Seed NEEDS resource R: sharing item covering R + ally creator + producer of R the ally
         can use (weapon-unrestricted!), kept together as complete routes.
    Unrelated ally nodes without a purpose are excluded.
    """
    by_uid: dict[str, dict[str, Any]] = idx["by_uid"]
    facts_by_uid: dict[str, list[Fact]] = idx["facts_by_uid"]
    by_res_op: dict[tuple[str, str], list[tuple[str, Fact]]] = idx["by_res_op"]
    idf: dict[str, float] = idx["idf"]
    ally_creator_uids: set[str] = idx["ally_creator_uids"]
    ally_creators: dict[str, list[tuple[str, Fact]]] = idx["ally_creators"]
    ally_transfers: dict[str, list[tuple[str, Fact]]] = idx["ally_transfers"]
    granters_by_skill: dict[str, list[tuple[str, Fact]]] = idx["granters_by_skill"]

    seed_uid = seed_ent["uid"]
    seed_facts = facts_by_uid.get(seed_uid, ())
    out: list[_Path] = []

    # Case 1: Seed itself creates an ally (companion/minion)
    if seed_uid in ally_creator_uids:
        seed_ally_types = [f for f in seed_facts if f.op == "produce" and f.resource in ("companion", "minion")]
        for sf in seed_ally_types:
            for scope in (sf.resource, "ally"):
                exact_bonus = 1.6 if scope == sf.resource else 0.0
                for t_uid, tf in ally_transfers.get(scope, ()):
                    if t_uid == seed_uid or t_uid in ally_creator_uids:
                        continue
                    t_ent = by_uid[t_uid]
                    t_idf = idf.get(tf.resource, 2.5)
                    e1 = _make_edge(
                        seed_ent, t_ent, "transfer", "ally",
                        sf.quote, tf.quote,
                        f"Transfers player {tf.resource.replace('_', ' ')} to {sf.resource}",
                    )
                    if not e1:
                        continue
                    sc1 = 3.5 + exact_bonus + 1.8 * t_idf + _kind_bonus(t_ent, asc_kind)
                    # Add 2-hop payoffs/scalers the ally can equip/use (weapon-unrestricted!)
                    payoff_added = False
                    if tf.op == "gain_from_player":
                        for op2, etype, mult in (("scale_per", "scale", 2.2), ("consume", "transfer", 1.7), ("payoff_after", "transfer", 1.5)):
                            for p_uid, pf in by_res_op.get((tf.resource, op2), ()):
                                if p_uid in (seed_uid, t_uid) or p_uid in ally_creator_uids:
                                    continue
                                p_ent = by_uid[p_uid]
                                if str(p_ent.get("kind", "")).startswith("support:"):
                                    continue
                                e2 = _make_edge(
                                    t_ent, p_ent, etype, "ally",
                                    tf.quote, pf.quote,
                                    f"Ally uses transferred {tf.resource.replace('_', ' ')} for {op2.replace('_', ' ')}",
                                )
                                if e2:
                                    payoff_added = True
                                    sc2 = sc1 + 3.0 + mult * t_idf + _kind_bonus(p_ent, asc_kind)
                                    out.append(_Path((seed_uid, t_uid, p_uid), (e1, e2), sc2, True, True, True, False, (tf.resource,)))
                    elif tf.op == "share":
                        share_res = idx["all_combat_charges"] if tf.resource == "charge" else (tf.resource,)
                        for sr in share_res:
                            sr_idf = idf.get(sr, t_idf)
                            for op2 in ("produce", "consume", "scale_per"):
                                for p_uid, pf in by_res_op.get((sr, op2), ()):
                                    if p_uid in (seed_uid, t_uid) or p_uid in ally_creator_uids:
                                        continue
                                    p_ent = by_uid[p_uid]
                                    if str(p_ent.get("kind", "")).startswith("support:"):
                                        continue
                                    e2 = _make_edge(
                                        t_ent, p_ent, "transfer", "ally",
                                        tf.quote, pf.quote,
                                        f"Ally shares {sr.replace('_', ' ')} with player",
                                    )
                                    if e2:
                                        payoff_added = True
                                        sc2 = sc1 + 2.2 + 1.5 * sr_idf + _kind_bonus(p_ent, asc_kind)
                                        out.append(_Path((seed_uid, t_uid, p_uid), (e1, e2), sc2, True, True, True, False, (sr,)))
                    # Always also include the 1-hop direct transfer (e.g. transfer notable or sharing item)
                    out.append(_Path((seed_uid, t_uid), (e1,), sc1 + (0.0 if payoff_added else 0.5), True, True, True, False, (tf.resource,)))

    # Case 2: Seed needs resource R -> Sharing item(R) + Ally creator (+ asc granter) + Ally producer(R)
    needed = _seed_needed_resources(seed_facts)
    for need_res, seed_f in needed:
        r_idf = idf.get(need_res, 2.5)
        share_lookup = (need_res, "charge") if is_combat_charge(need_res) else (need_res,)
        seen_sharers: set[str] = set()
        for sr in share_lookup:
            for sh_uid, sh_f in by_res_op.get((sr, "share"), ()):
                if sh_uid == seed_uid or sh_uid in seen_sharers:
                    continue
                seen_sharers.add(sh_uid)
                sh_ent = by_uid[sh_uid]
                e_seed_sh = _make_edge(
                    seed_ent, sh_ent, "transfer", "ally",
                    seed_f.quote, sh_f.quote,
                    f"Shares {need_res.replace('_', ' ')} from ally back to player",
                )
                if not e_seed_sh:
                    continue
                base_sh = 4.0 + 1.8 * r_idf + _kind_bonus(sh_ent, asc_kind)

                # Prefer ally creators granted by the chosen ascendancy first!
                creators_ranked: list[tuple[float, str, Fact, tuple[str, Fact] | None]] = []
                seen_cr: set[str] = set()
                for b in ("companion", "minion"):
                    for cr_uid, cr_f in ally_creators.get(b, ()):
                        if cr_uid in (seed_uid, sh_uid) or cr_uid in seen_cr:
                            continue
                        seen_cr.add(cr_uid)
                        cr_ent = by_uid[cr_uid]
                        # Check if our ascendancy grants this ally creator!
                        asc_granter: tuple[str, Fact] | None = None
                        if cr_ent.get("name"):
                            for g_uid, gf in granters_by_skill.get(str(cr_ent["name"]).strip().lower(), ()):
                                if by_uid[g_uid].get("kind") == asc_kind:
                                    asc_granter = (g_uid, gf)
                                    break
                        cr_bonus = 6.0 if asc_granter else (1.5 if b == "companion" else 0.5)
                        creators_ranked.append((cr_bonus + _kind_bonus(cr_ent, asc_kind), cr_uid, cr_f, asc_granter))

                creators_ranked.sort(key=lambda x: (-x[0], x[1]))
                for cr_bonus, cr_uid, cr_f, asc_granter in creators_ranked[:5]:
                    cr_ent = by_uid[cr_uid]
                    e_sh_cr = _make_edge(
                        sh_ent, cr_ent, "transfer", "ally",
                        sh_f.quote, cr_f.quote,
                        f"Ally from {cr_ent.get('name', cr_uid)} shares {need_res.replace('_', ' ')}",
                    )
                    if not e_sh_cr:
                        continue
                    if asc_granter:
                        g_uid, gf = asc_granter
                        g_ent = by_uid[g_uid]
                        cr_q0 = _first_quote(cr_ent)
                        e_cr_g = _make_edge(
                            cr_ent, g_ent, "grants", "player",
                            cr_q0, gf.quote,
                            f"Ascendancy grants ally skill {cr_ent.get('name', cr_uid)}",
                        )
                        if e_cr_g:
                            out.append(_Path(
                                (seed_uid, sh_uid, cr_uid, g_uid),
                                (e_seed_sh, e_sh_cr, e_cr_g),
                                base_sh + cr_bonus + 4.0,
                                True, True, True, True,
                                (need_res, "grants"),
                            ))
                    out.append(_Path(
                        (seed_uid, sh_uid, cr_uid),
                        (e_seed_sh, e_sh_cr),
                        base_sh + cr_bonus,
                        True, True, True, False,
                        (need_res,),
                    ))

                # Ally-usable producers of need_res (weapon-unrestricted, e.g. skills an ally can socket!)
                prod_variants = (need_res, "charge") if is_combat_charge(need_res) else (need_res,)
                prods_added = 0
                for pv in prod_variants:
                    spec = 1.0 if pv == need_res else 0.55
                    for p_uid, pf in by_res_op.get((pv, "produce"), ()):
                        if p_uid in (seed_uid, sh_uid) or p_uid in ally_creator_uids:
                            continue
                        p_ent = by_uid[p_uid]
                        if str(p_ent.get("kind", "")).startswith("support:"):
                            continue
                        e_sh_p = _make_edge(
                            sh_ent, p_ent, "transfer", "ally",
                            sh_f.quote, pf.quote,
                            f"Ally uses {p_ent.get('name', p_uid)} to generate {need_res.replace('_', ' ')} and share it",
                        )
                        if e_sh_p:
                            # Bonus when weapon does NOT fit player (ally-only route!)
                            ally_only_bonus = 1.6 if not weapon_fits_seed(p_ent, seed_ent) else 0.3
                            out.append(_Path(
                                (seed_uid, sh_uid, p_uid),
                                (e_seed_sh, e_sh_p),
                                base_sh + spec * (2.5 + 1.5 * r_idf) + ally_only_bonus + _kind_bonus(p_ent, asc_kind),
                                True, False, True, False,
                                (need_res,),
                            ))
                            prods_added += 1
                            if prods_added >= 6:
                                break
                    if prods_added >= 6:
                        break

    out.sort(key=lambda p: (-p.score, p.nodes))
    return out


def _beam_search(
    start_uids: Sequence[str],
    get_neighbors: Any,
    ally_creator_uids: set[str],
    max_hops: int = 3,
    beam_width: int = 36,
    transfer_reserve: int = 10,
    grants_reserve: int = 8,
) -> list[_Path]:
    frontier: list[_Path] = [
        _Path(
            nodes=(u,),
            edges=(),
            score=0.0,
            ally_mode=False,
            has_ally_creator=(u in ally_creator_uids),
            has_transfer=False,
            has_grants=False,
            resources=(),
        )
        for u in start_uids
    ]
    collected: list[_Path] = []

    for _hop in range(max_hops):
        next_cands: list[_Path] = []
        for path in frontier:
            u = path.nodes[-1]
            visited = set(path.nodes)
            prev_res = path.resources[-1] if path.resources else None
            for edge_score, edge, next_ally, res_tag in get_neighbors(u, path.ally_mode):
                v = edge["to"]
                if v in visited:
                    continue
                if path.has_ally_creator and edge["type"] == "transfer" and v in ally_creator_uids:
                    continue
                step_score = edge_score * (1.12 if prev_res and res_tag != prev_res else 1.0)
                if prev_res and res_tag == prev_res and edge["type"] not in ("transfer", "grants", "scale", "fix"):
                    step_score *= 0.72
                next_cands.append(
                    _Path(
                        nodes=path.nodes + (v,),
                        edges=path.edges + (edge,),
                        score=path.score + step_score,
                        ally_mode=path.ally_mode or next_ally,
                        has_ally_creator=path.has_ally_creator or (v in ally_creator_uids),
                        has_transfer=path.has_transfer or edge["type"] == "transfer",
                        has_grants=path.has_grants or edge["type"] == "grants",
                        resources=path.resources + (res_tag,),
                    )
                )

        if not next_cands:
            break

        next_cands.sort(key=lambda p: (-p.score, p.nodes))

        selected: list[_Path] = []
        seen_paths: set[tuple[str, ...]] = set()
        end_counts: Counter[str] = Counter()

        def try_add(p: _Path, max_per_end: int) -> bool:
            if p.nodes in seen_paths or end_counts[p.nodes[-1]] >= max_per_end:
                return False
            seen_paths.add(p.nodes)
            end_counts[p.nodes[-1]] += 1
            selected.append(p)
            return True

        t_added = 0
        for p in next_cands:
            if p.has_transfer and t_added < transfer_reserve:
                if try_add(p, max_per_end=2):
                    t_added += 1

        g_added = 0
        for p in next_cands:
            if p.has_grants and g_added < grants_reserve:
                if try_add(p, max_per_end=2):
                    g_added += 1

        for p in next_cands:
            if len(selected) >= beam_width:
                break
            try_add(p, max_per_end=2)

        collected.extend(selected)
        frontier = selected

    return collected


def _join_beams(
    seed_uid: str,
    asc_uids: Sequence[str],
    seed_paths: Sequence[_Path],
    asc_paths: Sequence[_Path],
) -> list[_Path]:
    seed_zero = [_Path((seed_uid,), (), 0.0, False, False, False, False, ())]
    asc_zero = [_Path((u,), (), 0.0, False, False, False, False, ()) for u in asc_uids]

    seed_by_end: dict[str, list[_Path]] = defaultdict(list)
    for p in list(seed_zero) + list(seed_paths):
        lst = seed_by_end[p.nodes[-1]]
        if len(lst) < 3:
            lst.append(p)

    asc_by_end: dict[str, list[_Path]] = defaultdict(list)
    for p in list(asc_zero) + list(asc_paths):
        lst = asc_by_end[p.nodes[-1]]
        if len(lst) < 3:
            lst.append(p)

    joined: list[_Path] = []
    for meeting in sorted(set(seed_by_end) & set(asc_by_end)):
        for sp in seed_by_end[meeting]:
            s_set = set(sp.nodes)
            for ap in asc_by_end[meeting]:
                tail_nodes = tuple(reversed(ap.nodes[:-1]))
                if not tail_nodes and len(sp.nodes) == 1:
                    continue
                if any(n in s_set for n in tail_nodes):
                    continue
                total_edges = len(sp.edges) + len(ap.edges)
                if total_edges == 0 or total_edges > 4:
                    continue
                rev_edges = tuple(_reverse_edge(e) for e in reversed(ap.edges))
                joined.append(
                    _Path(
                        nodes=sp.nodes + tail_nodes,
                        edges=sp.edges + rev_edges,
                        score=sp.score + ap.score + 4.5,
                        ally_mode=sp.ally_mode or ap.ally_mode,
                        has_ally_creator=sp.has_ally_creator or ap.has_ally_creator,
                        has_transfer=sp.has_transfer or ap.has_transfer,
                        has_grants=sp.has_grants or ap.has_grants,
                        resources=sp.resources + tuple(reversed(ap.resources)),
                    )
                )

    joined.sort(key=lambda p: (-p.score, p.nodes))
    return joined


def _dedup_paths(paths: Sequence[_Path]) -> list[_Path]:
    best: dict[frozenset[str], _Path] = {}
    for p in paths:
        if len(p.nodes) < 2 or len(p.edges) != len(p.nodes) - 1:
            continue
        ns = frozenset(p.nodes)
        cur = best.get(ns)
        if cur is None or (p.score, p.nodes) > (cur.score, cur.nodes):
            best[ns] = p
    out = list(best.values())
    out.sort(key=lambda p: (-p.score / (max(len(p.edges), 1) ** 0.55), p.nodes))
    return out


def build_pack(
    entities: Sequence[dict[str, Any]],
    seed: str,
    ascendancy: str,
    limit: int = 120,
) -> dict[str, Any]:
    """Build a bounded evidence pack using distinct-entity budgets across four buckets."""
    if limit < 1:
        raise ValueError("limit must be >= 1")

    seed_ent = _resolve_seed(entities, seed)
    seed_uid = seed_ent["uid"]
    asc_name = _resolve_ascendancy(entities, ascendancy)
    asc_kind = f"asc:{asc_name}"

    filtered = [
        e for e in entities
        if not str(e.get("kind", "")).startswith("asc:") or e.get("kind") == asc_kind
    ]
    collapsed = collapse_support_tiers(filtered)
    eligible = [
        e for e in collapsed
        if e["uid"] == seed_uid or bool(entity_quotable_strings(e))
    ]
    if not any(e["uid"] == seed_uid for e in eligible):
        eligible.append(seed_ent)

    idx = _build_graph_index(eligible, seed_ent, asc_kind)
    by_uid: dict[str, dict[str, Any]] = idx["by_uid"]
    facts_by_uid: dict[str, list[Fact]] = idx["facts_by_uid"]
    get_neighbors = idx["get_neighbors"]
    ally_creator_uids: set[str] = idx["ally_creator_uids"]

    asc_uids = sorted(
        e["uid"] for e in eligible
        if e.get("kind") == asc_kind and (facts_by_uid.get(e["uid"]) or e["uid"] == seed_uid)
    )

    # 1. Structured bucket pools
    needs_sub = _build_seed_needs_buckets(seed_ent, asc_kind, idx)
    ally_pool = _dedup_paths(_build_purposeful_ally_chains(seed_ent, asc_kind, idx))

    # 2. Beam searches up to 3 hops from seed AND ascendancy nodes, joining both
    seed_paths = _beam_search([seed_uid], get_neighbors, ally_creator_uids, max_hops=3)
    asc_paths = _beam_search(asc_uids, get_neighbors, ally_creator_uids, max_hops=3, beam_width=28, transfer_reserve=8, grants_reserve=8)
    joined_paths = _join_beams(seed_uid, asc_uids, seed_paths, asc_paths)

    # Ascendancy bucket: joined seed<->asc bridge chains first, then purposeful asc-rooted chains.
    # For non-ally seeds, filter out unrelated ally-transfer asc chains that don't touch seed needs.
    seed_needed_res = {r for r, _ in _seed_needed_resources(facts_by_uid.get(seed_uid, ()))}
    seed_is_ally = seed_uid in ally_creator_uids

    def _is_purposeful_chain(p: _Path) -> bool:
        if not p.has_transfer:
            return True
        if seed_is_ally and seed_uid in p.nodes:
            return True
        # Transfer chain for a non-ally seed must touch a resource the seed needs
        if seed_needed_res and any(
            r in seed_needed_res or (r == "charge" and any(is_combat_charge(sr) for sr in seed_needed_res))
            for r in p.resources
        ):
            return True
        return False

    asc_pool = _dedup_paths(
        [p for p in joined_paths if _is_purposeful_chain(p)]
        + [p for p in asc_paths if not p.has_transfer or seed_is_ally]
    )

    # Surprising rest bucket: remaining 2-3 hop seed beam chains (excluding unpurposeful transfers)
    rest_pool = _dedup_paths(
        [p for p in seed_paths if _is_purposeful_chain(p)]
    )

    # 3. Packing state with hard hub cap (Point 6) and whole-chain enforcement
    selected_uids: list[str] = [seed_uid]
    selected_uid_set: set[str] = {seed_uid}
    selected_chains: list[dict[str, Any]] = []
    used_nodesets: set[frozenset[str]] = set()
    node_chain_count: Counter[str] = Counter()

    def can_add_chain(p: _Path, budget_left: int, allow_zero_new: bool = False) -> tuple[bool, int]:
        ns = frozenset(p.nodes)
        if ns in used_nodesets:
            return False, 0
        # Enforce hub frequency cap on every non-seed entity
        for u in p.nodes:
            if u != seed_uid and node_chain_count[u] >= MAX_HUB_CHAINS:
                return False, 0
        new_count = sum(1 for u in p.nodes if u not in selected_uid_set)
        if not allow_zero_new and new_count == 0:
            return False, 0
        if new_count > budget_left or len(selected_uid_set) + new_count > limit:
            return False, 0
        return True, new_count

    def commit_chain(p: _Path) -> int:
        ns = frozenset(p.nodes)
        used_nodesets.add(ns)
        added = 0
        for u in p.nodes:
            if u not in selected_uid_set:
                selected_uid_set.add(u)
                selected_uids.append(u)
                added += 1
            if u != seed_uid:
                node_chain_count[u] += 1
        selected_chains.append({
            "nodes": list(p.nodes),
            "edges": [dict(e) for e in p.edges],
            "score": round(p.score, 3),
        })
        return added

    def pack_from_list(pool: list[_Path], max_new_entities: int, allow_zero_new: bool = False) -> int:
        used = 0
        if max_new_entities <= 0 and not allow_zero_new:
            return 0
        for p in pool:
            budget_left = max_new_entities - used
            ok, new_cnt = can_add_chain(p, budget_left, allow_zero_new=allow_zero_new)
            if ok:
                used += commit_chain(p)
                if not allow_zero_new and used >= max_new_entities:
                    break
                if len(selected_uid_set) >= limit:
                    break
        return used

    # Fair-share packing inside seed_needs across (a) producers, (b) raisers, (c) payoffs, (d) supports
    sub_lists = {k: _dedup_paths(v) for k, v in needs_sub.items()}
    sub_order = ("producers", "raisers", "payoffs", "supports")
    sub_weights = {"producers": 0.45, "raisers": 0.18, "payoffs": 0.20, "supports": 0.17}

    def pack_seed_needs(max_new: int) -> int:
        if max_new <= 0:
            return 0
        used = 0
        # Round 1: guarantee fair share — at least 1 chain from each non-empty sub-category first!
        for sub_k in sub_order:
            if used >= max_new or len(selected_uid_set) >= limit:
                break
            for p in sub_lists[sub_k]:
                ok, _ = can_add_chain(p, max_new - used)
                if ok:
                    used += commit_chain(p)
                    break

        # Round 2: proportional shares per sub-category
        sub_used: Counter[str] = Counter()
        for sub_k in sub_order:
            target = max(1, round(max_new * sub_weights[sub_k]))
            while sub_used[sub_k] < target and used < max_new and len(selected_uid_set) < limit:
                picked = False
                for p in sub_lists[sub_k]:
                    ok, _ = can_add_chain(p, min(max_new - used, target - sub_used[sub_k]))
                    if ok:
                        added = commit_chain(p)
                        used += added
                        sub_used[sub_k] += added
                        picked = True
                        break
                if not picked:
                    break

        # Round 3: internal spillover across sub-categories within seed_needs budget
        while used < max_new and len(selected_uid_set) < limit:
            progressed = False
            for sub_k in sub_order:
                if used >= max_new or len(selected_uid_set) >= limit:
                    break
                for p in sub_lists[sub_k]:
                    ok, _ = can_add_chain(p, max_new - used)
                    if ok:
                        used += commit_chain(p)
                        progressed = True
                        break
            if not progressed:
                break
        return used

    # Distinct-entity budgets: ~45% seed needs, ~25% transfer/ally, ~20% ascendancy, ~10% surprising rest
    avail = max(0, limit - 1)
    b_needs = round(avail * 0.45)
    b_transfer = round(avail * 0.25)
    b_asc = round(avail * 0.20)
    b_rest = max(0, avail - b_needs - b_transfer - b_asc)

    # Pass 1: allocate each bucket up to its distinct-entity budget
    pack_seed_needs(b_needs)
    pack_from_list(ally_pool, b_transfer)
    pack_from_list(asc_pool, b_asc)
    pack_from_list(rest_pool, b_rest)

    # Pass 2: unused budget flows on across buckets until limit is reached
    if len(selected_uid_set) < limit:
        pack_seed_needs(limit - len(selected_uid_set))
    if len(selected_uid_set) < limit:
        pack_from_list(ally_pool, limit - len(selected_uid_set))
    if len(selected_uid_set) < limit:
        pack_from_list(asc_pool, limit - len(selected_uid_set))
    if len(selected_uid_set) < limit:
        pack_from_list(rest_pool, limit - len(selected_uid_set))

    # Pass 3: add high-value zero-new-node bridge/transfer chains (e.g. connecting already-selected
    # sharing item + ally producer + seed) while strictly obeying MAX_HUB_CHAINS.
    if len(selected_chains) < max(24, limit // 2):
        pack_from_list(ally_pool, 0, allow_zero_new=True)
        pack_from_list(asc_pool, 0, allow_zero_new=True)

    return {
        "seed": seed_uid,
        "ascendancy": asc_name,
        "entities": [by_uid[u] for u in selected_uids],
        "chains": selected_chains,
    }
