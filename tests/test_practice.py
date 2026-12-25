"""Regressions from the four dev practice runs."""
from contextlib import closing, redirect_stdout
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from scout.__main__ import main
from scout.check import check_cards
from scout.database import ROOT
from scout.mcp import Scout
from tests.test_check_v1 import BY, _make_card


class PracticeTests(unittest.TestCase):
    def test_oracle_payoff_and_immunity(self):
        spec = dict(steps=[
            dict(name="prime", actor="player", seconds=[14.7, 9.7, 4.7], assumed=True),
            dict(name="cast", actor="player", seconds=.3, assumed=["seconds"]),
            dict(name="visage", actor="player", seconds=[3.5, 5, 5])],
            payoff=dict(step="visage", seconds=[3.5, 5, 5], dps_on=[91800, 113652, 125100]),
            setup_dps=57400, best_alternative_dps=59200, assumed=["overlap"])
        with closing(Scout()) as scout:
            response = scout.call("cycle", spec)
            self.assertFalse(response["isError"], response)
            row = json.loads(response["content"][0]["text"])
            self.assertEqual(row["assumed"], ["overlap", "steps.prime", "steps.cast.seconds"])
            self.assertFalse(row["warnings"])
            self.assertAlmostEqual(row["uptime"]["pessimistic"], 3.5 / (15 + 3.5))
            self.assertAlmostEqual(row["uptime"]["optimistic"], 5 / (5 + 5))
            # The log's final calculation spends 5s attacking even if only 3.5s connects.
            spec["steps"][-1]["seconds"] = 5
            spec["resources"] = {"enemy:immunity": {"duration": 10, "cap": 1},
                                 "other": {"duration": 1}}
            row = scout.cycle(**spec)
            self.assertEqual(row["uptime"], dict(pessimistic=3.5/20, likely=5/15, optimistic=5/10))
            self.assertAlmostEqual(row["damage"]["likely"], (2*57400 + 113652) / 3)
            self.assertEqual(len(row["warnings"]), 2)
            self.assertTrue(all("immunity" in msg for msg in row["warnings"]))
            self.assertEqual(row["verdict"], "WORTH_TESTING")

    def test_duplicate_gems_need_evidence(self):
        uid = "skill:act_int/Spark"
        card = _make_card(uid, [dict(uid=uid, used_by="player")] * 2, [])
        def check(**fields):
            return check_cards([card], dict(seed=uid, ascendancy="Oracle",
                                             entities=[dict(BY[uid], **fields)]))[0]

        row = check(text=["Limit 1 active Storm"], types=["Limit"])
        self.assertTrue(row["ok"], row)
        self.assertIn("Second copy", row["warnings"][0])
        for row in [check(text=["You can only socket one copy of this Skill Gem."]),
                    check(max_copies=1), check(stats=["max_skill_gem_copies=1"])]:
            self.assertFalse(row["ok"])
            self.assertIn("Second copy", row["errors"][0])
        card["pieces"][1] = dict(uid=uid, used_by="ally")
        self.assertNotIn("Second copy", str(check(max_copies=1)))

    def test_batch_keeps_order_and_isolates_errors(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "batch.json"
            path.write_text(json.dumps([dict(tool="get", arguments=dict(name="Sturdy Ally")),
                                        dict(tool="inspect", arguments=dict(build="a")),
                                        dict(tool="get", args=dict(name="notable/Sturdy Ally"))]))
            with redirect_stdout(io.StringIO()) as out, patch("scout.__main__.Scout", wraps=Scout) as factory:
                self.assertEqual(main(["batch", "--no-ladder", str(path)]), 1)
            factory.assert_called_once()
            first, error, last = json.loads(out.getvalue())
            self.assertEqual(first["name"], "Sturdy Ally")
            self.assertEqual(last, first)
            self.assertIn("--no-ladder", error["error"])

    def test_disk_options_cache_and_invalidation(self):
        with tempfile.TemporaryDirectory() as tmp, patch("scout.power.ROOT", Path(tmp)), \
                patch("scout.power.runtime") as runtime:
            config = Path(tmp) / "src/Modules/ConfigOptions.lua"
            config.parent.mkdir(parents=True)
            config.touch()
            runner = runtime.return_value
            runner.directory = Path(tmp)
            runner.run.return_value = [dict(name="useFrenzyCharges", label="Use Frenzy Charges?", type="check")]
            for _ in range(2):
                with closing(Scout()) as s:
                    self.assertEqual(s.toggles("frenzy")["toggles"], runner.run.return_value)
            runner.run.assert_called_once_with(options=True)
            config.write_text("-- new settings")
            with closing(Scout()) as s:
                s.toggles("frenzy")
            self.assertEqual(runner.run.call_count, 2)

    def test_entry_points_leave_clean_checkout(self):
        env = os.environ.copy()
        for key in ("PYTHONDONTWRITEBYTECODE", "PYTHONPYCACHEPREFIX", "PYTHONPATH"):
            env.pop(key, None)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for package in ("scout", "tools"):
                shutil.copytree(ROOT / package, root / package, ignore=shutil.ignore_patterns("__pycache__"))
            original = set(root.rglob("*"))
            for argv in (["scout", "ask", "--help"], ["scout.mcp", "--no-ladder"]):
                subprocess.run([sys.executable, "-m", *argv], env=env, cwd=root,
                               capture_output=True, input="", text=True, check=True)
                self.assertEqual(set(root.rglob("*")), original)


@unittest.skipUnless(os.getenv("POB_DIR") and os.getenv("SCOUT_BUILDS") and
                     (os.getenv("POB_LUAJIT") or os.getenv("POB_RUNTIME") == "podman"),
                     "requires the local PoB runtime and practice builds")
class PracticeSnapshotTests(unittest.TestCase):
    def setUp(self):
        self.scout = Scout()
        self.addCleanup(self.scout.close)

    def test_level_quality_cost_and_sets(self):
        uid = "skill:act_int/Spectre: {0} "
        self.assertEqual(self.scout.get(uid)["uid"], uid)
        spark = self.scout.get("skill:act_int/Spark")
        gem = spark["gem"]
        self.assertEqual((gem["level"], gem["cost"]["Mana"], gem["requirements"]["Int"]), (20, 56, 157))
        self.assertEqual([x["use_seconds"] for x in gem["stat_sets"]], [.7, .5])
        self.assertEqual([x["quality_0"]["stats"]["base_number_of_projectiles"] for x in gem["stat_sets"]], [9, 16])
        totem = self.scout.get("Spell Totem")["gem"]["stat_sets"][0]
        self.assertEqual([totem[q]["duration_seconds"] for q in ("quality_0", "quality_20")], [8, 12])
        moment = self.scout.get("Moment of Vulnerability")
        self.assertEqual(moment["gem"]["cooldown_seconds"], 1)
        self.assertTrue(any("10 second" in line["text"] for line in moment["lines"]))
        self.assertEqual(self.scout.get("Snap")["gem"]["cooldown_seconds"], 0)
        extraction = self.scout.get("Soul Extraction")
        self.assertIn("ManaPerSecond", extraction["gem"]["cost"])
        raw = extraction["gem"]["stat_sets"][0]["quality_0"]["stats"]
        decay = raw["base_chaos_damage_to_deal_per_minute_if_target_has_decay"]
        self.assertTrue(any(f"+{decay // 6 / 10}" in line["text"] for line in extraction["lines"]))

    def test_weapon_set_and_inactive_swap(self):
        build = "0ce025d8c18a"
        info = self.scout.inspect(build)
        self.assertEqual(info["active_weapon_set"], 2)
        slots = {i["slot"]: i for i in info["items"]}
        self.assertFalse(slots["Weapon 2"]["active"])
        self.assertEqual(slots["Weapon 2 Swap"]["armour"], 2036)
        self.assertEqual(info["resistances"]["chaos"], 60)
        self.assertEqual(info["unreserved_spirit"], 5)
        self.assertEqual(info["attributes"]["Str"], 159)
        self.assertIn("power", info["charges_max"])
        self.assertTrue(any(g["weapon_set"] == 2 and "Rageforged II" in g["supports"] for g in info["skills"]))
        self.assertTrue(any(n.get("ascendancy") == "Warbringer" for n in info["notables"]))
        row = self.scout.measure(build=build, skill="Shield Wall", swaps=[dict(slot="Weapon 2", add="Svalinn")])
        self.assertTrue(any("inactive" in w for w in row["warnings"]))

    def test_shield_wall_damage_and_impale(self):
        build = "dbe9853aa05d"
        self.assertEqual(self.scout.inspect(build)["flasks"][0]["charges_max"], 127)
        row = self.scout.measure(build=build, skill="Shield Wall", swaps=[
            dict(remove="Shield Wall", add="Shield Wall",
                 supports=["Bleed III", "Deep Cuts II", "Open Wound II", "Heavy Swing", "Heft"])])
        damage = row["after"]["damage"]
        self.assertAlmostEqual(damage["bleed_dps"], 61961, delta=1)
        self.assertAlmostEqual(damage["average_hit"] * damage["hits_per_second"], damage["hit_dps"])
        self.assertGreater(damage["crit_percent"], 0)
        self.assertAlmostEqual(sum(damage[k + "_dps"] for k in ("hit", "bleed", "ignite", "poison", "other_dot")),
                               row["after"]["dps"])
        impale = self.scout.measure(build=build, skill="Shield Wall", swaps=[
            dict(remove="Rapid Attacks II", add="support:sup_dex/Impale")])
        self.assertIn("Impale", str(impale["after"]["not_modelled"]))

    def test_ascendancy_and_keystone_paths(self):
        def measure(**swap):
            return self.scout.measure(build="88f5043c2366", skill="Spark", swaps=[swap])
        row = measure(remove="asc:Oracle/Entwined Realities", add="asc:Oracle/Converging Paths")
        self.assertTrue(row["legal"])
        self.assertEqual(row["ascendancy_points"]["allocated"], 8)
        self.assertIn("Immobilisation Buildup", row["added_passives"])
        self.assertIn("Lightning Quick", row["refunded_passives"])
        self.assertIn("Touch the Arcane", row["refunded_passives"])
        self.assertEqual(row["passive_points"]["granted_change"], -1)
        self.assertFalse(measure(add="asc:Oracle/Converging Paths")["legal"])
        with self.assertRaisesRegex(ValueError, "disconnect"):
            measure(remove="asc:Oracle/The Lesser Harm")
        with self.assertRaisesRegex(ValueError, "different ascendancy"):
            measure(add="asc:Warbringer/Turtle Charm")
        stone = measure(add="keystone/Resonance")
        self.assertTrue(stone["legal"])
        self.assertEqual(stone["points_needed"], 6)
        self.assertEqual(stone["before"], row["before"])
        cold = self.scout.measure(build="88f5043c2366", skill="Spark", stat_set="Cold-Infused")
        self.assertEqual(cold["after"]["stat_set"], "Cold-Infused")

    def test_socketed_meta_skill(self):
        build = "8597aa38e795"
        for swap in [dict(remove="Bonestorm", add="skill:act_int/Spark"),
                     dict(add="Spell Totem", supports=["skill:act_int/Spark"])]:
            row = self.scout.measure(build=build, skill="Spark", swaps=[swap])
            self.assertTrue(row["legal"], row)
            self.assertEqual(row["before"]["skill"], "Bonestorm")
            self.assertEqual(row["after"]["delivery"], "totem")
        bad = self.scout.measure(build=build, skill="Frost Wall",
                                 swaps=[dict(add="Spell Totem", supports=["Frost Wall"])])
        self.assertFalse(bad["legal"])
        self.assertIsNone(bad["after"]["dps"])
