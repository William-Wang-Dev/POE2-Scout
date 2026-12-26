import json, pathlib, re, time, unittest
from scout.search import rank_for_skill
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

class SkillSearch(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        t = time.time(); cls.p = rank_for_skill(DATA, "Summon Squire", "Knight", limit=120); cls.dt = time.time() - t
        cls.ids = [e["uid"] for e in cls.p]
    def test_basic(self):
        self.assertLessEqual(len(self.ids), 120); self.assertEqual(len(self.ids), len(set(self.ids)))
        self.assertIn(SQ, self.ids); self.assertLess(self.dt, 30)
        self.assertFalse([u for u in self.ids if u.startswith("asc:") and not u.startswith("asc:Knight/")])
    def test_transfer_chain_survives(self):
        self.assertIn(ALLY, self.ids); self.assertIn(MACE, self.ids)
    def test_deterministic(self):
        self.assertEqual(self.p, rank_for_skill(DATA, "Summon Squire", "Knight", limit=120))
    def test_unknown_seed(self):
        with self.assertRaises(ValueError): rank_for_skill(DATA, "No Such Thing", "Knight")
        with self.assertRaises(ValueError): rank_for_skill(DATA, "Summon Squire", "Nobody")
    def test_synthetic(self):
        ids = [e["uid"] for e in rank_for_skill(SYN, "Spendall", "Foo", limit=12)]
        for u in ("skill:x/Makeone", "unique:ring/Dazer", "unique:gloves/Sharer", "asc:Foo/Helper", "skill:x/Summon Buddy"): self.assertIn(u, ids)
        self.assertNotIn("asc:Bar/Other", ids); self.assertLess(sum("Noise" in u for u in ids), 4)
    def test_no_hardcoded_names(self):
        src = "\n".join(f.read_text(encoding="utf-8") for f in (ROOT / "scout").rglob("*.py"))
        names = {e["name"] for e in DATA if e["name"] and (e["kind"].startswith(("unique", "asc")) or " " in e["name"]) and len(e["name"]) > 6}
        self.assertEqual([], sorted(n for n in names if re.search(r"\b" + re.escape(n) + r"\b", src)))
