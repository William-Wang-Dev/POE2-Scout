"""Weapon retrieval, real PoB interventions and evidence round trips."""
from contextlib import closing
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from scout import evidence
from scout.check import check_cards
from scout.mcp import Scout
from scout.power import cached_catalog
from scout.render import render
from scout.weapons import compatible, standard, TYPES, CASTERS
from tests.test_check_v1 import BY, _make_card


SUNDER = "skill:act_str/Sunder"
HEFT = "support:sup_str/Heft"
PACK = dict(seed=SUNDER, ascendancy="Knight", weapon="Two Hand Mace", entities=[BY[SUNDER], BY[HEFT]])


def card():
    return _make_card(SUNDER, [dict(uid=SUNDER, used_by="player"), dict(uid=HEFT, used_by="player", on=SUNDER)],
                      [{"from": SUNDER, "to": HEFT, "type": "scale", "actor": "player",
                        "from_quote": "Slam the ground", "to_quote": "maximum Physical damage",
                        "why": "Raise the upper end of the hit."}])


def rare(name, slot="Weapon 1"):
    return dict(slot=slot, rare=dict(type=name))


def link(scout, key):
    return scout.cycle(measure_id=key, steps=[dict(name="slam", actor="player", seconds=1)],
                       payoff=dict(step="slam", seconds=1), setup_dps=0, best_alternative_dps=1)


