"""Unit and integration tests for tools.patterns."""

from __future__ import annotations

from contextlib import redirect_stdout
from io import StringIO
import json
import math
from pathlib import Path
import random
import sqlite3
import subprocess
import sys
import tempfile
import unittest

from tools.builddb import SCHEMA
from tools.patterns import (
    PATTERN_TYPES,
    ascendancy_half,
    detect_patterns,
    load_catalog,
    load_inputs,
    load_ledger,
    run_review,
    run_shuffle_control,
)
from tools.patterns.__main__ import main as cli_main
from tools.patterns.detect import find_catch_quote
from tools.patterns.report import MAX_PER_TYPE

ROOT = Path(__file__).resolve().parent.parent

# 8 ascendancies spanning 4 classes, chosen so BOTH hash halves have >= 4 ascendancies.
# Verify in test_ascendancy_split_fixtures that half 0 and half 1 are balanced.
TEST_ASCS: list[tuple[str, str]] = [
    ("Ranger", "Deadeye"),        # half 0
    ("Ranger", "Pathfinder"),     # half 1
    ("Witch", "Infernalist"),     # half 0
    ("Witch", "Lich"),            # half 1
    ("Monk", "Invoker"),          # half 0
    ("Monk", "Acolyte of Chayula"),  # half 1
    ("Warrior", "Warbringer"),    # half 0
    ("Warrior", "Titan"),         # half 1
]


def _make_synthetic_db(
    db_path: Path,
    entities: list[dict],
    facts: list[tuple[str, str, str, str, str]],
    builds: list[tuple[str, str, str, str, int, str, str, float, float]] = (),
    build_pieces: list[tuple[str, str]] = (),
    include_build_tables: bool = True,
) -> Path:
    if db_path.exists():
        db_path.unlink()
    conn = sqlite3.connect(db_path)
    try:
        conn.executescript(SCHEMA)
        if not include_build_tables:
            conn.executescript("DROP TABLE build_piece; DROP TABLE build;")
        for e in entities:
            conn.execute(
                "INSERT INTO entity VALUES(?,?,?,?,?)",
                (
                    e["uid"],
                    e["kind"],
                    e["name"],
                    json.dumps(e.get("text", []), ensure_ascii=False),
                    json.dumps(e, ensure_ascii=False),
                ),
            )
            conn.execute(
                "INSERT INTO search VALUES(?,?,?)",
                (e["uid"], e["name"], "\n".join(e.get("text", []))),
            )
        conn.executemany("INSERT INTO fact VALUES(?,?,?,?,?)", facts)
        if include_build_tables:
            conn.executemany(
                "INSERT INTO build VALUES(?,?,?,?,?,?,?,?,?)", builds
            )
            conn.executemany(
                "INSERT INTO build_piece VALUES(?,?)", build_pieces
            )
        conn.commit()
    finally:
        conn.close()
    return db_path


def _base_entities_and_facts() -> tuple[list[dict], list[tuple[str, str, str, str, str]]]:
    entities = [
        {
            "uid": "skill:act_dex/Lightning Arrow",
            "kind": "skill:act_dex",
            "name": "Lightning Arrow",
            "id": "LightningArrowPlayer",
            "types": ["Attack", "Projectile", "Lightning"],
            "text": ["Fires a charged arrow dealing Lightning Damage."],
        },
        {
            "uid": "skill:act_int/Spark",
            "kind": "skill:act_int",
            "name": "Spark",
            "id": "SparkPlayer",
            "types": ["Spell", "Projectile", "Lightning"],
            "text": ["Launches unpredictable sparks dealing Lightning Damage."],
        },
        {
            "uid": "support:sup_dex/Planted Value",
            "kind": "support:sup_dex",
            "name": "Planted Value",
            "id": "SupportPlantedValue",
            "text": ["Supported Skills deal 30% more Projectile Damage."],
        },
        {
            "uid": "support:sup_int/Planted Transfer",
            "kind": "support:sup_int",
            "name": "Planted Transfer",
            "id": "SupportPlantedTransfer",
            "text": ["Supported Skills gain 25% of Damage as Extra Lightning Damage."],
        },
        {
            "uid": "support:sup_dex/Planted BlindSpot",
            "kind": "support:sup_dex",
            "name": "Planted BlindSpot",
            "id": "SupportPlantedBlindSpot",
            "text": ["Supported Skills feel much smoother while mapping."],
        },
        {
            "uid": "support:sup_str/Planted Trap",
            "kind": "support:sup_str",
            "name": "Planted Trap",
            "id": "SupportPlantedTrap",
            "text": [
                "Supports Attack Skills you use yourself. "
                "Supported Skills can only be used after you have moved a certain distance, "
                "but have massively increased Skill Speed."
            ],
        },
        {
            "uid": "unique:ring/Shock Prod A",
            "kind": "unique:ring",
            "name": "Shock Prod A",
            "text": ["All hits always Shock enemies."],
        },
        {
            "uid": "unique:amulet/Shock Prod B",
            "kind": "unique:amulet",
            "name": "Shock Prod B",
            "text": ["Hits inflict Shock with 50% increased effect."],
        },
        {
            "uid": "notable/Shock Prod C",
            "kind": "notable",
            "name": "Shock Prod C",
            "text": ["Critical hits inflict Shock."],
        },
        {
            "uid": "support:sup_dex/Context Value",
            "kind": "support:sup_dex",
            "name": "Context Value",
            "id": "SupportContextValue",
            "text": ["Supported Projectile Skills split into additional projectiles."],
        },
    ]
    # Add 24 ordinary background pieces (some with noise facts, some with catch text)
    for i in range(24):
        uid = f"support:sup_dex/BgPiece {i:02d}"
        text = (
            ["Supported Skills deal 10% less Area of Effect."]
            if i % 6 == 0
            else ["Supported Skills deal 8% increased Damage."]
        )
        entities.append(
            {
                "uid": uid,
                "kind": "support:sup_dex",
                "name": f"BgPiece {i:02d}",
                "id": f"SupportBg{i:02d}",
                "text": text,
            }
        )

    facts = [
        ("unique:ring/Shock Prod A", "enemy", "inflict", "shock", "All hits always Shock enemies."),
        ("unique:amulet/Shock Prod B", "enemy", "inflict", "shock", "Hits inflict Shock with 50% increased effect."),
        ("notable/Shock Prod C", "enemy", "inflict", "shock", "Critical hits inflict Shock."),
        ("support:sup_dex/BgPiece 01", "player", "produce", "rage", "Gain 1 Rage on hit."),
        ("support:sup_dex/BgPiece 02", "player", "produce", "rage", "Gain 2 Rage on hit."),
        ("support:sup_dex/BgPiece 03", "player", "consume", "power_charge", "Consumes a Power Charge."),
        ("support:sup_dex/BgPiece 04", "player", "consume", "power_charge", "Consumes Power Charges."),
    ]
    return entities, facts


