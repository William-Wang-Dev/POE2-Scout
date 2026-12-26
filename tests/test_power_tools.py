import os
from pathlib import Path
import shutil
import sqlite3
import tempfile
import unittest
from types import SimpleNamespace
from contextlib import closing, contextmanager, nullcontext
from unittest.mock import Mock, patch

from scout.database import reference_builds
from scout.mcp import Scout
from scout.power import Power, Swaps, conditions, passive_path, report, runtime, scenario, stat_set_conditions, xml_path
from scout.fill import removal


class StatSetTests(unittest.TestCase):
    def test_requirements_follow_the_effect(self):
        text = [
            "Fire an icy arrow that sprays a cone of ice shards when it hits a target.",
            "Arrows are recalled when you Dodge.",
            "The arrow will explode if the target is Burning.",
            "Consumes a Cold Infusion if possible to deal more damage.",
        ]
        entity = dict(uid="sample", text=text)
        self.assertEqual(stat_set_conditions(entity, "Arrow"), [])
        for label, i in [("Shards", 0), ("Explosion", 2), ("Cold-Infused", 3)]:
            self.assertEqual(stat_set_conditions(entity, label), [dict(uid="sample", quote=text[i])])

    def test_zero_damage_inspect_reuses_worker(self):
        base = dict(skill="Wind Dancer", dps=0)
        tree = dict(nodes={}, allocated=[], roots=[])
        channel = Mock(side_effect=lambda **op: base if op.get("recheck") else tree)

        @contextmanager
        def fake(*args, **kwargs):
            yield dict(base=base, options=[], groups=[], inspect_count=0, inspection={}), channel

        with tempfile.TemporaryDirectory() as work, patch("scout.power.runtime"), \
                patch("scout.power.worker", side_effect=fake) as open_worker:
            (Path(work) / "plain.xml").write_text("<Root/>")
            with closing(Power(SimpleNamespace(no_ladder=True, characters=work, entities=[]))) as power:
                self.assertEqual(power.inspect("plain")["strict_skill"], "Wind Dancer")
                with self.assertRaisesRegex(ValueError, "baseline damage skill"):
                    power.measure("plain")
                with self.assertRaisesRegex(ValueError, "baseline damage skill"):
                    power.fill("plain", "passives")
                self.assertEqual(power.inspect("plain")["strict_skill"], "Wind Dancer")
            open_worker.assert_called_once()

    def test_measure_default_stat_set_keeps_strict_result_and_requirements(self):
        quote = "Can only be used while you have a Frenzy Charge."
        entity = dict(uid="skill:test/Skill", id="sample", name="Skill", kind="skill:test", text=[quote])
        power = Power(SimpleNamespace(entities=[entity], lookup={entity["uid"]: entity}.__getitem__))
        power.options = [dict(name="useFrenzyCharges", type="check")]
        base = dict(skill="Skill", dps=10, stat_set="Arrow", target_id="sample", timed_stage=1)
        info = dict(base=base, groups=[], groupCount=0, inspection=dict(ascendancy_points=0))
        session = SimpleNamespace(info=info, ask=lambda **op: dict(base, dps=20 if op["toggles"] else 10))

        with patch.object(power, "session", side_effect=lambda *args, **kwargs: nullcontext(session)):
            default = power.measure("plain")
            toggled = power.measure("plain", toggles=["useFrenzyCharges"])

        for result in (default, toggled):
            self.assertEqual(result["mode"], "strict")
            self.assertEqual(result["conditions"], [dict(uid=entity["uid"], quote=quote)])
            self.assertNotIn("untoggled_after", result)
            self.assertNotIn("timed_stage", result["strict_after"])
        self.assertEqual(default["after"], default["strict_after"])
        self.assertEqual(toggled["strict_after"]["dps"], 10)
        self.assertEqual(toggled["after"]["dps"], 20)
        self.assertEqual(base["timed_stage"], 1)

    def test_passive_fill_preserves_requested_stat_set(self):
        op = dict(scenario(), skill="TestSkill", stat_set="Explosion")
        session = SimpleNamespace(tree=({}, frozenset(), []), ask=Mock(return_value=dict(dps=10)))
        row = Power(None).passives(session, [], 1, op)
        session.ask.assert_called_once_with(**op)
        self.assertEqual(row["after"]["dps"], 10)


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
        self.assertEqual(self.scout.measure(query="charges Frenzy")["toggles"], opts)
        self.assertEqual(conditions(opts, ["useFrenzyCharges", "overrideFrenzyCharges=2"]),
                         dict(useFrenzyCharges=True, overrideFrenzyCharges=2))
        for bad in [["customMods"], ["useFrenzyCharges=3"], ["overrideFrenzyCharges=nan"],
                    ["overrideFrenzyCharges=1.5"], ["useFrenzyCharges"] * 2]:
            with self.assertRaises(ValueError):
                conditions(opts, bad)

    def test_support_swaps_replay_by_group_and_original_occurrence(self):
        def piece(gem, support=False, index=None):
            return dict(id=gem, name=gem, support=support, index=index)

        skill = piece("Skill")
        session = SimpleNamespace(info=dict(index=2, groupCount=2, groups=[
            dict(index=1, gems=[skill, piece("A", True, 2)]),
            dict(index=2, gems=[skill, piece("A", True, 2), piece("B", True, 3)]),
        ]))
        catalog = {name: dict(id=name, name=name, kind="support:test") for name in "AB"}
        edits = Swaps(session, catalog.__getitem__, "Skill")
        edits.edit(dict(on=2, remove="A", add="B"))
        edits.edit(dict(on=2, remove="B", add="A"))
        op = edits.prepare()
        self.assertEqual(op["index"], 2)
        group, = op["groups"]
        self.assertEqual([gem["name"] for gem in group["gems"]], ["Skill", "B", "A"])

    def test_socket_copy_limit_uses_verbatim_game_text(self):
        entity = dict(uid="skill:test/Skill", id="sample", name="Skill", kind="skill:test",
                      text=["You can only socket one copy of this Skill Gem."])
        gem = dict(id="sample", name="Skill", support=False, index=1)
        info = dict(index=1, groupCount=1, groups=[dict(index=1, gems=[gem])])
        edits = Swaps(SimpleNamespace(info=info), lambda _: entity, None)
        edits.edit(dict(add=entity["uid"]))
        with self.assertRaisesRegex(ValueError, "only socket one copy"):
            edits.prepare()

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

    def test_personal_characters_without_ladder_access(self):
        build = "8a0c237b6719"
        with tempfile.TemporaryDirectory() as tmp:
            shutil.copyfile(Path(os.environ["SCOUT_BUILDS"]) / (build + ".xml"), Path(tmp) / (build + ".xml"))
            with patch.dict(os.environ, SCOUT_CHARACTERS=tmp), closing(Scout(no_ladder=True)) as scout:
                self.assertEqual(scout.inspect(build)["build"], build)
                self.assertTrue(scout.measure(build=build, skill="Cyclone")["legal"])
                self.assertLessEqual(scout.fill(build=build, what="supports", budget=5)["evaluations"], 5)
                self.assertEqual(scout.inspect()["builds"], [])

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
