import json
import os
from pathlib import Path
import shutil
import sqlite3
import sys
import tempfile
import unittest
from contextlib import closing, contextmanager
from types import SimpleNamespace
from unittest.mock import patch

from scout.database import reference_builds
from scout.mcp import Scout
from scout.power import LABEL, conditions, passive_path, report, runtime, xml_path
from tools.search.loop3 import removal


class PowerTests(unittest.TestCase):
    def setUp(self):
        self.scout = Scout()
        self.addCleanup(self.scout.close)

    def test_build_index(self):
        with closing(sqlite3.connect(":memory:")) as db, patch.dict(os.environ, SCOUT_BUILDS=""):
            db.execute("create table build(id, ascendancy, level, main_skill, dps, ehp, snapshot)")
            db.executemany("insert into build values(?,?,?,?,?,?,?)", [
                ("a", "Knight", 91, "Eviscerate", 10, 20, "day-1"),
                ("b", "Knight", 99, "Engage", 15, 21, "day-1")])
            self.assertEqual(reference_builds(db, "knight", "EVISCERATE")[0]["ehp"], 20)
            self.assertEqual([r["id"] for r in reference_builds(db, limit=1)], ["b"])
            self.assertFalse(reference_builds(db, skill="%' OR 1"))

    def test_no_ladder_blocks_build_access(self):
        for tool, args in [("builds", {}), ("measure", {"build": "x"}),
                           ("fill", {"build": "x", "what": "supports"})]:
            result = Scout(no_ladder=True).call(tool, args)
            self.assertTrue(result["isError"])
            self.assertIn("--no-ladder", result["content"][0]["text"])
            self.assertIn(LABEL, result["content"][0]["text"])

    def test_missing_runtime_and_bad_ids(self):
        with patch.dict(os.environ, {}, clear=True):
            with self.assertRaisesRegex(ValueError, "POB_DIR"):
                runtime()
            with self.assertRaisesRegex(ValueError, "SCOUT_BUILDS"):
                self.scout.measure(build="x")
            with tempfile.TemporaryDirectory() as tmp:
                directory = Path(tmp)
                (directory / "src").mkdir()
                (directory / "src/HeadlessWrapper.lua").touch()
                os.environ["POB_DIR"] = tmp
                with self.assertRaisesRegex(ValueError, "POB_LUAJIT"):
                    runtime()
                with self.assertRaisesRegex(ValueError, "ID"):
                    xml_path(directory, "../outside")
                (directory / "link.xml").symlink_to(__file__)
                with self.assertRaises(ValueError):
                    xml_path(directory, "link")

    def test_toggle_lookup_and_validation(self):
        opts = [dict(name="useFrenzyCharges", label="Use Frenzy Charges?", type="check"),
                dict(name="overrideFrenzyCharges", label="Frenzy Charges", type="count")]
        self.scout.power.options = opts
        self.assertEqual(self.scout.toggles("charges Frenzy")["toggles"], opts)
        self.assertEqual(conditions(opts, ["useFrenzyCharges", "overrideFrenzyCharges=2"]),
                         dict(useFrenzyCharges=True, overrideFrenzyCharges=2))
        for bad in [["customMods"], ["useFrenzyCharges=3"], ["overrideFrenzyCharges=nan"],
                    ["overrideFrenzyCharges=1.5"], ["useFrenzyCharges"] * 2]:
            with self.assertRaises(ValueError):
                conditions(opts, bad)

    def test_refund_and_travel_locks(self):
        kinds = ["ClassStart", "Normal", "Normal", "Normal", "Notable", "Notable"]
        nodes = {i: dict(kind=kind, edit=i > 0, mode=0,
                         links=[j for j in (i-1, i+1) if 0 <= j < len(kinds)])
                 for i, kind in enumerate(kinds)}
        tree = nodes, frozenset(range(5)), [0]
        self.assertEqual(removal(*tree), {1, 2, 3, 4})
        self.assertFalse(removal(*tree, locked={4}))
        self.assertFalse(removal(*tree, locked={2}))
        self.assertEqual(passive_path((nodes, {0}, [0]), [], [5]), ([], [1, 2, 3, 4, 5]))
        self.assertEqual(passive_path(tree, [4], []), ([1, 2, 3, 4], []))

    def test_missing_grants_and_catches(self):
        row = report(dict(dps=42), dict(missing_grants=["Fire"], legal=False),
                     [dict(text=["Cannot gain charges"])])
        self.assertIsNone(row["dps_range"])
        self.assertIn("Fire", row["warnings"][0])
        self.assertEqual(row["catches"], ["Cannot gain charges"])

    def test_cycle_is_lazy(self):
        args = dict(steps=[], resources={}, payoff={}, setup_dps=1, best_alternative_dps=2, ranges={})
        with patch.dict(sys.modules, {"scout.cycle": None}):
            result = self.scout.call("cycle", args)
            self.assertTrue(result["isError"])
            self.assertIn("scout/cycle.py", result["content"][0]["text"])
        with patch.dict(sys.modules, {"scout.cycle": SimpleNamespace(cycle=lambda spec: spec)}):
            result = self.scout.call("cycle", args)
            self.assertFalse(result["isError"])
            self.assertEqual(json.loads(result["content"][0]["text"]), dict(args, label=LABEL))

    @unittest.skipUnless((Path(__file__).resolve().parents[1] / "data/entities.json").is_file(),
                         "Run python3 setup_scout.py first")
    def test_persistent_session_and_corruption(self):
        started, closed = [], []
        corrupt = False

        @contextmanager
        def fake(runtime, xml, build, *args):
            started.append(build)

            def channel(**op):
                return {"dps": 11 if corrupt else 10}

            try:
                yield dict(base=dict(dps=10), options=[]), channel
            finally:
                closed.append(build)

        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, SCOUT_BUILDS=tmp), \
                patch("scout.power.worker", fake), patch("scout.power.runtime"):
            for name in ("a", "b", "a"):
                (Path(tmp) / (name + ".xml")).write_text("<Root/>")
                with self.scout.power.session(name):
                    pass
            self.assertEqual(started, ["a", "b"])
            self.assertFalse(closed)
            corrupt = True
            with self.assertRaisesRegex(RuntimeError, "baseline changed"):
                with self.scout.power.session("a"):
                    pass
            self.assertEqual(closed, ["a"])
            self.scout.close()
            self.assertEqual(closed, ["a", "b"])


