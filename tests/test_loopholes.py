"""Tests for scout.loopholes (rule-breaking line finder)."""
from __future__ import annotations

import json, os, pathlib, re, sqlite3, subprocess, sys, tempfile, time, unittest
from unittest.mock import patch

from scout.facts import extract_facts
from scout.loopholes import (
    GROUPS, UNVERIFIED, _CANNOT_SUPPORT_RE, _GRANTS_RE, _SENT_SPLIT_RE,
    _WEAPON_FAMILIES, _detect_pob_dir, _resolve_ascs, _resolve_weapon,
    entity_passes, find_loopholes, sentence_passes,
)
from scout.support import collapse_duplicate_variants, collapse_support_tiers, quote_is_verbatim
from tools.builddb import SCHEMA

ROOT = pathlib.Path(__file__).resolve().parent.parent
ENTITIES_PATH = ROOT / "data/entities.json"
LOOPHOLES_SRC = ROOT / "scout/loopholes.py"
RECALL_RE = re.compile(
    r"\b(?:count\s+as|counts\s+as|instead\s+of|not\s+removed|do\s+not\s+remove|"
    r"does\s+not\s+expire|cannot\s+expire|no\s+longer|as\s+though)\b", re.I,
)


def E(uid: str, *text: str, **extra) -> dict:
    kind, name = uid.split("/", 1)
    return {
        "uid": uid, "kind": kind, "name": name, "text": list(text),
        "types": list(extra.get("types", ())), "weapons": list(extra.get("weapons", ())),
        "stats": [], "requires": list(extra.get("requires", ())), "excludes": [],
    }


def _make_db(entities: list[dict], path: pathlib.Path) -> None:
    db = sqlite3.connect(path)
    try:
        db.executescript(SCHEMA)
        with db:
            for e in entities:
                db.execute("INSERT INTO entity VALUES(?,?,?,?,?)",
                           (e["uid"], e["kind"], e["name"], json.dumps(e["text"]), json.dumps(e)))
                db.execute("INSERT INTO search VALUES(?,?,?)", (e["uid"], e["name"], "\n".join(e["text"])))
                db.executemany("INSERT INTO fact VALUES(?,?,?,?,?)",
                               ((e["uid"], f.actor, f.op, f.resource, f.quote) for f in extract_facts(e)))
    finally:
        db.close()