def _build_planted_pieces_rows(seed: int = 101) -> list[dict]:
    """Generate synthetic pieces.jsonl rows containing planted patterns of all 5 types + background."""
    rng = random.Random(seed)
    rows: list[dict] = []

    # 24 builds: 3 builds per ascendancy across all 8 ascendancies (4 classes)
    builds: list[tuple[str, str, str]] = []
    idx = 0
    for cls_name, asc in TEST_ASCS:
        for _ in range(3):
            builds.append((f"b{idx:03d}", cls_name, asc))
            idx += 1

    for bid, cls_name, asc in builds:
        skill = "Lightning Arrow" if cls_name in ("Ranger", "Monk") else "Spark"
        # 1. Background pieces: mild noise around 0.02, expert ~25%
        for i in range(18):
            uid = f"support:sup_dex/BgPiece {i:02d}"
            rows.append(
                {
                    "test": "e",
                    "build": bid,
                    "class": cls_name,
                    "ascendancy": asc,
                    "skill": skill,
                    "delivery": "projectile",
                    "uid": uid,
                    "name": f"BgPiece {i:02d}",
                    "kind": "support:sup_dex",
                    "slot": "support",
                    "points": None,
                    "gain_u": round(rng.gauss(0.02, 0.03), 4),
                    "gain_dps": round(rng.gauss(0.03, 0.04), 4),
                    "gain_survival": 0.0,
                    "expert": rng.random() < 0.25,
                }
            )

        # 2. Planted VALUE: high median gain (~0.24) in projectile builds, experts use it often
        rows.append(
            {
                "test": "e",
                "build": bid,
                "class": cls_name,
                "ascendancy": asc,
                "skill": skill,
                "delivery": "projectile",
                "uid": "support:sup_dex/Planted Value",
                "name": "Planted Value",
                "kind": "support:sup_dex",
                "slot": "support",
                "points": None,
                "gain_u": round(0.24 + rng.uniform(-0.03, 0.03), 4),
                "gain_dps": 0.48,
                "gain_survival": 0.0,
                "expert": True,
            }
        )

        # 3. Planted TRANSFER: high gain (~0.21) in all 4 classes; experts use it in Ranger, NEVER in Witch/Monk/Warrior
        rows.append(
            {
                "test": "e",
                "build": bid,
                "class": cls_name,
                "ascendancy": asc,
                "skill": skill,
                "delivery": "projectile",
                "uid": "support:sup_int/Planted Transfer",
                "name": "Planted Transfer",
                "kind": "support:sup_int",
                "slot": "support",
                "points": None,
                "gain_u": round(0.21 + rng.uniform(-0.02, 0.03), 4),
                "gain_dps": 0.42,
                "gain_survival": 0.0,
                "expert": (cls_name == "Ranger"),
            }
        )

        # 4. Planted BLIND SPOT: experts choose it in ~90% of builds, calculator rates near zero (~0.002)
        rows.append(
            {
                "test": "e",
                "build": bid,
                "class": cls_name,
                "ascendancy": asc,
                "skill": skill,
                "delivery": "projectile",
                "uid": "support:sup_dex/Planted BlindSpot",
                "name": "Planted BlindSpot",
                "kind": "support:sup_dex",
                "slot": "support",
                "points": None,
                "gain_u": round(rng.uniform(-0.004, 0.006), 4),
                "gain_dps": 0.0,
                "gain_survival": 0.0,
                "expert": True,
            }
        )

        # 5. Planted TRAP: calculator rates high (~0.27), experts NEVER use it, has HARD catch quote
        rows.append(
            {
                "test": "e",
                "build": bid,
                "class": cls_name,
                "ascendancy": asc,
                "skill": skill,
                "delivery": "projectile",
                "uid": "support:sup_str/Planted Trap",
                "name": "Planted Trap",
                "kind": "support:sup_str",
                "slot": "support",
                "points": None,
                "gain_u": round(0.27 + rng.uniform(-0.02, 0.03), 4),
                "gain_dps": 0.54,
                "gain_survival": 0.0,
                "expert": False,
            }
        )

        # 6. Planted MECHANIC: 3 pieces producing/inflicting "shock" all have high gain (~0.20)
        for uid, nm, kind, slot in (
            ("unique:ring/Shock Prod A", "Shock Prod A", "unique:ring", "ring"),
            ("unique:amulet/Shock Prod B", "Shock Prod B", "unique:amulet", "amulet"),
            ("notable/Shock Prod C", "Shock Prod C", "notable", "passive"),
        ):
            rows.append(
                {
                    "test": "e",
                    "build": bid,
                    "class": cls_name,
                    "ascendancy": asc,
                    "skill": skill,
                    "delivery": "projectile",
                    "uid": uid,
                    "name": nm,
                    "kind": kind,
                    "slot": slot,
                    "points": 3 if kind == "notable" else None,
                    "gain_u": round(0.20 + rng.uniform(-0.02, 0.03), 4),
                    "gain_dps": 0.40,
                    "gain_survival": 0.0,
                    "expert": True,
                }
            )

    return rows


