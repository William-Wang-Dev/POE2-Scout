"""Load scout.db and measurement inputs (pieces.jsonl, c-<id>.json, ablate.jsonl)."""

from __future__ import annotations

from collections import defaultdict
from contextlib import closing
import json
import math
from pathlib import Path
import sqlite3
from statistics import median
from typing import Any, Iterable

from scout.facts import extract_facts, extract_profile
from .models import BuildMeta, Catalog, EntityInfo, FactRecord, LoadResult, PieceObs

# Fallback PoE2 ascendancy -> base class map when class is omitted in input rows & DB.
ASCENDANCY_TO_CLASS: dict[str, str] = {
    "Deadeye": "Ranger",
    "Pathfinder": "Ranger",
    "Infernalist": "Witch",
    "Blood Mage": "Witch",
    "Lich": "Witch",
    "Stormweaver": "Sorceress",
    "Chronomancer": "Sorceress",
    "Disciple of Varashta": "Sorceress",
    "Invoker": "Monk",
    "Acolyte of Chayula": "Monk",
    "Martial Artist": "Monk",
    "Witchhunter": "Mercenary",
    "Gemling Legionnaire": "Mercenary",
    "Tactician": "Mercenary",
    "Titan": "Warrior",
    "Warbringer": "Warrior",
    "Smith of Kitava": "Warrior",
    "Amazon": "Huntress",
    "Ritualist": "Huntress",
    "Oracle": "Druid",
    "Shaman": "Druid",
    "Assassin": "Shadow",
    "Infiltrator": "Shadow",
    "Knight": "Templar",
    "Master at Arms": "Duelist",
    "Spirit Walker": "Marauder",
}

_RATIO_FLOOR = 1e-9
_DELIVERY_ORDER = (
    "projectile",
    "melee",
    "slam",
    "strike",
    "dot",
    "minion",
    "companion",
    "totem",
    "trap",
    "area",
    "channel",
    "attack",
    "spell",
)
_ELEMENT_ORDER = ("fire", "cold", "lightning", "chaos", "physical")


def kind_family(kind: str) -> str:
    if not kind:
        return "other"
    return kind.split(":", 1)[0].strip().lower() or "other"


def _is_finite(val: Any) -> bool:
    return isinstance(val, (int, float)) and not isinstance(val, bool) and math.isfinite(val)


def _as_float(val: Any) -> float | None:
    if _is_finite(val):
        return float(val)
    return None


def _as_bool(val: Any) -> bool | None:
    if isinstance(val, bool):
        return val
    if isinstance(val, (int, float)) and not isinstance(val, bool) and val in (0, 1):
        return bool(val)
    if isinstance(val, str):
        low = val.strip().lower()
        if low in ("true", "1", "yes"):
            return True
        if low in ("false", "0", "no"):
            return False
    return None


def _clean_str(val: Any) -> str:
    if val is None:
        return ""
    return str(val).strip()