@unittest.skipUnless(os.getenv("POB_DIR") and os.getenv("SCOUT_BUILDS") and
                     (os.getenv("POB_LUAJIT") or os.getenv("POB_RUNTIME") == "podman"),
                     "requires the local PoB runtime and SCOUT_BUILDS")
class SnapshotTests(unittest.TestCase):
    build = "24dd25543c27"

    @classmethod
    def setUpClass(cls):
        cls.scout = Scout()
        cls.addClassCleanup(cls.scout.close)

    def measure(self, skill="Eviscerate", **args):
        return self.scout.measure(build=self.build, skill=skill, **args)

    def test_measure_reports_unused_parry_with_implicit_weapon_set(self):
        args = dict(build="8a0c237b6719", skill="Cyclone")
        base = self.scout.measure(**args)
        toggled = self.scout.measure(**args, toggles=["parryActive"])
        self.assertEqual(toggled["no_effect"], ["parryActive"])
        for field in ("dps", "speed"):
            self.assertEqual(base["after"][field], toggled["after"][field])
        self.assertEqual(base["after"]["damage"]["mana_cost"], toggled["after"]["damage"]["mana_cost"])
        self.assertNotIn("action", toggled["after"])

    def test_plan_prices_quoted_ally_parry_using_pob(self):
        quote = dict(uid="skill:other/Parry#3", quote="Inflicts Parried on Hit")
        attack = dict(name="Spin", actor="player", skill="Cyclone", weapon_set=2,
                      states=[dict(stock="Parried", toggle="parryActive", through=True)],
                      quotes={"parryActive": quote})
        supplier = dict(name="Ally Parry", actor="other", seconds=1, gains={"Parried": 1},
                        quotes={"Parried": quote})
        spec = dict(build="8a0c237b6719", start_set=2, fight_seconds=[3],
                    stocks=[dict(name="Parried", cap=1, expires=2)])
        base = self.scout.plan(**spec, actions=[attack])
        self.assertEqual(base["no_effect"], ["parryActive"])
        supplied = self.scout.plan(**spec, actions=[attack, supplier])
        self.assertEqual(supplied["no_effect"], [])
        self.assertGreater(supplied["dps_U_J"]["baseline"]["likely"]["3.0"][1],
                           base["dps_U_J"]["baseline"]["likely"]["3.0"][1])
        supplier["quotes"]["Parried"] = dict(uid="skill:act_str/Engage", quote="Cannot apply Parried")
        denied = self.scout.plan(**spec, actions=[attack, supplier])
        self.assertEqual(denied["no_effect"], ["parryActive"])
        self.assertEqual(denied["dps_U_J"], base["dps_U_J"])
        supplier["quotes"] = {}
        with self.assertRaisesRegex(ValueError, "quote"):
            self.scout.plan(**spec, actions=[attack, supplier])
        self.assertEqual(self.scout.plan(**spec, actions=[attack]), base)

    def test_personal_characters_without_ladder_access(self):
        build = "8a0c237b6719"
        with tempfile.TemporaryDirectory() as tmp:
            shutil.copyfile(Path(os.environ["SCOUT_BUILDS"]) / (build + ".xml"), Path(tmp) / (build + ".xml"))
            with patch.dict(os.environ, SCOUT_CHARACTERS=tmp), closing(Scout(no_ladder=True)) as scout, \
                    patch("scout.power.race.usage", side_effect=AssertionError("Ladder prior consulted")):
                self.assertEqual(scout.inspect(build)["build"], build)
                self.assertTrue(scout.measure(build=build, skill="Cyclone")["legal"])
                self.assertLessEqual(scout.fill(build=build, what="supports", budget=5)["evaluations"], 5)
                plan = scout.plan(build=build, start_set=2, fight_seconds=[2],
                                  actions=[dict(name="Spin", actor="player", skill="Cyclone", weapon_set=2)])
                self.assertGreater(plan["dps_U_J"]["baseline"]["likely"]["2.0"][1], 0)
                for tool, args in [("builds", {}), ("usage", {"name": "Cyclone"}),
                                   ("sql", {"query": "SELECT * FROM build"}),
                                   ("sql", {"query": "SELECT * FROM build_piece"})]:
                    self.assertTrue(scout.call(tool, args)["isError"], tool)
                self.assertEqual(scout.power.records, [])

    def test_named_target_and_toggles(self):
        strict = self.measure()
        self.assertAlmostEqual(strict["after"]["dps"], 197627.68, delta=1)
        self.assertEqual(strict["unmet"]["Spirit"], 72)
        charged = self.measure(toggles=["useFrenzyCharges"])
        self.assertAlmostEqual(charged["after"]["dps"], 1260610.27, delta=1)
        stacked = self.measure(toggles=["useFrenzyCharges", "overrideFrenzyCharges=1",
                                        "conditionEnemyShocked", "scavengedPlatingStacks=4"])
        self.assertGreater(stacked["toggle_effects"][2]["delta"]["dps"], 0)
        self.assertGreater(stacked["toggle_effects"][3]["delta"]["ehp"], 0)
        for key in ("dps", "speed", "ehp", "ele_hit", "phys_hit"):
            self.assertAlmostEqual(stacked["after"][key]-strict["after"][key],
                                   sum(e["delta"][key] for e in stacked["toggle_effects"]))
        session = self.scout.power.sessions[self.build]
        with self.assertRaisesRegex(ValueError, "Unknown condition"):
            self.measure(toggles=["customMods"])
        self.assertEqual(self.measure(), strict)
        self.assertIs(self.scout.power.sessions[self.build], session)

    def test_combined_interventions(self):
        swap = dict(slot="Eviscerate", remove="Heft", add="Rapid Attacks II")
        row = self.measure(swaps=[swap])
        self.assertTrue(row["legal"])
        self.assertAlmostEqual(row["after"]["dps"], 187330.17, delta=1)
        combined = self.measure(swaps=[swap, dict(slot="Belt", add="Headhunter"),
                                       dict(add="notable/Sturdy Ally")])
        self.assertTrue(combined["legal"])
        self.assertGreater(combined["points_needed"], 0)
        self.assertTrue(combined["unparsed"])
        self.assertNotEqual(row["after"]["ehp"], combined["after"]["ehp"])
        self.assertEqual(row, self.measure(swaps=[swap]))
        bad_support = self.measure(swaps=[dict(swap, add="Rapid Casting II")])
        self.assertFalse(bad_support["legal"])
        self.assertIn("Rapid Casting II", bad_support["after"]["reason"])
        bad = self.measure(swaps=[dict(slot="Belt", add="Temporalis")])
        self.assertFalse(bad["legal"])

    def test_skill_with_supports_and_target(self):
        swaps = [dict(remove="Eviscerate", add="Cyclone", supports=["Heft"])]
        row = self.measure(skill="Cyclone", swaps=swaps)
        self.assertEqual(row["before"]["skill"], "Eviscerate")
        self.assertEqual(row["after"]["skill"], "Cyclone")
        other = self.measure(skill="Engage", swaps=swaps)
        self.assertEqual(other["after"]["skill"], "Engage")
        self.assertEqual(self.measure()["after"]["skill"], "Eviscerate")

    def test_grant_warning(self):
        swaps = [dict(slot="Boots", add="Corpsewade")]
        row = self.measure(swaps=swaps)
        self.assertTrue(row["legal"])
        self.assertEqual(row["after"]["missing_grants"], ["Decompose"])
        self.assertTrue(any("Decompose" in message for message in row["warnings"]))
        missing = self.measure(skill="Decompose", swaps=swaps)
        self.assertFalse(missing["legal"])
        self.assertIsNone(missing["after"]["dps"])
        self.assertIn("Decompose", missing["after"]["missing_grants"])
        self.assertNotIn("ehp", missing["after"])

    def test_locks(self):
        locks = ["support:sup_str/Heft", "notable/Backup Plan"]
        row = self.scout.fill(build=self.build, what="supports", locked=locks, budget=30)
        self.assertEqual(row["supports"][-1], locks[0])
        self.assertLessEqual(row["evaluations"], 30)
        self.assertEqual(self.measure(swaps=row["swaps"])["after"]["dps"], row["after"]["dps"])
        row = self.scout.fill(build=self.build, what="passives", locked=locks, budget=25)
        self.assertNotIn(self.scout.get(locks[1])["node"], row["refunded_nodes"])
        self.assertLessEqual(len(row["added_nodes"]), len(row["refunded_nodes"]))
        self.assertLessEqual(row["evaluations"], 25)