class TestPatterns(unittest.TestCase):
    def test_ascendancy_split_fixtures_balanced(self):
        halves = {0: [], 1: []}
        for _, asc in TEST_ASCS:
            halves[ascendancy_half(asc)].append(asc)
        self.assertEqual(len(halves[0]), 4)
        self.assertEqual(len(halves[1]), 4)

    def test_planted_all_five_pattern_types(self):
        with tempfile.TemporaryDirectory() as tmp:
            tdir = Path(tmp)
            entities, facts = _base_entities_and_facts()
            db_path = _make_synthetic_db(tdir / "scout.db", entities, facts)
            pieces_path = tdir / "pieces.jsonl"
            rows = _build_planted_pieces_rows()
            pieces_path.write_text(
                "\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8"
            )

            result, ledger, report = run_review(
                db_path=db_path,
                input_paths=[pieces_path],
                ledger_path=tdir / "ledger.json",
                out_path=tdir / "report.md",
                review_date="2026-12-25",
            )

            by_id = {p.pattern_id: p for p in result.patterns}
            # 1. value
            self.assertIn("value:support:sup_dex/Planted Value", by_id)
            p_val = by_id["value:support:sup_dex/Planted Value"]
            self.assertEqual(p_val.confidence, "confirmed")
            self.assertEqual(p_val.builds, 24)
            self.assertEqual(p_val.ascendancies, 8)
            self.assertIn("projectile", p_val.summary)

            # 2. transfer (3 underused classes: Monk, Warrior, Witch; Ranger is home class)
            self.assertIn("transfer:support:sup_int/Planted Transfer", by_id)
            p_tr = by_id["transfer:support:sup_int/Planted Transfer"]
            self.assertEqual(p_tr.confidence, "confirmed")
            self.assertEqual(p_tr.classes, 3)
            self.assertEqual(p_tr.builds, 18)
            self.assertIn("Ranger", p_tr.summary)

            # 3. blind_spot
            self.assertIn("blind_spot:support:sup_dex/Planted BlindSpot", by_id)
            p_bs = by_id["blind_spot:support:sup_dex/Planted BlindSpot"]
            self.assertEqual(p_bs.confidence, "confirmed")
            self.assertEqual(p_bs.builds, 24)

            # 4. trap (with verbatim catch quote, excluded from value/transfer)
            self.assertIn("trap:support:sup_str/Planted Trap", by_id)
            p_trap = by_id["trap:support:sup_str/Planted Trap"]
            self.assertEqual(p_trap.confidence, "confirmed")
            self.assertIn("can only be used after you have moved", p_trap.quote or "")
            self.assertNotIn("value:support:sup_str/Planted Trap", by_id)
            self.assertNotIn("transfer:support:sup_str/Planted Trap", by_id)

            # 5. mechanic (produces: shock)
            self.assertIn("mechanic:produces:shock", by_id)
            p_mech = by_id["mechanic:produces:shock"]
            self.assertEqual(p_mech.confidence, "confirmed")
            self.assertEqual(p_mech.builds, 24)

            # Shuffle control should yield very few expected patterns by chance
            for t in PATTERN_TYPES:
                self.assertLessEqual(result.shuffle.expected_confirmed[t], 0.5)

            # Report sanity checks
            self.assertIn("calculator values, not in-game proof", report)
            self.assertIn("Planted Trap", report)
            self.assertIn("Catch:", report)
            self.assertIn("Shuffle control", report)
            self.assertEqual(len(ledger["reviews"]), 1)

    def test_context_scoped_value_pattern(self):
        with tempfile.TemporaryDirectory() as tmp:
            tdir = Path(tmp)
            entities, facts = _base_entities_and_facts()
            db_path = _make_synthetic_db(tdir / "scout.db", entities, facts)
            rng = random.Random(7)
            rows = []
            # 16 projectile builds (high gain for Context Value) + 16 melee builds (zero gain)
            for b_idx in range(32):
                cls_name, asc = TEST_ASCS[b_idx % len(TEST_ASCS)]
                is_proj = b_idx < 16
                delivery = "projectile" if is_proj else "melee"
                for i in range(6):
                    rows.append(
                        {
                            "build": f"b{b_idx:03d}",
                            "class": cls_name,
                            "ascendancy": asc,
                            "delivery": delivery,
                            "uid": f"support:sup_dex/BgPiece {i:02d}",
                            "name": f"BgPiece {i:02d}",
                            "kind": "support:sup_dex",
                            "gain_u": round(rng.gauss(0.02, 0.02), 4),
                            "expert": False,
                        }
                    )
                rows.append(
                    {
                        "build": f"b{b_idx:03d}",
                        "class": cls_name,
                        "ascendancy": asc,
                        "delivery": delivery,
                        "uid": "support:sup_dex/Context Value",
                        "name": "Context Value",
                        "kind": "support:sup_dex",
                        "gain_u": 0.25 if is_proj else 0.0,
                        "expert": is_proj,
                    }
                )
            p_file = tdir / "pieces.jsonl"
            p_file.write_text("\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")
            cat = load_catalog(db_path)
            loaded = load_inputs([p_file], cat)
            patterns = detect_patterns(loaded.observations, cat)
            pids = {p.pattern_id for p in patterns}
            self.assertIn("value:support:sup_dex/Context Value@delivery=projectile", pids)

    def test_pure_noise_gives_almost_none(self):
        with tempfile.TemporaryDirectory() as tmp:
            tdir = Path(tmp)
            entities, facts = _base_entities_and_facts()
            db_path = _make_synthetic_db(tdir / "scout.db", entities, facts)
            cat = load_catalog(db_path)

            # Case 1: Normal noise with random expert flags
            rng = random.Random(2026)
            rows = []
            for b_idx in range(40):
                cls_name, asc = TEST_ASCS[b_idx % len(TEST_ASCS)]
                for i in range(24):
                    rows.append(
                        {
                            "build": f"n{b_idx:03d}",
                            "class": cls_name,
                            "ascendancy": asc,
                            "skill": "Spark",
                            "delivery": "projectile",
                            "uid": f"support:sup_dex/BgPiece {i:02d}",
                            "name": f"BgPiece {i:02d}",
                            "kind": "support:sup_dex",
                            "gain_u": round(rng.gauss(0.04, 0.07), 4),
                            "expert": rng.random() < 0.25,
                        }
                    )
                for uid, nm, kind in (
                    ("unique:ring/Shock Prod A", "Shock Prod A", "unique:ring"),
                    ("unique:amulet/Shock Prod B", "Shock Prod B", "unique:amulet"),
                    ("notable/Shock Prod C", "Shock Prod C", "notable"),
                ):
                    rows.append(
                        {
                            "build": f"n{b_idx:03d}",
                            "class": cls_name,
                            "ascendancy": asc,
                            "skill": "Spark",
                            "delivery": "projectile",
                            "uid": uid,
                            "name": nm,
                            "kind": kind,
                            "gain_u": round(rng.gauss(0.04, 0.07), 4),
                            "expert": rng.random() < 0.25,
                        }
                    )
            noise_path = tdir / "noise.jsonl"
            noise_path.write_text("\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")
            loaded = load_inputs([noise_path], cat)
            patterns = detect_patterns(loaded.observations, cat)
            confirmed = [p for p in patterns if p.confidence == "confirmed"]
            self.assertEqual(len(confirmed), 0, f"unexpected confirmed noise: {confirmed}")
            self.assertLessEqual(len(patterns), 1, f"too many tentative noise patterns: {patterns}")

            # Case 2: Zero-centered noise should NOT produce false blind spots
            rows_zero = []
            for b_idx in range(32):
                cls_name, asc = TEST_ASCS[b_idx % len(TEST_ASCS)]
                for i in range(15):
                    rows_zero.append(
                        {
                            "build": f"z{b_idx:03d}",
                            "class": cls_name,
                            "ascendancy": asc,
                            "uid": f"support:sup_dex/BgPiece {i:02d}",
                            "name": f"BgPiece {i:02d}",
                            "kind": "support:sup_dex",
                            "gain_u": round(rng.gauss(0.0, 0.06), 4),
                            "expert": rng.random() < 0.30,
                        }
                    )
            zero_path = tdir / "zero_noise.jsonl"
            zero_path.write_text("\n".join(json.dumps(r) for r in rows_zero) + "\n", encoding="utf-8")
            patterns_zero = detect_patterns(load_inputs([zero_path], cat).observations, cat)
            self.assertEqual(len(patterns_zero), 0, f"unexpected zero-noise patterns: {patterns_zero}")

    def test_honesty_minimums_and_split_half_confirmation(self):
        with tempfile.TemporaryDirectory() as tmp:
            tdir = Path(tmp)
            entities, facts = _base_entities_and_facts()
            db_path = _make_synthetic_db(tdir / "scout.db", entities, facts)
            cat = load_catalog(db_path)

            def make_rows(build_ascs: list[tuple[str, str, float]]) -> list[dict]:
                out = []
                for idx, (cls_name, asc, gain) in enumerate(build_ascs):
                    out.append(
                        {
                            "build": f"b{idx:03d}",
                            "class": cls_name,
                            "ascendancy": asc,
                            "uid": "support:sup_dex/Planted Value",
                            "name": "Planted Value",
                            "kind": "support:sup_dex",
                            "gain_u": gain,
                            "expert": True,
                        }
                    )
                    for i in range(4):
                        out.append(
                            {
                                "build": f"b{idx:03d}",
                                "class": cls_name,
                                "ascendancy": asc,
                                "uid": f"support:sup_dex/BgPiece {i:02d}",
                                "name": f"BgPiece {i:02d}",
                                "kind": "support:sup_dex",
                                "gain_u": 0.01,
                                "expert": False,
                            }
                        )
                return out

            # Fewer than 8 builds (7 builds, 4 ascendancies) -> rejected
            p1 = tdir / "too_few_builds.jsonl"
            p1.write_text(
                "\n".join(json.dumps(r) for r in make_rows([(c, a, 0.25) for c, a in TEST_ASCS[:7]])) + "\n",
                encoding="utf-8",
            )
            self.assertEqual(detect_patterns(load_inputs([p1], cat).observations, cat), [])

            # Fewer than 3 ascendancies (10 builds, 2 ascendancies) -> rejected
            p2 = tdir / "too_few_ascs.jsonl"
            two_ascs = [TEST_ASCS[0], TEST_ASCS[1]] * 5
            p2.write_text(
                "\n".join(json.dumps(r) for r in make_rows([(c, a, 0.25) for c, a in two_ascs])) + "\n",
                encoding="utf-8",
            )
            self.assertEqual(detect_patterns(load_inputs([p2], cat).observations, cat), [])

            # 12 builds across 4 ascendancies ALL in half 0 -> emitted, but TENTATIVE
            half0_ascs = [(c, a) for c, a in TEST_ASCS if ascendancy_half(a) == 0]
            p3 = tdir / "one_half_only.jsonl"
            p3.write_text(
                "\n".join(json.dumps(r) for r in make_rows([(c, a, 0.25) for c, a in half0_ascs * 3])) + "\n",
                encoding="utf-8",
            )
            found3 = detect_patterns(load_inputs([p3], cat).observations, cat)
            self.assertEqual(len(found3), 1)
            self.assertEqual(found3[0].confidence, "tentative")

            # Holds in half 0 (+0.28) but fails in half 1 (+0.00) -> TENTATIVE (or rejected)
            mixed = []
            for c, a in TEST_ASCS:
                if ascendancy_half(a) == 0:
                    mixed.extend([(c, a, 0.28)] * 3)  # 12 builds in half 0
                else:
                    mixed.append((c, a, 0.00))  # 4 builds in half 1 (overall 12/16 = 75% positive)
            p4 = tdir / "fails_second_half.jsonl"
            p4.write_text(
                "\n".join(json.dumps(r) for r in make_rows(mixed)) + "\n",
                encoding="utf-8",
            )
            found4 = detect_patterns(load_inputs([p4], cat).observations, cat)
            for pat in found4:
                self.assertEqual(pat.confidence, "tentative")

    def test_duplicate_and_near_duplicate_rows_count_once(self):
        with tempfile.TemporaryDirectory() as tmp:
            tdir = Path(tmp)
            entities, facts = _base_entities_and_facts()
            db_path = _make_synthetic_db(tdir / "scout.db", entities, facts)
            cat = load_catalog(db_path)

            # 3 builds repeated 10 times each (= 30 rows, slight gain jitter) must NOT reach 8 builds!
            dup_rows = []
            for rep in range(10):
                for idx, (cls_name, asc) in enumerate(TEST_ASCS[:3]):
                    dup_rows.append(
                        {
                            "build": f"dup_{idx}",
                            "class": cls_name,
                            "ascendancy": asc,
                            "uid": "support:sup_dex/Planted Value",
                            "name": "Planted Value",
                            "kind": "support:sup_dex",
                            "gain_u": 0.25 + rep * 0.001,
                            "expert": True,
                        }
                    )
            p_dup = tdir / "dups.jsonl"
            p_dup.write_text("\n".join(json.dumps(r) for r in dup_rows) + "\n", encoding="utf-8")
            loaded = load_inputs([p_dup], cat)
            self.assertEqual(len(loaded.observations), 3)
            self.assertEqual(loaded.collapsed_duplicates, 27)
            self.assertEqual(detect_patterns(loaded.observations, cat), [])

            # Even when >= 8 builds exist, duplicating every row 3x keeps build count exact.
            rows12 = []
            for b_idx in range(12):
                cls_name, asc = TEST_ASCS[b_idx % len(TEST_ASCS)]
                for rep in range(3):
                    rows12.append(
                        {
                            "build": f"real_{b_idx:02d}",
                            "class": cls_name,
                            "ascendancy": asc,
                            "uid": "support:sup_dex/Planted Value",
                            "name": "Planted Value",
                            "kind": "support:sup_dex",
                            "gain_u": 0.24 + rep * 0.002,
                            "expert": True,
                        }
                    )
            p12 = tdir / "dups12.jsonl"
            p12.write_text("\n".join(json.dumps(r) for r in rows12) + "\n", encoding="utf-8")
            loaded12 = load_inputs([p12], cat)
            pats12 = detect_patterns(loaded12.observations, cat)
            self.assertEqual(len(pats12), 1)
            self.assertEqual(pats12[0].builds, 12)
            self.assertEqual(loaded12.collapsed_duplicates, 24)

    def test_race_files_and_ablate_jsonl(self):
        with tempfile.TemporaryDirectory() as tmp:
            tdir = Path(tmp)
            entities, facts = _base_entities_and_facts()
            # Build table metadata for 16 race builds & 16 ablation builds
            builds_tbl = []
            for i in range(16):
                cls_name, asc = TEST_ASCS[i % len(TEST_ASCS)]
                builds_tbl.append(
                    (f"r{i:03d}", "snap1", cls_name, asc, 95, "Trade", "Lightning Arrow", 500000.0, 20000.0)
                )
                builds_tbl.append(
                    (f"a{i:03d}", "snap1", cls_name, asc, 95, "Trade", "Lightning Arrow", 500000.0, 20000.0)
                )
            db_path = _make_synthetic_db(tdir / "scout.db", entities, facts, builds=builds_tbl)

            # 1. Create synthetic c-<id>.json race directory (including 1 skipped build & 1 test d file)
            race_dir = tdir / "race1"
            race_dir.mkdir()
            (race_dir / "c-skip0.json").write_text(
                json.dumps({"id": "skip0", "test": "c", "skip": "too few supports"}),
                encoding="utf-8",
            )
            (race_dir / "d-ignore.json").write_text(
                json.dumps({"id": "r000", "test": "d", "strict": {"matches": []}}),
                encoding="utf-8",
            )
            for i in range(16):
                bid = f"r{i:03d}"
                bg1 = f"BgPiece {i % 10:02d}"
                bg1_id = f"SupportBg{i % 10:02d}"
                bg2 = f"BgPiece {(i + 3) % 10:02d}"
                bg2_id = f"SupportBg{(i + 3) % 10:02d}"
                # Expert uses Planted Value + Planted BlindSpot + bg1 + bg2
                # Model (local & fixed) picks Planted Value + Planted Trap + Planted Transfer + bg1
                found_ids = ["SupportPlantedValue", "SupportPlantedTrap", "SupportPlantedTransfer", bg1_id]
                found_names = ["Planted Value", "Planted Trap", "Planted Transfer", bg1]
                pt = {
                    "found": found_ids,
                    "names": found_names,
                    "value": math.log(550000.0),
                    "ratio": 1.10,
                    "reached": True,
                    "recovered": 0.5,
                    "review": {
                        "Planted Trap": [
                            "Supported Skills can only be used after you have moved a certain distance, but have massively increased Skill Speed."
                        ]
                    },
                }
                doc = {
                    "id": bid,
                    "test": "c",
                    "settings": [1000, 2],
                    "skill": "Lightning Arrow",
                    "expert": ["Planted Value", "Planted BlindSpot", bg1, bg2],
                    "original": {"skill": "Lightning Arrow", "delivery": "projectile", "dps": 500000.0},
                    "runs": [
                        {"method": "random", "seed": 0, "curve": {"1000": {"found": [bg2_id], "names": [bg2], "ratio": 0.6}}},
                        {"method": "fixed", "seed": 0, "curve": {"100": pt, "1000": pt}},
                        {"method": "local", "seed": 0, "curve": {"100": pt, "1000": pt}},
                        {"method": "local", "seed": 1, "curve": {"100": pt, "1000": pt}},
                    ],
                }
                (race_dir / f"c-{bid}.json").write_text(json.dumps(doc), encoding="utf-8")

            res_race, _, rep_race = run_review(
                db_path=db_path,
                input_paths=[race_dir],
                ledger_path=tdir / "race_ledger.json",
                out_path=tdir / "race_report.md",
                review_date="2026-12-25",
            )
            race_ids = {p.pattern_id for p in res_race.patterns}
            self.assertEqual(res_race.total_builds, 16)
            self.assertIn("value:support:sup_dex/Planted Value", race_ids)
            self.assertIn("blind_spot:support:sup_dex/Planted BlindSpot", race_ids)
            self.assertIn("trap:support:sup_str/Planted Trap", race_ids)
            self.assertIn("transfer:support:sup_int/Planted Transfer", race_ids)
            self.assertIn("calculator values, not in-game proof", rep_race)

            # 2. Create synthetic ablate.jsonl (with strict + exported, error row, and main-skill self-ablation)
            ablate_rows = []
            for i in range(16):
                bid = f"a{i:03d}"
                # Main skill self-ablation (dps_ratio = 0.0) should be excluded!
                ablate_rows.append(
                    {
                        "id": bid,
                        "mode": "strict",
                        "uid": "skill:act_dex/Lightning Arrow",
                        "kind": "skill:act_dex",
                        "dps_ratio": 0.0,
                        "ehp_ratio": 1.0,
                        "phys_hit_ratio": 1.0,
                        "ele_hit_ratio": 1.0,
                        "error": None,
                    }
                )
                # Error row should be skipped
                ablate_rows.append(
                    {
                        "id": bid,
                        "mode": "strict",
                        "uid": "support:sup_dex/BgPiece 00",
                        "kind": "support:sup_dex",
                        "dps_ratio": None,
                        "ehp_ratio": None,
                        "phys_hit_ratio": None,
                        "ele_hit_ratio": None,
                        "error": "undefined ratio",
                    }
                )
                # Exported row with huge inflated value should be ignored in favor of strict row
                ablate_rows.append(
                    {
                        "id": bid,
                        "mode": "exported",
                        "uid": "support:sup_dex/Planted BlindSpot",
                        "kind": "support:sup_dex",
                        "dps_ratio": 0.40,
                        "ehp_ratio": 1.0,
                        "phys_hit_ratio": 1.0,
                        "ele_hit_ratio": 1.0,
                        "error": None,
                    }
                )
                # Strict blind spot: removing does nothing (all ratios 1.0)
                ablate_rows.append(
                    {
                        "id": bid,
                        "mode": "strict",
                        "uid": "support:sup_dex/Planted BlindSpot",
                        "kind": "support:sup_dex",
                        "dps_ratio": 1.0,
                        "ehp_ratio": 1.0,
                        "phys_hit_ratio": 1.0,
                        "ele_hit_ratio": 1.0,
                        "error": None,
                    }
                )
                # Strict high-value support: removing cuts DPS to 0.55 (-ln 0.55 = 0.60, gain_u = 0.30)
                ablate_rows.append(
                    {
                        "id": bid,
                        "mode": "strict",
                        "uid": "support:sup_dex/Planted Value",
                        "kind": "support:sup_dex",
                        "dps_ratio": 0.55,
                        "ehp_ratio": 1.0,
                        "phys_hit_ratio": 1.0,
                        "ele_hit_ratio": 1.0,
                        "error": None,
                    }
                )
                # Background mild pieces (ratios ~0.95 -> gain_u ~0.025)
                for j in range(1, 7):
                    ablate_rows.append(
                        {
                            "id": bid,
                            "mode": "strict",
                            "uid": f"support:sup_dex/BgPiece {j:02d}",
                            "kind": "support:sup_dex",
                            "dps_ratio": 0.94,
                            "ehp_ratio": 0.99,
                            "phys_hit_ratio": 1.0,
                            "ele_hit_ratio": 1.0,
                            "error": None,
                        }
                    )
            ablate_path = tdir / "ablate.jsonl"
            ablate_path.write_text(
                "\n".join(json.dumps(r) for r in ablate_rows) + "\n", encoding="utf-8"
            )
            res_ab, _, _ = run_review(
                db_path=db_path,
                input_paths=[ablate_path],
                ledger_path=tdir / "ab_ledger.json",
                out_path=tdir / "ab_report.md",
                review_date="2026-12-25",
            )
            ab_ids = {p.pattern_id for p in res_ab.patterns}
            self.assertIn("value:support:sup_dex/Planted Value", ab_ids)
            self.assertIn("blind_spot:support:sup_dex/Planted BlindSpot", ab_ids)
            self.assertNotIn("value:skill:act_dex/Lightning Arrow", ab_ids)

    def test_ledger_transitions_and_same_date_idempotency(self):
        with tempfile.TemporaryDirectory() as tmp:
            tdir = Path(tmp)
            entities, facts = _base_entities_and_facts()
            db_path = _make_synthetic_db(tdir / "scout.db", entities, facts)
            ledger_path = tdir / "docs/patterns/ledger.json"
            out1 = tdir / "docs/patterns/2026-12-20.md"
            out2 = tdir / "docs/patterns/2026-12-22.md"
            out3 = tdir / "docs/patterns/2026-12-25.md"

            rows_day1 = _build_planted_pieces_rows(seed=101)
            f1 = tdir / "day1.jsonl"
            f1.write_text("\n".join(json.dumps(r) for r in rows_day1) + "\n", encoding="utf-8")

            # Day 1: everything is NEW
            _, led1, rep1 = run_review(
                db_path=db_path,
                input_paths=[f1],
                ledger_path=ledger_path,
                out_path=out1,
                review_date="2026-12-20",
            )
            led1_text = ledger_path.read_text(encoding="utf-8")
            self.assertEqual(led1["patterns"]["value:support:sup_dex/Planted Value"]["status"], "new")
            self.assertEqual(led1["patterns"]["trap:support:sup_str/Planted Trap"]["status"], "new")

            # Re-run on SAME DATE and SAME DATA -> exact byte-for-byte identical ledger & report
            _, _, rep1_again = run_review(
                db_path=db_path,
                input_paths=[f1],
                ledger_path=ledger_path,
                out_path=out1,
                review_date="2026-12-20",
            )
            self.assertEqual(ledger_path.read_text(encoding="utf-8"), led1_text)
            self.assertEqual(rep1_again, rep1)

            # Day 2: remove Planted Trap so it becomes BROKEN; Planted Value stays HOLDING
            rows_day2 = [r for r in rows_day1 if r["uid"] != "support:sup_str/Planted Trap"]
            f2 = tdir / "day2.jsonl"
            f2.write_text("\n".join(json.dumps(r) for r in rows_day2) + "\n", encoding="utf-8")
            _, led2, rep2 = run_review(
                db_path=db_path,
                input_paths=[f2],
                ledger_path=ledger_path,
                out_path=out2,
                review_date="2026-12-22",
            )
            p_val = led2["patterns"]["value:support:sup_dex/Planted Value"]
            p_trap = led2["patterns"]["trap:support:sup_str/Planted Trap"]
            self.assertEqual(p_val["status"], "holding")
            self.assertEqual(p_val["first_seen"], "2026-12-20")
            self.assertEqual(p_val["last_seen"], "2026-12-22")
            self.assertEqual(len(p_val["history"]), 2)

            self.assertEqual(p_trap["status"], "broken")
            self.assertEqual(p_trap["first_seen"], "2026-12-20")
            self.assertEqual(p_trap["last_seen"], "2026-12-20")
            self.assertEqual(len(p_trap["history"]), 2)
            self.assertFalse(p_trap["history"][-1]["present"])
            self.assertIn("Broken: **Planted Trap**", rep2)

            # Re-run Day 2 on same date -> still identical!
            led2_text = ledger_path.read_text(encoding="utf-8")
            _, _, rep2_again = run_review(
                db_path=db_path,
                input_paths=[f2],
                ledger_path=ledger_path,
                out_path=out2,
                review_date="2026-12-22",
            )
            self.assertEqual(ledger_path.read_text(encoding="utf-8"), led2_text)
            self.assertEqual(rep2_again, rep2)

            # Day 3: Planted Trap returns -> transitions back to HOLDING, history preserved (3 entries)
            _, led3, _ = run_review(
                db_path=db_path,
                input_paths=[f1],
                ledger_path=ledger_path,
                out_path=out3,
                review_date="2026-12-25",
            )
            p_trap3 = led3["patterns"]["trap:support:sup_str/Planted Trap"]
            self.assertEqual(p_trap3["status"], "holding")
            self.assertEqual(p_trap3["first_seen"], "2026-12-20")
            self.assertEqual(p_trap3["last_seen"], "2026-12-25")
            self.assertEqual([h["status"] for h in p_trap3["history"]], ["new", "broken", "holding"])
            self.assertEqual(len(led3["reviews"]), 3)

    def test_determinism_under_row_reordering(self):
        with tempfile.TemporaryDirectory() as tmp:
            tdir = Path(tmp)
            entities, facts = _base_entities_and_facts()
            db_path = _make_synthetic_db(tdir / "scout.db", entities, facts)

            rows = _build_planted_pieces_rows(seed=42)
            f_a = tdir / "a.jsonl"
            f_b = tdir / "b.jsonl"
            f_a.write_text("\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")
            rev_rows = list(rows)
            random.Random(999).shuffle(rev_rows)
            f_b.write_text("\n".join(json.dumps(r) for r in rev_rows) + "\n", encoding="utf-8")

            res_a, led_a, rep_a = run_review(
                db_path=db_path,
                input_paths=[f_a],
                ledger_path=tdir / "led_a.json",
                out_path=tdir / "rep_a.md",
                review_date="2026-12-25",
            )
            res_b, led_b, rep_b = run_review(
                db_path=db_path,
                input_paths=[f_b],
                ledger_path=tdir / "led_b.json",
                out_path=tdir / "rep_b.md",
                review_date="2026-12-25",
            )
            self.assertEqual(res_a.patterns, res_b.patterns)
            self.assertEqual(res_a.shuffle, res_b.shuffle)
            self.assertEqual(led_a, led_b)
            self.assertEqual(rep_a, rep_b)

    def test_missing_or_empty_inputs_and_malformed_lines(self):
        with tempfile.TemporaryDirectory() as tmp:
            tdir = Path(tmp)
            empty_dir = tdir / "empty_dir"
            empty_dir.mkdir()
            empty_file = tdir / "empty.jsonl"
            empty_file.write_text("", encoding="utf-8")
            broken_file = tdir / "partial.jsonl"
            broken_file.write_text('{"build":"b1","uid":"u1"}\n{"truncated": true\n', encoding="utf-8")

            # Missing DB, missing input path, empty dir, empty file, partial JSON line
            res, led, rep = run_review(
                db_path=tdir / "does_not_exist.db",
                input_paths=[tdir / "missing.jsonl", empty_dir, empty_file, broken_file],
                ledger_path=tdir / "ledger.json",
                out_path=tdir / "report.md",
                review_date="2026-12-25",
            )
            self.assertEqual(res.patterns, [])
            self.assertEqual(res.total_builds, 0)
            self.assertEqual(len(led["reviews"]), 1)
            self.assertIn("calculator values, not in-game proof", rep)
            self.assertIn("Notes:", rep)

            # Entity-only DB (no build / build_piece tables) also works cleanly
            entities, facts = _base_entities_and_facts()
            ent_db = _make_synthetic_db(
                tdir / "entity_only.db", entities, facts, include_build_tables=False
            )
            res2, _, _ = run_review(
                db_path=ent_db,
                input_paths=[],
                ledger_path=tdir / "ledger2.json",
                out_path=tdir / "report2.md",
                review_date="2026-12-25",
            )
            self.assertEqual(res2.patterns, [])

    def test_report_cap_five_per_type(self):
        with tempfile.TemporaryDirectory() as tmp:
            tdir = Path(tmp)
            entities, facts = _base_entities_and_facts()
            for k in range(7):
                entities.append(
                    {
                        "uid": f"support:sup_dex/TopValue {k}",
                        "kind": "support:sup_dex",
                        "name": f"TopValue {k}",
                        "text": ["Supported Skills deal 35% more Damage."],
                    }
                )
            db_path = _make_synthetic_db(tdir / "scout.db", entities, facts)
            rows = []
            for b_idx in range(16):
                cls_name, asc = TEST_ASCS[b_idx % len(TEST_ASCS)]
                for k in range(7):
                    rows.append(
                        {
                            "build": f"b{b_idx:02d}",
                            "class": cls_name,
                            "ascendancy": asc,
                            "uid": f"support:sup_dex/TopValue {k}",
                            "name": f"TopValue {k}",
                            "kind": "support:sup_dex",
                            "gain_u": 0.25 + k * 0.02,
                            "expert": True,
                        }
                    )
                for i in range(12):
                    rows.append(
                        {
                            "build": f"b{b_idx:02d}",
                            "class": cls_name,
                            "ascendancy": asc,
                            "uid": f"support:sup_dex/BgPiece {i:02d}",
                            "name": f"BgPiece {i:02d}",
                            "kind": "support:sup_dex",
                            "gain_u": 0.01,
                            "expert": False,
                        }
                    )
            p_file = tdir / "many.jsonl"
            p_file.write_text("\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")
            res, _, rep = run_review(
                db_path=db_path,
                input_paths=[p_file],
                ledger_path=tdir / "ledger.json",
                out_path=tdir / "report.md",
                review_date="2026-12-25",
            )
            value_pats = [p for p in res.patterns if p.pattern_type == "value"]
            self.assertEqual(len(value_pats), 7)
            # Extract lines under "## 1. Value" until "## 2. Transfer"
            sec = rep.split("## 1. Value")[1].split("## 2. Transfer")[0]
            shown_bullets = [ln for ln in sec.splitlines() if ln.startswith("- **")]
            self.assertEqual(len(shown_bullets), MAX_PER_TYPE)
            self.assertIn("capped at 5 per type", sec)

    def test_real_entities_catch_quotes_verbatim(self):
        entities_json = ROOT / "data/entities.json"
        data = json.loads(entities_json.read_text(encoding="utf-8"))
        subset = [
            e
            for e in data
            if e["name"] in ("Zerphi's Infamy", "Hit and Run", "Minion Pact I", "Concentrated Area")
        ]
        self.assertEqual(len(subset), 4)
        with tempfile.TemporaryDirectory() as tmp:
            db_path = _make_synthetic_db(Path(tmp) / "real_sub.db", subset, [])
            cat = load_catalog(db_path)
            for e in subset:
                quote, sev = find_catch_quote(e["uid"], cat)
                self.assertIsNotNone(quote, f"missing catch quote for {e['name']}")
                self.assertGreaterEqual(sev, 2, f"weak severity for {e['name']}: {quote}")
                # Must be verbatim substring of one text line
                self.assertTrue(
                    any(quote in line for line in e["text"]),
                    f"quote not verbatim in {e['name']}: {quote}",
                )

    def test_cli_end_to_end(self):
        with tempfile.TemporaryDirectory() as tmp:
            tdir = Path(tmp)
            entities, facts = _base_entities_and_facts()
            db_path = _make_synthetic_db(tdir / "scout.db", entities, facts)
            pieces_path = tdir / "pieces.jsonl"
            pieces_path.write_text(
                "\n".join(json.dumps(r) for r in _build_planted_pieces_rows()) + "\n",
                encoding="utf-8",
            )
            ledger_path = tdir / "out/ledger.json"
            out_path = tdir / "out/2026-12-25.md"

            buf = StringIO()
            with redirect_stdout(buf):
                rc = cli_main(
                    [
                        "review",
                        "--db",
                        str(db_path),
                        "--inputs",
                        str(pieces_path),
                        "--ledger",
                        str(ledger_path),
                        "--out",
                        str(out_path),
                        "--date",
                        "2026-12-25",
                    ]
                )
            self.assertEqual(rc, 0)
            self.assertTrue(ledger_path.is_file())
            self.assertTrue(out_path.is_file())
            self.assertIn("Pattern review (2026-12-25)", buf.getvalue())

            # Also verify `python3 -m tools.patterns review ...` subprocess invocation
            proc = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "tools.patterns",
                    "review",
                    "--db",
                    str(db_path),
                    "--inputs",
                    str(pieces_path),
                    "--ledger",
                    str(ledger_path),
                    "--out",
                    str(out_path),
                    "--date",
                    "2026-12-25",
                ],
                cwd=ROOT,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            loaded_led = load_ledger(ledger_path)
            self.assertEqual(len(loaded_led["reviews"]), 1)

    def test_ladder_usage_gates_trap_and_transfer(self):
        with tempfile.TemporaryDirectory() as tmp:
            tdir = Path(tmp)
            entities, facts = _base_entities_and_facts()
            # 40 ladder builds across 4 classes where Planted Trap & Planted Transfer are widely used!
            builds_tbl = []
            bp_tbl = []
            for i in range(40):
                cls_name, asc = TEST_ASCS[i % len(TEST_ASCS)]
                bid = f"lad{i:03d}"
                builds_tbl.append((bid, "snap1", cls_name, asc, 95, "Trade", "Spark", 400000.0, 20000.0))
                if i < 10:  # 25% overall ladder usage -> NOT a trap!
                    bp_tbl.append((bid, "support:sup_str/Planted Trap"))
                if i % 2 == 0:  # 50% ladder usage in every class -> NOT a transfer!
                    bp_tbl.append((bid, "support:sup_int/Planted Transfer"))
            db_path = _make_synthetic_db(
                tdir / "scout.db", entities, facts, builds=builds_tbl, build_pieces=bp_tbl
            )
            pieces_path = tdir / "pieces.jsonl"
            pieces_path.write_text(
                "\n".join(json.dumps(r) for r in _build_planted_pieces_rows()) + "\n",
                encoding="utf-8",
            )
            cat = load_catalog(db_path)
            loaded = load_inputs([pieces_path], cat)
            pids = {p.pattern_id for p in detect_patterns(loaded.observations, cat)}
            self.assertNotIn("trap:support:sup_str/Planted Trap", pids)
            self.assertNotIn("transfer:support:sup_int/Planted Transfer", pids)

    def test_pure_noise_ablate_and_race(self):
        with tempfile.TemporaryDirectory() as tmp:
            tdir = Path(tmp)
            entities, facts = _base_entities_and_facts()
            builds_tbl = []
            for i in range(32):
                cls_name, asc = TEST_ASCS[i % len(TEST_ASCS)]
                builds_tbl.append((f"nb{i:03d}", "snap1", cls_name, asc, 95, "Trade", "Spark", 400000.0, 20000.0))
            db_path = _make_synthetic_db(tdir / "scout.db", entities, facts, builds=builds_tbl)
            cat = load_catalog(db_path)
            rng = random.Random(31415)

            # Random ablation ratios across 32 builds x 20 supports
            ab_rows = []
            for i in range(32):
                bid = f"nb{i:03d}"
                for j in range(20):
                    r_dps = math.exp(-rng.gauss(0.08, 0.08))
                    r_ehp = math.exp(-rng.gauss(0.02, 0.04))
                    ab_rows.append(
                        {
                            "id": bid,
                            "mode": "strict",
                            "uid": f"support:sup_dex/BgPiece {j:02d}",
                            "kind": "support:sup_dex",
                            "dps_ratio": max(0.05, r_dps),
                            "ehp_ratio": max(0.05, r_ehp),
                            "phys_hit_ratio": 1.0,
                            "ele_hit_ratio": 1.0,
                            "error": None,
                        }
                    )
            ab_path = tdir / "noise_ablate.jsonl"
            ab_path.write_text("\n".join(json.dumps(r) for r in ab_rows) + "\n", encoding="utf-8")
            ab_pats = detect_patterns(load_inputs([ab_path], cat).observations, cat)
            self.assertEqual([p for p in ab_pats if p.confidence == "confirmed"], [])

            # Random race files: 5 random local seeds + random expert supports from 24-support pool
            rdir = tdir / "noise_race"
            rdir.mkdir()
            pool_ids = [f"SupportBg{j:02d}" for j in range(24)]
            pool_names = [f"BgPiece {j:02d}" for j in range(24)]
            for i in range(32):
                bid = f"nb{i:03d}"
                exp_idx = rng.sample(range(24), 4)
                runs = []
                for seed in range(5):
                    pick_idx = rng.sample(range(24), 4)
                    pt = {
                        "found": [pool_ids[k] for k in pick_idx],
                        "names": [pool_names[k] for k in pick_idx],
                        "ratio": rng.uniform(0.85, 1.05),
                        "reached": True,
                        "recovered": 0.2,
                        "review": {},
                    }
                    runs.append({"method": "local", "seed": seed, "curve": {"1000": pt}})
                doc = {
                    "id": bid,
                    "test": "c",
                    "settings": [1000, 5],
                    "skill": "Spark",
                    "expert": [pool_names[k] for k in exp_idx],
                    "original": {"skill": "Spark", "delivery": "projectile", "dps": 400000.0},
                    "runs": runs,
                }
                (rdir / f"c-{bid}.json").write_text(json.dumps(doc), encoding="utf-8")
            race_pats = detect_patterns(load_inputs([rdir], cat).observations, cat)
            self.assertEqual([p for p in race_pats if p.confidence == "confirmed"], [])
            self.assertLessEqual(len(race_pats), 1)


if __name__ == "__main__":
    unittest.main()
