"""Comprehensive unit and end-to-end tests for tools.power (protocol v1 Tests A & B)."""

from __future__ import annotations

import io
import json
import math
import random
import sqlite3
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from scout.facts import extract_facts
from tools.builddb import SCHEMA
from tools.power.__main__ import main as cli_main
from tools.power.data import (
    cluster_near_duplicates,
    intersect_present_covariates,
    parse_build_xml,
)
from tools.power.links import LinkScorer
from tools.power.metrics import (
    class_bootstrap_ci,
    compute_ablation_loss,
    compute_ascendancy_power,
    is_dev_ascendancy,
    matches_split,
    pairwise_auc,
    percentile_ranks,
)
from tools.power.ridge import fit_ridge, predict_ridge
from tools.power.test_a import BuildEntry, evaluate_transfer_a, run_test_a
from tools.power.test_b import run_test_b


def _make_entity(uid: str, *text: str, **kw) -> dict:
    kind, name = uid.split("/", 1)
    return {
        "uid": uid,
        "kind": kind,
        "name": name,
        "text": list(text),
        "types": list(kw.get("types", [])),
        "weapons": list(kw.get("weapons", [])),
        "stats": list(kw.get("stats", [])),
        "requires": list(kw.get("requires", [])),
        "excludes": list(kw.get("excludes", [])),
        "id": kw.get("id", name.replace(" ", "")),
    }


def _build_xml(
    level: int = 95,
    points: int = 110,
    league_type: str = "trade",
    gem_levels: tuple[int, ...] = (20, 20, 19),
    gem_qualities: tuple[int, ...] = (20, 15, 0),
    item_levels: tuple[int, ...] = (82, 84),
    item_qualities: tuple[int, ...] = (20, 15),
    runes: int = 2,
    corrupted: int = 1,
    unique_ids: tuple[str, ...] = (),
    include_ilvl: bool = True,
    include_runes: bool = True,
    inactive_unique_ids: tuple[str, ...] = (),
    main_skill: str = "Spark",
    main_supports: tuple[str, ...] = ("Added Lightning",),
    other_supports: tuple[str, ...] = ("Fast Move",),
) -> str:
    nodes = ",".join(str(1000 + i) for i in range(points))
    gems_main = [
        f'<Gem nameSpec="{main_skill}" skillId="{main_skill.replace(" ", "")}" '
        f'level="{gem_levels[0] if gem_levels else 20}" quality="{gem_qualities[0] if gem_qualities else 20}" enabled="true"/>'
    ]
    for idx, sup in enumerate(main_supports, start=1):
        gl = gem_levels[idx] if idx < len(gem_levels) else 1
        gq = gem_qualities[idx] if idx < len(gem_qualities) else 0
        gems_main.append(f'<Gem nameSpec="{sup}" skillId="{sup.replace(" ", "")}" level="{gl}" quality="{gq}" enabled="true"/>')
    gems_other = [
        '<Gem nameSpec="Dash" skillId="Dash" level="18" quality="0" enabled="true"/>'
    ]
    for sup in other_supports:
        gems_other.append(f'<Gem nameSpec="{sup}" skillId="{sup.replace(" ", "")}" level="1" quality="0" enabled="true"/>')

    items_xml = []
    slots_active = []
    n_items = max(len(item_levels), len(unique_ids), 2)
    for i in range(n_items):
        iid = i + 1
        lines = ["Rarity: RARE", f"Gear {iid}", "Body Armour"]
        if i < len(unique_ids):
            lines.append(f"Unique ID: {unique_ids[i]}")
        if include_ilvl and i < len(item_levels):
            lines.append(f"Item Level: {item_levels[i]}")
        if i < len(item_qualities):
            lines.append(f"Quality: {item_qualities[i]}")
        if include_runes and i == 0:
            lines.append("Sockets: S S")
            for r in range(runes):
                lines.append(f"Rune: Iron Rune {r}")
        if i < corrupted:
            lines.append("Corrupted")
        items_xml.append(f'<Item id="{iid}">\n' + "\n".join(lines) + "\n</Item>")
        slots_active.append(f'<Slot name="Slot {iid}" itemId="{iid}"/>')

    slots_inactive = []
    for j, uid_str in enumerate(inactive_unique_ids):
        iid = n_items + j + 1
        lines = [
            "Rarity: RARE",
            f"Inactive Gear {j}",
            "Helmet",
            f"Unique ID: {uid_str}",
            "Item Level: 99",
            "Quality: 30",
            "Sockets: S S",
            "Rune: Fake Rune",
            "Corrupted",
        ]
        items_xml.append(f'<Item id="{iid}">\n' + "\n".join(lines) + "\n</Item>")
        slots_inactive.append(f'<Slot name="Slot {j + 1}" itemId="{iid}"/>')

    inactive_set = f'<ItemSet id="2">{"".join(slots_inactive)}</ItemSet>' if slots_inactive else ""
    return (
        "<PathOfBuilding2>"
        f'<Build level="{level}" leagueType="{league_type}" mainSocketGroup="1"/>'
        f'<Tree activeSpec="1"><Spec nodes="{nodes}"/></Tree>'
        '<Skills activeSkillSet="1"><SkillSet id="1">'
        f'<Skill enabled="true">{"".join(gems_main)}</Skill>'
        f'<Skill enabled="true">{"".join(gems_other)}</Skill>'
        "</SkillSet></Skills>"
        f'<Items activeItemSet="1">{"".join(items_xml)}'
        f'<ItemSet id="1">{"".join(slots_active)}</ItemSet>'
        f"{inactive_set}"
        "</Items>"
        "</PathOfBuilding2>"
    )