def load_catalog(db_path: Path | None) -> Catalog:
    """Load entity, fact, build, and build_piece tables from scout.db (read-only)."""
    cat = Catalog()
    if db_path is None:
        cat.notes.append("no database path supplied; entity text, facts, and ladder usage unavailable")
        return cat
    if not db_path.is_file():
        cat.notes.append(f"database not found: {db_path}")
        return cat

    uri = db_path.resolve().as_uri() + "?mode=ro"
    try:
        conn = sqlite3.connect(uri, uri=True)
    except sqlite3.Error as exc:
        cat.notes.append(f"could not open database {db_path}: {exc}")
        return cat

    with closing(conn):
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if "entity" in tables:
            for uid, kind, name, text_json, raw_json in conn.execute(
                "SELECT uid, kind, name, text, raw FROM entity ORDER BY uid"
            ):
                raw: dict[str, Any] = {}
                if raw_json:
                    try:
                        parsed = json.loads(raw_json)
                        if isinstance(parsed, dict):
                            raw = parsed
                    except json.JSONDecodeError:
                        pass
                text_list: list[str] = []
                if text_json:
                    try:
                        parsed_t = json.loads(text_json)
                        if isinstance(parsed_t, list):
                            text_list = [str(x) for x in parsed_t if isinstance(x, str)]
                    except json.JSONDecodeError:
                        pass
                if not text_list and isinstance(raw.get("text"), list):
                    text_list = [str(x) for x in raw["text"] if isinstance(x, str)]

                stats_list = [str(x) for x in (raw.get("stats") or ()) if isinstance(x, str)]
                types_list = [str(x) for x in (raw.get("types") or ()) if isinstance(x, str)]
                skill_id = _clean_str(raw.get("id")) or None
                profile_src = {
                    "kind": kind or "",
                    "name": name or "",
                    "text": text_list,
                    "types": types_list,
                    "weapons": raw.get("weapons") or (),
                }
                prof = extract_profile(profile_src)
                info = EntityInfo(
                    uid=str(uid),
                    kind=str(kind or ""),
                    name=str(name or uid),
                    text=tuple(text_list),
                    stats=tuple(stats_list),
                    types=tuple(types_list),
                    skill_id=skill_id,
                    elements=prof.elements,
                    delivery=prof.delivery,
                )
                cat.entities[info.uid] = info
                if skill_id:
                    cat.by_skill_id.setdefault(skill_id, info.uid)
                low_name = info.name.lower()
                cat.by_name_family.setdefault((low_name, kind_family(info.kind)), info.uid)
                cat.by_name.setdefault(low_name, info.uid)

        if "fact" in tables:
            facts: dict[str, list[FactRecord]] = defaultdict(list)
            for uid, actor, op, resource, quote in conn.execute(
                "SELECT uid, actor, op, resource, quote FROM fact ORDER BY uid, op, resource, quote"
            ):
                facts[str(uid)].append(
                    FactRecord(
                        uid=str(uid),
                        actor=str(actor or ""),
                        op=str(op or ""),
                        resource=str(resource or ""),
                        quote=str(quote or ""),
                    )
                )
            cat.facts_by_uid = dict(facts)
        elif cat.entities:
            facts = defaultdict(list)
            for info in cat.entities.values():
                ent_dict = {
                    "kind": info.kind,
                    "name": info.name,
                    "text": list(info.text),
                    "types": list(info.types),
                }
                for f in extract_facts(ent_dict):
                    facts[info.uid].append(
                        FactRecord(
                            uid=info.uid,
                            actor=f.actor,
                            op=f.op,
                            resource=f.resource,
                            quote=f.quote,
                        )
                    )
            cat.facts_by_uid = dict(facts)

        if "build" in tables:
            for bid, cls_name, asc, level, main_skill in conn.execute(
                "SELECT id, class, ascendancy, level, main_skill FROM build ORDER BY id"
            ):
                asc_s = _clean_str(asc)
                cls_s = _clean_str(cls_name) or ASCENDANCY_TO_CLASS.get(asc_s, "")
                cat.builds[str(bid)] = BuildMeta(
                    build_id=str(bid),
                    char_class=cls_s,
                    ascendancy=asc_s,
                    main_skill=_clean_str(main_skill),
                    level=int(level) if level is not None else 0,
                )

        if "build" in tables and "build_piece" in tables and cat.builds:
            cat.ladder_total_builds = len(cat.builds)
            by_cls: dict[str, int] = defaultdict(int)
            for b in cat.builds.values():
                if b.char_class:
                    by_cls[b.char_class] += 1
            cat.ladder_builds_by_class = dict(by_cls)

            piece_builds: dict[str, int] = defaultdict(int)
            piece_cls: dict[tuple[str, str], int] = defaultdict(int)
            for bid, uid in conn.execute("SELECT build_id, uid FROM build_piece"):
                bid_s = str(bid)
                uid_s = str(uid)
                if bid_s not in cat.builds:
                    continue
                piece_builds[uid_s] += 1
                cls_s = cat.builds[bid_s].char_class
                if cls_s:
                    piece_cls[(uid_s, cls_s)] += 1
            cat.ladder_piece_builds = dict(piece_builds)
            cat.ladder_piece_by_class = dict(piece_cls)

    return cat


