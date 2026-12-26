import json, pathlib, sqlite3, subprocess, sys, tempfile, unittest
ROOT = pathlib.Path(__file__).resolve().parent.parent
needs_data = unittest.skipUnless((ROOT / "data/entities.json").is_file(), "Run python3 setup_scout.py first")
def talk(msgs, *args):
    p = subprocess.run([sys.executable, "-m", "scout.mcp", *args], input="".join(json.dumps(m) + "\n" for m in msgs), capture_output=True, text=True, cwd=ROOT, timeout=120)
    return [json.loads(l) for l in p.stdout.splitlines()], p
INIT = [{"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "t", "version": "1"}}}, {"jsonrpc": "2.0", "method": "notifications/initialized"}]
def call(tool, /, **a): return {"jsonrpc": "2.0", "id": 9, "method": "tools/call", "params": {"name": tool, "arguments": a}}
class Mcp(unittest.TestCase):
    def one(self, tool, /, *args, **a):
        out, p = talk(INIT + [call(tool, **a)], *args); r = out[-1]["result"]; return r, r["content"][0]["text"]
    def test_handshake_and_list(self):
        out, _ = talk(INIT + [{"jsonrpc": "2.0", "id": 2, "method": "tools/list"}]); self.assertEqual(2, len(out))
        self.assertEqual("poe2-scout", out[0]["result"]["serverInfo"]["name"]); self.assertIn("AGENTS.md", out[0]["result"]["instructions"])
        t = {x["name"]: x for x in out[1]["result"]["tools"]}
        self.assertEqual({"search", "get", "links", "pack", "check", "render", "usage", "sql",
                          "builds", "weapons", "inspect", "measure", "dream", "toggles", "fill", "cycle", "plan"}, set(t))
        for x in t.values(): self.assertEqual("object", x["inputSchema"]["type"]); self.assertGreater(len(x["description"]), 40)
    def test_power_arguments_over_stdio(self):
        requests = [
            call("measure", build="x", toggles=["useFrenzyCharges", {"name": "overrideFrenzyCharges", "value": 2}]),
            call("dream", build="x", skill="Eviscerate"),
            call("fill", build="x", locked=["support:sup_str/Heft"], what="supports", budget=10),
            call("fill", build="x", what="gear"),
            call("fill", build="x", what="passives", budget=True),
        ]
        out, proc = talk(requests, "--no-ladder")
        self.assertEqual(proc.returncode, 0)
        for reply, message in zip(out, ("--no-ladder", "--no-ladder", "--no-ladder", "what", "budget"), strict=True):
            result = reply["result"]
            self.assertTrue(result["isError"])
            self.assertIn(message, result["content"][0]["text"])
            self.assertIn("calculator, not in-game", result["content"][0]["text"])

    @needs_data
    def test_search_get_links(self):
        self.assertIn("Sturdy Ally", self.one("search", query="companions strength")[1])
        self.assertIn("Companions gain your Strength", self.one("get", name="Sturdy Ally")[1])
        self.assertIn("Sturdy Ally", self.one("links", name="Summon Squire", ascendancy="Knight")[1])
    @needs_data
    def test_pack_and_check(self):
        self.assertLess(len(self.one("pack", seed="Summon Squire", ascendancy="Knight", limit=60)[1]), 60000)
        r, s = self.one("check", seed="Summon Squire", ascendancy="Knight", cards=[{}]); self.assertIn("seed", s.lower())
    @needs_data
    def test_errors_are_results_not_crashes(self):
        r, s = self.one("get", name="Summon Squir"); self.assertTrue(r["isError"]); self.assertIn("Summon Squire", s)
        out, _ = talk(INIT + [{"jsonrpc": "2.0", "id": 3, "method": "nope"}]); self.assertEqual(-32601, out[-1]["error"]["code"])
    @needs_data
    def test_sql_is_read_only(self):
        self.assertIn("3665", self.one("sql", query="select count(*) from entity")[1])
        for q in ("delete from entity", "attach database 'x.db' as x", "pragma writable_schema=1", "select 1; drop table entity"):
            self.assertTrue(self.one("sql", query=q)[0]["isError"], q)
        self.assertLess(len(self.one("sql", query="select * from entity")[1]), 60000)
    def test_no_ladder_mode(self):
        for name, a in (("usage", dict(name="Sturdy Ally")), ("sql", dict(query="select count(*) from build"))):
            self.assertTrue(self.one(name, "--no-ladder", "--characters", ".", **a)[0]["isError"])
    def test_manual(self):
        s = (ROOT / "AGENTS.md").read_text(encoding="utf-8")
        for w in ("Purpose", "scout.mcp", "cannot", "--no-ladder", "untested", "test ascendancies"): self.assertIn(w, s)
        self.assertLess(len(s), 7000)
        for f in ("CLAUDE.md", "GEMINI.md"): self.assertIn("AGENTS.md", (ROOT / f).read_text(encoding="utf-8"))
        self.assertIn("poe2-scout", json.loads((ROOT / ".mcp.json").read_text(encoding="utf-8"))["mcpServers"])
if __name__ == "__main__": unittest.main()