def _create_synthetic_a_fixture(
    tmpdir: Path,
    *,
    mode_effect: str = "recipe",
    n_classes: int = 10,
    builds_per_asc: int = 12,
    seed: int = 101,
    include_eviscerate: bool = True,
    include_exported: bool = False,
    shuffle_seed: int | None = None,
) -> tuple[Path, Path, Path]:
    """Create a complete synthetic (scout.db, corpus_dir, base.jsonl) fixture for Test A."""
    rng = random.Random(seed)
    tmpdir.mkdir(parents=True, exist_ok=True)
    db_path = tmpdir / "scout.db"
    corpus_dir = tmpdir / "corpus"
    snap_dir = corpus_dir / "conquerors-of-wraeclast" / "2026-12-23"
    builds_dir = snap_dir / "builds"
    builds_dir.mkdir(parents=True, exist_ok=True)
    base_path = tmpdir / "base.jsonl"

    # Entities: skills + producer/payoff recipe pieces + noise pieces
    entities = [
        _make_entity("skill:act_int/Spark", "Fires lightning projectiles.", types=["Spell", "Projectile", "Lightning"]),
        _make_entity("skill:act_dex/Ice Shot", "Fires cold arrows that freeze.", types=["Attack", "Projectile", "Cold", "Bow"], weapons=["Bow"]),
        _make_entity("skill:act_str/Eviscerate", "Consumes your Frenzy Charges to strike.", types=["Attack", "Melee"]),
        _make_entity("unique:ring/ChargeMaker", "Gain a Power Charge on Hit"),
        _make_entity("unique:amulet/ChargeSpender", "Consumes a Power Charge to deal 40% more Damage"),
        _make_entity("unique:gloves/ShockInflictor", "All Hits inflict Shock"),
        _make_entity("notable/ShockPayoff", "If you have inflicted Shock recently, gain 30% more Damage"),
        _make_entity("notable/SkillFlagA", "Gain Rage on Hit"),
        _make_entity("notable/FillerA", "Gain 10% increased Armour while Blocking"),
        _make_entity("notable/FillerB", "Gain 15% increased Evasion while on Full Life"),
    ]
    # Add 10 class ascendancy entities (2 ascendancies per class, all dev-split compatible names)
    class_ascs: list[tuple[str, list[str]]] = []
    for ci in range(n_classes):
        cls_name = f"Class{ci:02d}"
        ascs = []
        cand_idx = 0
        while len(ascs) < 2:
            aname = f"Asc{ci:02d}X{cand_idx}"
            cand_idx += 1
            if is_dev_ascendancy(aname):
                ascs.append(aname)
                entities.append(_make_entity(f"asc:{aname}/Node", "10% increased Attack and Cast Speed"))
        class_ascs.append((cls_name, ascs))

    conn = sqlite3.connect(db_path)
    conn.executescript(SCHEMA)
    for ent in entities:
        conn.execute(
            "INSERT INTO entity VALUES(?,?,?,?,?)",
            (ent["uid"], ent["kind"], ent["name"], json.dumps(ent["text"]), json.dumps(ent)),
        )
        conn.execute("INSERT INTO search VALUES(?,?,?)", (ent["uid"], ent["name"], "\n".join(ent["text"])))
        conn.executemany(
            "INSERT INTO fact VALUES(?,?,?,?,?)",
            [(ent["uid"], f.actor, f.op, f.resource, f.quote) for f in extract_facts(ent)],
        )

    index_builds = []
    base_rows = []
    build_counter = 0

    for ci, (cls_name, ascs) in enumerate(class_ascs):
        for asc in ascs:
            asc_records = []
            for bi in range(builds_per_asc):
                build_counter += 1
                bid = f"{build_counter:08x}"
                lvl = rng.randint(90, 100)
                pts = rng.randint(95, 120)
                lt = "trade" if (bi % 3 != 0) else "ssf"
                ilvl = rng.randint(74, 86)
                iqual = rng.randint(0, 20)
                glvl = rng.randint(18, 21)
                runes = rng.randint(0, 4)
                corrupt = rng.randint(0, 3)

                if include_eviscerate and bi == builds_per_asc - 1:
                    skill = "Eviscerate"
                else:
                    skill = "Spark" if (bi % 2 == 0) else "Ice Shot"

                inv_score = (
                    0.35 * (lvl - 95) / 3.0
                    + 0.25 * (pts - 108) / 8.0
                    + 0.40 * (ilvl - 80) / 4.0
                    + 0.25 * (glvl - 19.5)
                    + 0.20 * runes
                    + 0.20 * corrupt
                    + (0.3 if lt == "trade" else 0.0)
                )

                pieces = {f"asc:{asc}/Node"}
                if skill == "Spark":
                    pieces.add("skill:act_int/Spark")
                elif skill == "Ice Shot":
                    pieces.add("skill:act_dex/Ice Shot")
                else:
                    pieces.add("skill:act_str/Eviscerate")

                has_recipe = False
                if mode_effect == "recipe":
                    has_recipe = rng.random() < 0.5
                    if has_recipe:
                        pieces.add("unique:ring/ChargeMaker")
                        pieces.add("unique:amulet/ChargeSpender")
                    elif rng.random() < 0.3:
                        # Single half only (no pair!)
                        pieces.add("unique:ring/ChargeMaker")
                    if rng.random() < 0.4:
                        pieces.add("notable/FillerA")
                    if rng.random() < 0.4:
                        pieces.add("notable/FillerB")
                    latent = 0.6 * inv_score + (2.4 if has_recipe else 0.0) + rng.gauss(0.0, 0.35)
                elif mode_effect == "investment_only":
                    # Recipe mildly correlated with investment, but power comes ONLY from investment
                    has_recipe = (inv_score + rng.gauss(0.0, 0.5)) > 0.2
                    if has_recipe:
                        pieces.add("unique:ring/ChargeMaker")
                        pieces.add("unique:amulet/ChargeSpender")
                    if rng.random() < 0.4:
                        pieces.add("notable/FillerA")
                    latent = 2.5 * inv_score + rng.gauss(0.0, 0.15)
                elif mode_effect == "skill_only":
                    # Planted effect comes ONLY from main-skill identity (Spark > Ice Shot);
                    # within Spark and within Ice Shot, power is pure noise.
                    if skill == "Spark":
                        pieces.add("notable/SkillFlagA")
                        latent = 2.5 + rng.gauss(0.0, 0.4)
                    else:
                        latent = 0.0 + rng.gauss(0.0, 0.4)
                else:
                    raise ValueError(mode_effect)

                dps = 100_000.0 * math.exp(latent + rng.gauss(0.0, 0.05))
                ehp = 20_000.0 * math.exp(0.9 * latent + rng.gauss(0.0, 0.05))
                phys = 8_000.0 * math.exp(0.9 * latent + rng.gauss(0.0, 0.05))
                ele = 12_000.0 * math.exp(0.9 * latent + rng.gauss(0.0, 0.05))

                xml_str = _build_xml(
                    level=lvl,
                    points=pts,
                    league_type=lt,
                    gem_levels=(glvl, glvl - 1),
                    gem_qualities=(iqual, 10),
                    item_levels=(ilvl, ilvl),
                    item_qualities=(iqual, iqual),
                    runes=runes,
                    corrupted=corrupt,
                    unique_ids=(f"u-{bid}-1", f"u-{bid}-2", f"u-{bid}-3"),
                    main_skill=skill,
                )
                (builds_dir / f"{bid}.xml").write_text(xml_str, encoding="utf-8")

                index_builds.append({
                    "id": bid,
                    "className": cls_name,
                    "ascendancy": asc,
                    "level": lvl,
                    "leagueType": lt,
                    "mainSkill": skill,
                    "pointsSpent": pts,
                    "flags": [],
                    "duplicateOf": None,
                    "stats": {"CombinedDPS": dps, "TotalEHP": ehp},
                })
                conn.execute(
                    "INSERT INTO build VALUES(?,?,?,?,?,?,?,?,?)",
                    (bid, "2026-12-23", cls_name, asc, lvl, lt, skill, dps, ehp),
                )
                conn.executemany("INSERT INTO build_piece VALUES(?,?)", [(bid, u) for u in sorted(pieces)])
                asc_records.append((bid, skill, dps, ehp, phys, ele))

            # Optional within-ascendancy label shuffle (for null/shuffled tests)
            if shuffle_seed is not None:
                shuf_rng = random.Random(f"{shuffle_seed}-{asc}")
                metrics_only = [r[2:] for r in asc_records]
                shuf_rng.shuffle(metrics_only)
                asc_records = [(r[0], r[1], *m) for r, m in zip(asc_records, metrics_only)]

            for bid, skill, dps, ehp, phys, ele in asc_records:
                base_rows.append({
                    "id": bid,
                    "mode": "strict",
                    "skill": skill,
                    "delivery": "spell",
                    "dps": dps,
                    "dps_source": "pob",
                    "ehp": ehp,
                    "phys_hit": phys,
                    "ele_hit": ele,
                    "chaos_hit": ele * 0.7,
                    "life": 3000,
                    "es": 2000,
                    "fire_res": 75,
                    "cold_res": 75,
                    "light_res": 75,
                    "pob_commit": "abc123",
                    "error": None,
                })
                if include_exported:
                    base_rows.append({
                        "id": bid,
                        "mode": "exported",
                        "skill": skill,
                        "delivery": "spell",
                        "dps": dps * 1.15,
                        "dps_source": "pob",
                        "ehp": ehp * 1.05,
                        "phys_hit": phys * 1.05,
                        "ele_hit": ele * 1.05,
                        "chaos_hit": ele * 0.7,
                        "life": 3000,
                        "es": 2000,
                        "fire_res": 75,
                        "cold_res": 75,
                        "light_res": 75,
                        "pob_commit": "abc123",
                        "error": None,
                    })

    conn.commit()
    conn.close()
    (snap_dir / "index.json").write_text(json.dumps({"builds": index_builds}), encoding="utf-8")
    base_path.write_text("\n".join(json.dumps(r) for r in base_rows) + "\n", encoding="utf-8")
    return db_path, corpus_dir, base_path