def _resolve_uid(
    cat: Catalog,
    uid: str | None = None,
    skill_id: str | None = None,
    name: str | None = None,
    family: str | None = None,
) -> str:
    if uid and uid in cat.entities:
        return uid
    if skill_id and skill_id in cat.by_skill_id:
        return cat.by_skill_id[skill_id]
    if uid and uid in cat.by_skill_id:
        return cat.by_skill_id[uid]
    if name:
        low = name.strip().lower()
        if family and (low, family) in cat.by_name_family:
            return cat.by_name_family[(low, family)]
        if low in cat.by_name:
            return cat.by_name[low]
    if uid:
        return uid
    if skill_id:
        return skill_id
    if name:
        return f"{family or 'piece'}/{name.strip()}"
    return ""


def _infer_delivery_and_damage(
    cat: Catalog,
    skill_name: str,
    piece_uid: str,
    row_delivery: str = "",
    row_damage: str = "",
) -> tuple[str, str]:
    delivery = row_delivery.strip().lower()
    damage_type = row_damage.strip().lower()

    skill_ent: EntityInfo | None = None
    if skill_name:
        sk_uid = cat.by_name_family.get((skill_name.lower(), "skill")) or cat.by_name.get(skill_name.lower())
        if sk_uid:
            skill_ent = cat.entities.get(sk_uid)
    piece_ent = cat.entities.get(piece_uid)

    if not delivery:
        for ent in (skill_ent, piece_ent):
            if ent and ent.delivery:
                for tag in _DELIVERY_ORDER:
                    if tag in ent.delivery:
                        delivery = tag
                        break
                if delivery:
                    break
                delivery = sorted(ent.delivery)[0]
                break

    if not damage_type:
        for ent in (skill_ent, piece_ent):
            if ent and ent.elements:
                ordered = [el for el in _ELEMENT_ORDER if el in ent.elements]
                if len(ordered) == 1:
                    damage_type = ordered[0]
                elif set(ordered) >= {"fire", "cold", "lightning"}:
                    damage_type = "elemental"
                elif ordered:
                    damage_type = "/".join(ordered[:2])
                break

    return delivery, damage_type


def _discover_files(paths: Iterable[Path]) -> tuple[list[Path], list[str]]:
    """Expand directories into deterministic sorted list of input files."""
    files: list[Path] = []
    seen: set[Path] = set()
    notes: list[str] = []
    for raw_p in paths:
        p = Path(raw_p)
        if not p.exists():
            notes.append(f"missing input path skipped: {p}")
            continue
        if p.is_file():
            rp = p.resolve()
            if rp not in seen:
                seen.add(rp)
                files.append(p)
        elif p.is_dir():
            found_any = False
            for child in sorted(p.rglob("*")):
                if not child.is_file():
                    continue
                if child.name.startswith(".") or child.suffix == ".tmp":
                    continue
                if child.suffix.lower() not in (".json", ".jsonl"):
                    continue
                rp = child.resolve()
                if rp not in seen:
                    seen.add(rp)
                    files.append(child)
                    found_any = True
            if not found_any:
                notes.append(f"empty input directory skipped: {p}")
    files.sort(key=lambda x: str(x))
    return files, notes


def _parse_piece_row(row: dict[str, Any], cat: Catalog) -> _RawObs | None:
    build = _clean_str(row.get("build") or row.get("id"))
    if not build:
        return None
    raw_uid = _clean_str(row.get("uid"))
    raw_name = _clean_str(row.get("name"))
    raw_kind = _clean_str(row.get("kind"))
    fam = kind_family(raw_kind) if raw_kind else None
    uid = _resolve_uid(cat, uid=raw_uid or None, name=raw_name or None, family=fam)
    if not uid:
        return None

    gain_u = _as_float(row.get("gain_u"))
    gain_dps = _as_float(row.get("gain_dps"))
    gain_surv = _as_float(row.get("gain_survival"))
    if gain_u is None:
        if gain_dps is not None and gain_surv is not None:
            gain_u = 0.5 * gain_dps + 0.5 * gain_surv
        elif gain_dps is not None:
            gain_u = gain_dps
        else:
            return None

    expert_val = _as_bool(row.get("expert"))
    expert = bool(expert_val) if expert_val is not None else False

    bmeta = cat.builds.get(build)
    ent = cat.entities.get(uid)

    asc = _clean_str(row.get("ascendancy")) or (bmeta.ascendancy if bmeta else "")
    cls_name = (
        _clean_str(row.get("class") or row.get("char_class"))
        or (bmeta.char_class if bmeta else "")
        or ASCENDANCY_TO_CLASS.get(asc, "")
    )
    skill = _clean_str(row.get("skill")) or (bmeta.main_skill if bmeta else "")
    name = raw_name or (ent.name if ent else uid)
    kind = raw_kind or (ent.kind if ent else "")
    slot = _clean_str(row.get("slot")) or (kind.split(":", 1)[1] if ":" in kind else kind)
    points = _as_float(row.get("points"))
    delivery, damage_type = _infer_delivery_and_damage(
        cat,
        skill,
        uid,
        _clean_str(row.get("delivery")),
        _clean_str(row.get("damage_type")),
    )

    return _RawObs(
        build=build,
        uid=uid,
        name=name,
        kind=kind,
        char_class=cls_name,
        ascendancy=asc,
        skill=skill,
        delivery=delivery,
        damage_type=damage_type,
        slot=slot,
        points=points,
        gain_u=gain_u,
        gain_dps=gain_dps,
        gain_survival=gain_surv,
        expert=expert,
        source="pieces",
        mode="strict",
        pick_rate=None,
        review_quotes=(),
    )


