"""Data loading: scout.db, corpus index.json & XML covariates, JSONL inputs, clustering."""

from __future__ import annotations

import json
import re
import sqlite3
import xml.etree.ElementTree as ET
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Mapping, Sequence

from scout.facts import Fact, extract_facts

_UNIQUE_ID_RE = re.compile(r"^Unique\s+ID:\s*(.+)$", re.I)
_ITEM_LEVEL_RE = re.compile(r"^Item\s+Level:\s*(\d+)\b", re.I)
_QUALITY_RE = re.compile(r"^Quality:\s*\+?(\d+)%?\b", re.I)
_RUNE_LINE_RE = re.compile(r"^Runes?:\s*(.+)$", re.I)
_RUNE_TAG_RE = re.compile(r"^\{rune\}", re.I)
_RUNE_SOCKET_RE = re.compile(r"^Sockets:\s*.*\bS\b")

NUMERIC_COVARIATE_KEYS: tuple[str, ...] = (
    "level",
    "points_spent",
    "gem_level_mean",
    "gem_level_max",
    "gem_quality_mean",
    "item_level_mean",
    "item_quality_mean",
    "rune_count",
    "corrupted_count",
)


@dataclass(frozen=True)
class XmlCovariates:
    level: float | None = None
    points_spent: float | None = None
    league_type: str | None = None
    gem_level_mean: float | None = None
    gem_level_max: float | None = None
    gem_quality_mean: float | None = None
    item_level_mean: float | None = None
    item_quality_mean: float | None = None
    rune_count: float | None = None
    corrupted_count: float | None = None
    has_rune_schema: bool = False
    has_items: bool = False
    equipped_unique_ids: frozenset[str] = frozenset()
    main_group_supports: frozenset[str] = frozenset()
    other_group_supports: frozenset[str] = frozenset()

    def numeric_dict(self) -> dict[str, float | None]:
        return {
            "level": self.level,
            "points_spent": self.points_spent,
            "gem_level_mean": self.gem_level_mean,
            "gem_level_max": self.gem_level_max,
            "gem_quality_mean": self.gem_quality_mean,
            "item_level_mean": self.item_level_mean,
            "item_quality_mean": self.item_quality_mean,
            "rune_count": self.rune_count,
            "corrupted_count": self.corrupted_count,
        }


@dataclass
class ScoutDB:
    entities: list[dict[str, Any]]
    entities_by_uid: dict[str, dict[str, Any]]
    facts_by_uid: dict[str, list[Fact]]
    builds: dict[str, dict[str, Any]]
    build_pieces: dict[str, set[str]]


def _parse_int_attr(val: str | None) -> int | None:
    if val is None:
        return None
    s = val.strip()
    if not s:
        return None
    try:
        return int(s)
    except ValueError:
        try:
            return int(float(s))
        except ValueError:
            return None


def _active_item_elements(root: ET.Element) -> list[str]:
    """Return raw item texts for equipped items in the active ItemSet only."""
    items_el = root.find("Items")
    if items_el is None:
        return []

    items_by_id: dict[str, str] = {}
    for it in items_el.findall("Item"):
        iid = it.get("id")
        if iid is not None:
            items_by_id[iid] = it.text or ""

    if not items_by_id:
        return []

    active_set_id = items_el.get("activeItemSet") or "1"
    item_sets = list(items_el.findall("ItemSet"))
    slots: list[ET.Element] = []
    if item_sets:
        chosen = next((s for s in item_sets if s.get("id") == active_set_id), item_sets[0])
        slots = list(chosen.findall("Slot"))
    else:
        slots = list(items_el.findall("Slot"))

    if not slots:
        # Minimal XML without <Slot> tags: treat listed <Item>s as equipped.
        return list(items_by_id.values())

    seen_ids: set[str] = set()
    texts: list[str] = []
    for sl in slots:
        iid = sl.get("itemId")
        if not iid or iid == "0" or iid in seen_ids:
            continue
        if iid in items_by_id:
            seen_ids.add(iid)
            texts.append(items_by_id[iid])
    return texts