def _create_synthetic_b_fixture(
    tmpdir: Path,
    *,
    mode_effect: str = "link",
    n_classes: int = 10,
    builds_per_asc: int = 4,
    seed: int = 202,
    shuffle_seed: int | None = None,
    inject_nulls: bool = False,
) -> tuple[Path, Path, Path]:
    """Create a complete synthetic (scout.db, base.jsonl, ablate.jsonl) fixture for Test B."""
    rng = random.Random(seed)
    tmpdir.mkdir(parents=True, exist_ok=True)
    db_path = tmpdir / "scout.db"
    base_path = tmpdir / "base.jsonl"
    ablate_path = tmpdir / "ablate.jsonl"

    # Real mechanic entities: main skill consumes Power Charges & deals Cold Bow Projectile damage
    entities = [
        _make_entity(
            "skill:act_dex/Frost Volleys",
            "Fires Cold Arrows. Consumes your Power Charges to deal more Cold Damage and inflict Freeze.",
            types=["Attack", "Projectile", "Cold", "Bow", "RequiresCharges"],
            weapons=["Bow"],
        ),
        # Strongly linked pieces (high LinkScorer score)
        _make_entity("notable/Power Battery", "Gain a Power Charge when you inflict Freeze. 20% increased Cold Damage."),
        _make_entity("notable/Winter Fletcher", "30% increased Cold Damage with Bows. Increased Freeze buildup."),
        _make_entity("unique:quiver/Frost Quiver", "Adds Cold Damage to Bow Attacks. +1 to Maximum Power Charges."),
        _make_entity("skill:act_int/Cold Herald", "Herald that adds Cold Damage to Attacks and triggers on Freeze.", types=["Buff", "Cold", "Herald", "Persistent", "HasReservation"]),
        _make_entity(
            "support:sup_dex/Frost Charge Support",
            "Supports Attack skills. Supported skills gain a Power Charge and deal more Cold Damage.",
            requires=["Attack"],
        ),
        # Weakly / unlinked pieces (low LinkScorer score)
        _make_entity("notable/Stone Skin", "20% increased Armour and Thorns."),
        _make_entity("notable/Fire Mastery", "25% increased Fire Damage and Ignite duration."),
        _make_entity("unique:ring/Chaos Band", "Adds Chaos Damage to Minion Spells."),
        _make_entity("skill:act_str/War Stomp", "Slams the ground dealing Physical Mace damage.", types=["Attack", "Melee", "Slam"], weapons=["One Hand Mace"]),
        _make_entity(
            "support:sup_str/Brutal Support",
            "Supports Attack skills. Supported skills deal Physical damage.",
            requires=["Attack"],
        ),
        _make_entity(
            "support:sup_int/Minion Speed",
            "Supports Minion skills. Supported Minions move faster.",
            requires=["Minion"],
        ),
    ]

    class_ascs: list[tuple[str, list[str]]] = []
    for ci in range(n_classes):
        cls_name = f"Class{ci:02d}"
        ascs = []
        cand_idx = 0
        while len(ascs) < 2:
            aname = f"AscB{ci:02d}Y{cand_idx}"
            cand_idx += 1
            if is_dev_ascendancy(aname):
                ascs.append(aname)
                entities.append(_make_entity(f"asc:{aname}/Node", "10% increased Attack Speed"))
        class_ascs.append((cls_name, ascs))

    conn = sqlite3.connect(db_path)
    conn.executescript(SCHEMA)
    for ent in entities:
        conn.execute(
            "INSERT INTO entity VALUES(?,?,?,?,?)",
            (ent["uid"], ent["kind"], ent["name"], json.dumps(ent["text"]), json.dumps(ent)),
        )
        conn.execute("INSERT INTO search VALUES(?,?,?)", (ent["uid"], ent["name"], "\n".join(ent["text"])))
        conn.executemany(
            "INSERT INTO fact VALUES(?,?,?,?,?)",
            [(ent["uid"], f.actor, f.op, f.resource, f.quote) for f in extract_facts(ent)],
        )

    scorer = LinkScorer(entities)
    # Candidate build pieces: mix of linked & unlinked within EACH kind!
    piece_specs = [
        ("notable/Power Battery", "notable"),
        ("notable/Winter Fletcher", "notable"),
        ("notable/Stone Skin", "notable"),
        ("notable/Fire Mastery", "notable"),
        ("unique:quiver/Frost Quiver", "unique"),
        ("unique:ring/Chaos Band", "unique"),
        ("skill:act_int/Cold Herald", "skill"),
        ("skill:act_str/War Stomp", "skill"),
        ("support:sup_dex/Frost Charge Support", "support_main"),
        ("support:sup_str/Brutal Support", "support_main"),
        ("support:sup_int/Minion Speed", "support_other"),
    ]
    kind_base_loss = {
        "support_main": 0.25,
        "unique": 0.15,
        "skill": 0.12,
        "notable": 0.08,
        "support_other": 0.02,
    }

    base_rows = []
    ablate_rows = []
    bc = 0

    for cls_name, ascs in class_ascs:
        for asc in ascs:
            for _ in range(builds_per_asc):
                bc += 1
                bid = f"{bc:08x}"
                conn.execute(
                    "INSERT INTO build VALUES(?,?,?,?,?,?,?,?,?)",
                    (bid, "2026-12-23", cls_name, asc, 95, "trade", "Frost Volleys", 200_000.0, 30_000.0),
                )
                base_rows.append({
                    "id": bid,
                    "mode": "strict",
                    "skill": "Frost Volleys",
                    "delivery": "attack",
                    "dps": 200_000.0,
                    "dps_source": "pob",
                    "ehp": 30_000.0,
                    "phys_hit": 10_000.0,
                    "ele_hit": 15_000.0,
                    "chaos_hit": 9_000.0,
                    "life": 3500,
                    "es": 1000,
                    "fire_res": 75,
                    "cold_res": 75,
                    "light_res": 75,
                    "pob_commit": "abc123",
                    "error": None,
                })

                losses = []
                for uid, pkind in piece_specs:
                    lsc = scorer.score("Frost Volleys", uid)
                    if mode_effect == "link":
                        loss = kind_base_loss[pkind] + 0.12 * lsc + rng.gauss(0.0, 0.04)
                    elif mode_effect == "kind_only":
                        loss = kind_base_loss[pkind] + rng.gauss(0.0, 0.015)
                    else:
                        raise ValueError(mode_effect)
                    losses.append(max(0.001, loss))

                if shuffle_seed is not None:
                    shuf = random.Random(f"{shuffle_seed}-{bid}")
                    shuf.shuffle(losses)

                for (uid, pkind), loss in zip(piece_specs, losses):
                    ratio = math.exp(-loss)
                    ablate_rows.append({
                        "id": bid,
                        "mode": "strict",
                        "uid": uid,
                        "kind": pkind,
                        "dps_ratio": ratio,
                        "ehp_ratio": 1.0,
                        "phys_hit_ratio": 1.0,
                        "ele_hit_ratio": 1.0,
                        "error": None,
                    })

                if inject_nulls and bc <= 3:
                    ablate_rows.append({
                        "id": bid,
                        "mode": "strict",
                        "uid": "notable/Stone Skin",
                        "kind": "notable",
                        "dps_ratio": None,
                        "ehp_ratio": 1.0,
                        "phys_hit_ratio": 1.0,
                        "ele_hit_ratio": 1.0,
                        "error": None,
                    })
                    ablate_rows.append({
                        "id": bid,
                        "mode": "strict",
                        "uid": "notable/Fire Mastery",
                        "kind": "notable",
                        "dps_ratio": 0.9,
                        "ehp_ratio": 1.0,
                        "phys_hit_ratio": 1.0,
                        "ele_hit_ratio": 1.0,
                        "error": "calc failed",
                    })

    conn.commit()
    conn.close()
    base_path.write_text("\n".join(json.dumps(r) for r in base_rows) + "\n", encoding="utf-8")
    ablate_path.write_text("\n".join(json.dumps(r) for r in ablate_rows) + "\n", encoding="utf-8")
    return db_path, base_path, ablate_path