def _parse_ablate_row(row: dict[str, Any], cat: Catalog) -> _RawObs | None:
    if row.get("error"):
        return None
    build = _clean_str(row.get("id") or row.get("build"))
    raw_uid = _clean_str(row.get("uid"))
    if not build or not raw_uid:
        return None

    ratios: dict[str, float] = {}
    for k in ("dps_ratio", "ehp_ratio", "phys_hit_ratio", "ele_hit_ratio"):
        v = _as_float(row.get(k))
        if v is None or v < 0.0:
            return None
        ratios[k] = v

    uid = _resolve_uid(cat, uid=raw_uid)
    ent = cat.entities.get(uid)
    bmeta = cat.builds.get(build)
    name = ent.name if ent else uid
    kind = _clean_str(row.get("kind")) or (ent.kind if ent else "")
    skill = bmeta.main_skill if bmeta else ""

    # Removing the main skill gem itself zeros out DPS by definition; exclude self-ablation.
    if (
        ratios["dps_ratio"] == 0.0
        and kind.startswith("skill:")
        and skill
        and name.lower() == skill.lower()
    ):
        return None

    gain_dps = -math.log(max(ratios["dps_ratio"], _RATIO_FLOOR))
    gain_surv = max(
        -math.log(max(ratios["ehp_ratio"], _RATIO_FLOOR)),
        -math.log(max(ratios["phys_hit_ratio"], _RATIO_FLOOR)),
        -math.log(max(ratios["ele_hit_ratio"], _RATIO_FLOOR)),
    )
    # Clamp extreme single-piece collapses (e.g. broken build) to keep log-gain well-behaved.
    gain_dps = max(-5.0, min(5.0, gain_dps))
    gain_surv = max(-5.0, min(5.0, gain_surv))
    gain_u = 0.5 * gain_dps + 0.5 * gain_surv

    asc = _clean_str(row.get("ascendancy")) or (bmeta.ascendancy if bmeta else "")
    cls_name = (
        _clean_str(row.get("class"))
        or (bmeta.char_class if bmeta else "")
        or ASCENDANCY_TO_CLASS.get(asc, "")
    )
    delivery, damage_type = _infer_delivery_and_damage(cat, skill, uid)
    mode = _clean_str(row.get("mode")) or "strict"
    slot = kind.split(":", 1)[1] if ":" in kind else kind

    return _RawObs(
        build=build,
        uid=uid,
        name=name,
        kind=kind,
        char_class=cls_name,
        ascendancy=asc,
        skill=skill,
        delivery=delivery,
        damage_type=damage_type,
        slot=slot,
        points=None,
        gain_u=gain_u,
        gain_dps=gain_dps,
        gain_survival=gain_surv,
        expert=True,  # Every ablated piece is equipped/allocated in that expert build.
        source="ablate",
        mode=mode,
        pick_rate=None,
        review_quotes=(),
    )


