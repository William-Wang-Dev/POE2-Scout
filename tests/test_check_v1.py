"""v1 checker and negation fact regression tests for poe2-scout."""

from __future__ import annotations

import json
import pathlib
import unittest

from scout.check import check_cards
from scout.facts import extract_facts
from scout.prompt import build_prompt
from scout.render import render

ROOT = pathlib.Path(__file__).resolve().parent.parent
if not (ROOT / "data/entities.json").is_file():
    raise unittest.SkipTest("Run python3 setup_scout.py to generate data/entities.json")
DATA = json.loads((ROOT / "data/entities.json").read_text(encoding="utf-8"))
BY = {e["uid"]: e for e in DATA}


def _make_card(seed: str, pieces: list[dict], chain: list[dict], **extra) -> dict:
    base = {
        "title": "Test card",
        "risk": "odd",
        "summary": "Short test interaction",
        "pieces": pieces,
        "chain": chain,
        "assumptions": ["Mechanic triggers as worded"],
        "biggest_doubt": "Timing in game",
        "cheapest_test": "Try in hideout; drop if resource never increases.",
    }
    base.update(extra)
    return base


class NegationFactRegressions(unittest.TestCase):
    def test_cannot_gain_not_extracted_as_produce(self):
        cases = [
            ("skill:act_int/Flicker Strike", "power_charge"),
            ("skill:act_str/Oil Barrage", "power_charge"),
            ("skill:other/Hollow Form", "power_charge"),
            ("skill:act_str/Flame Breath", "rage"),
            ("skill:act_str/Rampage", "rage"),
            ("skill:act_str/Eviscerate", "frenzy_charge"),
            ("keystone/Ritual Cadence", "meta_energy"),
            ("support:sup_dex/Ferocity", "frenzy_charge"),
        ]
        for uid, res in cases:
            facts = extract_facts(BY[uid])
            self.assertFalse(
                any(f.op == "produce" and f.resource == res for f in facts),
                f"{uid} wrongly extracted produce {res}: {facts}",
            )
            self.assertTrue(
                any(f.op == "downside" and f.resource == res for f in facts),
                f"{uid} missing downside {res}: {facts}",
            )

    def test_cannot_inflict_or_consume_not_extracted_as_positive(self):
        inflict_cases = [
            ("support:sup_str/Flame Pillar", "ignite"),
            ("support:sup_str/Bloodlust", "bleeding"),
            ("support:sup_str/Exploit Weakness", "armour_break"),
            ("support:sup_int/Elemental Focus", "elemental_ailment"),
            ("skill:other/Bloodmoon Crystals", "bleeding"),
        ]
        for uid, res in inflict_cases:
            facts = extract_facts(BY[uid])
            self.assertFalse(
                any(f.op == "inflict" and f.resource == res for f in facts),
                f"{uid} wrongly extracted inflict {res}: {facts}",
            )
            self.assertTrue(
                any(f.op == "downside" and f.resource == res for f in facts),
                f"{uid} missing downside {res}: {facts}",
            )

        ci_facts = extract_facts(BY["support:sup_dex/Charge Inhibitor"])
        self.assertFalse(any(f.op == "consume" and f.resource == "charge" for f in ci_facts))
        self.assertTrue(any(f.op == "downside" and f.resource == "charge" for f in ci_facts))