class TestMetricsAndPrimitives(unittest.TestCase):
    def test_auc_ties_count_half(self):
        # All predictions tied -> exact 0.5
        auc, pairs = pairwise_auc([1.0, 2.0, 3.0, 4.0], [5.0, 5.0, 5.0, 5.0])
        self.assertEqual(pairs, 6)
        self.assertAlmostEqual(auc, 0.5, places=12)

        # Partial ties: (0,1) tied s -> 0.5; (0,2) concordant -> 1.0; (1,2) concordant -> 1.0 -> 2.5/3
        auc, pairs = pairwise_auc([0.0, 1.0, 2.0], [1.0, 1.0, 2.0])
        self.assertEqual(pairs, 3)
        self.assertAlmostEqual(auc, 2.5 / 3.0, places=12)

        # Compare O(m log m) Fenwick against O(m^2) brute force across random arrays with heavy ties
        rng = random.Random(777)
        for _ in range(25):
            m = rng.randint(2, 40)
            ys = [rng.choice([0.0, 0.25, 0.5, 0.75, 1.0]) for _ in range(m)]
            ss = [rng.choice([0.0, 0.1, 0.2, 0.3]) for _ in range(m)]
            fast_auc, fast_pairs = pairwise_auc(ys, ss)

            conc = 0.0
            brute_pairs = 0
            for i in range(m):
                for j in range(i + 1, m):
                    if ys[i] == ys[j]:
                        continue
                    brute_pairs += 1
                    if ys[i] > ys[j]:
                        conc += 1.0 if ss[i] > ss[j] else (0.5 if ss[i] == ss[j] else 0.0)
                    else:
                        conc += 1.0 if ss[j] > ss[i] else (0.5 if ss[j] == ss[i] else 0.0)
            self.assertEqual(fast_pairs, brute_pairs)
            if brute_pairs == 0:
                self.assertIsNone(fast_auc)
            else:
                self.assertAlmostEqual(fast_auc, conc / brute_pairs, places=12)

    def test_auc_empty_and_constant(self):
        self.assertEqual(pairwise_auc([], []), (None, 0))
        self.assertEqual(pairwise_auc([1.0], [1.0]), (None, 0))
        self.assertEqual(pairwise_auc([1.0, 1.0, 1.0], [0.1, 0.5, 0.9]), (None, 0))

    def test_auc_same_skill_groups(self):
        # Group A: concordant (1 pair = 1.0); Group B: tied (1 pair = 0.5) -> 1.5/2 = 0.75
        auc, pairs = pairwise_auc([1.0, 2.0, 10.0, 20.0], [0.1, 0.9, 0.5, 0.5], groups=["A", "A", "B", "B"])
        self.assertEqual(pairs, 2)
        self.assertAlmostEqual(auc, 0.75, places=12)

    def test_splits_protocol_rule(self):
        self.assertTrue(matches_split("Warbringer", "dev"))
        self.assertFalse(matches_split("Warbringer", "final"))
        self.assertTrue(matches_split("Blood Mage", "final"))
        self.assertFalse(matches_split("Blood Mage", "dev"))
        self.assertTrue(matches_split("Blood Mage", "all"))
        self.assertTrue(matches_split("Warbringer", "all"))

    def test_ascendancy_power_and_proven_strong(self):
        recs = [
            {"id": "b1", "ascendancy": "Titan", "dps": 10, "ehp": 100, "phys_hit": 100, "ele_hit": 100},
            {"id": "b2", "ascendancy": "Titan", "dps": 20, "ehp": 10, "phys_hit": 200, "ele_hit": 200},
            {"id": "b3", "ascendancy": "Titan", "dps": 30, "ehp": 300, "phys_hit": 300, "ele_hit": 300},
            {"id": "b4", "ascendancy": "Titan", "dps": 40, "ehp": 400, "phys_hit": 50, "ele_hit": 400},
        ]
        pw = compute_ascendancy_power(recs)
        # b3 has damage rank 0.625 > 0.5 and survival min(0.625, 0.875, 0.625) = 0.625 > 0.5 -> proven strong
        self.assertTrue(pw["b3"]["proven_strong"])
        # b4 has highest dps (0.875) but lowest phys_hit (0.125) -> survival 0.125 -> NOT proven strong
        self.assertAlmostEqual(pw["b4"]["survival_rank"], 0.125)
        self.assertAlmostEqual(pw["b4"]["power"], 0.125)
        self.assertFalse(pw["b4"]["proven_strong"])

    def test_ablation_loss_and_null_handling(self):
        loss, err = compute_ablation_loss({
            "dps_ratio": 0.5,
            "ehp_ratio": 1.0,
            "phys_hit_ratio": 0.25,
            "ele_hit_ratio": 1.0,
            "error": None,
        })
        self.assertIsNone(err)
        self.assertAlmostEqual(loss, math.log(4.0), places=10)

        loss_n, err_n = compute_ablation_loss({
            "dps_ratio": None, "ehp_ratio": 1.0, "phys_hit_ratio": 1.0, "ele_hit_ratio": 1.0, "error": None,
        })
        self.assertIsNone(loss_n)
        self.assertEqual(err_n, "null_ratio")

        loss_e, err_e = compute_ablation_loss({
            "dps_ratio": 0.8, "ehp_ratio": 1.0, "phys_hit_ratio": 1.0, "ele_hit_ratio": 1.0, "error": "boom",
        })
        self.assertIsNone(loss_e)
        self.assertEqual(err_e, "error")

    def test_xml_active_item_set_and_older_patch_intersection(self):
        xml_new = _build_xml(
            level=96,
            points=112,
            item_levels=(82, 84),
            item_qualities=(20, 10),
            runes=3,
            corrupted=1,
            unique_ids=("a1", "a2", "a3"),
            inactive_unique_ids=("x1", "x2", "x3", "x4"),
        )
        cov_new = parse_build_xml(xml_new, main_skill_name="Spark")
        self.assertEqual(cov_new.level, 96.0)
        self.assertEqual(cov_new.points_spent, 112.0)
        self.assertAlmostEqual(cov_new.item_level_mean, 83.0)
        self.assertEqual(cov_new.rune_count, 3.0)
        self.assertEqual(cov_new.corrupted_count, 1.0)
        # Inactive ItemSet items must NOT pollute Unique IDs, item_level, runes, or corrupted count
        self.assertEqual(cov_new.equipped_unique_ids, frozenset({"a1", "a2", "a3"}))

        xml_old = _build_xml(
            level=92,
            points=105,
            include_ilvl=False,
            include_runes=False,
            item_qualities=(20, 20),
            corrupted=0,
        )
        cov_old = parse_build_xml(xml_old, main_skill_name="Spark")
        self.assertIsNone(cov_old.item_level_mean)
        self.assertFalse(cov_old.has_rune_schema)

        d_new = cov_new.numeric_dict()
        d_new["has_rune_schema"] = cov_new.has_rune_schema
        d_new["league_type"] = cov_new.league_type
        d_old = cov_old.numeric_dict()
        d_old["has_rune_schema"] = cov_old.has_rune_schema
        d_old["league_type"] = cov_old.league_type
        common = intersect_present_covariates([[d_new], [d_old]])
        self.assertNotIn("item_level_mean", common)
        self.assertNotIn("rune_count", common)
        self.assertIn("level", common)
        self.assertIn("points_spent", common)

    def test_near_duplicate_clustering(self):
        # b1 & b2 share 3 UIDs; b2 & b3 share 3 UIDs -> transitive cluster {b1, b2, b3}
        # b4 shares only 2 UIDs with b1 -> stays separate
        # b5 has empty UIDs -> stays separate
        uids = {
            "b1": frozenset({"u1", "u2", "u3", "u4"}),
            "b2": frozenset({"u2", "u3", "u4", "u5", "u6"}),
            "b3": frozenset({"u4", "u5", "u6", "u7"}),
            "b4": frozenset({"u1", "u2", "u9", "u10"}),
            "b5": frozenset(),
        }
        reps, clusters, b2c = cluster_near_duplicates(["b3", "b1", "b5", "b2", "b4"], uids, min_shared_uids=3)
        self.assertEqual(len(clusters), 3)
        self.assertEqual(clusters, [["b1", "b2", "b3"], ["b4"], ["b5"]])
        self.assertEqual(reps, ["b1", "b4", "b5"])
        self.assertEqual(b2c["b1"], b2c["b2"])
        self.assertEqual(b2c["b2"], b2c["b3"])
        self.assertNotEqual(b2c["b1"], b2c["b4"])

    def test_ridge_non_negative_constraint(self):
        X = [[0.0], [1.0], [2.0], [3.0]]
        y = [3.0, 2.0, 1.0, 0.0]  # negatively correlated
        m_free = fit_ridge(X, y, ["x"], lam=0.01)
        self.assertLess(m_free.weights[0], 0.0)
        m_nn = fit_ridge(X, y, ["x"], lam=0.01, non_negative_cols=frozenset({0}))
        self.assertEqual(m_nn.weights, ())
        self.assertEqual(predict_ridge(m_nn, X), [1.5, 1.5, 1.5, 1.5])

    def test_bootstrap_deterministic_and_tiny(self):
        self.assertIsNone(class_bootstrap_ci([0.1]))
        c1 = class_bootstrap_ci([0.05, 0.06, 0.04, 0.07, 0.08], n_boot=2000, seed=42)
        c2 = class_bootstrap_ci([0.05, 0.06, 0.04, 0.07, 0.08], n_boot=2000, seed=42)
        self.assertEqual(c1, c2)
        self.assertGreater(c1["ci95_low"], 0.0)