def _final_checkpoint(curve: dict[str, Any]) -> dict[str, Any] | None:
    if not isinstance(curve, dict) or not curve:
        return None
    best_k = None
    best_num = -1
    for k in curve:
        try:
            num = int(k)
        except (TypeError, ValueError):
            continue
        if num >= best_num:
            best_num = num
            best_k = k
    if best_k is None:
        return None
    pt = curve[best_k]
    return pt if isinstance(pt, dict) else None


def _parse_race_doc(doc: dict[str, Any], cat: Catalog) -> list[_RawObs]:
    """Convert a Test C race result file c-<id>.json into per-support observations."""
    if doc.get("skip"):
        return []
    runs = doc.get("runs")
    if not isinstance(runs, list) or not runs:
        return []
    build = _clean_str(doc.get("id") or doc.get("build"))
    if not build:
        return []

    bmeta = cat.builds.get(build)
    asc = _clean_str(doc.get("ascendancy")) or (bmeta.ascendancy if bmeta else "")
    cls_name = (
        _clean_str(doc.get("class"))
        or (bmeta.char_class if bmeta else "")
        or ASCENDANCY_TO_CLASS.get(asc, "")
    )
    orig = doc.get("original") if isinstance(doc.get("original"), dict) else {}
    skill = _clean_str(doc.get("skill") or orig.get("skill")) or (bmeta.main_skill if bmeta else "")
    orig_delivery = _clean_str(orig.get("delivery"))

    # Prefer model-driven optimizers (local, fixed); fall back to any non-random/non-popular run.
    model_runs = [r for r in runs if isinstance(r, dict) and r.get("method") in ("local", "fixed")]
    if not model_runs:
        model_runs = [
            r for r in runs if isinstance(r, dict) and r.get("method") not in ("random", "popular")
        ]
    if not model_runs:
        return []

    # Resolve expert support names -> uids
    expert_uids: set[str] = set()
    name_hint: dict[str, str] = {}
    for exp_name in doc.get("expert") or ():
        if not isinstance(exp_name, str) or not exp_name.strip():
            continue
        uid = _resolve_uid(cat, name=exp_name.strip(), family="support")
        if uid:
            expert_uids.add(uid)
            name_hint.setdefault(uid, exp_name.strip())

    # Aggregate model picks across model runs (averaging by method if multiple methods present
    # so 5 local seeds and 1 fixed seed contribute balanced weight, or equal across runs).
    picks_by_method: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    runs_by_method: dict[str, int] = defaultdict(int)
    ratios_by_uid: dict[str, list[float]] = defaultdict(list)
    review_quotes_by_uid: dict[str, set[str]] = defaultdict(set)

    for run in model_runs:
        pt = _final_checkpoint(run.get("curve") or {})
        if not pt:
            continue
        method = _clean_str(run.get("method")) or "model"
        runs_by_method[method] += 1
        found_ids = pt.get("found") or ()
        found_names = pt.get("names") or ()
        ratio_val = _as_float(pt.get("ratio"))
        rev = pt.get("review") if isinstance(pt.get("review"), dict) else {}

        run_uids: set[str] = set()
        for idx, sid in enumerate(found_ids):
            sid_s = _clean_str(sid)
            nm_s = _clean_str(found_names[idx]) if idx < len(found_names) else ""
            uid = _resolve_uid(cat, skill_id=sid_s or None, name=nm_s or None, family="support")
            if not uid:
                continue
            run_uids.add(uid)
            if nm_s:
                name_hint.setdefault(uid, nm_s)
            if nm_s and nm_s in rev and isinstance(rev[nm_s], list):
                for line in rev[nm_s]:
                    if isinstance(line, str) and line.strip():
                        review_quotes_by_uid[uid].add(line.strip())

        for uid in run_uids:
            picks_by_method[method][uid] += 1
            if ratio_val is not None and ratio_val > 0:
                ratios_by_uid[uid].append(ratio_val)

    if not runs_by_method:
        return []

    observed_uids = sorted(
        expert_uids | {u for m_picks in picks_by_method.values() for u in m_picks}
    )

    out: list[_RawObs] = []
    for uid in observed_uids:
        # Mean pick rate across the available optimizer methods (e.g. fixed + local)
        method_rates = [
            picks_by_method[m].get(uid, 0) / cnt for m, cnt in runs_by_method.items() if cnt > 0
        ]
        pick_rate = sum(method_rates) / len(method_rates) if method_rates else 0.0
        mean_ratio = (
            sum(ratios_by_uid[uid]) / len(ratios_by_uid[uid]) if ratios_by_uid[uid] else 1.0
        )
        # Proxy utility gain derived from optimizer selection consistency & achieved damage ratio.
        # Unpicked expert supports score 0.0; consistently picked supports on strong sets score ~0.25.
        clamped_ratio = max(0.5, min(1.5, mean_ratio))
        proxy_gain_u = 0.25 * pick_rate * clamped_ratio

        ent = cat.entities.get(uid)
        name = ent.name if ent else name_hint.get(uid, uid)
        kind = ent.kind if ent else "support:other"
        delivery, damage_type = _infer_delivery_and_damage(
            cat, skill, uid, row_delivery=orig_delivery
        )

        out.append(
            _RawObs(
                build=build,
                uid=uid,
                name=name,
                kind=kind,
                char_class=cls_name,
                ascendancy=asc,
                skill=skill,
                delivery=delivery,
                damage_type=damage_type,
                slot="support",
                points=None,
                gain_u=proxy_gain_u,
                gain_dps=proxy_gain_u,
                gain_survival=0.0,
                expert=(uid in expert_uids),
                source="race",
                mode="strict",
                pick_rate=pick_rate,
                review_quotes=tuple(sorted(review_quotes_by_uid.get(uid, ()))),
            )
        )
    return out


