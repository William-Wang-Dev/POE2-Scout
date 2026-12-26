from contextlib import closing
import json
from pathlib import Path
import sqlite3
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from scout.dream import EXCLUSIVE, Leads, MAX_BYTES, price_conditions, rank_hit_sources, supply_match, trim
from scout.mcp import Scout, TOOLS
from scout.support import quote_is_verbatim, support_fits_skill, supports_fitting_skill
from tools.builddb import insert_entity, SCHEMA
from tools.dream_reference import rebuild


class DreamTests(unittest.TestCase):
    def test_typed_leads_use_hit_share_and_keep_untyped_positions(self):
        hits = {"physical": 80, "lightning": 10, "fire": 7, "cold": 3}
        for minor, secondary, primary in (
            ("Gain 99% of Cold Damage as Extra Physical Damage",
             "Gain 20% of Lightning Damage as Extra Physical Damage",
             "Gain 5% of Physical Damage as Extra Cold Damage"),
            ("90% of Cold Damage converted to Physical Damage",
             "Convert 20% of Lightning Damage to Physical Damage",
             "Convert 5% of Physical Damage to Cold Damage"),
            ("99% increased Cold Damage", "20% increased Lightning Damage", "5% increased Physical Damage"),
            ("99% more Cold Damage", "20% more Lightning Damage", "5% more Physical Damage"),
            ("Adds 99 Cold Damage", "Adds 20 Lightning Damage", "Adds 5 to 8 Physical Damage"),
            ("+99 to Level of Cold Skills", "+20 to Level of Lightning Skills", "+5 to Level of Physical Skills"),
            ("Inflicts Cold Exposure", "Penetrates 20% Lightning Resistance", "Penetrates 5% Physical Resistance"),
        ):
            generic = "Gain 50% of Damage as Extra Cold Damage"
            rows = [{"quote": line} for line in (minor, secondary, generic, primary)]
            self.assertEqual([row["quote"] for row in rank_hit_sources(rows, hits)],
                             [primary, generic, secondary, minor])
            self.assertEqual(rank_hit_sources(rows, {}), rows)
        multi = {"quote": "Gain 5% of Fire and Cold Damage as Extra Lightning Damage"}
        self.assertEqual(rank_hit_sources([multi, rows[1]], hits), [multi, rows[1]])

    def test_support_set_rechecks_types_without_changing_single_link(self):
        skill = dict(kind="skill:test", types=["Hit"], minion_types=["Area"])
        first = dict(requires=["Hit"], adds_types=["StartsChain"])
        second = dict(requires=["StartsChain"], adds_types=["EndsChain"])
        payoff = dict(requires=["EndsChain", "Area", "AND"])
        excluded = dict(requires=["Hit"], excludes=["EndsChain"])
        impossible = dict(requires=["Missing"], adds_types=["Missing"])
        self.assertFalse(support_fits_skill(second, skill))
        self.assertEqual(supports_fitting_skill([payoff, excluded, second, first, impossible], skill),
                         [True, False, True, True, False])
        self.assertFalse(supports_fitting_skill([dict(payoff, ignores_minion_types=True), second, first], skill)[0])

    def test_conflicting_states_are_never_sent_to_pob(self):
        names = {name: True for group in EXCLUSIVE for name in group}

        def probe(keys):
            for group in EXCLUSIVE:
                self.assertLessEqual(len(group.intersection(keys)), 1)
            return 100 + len(keys)

        floor, best, singles, pairs, _ = price_conditions(probe, names)
        self.assertEqual(floor, 100)
        self.assertEqual(len(best), 6)
        self.assertEqual(len(singles), len(names))
        self.assertEqual(len(pairs), 3)

    def test_floor_wins_when_every_condition_is_inert_or_harmful(self):
        values = {(): 100, ("inert",): 100, ("harmful",): 50, ("illegal",): None}
        floor, best, singles, pairs, scores = price_conditions(values.__getitem__,
                                                               {key[0]: True for key in values if key})
        self.assertEqual(best, ())
        self.assertEqual(scores[best], floor)
        self.assertEqual(singles, [])
        self.assertEqual(pairs, [])

    def test_joint_effect_can_win(self):
        empowered, boost = "conditionEmpowered", "warcryMode"
        values = {(): 0, (empowered,): 0, (boost,): 0, (empowered, boost): 100}
        _, best, singles, pairs, _ = price_conditions(values.__getitem__, {empowered: True, boost: "MAX"})
        self.assertEqual(best, (empowered, boost))
        self.assertEqual(singles, [])
        self.assertEqual(pairs, [best])

    def test_emitted_quotes_use_snapshot_text(self):
        with tempfile.TemporaryDirectory() as work:
            path = Path(work) / "scout.db"
            with closing(sqlite3.connect(path)) as db:
                db.executescript(SCHEMA)
                for name, line in (("Battery", "Gain 1 Frenzy Charge on Hit"),
                                   ("Replacement", "Gain Power Charges instead of Frenzy Charges"),
                                   ("On Kill", "Gain a Frenzy Charge when you kill a Bleeding Enemy"),
                                   ("Other", "Gain 1 Frenzy Charge every 2 seconds")):
                    insert_entity(db, dict(uid=name, name=name, kind="unique:ring", text=[line]))
                for name, line in (("Unarmed", "Adds 50 to 100 Physical Damage to Unarmed Melee Hits"),
                                   ("Sword Flat", "Adds 4 to 7 Physical Damage to Attacks"),
                                   ("Spell Extra", "Spells gain 500% of Damage as Extra Lightning Damage"),
                                   ("Attack Extra", "Gain 9% of Damage as Extra Fire Damage")):
                    insert_entity(db, dict(uid=name, name=name, kind="unique:gloves", text=[line]))
                insert_entity(db, dict(uid="Banner effect", name="Banner effect", kind="notable",
                                       text=["Remove all Damaging Ailments on you when you place a Banner"]))
                db.commit()
            with closing(Scout(path, no_ladder=True)) as scout:
                row = dict(target_id="skill", delivery="attack", weapon_type="Two Hand Sword",
                           recorded=dict(nodes=[], item_slots={"Ring 1": "Battery"}, links=[], other_skills=[]))
                leads = Leads(scout, row, "Knight")
                current = leads.current("frenzy_charge", "frenzy charge")
                candidates = leads.find(["frenzy charge"], "frenzy_charge")
                self.assertEqual(current["slot"], "Ring 1")
                self.assertIn("Other", [c["uid"] for c in candidates])
                for candidate in [current, *candidates]:
                    self.assertTrue(quote_is_verbatim(scout.lookup(candidate["uid"]), candidate["quote"]))
                    self.assertNotIn(candidate["uid"], {"Replacement", "On Kill"})
                    self.assertNotIn("usage_count", candidate)
                self.assertNotIn("Battery", [candidate["uid"] for candidate in candidates])
                self.assertEqual([r["uid"] for r in leads.layer("flat_base")], ["Sword Flat"])
                self.assertEqual([r["uid"] for r in leads.layer("gain_as_extra")], ["Attack Extra"])
                self.assertEqual(leads.supply("Banner effect", "banner", "banner"), [])

    def test_supply_requires_an_affirmative_grant(self):
        for resource, phrase, verb in (
            ("rage", "rage", "gain 2 Rage"),
            ("frenzy_charge", "frenzy charge", "gain a Frenzy Charge"),
            ("power_charge", "power charge", "gain a Power Charge"),
            ("endurance_charge", "endurance charge", "generate an Endurance Charge"),
            ("parried", "parry", "apply Parried"),
            ("empower", "empowered", "empower the next Attack"),
            ("armour_break", "break armour", "fully Break Armour"),
            ("shock", "shock", "apply Shock"),
            ("freeze", "freeze", "apply Freeze"),
            ("chill", "chill", "inflict Chill"),
            ("ignite", "ignite", "inflict Ignite"),
            ("bleeding", "bleeding", "inflict Bleeding"),
            ("poison", "poison", "apply Poison"),
            ("daze", "daze", "apply Daze"),
            ("heavy_stun", "heavy stun", "Heavy Stun targets"),
            ("curse", "curse", "curse all enemies"),
            ("exposure", "cold exposure", "inflict Cold Exposure"),
            ("withered", "withered", "apply Withered"),
            ("banner", "banner", "you can place a Banner"),
            ("life_leech", "leech life", "leech Life"),
            ("mana_leech", "leech mana", "leech Mana"),
        ):
            with self.subTest(resource=resource):
                self.assertIsNotNone(supply_match(f"When you Block, {verb}.", resource, phrase))
                self.assertIsNone(supply_match(f"You cannot {verb}.", resource, phrase))
                self.assertIsNone(supply_match(f"Gain a Buff when {verb}.", resource, phrase))
        self.assertIsNone(supply_match("Has 33% less chance to Shock", "shock", "shock"))
        self.assertIsNone(supply_match("Earn Glory by applying Shock", "shock", "shock"))
        self.assertIsNone(supply_match("Cannot build Freeze buildup or otherwise inflict Chill", "chill", "chill"))
        self.assertIsNone(supply_match("While a target is Frozen, always Freeze nearby enemies", "freeze", "freeze"))
        self.assertIsNone(supply_match("Igniting an enemy with the explosion also applies Ignite nearby", "ignite", "ignite"))
        self.assertIsNone(supply_match("When you have Rage, gain 5 Rage", "rage", "rage"))
        self.assertIsNotNone(supply_match("Cannot inflict Chill but always Shock enemies", "shock", "shock"))
        self.assertIsNone(supply_match("Leech Mana 25% slower", "mana_leech", "leech mana"))
        self.assertIsNone(supply_match("Chance to inflict Withered can Surpass 100%", "withered", "withered"))
        self.assertIsNone(supply_match("Shocks enemies as though dealing 40% more Damage", "shock", "shock"))
        self.assertIsNone(supply_match("When you gain Rage, gain 5 Rage", "rage", "rage"))

    def test_full_armour_break_beats_partial_and_owned_pieces_are_not_leads(self):
        with tempfile.TemporaryDirectory() as work:
            path = Path(work) / "scout.db"
            with closing(sqlite3.connect(path)) as db:
                db.executescript(SCHEMA)
                for name, line in (
                    ("Chip", "Break 1 Armour"),
                    ("Another Chip", "Break 3 Armour"),
                    ("Shatter", "Fully Break Armour on Critical Hit"),
                    ("Sunder", "Hits Fully Break Armour"),
                    ("Extra", "Breaks Armour on Hit"),
                ):
                    insert_entity(db, dict(uid=name, name=name, kind="unique:ring", text=[line]))
                db.commit()
            with closing(Scout(path, no_ladder=True)) as scout:
                recorded = dict(nodes=[], item_slots={"Ring 1": "Chip"}, links=[])
                leads = Leads(scout, dict(target_id="", delivery="attack", recorded=recorded), None)
                self.assertTrue(leads.current("armour_break", "break armour")["partial"])
                results = leads.find(["break armour"], "armour_break")
                self.assertEqual(len(results), 4)
                self.assertEqual({r["uid"] for r in results[:2]}, {"Shatter", "Sunder"})
                self.assertTrue(all(r["partial"] for r in results[2:]))

    def test_budget_and_mcp_registration(self):
        result = dict(gaps=[{"supplier": "é" * 250} for _ in range(32)], hunt={"first": []})
        trim(result)
        self.assertLessEqual(len(json.dumps(result, ensure_ascii=False).encode()), MAX_BYTES)
        self.assertIn("dream", [tool["name"] for tool in TOOLS])

    def test_reference_can_be_rebuilt_from_character_folder(self):
        def measure(**request):
            self.assertTrue(request["dream_reference"])
            level = int(request["id"])
            return dict(delivery="attack", damage={"hit_dps": level},
                        layers={"gem_level": level, "more": [level, level + 1]})

        with tempfile.TemporaryDirectory() as work:
            directory = Path(work)
            for i in range(20, 32):
                (directory / f"{i}.xml").touch()
            with patch("tools.dream_reference.runtime", return_value=SimpleNamespace(run=measure)):
                first = rebuild(directory, workers=1)
                second = rebuild(directory, workers=2)
            self.assertEqual(first, second)
            self.assertEqual(first["n"], 12)
            self.assertEqual(first["cohorts"]["attack"]["n"], 3)
            self.assertEqual(first["cohorts"]["attack"]["ranges"], {"gem_level": [29, 31, 3], "more": [30, 32, 3]})