class WeaponTests(unittest.TestCase):
    def test_filter(self):
        for name, accepted in [("Sunder", False), ("Heft", True), ("Rapid Assault", True),
                               ("Spectral Volley", True), ("Alignment I", False), ("Fresh Clip", False)]:
            with closing(Scout(no_ladder=True)) as scout:
                self.assertEqual(compatible(scout.lookup(name), "Spear"), accepted, name)
        with closing(Scout(no_ladder=True)) as scout:
            self.assertFalse(compatible(scout.lookup("Spectral Volley"), "Flail"))
            self.assertFalse(compatible(scout.lookup("Shield Charge"), "Two Hand Mace"))
            with self.assertRaisesRegex(ValueError, "incompatible"):
                scout.pack("Sunder", "Knight", weapon="Spear")
            result = scout.pack("Guillotine", "Knight", weapon="spear")
            self.assertEqual(result["weapon"], "Spear")
            self.assertTrue(all(compatible(e, "Spear") for e in result["entities"]))
            self.assertTrue(any(e["kind"].startswith("skill:") and not e.get("weapons")
                                for e in result["entities"]))

    def test_unmeasured(self):
        c = dict(card(), evidence={"measure": "../test", "cycle": "measured"}, measured=True)
        results = check_cards([c], PACK)
        self.assertTrue(results[0]["ok"], results)
        self.assertEqual(results[0]["measurement"], "UNMEASURED")
        results[0]["measured"] = True
        with self.assertRaisesRegex(ValueError, "UNMEASURED"):
            render(PACK, results)
        self.assertIn("UNMEASURED", render(PACK, results, allow_unmeasured=True))

    def test_evidence_matching_and_integrity(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(evidence, "OUT", Path(tmp)), closing(Scout()) as scout:
            row = dict(legal=True, after=dict(dps=10, weapon_type="Two Hand Mace", target_id="s"))
            by = dict(skill={"s": SUNDER, "h": HEFT}, node={}, unique={})
            recorded = dict(nodes=[], uniques=[], links=[["s", "h"]])
            key = evidence.measurement(row, by, "Knight", recorded, {})
            other = evidence.measurement(row, by, "Knight", dict(recorded, links=[["s"]]), {})
            c = card()
            c["evidence"] = dict(measure=key, cycle=link(scout, key)["evidence_id"])
            self.assertTrue(check_cards([c], PACK)[0]["measured"])
            self.assertFalse(evidence.verified(c, dict(PACK, ascendancy="Master at Arms")))
            self.assertFalse(evidence.verified(c, dict(PACK, weapon="Spear")))
            self.assertFalse(evidence.verified(c, dict(PACK, seed="other")))
            self.assertFalse(evidence.verified(dict(c, evidence=dict(measure=other, cycle=c["evidence"]["cycle"])), PACK))
            self.assertFalse(evidence.verified(dict(c, evidence=dict(measure=other, cycle=link(scout, other)["evidence_id"])), PACK))
            (Path(tmp) / (key+".json")).write_text("{}")
            self.assertFalse(check_cards([c], PACK)[0]["measured"])
            with self.assertRaisesRegex(ValueError, "Changed"):
                link(scout, key)


@unittest.skipUnless(os.getenv("POB_DIR") and os.getenv("SCOUT_BUILDS") and
                     (os.getenv("POB_LUAJIT") or os.getenv("POB_RUNTIME") == "podman"), "local PoB snapshot")
class DuelistTests(unittest.TestCase):
    knight = "24dd25543c27"
    master = "a5517fa4ffa3"

    @classmethod
    def setUpClass(cls):
        cls.scout = Scout()
        cls.addClassCleanup(cls.scout.close)

    def test_catalog_and_sample(self):
        catalog = cached_catalog("weapons")
        for t in set(TYPES) - CASTERS:
            base = standard(catalog, t)
            self.assertEqual(5, len(base["mods"]), t)
            self.assertEqual(base, standard(catalog, base["base"]))
            self.assertIn("Item Level: 80", base["raw"])
        overview = self.scout.weapons("Master at Arms")
        rows = {r["type"]: r for r in overview["weapons"]}
        self.assertEqual(list(rows), TYPES)
        self.assertIn("capped", overview["caveat"])
        self.assertEqual(overview["class_start"]["name"], "Duelist")
        self.assertGreater(rows["Flail"]["above_start"]["int"], 0)
        self.assertGreater(rows["Spear"]["active_skills"], rows["Flail"]["active_skills"])
        self.assertIn("Manifold Master", str(rows["Spear"]["ascendancy_nodes"]))
        self.assertIn("Ripping Blade", str(rows["Two Hand Sword"]["notables"]))
        if self.scout.database[1]:
            self.assertGreater(rows["Two Hand Sword"]["sampled_builds"], 0)
            self.assertLessEqual(rows["Two Hand Sword"]["sampled_builds"], overview["sampled"])
        with closing(Scout(no_ladder=True)) as scout:
            self.assertIsNone(scout.weapons("Knight")["holdings"])

    def test_normalization_and_legality(self):
        def measure(*swaps, **kwargs):
            return self.scout.measure(build=self.knight, skill="Eviscerate", swaps=swaps, **kwargs)
        for name in ("One Hand Sword", "Machete", "current"):
            row = measure(rare(name), normalize=["Weapon 1"])
            self.assertTrue(row["legal"])
            self.assertEqual(row["before"], row["after"])
            self.assertFalse(row["unparsed"])
        self.assertFalse(measure(rare("Spear", "Weapon 2"))["legal"])
        lone = [rare("One Hand Sword"), dict(slot="Weapon 2", clear=True),
                dict(remove="Eviscerate", add="Cyclone", supports=[])]
        self.assertFalse(self.scout.measure(build=self.knight, skill="Cyclone", swaps=lone)["legal"])
        self.assertFalse(measure(rare("Two Hand Mace"), dict(slot="Weapon 2", clear=True))["legal"])
        self.assertFalse(measure(rare("Two Hand Sword"), dict(slot="Weapon 2", add="Svalinn"))["legal"])
        self.assertTrue(measure(rare("One Hand Sword"), dict(slot="Weapon 2", add="Svalinn"))["legal"])
        with self.assertRaises(ValueError):
            measure(rare("Spear", "Belt"))
        with self.assertRaises(ValueError):
            measure(rare("unknown"))
        self.assertFalse(measure(rare("One Hand Sword", "Weapon 1 Set 3"))["legal"])

    def test_third_set_and_giants_blood(self):
        pair = [rare("Two Hand Sword"), rare("Two Hand Sword", "Weapon 2")]
        row = self.scout.measure(build=self.master, skill="Eviscerate", swaps=pair)
        self.assertTrue(row["legal"])
        row = self.scout.measure(build=self.master, skill="Eviscerate", swaps=pair + [dict(remove="Giant's Blood")])
        self.assertFalse(row["legal"])
        for i, suffix in [(2, " Swap"), (3, " Set 3")]:
            swaps = [rare("Two Hand Mace", "Weapon 1"+suffix), dict(slot="Weapon 2"+suffix, clear=True),
                     dict(remove="Eviscerate", add="Sunder", supports=[], weapon_set=i)]
            row = self.scout.measure(build=self.master, skill="Sunder", swaps=swaps)
            self.assertTrue(row["legal"], row["after"])
            self.assertEqual(i, row["after"]["weapon_set"])
            self.assertEqual("Two Hand Mace", row["after"]["weapon_type"])

    def test_comparisons_on_both_duelists(self):
        for build in (self.master, "63d45313f56a"):
            info = self.scout.inspect(build)
            if build == self.master:
                self.assertIn("Sword Damage", str(info["weapon_passives"]))
            for weapon, skill in (("current", "Cyclone"), ("Two Hand Mace", "Sunder"),
                                  ("Flail", "Guillotine"), ("Spear", "Rapid Assault")):
                with self.subTest(build=build, weapon=weapon):
                    swaps = [rare(weapon), dict(slot="Weapon 2", clear=True), dict(remove="Giant's Blood"),
                             dict(remove="Eviscerate", add=skill, level=19, supports=["Heft"], weapon_set=1)]
                    row = self.scout.measure(build=build, skill=skill, swaps=swaps)
                    self.assertTrue(row["legal"], row["after"])
                    self.assertFalse(any(row["unmet"].values()))
                    self.assertEqual(row["after"]["skill"], skill)
                    self.assertEqual(row["after"]["weapon_type"], "Two Hand Sword" if weapon == "current" else weapon)
                    self.assertIn("evidence_id", row)

    def test_swapped_fill_and_evidence(self):
        args = dict(build="63d45313f56a", skill="Sunder")
        swaps = [rare("Two Hand Mace"), dict(slot="Weapon 2", clear=True), dict(remove="Giant's Blood"),
                 dict(remove="Eviscerate", add="Sunder", level=19, supports=["Heft"])]
        row = self.scout.fill(**args, swaps=swaps, what="supports", locked=[HEFT], budget=40)
        self.assertEqual(len(row["supports"]), 5)
        self.assertIn(HEFT, row["supports"])
        result = self.scout.measure(**args, swaps=row["swaps"])
        self.assertTrue(result["legal"])
        self.assertEqual(result["after"]["skill"], "Sunder")
        self.assertEqual(result["after"]["dps"], row["after"]["dps"])
        key = result["evidence_id"]
        idea = dict(card(), evidence=dict(measure=key, cycle=link(self.scout, key)["evidence_id"]))
        checked = check_cards([idea], PACK)
        self.assertTrue(checked[0]["measured"])
        self.assertIn(">MEASURED<", render(PACK, checked))
        self.assertFalse(evidence.verified(
            dict(idea, pieces=idea["pieces"] + [dict(uid="keystone/Giant's Blood", used_by="player")]), PACK))