def _extract_skill_info(
    root: ET.Element,
    main_skill_name: str | None = None,
) -> tuple[float | None, float | None, float | None, frozenset[str], frozenset[str]]:
    """Extract gem level/quality covariates and main-vs-other support names/skillIds."""
    skills_el = root.find("Skills")
    if skills_el is None:
        return None, None, None, frozenset(), frozenset()

    build_el = root.find("Build")
    main_group_idx = _parse_int_attr(build_el.get("mainSocketGroup")) if build_el is not None else None

    active_ss = skills_el.get("activeSkillSet") or "1"
    skill_sets = list(skills_el.findall("SkillSet"))
    if skill_sets:
        container = next((ss for ss in skill_sets if ss.get("id") == active_ss), skill_sets[0])
    else:
        container = skills_el

    skill_groups = list(container.findall("Skill"))
    gem_levels: list[int] = []
    gem_qualities: list[int] = []

    # Determine which 1-based group is the main skill group
    chosen_main_idx: int | None = None
    if main_skill_name:
        target_low = main_skill_name.strip().lower()
        for idx, sg in enumerate(skill_groups, start=1):
            if sg.get("enabled") == "false":
                continue
            for gem in sg.findall("Gem"):
                if gem.get("enabled") == "false":
                    continue
                if (gem.get("nameSpec") or "").strip().lower() == target_low:
                    chosen_main_idx = idx
                    break
            if chosen_main_idx is not None:
                break
    if chosen_main_idx is None and main_group_idx is not None and 1 <= main_group_idx <= len(skill_groups):
        chosen_main_idx = main_group_idx

    main_supports: set[str] = set()
    other_supports: set[str] = set()

    for idx, sg in enumerate(skill_groups, start=1):
        if sg.get("enabled") == "false":
            continue
        is_main = chosen_main_idx is not None and idx == chosen_main_idx
        for gem in sg.findall("Gem"):
            if gem.get("enabled") == "false":
                continue
            lvl = _parse_int_attr(gem.get("level"))
            if lvl is not None:
                gem_levels.append(lvl)
            qual = _parse_int_attr(gem.get("quality"))
            if qual is not None:
                gem_qualities.append(qual)

            skill_id = (gem.get("skillId") or "").strip()
            name_spec = (gem.get("nameSpec") or "").strip()
            for token in (skill_id, name_spec):
                if not token:
                    continue
                if is_main:
                    main_supports.add(token)
                else:
                    other_supports.add(token)

    lvl_mean = (sum(gem_levels) / len(gem_levels)) if gem_levels else None
    lvl_max = float(max(gem_levels)) if gem_levels else None
    qual_mean = (sum(gem_qualities) / len(gem_qualities)) if gem_qualities else None
    return lvl_mean, lvl_max, qual_mean, frozenset(main_supports), frozenset(other_supports)