class TestPowerA(unittest.TestCase):
    def test_a_planted_recipe_passes_and_cli(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td)
            db_path, corpus_dir, base_path = _create_synthetic_a_fixture(
                p, mode_effect="recipe", n_classes=10, builds_per_asc=12, seed=101, include_exported=True
            )
            out_path = p / "a.json"
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = cli_main([
                    "a",
                    "--db", str(db_path),
                    "--corpus", str(corpus_dir),
                    "--base", str(base_path),
                    "--split", "dev",
                    "--out", str(out_path),
                    "--n-boot", "2000",
                ])
            self.assertEqual(rc, 0)
            report = buf.getvalue()
            self.assertIn("PASS", report)
            self.assertIn("exported / sensitivity", report)

            res = json.loads(out_path.read_text(encoding="utf-8"))
            self.assertEqual(res["verdict"], "PASS", res["main"]["conditions"])
            self.assertTrue(res["pass"])
            for cname, cinfo in res["main"]["conditions"].items():
                self.assertTrue(cinfo["pass"], f"{cname}: {cinfo}")
            self.assertGreaterEqual(res["main"]["metrics"]["delta"], 0.03)
            self.assertEqual(res["main"]["counts"]["classes"], 10)
            self.assertIn("exported", res["sensitivity"])

            # Deterministic check
            res2 = run_test_a(db_path, corpus_dir, base_path, split="dev", n_boot=2000)
            self.assertEqual(res, res2)

    def test_a_shuffled_labels_fail_across_seeds(self):
        for shuf_seed in (1, 2, 3, 4, 5):
            with tempfile.TemporaryDirectory() as td:
                p = Path(td)
                db_path, corpus_dir, base_path = _create_synthetic_a_fixture(
                    p, mode_effect="recipe", n_classes=10, builds_per_asc=12, seed=101, shuffle_seed=shuf_seed
                )
                res = run_test_a(db_path, corpus_dir, base_path, split="dev", n_boot=1000)
                # Ensure strictly valid RFC 8259 JSON (no NaN / Infinity)
                json.dumps(res, allow_nan=False)
                self.assertEqual(res["verdict"], "FAIL", f"seed={shuf_seed} unexpectedly passed: {res['main']['metrics']}")
                self.assertFalse(res["pass"])

    def test_a_investment_only_effect_fails(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td)
            db_path, corpus_dir, base_path = _create_synthetic_a_fixture(
                p, mode_effect="investment_only", n_classes=10, builds_per_asc=12, seed=303
            )
            res = run_test_a(db_path, corpus_dir, base_path, split="dev", n_boot=1000)
            self.assertEqual(res["verdict"], "FAIL", res["main"]["metrics"])
            self.assertGreater(res["main"]["metrics"]["auc_base"], 0.80)
            self.assertLess(res["main"]["metrics"]["delta"], 0.03)

    def test_a_skill_identity_only_fails_same_skill_condition(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td)
            db_path, corpus_dir, base_path = _create_synthetic_a_fixture(
                p, mode_effect="skill_only", n_classes=10, builds_per_asc=14, seed=404, include_eviscerate=False
            )
            res = run_test_a(db_path, corpus_dir, base_path, split="dev", n_boot=1000)
            # Overall delta is positive (skill identity helps across skills), but same-skill must FAIL
            self.assertGreater(res["main"]["metrics"]["delta"], 0.03)
            self.assertFalse(res["main"]["conditions"]["same_skill_positive"]["pass"], res["main"]["conditions"])
            self.assertEqual(res["verdict"], "FAIL")

    def test_a_leakage_changing_held_out_labels_does_not_change_fold_model(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td)
            db_path, corpus_dir, base_path = _create_synthetic_a_fixture(
                p, mode_effect="recipe", n_classes=5, builds_per_asc=10, seed=505
            )
            res1 = run_test_a(
                db_path, corpus_dir, base_path, split="dev", n_boot=200, include_fold_models=True
            )
            target_class = "Class00"
            model_before = res1["main"]["fold_models"][target_class]

            # Identify all builds in Class00 and invert/scramble their power labels in base.jsonl
            conn = sqlite3.connect(db_path)
            held_ids = {r[0] for r in conn.execute("SELECT id FROM build WHERE class = ?", (target_class,))}
            conn.close()
            self.assertTrue(held_ids)

            rows = [json.loads(line) for line in base_path.read_text(encoding="utf-8").splitlines() if line.strip()]
            for r in rows:
                if r["id"] in held_ids:
                    r["dps"] = 1.0 / max(r["dps"], 1.0) * 1e12
                    r["ehp"] = 1.0 / max(r["ehp"], 1.0) * 1e9
                    r["phys_hit"] = 1.0 / max(r["phys_hit"], 1.0) * 1e8
                    r["ele_hit"] = 1.0 / max(r["ele_hit"], 1.0) * 1e8
            base_path.write_text("\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")

            res2 = run_test_a(
                db_path, corpus_dir, base_path, split="dev", n_boot=200, include_fold_models=True
            )
            model_after = res2["main"]["fold_models"][target_class]
            self.assertEqual(model_before, model_after)

    def test_a_unknown_builds_and_duplicate_clustering(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td)
            db_path, corpus_dir, base_path = _create_synthetic_a_fixture(
                p, mode_effect="recipe", n_classes=4, builds_per_asc=6, seed=606
            )
            # Corrupt 2 base rows to unknown (error and dps=0) and remove 1 row entirely
            rows = [json.loads(line) for line in base_path.read_text(encoding="utf-8").splitlines() if line.strip()]
            rows[0]["error"] = "pob timeout"
            rows[1]["dps"] = 0.0
            rows.pop(2)
            base_path.write_text("\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")

            # Make builds 3 and 4 share 3 Unique IDs -> should merge into 1 cluster
            bdir = corpus_dir / "conquerors-of-wraeclast" / "2026-12-23" / "builds"
            id3, id4 = rows[3]["id"], rows[4]["id"]
            shared_xml = _build_xml(unique_ids=("shared-1", "shared-2", "shared-3"))
            (bdir / f"{id3}.xml").write_text(shared_xml, encoding="utf-8")
            (bdir / f"{id4}.xml").write_text(shared_xml, encoding="utf-8")

            res = run_test_a(db_path, corpus_dir, base_path, split="dev", n_boot=200)
            c = res["main"]["counts"]
            self.assertEqual(c["builds_unknown"], 3)
            self.assertEqual(c["unknown_reasons"]["error"], 1)
            self.assertEqual(c["unknown_reasons"]["invalid_dps"], 1)
            self.assertEqual(c["unknown_reasons"]["missing_in_base"], 1)
            self.assertEqual(c["duplicate_clusters_merged"], 1)
            self.assertEqual(c["clusters"], c["builds_resolved"] - 1)
            # Only 4 classes -> positive_classes condition must be FAIL (insufficient)
            self.assertEqual(res["main"]["conditions"]["positive_classes_ge_7_of_10"]["status"], "FAIL (insufficient)")

    def test_a_empty_and_tiny_inputs_do_not_crash(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td)
            db_path = p / "empty.db"
            conn = sqlite3.connect(db_path)
            conn.executescript(SCHEMA)
            conn.commit()
            conn.close()
            corpus_dir = p / "corpus"
            corpus_dir.mkdir()
            base_path = p / "base.jsonl"
            base_path.write_text("", encoding="utf-8")
            out_path = p / "out.json"

            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = cli_main([
                    "a", "--db", str(db_path), "--corpus", str(corpus_dir),
                    "--base", str(base_path), "--split", "all", "--out", str(out_path),
                ])
            self.assertEqual(rc, 0)
            res = json.loads(out_path.read_text(encoding="utf-8"))
            self.assertEqual(res["verdict"], "FAIL")
            for c in res["main"]["conditions"].values():
                self.assertEqual(c["status"], "FAIL (insufficient)")

            # Tiny input: 1 class, 2 builds
            db2, c2, b2 = _create_synthetic_a_fixture(p / "tiny", n_classes=1, builds_per_asc=2, seed=7)
            res_tiny = run_test_a(db2, c2, b2, split="all", n_boot=100)
            self.assertEqual(res_tiny["verdict"], "FAIL")
            for c in res_tiny["main"]["conditions"].values():
                self.assertEqual(c["status"], "FAIL (insufficient)")

    def test_a_transfer_uses_only_shared_covariates(self):
        # Train cohort has item_level_mean and rune_count; transfer cohort lacks both
        train = []
        transfer = []
        for i in range(24):
            cls = f"C{i % 4}"
            asc = f"A{i % 4}"
            has_r = (i % 2 == 0)
            train.append(BuildEntry(
                id=f"tr{i}", snapshot="2026-12-23", class_name=cls, ascendancy=asc,
                level=95, league_type="trade", main_skill="Spark", base_skill="Spark",
                dps=100, ehp=100, phys_hit=100, ele_hit=100,
                covariates={"level": 90 + (i % 5), "points_spent": 100.0, "item_level_mean": 82.0, "rune_count": 2.0, "has_rune_schema": True, "league_type": "trade"},
                equipped_unique_ids=frozenset(),
                recipes=frozenset({"pair:power_charge"}) if has_r else frozenset(),
                power=0.8 if has_r else 0.2,
            ))
            transfer.append(BuildEntry(
                id=f"te{i}", snapshot="2026-09-17", class_name=cls, ascendancy=asc,
                level=95, league_type="trade", main_skill="Spark", base_skill="Spark",
                dps=100, ehp=100, phys_hit=100, ele_hit=100,
                covariates={"level": 90 + (i % 5), "points_spent": 100.0, "item_level_mean": None, "rune_count": 0.0, "has_rune_schema": False, "league_type": "trade"},
                equipped_unique_ids=frozenset(),
                recipes=frozenset({"pair:power_charge"}) if has_r else frozenset(),
                power=0.8 if has_r else 0.2,
            ))
        tr_res = evaluate_transfer_a(train, transfer)
        self.assertNotIn("item_level_mean", tr_res["shared_covariates"])
        self.assertNotIn("rune_count", tr_res["shared_covariates"])
        self.assertIn("level", tr_res["shared_covariates"])