class CheckV1Rules(unittest.TestCase):
    def test_accepts_database_piece_outside_pack(self):
        sq = "skill:other/Summon Squire"
        ally = "notable/Sturdy Ally"
        mace = "unique:mace/Brutus' Lead Sprinkler"
        # Minimal pack containing ONLY the seed; ally and mace come from the full DB
        tiny_pack = {"seed": sq, "ascendancy": "Knight", "entities": [BY[sq]], "chains": []}
        c = _make_card(
            sq,
            pieces=[
                {"uid": sq, "used_by": "player"},
                {"uid": ally, "used_by": "player"},
                {"uid": mace, "used_by": "ally"},
            ],
            chain=[
                {
                    "from": sq, "to": ally, "type": "transfer", "actor": "ally",
                    "from_quote": "Summon a Reviving Companion",
                    "to_quote": "Companions gain your Strength", "why": "Squire inherits player Strength",
                },
                {
                    "from": ally, "to": mace, "type": "scale", "actor": "ally",
                    "from_quote": "Companions gain your Strength",
                    "to_quote": "Added Attack Fire Damage per 25 Strength", "why": "Scales Squire mace fire damage",
                },
            ],
        )
        res = check_cards([c], tiny_pack)[0]
        self.assertTrue(res["ok"], res["errors"])

        # Truly unknown UID still rejected
        c_bad = _make_card(
            sq,
            pieces=[{"uid": sq, "used_by": "player"}, {"uid": "unique:ring/NotReal", "used_by": "player"}],
            chain=[],
        )
        res_bad = check_cards([c_bad], tiny_pack)[0]
        self.assertFalse(res_bad["ok"])
        self.assertTrue(any("unknown" in e.lower() for e in res_bad["errors"]))

    def test_support_requires_on_and_must_fit_target_skill(self):
        leap = "skill:act_str/Leap Slam"
        spark = "skill:act_int/Spark"
        # Rage I requires Melee & Hit (fits Leap Slam, NOT Spark)
        rage = "support:sup_str/Rage I"
        pack = {"seed": leap, "ascendancy": "Titan", "entities": [BY[leap], BY[spark], BY[rage]], "chains": []}

        # 1. Missing 'on' -> error
        c_no_on = _make_card(
            leap,
            pieces=[{"uid": leap, "used_by": "player"}, {"uid": rage, "used_by": "player"}],
            chain=[{
                "from": leap, "to": rage, "type": "feed", "actor": "player",
                "from_quote": "Melee", "to_quote": "Supports Melee Attacks", "why": "Fits melee",
            }],
        )
        r1 = check_cards([c_no_on], pack)[0]
        self.assertFalse(r1["ok"])
        self.assertTrue(any("'on'" in e for e in r1["errors"]), r1["errors"])

        # 2. Unfit target skill (Rage I placed on Spark, even though Leap Slam is also in pieces!) -> error
        c_wrong_target = _make_card(
            leap,
            pieces=[
                {"uid": leap, "used_by": "player"},
                {"uid": spark, "used_by": "player"},
                {"uid": rage, "used_by": "player", "on": spark},
            ],
            chain=[
                {
                    "from": leap, "to": spark, "type": "scale", "actor": "player",
                    "from_quote": "Attack", "to_quote": "Spell", "why": "Paired skills",
                },
                {
                    "from": spark, "to": rage, "type": "feed", "actor": "player",
                    "from_quote": "Hit", "to_quote": "Supports Melee Attacks", "why": "Bad socket",
                },
            ],
        )
        r2 = check_cards([c_wrong_target], pack)[0]
        self.assertFalse(r2["ok"])
        self.assertTrue(any("does not fit" in e.lower() for e in r2["errors"]), r2["errors"])

        # 3. Fit target skill (Rage I placed on Leap Slam) -> passes
        c_good = _make_card(
            leap,
            pieces=[
                {"uid": leap, "used_by": "player"},
                {"uid": rage, "used_by": "player", "on": leap},
            ],
            chain=[{
                "from": leap, "to": rage, "type": "feed", "actor": "player",
                "from_quote": "Melee", "to_quote": "Supports Melee Attacks", "why": "Leap Slam gains Rage",
            }],
        )
        r3 = check_cards([c_good], pack)[0]
        self.assertTrue(r3["ok"], r3["errors"])

    def test_squire_parry_from_item_regression(self):
        sq = "skill:other/Summon Squire"
        sword = "unique:sword/Benevolence"  # Grants Skill: Parry
        parry = "skill:other/Parry"
        pack = {"seed": sq, "ascendancy": "Knight", "entities": [BY[sq], BY[sword], BY[parry]], "chains": []}

        # Defect (b): Squire uses Parry granted by equipped sword -> MUST FAIL quoting the rule
        c_squire_parry = _make_card(
            sq,
            pieces=[
                {"uid": sq, "used_by": "player"},
                {"uid": sword, "used_by": "ally"},
                {"uid": parry, "used_by": "ally"},
            ],
            chain=[
                {
                    "from": sq, "to": sword, "type": "transfer", "actor": "ally",
                    "from_quote": "Your Squire can be given equipment",
                    "to_quote": "Grants Skill: Parry", "why": "Equip sword on Squire",
                },
                {
                    "from": sword, "to": parry, "type": "grants", "actor": "ally",
                    "from_quote": "Grants Skill: Parry",
                    "to_quote": "Inflicts Parried on Hit", "why": "Squire uses granted Parry",
                },
            ],
        )
        r_bad = check_cards([c_squire_parry], pack)[0]
        self.assertFalse(r_bad["ok"])
        self.assertTrue(
            any("Cannot use Skills granted by Equipment" in e for e in r_bad["errors"]),
            r_bad["errors"],
        )

        # Even without listing the sword, skill:other/Parry on ally MUST FAIL
        c_squire_parry_bare = _make_card(
            sq,
            pieces=[{"uid": sq, "used_by": "player"}, {"uid": parry, "used_by": "ally"}],
            chain=[{
                "from": sq, "to": parry, "type": "feed", "actor": "ally",
                "from_quote": "Summon a Reviving Companion",
                "to_quote": "Inflicts Parried on Hit", "why": "Squire parries",
            }],
        )
        r_bare = check_cards([c_squire_parry_bare], pack)[0]
        self.assertFalse(r_bare["ok"])
        self.assertTrue(
            any("Cannot use Skills granted by Equipment" in e for e in r_bare["errors"]),
            r_bare["errors"],
        )

        # Player using Parry alongside Squire -> ALLOWED
        c_player_parry = _make_card(
            sq,
            pieces=[
                {"uid": sq, "used_by": "player"},
                {"uid": sword, "used_by": "player"},
                {"uid": parry, "used_by": "player"},
            ],
            chain=[
                {
                    "from": sq, "to": parry, "type": "feed", "actor": "player",
                    "from_quote": "Summon a Reviving Companion",
                    "to_quote": "Inflicts Parried on Hit", "why": "Player parries for Squire",
                },
                {
                    "from": sword, "to": parry, "type": "grants", "actor": "player",
                    "from_quote": "Grants Skill: Parry",
                    "to_quote": "Inflicts Parried on Hit", "why": "Sword grants player Parry",
                },
            ],
        )
        r_ok = check_cards([c_player_parry], pack)[0]
        self.assertTrue(r_ok["ok"], r_ok["errors"])

    def test_squire_non_melee_skill_and_weapon_restrictions(self):
        sq = "skill:other/Summon Squire"
        spark = "skill:act_int/Spark"
        leap = "skill:act_str/Leap Slam"
        talisman = "unique:talisman/Fury of the King"
        pack = {"seed": sq, "ascendancy": "Knight", "entities": [BY[sq]], "chains": []}

        # Non-melee spell on Squire -> ERROR
        c_spell = _make_card(
            sq,
            pieces=[{"uid": sq, "used_by": "player"}, {"uid": spark, "used_by": "ally"}],
            chain=[{
                "from": sq, "to": spark, "type": "feed", "actor": "ally",
                "from_quote": "will use socketed Skills", "to_quote": "Spell", "why": "Squire casts Spark",
            }],
        )
        r_spell = check_cards([c_spell], pack)[0]
        self.assertFalse(r_spell["ok"])
        self.assertTrue(any("Melee Attacks, Warcries and Marks" in e for e in r_spell["errors"]), r_spell["errors"])

        # Talisman on Squire -> ERROR
        c_tal = _make_card(
            sq,
            pieces=[{"uid": sq, "used_by": "player"}, {"uid": talisman, "used_by": "ally"}],
            chain=[{
                "from": sq, "to": talisman, "type": "transfer", "actor": "ally",
                "from_quote": "Your Squire can be given equipment",
                "to_quote": "Ashbark Talisman", "why": "Give Talisman to Squire",
            }],
        )
        r_tal = check_cards([c_tal], pack)[0]
        self.assertFalse(r_tal["ok"])
        self.assertTrue(any("Non-Talisman Melee Martial Weapons" in e for e in r_tal["errors"]), r_tal["errors"])

        # Real socketed Melee Attack on Squire -> PASSES
        c_melee = _make_card(
            sq,
            pieces=[{"uid": sq, "used_by": "player"}, {"uid": leap, "used_by": "ally"}],
            chain=[{
                "from": sq, "to": leap, "type": "feed", "actor": "ally",
                "from_quote": "will use socketed Skills", "to_quote": "Melee", "why": "Squire uses Leap Slam",
            }],
        )
        r_melee = check_cards([c_melee], pack)[0]
        self.assertTrue(r_melee["ok"], r_melee["errors"])

    def test_two_hand_plus_offhand(self):
        leap = "skill:act_str/Leap Slam"
        maul = "unique:mace/The Hammer of Faith"      # 2H Giant Maul
        shield = "unique:shield/Chernobog's Pillar"   # Off-hand shield
        gb = "keystone/Giant's Blood"                 # Wield 2H Axes/Maces/Swords in one hand
        bow = "unique:bow/Death's Harp"
        quiver = "unique:quiver/Blackgleam"
        pack = {"seed": leap, "ascendancy": "Titan", "entities": [BY[leap]], "chains": []}

        # 1. 2H Maul + Shield on player without Giant's Blood -> ERROR
        c_bad = _make_card(
            leap,
            pieces=[
                {"uid": leap, "used_by": "player"},
                {"uid": maul, "used_by": "player"},
                {"uid": shield, "used_by": "player"},
            ],
            chain=[
                {"from": leap, "to": maul, "type": "scale", "actor": "player", "from_quote": "Melee", "to_quote": "Giant Maul", "why": "Big mace"},
                {"from": leap, "to": shield, "type": "scale", "actor": "player", "from_quote": "Melee", "to_quote": "Chance to Block", "why": "Shield damage"},
            ],
        )
        r_bad = check_cards([c_bad], pack)[0]
        self.assertFalse(r_bad["ok"])
        self.assertTrue(any("two-hand" in e.lower() for e in r_bad["errors"]), r_bad["errors"])

        # 2. 2H Maul + Shield WITH Giant's Blood -> PASSES
        c_gb = _make_card(
            leap,
            pieces=[
                {"uid": leap, "used_by": "player"},
                {"uid": maul, "used_by": "player"},
                {"uid": shield, "used_by": "player"},
                {"uid": gb, "used_by": "player"},
            ],
            chain=[
                {"from": leap, "to": maul, "type": "scale", "actor": "player", "from_quote": "Melee", "to_quote": "Giant Maul", "why": "Big mace"},
                {"from": leap, "to": shield, "type": "scale", "actor": "player", "from_quote": "Melee", "to_quote": "Chance to Block", "why": "Shield"},
                {"from": gb, "to": maul, "type": "fix", "actor": "player", "from_quote": "Two-Handed Axes, Maces and Swords in one hand", "to_quote": "Giant Maul", "why": "Allows 1H"},
            ],
        )
        r_gb = check_cards([c_gb], pack)[0]
        self.assertTrue(r_gb["ok"], r_gb["errors"])

        # 3. Bow + Quiver -> PASSES; Bow + Shield -> ERROR
        la = "skill:act_dex/Lightning Arrow"
        bow_pack = {"seed": la, "ascendancy": "Deadeye", "entities": [BY[la]], "chains": []}
        c_bow_q = _make_card(
            la,
            pieces=[
                {"uid": la, "used_by": "player"},
                {"uid": bow, "used_by": "player"},
                {"uid": quiver, "used_by": "player"},
            ],
            chain=[
                {"from": la, "to": bow, "type": "scale", "actor": "player", "from_quote": "Bow", "to_quote": "Dualstring Bow", "why": "Extra arrows"},
                {"from": la, "to": quiver, "type": "scale", "actor": "player", "from_quote": "Projectile", "to_quote": "Fire Quiver", "why": "Quiver scaling"},
            ],
        )
        self.assertTrue(check_cards([c_bow_q], bow_pack)[0]["ok"])

        c_bow_sh = _make_card(
            la,
            pieces=[
                {"uid": la, "used_by": "player"},
                {"uid": bow, "used_by": "player"},
                {"uid": shield, "used_by": "player"},
            ],
            chain=[
                {"from": la, "to": bow, "type": "scale", "actor": "player", "from_quote": "Bow", "to_quote": "Dualstring Bow", "why": "Bow"},
                {"from": la, "to": shield, "type": "scale", "actor": "player", "from_quote": "Attack", "to_quote": "Chance to Block", "why": "Shield"},
            ],
        )
        r_bsh = check_cards([c_bow_sh], bow_pack)[0]
        self.assertFalse(r_bsh["ok"])
        self.assertTrue(any("two-hand" in e.lower() for e in r_bsh["errors"]), r_bsh["errors"])

    def test_lockout_same_actor_during_skill_vs_separate_skill_or_other_actor(self):
        flicker = "skill:act_int/Flicker Strike"  # "You cannot gain Power Charges while using this Skill"
        siphon = "skill:act_int/Siphoning Strike"  # Separate skill generating Power Charges
        pc_gen = {
            "uid": "notable/TestPcOnCrit",
            "kind": "notable",
            "name": "TestPcOnCrit",
            "text": ["Gain a Power Charge on Critical Hit"],
            "types": [],
            "weapons": [],
            "stats": [],
            "requires": [],
            "excludes": [],
        }
        pack = {
            "seed": flicker,
            "ascendancy": "Invoker",
            "entities": [BY[flicker], BY[siphon], pc_gen],
            "chains": [],
        }

        # 1. Same actor (player) has ONLY Flicker Strike + passive Power Charge generator -> BLOCKED (ERROR)
        c_blocked = _make_card(
            flicker,
            pieces=[
                {"uid": flicker, "used_by": "player"},
                {"uid": pc_gen["uid"], "used_by": "player"},
            ],
            chain=[{
                "from": pc_gen["uid"], "to": flicker, "type": "feed", "actor": "player",
                "from_quote": "Gain a Power Charge on Critical Hit",
                "to_quote": "Power Charge", "why": "Sustain Power Charges during Flicker Strike",
            }],
        )
        r_blk = check_cards([c_blocked], pack)[0]
        self.assertFalse(r_blk["ok"])
        self.assertTrue(
            any("You cannot gain Power Charges while using this Skill" in e for e in r_blk["errors"]),
            r_blk["errors"],
        )

        # 2. Separate generator skill (Siphoning Strike) on player -> ALLOWED (with warning, not error)
        c_sep = _make_card(
            flicker,
            pieces=[
                {"uid": flicker, "used_by": "player"},
                {"uid": siphon, "used_by": "player"},
                {"uid": pc_gen["uid"], "used_by": "player"},
            ],
            chain=[
                {
                    "from": siphon, "to": flicker, "type": "feed", "actor": "player",
                    "from_quote": "Power Charge", "to_quote": "Power Charge",
                    "why": "Siphoning Strike builds Power Charges before Flicker Strike",
                },
                {
                    "from": pc_gen["uid"], "to": siphon, "type": "feed", "actor": "player",
                    "from_quote": "Gain a Power Charge on Critical Hit", "to_quote": "Strike",
                    "why": "Extra charges while using Siphoning Strike",
                },
            ],
        )
        r_sep = check_cards([c_sep], pack)[0]
        self.assertTrue(r_sep["ok"], r_sep["errors"])
        self.assertTrue(any("lockout" in w.lower() for w in r_sep["warnings"]), r_sep["warnings"])

        # 3. Different actor (ally) gains Power Charges -> ALLOWED
        c_ally = _make_card(
            flicker,
            pieces=[
                {"uid": flicker, "used_by": "player"},
                {"uid": pc_gen["uid"], "used_by": "ally"},
            ],
            chain=[{
                "from": pc_gen["uid"], "to": flicker, "type": "feed", "actor": "ally",
                "from_quote": "Gain a Power Charge on Critical Hit",
                "to_quote": "Power Charge", "why": "Ally gains charges independently",
            }],
        )
        r_ally = check_cards([c_ally], pack)[0]
        self.assertTrue(r_ally["ok"], r_ally["errors"])

    def test_hard_usage_conditions(self):
        leap = "skill:act_str/Leap Slam"
        mp = "support:sup_int/Minion Pact I"     # Only takes effect if you have a Minion...
        sq = "skill:other/Summon Squire"         # CreatesMinion / Companion
        hr = "support:sup_dex/Hit and Run"       # Behavioral: moved a certain distance
        pack = {"seed": leap, "ascendancy": "Knight", "entities": [BY[leap]], "chains": []}

        # 1. Minion Pact without any Minion source -> ERROR quoting the condition
        c_unpaid = _make_card(
            leap,
            pieces=[
                {"uid": leap, "used_by": "player"},
                {"uid": mp, "used_by": "player", "on": leap},
            ],
            chain=[{
                "from": leap, "to": mp, "type": "scale", "actor": "player",
                "from_quote": "Hit", "to_quote": "boost the Skill's damage", "why": "Boost damage",
            }],
        )
        r_unpaid = check_cards([c_unpaid], pack)[0]
        self.assertFalse(r_unpaid["ok"])
        self.assertTrue(
            any("Only takes effect if you have a Minion" in e for e in r_unpaid["errors"]),
            r_unpaid["errors"],
        )

        # 2. Minion Pact WITH Summon Squire (CreatesMinion) -> PASSES
        c_paid = _make_card(
            leap,
            pieces=[
                {"uid": leap, "used_by": "player"},
                {"uid": mp, "used_by": "player", "on": leap},
                {"uid": sq, "used_by": "player"},
            ],
            chain=[
                {"from": leap, "to": mp, "type": "scale", "actor": "player", "from_quote": "Hit", "to_quote": "boost the Skill's damage", "why": "Boost"},
                {"from": sq, "to": mp, "type": "feed", "actor": "player", "from_quote": "CreatesMinion", "to_quote": "Only takes effect if you have a Minion", "why": "Squire provides minion life"},
            ],
        )
        r_paid = check_cards([c_paid], pack)[0]
        self.assertTrue(r_paid["ok"], r_paid["errors"])

        # 3. Behavioral condition (Hit and Run) -> WARNING, NOT error
        c_beh = _make_card(
            leap,
            pieces=[
                {"uid": leap, "used_by": "player"},
                {"uid": hr, "used_by": "player", "on": leap},
            ],
            chain=[{
                "from": leap, "to": hr, "type": "scale", "actor": "player",
                "from_quote": "Attack", "to_quote": "massively increased Skill Speed", "why": "Speed",
            }],
        )
        r_beh = check_cards([c_beh], pack)[0]
        self.assertTrue(r_beh["ok"], r_beh["errors"])
        self.assertTrue(
            any("moved a certain distance" in w for w in r_beh["warnings"]),
            r_beh["warnings"],
        )

        # 4. Ancestral Aid (needs Block) and Combo Finisher I (needs Combo)
        strike = "skill:act_str/Mace Strike" if "skill:act_str/Mace Strike" in BY else "skill:other/Mace Strike"
        aa = "support:sup_str/Ancestral Aid"
        shield = "unique:shield/Chernobog's Pillar"
        aa_pack = {"seed": strike, "ascendancy": "Titan", "entities": [BY[strike]], "chains": []}
        c_aa_unpaid = _make_card(
            strike,
            pieces=[{"uid": strike, "used_by": "player"}, {"uid": aa, "used_by": "player", "on": strike}],
            chain=[{"from": strike, "to": aa, "type": "scale", "actor": "player", "from_quote": "Strike", "to_quote": "Ancestrally Boosted", "why": "Boost strike"}],
        )
        r_aa_bad = check_cards([c_aa_unpaid], aa_pack)[0]
        self.assertFalse(r_aa_bad["ok"])
        self.assertTrue(any("Blocked" in e for e in r_aa_bad["errors"]), r_aa_bad["errors"])

        c_aa_paid = _make_card(
            strike,
            pieces=[
                {"uid": strike, "used_by": "player"},
                {"uid": aa, "used_by": "player", "on": strike},
                {"uid": shield, "used_by": "player"},
            ],
            chain=[
                {"from": strike, "to": aa, "type": "scale", "actor": "player", "from_quote": "Strike", "to_quote": "Ancestrally Boosted", "why": "Boost strike"},
                {"from": shield, "to": aa, "type": "feed", "actor": "player", "from_quote": "Chance to Block", "to_quote": "Blocked a certain number of Hits", "why": "Shield enables blocking"},
            ],
        )
        r_aa_ok = check_cards([c_aa_paid], aa_pack)[0]
        self.assertTrue(r_aa_ok["ok"], r_aa_ok["errors"])

    def test_support_lockout_and_support_on_locked_skill(self):
        # Support directly on Flicker Strike that produces power_charge -> blocked even with a second skill
        flicker = "skill:act_int/Flicker Strike"
        siphon = "skill:act_int/Siphoning Strike"
        sup_pc = {
            "uid": "support:sup_int/TestPcSupport",
            "kind": "support:sup_int",
            "name": "TestPcSupport",
            "text": ["Supported Skills gain a Power Charge on Hit"],
            "types": [],
            "weapons": [],
            "stats": [],
            "requires": ["Attack"],
            "excludes": [],
        }
        pack = {"seed": flicker, "ascendancy": "Invoker", "entities": [BY[flicker], BY[siphon], sup_pc], "chains": []}
        c = _make_card(
            flicker,
            pieces=[
                {"uid": flicker, "used_by": "player"},
                {"uid": siphon, "used_by": "player"},
                {"uid": sup_pc["uid"], "used_by": "player", "on": flicker},
            ],
            chain=[
                {"from": siphon, "to": flicker, "type": "feed", "actor": "player", "from_quote": "Power Charge", "to_quote": "Power Charge", "why": "Starter charge"},
                {"from": sup_pc["uid"], "to": flicker, "type": "feed", "actor": "player", "from_quote": "gain a Power Charge on Hit", "to_quote": "Power Charge", "why": "Try gaining mid-Flicker"},
            ],
        )
        res = check_cards([c], pack)[0]
        self.assertFalse(res["ok"])
        self.assertTrue(
            any("You cannot gain Power Charges while using this Skill" in e for e in res["errors"]),
            res["errors"],
        )

        # Charge Inhibitor ("Cannot Consume Charges") on a skill that consumes charges -> blocked
        ci = "support:sup_dex/Charge Inhibitor"
        ft = "skill:act_int/Falling Thunder"
        ft_pack = {"seed": ft, "ascendancy": "Invoker", "entities": [BY[ft]], "chains": []}
        c_ci = _make_card(
            ft,
            pieces=[
                {"uid": ft, "used_by": "player"},
                {"uid": ci, "used_by": "player", "on": ft},
            ],
            chain=[{
                "from": ft, "to": ci, "type": "scale", "actor": "player",
                "from_quote": "Power Charge", "to_quote": "Cannot Consume Charges", "why": "Keep charges",
            }],
        )
        res_ci = check_cards([c_ci], ft_pack)[0]
        self.assertFalse(res_ci["ok"])
        self.assertTrue(any("Cannot Consume Charges" in e for e in res_ci["errors"]), res_ci["errors"])

    def test_two_hand_per_wearer_and_support_wearer_mismatch(self):
        sq = "skill:other/Summon Squire"
        maul = "unique:mace/The Hammer of Faith"
        shield = "unique:shield/Chernobog's Pillar"
        leap = "skill:act_str/Leap Slam"
        rage = "support:sup_str/Rage I"
        pack = {"seed": sq, "ascendancy": "Knight", "entities": [BY[sq]], "chains": []}

        # 2H Maul on ally + Shield on player -> different wearers -> ALLOWED
        c_diff_wearers = _make_card(
            sq,
            pieces=[
                {"uid": sq, "used_by": "player"},
                {"uid": maul, "used_by": "ally"},
                {"uid": shield, "used_by": "player"},
            ],
            chain=[
                {"from": sq, "to": maul, "type": "transfer", "actor": "ally", "from_quote": "Your Squire can be given equipment", "to_quote": "Giant Maul", "why": "Squire holds 2H mace"},
                {"from": sq, "to": shield, "type": "scale", "actor": "player", "from_quote": "Summon a Reviving Companion", "to_quote": "Chance to Block", "why": "Player holds shield"},
            ],
        )
        self.assertTrue(check_cards([c_diff_wearers], pack)[0]["ok"])

        # Support with used_by='player' placed on ally skill -> ERROR
        c_wearer_mismatch = _make_card(
            sq,
            pieces=[
                {"uid": sq, "used_by": "player"},
                {"uid": leap, "used_by": "ally"},
                {"uid": rage, "used_by": "player", "on": leap},
            ],
            chain=[
                {"from": sq, "to": leap, "type": "feed", "actor": "ally", "from_quote": "will use socketed Skills", "to_quote": "Melee", "why": "Squire uses Leap Slam"},
                {"from": leap, "to": rage, "type": "feed", "actor": "ally", "from_quote": "Melee", "to_quote": "Supports Melee Attacks", "why": "Mismatched wearer"},
            ],
        )
        r_wm = check_cards([c_wearer_mismatch], pack)[0]
        self.assertFalse(r_wm["ok"])
        self.assertTrue(any("wearer" in e.lower() for e in r_wm["errors"]), r_wm["errors"])

    def test_prompt_and_render_support_on_and_warnings(self):
        leap = "skill:act_str/Leap Slam"
        hr = "support:sup_dex/Hit and Run"
        pack = {"seed": leap, "ascendancy": "Titan", "entities": [BY[leap]], "chains": []}

        prompt = build_prompt(pack, n=3)
        self.assertIn('"on":', prompt)

        c = _make_card(
            leap,
            pieces=[
                {"uid": leap, "used_by": "player"},
                {"uid": hr, "used_by": "player", "on": leap},
            ],
            chain=[{
                "from": leap, "to": hr, "type": "scale", "actor": "player",
                "from_quote": "Attack", "to_quote": "massively increased Skill Speed", "why": "Speed",
            }],
        )
        checked = check_cards([c], pack)
        self.assertTrue(checked[0]["ok"], checked[0]["errors"])
        html = render(pack, checked, allow_unmeasured=True)
        self.assertIn("on Leap Slam", html)
        self.assertIn("Warnings", html)
        self.assertIn("moved a certain distance", html)


if __name__ == "__main__":
    unittest.main()