def parse_build_xml(xml_text: str, main_skill_name: str | None = None) -> XmlCovariates:
    """Parse investment covariates and active equipped item Unique IDs from PoB XML."""
    root = ET.fromstring(xml_text)

    build_el = root.find("Build")
    level: float | None = None
    points_spent: float | None = None
    league_type: str | None = None
    if build_el is not None:
        lvl = _parse_int_attr(build_el.get("level"))
        if lvl is not None:
            level = float(lvl)
        pts = _parse_int_attr(build_el.get("pointsSpent"))
        if pts is not None:
            points_spent = float(pts)
        lt = build_el.get("leagueType")
        if lt and lt.strip():
            league_type = lt.strip()

    tree_el = root.find("Tree")
    if points_spent is None and tree_el is not None:
        specs = list(tree_el.findall("Spec")) or list(tree_el.iter("Spec"))
        if specs:
            active_idx = (_parse_int_attr(tree_el.get("activeSpec")) or 1) - 1
            spec = specs[active_idx] if 0 <= active_idx < len(specs) else specs[0]
            pts = _parse_int_attr(spec.get("pointsSpent"))
            if pts is not None:
                points_spent = float(pts)
            else:
                nodes_attr = spec.get("nodes")
                if nodes_attr is not None:
                    nodes = [n.strip() for n in nodes_attr.split(",") if n.strip()]
                    points_spent = float(len(nodes))

    gem_lvl_mean, gem_lvl_max, gem_qual_mean, main_sup, other_sup = _extract_skill_info(
        root, main_skill_name=main_skill_name
    )

    item_texts = _active_item_elements(root)
    has_items = len(item_texts) > 0
    unique_ids: set[str] = set()
    item_levels: list[int] = []
    item_qualities: list[int] = []
    rune_count = 0
    corrupted_count = 0
    has_rune_schema = False

    for text in item_texts:
        lines = [line.strip() for line in text.splitlines() if line.strip()]
        item_explicit_runes = 0
        item_tag_runes = 0
        for line in lines:
            m_uid = _UNIQUE_ID_RE.match(line)
            if m_uid:
                uid_val = m_uid.group(1).strip()
                if uid_val:
                    unique_ids.add(uid_val)
                continue
            m_ilvl = _ITEM_LEVEL_RE.match(line)
            if m_ilvl:
                item_levels.append(int(m_ilvl.group(1)))
                continue
            m_qual = _QUALITY_RE.match(line)
            if m_qual:
                item_qualities.append(int(m_qual.group(1)))
                continue
            m_rune = _RUNE_LINE_RE.match(line)
            if m_rune:
                has_rune_schema = True
                parts = [p.strip() for p in m_rune.group(1).split(",") if p.strip()]
                item_explicit_runes += max(1, len(parts))
                continue
            if _RUNE_TAG_RE.match(line):
                has_rune_schema = True
                item_tag_runes += 1
                continue
            if _RUNE_SOCKET_RE.match(line):
                has_rune_schema = True
                continue
            if line.lower() == "corrupted":
                corrupted_count += 1

        rune_count += item_explicit_runes if item_explicit_runes > 0 else item_tag_runes

    item_level_mean = (sum(item_levels) / len(item_levels)) if item_levels else None
    item_quality_mean = (sum(item_qualities) / len(item_texts)) if item_qualities else None
    corrupted_val = float(corrupted_count) if has_items else None
    rune_val = float(rune_count) if (has_items and (has_rune_schema or rune_count > 0)) else (0.0 if has_items else None)

    return XmlCovariates(
        level=level,
        points_spent=points_spent,
        league_type=league_type,
        gem_level_mean=gem_lvl_mean,
        gem_level_max=gem_lvl_max,
        gem_quality_mean=gem_qual_mean,
        item_level_mean=item_level_mean,
        item_quality_mean=item_quality_mean,
        rune_count=rune_val,
        corrupted_count=corrupted_val,
        has_rune_schema=has_rune_schema,
        has_items=has_items,
        equipped_unique_ids=frozenset(unique_ids),
        main_group_supports=main_sup,
        other_group_supports=other_sup,
    )


def discover_corpus_snapshots(corpus_dir: Path) -> list[tuple[str, str, Path]]:
    """Find snapshot directories containing index.json under corpus_dir.

    Supports:
      - <corpus>/<league>/<snapshot>/index.json
      - <corpus>/<snapshot>/index.json
      - <corpus>/index.json
    Returns sorted list of (league, snapshot, snapshot_dir).
    """
    if not corpus_dir.is_dir():
        return []

    found: list[tuple[str, str, Path]] = []
    if (corpus_dir / "index.json").is_file():
        found.append((corpus_dir.parent.name, corpus_dir.name, corpus_dir))
        return found

    for p in sorted(corpus_dir.iterdir()):
        if not p.is_dir():
            continue
        if (p / "index.json").is_file():
            found.append((corpus_dir.name, p.name, p))
        else:
            for q in sorted(p.iterdir()):
                if q.is_dir() and (q / "index.json").is_file():
                    found.append((p.name, q.name, q))
    return found