class TestPowerB(unittest.TestCase):
    def test_b_planted_link_signal_passes_and_cli(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td)
            db_path, base_path, ablate_path = _create_synthetic_b_fixture(
                p, mode_effect="link", n_classes=10, builds_per_asc=3, seed=202, inject_nulls=True
            )
            out_path = p / "b.json"
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = cli_main([
                    "b",
                    "--db", str(db_path),
                    "--base", str(base_path),
                    "--ablate", str(ablate_path),
                    "--split", "dev",
                    "--out", str(out_path),
                ])
            self.assertEqual(rc, 0)
            report = buf.getvalue()
            self.assertIn("PASS", report)

            res = json.loads(out_path.read_text(encoding="utf-8"))
            self.assertEqual(res["verdict"], "PASS", res["main"]["conditions"])
            self.assertTrue(res["pass"])
            self.assertGreaterEqual(res["main"]["metrics"]["auc_full"], 0.60)
            self.assertGreaterEqual(res["main"]["metrics"]["delta"], 0.05)
            self.assertEqual(res["main"]["counts"]["classes"], 10)
            # Null ratios & error rows were dropped and counted
            self.assertEqual(res["main"]["counts"]["ablate_rows_dropped"], 6)
            self.assertEqual(res["main"]["counts"]["dropped_reasons"]["null_ratio"], 3)
            self.assertEqual(res["main"]["counts"]["dropped_reasons"]["error"], 3)
            # support_main and support_other are distinct in kind counts
            self.assertIn("support_main", res["main"]["counts"]["piece_kinds"])
            self.assertIn("support_other", res["main"]["counts"]["piece_kinds"])

    def test_b_shuffled_losses_fail_across_seeds(self):
        for shuf_seed in (10, 20, 30, 40, 50):
            with tempfile.TemporaryDirectory() as td:
                p = Path(td)
                db_path, base_path, ablate_path = _create_synthetic_b_fixture(
                    p, mode_effect="link", n_classes=10, builds_per_asc=3, seed=202, shuffle_seed=shuf_seed
                )
                res = run_test_b(db_path, base_path, ablate_path, split="dev")
                self.assertEqual(res["verdict"], "FAIL", f"seed={shuf_seed} unexpectedly passed: {res['main']['metrics']}")

    def test_b_kind_only_effect_fails(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td)
            db_path, base_path, ablate_path = _create_synthetic_b_fixture(
                p, mode_effect="kind_only", n_classes=10, builds_per_asc=3, seed=707
            )
            res = run_test_b(db_path, base_path, ablate_path, split="dev")
            self.assertEqual(res["verdict"], "FAIL", res["main"]["metrics"])
            self.assertGreater(res["main"]["metrics"]["auc_kind_only"], 0.75)
            self.assertLess(res["main"]["metrics"]["delta"], 0.05)

    def test_b_leakage_changing_held_out_losses_does_not_change_fold_model(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td)
            db_path, base_path, ablate_path = _create_synthetic_b_fixture(
                p, mode_effect="link", n_classes=4, builds_per_asc=3, seed=808
            )
            res1 = run_test_b(db_path, base_path, ablate_path, split="dev", include_fold_models=True)
            target_class = "Class00"
            model_before = res1["main"]["fold_models"][target_class]

            conn = sqlite3.connect(db_path)
            held_ids = {r[0] for r in conn.execute("SELECT id FROM build WHERE class = ?", (target_class,))}
            conn.close()
            self.assertTrue(held_ids)

            rows = [json.loads(line) for line in ablate_path.read_text(encoding="utf-8").splitlines() if line.strip()]
            for i, r in enumerate(rows):
                if r["id"] in held_ids:
                    r["dps_ratio"] = 0.05 + 0.07 * (i % 10)
            ablate_path.write_text("\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")

            res2 = run_test_b(db_path, base_path, ablate_path, split="dev", include_fold_models=True)
            model_after = res2["main"]["fold_models"][target_class]
            self.assertEqual(model_before, model_after)

    def test_b_empty_and_tiny_inputs_do_not_crash(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td)
            db_path = p / "empty.db"
            conn = sqlite3.connect(db_path)
            conn.executescript(SCHEMA)
            conn.commit()
            conn.close()
            base_path = p / "base.jsonl"
            ablate_path = p / "ablate.jsonl"
            out_path = p / "out.json"
            base_path.write_text("", encoding="utf-8")
            ablate_path.write_text("", encoding="utf-8")

            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = cli_main([
                    "b", "--db", str(db_path), "--base", str(base_path),
                    "--ablate", str(ablate_path), "--split", "all", "--out", str(out_path),
                ])
            self.assertEqual(rc, 0)
            res = json.loads(out_path.read_text(encoding="utf-8"))
            self.assertEqual(res["verdict"], "FAIL")
            for c in res["main"]["conditions"].values():
                self.assertEqual(c["status"], "FAIL (insufficient)")

            # Tiny: 2 classes (insufficient for >= 9 of 10)
            db2, b2, a2 = _create_synthetic_b_fixture(p / "tiny", n_classes=2, builds_per_asc=2, seed=9)
            res_tiny = run_test_b(db2, b2, a2, split="dev")
            json.dumps(res_tiny, allow_nan=False)
            self.assertEqual(res_tiny["verdict"], "FAIL")
            self.assertEqual(
                res_tiny["main"]["conditions"]["positive_classes_ge_9_of_10"]["status"],
                "FAIL (insufficient)",
            )

    def test_b_xml_support_group_classification(self):
        from tools.power.test_b import normalize_ablate_kind
        xml = _build_xml(
            main_skill="Spark",
            main_supports=("Added Lightning",),
            other_supports=("Fast Move",),
        )
        cov = parse_build_xml(xml, main_skill_name="Spark")
        ent_main = _make_entity("support:sup_int/Added Lightning", "Supports spells", id="AddedLightning")
        ent_other = _make_entity("support:sup_dex/Fast Move", "Supports movement", id="FastMove")
        self.assertEqual(normalize_ablate_kind("support", ent_main["uid"], entity=ent_main, xml_cov=cov), "support_main")
        self.assertEqual(normalize_ablate_kind("support", ent_other["uid"], entity=ent_other, xml_cov=cov), "support_other")


if __name__ == "__main__":
    unittest.main()
