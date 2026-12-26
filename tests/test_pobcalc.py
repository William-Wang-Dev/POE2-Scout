import json
import os
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import Mock, patch

from tools.pobcalc import Entities, Runtime, ratio, rows


def entity_db(path, entities):
    with sqlite3.connect(path) as db:
        db.execute("CREATE TABLE entity(uid,kind,name,raw)")
        db.executemany("INSERT INTO entity VALUES(?,?,?,?)", [
            (e["uid"], e["kind"], e["name"], json.dumps(e)) for e in entities
        ])
    db.close()
    return Entities(path)


class UnitTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.out = self.root / "output.jsonl"

    def test_uid_mapping(self):
        data = [
            dict(uid="s", kind="skill:a", name="Skill", id="a"),
            dict(uid="g", kind="support:b", name="Gem", id="b"),
            dict(uid="u", kind="unique:c", name="Hat"),
            dict(uid="n", kind="notable", name="Old", node=12),
            dict(uid="a", kind="asc:Test", name="New", node=34),
        ]
        entities = entity_db(self.root / "db", data)
        match = entities.match("""<Root><Tree activeSpec="2"><Spec nodes="12"/>
            <Spec nodes="34"/></Tree><Item>Rarity: UNIQUE
            Hat</Item><Gem skillId="a" nameSpec="Gem"/><Gem nameSpec="Gem" enabled="false"/></Root>""")
        self.assertEqual(match, dict(unique={"Hat": "u"}, node={34: "a"},
                                     skill={"a": "s"}, gem={"Skill": "s"}))
        self.assertEqual(entities.match('<Root><Gem nameSpec="Gem"/></Root>')["gem"], {"Gem": "g"})

    def test_unknown_damage_and_zero_removal(self):
        row, = rows("id", "strict", "rev", {"base": {"life": 4}})
        self.assertIsNone(row["dps"])
        self.assertEqual(row["life"], 4)
        self.assertIn("unresolved", row["error"])
        self.assertIsNone(ratio(3, 0))
        self.assertIsNone(ratio(None, 4))
        self.assertEqual(ratio(0, 4), 0)
        self.assertEqual(ratio(4, 2), 2)

    def test_leak_invalidates_entire_build(self):
        base = dict(dps=10, ehp=12, ele_hit=1, phys_hit=2)
        changes = [dict(base, uid="a"), dict(base, uid="b")]
        result = dict(base=base, recheck=dict(base, ehp=11), changes=changes)
        output = rows("id", "strict", "rev", result, Mock(kinds={"a": "skill", "b": "notable"}))
        for row in output:
            self.assertIn("changed", row["error"])
            self.assertIsNone(row["dps_ratio"])

    def test_podman_is_offline_and_read_only(self):
        cmd = Runtime(self.root, "", "podman").command()
        self.assertEqual(cmd[cmd.index("--network") + 1], "none")
        self.assertIn("--read-only", cmd)
        self.assertTrue(all(cmd[i+1].endswith(":ro") for i, v in enumerate(cmd) if v == "-v"))


BUILDS = os.getenv("SCOUT_BUILDS") or os.getenv("POB_BUILDS")
RUNTIME = os.getenv("POB_RUNTIME", "native")


@unittest.skipUnless(os.getenv("POB_DIR") and (os.getenv("POB_LUAJIT") or RUNTIME == "podman"),
                     "set POB_DIR and POB_LUAJIT for campaign tests")