def load_corpus_index(
    corpus_dir: Path,
) -> tuple[dict[tuple[str, str], dict[str, Any]], dict[str, list[tuple[str, Path]]]]:
    """Load index.json metadata and XML file paths across all discovered snapshots.

    Returns:
      - meta_by_snap_id[(snapshot, build_id)] = index build dict + '_xml_path', '_league', '_snapshot'
      - entries_by_id[build_id] = list of (snapshot, xml_path)
    """
    meta_by_snap_id: dict[tuple[str, str], dict[str, Any]] = {}
    entries_by_id: dict[str, list[tuple[str, Path]]] = defaultdict(list)

    for league, snap, snap_dir in discover_corpus_snapshots(corpus_dir):
        idx_data = json.loads((snap_dir / "index.json").read_text(encoding="utf-8"))
        builds = idx_data.get("builds") if isinstance(idx_data, dict) else idx_data
        if not isinstance(builds, list):
            continue
        for b in builds:
            if not isinstance(b, dict) or not b.get("id"):
                continue
            bid = str(b["id"])
            xml_path = snap_dir / "builds" / f"{bid}.xml"
            rec = dict(b)
            rec["_league"] = league
            rec["_snapshot"] = snap
            rec["_xml_path"] = xml_path if xml_path.is_file() else None
            meta_by_snap_id[(snap, bid)] = rec
            entries_by_id[bid].append((snap, xml_path))

    return meta_by_snap_id, entries_by_id


def load_scout_db(db_path: Path) -> ScoutDB:
    """Load entity, fact, build, and build_piece tables from scout.db (read-only)."""
    uri = db_path.resolve().as_uri() + "?mode=ro"
    conn = sqlite3.connect(uri, uri=True)
    try:
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        entities: list[dict[str, Any]] = []
        entities_by_uid: dict[str, dict[str, Any]] = {}
        if "entity" in tables:
            for (raw_json,) in conn.execute("SELECT raw FROM entity ORDER BY uid"):
                ent = json.loads(raw_json)
                entities.append(ent)
                entities_by_uid[ent["uid"]] = ent

        facts_by_uid: dict[str, list[Fact]] = defaultdict(list)
        if "fact" in tables:
            for uid, actor, op, resource, quote in conn.execute(
                "SELECT uid, actor, op, resource, quote FROM fact"
            ):
                facts_by_uid[uid].append(Fact(actor=actor, op=op, resource=resource, quote=quote))
        else:
            for ent in entities:
                facts_by_uid[ent["uid"]] = extract_facts(ent)

        builds: dict[str, dict[str, Any]] = {}
        if "build" in tables:
            for row in conn.execute(
                "SELECT id, snapshot, class, ascendancy, level, league_type, main_skill, dps, ehp FROM build ORDER BY id"
            ):
                bid, snap, cls_name, asc, lvl, lt, main_sk, dps, ehp = row
                builds[str(bid)] = {
                    "id": str(bid),
                    "snapshot": str(snap or ""),
                    "class": str(cls_name or ""),
                    "ascendancy": str(asc or ""),
                    "level": int(lvl) if lvl is not None else 0,
                    "league_type": str(lt) if lt is not None else None,
                    "main_skill": str(main_sk or ""),
                    "exported_dps": dps,
                    "exported_ehp": ehp,
                }

        build_pieces: dict[str, set[str]] = defaultdict(set)
        if "build_piece" in tables:
            for bid, uid in conn.execute("SELECT build_id, uid FROM build_piece"):
                build_pieces[str(bid)].add(str(uid))

        return ScoutDB(
            entities=entities,
            entities_by_uid=entities_by_uid,
            facts_by_uid=dict(facts_by_uid),
            builds=builds,
            build_pieces=dict(build_pieces),
        )
    finally:
        conn.close()