class LoopholesTests(unittest.TestCase):
    def test_all_groups_sentence_split_and_query(self):
        entities = [
            E("unique:helmet/Forge", "You count as on Low Life"),
            E("unique:sword/Keep", "Hits do not remove the Parried Debuff while in your Main Hand"),
            E("unique:flask/Free", "Requires no charge to use"),
            E("notable/Cap", "+15 to Maximum Rage"),
            E("unique:gloves/Move", "Share Charges with Allies in your Presence"),
            E("notable/Enemy", "Hits ignore non-negative Elemental Resistances of Frozen Enemies"),
            E("keystone/Rep", "Gain Power Charges instead of Frenzy Charges"),
            E("notable/Part", "Inherent loss of Rage is 25% slower"),
            E("support:sup_str/Multi",
              "Supports Melee Attacks. Supported Skills count as Empowered on Critical Hit. Cannot Support Triggered Skills."),
        ]
        res = find_loopholes(entities, modcache_path=ROOT / "missing.lua")
        self.assertEqual(res["label"], UNVERIFIED)
        for g in GROUPS:
            self.assertIn(g, res["groups"], f"Missing group {g}")
        multi = [r for rows in res["groups"].values() for r in rows if r["uid"] == "support:sup_str/Multi"]
        self.assertEqual(multi, [{"uid": "support:sup_str/Multi", "quote": "Supported Skills count as Empowered on Critical Hit.", "blind": None}])
        qres = find_loopholes(entities, query="parried debuff", modcache_path=ROOT / "missing.lua")
        self.assertEqual(qres["total"], 1)
        self.assertEqual(qres["groups"]["keeps_state"][0]["uid"], "unique:sword/Keep")

    def test_filters_attack_only_all_weapon_and_class(self):
        entities = [
            E("asc:Knight/K1", "You count as on Low Life"),
            E("asc:Lich/L1", "You count as on Low Life"),
            E("skill:act_int/SpellOnly", "Ignites as though dealing # Fire Damage", types=["Spell", "Hit"]),
            E("skill:act_str/WarBuff", "Counts as Empowered while active", types=["Warcry", "Buff"]),
            E("skill:act_dex/BowHit", "Counts as Consuming a Charge", weapons=["Bow"], types=["Attack"]),
            E("notable/MinionLine", "All bonuses from Equipped Amulet apply to your Minions instead of you"),
            E("notable/TotemLine", "Totems count as on Full Life"),
            E("notable/ShiftLine", "While Shapeshifted you count as Moving"),
            E("notable/AxeLine", "+10 to Maximum Rage while wielding an Axe"),
        ]
        res = find_loopholes(entities, weapon="sword", cls="Duelist", modcache_path=ROOT / "missing.lua")
        self.assertEqual({r["uid"] for rows in res["groups"].values() for r in rows}, {"asc:Knight/K1", "skill:act_str/WarBuff"})
        res_all = find_loopholes(entities, weapon="sword", cls="Duelist", attack_only=False, include_all=True, modcache_path=ROOT / "missing.lua")
        uids_all = {r["uid"] for rows in res_all["groups"].values() for r in rows}
        self.assertTrue({"skill:act_int/SpellOnly", "notable/MinionLine", "notable/TotemLine", "notable/ShiftLine"} <= uids_all)
        self.assertTrue({"asc:Lich/L1", "skill:act_dex/BowHit", "notable/AxeLine"}.isdisjoint(uids_all))

    def test_modcache_blind_env_sh_and_missing_fallback(self):
        lua = "\n".join([
            'c["You count as on Low Life"]={nil,"You count as on Low Life "}',
            'c["Gain Power Charges instead of Frenzy Charges"]={{[1]={name="X",type="FLAG",value=true}},nil}',
            'c["Hits do not remove Shock"]={{[1]={name="X",type="FLAG",value=true}},"do not remove "}',
        ])
        entities = [
            E("unique:helmet/Blind1", "You count as on Low Life"),
            E("unique:ring/PartialBlind", "Hits do not remove Shock"),
            E("keystone/Parsed1", "Gain Power Charges instead of Frenzy Charges"),
            E("skill:act_dex/GemLine", "You count as on Low Life", types=["Attack"]),
        ]
        with tempfile.TemporaryDirectory() as tmp:
            tpath = pathlib.Path(tmp)
            mc = tpath / "ModCache.lua"
            mc.write_text(lua, encoding="utf-8")
            res = find_loopholes(entities, modcache_path=mc)
            by_u = {r["uid"]: r["blind"] for rows in res["groups"].values() for r in rows}
            self.assertTrue(res["modcache"]["available"])
            self.assertEqual(by_u, {"unique:helmet/Blind1": True, "unique:ring/PartialBlind": True,
                                    "keystone/Parsed1": False, "skill:act_dex/GemLine": None})
            (tpath / "env.sh").write_text(f"export POB_DIR={tpath / 'pob'}\n", encoding="utf-8")
            with patch.dict(os.environ, {}, clear=False):
                os.environ.pop("POB_DIR", None)
                self.assertEqual(_detect_pob_dir(tpath), tpath / "pob")
                res_miss = find_loopholes(entities, modcache_path=ROOT / "missing.lua")
                self.assertFalse(res_miss["modcache"]["available"])
                self.assertTrue(all(r["blind"] is None for rows in res_miss["groups"].values() for r in rows))

    def test_cli_and_determinism(self):
        entities = [
            E("asc:Knight/K1", "You count as on Low Life"),
            E("unique:sword/S1", "Hits do not remove the Parried Debuff while in your Main Hand"),
        ]
        r1 = find_loopholes(entities, weapon="sword", cls="Duelist", modcache_path=ROOT / "missing.lua")
        self.assertEqual(r1, find_loopholes(list(reversed(entities)), weapon="sword", cls="Duelist", modcache_path=ROOT / "missing.lua"))
        with tempfile.TemporaryDirectory() as tmp:
            db_path = pathlib.Path(tmp) / "t.db"
            _make_db(entities, db_path)
            p = subprocess.run([sys.executable, "-m", "scout", "--db", str(db_path), "--no-ladder",
                                "search", '{"view":"loopholes","weapon":"sword","class":"Duelist","limit":20}'],
                               capture_output=True, text=True, cwd=ROOT, timeout=30)
            self.assertEqual(p.returncode, 0, p.stderr)
            out = json.loads(p.stdout)
            self.assertEqual((out["label"], out["total"]), (UNVERIFIED, 2))

    @unittest.skipUnless(ENTITIES_PATH.is_file(), "data/entities.json not installed")
    def test_real_data_recall_size_speed_and_no_catalogue_names(self):
        data = json.loads(ENTITIES_PATH.read_text(encoding="utf-8"))
        src = LOOPHOLES_SRC.read_text(encoding="utf-8")
        multi = sorted({e["name"] for e in data if isinstance(e.get("name"), str) and len(e["name"].split()) > 1})
        self.assertEqual([], [n for n in multi if re.search(r"\b" + re.escape(n) + r"\b", src)])

        t0 = time.perf_counter()
        res = find_loopholes(data, weapon="sword", cls="Duelist")
        self.assertLess(time.perf_counter() - t0, 5.0)
        self.assertEqual(res, find_loopholes(data, weapon="sword", cls="Duelist"))
        self.assertLess(len(json.dumps(res, ensure_ascii=False, separators=(",", ":")).encode()), 48_000)
        by_uid = {e["uid"]: e for e in data}
        returned = {(r["uid"], r["quote"]) for rows in res["groups"].values() for r in rows}
        for uid, q in returned:
            self.assertTrue(quote_is_verbatim(by_uid[uid], q))

        _, wts = _resolve_weapon("sword")
        fams = frozenset(f for f, s in _WEAPON_FAMILIES.items() if wts and not wts.isdisjoint(s))
        ascs = _resolve_ascs(data, "Duelist", None)
        cleaned = collapse_duplicate_variants(collapse_support_tiers(sorted(data, key=lambda e: e["uid"])), "")
        granters: dict[str, set[str]] = {}
        for e in cleaned:
            for line in e.get("text") or ():
                if isinstance(line, str) and "grants skill" in line.lower() and (m := _GRANTS_RE.search(line)):
                    granters.setdefault(m.group(1).strip().lower(), set()).add(e["kind"])
        fskills = frozenset(s for s, ks in granters.items() if ks and all(k.startswith("asc:") for k in ks) and ks.isdisjoint({f"asc:{a}" for a in ascs}))
        missed = [
            (e["uid"], sent)
            for e in cleaned if entity_passes(e, ascs, fskills, wts, True, False)
            for line in e.get("text") or () if isinstance(line, str)
            for sent in (s.strip() for s in _SENT_SPLIT_RE.split(line) if s.strip())
            if sentence_passes(sent, wts, fams, True, False) and RECALL_RE.search(sent) and not _CANNOT_SUPPORT_RE.search(sent)
            and (e["uid"], sent) not in returned
        ]
        self.assertEqual([], missed)


if __name__ == "__main__":
    unittest.main()