class _RawObs:
    __slots__ = (
        "build",
        "uid",
        "name",
        "kind",
        "char_class",
        "ascendancy",
        "skill",
        "delivery",
        "damage_type",
        "slot",
        "points",
        "gain_u",
        "gain_dps",
        "gain_survival",
        "expert",
        "source",
        "mode",
        "pick_rate",
        "review_quotes",
    )

    def __init__(
        self,
        *,
        build: str,
        uid: str,
        name: str,
        kind: str,
        char_class: str,
        ascendancy: str,
        skill: str,
        delivery: str,
        damage_type: str,
        slot: str,
        points: float | None,
        gain_u: float,
        gain_dps: float | None,
        gain_survival: float | None,
        expert: bool,
        source: str,
        mode: str,
        pick_rate: float | None,
        review_quotes: tuple[str, ...],
    ) -> None:
        self.build = build
        self.uid = uid
        self.name = name
        self.kind = kind
        self.char_class = char_class
        self.ascendancy = ascendancy
        self.skill = skill
        self.delivery = delivery
        self.damage_type = damage_type
        self.slot = slot
        self.points = points
        self.gain_u = gain_u
        self.gain_dps = gain_dps
        self.gain_survival = gain_survival
        self.expert = expert
        self.source = source
        self.mode = mode
        self.pick_rate = pick_rate
        self.review_quotes = review_quotes


def _is_ablate_row(row: dict[str, Any]) -> bool:
    return "dps_ratio" in row and "ehp_ratio" in row


def _is_race_doc(obj: Any) -> bool:
    return isinstance(obj, dict) and (
        ("runs" in obj and ("expert" in obj or "id" in obj))
        or ("skip" in obj and "test" in obj)
    )


def _collapse_group(group: list[_RawObs]) -> PieceObs:
    """Collapse duplicate/near-duplicate observations for one (build, uid) into a single PieceObs."""
    # Prefer direct measurements ("pieces", "ablate") over race proxy if both exist.
    direct = [r for r in group if r.source != "race"]
    chosen = direct if direct else group

    # If ablation has both strict and exported modes, prefer strict.
    strict_only = [r for r in chosen if r.mode == "strict"]
    if strict_only:
        chosen = strict_only

    gain_u = float(median(r.gain_u for r in chosen))
    dps_vals = [r.gain_dps for r in chosen if r.gain_dps is not None]
    surv_vals = [r.gain_survival for r in chosen if r.gain_survival is not None]
    pts_vals = [r.points for r in chosen if r.points is not None]
    pick_vals = [r.pick_rate for r in chosen if r.pick_rate is not None]

    # Combine metadata deterministically from the first non-empty value across all rows in group.
    def first_non_empty(attr: str) -> str:
        for r in chosen:
            v = getattr(r, attr)
            if v:
                return v
        for r in group:
            v = getattr(r, attr)
            if v:
                return v
        return ""

    quotes = tuple(sorted({q for r in group for q in r.review_quotes}))
    source = chosen[0].source

    return PieceObs(
        build=chosen[0].build,
        uid=chosen[0].uid,
        name=first_non_empty("name") or chosen[0].uid,
        kind=first_non_empty("kind"),
        char_class=first_non_empty("char_class"),
        ascendancy=first_non_empty("ascendancy"),
        skill=first_non_empty("skill"),
        delivery=first_non_empty("delivery"),
        damage_type=first_non_empty("damage_type"),
        slot=first_non_empty("slot"),
        points=float(median(pts_vals)) if pts_vals else None,
        gain_u=gain_u,
        gain_dps=float(median(dps_vals)) if dps_vals else None,
        gain_survival=float(median(surv_vals)) if surv_vals else None,
        expert=any(r.expert for r in group),
        source=source,
        pick_rate=float(median(pick_vals)) if pick_vals else None,
        review_quotes=quotes,
    )