class CampaignTests(unittest.TestCase):
    def test_inspect_lists_damaging_stat_sets(self):
        from contextlib import closing
        from scout.mcp import Scout

        xml = """<PathOfBuilding2>
            <Build targetVersion="0_1" level="95" className="Ranger" mainSocketGroup="1"/>
            <Tree activeSpec="1"><Spec treeVersion="1_0" classId="2"
                ascendClassId="0" nodes="" masteryEffects=""/></Tree>
            <Items activeItemSet="1"><Item id="1">
Rarity: NORMAL
Shortbow
</Item><ItemSet id="1" weaponSet="1"><Slot name="Weapon 1" itemId="1"/></ItemSet></Items>
            <Skills activeSkillSet="1"><SkillSet id="1">
                <Skill enabled="true" mainActiveSkill="1">
                    <Gem level="1" quality="0" enabled="true" skillId="SnipePlayer" nameSpec="Snipe"
                         gemId="Metadata/Items/Gems/SkillGemSnipe"/>
                </Skill>
                <Skill enabled="true" mainActiveSkill="1">
                    <Gem level="1" quality="0" enabled="true" skillId="WindDancerPlayer" nameSpec="Wind Dancer"
                         gemId="Metadata/Items/Gems/SkillGemWindDancer"/>
                </Skill>
                <Skill enabled="true" mainActiveSkill="1">
                    <Gem level="1" quality="0" enabled="true" skillId="EssenceDrainPlayer"
                         nameSpec="Essence Drain" gemId="Metadata/Items/Gems/SkillGemEssenceDrain"/>
                </Skill>
            </SkillSet></Skills>
        </PathOfBuilding2>"""
        with tempfile.TemporaryDirectory() as work, closing(Scout(no_ladder=True, characters=work)) as scout:
            (Path(work) / "plain.xml").write_text(xml, encoding="utf-8")
            listed = scout.inspect("plain")["candidates"]
            candidates = {c["skill_id"]: c for c in listed}
            self.assertEqual(len(listed), len(candidates))
            self.assertEqual(scout.inspect("plain")["candidates"], listed)
            snipe = candidates["SnipePlayer"]
            parts = {p["stat_set"]: p for p in snipe["stat_sets"]}
            self.assertEqual(list(parts), ["Arrow", "Explosion", "Icy Blast"])
            self.assertEqual(snipe["stat_set"], "Arrow")
            self.assertEqual(snipe["hit_types"], parts["Arrow"]["hit_types"])
            self.assertGreater(parts["Explosion"]["dps"], parts["Arrow"]["dps"])
            self.assertGreater(parts["Icy Blast"]["hit_types"]["cold"], 0)
            self.assertNotIn("conditions", parts["Arrow"])
            self.assertTrue(any("timing" in q["quote"].casefold() for q in parts["Explosion"]["conditions"]))
            self.assertTrue(any("freeze" in q["quote"].casefold() for q in parts["Icy Blast"]["conditions"]))
            wind = candidates["WindDancerPlayer"]
            self.assertEqual(wind["stat_set"], "Buff")
            self.assertEqual(wind["stat_sets"], [])
            drain = next(p for p in candidates["EssenceDrainPlayer"]["stat_sets"]
                         if p["stat_set"] == "Damage over Time")
            self.assertGreater(drain["dps"], 0)
            self.assertFalse(any(drain["hit_types"].values()))
            quotes = [q for p in parts.values() for q in p.get("conditions", [])]
            self.assertEqual(scout.measure(quotes=quotes)["quotes"], quotes)
            measured = scout.measure(build="plain", skill=snipe["skill_id"], stat_set="Explosion")
            self.assertEqual(measured["after"]["dps"], parts["Explosion"]["dps"])
            self.assertEqual(measured["after"]["hit_types"], parts["Explosion"]["hit_types"])
            self.assertEqual(measured["mode"], "strict")
            self.assertEqual(measured["conditions"], parts["Explosion"]["conditions"])
            self.assertEqual(measured["strict_after"], measured["after"])
            default = scout.measure(build="plain", skill=snipe["skill_id"])
            self.assertEqual(default["after"]["stat_set"], "Arrow")
            stronger = default["stronger_stat_set"]
            self.assertEqual(stronger["dps"], parts[stronger["stat_set"]]["dps"])
            self.assertEqual(stronger["conditions"], parts[stronger["stat_set"]]["conditions"])
            filled = scout.fill(build="plain", what="supports", skill=snipe["skill_id"],
                                stat_set="Explosion", budget=8)
            self.assertEqual(filled["after"]["stat_set"], "Explosion")
            self.assertEqual(filled["mode"], "conditional")
            dream = scout.dream(build="plain", skill=snipe["skill_id"], stat_set="Explosion")
            self.assertEqual(dream["stat_set"], "Explosion")
            self.assertEqual(dream["conditions"], parts["Explosion"]["conditions"])
            dream = scout.dream(build="plain", skill=snipe["skill_id"])
            self.assertEqual(dream["stat_set"], "Arrow")
            self.assertEqual(dream["stronger_stat_set"], stronger)
            for what in ("supports", "passives"):
                filled = scout.fill(build="plain", what=what, skill=snipe["skill_id"], budget=8)
                self.assertEqual(filled["after"]["stat_set"], "Arrow")
                self.assertGreater(filled["stronger_stat_set"]["dps"], filled["after"]["dps"])

    def test_plain_bodies(self):
        from contextlib import closing
        from scout.mcp import Scout
        from tools.plain_body import create

        with tempfile.TemporaryDirectory() as work:
            for asc, weapon, supports in (("Knight", "One Hand Sword", ()),
                                          ("Oracle", "Two Hand Sword", ("Rapid Attacks II",))):
                with self.subTest(asc=asc), closing(Scout(no_ladder=True, characters=work)) as scout:
                    create(asc, weapon, 95, "Cyclone", supports).write(Path(work) / "plain.xml", encoding="utf-8")
                    inspected = scout.inspect(build="plain")
                    self.assertEqual(inspected["ascendancy"], asc)
                    self.assertEqual(inspected["strict_skill"], "Cyclone")
                    self.assertEqual(inspected["unspent_passive_points"], 118)
                    self.assertEqual(inspected["notables"], [])
                    self.assertEqual(inspected["keystones"], [])
                    self.assertEqual(inspected["skills"][0]["supports"], list(supports))
                    self.assertNotIn("Parry", [gem["name"] for group in inspected["skills"] for gem in group["active"]])
                    self.assertGreaterEqual(min(inspected["resistances"].values()), 70)
                    measured = scout.measure(build="plain")["after"]
                    self.assertEqual(measured["skill"], "Cyclone")
                    self.assertTrue(measured["legal"])
                    self.assertFalse(any(measured["unmet"].values()))
                    dream = scout.dream(build="plain", skill="Cyclone")
                    self.assertGreater(dream["floor"], 0)
                    self.assertFalse(dream.get("unmet"))
                    if not supports:
                        self.assertGreater(scout.fill(build="plain", what="supports", budget=8)["evaluations"], 0)

    def test_rewards_follow_loaded_tree(self):
        runtime = Runtime(Path(os.environ["POB_DIR"]), os.getenv("POB_LUAJIT", ""), RUNTIME)
        for version in ("0_5", "1_0"):
            with self.subTest(version=version):
                xml = f"""<PathOfBuilding2>
                    <Build targetVersion="0_1" level="90" className="Druid" mainSocketGroup="1"/>
                    <Tree activeSpec="1"><Spec treeVersion="{version}" classId="11"
                        ascendClassId="0" nodes="" masteryEffects=""/></Tree>
                    <Skills activeSkillSet="1"><SkillSet id="1"><Skill enabled="true" mainActiveSkill="1">
                        <Gem level="20" enabled="true" variantId="Spark" nameSpec="Spark" skillId="SparkPlayer"
                             gemId="Metadata/Items/Gems/SkillGemSpark" quality="0"/>
                    </Skill></SkillSet></Skills></PathOfBuilding2>"""
                result = runtime.run(xml=xml, id="campaign", mode="strict")
                row, = rows("campaign", "strict", "rev", result)
                self.assertIsNone(row["error"], row)
                self.assertGreater(row["main_combined_dps"], 0)
                self.assertEqual(row["campaign"]["tree_version"], version)
                rewards = row["campaign"]["rewards"]
                if version == "0_5":
                    self.assertEqual(rewards, [])
                else:
                    self.assertEqual(len(rewards), 16)
                    self.assertIn({"id": 9654}, rewards)
                    self.assertIn({"id": 52660, "option": 3}, rewards)


