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
            "uid": "support:sup_dex/Shock Prod A",
            "kind": "support:sup_dex",
            "name": "Shock Prod A",
            "id": "SupportShockProdA",
            "text": ["All hits always Shock enemies."],
        },
        {
            "uid": "support:sup_int/Shock Prod B",
            "kind": "support:sup_int",
            "name": "Shock Prod B",
            "id": "SupportShockProdB",
            "text": ["Hits inflict Shock with 50% increased effect."],
        },
        {
            "uid": "support:sup_str/Shock Prod C",
            "kind": "support:sup_str",
            "name": "Shock Prod C",
            "id": "SupportShockProdC",
            "text": ["Critical hits inflict Shock."],
        },
        {
            "uid": "support:sup_str/Planted TradeTrap",
            "kind": "support:sup_str",
            "name": "Planted TradeTrap",
            "id": "SupportPlantedTradeTrap",
            "text": ["Supported Skills deal 25% more Damage, causing area to be smaller."],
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
        ("support:sup_dex/Shock Prod A", "enemy", "inflict", "shock", "All hits always Shock enemies."),
        ("support:sup_int/Shock Prod B", "enemy", "inflict", "shock", "Hits inflict Shock with 50% increased effect."),
        ("support:sup_str/Shock Prod C", "enemy", "inflict", "shock", "Critical hits inflict Shock."),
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
        for uid, nm, kind in (
            ("support:sup_dex/Shock Prod A", "Shock Prod A", "support:sup_dex"),
            ("support:sup_int/Shock Prod B", "Shock Prod B", "support:sup_int"),
            ("support:sup_str/Shock Prod C", "Shock Prod C", "support:sup_str"),
        ):
            rows.append(
                {
                    "build": bid,
                    "class": cls_name,
                    "ascendancy": asc,
                    "skill": skill,
                    "delivery": "projectile",
                    "uid": uid,
                    "name": nm,
                    "kind": kind,
                    "slot": "support",
                    "points": None,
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
            # Every piece uid appears in at most one piece-level type.
            piece_uids = [p.uid for p in result.patterns if p.uid is not None]
            self.assertEqual(len(piece_uids), len(set(piece_uids)))

            # 1. value
            self.assertIn("value:pieces:support:sup_dex/Planted Value", by_id)
            p_val = by_id["value:pieces:support:sup_dex/Planted Value"]
            self.assertEqual(p_val.confidence, "confirmed")
            self.assertEqual(p_val.builds, 24)
            self.assertEqual(p_val.ascendancies, 8)
            self.assertIn("projectile", p_val.summary)

            # 2. transfer (3 underused classes: Monk, Warrior, Witch; Ranger is home class)
            self.assertIn("transfer:pieces:support:sup_int/Planted Transfer", by_id)
            p_tr = by_id["transfer:pieces:support:sup_int/Planted Transfer"]
            self.assertEqual(p_tr.confidence, "confirmed")
            self.assertEqual(p_tr.classes, 3)
            self.assertEqual(p_tr.builds, 18)
            self.assertIn("Ranger", p_tr.summary)
            self.assertNotIn("value:pieces:support:sup_int/Planted Transfer", by_id)

            # 3. blind_spot
            self.assertIn("blind_spot:pieces:support:sup_dex/Planted BlindSpot", by_id)
            p_bs = by_id["blind_spot:pieces:support:sup_dex/Planted BlindSpot"]
            self.assertEqual(p_bs.confidence, "confirmed")
            self.assertEqual(p_bs.builds, 24)

            # 4. trap (with verbatim catch quote, excluded from value/transfer)
            self.assertIn("trap:pieces:support:sup_str/Planted Trap", by_id)
            p_trap = by_id["trap:pieces:support:sup_str/Planted Trap"]
            self.assertEqual(p_trap.confidence, "confirmed")
            self.assertIn("can only be used after you have moved", p_trap.quote or "")
            self.assertNotIn("value:pieces:support:sup_str/Planted Trap", by_id)
            self.assertNotIn("transfer:pieces:support:sup_str/Planted Trap", by_id)

            # 5. mechanic (produces: shock)
            self.assertIn("mechanic:pieces:produces:shock", by_id)
            p_mech = by_id["mechanic:pieces:produces:shock"]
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
            self.assertIn("value:pieces:support:sup_dex/Context Value@delivery=projectile", pids)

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
                    ("support:sup_dex/Shock Prod A", "Shock Prod A", "support:sup_dex"),
                    ("support:sup_int/Shock Prod B", "Shock Prod B", "support:sup_int"),
                    ("support:sup_str/Shock Prod C", "Shock Prod C", "support:sup_str"),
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
            self.assertIn("value:race:support:sup_dex/Planted Value", race_ids)
            self.assertIn("blind_spot:race:support:sup_dex/Planted BlindSpot", race_ids)
            self.assertIn("trap:race:support:sup_str/Planted Trap", race_ids)
            self.assertIn("transfer:race:support:sup_int/Planted Transfer", race_ids)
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
            self.assertIn("value:ablate:support:sup_dex/Planted Value", ab_ids)
            self.assertIn("blind_spot:ablate:support:sup_dex/Planted BlindSpot", ab_ids)
            self.assertNotIn("value:ablate:skill:act_dex/Lightning Arrow", ab_ids)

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
            self.assertEqual(led1["patterns"]["value:pieces:support:sup_dex/Planted Value"]["status"], "new")
            self.assertEqual(led1["patterns"]["trap:pieces:support:sup_str/Planted Trap"]["status"], "new")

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
            p_val = led2["patterns"]["value:pieces:support:sup_dex/Planted Value"]
            p_trap = led2["patterns"]["trap:pieces:support:sup_str/Planted Trap"]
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
            p_trap3 = led3["patterns"]["trap:pieces:support:sup_str/Planted Trap"]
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
        if not entities_json.is_file():
            self.skipTest("Run python3 setup_scout.py to generate data/entities.json")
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
            # 40 ladder builds across 4 classes where Planted TradeTrap (non-HARD) & Planted Transfer are widely used,
            # while Planted Trap (HARD) still stays in trap even if on ladder (Defect 3).
            builds_tbl = []
            bp_tbl = []
            for i in range(40):
                cls_name, asc = TEST_ASCS[i % len(TEST_ASCS)]
                bid = f"lad{i:03d}"
                builds_tbl.append((bid, "snap1", cls_name, asc, 95, "Trade", "Spark", 400000.0, 20000.0))
                if i < 10:  # 25% overall ladder usage -> non-HARD trade trap gated out!
                    bp_tbl.append((bid, "support:sup_str/Planted TradeTrap"))
                    bp_tbl.append((bid, "support:sup_str/Planted Trap"))
                if i % 2 == 0:  # 50% ladder usage in every class -> NOT a transfer!
                    bp_tbl.append((bid, "support:sup_int/Planted Transfer"))
            db_path = _make_synthetic_db(
                tdir / "scout.db", entities, facts, builds=builds_tbl, build_pieces=bp_tbl
            )
            rows = _build_planted_pieces_rows()
            # Also add Planted TradeTrap (non-HARD trade cost) with high gain, expert=False
            for b_idx in range(24):
                cls_name, asc = TEST_ASCS[b_idx % len(TEST_ASCS)]
                rows.append(
                    {
                        "build": f"b{b_idx:03d}",
                        "class": cls_name,
                        "ascendancy": asc,
                        "skill": "Spark",
                        "delivery": "projectile",
                        "uid": "support:sup_str/Planted TradeTrap",
                        "name": "Planted TradeTrap",
                        "kind": "support:sup_str",
                        "slot": "support",
                        "points": None,
                        "gain_u": 0.26,
                        "gain_dps": 0.52,
                        "gain_survival": 0.0,
                        "expert": False,
                    }
                )
            pieces_path = tdir / "pieces.jsonl"
            pieces_path.write_text(
                "\n".join(json.dumps(r) for r in rows) + "\n",
                encoding="utf-8",
            )
            cat = load_catalog(db_path)
            loaded = load_inputs([pieces_path], cat)
            pids = {p.pattern_id for p in detect_patterns(loaded.observations, cat)}
            # Non-HARD trade trap gated by ladder usage -> not a trap
            self.assertNotIn("trap:pieces:support:sup_str/Planted TradeTrap", pids)
            # Transfer gated by 50% ladder usage in every class -> not a transfer
            self.assertNotIn("transfer:pieces:support:sup_int/Planted Transfer", pids)
            # HARD piece STILL stays in trap and NEVER leaks into value or transfer (Defect 3)
            self.assertIn("trap:pieces:support:sup_str/Planted Trap", pids)
            self.assertNotIn("value:pieces:support:sup_str/Planted Trap", pids)
            self.assertNotIn("transfer:pieces:support:sup_str/Planted Trap", pids)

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

    def test_defect1_test_e_baseline_over_expert_and_missing_expert_slot(self):
        """Defect 1 (Test E): baseline is expert unique in same build & slot; missing expert slot dropped."""
        with tempfile.TemporaryDirectory() as tmp:
            tdir = Path(tmp)
            entities = [
                {
                    "uid": "unique:body/Expert Chest",
                    "kind": "unique:body",
                    "name": "Expert Chest",
                    "text": ["+100 to maximum Life"],
                },
                {
                    "uid": "unique:body/LooksGoodVsEmpty",
                    "kind": "unique:body",
                    "name": "LooksGoodVsEmpty",
                    "text": ["+80 to maximum Life"],
                },
                {
                    "uid": "unique:body/TrueUpgrade",
                    "kind": "unique:body",
                    "name": "TrueUpgrade",
                    "text": ["+150 to maximum Life", "+50 to Spirit"],
                },
                {
                    "uid": "unique:ring/OrphanSlotRing",
                    "kind": "unique:ring",
                    "name": "OrphanSlotRing",
                    "text": ["+40 to all Attributes"],
                },
            ]
            for i in range(10):
                entities.append(
                    {
                        "uid": f"unique:body/FillerChest {i:02d}",
                        "kind": "unique:body",
                        "name": f"FillerChest {i:02d}",
                        "text": ["+20 to Armour"],
                    }
                )
            db_path = _make_synthetic_db(tdir / "scout.db", entities, [])
            rows = []
            for b_idx in range(16):
                cls_name, asc = TEST_ASCS[b_idx % len(TEST_ASCS)]
                bid = f"e{b_idx:03d}"
                # Expert chest has gain_u = +0.18 vs empty slot.
                rows.append(
                    {
                        "test": "e",
                        "build": bid,
                        "class": cls_name,
                        "ascendancy": asc,
                        "skill": "Lightning Arrow",
                        "delivery": "attack",
                        "slot": "Body Armour",
                        "points": 0,
                        "expert": True,
                        "uid": "unique:body/Expert Chest",
                        "name": "Expert Chest",
                        "kind": "unique:body",
                        "gain_u": 0.18,
                        "gain_dps": 0.10,
                        "gain_survival": 0.26,
                    }
                )
                # LooksGoodVsEmpty has +0.15 vs empty slot, but -0.03 vs Expert Chest -> must NOT appear!
                rows.append(
                    {
                        "test": "e",
                        "build": bid,
                        "class": cls_name,
                        "ascendancy": asc,
                        "skill": "Lightning Arrow",
                        "delivery": "attack",
                        "slot": "Body Armour",
                        "points": 0,
                        "expert": False,
                        "uid": "unique:body/LooksGoodVsEmpty",
                        "name": "LooksGoodVsEmpty",
                        "kind": "unique:body",
                        "gain_u": 0.15,
                        "gain_dps": 0.08,
                        "gain_survival": 0.22,
                    }
                )
                # TrueUpgrade has +0.28 vs empty slot -> adv_u = +0.10 over Expert Chest!
                rows.append(
                    {
                        "test": "e",
                        "build": bid,
                        "class": cls_name,
                        "ascendancy": asc,
                        "skill": "Lightning Arrow",
                        "delivery": "attack",
                        "slot": "Body Armour",
                        "points": 0,
                        "expert": False,
                        "uid": "unique:body/TrueUpgrade",
                        "name": "TrueUpgrade",
                        "kind": "unique:body",
                        "gain_u": 0.28,
                        "gain_dps": 0.18,
                        "gain_survival": 0.38,
                    }
                )
                for i in range(10):
                    rows.append(
                        {
                            "test": "e",
                            "build": bid,
                            "class": cls_name,
                            "ascendancy": asc,
                            "skill": "Lightning Arrow",
                            "delivery": "attack",
                            "slot": "Body Armour",
                            "points": 0,
                            "expert": False,
                            "uid": f"unique:body/FillerChest {i:02d}",
                            "name": f"FillerChest {i:02d}",
                            "kind": "unique:body",
                            "gain_u": 0.05,
                            "gain_dps": 0.0,
                            "gain_survival": 0.10,
                        }
                    )
                # Build-slot Ring 2 has NO expert row -> must be skipped completely!
                rows.append(
                    {
                        "test": "e",
                        "build": bid,
                        "class": cls_name,
                        "ascendancy": asc,
                        "skill": "Lightning Arrow",
                        "delivery": "attack",
                        "slot": "Ring 2",
                        "points": 0,
                        "expert": False,
                        "uid": "unique:ring/OrphanSlotRing",
                        "name": "OrphanSlotRing",
                        "kind": "unique:ring",
                        "gain_u": 0.50,
                        "gain_dps": 0.50,
                        "gain_survival": 0.50,
                    }
                )

            p_file = tdir / "e_pieces.jsonl"
            p_file.write_text("\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")
            cat = load_catalog(db_path)
            loaded = load_inputs([p_file], cat)

            # OrphanSlotRing (slot without expert row) must be completely absent
            obs_uids = {o.uid for o in loaded.observations}
            self.assertNotIn("unique:ring/OrphanSlotRing", obs_uids)
            self.assertTrue(any("without an expert row" in n for n in loaded.notes))

            # Verify computed advantages relative to Expert Chest
            lg_obs = [o for o in loaded.observations if o.uid == "unique:body/LooksGoodVsEmpty"]
            self.assertEqual(len(lg_obs), 16)
            self.assertAlmostEqual(lg_obs[0].gain_u, -0.03, places=6)
            self.assertAlmostEqual(lg_obs[0].gain_dps or 0.0, -0.02, places=6)
            self.assertAlmostEqual(lg_obs[0].gain_survival or 0.0, -0.04, places=6)
            self.assertFalse(lg_obs[0].beats_expert)

            tu_obs = [o for o in loaded.observations if o.uid == "unique:body/TrueUpgrade"]
            self.assertAlmostEqual(tu_obs[0].gain_u, 0.10, places=6)
            self.assertTrue(tu_obs[0].beats_expert)
            self.assertEqual(tu_obs[0].replaced_name, "Expert Chest")

            res, _, rep = run_review(
                db_path=db_path,
                input_paths=[p_file],
                ledger_path=tdir / "led.json",
                out_path=tdir / "rep.md",
                review_date="2026-12-25",
            )
            pat_uids = {p.uid for p in res.patterns if p.uid}
            self.assertNotIn("unique:body/LooksGoodVsEmpty", pat_uids)
            self.assertNotIn("unique:ring/OrphanSlotRing", pat_uids)
            self.assertIn("unique:body/TrueUpgrade", pat_uids)
            self.assertIn("unique adv vs expert", rep)

    def test_defect1_test_f_per_point_relative_to_build_median(self):
        """Defect 1 (Test F): gain_u per point relative to median per-point gain of notables in that build."""
        with tempfile.TemporaryDirectory() as tmp:
            tdir = Path(tmp)
            entities = [
                {
                    "uid": "notable/Efficient Notable",
                    "kind": "notable",
                    "name": "Efficient Notable",
                    "text": ["30% increased Attack Damage"],
                },
                {
                    "uid": "notable/Expensive Notable",
                    "kind": "notable",
                    "name": "Expensive Notable",
                    "text": ["20% increased Attack Damage"],
                },
                {
                    "uid": "notable/Expert Notable",
                    "kind": "notable",
                    "name": "Expert Notable",
                    "text": ["15% increased Attack Damage"],
                },
            ]
            for i in range(12):
                entities.append(
                    {
                        "uid": f"notable/BgNotable {i:02d}",
                        "kind": "notable",
                        "name": f"BgNotable {i:02d}",
                        "text": ["8% increased Armour"],
                    }
                )
            db_path = _make_synthetic_db(tdir / "scout.db", entities, [])
            rows = []
            for b_idx in range(16):
                cls_name, asc = TEST_ASCS[b_idx % len(TEST_ASCS)]
                bid = f"f{b_idx:03d}"
                # 12 background notables: gain_u=0.005 over 5 points -> 0.001 U/pt (build median = 0.001)
                for i in range(12):
                    rows.append(
                        {
                            "test": "f",
                            "build": bid,
                            "class": cls_name,
                            "ascendancy": asc,
                            "skill": "Crossbow Shot",
                            "delivery": "attack",
                            "slot": None,
                            "points": 5,
                            "expert": False,
                            "uid": f"notable/BgNotable {i:02d}",
                            "name": f"BgNotable {i:02d}",
                            "kind": "notable",
                            "gain_u": 0.005,
                            "gain_dps": 0.006,
                            "gain_survival": 0.004,
                        }
                    )
                # Expensive Notable: higher total gain (0.015) but costs 15 points -> 0.001 U/pt (rel = 0.0)!
                rows.append(
                    {
                        "test": "f",
                        "build": bid,
                        "class": cls_name,
                        "ascendancy": asc,
                        "skill": "Crossbow Shot",
                        "delivery": "attack",
                        "slot": None,
                        "points": 15,
                        "expert": True,
                        "uid": "notable/Expensive Notable",
                        "name": "Expensive Notable",
                        "kind": "notable",
                        "gain_u": 0.015,
                        "gain_dps": 0.030,
                        "gain_survival": 0.0,
                    }
                )
                # Efficient Notable: gain_u=0.045 over 3 points -> 0.015 U/pt (rel = +0.014 U/pt!)
                rows.append(
                    {
                        "test": "f",
                        "build": bid,
                        "class": cls_name,
                        "ascendancy": asc,
                        "skill": "Crossbow Shot",
                        "delivery": "attack",
                        "slot": None,
                        "points": 3,
                        "expert": True,
                        "uid": "notable/Efficient Notable",
                        "name": "Efficient Notable",
                        "kind": "notable",
                        "gain_u": 0.045,
                        "gain_dps": 0.080,
                        "gain_survival": 0.010,
                    }
                )

            f_file = tdir / "f_pieces.jsonl"
            f_file.write_text("\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")
            cat = load_catalog(db_path)
            loaded = load_inputs([f_file], cat)

            eff_obs = [o for o in loaded.observations if o.uid == "notable/Efficient Notable"]
            exp_obs = [o for o in loaded.observations if o.uid == "notable/Expensive Notable"]
            self.assertAlmostEqual(eff_obs[0].gain_u, 0.014, places=6)
            self.assertAlmostEqual(exp_obs[0].gain_u, 0.0, places=6)

            res, _, rep = run_review(
                db_path=db_path,
                input_paths=[f_file],
                ledger_path=tdir / "led.json",
                out_path=tdir / "rep.md",
                review_date="2026-12-25",
            )
            pids = {p.pattern_id for p in res.patterns}
            self.assertIn("value:test_f:notable/Efficient Notable", pids)
            self.assertNotIn("value:test_f:notable/Expensive Notable", pids)
            self.assertIn("notable U/pt vs build median", rep)

    def test_defect1_never_mix_scales_in_one_ranking_and_name_scale_each_line(self):
        """Defect 1 (scales): never mix Test E, Test F, ablation, or race in one ranking; name scale per line."""
        with tempfile.TemporaryDirectory() as tmp:
            tdir = Path(tmp)
            entities = [
                {"uid": "unique:body/ExpChest", "kind": "unique:body", "name": "ExpChest", "text": ["+50 to maximum Life"]},
                {"uid": "unique:body/StrongUnique", "kind": "unique:body", "name": "StrongUnique", "text": ["+150 to maximum Life"]},
                {"uid": "notable/StrongNotable", "kind": "notable", "name": "StrongNotable", "text": ["30% increased Damage"]},
                {"uid": "support:sup_dex/StrongSupport", "kind": "support:sup_dex", "name": "StrongSupport", "id": "SupportStrong", "text": ["30% more Damage"]},
            ]
            for i in range(10):
                entities.append({"uid": f"unique:body/BgChest {i:02d}", "kind": "unique:body", "name": f"BgChest {i:02d}", "text": ["+10 to Armour"]})
                entities.append({"uid": f"notable/BgNot {i:02d}", "kind": "notable", "name": f"BgNot {i:02d}", "text": ["+10 to Armour"]})
                entities.append({"uid": f"support:sup_dex/BgSup {i:02d}", "kind": "support:sup_dex", "name": f"BgSup {i:02d}", "id": f"SupportBg{i:02d}", "text": ["5% increased Damage"]})

            builds_tbl = [
                (f"b{i:03d}", "snap1", TEST_ASCS[i % len(TEST_ASCS)][0], TEST_ASCS[i % len(TEST_ASCS)][1], 95, "Trade", "Spark", 500000.0, 20000.0)
                for i in range(16)
            ]
            db_path = _make_synthetic_db(tdir / "scout.db", entities, [], builds=builds_tbl)

            e_rows, f_rows, ab_rows = [], [], []
            for i in range(16):
                cls_name, asc = TEST_ASCS[i % len(TEST_ASCS)]
                bid = f"b{i:03d}"
                # Test E: StrongUnique is used by experts in Ranger, and beats ExpChest in all other builds -> value (since Ranger uses it, or all use it if expert in 25% of builds)
                is_exp_strong = (i % 4 == 0)
                e_rows.append({"test": "e", "build": bid, "class": cls_name, "ascendancy": asc, "skill": "Spark", "delivery": "projectile", "slot": "Body Armour", "points": 0, "expert": not is_exp_strong, "uid": "unique:body/ExpChest", "name": "ExpChest", "kind": "unique:body", "gain_u": 0.10, "gain_dps": 0.05, "gain_survival": 0.15})
                e_rows.append({"test": "e", "build": bid, "class": cls_name, "ascendancy": asc, "skill": "Spark", "delivery": "projectile", "slot": "Body Armour", "points": 0, "expert": is_exp_strong, "uid": "unique:body/StrongUnique", "name": "StrongUnique", "kind": "unique:body", "gain_u": 0.25, "gain_dps": 0.20, "gain_survival": 0.30})
                for j in range(10):
                    e_rows.append({"test": "e", "build": bid, "class": cls_name, "ascendancy": asc, "skill": "Spark", "delivery": "projectile", "slot": "Body Armour", "points": 0, "expert": False, "uid": f"unique:body/BgChest {j:02d}", "name": f"BgChest {j:02d}", "kind": "unique:body", "gain_u": 0.02, "gain_dps": 0.0, "gain_survival": 0.04})

                # Test F: StrongNotable (expert=True, +0.015 U/pt vs build med 0.001) -> value on test_f
                f_rows.append({"test": "f", "build": bid, "class": cls_name, "ascendancy": asc, "skill": "Spark", "delivery": "projectile", "slot": None, "points": 3, "expert": True, "uid": "notable/StrongNotable", "name": "StrongNotable", "kind": "notable", "gain_u": 0.048, "gain_dps": 0.09, "gain_survival": 0.006})
                for j in range(10):
                    f_rows.append({"test": "f", "build": bid, "class": cls_name, "ascendancy": asc, "skill": "Spark", "delivery": "projectile", "slot": None, "points": 5, "expert": False, "uid": f"notable/BgNot {j:02d}", "name": f"BgNot {j:02d}", "kind": "notable", "gain_u": 0.005, "gain_dps": 0.005, "gain_survival": 0.005})

                # Ablation: StrongSupport -> value on ablate
                ab_rows.append({"id": bid, "mode": "strict", "uid": "support:sup_dex/StrongSupport", "kind": "support:sup_dex", "dps_ratio": 0.55, "ehp_ratio": 1.0, "phys_hit_ratio": 1.0, "ele_hit_ratio": 1.0, "error": None})
                for j in range(6):
                    ab_rows.append({"id": bid, "mode": "strict", "uid": f"support:sup_dex/BgSup {j:02d}", "kind": "support:sup_dex", "dps_ratio": 0.96, "ehp_ratio": 1.0, "phys_hit_ratio": 1.0, "ele_hit_ratio": 1.0, "error": None})

            e_file = tdir / "e.jsonl"
            f_file = tdir / "f.jsonl"
            ab_file = tdir / "ab.jsonl"
            e_file.write_text("\n".join(json.dumps(r) for r in e_rows) + "\n", encoding="utf-8")
            f_file.write_text("\n".join(json.dumps(r) for r in f_rows) + "\n", encoding="utf-8")
            ab_file.write_text("\n".join(json.dumps(r) for r in ab_rows) + "\n", encoding="utf-8")

            res, _, rep = run_review(
                db_path=db_path,
                input_paths=[e_file, f_file, ab_file],
                ledger_path=tdir / "led.json",
                out_path=tdir / "rep.md",
                review_date="2026-12-25",
            )
            val_pats = [p for p in res.patterns if p.pattern_type == "value"]
            val_scales = {p.scale for p in val_pats}
            self.assertEqual(val_scales, {"test_e", "test_f", "ablate"})

            # Separate scale subheadings inside ## 1. Value (never mixed in one ranking!)
            val_sec = rep.split("## 1. Value")[1].split("## 2. Transfer")[0]
            self.assertIn("### Uniques vs expert unique (Test E)", val_sec)
            self.assertIn("### Notables per point vs build median (Test F)", val_sec)
            self.assertIn("### Strict ablation", val_sec)

            # Every single pattern bullet line in the report names its scale
            scale_tags = ("unique adv vs expert", "notable U/pt vs build median", "ablation U drop", "race pick score", "piece U gain")
            bullets = [ln for ln in rep.splitlines() if ln.startswith("- **")]
            self.assertGreaterEqual(len(bullets), 3)
            for b in bullets:
                self.assertTrue(any(tag in b for tag in scale_tags), f"bullet missing scale name: {b}")

    def test_defect2_transfer_criteria_dps_survival_5pct_and_replaced_most_often(self):
        """Defect 2: transfer requires >= 60% beat share across >= 3 classes, <= 5% DPS/survival loss, and states most replaced."""
        with tempfile.TemporaryDirectory() as tmp:
            tdir = Path(tmp)
            entities = [
                {"uid": "unique:body/Morior Invictus", "kind": "unique:body", "name": "Morior Invictus", "text": ["+100 to maximum Life"]},
                {"uid": "unique:body/Other Expert", "kind": "unique:body", "name": "Other Expert", "text": ["+90 to maximum Life"]},
                {"uid": "unique:body/CleanTransfer", "kind": "unique:body", "name": "CleanTransfer", "text": ["+140 to maximum Life"]},
                {"uid": "unique:body/GlassCannonLoss", "kind": "unique:body", "name": "GlassCannonLoss", "text": ["+60% increased Damage"]},
                {"uid": "unique:body/TankDpsLoss", "kind": "unique:body", "name": "TankDpsLoss", "text": ["+300 to maximum Life"]},
                {"uid": "unique:body/LowBeatShare", "kind": "unique:body", "name": "LowBeatShare", "text": ["+110 to maximum Life"]},
            ]
            for i in range(10):
                entities.append({"uid": f"unique:body/BgItem {i:02d}", "kind": "unique:body", "name": f"BgItem {i:02d}", "text": ["+10 to Armour"]})

            db_path = _make_synthetic_db(tdir / "scout.db", entities, [])
            rows = []
            # 24 builds across 4 classes (6 builds per class)
            for idx in range(24):
                cls_name, asc = TEST_ASCS[idx % len(TEST_ASCS)]
                bid = f"t{idx:03d}"
                # Morior Invictus is expert in 18/24 builds, Other Expert in 6/24 builds
                exp_is_morior = (idx % 4 != 3)
                exp_uid = "unique:body/Morior Invictus" if exp_is_morior else "unique:body/Other Expert"
                exp_nm = "Morior Invictus" if exp_is_morior else "Other Expert"
                rows.append({"test": "e", "build": bid, "class": cls_name, "ascendancy": asc, "skill": "Lightning Arrow", "delivery": "attack", "slot": "Body Armour", "points": 0, "expert": True, "uid": exp_uid, "name": exp_nm, "kind": "unique:body", "gain_u": 0.12, "gain_dps": 0.12, "gain_survival": 0.12})

                # 1. CleanTransfer: beats expert in 100% of builds across 4 classes, DPS -2% (within 5%), survival +20% -> TRANSFER!
                rows.append({"test": "e", "build": bid, "class": cls_name, "ascendancy": asc, "skill": "Lightning Arrow", "delivery": "attack", "slot": "Body Armour", "points": 0, "expert": False, "uid": "unique:body/CleanTransfer", "name": "CleanTransfer", "kind": "unique:body", "gain_u": 0.21, "gain_dps": 0.10, "gain_survival": 0.32})

                # 2. GlassCannonLoss: beats expert in U (+0.10), DPS +30%, BUT survival -10% (adv_surv = -0.10 < ln(0.95)) -> NOT transfer!
                rows.append({"test": "e", "build": bid, "class": cls_name, "ascendancy": asc, "skill": "Lightning Arrow", "delivery": "attack", "slot": "Body Armour", "points": 0, "expert": False, "uid": "unique:body/GlassCannonLoss", "name": "GlassCannonLoss", "kind": "unique:body", "gain_u": 0.22, "gain_dps": 0.42, "gain_survival": 0.02})

                # 3. TankDpsLoss: beats expert in U (+0.10), survival +30%, BUT DPS -10% (adv_dps = -0.10 < ln(0.95)) -> NOT transfer!
                rows.append({"test": "e", "build": bid, "class": cls_name, "ascendancy": asc, "skill": "Lightning Arrow", "delivery": "attack", "slot": "Body Armour", "points": 0, "expert": False, "uid": "unique:body/TankDpsLoss", "name": "TankDpsLoss", "kind": "unique:body", "gain_u": 0.22, "gain_dps": 0.02, "gain_survival": 0.42})

                # 4. LowBeatShare: beats expert in only 50% of builds per class (< 60%) -> NOT transfer!
                beats_half = (idx // 4) % 2 == 0
                rows.append({"test": "e", "build": bid, "class": cls_name, "ascendancy": asc, "skill": "Lightning Arrow", "delivery": "attack", "slot": "Body Armour", "points": 0, "expert": False, "uid": "unique:body/LowBeatShare", "name": "LowBeatShare", "kind": "unique:body", "gain_u": 0.20 if beats_half else 0.10, "gain_dps": 0.20 if beats_half else 0.10, "gain_survival": 0.20 if beats_half else 0.10})

                for j in range(10):
                    rows.append({"test": "e", "build": bid, "class": cls_name, "ascendancy": asc, "skill": "Lightning Arrow", "delivery": "attack", "slot": "Body Armour", "points": 0, "expert": False, "uid": f"unique:body/BgItem {j:02d}", "name": f"BgItem {j:02d}", "kind": "unique:body", "gain_u": 0.02, "gain_dps": 0.0, "gain_survival": 0.04})

            p_file = tdir / "transfer.jsonl"
            p_file.write_text("\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")
            res, _, rep = run_review(
                db_path=db_path,
                input_paths=[p_file],
                ledger_path=tdir / "led.json",
                out_path=tdir / "rep.md",
                review_date="2026-12-25",
            )
            by_type = {p.uid: p.pattern_type for p in res.patterns if p.uid}
            self.assertEqual(by_type.get("unique:body/CleanTransfer"), "transfer")
            self.assertNotEqual(by_type.get("unique:body/GlassCannonLoss"), "transfer")
            self.assertNotEqual(by_type.get("unique:body/TankDpsLoss"), "transfer")
            self.assertNotEqual(by_type.get("unique:body/LowBeatShare"), "transfer")

            # GlassCannonLoss and TankDpsLoss have no real cost in text -> unexplained!
            self.assertEqual(by_type.get("unique:body/GlassCannonLoss"), "unexplained")
            self.assertEqual(by_type.get("unique:body/TankDpsLoss"), "unexplained")

            tr_pat = next(p for p in res.patterns if p.uid == "unique:body/CleanTransfer")
            self.assertIn("most often replacing Morior Invictus", tr_pat.summary)
            self.assertEqual(tr_pat.metrics["most_replaced"], "Morior Invictus")

    def test_defect3_hard_pieces_never_value_or_transfer_always_trap(self):
        """Defect 3: HARD pieces can never be value or transfer; always listed under trap."""
        with tempfile.TemporaryDirectory() as tmp:
            tdir = Path(tmp)
            entities = [
                {
                    "uid": "support:sup_dex/Hit and Run",
                    "kind": "support:sup_dex",
                    "name": "Hit and Run",
                    "id": "SupportHitAndRun",
                    "text": [
                        "Supports Attack Skills you use yourself. Supported Skills can only be used after you have moved a certain distance, but have massively increased Skill Speed."
                    ],
                },
                {
                    "uid": "support:sup_int/Minion Pact I",
                    "kind": "support:sup_int",
                    "name": "Minion Pact I",
                    "id": "SupportMinionPactI",
                    "text": [
                        "Supports damaging Skills you use yourself, draining the life from one of your Minions on use in order to boost the Skill's damage. Only takes effect if you have a Minion with enough Life to drain the full amount."
                    ],
                },
            ]
            for i in range(10):
                entities.append({"uid": f"support:sup_dex/BgSup {i:02d}", "kind": "support:sup_dex", "name": f"BgSup {i:02d}", "text": ["5% increased Damage"]})

            builds_tbl = [
                (f"b{i:03d}", "snap1", TEST_ASCS[i % len(TEST_ASCS)][0], TEST_ASCS[i % len(TEST_ASCS)][1], 95, "Trade", "Lightning Arrow", 500000.0, 20000.0)
                for i in range(16)
            ]
            db_path = _make_synthetic_db(tdir / "scout.db", entities, [], builds=builds_tbl)

            # Even when experts use Hit and Run in 50% of builds (or in ablation where 100% are expert=True),
            # it has HARD so it must NEVER be value or transfer, and MUST be listed under trap!
            ab_rows = []
            for i in range(16):
                bid = f"b{i:03d}"
                ab_rows.append({"id": bid, "mode": "strict", "uid": "support:sup_dex/Hit and Run", "kind": "support:sup_dex", "dps_ratio": 0.55, "ehp_ratio": 1.0, "phys_hit_ratio": 1.0, "ele_hit_ratio": 1.0, "error": None})
                ab_rows.append({"id": bid, "mode": "strict", "uid": "support:sup_int/Minion Pact I", "kind": "support:sup_int", "dps_ratio": 0.55, "ehp_ratio": 1.0, "phys_hit_ratio": 1.0, "ele_hit_ratio": 1.0, "error": None})
                for j in range(8):
                    ab_rows.append({"id": bid, "mode": "strict", "uid": f"support:sup_dex/BgSup {j:02d}", "kind": "support:sup_dex", "dps_ratio": 0.96, "ehp_ratio": 1.0, "phys_hit_ratio": 1.0, "ele_hit_ratio": 1.0, "error": None})

            ab_file = tdir / "hard_ablate.jsonl"
            ab_file.write_text("\n".join(json.dumps(r) for r in ab_rows) + "\n", encoding="utf-8")
            res, _, rep = run_review(
                db_path=db_path,
                input_paths=[ab_file],
                ledger_path=tdir / "led.json",
                out_path=tdir / "rep.md",
                review_date="2026-12-25",
            )
            by_uid = {p.uid: p for p in res.patterns if p.uid}
            self.assertEqual(by_uid["support:sup_dex/Hit and Run"].pattern_type, "trap")
            self.assertEqual(by_uid["support:sup_int/Minion Pact I"].pattern_type, "trap")
            self.assertTrue(all(p.pattern_type != "value" for p in res.patterns if p.uid in ("support:sup_dex/Hit and Run", "support:sup_int/Minion Pact I")))
            self.assertTrue(all(p.pattern_type != "transfer" for p in res.patterns if p.uid in ("support:sup_dex/Hit and Run", "support:sup_int/Minion Pact I")))
            self.assertIn("hard usage condition", rep)

    def test_defect4_one_type_per_piece_trap_beats_transfer_real_cost_vs_benefit_and_unexplained(self):
        """Defect 4: one type per piece; trap > transfer with real cost; benefits are NOT catches; unexplained says 'no catch found in text'."""
        # Part A: verify real entities with beneficial 'reduced'/'less' text return NO catch!
        entities_json = ROOT / "data/entities.json"
        if not entities_json.is_file():
            self.skipTest("Run python3 setup_scout.py to generate data/entities.json")
        data = json.loads(entities_json.read_text(encoding="utf-8"))
        benefit_names = {
            "Cloak of Flame",       # (30-50)% reduced Ignite Duration on you
            "The Mutable Star",     # reduced Duration of Bleeding/Ignite on you
            "Reactive Growth",      # 10% less Elemental Damage taken
            "Crusade of Justice",   # 15% less Damage taken while Surrounded
            "Warm the Heart",       # 25% reduced Freeze Duration on you
            "Obern's Bastion",      # reduced Chill/Freeze/Shock duration on you
        }
        real_cost_names = {
            "Lightning Coil",       # -(40-30)% to Lightning Resistance
            "Kaom's Heart",         # You have no Spirit
            "Bursting Decay",       # Lose 5% of maximum Life per second
        }
        subset = [e for e in data if e["name"] in (benefit_names | real_cost_names)]
        with tempfile.TemporaryDirectory() as tmp:
            tdir = Path(tmp)
            db_real = _make_synthetic_db(tdir / "real.db", subset, [])
            cat_real = load_catalog(db_real)
            for e in subset:
                q, sev = find_catch_quote(e["uid"], cat_real)
                if e["name"] in benefit_names:
                    self.assertIsNone(q, f"benefit wrongly flagged as catch for {e['name']}: {q}")
                    self.assertEqual(sev, 0)
                else:
                    self.assertIsNotNone(q, f"real cost missed for {e['name']}")
                    self.assertGreaterEqual(sev, 1)

            # Part B: end-to-end Test E check:
            # 1) RealCostTransfer (has '-(40-30)% to Lightning Resistance', beats expert across 4 classes, <=5% loss)
            #    -> TRAP wins over TRANSFER, appears in ONE type only!
            # 2) BenefitOnlyUnexplained (has '30% reduced Ignite Duration on you' and '10% less Damage taken',
            #    model likes it with +0.10 U, loses >5% DPS so not transfer, experts rarely use it)
            #    -> NOT trap, goes to UNEXPLAINED with 'no catch found in text' and quote=None!
            synth_entities = [
                {"uid": "unique:body/ExpertBase", "kind": "unique:body", "name": "ExpertBase", "text": ["+100 to maximum Life"]},
                {
                    "uid": "unique:body/RealCostChest",
                    "kind": "unique:body",
                    "name": "RealCostChest",
                    "text": ["+(80-100) to maximum Life", "-(40-30)% to Lightning Resistance"],
                },
                {
                    "uid": "unique:body/BenefitOnlyChest",
                    "kind": "unique:body",
                    "name": "BenefitOnlyChest",
                    "text": [
                        "(30-50)% reduced Ignite Duration on you",
                        "10% less Damage taken",
                        "50% of Physical Damage taken as Fire Damage",
                    ],
                },
            ]
            for i in range(10):
                synth_entities.append({"uid": f"unique:body/BgC {i:02d}", "kind": "unique:body", "name": f"BgC {i:02d}", "text": ["+10 to Armour"]})

            db_path = _make_synthetic_db(tdir / "synth.db", synth_entities, [])
            rows = []
            for idx in range(24):
                cls_name, asc = TEST_ASCS[idx % len(TEST_ASCS)]
                bid = f"u{idx:03d}"
                rows.append({"test": "e", "build": bid, "class": cls_name, "ascendancy": asc, "skill": "Spark", "delivery": "spell", "slot": "Body Armour", "points": 0, "expert": True, "uid": "unique:body/ExpertBase", "name": "ExpertBase", "kind": "unique:body", "gain_u": 0.12, "gain_dps": 0.12, "gain_survival": 0.12})
                # RealCostChest: beats expert across all 4 classes, DPS +10%, survival +10% (would qualify as transfer, but real cost -> TRAP wins!)
                rows.append({"test": "e", "build": bid, "class": cls_name, "ascendancy": asc, "skill": "Spark", "delivery": "spell", "slot": "Body Armour", "points": 0, "expert": False, "uid": "unique:body/RealCostChest", "name": "RealCostChest", "kind": "unique:body", "gain_u": 0.22, "gain_dps": 0.22, "gain_survival": 0.22})
                # BenefitOnlyChest: beats expert in U (+0.10), DPS -12% (not transfer), survival +32%, NO real cost -> UNEXPLAINED!
                rows.append({"test": "e", "build": bid, "class": cls_name, "ascendancy": asc, "skill": "Spark", "delivery": "spell", "slot": "Body Armour", "points": 0, "expert": False, "uid": "unique:body/BenefitOnlyChest", "name": "BenefitOnlyChest", "kind": "unique:body", "gain_u": 0.22, "gain_dps": 0.00, "gain_survival": 0.44})
                for j in range(10):
                    rows.append({"test": "e", "build": bid, "class": cls_name, "ascendancy": asc, "skill": "Spark", "delivery": "spell", "slot": "Body Armour", "points": 0, "expert": False, "uid": f"unique:body/BgC {j:02d}", "name": f"BgC {j:02d}", "kind": "unique:body", "gain_u": 0.02, "gain_dps": 0.0, "gain_survival": 0.04})

            p_file = tdir / "d4.jsonl"
            p_file.write_text("\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")
            res, _, rep = run_review(
                db_path=db_path,
                input_paths=[p_file],
                ledger_path=tdir / "led.json",
                out_path=tdir / "rep.md",
                review_date="2026-12-25",
            )
            # Every uid appears in at most one type
            uids_seen = [p.uid for p in res.patterns if p.uid is not None]
            self.assertEqual(len(uids_seen), len(set(uids_seen)))

            by_uid = {p.uid: p for p in res.patterns if p.uid}
            # RealCostChest: trap wins over transfer
            self.assertEqual(by_uid["unique:body/RealCostChest"].pattern_type, "trap")
            self.assertIn("Lightning Resistance", by_uid["unique:body/RealCostChest"].quote or "")

            # BenefitOnlyChest: unexplained, NOT trap, says 'no catch found in text', quote is None
            p_un = by_uid["unique:body/BenefitOnlyChest"]
            self.assertEqual(p_un.pattern_type, "unexplained")
            self.assertIsNone(p_un.quote)
            self.assertIn("no catch found in text", p_un.summary)
            self.assertIn("## 5. Unexplained", rep)
            self.assertIn("no catch found in text", rep)

    def test_defect5_plain_words_and_collapse_duplicate_wording(self):
        """Defect 5: plain words for where it holds; collapse duplicate wording like 'physical/cold/physical'."""
        with tempfile.TemporaryDirectory() as tmp:
            tdir = Path(tmp)
            entities = [
                {"uid": "support:sup_dex/MixedDmgSup", "kind": "support:sup_dex", "name": "MixedDmgSup", "text": ["25% more Damage"]},
            ]
            for i in range(10):
                entities.append({"uid": f"support:sup_dex/BgD {i:02d}", "kind": "support:sup_dex", "name": f"BgD {i:02d}", "text": ["5% increased Damage"]})
            db_path = _make_synthetic_db(tdir / "scout.db", entities, [])
            rows = []
            dmg_cycle = ["physical", "cold/physical", "physical/cold/physical", "cold/physical"]
            for idx in range(16):
                cls_name, asc = TEST_ASCS[idx % len(TEST_ASCS)]
                bid = f"w{idx:03d}"
                dmg = dmg_cycle[idx % len(dmg_cycle)]
                rows.append(
                    {
                        "build": bid,
                        "class": cls_name,
                        "ascendancy": asc,
                        "delivery": "attack",
                        "damage_type": dmg,
                        "uid": "support:sup_dex/MixedDmgSup",
                        "name": "MixedDmgSup",
                        "kind": "support:sup_dex",
                        "gain_u": 0.24,
                        "gain_dps": 0.48,
                        "gain_survival": 0.0,
                        "expert": True,
                    }
                )
                for j in range(10):
                    rows.append(
                        {
                            "build": bid,
                            "class": cls_name,
                            "ascendancy": asc,
                            "delivery": "attack",
                            "damage_type": dmg,
                            "uid": f"support:sup_dex/BgD {j:02d}",
                            "name": f"BgD {j:02d}",
                            "kind": "support:sup_dex",
                            "gain_u": 0.01,
                            "gain_dps": 0.02,
                            "gain_survival": 0.0,
                            "expert": False,
                        }
                    )
            p_file = tdir / "d5.jsonl"
            p_file.write_text("\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")
            res, _, rep = run_review(
                db_path=db_path,
                input_paths=[p_file],
                ledger_path=tdir / "led.json",
                out_path=tdir / "rep.md",
                review_date="2026-12-25",
            )
            p = next(x for x in res.patterns if x.uid == "support:sup_dex/MixedDmgSup")
            self.assertNotIn("physical/cold/physical", p.summary)
            self.assertNotIn("cold/physical/physical", p.summary)
            self.assertNotIn("delivery=", p.summary)
            self.assertNotIn("damage=", p.summary)
            self.assertNotIn("classes=", p.summary)
            self.assertIn("physical and cold", p.summary)
            self.assertIn("for attack builds", p.summary)
            self.assertNotIn("physical/cold/physical", rep)

    def test_test_e_multi_slot_blind_spot_and_pure_noise_e_f(self):
        """Test E multi-slot (Ring 1 & Ring 2) counts build once; expert adv_u==0 is not fake blind spot; noise on E/F yields 0 confirmed."""
        with tempfile.TemporaryDirectory() as tmp:
            tdir = Path(tmp)
            entities = [
                {"uid": "unique:ring/GoodExpertRing", "kind": "unique:ring", "name": "GoodExpertRing", "text": ["+50 to maximum Life"]},
                {"uid": "unique:ring/ZeroExpertRing", "kind": "unique:ring", "name": "ZeroExpertRing", "text": ["Grants an unmodeled utility effect"]},
                {"uid": "unique:ring/CandRing", "kind": "unique:ring", "name": "CandRing", "text": ["+80 to maximum Life"]},
            ]
            for i in range(12):
                entities.append({"uid": f"unique:ring/NoiseRing {i:02d}", "kind": "unique:ring", "name": f"NoiseRing {i:02d}", "text": ["+10 to Life"]})
                entities.append({"uid": f"notable/NoiseNot {i:02d}", "kind": "notable", "name": f"NoiseNot {i:02d}", "text": ["5% increased Damage"]})
            db_path = _make_synthetic_db(tdir / "scout.db", entities, [])

            # 1. Multi-slot Ring 1 + Ring 2 and blind spot on Test E
            e_rows = []
            for idx in range(16):
                cls_name, asc = TEST_ASCS[idx % len(TEST_ASCS)]
                bid = f"mr{idx:03d}"
                # Ring 1: expert is GoodExpertRing (raw_gain_u=0.22 -> NOT a blind spot despite adv_u==0!)
                e_rows.append({"test": "e", "build": bid, "class": cls_name, "ascendancy": asc, "delivery": "attack", "slot": "Ring 1", "points": 0, "expert": True, "uid": "unique:ring/GoodExpertRing", "name": "GoodExpertRing", "kind": "unique:ring", "gain_u": 0.22, "gain_dps": 0.22, "gain_survival": 0.22})
                e_rows.append({"test": "e", "build": bid, "class": cls_name, "ascendancy": asc, "delivery": "attack", "slot": "Ring 1", "points": 0, "expert": False, "uid": "unique:ring/CandRing", "name": "CandRing", "kind": "unique:ring", "gain_u": 0.34, "gain_dps": 0.34, "gain_survival": 0.34})
                # Ring 2: expert is ZeroExpertRing (raw_gain_u=0.001 -> IS a real blind spot!)
                e_rows.append({"test": "e", "build": bid, "class": cls_name, "ascendancy": asc, "delivery": "attack", "slot": "Ring 2", "points": 0, "expert": True, "uid": "unique:ring/ZeroExpertRing", "name": "ZeroExpertRing", "kind": "unique:ring", "gain_u": 0.001, "gain_dps": 0.0, "gain_survival": 0.002})
                e_rows.append({"test": "e", "build": bid, "class": cls_name, "ascendancy": asc, "delivery": "attack", "slot": "Ring 2", "points": 0, "expert": False, "uid": "unique:ring/CandRing", "name": "CandRing", "kind": "unique:ring", "gain_u": 0.121, "gain_dps": 0.12, "gain_survival": 0.122})
                for j in range(10):
                    e_rows.append({"test": "e", "build": bid, "class": cls_name, "ascendancy": asc, "delivery": "attack", "slot": "Ring 1", "points": 0, "expert": False, "uid": f"unique:ring/NoiseRing {j:02d}", "name": f"NoiseRing {j:02d}", "kind": "unique:ring", "gain_u": 0.05, "gain_dps": 0.05, "gain_survival": 0.05})

            ef = tdir / "ms.jsonl"
            ef.write_text("\n".join(json.dumps(r) for r in e_rows) + "\n", encoding="utf-8")
            cat = load_catalog(db_path)
            loaded = load_inputs([ef], cat)
            pats = detect_patterns(loaded.observations, cat)
            by_uid = {p.uid: p for p in pats if p.uid}

            # CandRing tested in BOTH Ring 1 and Ring 2 across 16 builds -> builds count MUST be 16 (not 32!)
            self.assertIn("unique:ring/CandRing", by_uid)
            self.assertEqual(by_uid["unique:ring/CandRing"].builds, 16)
            # ZeroExpertRing IS a blind spot; GoodExpertRing is NOT a blind spot
            self.assertEqual(by_uid.get("unique:ring/ZeroExpertRing").pattern_type, "blind_spot")
            self.assertNotIn("unique:ring/GoodExpertRing", by_uid)

            # 2. Pure noise on Test E and Test F produces 0 confirmed patterns
            rng = random.Random(777)
            noise_e, noise_f = [], []
            for idx in range(32):
                cls_name, asc = TEST_ASCS[idx % len(TEST_ASCS)]
                bid = f"ne{idx:03d}"
                exp_j = idx % 12
                for j in range(12):
                    g = round(rng.gauss(0.10, 0.05), 4)
                    noise_e.append({"test": "e", "build": bid, "class": cls_name, "ascendancy": asc, "delivery": "attack", "slot": "Ring 1", "points": 0, "expert": (j == exp_j), "uid": f"unique:ring/NoiseRing {j:02d}", "name": f"NoiseRing {j:02d}", "kind": "unique:ring", "gain_u": g, "gain_dps": g, "gain_survival": g})
                    pts = rng.randint(2, 8)
                    gf = round(rng.gauss(0.002 * pts, 0.004 * pts), 5)
                    noise_f.append({"test": "f", "build": bid, "class": cls_name, "ascendancy": asc, "delivery": "attack", "slot": None, "points": pts, "expert": (j == exp_j), "uid": f"notable/NoiseNot {j:02d}", "name": f"NoiseNot {j:02d}", "kind": "notable", "gain_u": gf, "gain_dps": gf, "gain_survival": gf})

            nef = tdir / "ne.jsonl"
            nff = tdir / "nf.jsonl"
            nef.write_text("\n".join(json.dumps(r) for r in noise_e) + "\n", encoding="utf-8")
            nff.write_text("\n".join(json.dumps(r) for r in noise_f) + "\n", encoding="utf-8")
            npats = detect_patterns(load_inputs([nef, nff], cat).observations, cat)
            self.assertEqual([p for p in npats if p.confidence == "confirmed"], [])


if __name__ == "__main__":
    unittest.main()