def load_jsonl(path: Path) -> list[dict[str, Any]]:
    """Load non-empty JSON lines from path."""
    rows: list[dict[str, Any]] = []
    if not path.is_file():
        return rows
    with path.open("r", encoding="utf-8") as fh:
        for line in fh:
            s = line.strip()
            if not s:
                continue
            obj = json.loads(s)
            if isinstance(obj, dict):
                rows.append(obj)
    return rows


def cluster_near_duplicates(
    build_ids: Sequence[str],
    unique_ids_by_build: Mapping[str, frozenset[str] | set[str]],
    min_shared_uids: int = 3,
) -> tuple[list[str], list[list[str]], dict[str, int]]:
    """Cluster builds sharing >= min_shared_uids equipped item Unique IDs via Union-Find.

    Returns:
      - representatives: deterministically chosen (lexicographically smallest id) per cluster
      - clusters: sorted list of clusters (each a sorted list of build_ids)
      - build_to_cluster: mapping build_id -> cluster index
    """
    ids = sorted(set(build_ids))
    n = len(ids)
    if n == 0:
        return [], [], {}

    parent = list(range(n))

    def find(x: int) -> int:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a: int, b: int) -> None:
        ra, rb = find(a), find(b)
        if ra != rb:
            if ra < rb:
                parent[rb] = ra
            else:
                parent[ra] = rb

    inverted: dict[str, list[int]] = defaultdict(list)
    for idx, bid in enumerate(ids):
        uids = unique_ids_by_build.get(bid)
        if not uids or len(uids) < min_shared_uids:
            continue
        for u in uids:
            if u:
                inverted[u].append(idx)

    pair_shared: dict[tuple[int, int], int] = defaultdict(int)
    for members in inverted.values():
        m = len(members)
        if m < 2:
            continue
        for i in range(m):
            ai = members[i]
            for j in range(i + 1, m):
                bj = members[j]
                key = (ai, bj) if ai < bj else (bj, ai)
                cnt = pair_shared[key] + 1
                pair_shared[key] = cnt
                if cnt == min_shared_uids:
                    union(ai, bj)

    comp: dict[int, list[str]] = defaultdict(list)
    for idx, bid in enumerate(ids):
        comp[find(idx)].append(bid)

    clusters = [sorted(members) for _, members in sorted(comp.items(), key=lambda kv: kv[1][0])]
    representatives = [c[0] for c in clusters]
    build_to_cluster: dict[str, int] = {}
    for cidx, members in enumerate(clusters):
        for bid in members:
            build_to_cluster[bid] = cidx
    return representatives, clusters, build_to_cluster


def detect_present_covariates(
    builds_cov: Sequence[Mapping[str, Any]],
) -> set[str]:
    """Detect which investment covariate keys are actually present in a cohort/snapshot.

    Nullable fields are present if non-None in at least one build.
    `rune_count` is present only if at least one build has rune schema or rune_count > 0.
    `league_type` is present if at least one build has a non-empty league_type.
    """
    present: set[str] = set()
    if not builds_cov:
        return present

    for key in NUMERIC_COVARIATE_KEYS:
        if key == "rune_count":
            if any(
                b.get("has_rune_schema") or (b.get("rune_count") is not None and float(b["rune_count"]) > 0.0)
                for b in builds_cov
            ):
                present.add(key)
        else:
            if any(b.get(key) is not None for b in builds_cov):
                present.add(key)

    if any(b.get("league_type") not in (None, "") for b in builds_cov):
        present.add("league_type")
    return present


def intersect_present_covariates(
    cohorts: Sequence[Sequence[Mapping[str, Any]]],
) -> list[str]:
    """Return sorted covariate keys present in ALL non-empty cohorts (older-patch intersection)."""
    non_empty = [c for c in cohorts if c]
    if not non_empty:
        return []
    common = detect_present_covariates(non_empty[0])
    for c in non_empty[1:]:
        common &= detect_present_covariates(c)
    order = list(NUMERIC_COVARIATE_KEYS) + ["league_type"]
    return [k for k in order if k in common]
