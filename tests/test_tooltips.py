import json, pathlib, re, unittest
from scout.pack import build_pack
from scout.render import render
from tests.test_scout import DATA, SQ, ALLY, MACE, card
class Tips(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        p = build_pack(DATA, "Summon Squire", "Knight"); have = {e["uid"] for e in p["entities"]}
        p["entities"] += [e for e in DATA if e["uid"] in (SQ, ALLY, MACE) and e["uid"] not in have]
        cls.p = p; cls.h = render(p, [dict(card=card(), ok=True, errors=[])], allow_unmeasured=True)
    def test_embedded_details_only_for_used_pieces(self):
        m = re.search(r'<script type="application/json" id="entities">(.*?)</script>', self.h, re.S); self.assertTrue(m)
        d = json.loads(m[1]); self.assertEqual({SQ, ALLY, MACE}, set(d))
        self.assertIn("5 to 10 Added Attack Fire Damage per 25 Strength", d[MACE]["text"]); self.assertEqual("unique", d[MACE]["group"])
    def test_every_piece_is_a_focusable_trigger(self):
        for u in (SQ, ALLY, MACE):
            self.assertRegex(self.h, r'<button[^>]*data-uid="%s"' % re.escape(u.replace("'", "&#x27;")))
        self.assertIn('role="tooltip"', self.h); self.assertIn("Escape", self.h); self.assertIn("pointerType", self.h)
    def test_link_map(self):
        self.assertIn("<svg", self.h); self.assertIn("transfer", self.h)
    def test_script_injection_safe(self):
        p = json.loads(json.dumps(self.p)); e = next(x for x in p["entities"] if x["uid"] == MACE); e["text"] = ["</script><script>alert(1)</script>"]
        self.assertNotIn("<script>alert", render(p, [dict(card=card(), ok=True, errors=[])], allow_unmeasured=True))
    def test_details_collapsed_first(self):
        self.assertIn("<details", self.h); self.assertNotRegex(self.h, r"(src|href)=[\"']https?:")
if __name__ == "__main__": unittest.main()
