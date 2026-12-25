import copy, json, pathlib, re, time, unittest
from scout.pack import build_pack
from scout.check import check_cards
from scout.render import render
from scout.prompt import build_prompt
ROOT = pathlib.Path(__file__).resolve().parent.parent
if not (ROOT / "data/entities.json").is_file():
    raise unittest.SkipTest("Run python3 setup_scout.py to generate data/entities.json")
DATA = json.loads((ROOT / "data/entities.json").read_text(encoding="utf8"))
BY = {e["uid"]: e for e in DATA}
SQ, ALLY, MACE = "skill:other/Summon Squire", "notable/Sturdy Ally", "unique:mace/Brutus' Lead Sprinkler"

def E(uid, *text, **k):
    kind, name = uid.split("/")
    return dict(uid=uid, kind=kind, name=name, text=list(text), types=k.get("types", []), weapons=k.get("weapons", []),
                stats=[], requires=k.get("requires", []), excludes=k.get("excludes", []))
SYN = [
    E("skill:x/Spendall", "Consumes your Power Charges to explode.", types=["Attack", "RequiresCharges", "SkillConsumesPowerChargesOnUse"]),
    E("skill:x/Makeone", "Hitting a Dazed enemy will Consume the Daze and grant you a Power Charge.", types=["Attack", "GeneratesCharges"]),
    E("unique:ring/Dazer", "All Hits inflict Daze"),
    E("unique:gloves/Sharer", "Share Charges with Allies in your Presence"),
    E("asc:Foo/Helper", "Grants Skill: Summon Buddy"),
    E("skill:x/Summon Buddy", "Summon a Companion. Your Buddy will use socketed Skills.", types=["Companion", "Minion"]),
    E("asc:Bar/Other", "+1 to Maximum Power Charges"),
] + [E(f"notable/Noise{i}", f"{i+5}% increased Attack Damage") for i in range(300)]

