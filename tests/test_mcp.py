import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from contextlib import closing
from unittest.mock import patch

from scout.mcp import Scout
from scout.weapons import CASTERS, TYPES
from tools.builddb import SCHEMA, insert_entity

ROOT = Path(__file__).resolve().parent.parent
NAMES = {"search", "get", "inspect", "measure", "dream", "fill"}
INIT = {"jsonrpc": "2.0", "id": 1, "method": "initialize",
        "params": {"protocolVersion": "2025-06-18"}}
LIST = {"jsonrpc": "2.0", "id": 2, "method": "tools/list"}


def talk(*msgs, args=(), env=None):
    run = subprocess.run([sys.executable, "-m", "scout.mcp", *args],
                         input="".join(json.dumps(msg) + "\n" for msg in msgs),
                         capture_output=True, text=True, encoding="utf-8", cwd=ROOT, timeout=60, env=env)
    run.check_returncode()
    return [json.loads(line) for line in run.stdout.splitlines()]


def call(name, /, **args):
    return {"jsonrpc": "2.0", "id": 9, "method": "tools/call",
            "params": {"name": name, "arguments": args}}


class Mcp(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.db = self.root / "scout.db"
        self.entity = dict(uid="unique:ring/C7", kind="unique:ring", name="C7",
                           text=["You count as on Low Life"])
        with closing(sqlite3.connect(self.db)) as db, db:
            db.executescript(SCHEMA)
            insert_entity(db, self.entity)
            db.execute("INSERT INTO build VALUES ('sample-one', 'today', 'Duelist', 'Knight', 98, '', 'C7', 100, 200)")
            db.execute("INSERT INTO build_piece VALUES (?, ?)", ("sample-one", self.entity["uid"]))

    def test_handshake_list_and_unknown_commands(self):
        hello, listed, unknown = talk(INIT, LIST, call("pack"))
        self.assertEqual(hello["result"]["serverInfo"]["name"], "poe2-scout")
        self.assertIn("AGENTS.md", hello["result"]["instructions"])
        self.assertEqual({row["name"] for row in listed["result"]["tools"]}, NAMES)
        error = unknown["result"]["content"][0]["text"]
        run = subprocess.run([sys.executable, "-m", "scout", "pack"],
                             capture_output=True, encoding="utf-8", cwd=ROOT, timeout=60)
        self.assertNotEqual(run.returncode, 0)
        for name in NAMES:
            self.assertIn(name, error)
            self.assertIn(name, run.stderr)

    def test_no_ladder_for_each_command(self):
        bases = [dict(type=kind, base=kind, req={"level": 60}, raw="", physical=0) for kind in TYPES]
        catalog = dict(bases=bases, casters=[b for b in bases if b["type"] in CASTERS],
                       classes={"Knight": {"str": 4, "dex": 4, "int": 4}}, skills={})
        with patch.dict(os.environ, SCOUT_BUILDS=str(self.root), SCOUT_CHARACTERS=""), \
                closing(Scout(self.db)) as public, closing(Scout(self.db, no_ladder=True)) as private, \
                patch("scout.mcp.cached_catalog", return_value=catalog), \
                patch("scout.power.xml_path", side_effect=AssertionError("Ladder XML accessed")):
            self.assertEqual(public.get("C7")["usage_count"], 1)
            self.assertNotIn("usage_count", private.get("C7"))
            with patch.dict(os.environ, SCOUT_BUILDS=""):
                self.assertEqual(public.inspect()["builds"][0]["id"], "sample-one")
            self.assertEqual(private.inspect(), {"builds": []})
            with self.assertRaises(sqlite3.DatabaseError):
                private.db.execute("SELECT id FROM build").fetchone()

            self.assertEqual(private.search("C7"), public.search("C7"))
            self.assertEqual(private.search(view="loopholes"), public.search(view="loopholes"))
            weapons = private.search(view="weapons", ascendancy="Knight")
            self.assertFalse({"sampled", "missing", "holdings"} & weapons.keys())
            self.assertTrue(all("sampled_builds" not in row for row in weapons["weapons"]))
            for tool, args in (
                ("inspect", {}), ("measure", {}), ("dream", {"skill": "C7"}),
                ("fill", {"what": "supports"}),
            ):
                with self.subTest(tool=tool):
                    response = private.call(tool, dict(args, build="sample-one"))
                    self.assertTrue(response["isError"])
                    self.assertIn("--no-ladder", response["content"][0]["text"])

    def test_quote_checks_and_config_errors(self):
        with closing(Scout(self.db, no_ladder=True)) as scout:
            self.assertEqual(scout.measure(quotes=[dict(uid=self.entity["uid"], quote="count as on Low Life")]),
                             dict(quotes=[dict(uid=self.entity["uid"], quote="count as on Low Life")]))
            for tool, args in (
                ("measure", dict(quotes=[dict(uid=self.entity["uid"], quote="on Full Life")])),
                ("search", dict(for_skill="C7")),
                ("fill", dict(build="x", what="gear")),
                ("fill", dict(build="x", what="passives", budget=True)),
            ):
                self.assertTrue(scout.call(tool, args)["isError"])

    def test_alternate_catalog_in_both_entry_points(self):
        directory = self.root / "alternate"
        directory.mkdir()
        catalog = directory / "entities.json"
        entity = dict(self.entity, uid="unique:ring/C8", name="C8")
        catalog.write_text(json.dumps([entity]), encoding="utf-8")
        env = {**os.environ, "SCOUT_DATA": str(directory), "POB_DIR": ""}
        before = talk(call("get", name="C8"), args=("--no-ladder",), env=env)[0]["result"]
        self.assertEqual(json.loads(before["content"][0]["text"]), entity)
        subprocess.run([sys.executable, "-m", "tools.builddb"], env=env, cwd=ROOT,
                       capture_output=True, timeout=60, check=True)
        catalog.write_text("[]", encoding="utf-8")
        run = subprocess.run([sys.executable, "-m", "scout", "--no-ladder", "get", '{"name":"C8"}'],
                             env=env, cwd=ROOT, capture_output=True, encoding="utf-8", timeout=60, check=True)
        self.assertEqual(json.loads(run.stdout), entity)
        after = talk(call("get", name="C8"), args=("--no-ladder",), env=env)[0]["result"]
        self.assertEqual(before, after)