@unittest.skipUnless(os.getenv("POB_DIR") and BUILDS and (os.getenv("POB_LUAJIT") or RUNTIME == "podman"),
                     "set POB_DIR, SCOUT_BUILDS and POB_LUAJIT for the snapshot tests")
class IntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.runtime = Runtime(Path(os.environ["POB_DIR"]), os.getenv("POB_LUAJIT", ""), RUNTIME)
        cls.builds = Path(BUILDS)
        cls.spark = (cls.builds / "88f5043c2366.xml").read_text()
        with tempfile.TemporaryDirectory() as temp:
            path = Path(__file__).resolve().parents[1] / "data/entities.json"
            cls.entities = entity_db(Path(temp) / "db", json.loads(path.read_text()))

    def test_raw_export_and_repeatability(self):
        def run():
            return self.runtime.run(xml=self.spark, id="spark", mode="exported", original=True)["base"]
        first = run()
        self.assertEqual(first["skill"], "Spark")
        self.assertEqual(first["dps_source"], "CombinedDPS")
        self.assertAlmostEqual(first["dps"], 83510.88, delta=835.11)
        self.assertEqual(first, run())

    def test_essence_drain_and_average_mode_dot(self):
        xml = (self.builds / "5d66ebc071ad.xml").read_text()
        result = self.runtime.run(xml=xml, id="ed", mode="exported", original=True)
        ed = next(c for c in result["candidates"] if c["skill"] == "Essence Drain")
        self.assertAlmostEqual(ed["dps"], 811574, delta=8116)
        self.assertEqual(ed["dps_source"], "CombinedDPS")
        self.assertEqual(result["base"]["skill"], "Soul Extraction")
        self.assertEqual(result["base"]["dps_source"], "TotalDotDPS")
        self.assertGreater(result["base"]["dps"], ed["dps"])

    def test_minion_skill(self):
        xml = (self.builds / "16ce7739e90a.xml").read_text()
        result = self.runtime.run(xml=xml, id="minion", mode="strict",
                                  by=self.entities.match(xml), skip={})
        self.assertEqual(result["base"], result["recheck"])
        self.assertEqual(result["base"]["delivery"], "minion")
        self.assertEqual(result["base"]["skill"], "Skittering Stone / Basic Attack")
        self.assertTrue(result["base"]["dps_source"].startswith("Minion."))
        self.assertGreater(result["base"]["dps"], 0)

    def test_normalized_export(self):
        result = self.runtime.run(xml=self.spark, id="spark", mode="exported", inspect=True)
        self.assertEqual(result["input"]["enemyIsBoss"], "Pinnacle")
        self.assertTrue(result["input"]["conditionCritRecently"])
        self.assertEqual(result["base"]["spirit"], 162)

    def test_ablations_and_recheck(self):
        result = self.runtime.run(xml=self.spark, id="spark", mode="strict",
                                  by=self.entities.match(self.spark), skip={}, inspect=True)
        self.assertEqual(result["input"]["enemyIsBoss"], "Pinnacle")
        self.assertEqual(result["input"]["enemyLevel"], 82)
        self.assertNotIn("conditionCritRecently", result["input"])
        self.assertNotIn("multiplierNearbyEnemies", result["input"])
        self.assertNotIn("demonFormStacks", result["placeholder"])
        self.assertEqual(result["base"], result["recheck"])
        self.assertEqual(result["base"]["spirit"], 162)
        output = rows("spark", "strict", None, result, self.entities)
        self.assertFalse([r for r in output if r["error"]])
        self.assertEqual(output[0]["uid"], "skill:act_int/Spark")
        self.assertEqual(output[0]["dps_ratio"], 0)
        supports = output[1:6]
        strongest = min(supports, key=lambda r: r["dps_ratio"])
        self.assertEqual(strongest["uid"], "support:sup_int/Esh's Radiance")
        self.assertLess(strongest["dps_ratio"], 1)
        self.assertTrue(any(r["kind"].startswith("unique:") for r in output))
        self.assertTrue(any(r["kind"].startswith("asc:") for r in output))
        self.assertTrue(any(r["kind"] == "notable" for r in output))

    def test_worker_standardized_supports_and_restore(self):
        from tools.pobcalc.worker import worker
        catalog = sorted(i for i, uid in self.entities.by["skill"].items()
                         if uid.startswith("support:"))
        with worker(self.runtime, self.spark, "spark", "strict", self.entities, catalog) as (info, ask):
            self.assertTrue(info["socketed"])
            self.assertEqual(len(info["expert"]), 5)
            self.assertTrue(set(info["expert"]).issubset(info["pool"]))
            self.assertGreater(len(info["pool"]), len(info["expert"]))
            # This export already has level 1, quality 0 supports.
            row = ask(supports=info["expert"])
            self.assertTrue(row.pop("accepted"))
            self.assertEqual(info["base"], row)
            bare = ask(supports=[])
            self.assertLess(bare["dps"], row["dps"])
            self.assertIn("error", ask(supports=["not_a_gem"]))
            self.assertEqual(ask(supports=[]), bare)
            self.assertEqual(ask(recheck=True), row)

    def test_worker_double_removal_and_restore(self):
        from tools.pobcalc.worker import worker
        with worker(self.runtime, self.spark, "spark", "strict", self.entities) as (info, ask):
            indices = {p["uid"]: i for i, p in enumerate(info["pieces"], 1)}
            a = indices["support:sup_int/Esh's Radiance"]
            b = indices["unique:belt/Headhunter"]
            x, y = ask(remove=[a]), ask(remove=[b])
            self.assertLess(x["dps"], info["base"]["dps"])
            self.assertLess(y["ehp"], info["base"]["ehp"])
            both = ask(remove=[a, b])
            self.assertEqual(both["dps"], x["dps"])
            self.assertEqual(both["ehp"], y["ehp"])
            self.assertEqual(ask(remove=[b, a]), both)
            c = indices["unique:body/Temporalis"]
            self.assertLess(ask(remove=[c, b])["ehp"], ask(remove=[c])["ehp"])
            self.assertEqual(ask(recheck=True), info["base"])

    def test_loop3_missing_default_gem_and_alternate_starts(self):
        from tools.pobcalc.worker import worker
        from scout.fill import remaining, removal

        # Path of the Sorceress and a jewel granting the Shadow start, respectively.
        for build_id, root, neighbor in (("1748e44c49ae", 54447, 44871),
                                         ("5dd60be8d05e", 44683, 52980)):
            xml = (self.builds / (build_id + ".xml")).read_text()
            with self.subTest(build=build_id), worker(
                    self.runtime, xml, build_id, "strict", self.entities) as (info, ask):
                if build_id == "1748e44c49ae":
                    empty = ask(slot="Weapon 1 Swap")
                    self.assertTrue(empty["legal"])
                    self.assertEqual(empty["skill"], info["base"]["skill"])
                tree = ask(tree=True)
                nodes = {int(i): n for i, n in tree["nodes"].items()}
                allocated = set(tree["allocated"])
                self.assertIn(root, tree["roots"])
                self.assertNotIn(root, allocated)
                self.assertIn(neighbor, nodes[root]["links"])
                self.assertTrue(ask(cut=[])["legal"])
                cut = removal(nodes, allocated, tree["roots"])
                self.assertTrue(4 <= len(cut) <= 15)
                pool = remaining(nodes, allocated-cut, len(cut), tree["roots"])
                self.assertIn(root, pool.start)
                self.assertTrue(ask(hide=sorted(cut))["legal"])
                self.assertTrue(ask(add=sorted(cut))["legal"])
                self.assertEqual(info["base"], ask(recheck=True))

    def test_loop3_overrides_match_fresh_xml(self):
        """Independent full reloads include MAIN calculation and path rebuilding."""
        import xml.etree.ElementTree as ET
        from tools.pobcalc.worker import worker
        from scout.fill import remaining, removal

        def compare(row, root):
            rebuilt = self.runtime.run(xml=ET.tostring(root, encoding="unicode"),
                                       id="fresh", mode="strict")["base"]
            for key in ("skill", "delivery", "dps", "ehp", "phys_hit", "ele_hit", "life", "es"):
                self.assertEqual(row[key], rebuilt[key], key)

        with worker(self.runtime, self.spark, "spark", "strict", self.entities) as (info, ask):
            self.assertFalse(ask(slot="Belt", unique="Temporalis")["legal"])
            self.assertFalse(ask(slot="Flask 1", unique="Headhunter")["legal"])
            self.assertEqual(ask(slot="Weapon 1", unique="Death's Harp")["reason"], "off hand")
            self.assertFalse(ask(slot="Weapon 2", unique="Death's Harp")["legal"])
            for name in ("Headhunter", "Mageblood"):
                row = ask(slot="Belt", unique=name, raw=True)
                self.assertTrue(row["legal"])
                root = ET.fromstring(self.spark)
                items = root.find("Items")
                belt = items.find("ItemSet/Slot[@name='Belt']")
                item = items.find(f"""Item[@id='{belt.get("itemId")}']""")
                item.clear()
                item.set("id", belt.get("itemId"))
                item.text = row["raw"]
                compare(row, root)
                self.assertEqual(row, ask(slot="Belt", unique=name, raw=True))

            tree = ask(tree=True)
            nodes = {int(i): n for i, n in tree["nodes"].items()}
            allocated = frozenset(tree["allocated"])
            cut = removal(nodes, allocated, tree["roots"])
            self.assertTrue(cut)
            pool = remaining(nodes, allocated-cut, len(cut))
            paths = pool.paths(frozenset())
            path = next(p for p in paths.values() if any(nodes[i]["attribute"] for i in p))
            self.assertFalse(ask(add=sorted(path), cut=[])["legal"])
            self.assertFalse(ask(add=[], cut=tree["roots"])["legal"])
            far = next(i for i in pool.notables if i not in paths)
            self.assertFalse(ask(add=[far], cut=sorted(cut))["legal"])
            for pick in (set(), path):
                row = ask(cut=sorted(cut), add=sorted(pick))
                self.assertTrue(row["legal"])
                root = ET.fromstring(self.spark)
                spec = root.find("Tree/Spec")
                ids = set(map(int, spec.get("nodes").split(",")))
                spec.set("nodes", ",".join(map(str, sorted((ids-cut) | pick))))
                attr = spec.find(".//AttributeOverride")
                for key in ("intNodes", "dexNodes", "strNodes"):
                    values = {int(i) for i in attr.get(key, "").split(",") if i} - cut
                    if key == "strNodes":
                        values.update(i for i in pick if nodes[i]["attribute"])
                    attr.set(key, ",".join(map(str, sorted(values))))
                compare(row, root)
            self.assertEqual(info["base"], ask(recheck=True))

    def test_scenario_with_gear_and_toggles_restores_worker(self):
        from tools.pobcalc.worker import worker
        with worker(self.runtime, self.spark, "spark", "strict", self.entities) as (info, ask):
            op = dict(scenario=True, cut=[], add=[], groups=[], toggles={},
                      gear=[dict(slot="Belt", unique="Mageblood")])
            result = ask(**op)
            self.assertTrue(result["legal"])
            reference = ask(slot="Belt", unique="Mageblood")
            for key in ("dps", "speed", "ehp", "unmet"):
                self.assertEqual(reference[key], result[key])
            op["toggles"] = dict(conditionEnemyShocked=True, conditionShockEffect=35)
            self.assertGreater(ask(**op)["dps"], result["dps"])
            op["groups"] = [dict(index=info["index"], gems=[dict(id="invalid")])]
            self.assertIn("error", ask(**op))
            self.assertEqual(info["base"], ask(recheck=True))