class Pack(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        t = time.time(); cls.p = build_pack(DATA, "Summon Squire", "Knight", limit=120); cls.dt = time.time() - t
        cls.ids = [e["uid"] for e in cls.p["entities"]]
    def test_basic(self):
        self.assertLessEqual(len(self.ids), 120); self.assertEqual(len(self.ids), len(set(self.ids)))
        self.assertIn(SQ, self.ids); self.assertLess(self.dt, 30)
        self.assertFalse([u for u in self.ids if u.startswith("asc:") and not u.startswith("asc:Knight/")])
    def test_transfer_chain_survives(self):
        self.assertIn(ALLY, self.ids); self.assertIn(MACE, self.ids)
        self.assertTrue(any(SQ in c["nodes"] and ALLY in c["nodes"] for c in self.p["chains"]))
    def test_edges_have_verbatim_evidence(self):
        self.assertTrue(self.p["chains"])
        for c in self.p["chains"]:
            self.assertEqual(len(c["edges"]), len(c["nodes"]) - 1)
            for e in c["edges"]:
                self.assertIn(e["type"], {"feed", "fix", "scale", "transfer", "grants"}); self.assertTrue(e["why"])
                for side in ("from", "to"):
                    self.assertIn(e[side], self.ids)
                    ent = BY[e[side]]
                    sources = ent["text"] + [row["text"] for row in ent.get("lines", [])]
                    sources += ent.get("types", []) + ent.get("stats", [])
                    self.assertTrue(any(e[side + "_quote"] in t for t in sources))
    def test_deterministic(self):
        self.assertEqual(self.p, build_pack(DATA, "Summon Squire", "Knight", limit=120))
    def test_unknown_seed(self):
        with self.assertRaises(ValueError): build_pack(DATA, "No Such Thing", "Knight")
        with self.assertRaises(ValueError): build_pack(DATA, "Summon Squire", "Nobody")
    def test_synthetic(self):
        ids = [e["uid"] for e in build_pack(SYN, "Spendall", "Foo", limit=12)["entities"]]
        for u in ("skill:x/Makeone", "unique:ring/Dazer", "unique:gloves/Sharer", "asc:Foo/Helper", "skill:x/Summon Buddy"): self.assertIn(u, ids)
        self.assertNotIn("asc:Bar/Other", ids); self.assertLess(sum("Noise" in u for u in ids), 4)
    def test_no_hardcoded_names(self):
        src = "\n".join(f.read_text(encoding="utf-8") for f in (ROOT / "scout").rglob("*.py"))
        names = {e["name"] for e in DATA if e["name"] and (e["kind"].startswith(("unique", "asc")) or " " in e["name"]) and len(e["name"]) > 6}
        self.assertEqual([], sorted(n for n in names if re.search(r"\b" + re.escape(n) + r"\b", src)))

def card():
    return dict(title="t", risk="odd", summary="s", pieces=[dict(uid=SQ, used_by="player"), dict(uid=ALLY, used_by="player"), dict(uid=MACE, used_by="ally")],
        chain=[{"from": SQ, "to": ALLY, "type": "transfer", "actor": "ally", "from_quote": "Summon a Reviving Companion", "to_quote": "Companions gain your Strength", "why": "w"},
               {"from": ALLY, "to": MACE, "type": "scale", "actor": "ally", "from_quote": "Companions gain your Strength", "to_quote": "Added Attack Fire Damage per 25 Strength", "why": "w"}],
        assumptions=["a"], biggest_doubt="d", cheapest_test="c")
class Check(unittest.TestCase):
    @classmethod
    def setUpClass(cls): cls.p = {"seed": SQ, "ascendancy": "Knight", "entities": DATA, "chains": []}
    def bad(self, c, word):
        r = check_cards([c], self.p)[0]; self.assertFalse(r["ok"]); self.assertIn(word, " ".join(r["errors"]).lower())
    def test_good(self):
        r = check_cards([card()], self.p)[0]; self.assertTrue(r["ok"], r["errors"])
    def test_fake_quote(self): c = card(); c["chain"][0]["to_quote"] = "Companions gain your Dexterity"; self.bad(c, "quote")
    def test_unknown_piece(self): c = card(); c["pieces"].append(dict(uid="unique:ring/Fake", used_by="player")); self.bad(c, "unknown")
    def test_seed_missing(self): c = card(); c["pieces"] = c["pieces"][1:]; c["chain"] = c["chain"][1:]; self.bad(c, "seed")
    def test_disconnected(self):
        c = card(); c["chain"].pop(); self.bad(c, "connect")
    def test_slots_are_per_wearer(self):
        bodies = [e["uid"] for e in DATA if e["kind"] == "unique:body"][:2]
        for who, ok in ((("player", "player"), False), (("player", "ally"), True)):
            c = card()
            for b, w in zip(bodies, who):
                c["pieces"].append(dict(uid=b, used_by=w))
                c["chain"].append({"from": SQ, "to": b, "type": "feed", "actor": w, "from_quote": "Summon a Reviving Companion", "to_quote": BY[b]["text"][0], "why": "w"})
            r = check_cards([c], self.p)[0]; self.assertEqual(ok, not any("slot" in x.lower() for x in r["errors"]), r)
    def test_foreign_ascendancy(self):
        u = next(e["uid"] for e in DATA if e["kind"] == "asc:Titan"); c = card(); c["pieces"].append(dict(uid=u, used_by="player")); self.bad(c, "ascendancy")
    def test_support_must_fit_a_skill(self):
        u = next(e["uid"] for e in DATA if e["name"] == "Daresso's Passion"); c = card(); c["pieces"].append(dict(uid=u, used_by="player")); self.bad(c, "support")
    def test_missing_fields(self):
        for f in ("biggest_doubt", "cheapest_test", "assumptions"):
            c = card(); c[f] = "" if f != "assumptions" else []; self.bad(c, f)
    def test_garbage_does_not_crash(self):
        for g in ({}, {"pieces": "x"}, None, {"chain": [1]}): self.assertFalse(check_cards([g], self.p)[0]["ok"])
class Out(unittest.TestCase):
    def test_render(self):
        c = card(); c["title"] = "<script>x</script>"; p = build_pack(DATA, "Summon Squire", "Knight")
        bad = copy.deepcopy(c); bad["title"] = "REJECTME"
        h = render(p, [dict(card=c, ok=True, errors=[]), dict(card=bad, ok=False, errors=["quote not found"])], allow_unmeasured=True)
        self.assertNotIn("<script>x", h); self.assertIn("Companions gain your Strength", h); self.assertIn("untested", h.lower())
        self.assertNotRegex(h, r"(src|href)=[\"']https?:"); self.assertIn("quote not found", h)
    def test_prompt(self):
        s = build_prompt(build_pack(DATA, "Summon Squire", "Knight"), n=4)
        for w in ("cheapest_test", "biggest_doubt", "used_by", "Companions gain your Strength"): self.assertIn(w, s)
        self.assertLess(len(s), 120000)
if __name__ == "__main__": unittest.main()
