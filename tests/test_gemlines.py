import json
import os
from pathlib import Path
import re
import unittest
from unittest.mock import patch

from scout.database import ROOT
from scout.facts import extract_facts
from scout.mcp import Scout
from scout.support import quote_is_verbatim
from tools.gemlines import add_lines, translate

DEFY = "Insufficient Mana doesn't prevent the use of Supported Skills while Surrounded"
ENGAGE = "Consumes Parried on Hit to grant 3 Frenzy Charges"
POB = Path(os.getenv("POB_DIR") or ROOT / "local/pob")


class GemLineTests(unittest.TestCase):
    def test_merge_preserves_text_and_stats(self):
        entity = {"text": ["A sample."], "stats": ["sample=3"]}
        add_lines(entity, [{"text": "A sample"}, {"text": "  A second sample"}, {
            "text": "A second sample.", "unmodelled": True,
        }])
        self.assertEqual(entity, {"text": ["A sample."], "stats": ["sample=3"],
                                  "lines": [{"text": "A second sample", "unmodelled": True}]})

    def test_fact_quotes_new_line(self):
        entity = {"kind": "skill:test", "text": [], "lines": [{"text": "Gain 7 Rage on Hit"}]}
        self.assertTrue(any(f.resource == "rage" and f.op == "produce"
                            and f.quote == entity["lines"][0]["text"] for f in extract_facts(entity)))

    @unittest.skipUnless((POB / "src/Data/Skills").is_dir(), "requires local PoB data")
    def test_snapshot_matches_translated_stat_sets(self):
        catalog = json.loads((ROOT / "data/entities.json").read_text(encoding="utf-8"))
        translated = translate(POB)
        for gem in (e for e in catalog if "id" in e):
            rebuilt = {"text": gem["text"]}
            add_lines(rebuilt, translated[gem["id"]])
            self.assertEqual(rebuilt.get("lines"), gem.get("lines"), gem["uid"])
            self.assertFalse(any(re.search(r"\{(?:\d|:|\})", row["text"])
                                 for row in rebuilt.get("lines", ())), gem["uid"])

    def test_public_tools(self):
        with patch.dict(os.environ, {"POB_DIR": ""}):
            scout = Scout(no_ladder=True)
            self.addCleanup(scout.close)
            for name, quote, query, group in (
                ("Defy II", DEFY, "insufficient mana prevent", "removes_cost"),
                ("Engage", ENGAGE, "consumes parried grant", "replaces"),
            ):
                with self.subTest(name=name):
                    ent = scout.get(name)
                    uid = ent["uid"]
                    self.assertIn({"text": quote, "unmodelled": True}, ent["lines"])
                    self.assertTrue(quote_is_verbatim(ent, quote))
                    self.assertIn(uid, {row["uid"] for row in scout.search(query)})
                    sql = "SELECT uid FROM search WHERE search MATCH '" + query + "'"
                    self.assertIn([uid], scout.sql(sql)["rows"])
                    rows = scout.loopholes(weapon="sword", query=query)["groups"][group]
                    self.assertIn({"uid": uid, "quote": quote, "blind": True}, rows)
            engage = scout.get("Engage")
            packed = scout.pack(engage["uid"], "Knight", limit=20)["entities"]
            self.assertIn({"text": ENGAGE, "unmodelled": True},
                          next(e for e in packed if e["uid"] == engage["uid"])["lines"])
            self.assertIn([ENGAGE], scout.sql(
                "SELECT quote FROM fact WHERE uid='skill:act_str/Engage'"
            )["rows"])
            dash = scout.get("skill:act_str/Rending Dash")
            charge_line, = [line for line in dash["lines"] if line.get("condition") == "on kill"]
            self.assertEqual(re.findall(r"\d+", charge_line["text"]), ["1", "2", "3"])
            self.assertTrue(any("killed" in f.quote for f in extract_facts(dash)
                                if f.op == "produce" and f.resource == "frenzy_charge"))