def load_inputs(paths: Iterable[Path], cat: Catalog) -> LoadResult:
    """Load all measurement inputs and deduplicate to one observation per (build, uid)."""
    files, notes = _discover_files(paths)
    raw_obs: list[_RawObs] = []
    raw_rows = 0
    skipped = 0

    for path in files:
        try:
            text = path.read_text(encoding="utf-8")
        except OSError as exc:
            notes.append(f"could not read {path}: {exc}")
            continue
        if not text.strip():
            notes.append(f"empty input file skipped: {path}")
            continue

        if path.suffix.lower() == ".jsonl":
            for lineno, line in enumerate(text.splitlines(), start=1):
                s = line.strip()
                if not s:
                    continue
                raw_rows += 1
                try:
                    obj = json.loads(s)
                except json.JSONDecodeError:
                    skipped += 1
                    notes.append(f"malformed JSON line skipped: {path}:{lineno}")
                    continue
                if not isinstance(obj, dict):
                    skipped += 1
                    continue
                obs = _parse_ablate_row(obj, cat) if _is_ablate_row(obj) else _parse_piece_row(obj, cat)
                if obs is None:
                    skipped += 1
                else:
                    raw_obs.append(obs)
        else:
            try:
                obj = json.loads(text)
            except json.JSONDecodeError:
                skipped += 1
                notes.append(f"malformed JSON file skipped: {path}")
                continue
            if _is_race_doc(obj):
                parsed_list = _parse_race_doc(obj, cat)
                raw_rows += len(parsed_list) if parsed_list else 1
                if not parsed_list:
                    skipped += 1
                else:
                    raw_obs.extend(parsed_list)
            elif isinstance(obj, list):
                for item in obj:
                    raw_rows += 1
                    if not isinstance(item, dict):
                        skipped += 1
                        continue
                    obs = (
                        _parse_ablate_row(item, cat)
                        if _is_ablate_row(item)
                        else _parse_piece_row(item, cat)
                    )
                    if obs is None:
                        skipped += 1
                    else:
                        raw_obs.append(obs)
            elif isinstance(obj, dict):
                # Ignore Test D interaction files (test=="d") cleanly if present in a race directory.
                if obj.get("test") == "d":
                    skipped += 1
                    continue
                raw_rows += 1
                obs = (
                    _parse_ablate_row(obj, cat)
                    if _is_ablate_row(obj)
                    else _parse_piece_row(obj, cat)
                )
                if obs is None:
                    skipped += 1
                else:
                    raw_obs.append(obs)
            else:
                skipped += 1

    # Deduplicate near-duplicate rows for one build: group by (build, uid).
    grouped: dict[tuple[str, str], list[_RawObs]] = defaultdict(list)
    for r in raw_obs:
        grouped[(r.build, r.uid)].append(r)

    deduped: list[PieceObs] = []
    collapsed = 0
    for key in sorted(grouped):
        grp = grouped[key]
        if len(grp) > 1:
            collapsed += len(grp) - 1
        deduped.append(_collapse_group(grp))

    return LoadResult(
        observations=deduped,
        raw_rows=raw_rows,
        collapsed_duplicates=collapsed,
        skipped_rows=skipped,
        notes=notes,
    )
