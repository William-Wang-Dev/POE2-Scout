from contextlib import closing
import json
from pathlib import Path
import sqlite3
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from scout.dream import EXCLUSIVE, Leads, MAX_BYTES, price_conditions, trim
from scout.mcp import Scout, TOOLS
from scout.support import quote_is_verbatim
from tools.builddb import insert_entity, SCHEMA
from tools.dream_reference import rebuild


class DreamTests(unittest.TestCase):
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
                self.assertEqual([r["uid"] for r in leads.layer("flat_base")], ["Sword Flat"])
                self.assertEqual([r["uid"] for r in leads.layer("gain_as_extra")], ["Attack Extra"])
                self.assertEqual(leads.supply("Banner effect", "banner", "banner"), [])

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
