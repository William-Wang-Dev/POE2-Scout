"""Build scout.db: game entities + typed facts + full-text search + ladder builds.
Set SCOUT_DATA to a directory with entities.json, then run python3 -m tools.builddb.
To index ladder snapshots, pass <entities.json> <corpus league dir> <out.db> [snapshot ...].
Ladder builds: PoB Redux build corpus, CC BY 4.0, https://github.com/pobredux/corpus-public"""
import collections, json, os, pathlib, re, sqlite3, sys, xml.etree.ElementTree as ET
from scout.facts import extract_facts
from scout.support import entity_text
SCHEMA = """
pragma user_version = 1;
create table entity(uid text primary key, kind text, name text, text json, raw json);
create index entity_name on entity(name);
create table fact(uid text references entity, actor text, op text, resource text, quote text);
create index fact_res on fact(resource, op);
create virtual table search using fts5(uid unindexed, name, body);
create table build(id text primary key, snapshot text, class text, ascendancy text, level int, league_type text, main_skill text, dps real, ehp real);
create table build_piece(build_id text references build, uid text references entity, primary key(build_id, uid)) without rowid;
create index piece_uid on build_piece(uid);
"""

def insert_entity(db, e):
    uid, kind, name = e["uid"], e["kind"], e["name"]
    db.execute("insert into entity values(?,?,?,?,?)", (
        uid, kind, name, json.dumps(e["text"], ensure_ascii=False), json.dumps(e, ensure_ascii=False),
    ))
    conditions = {row["text"]: row["condition"] for row in e.get("lines", []) if "condition" in row}
    body = "\n".join(f"{line} ({conditions[line]})" if line in conditions else line for line in entity_text(e))
    db.execute("insert into search values(?,?,?)", (uid, name, body))
    db.executemany("insert into fact values(?,?,?,?,?)", (
        (uid, f.actor, f.op, f.resource, f.quote) for f in extract_facts(e)
    ))

def pieces(xml, by):
    root = ET.fromstring(xml); out, miss = set(), collections.Counter()
    for it in root.iter("Item"):
        L = [x.strip() for x in (it.text or "").strip().split("\n")]
        if L and L[0] == "Rarity: UNIQUE":
            u = by["unique"].get(L[1]); (out.add(u) if u else miss.update(["unique " + L[1]]))
    for g in root.iter("Gem"):
        if g.get("enabled") == "false": continue
        u = by["skill"].get(g.get("skillId")) or by["gem"].get(g.get("nameSpec"))
        if u: out.add(u)
        else: miss.update(["gem %s %s" % (g.get("nameSpec"), g.get("skillId"))])
    tree = root.find("Tree"); specs = list(tree.iter("Spec")) if tree is not None else []
    if specs:
        i = int(tree.get("activeSpec") or 1) - 1
        for n in (specs[i if i < len(specs) else 0].get("nodes") or "").split(","):
            if n and int(n) in by["node"]: out.add(by["node"][int(n)])
    return out, miss
def main(ent, league, out, *snaps):
    D = json.load(open(ent, encoding="utf8")); p = pathlib.Path(out); p.unlink(missing_ok=True); db = sqlite3.connect(out); db.executescript(SCHEMA)
    by = dict(unique={}, skill={}, gem={}, node={})
    for e in D:
        insert_entity(db, e)
        if e["kind"].startswith("unique"): by["unique"].setdefault(e["name"], e["uid"])
        if e.get("id"): by["skill"].setdefault(e["id"], e["uid"]); by["gem"].setdefault(e["name"], e["uid"])
        if e.get("node") is not None and not e.get("option"): by["node"].setdefault(e["node"], e["uid"])
    miss = collections.Counter()
    for s in snaps:
        d = pathlib.Path(league) / s
        for b in json.load(open(d / "index.json", encoding="utf8"))["builds"]:
            if b["flags"] or b["duplicateOf"] or b["ascendancy"] == "None" or not re.fullmatch(r"[0-9a-f]+", b["id"]): continue
            ps, m = pieces((d / "builds" / (b["id"] + ".xml")).read_text(encoding="utf8"), by); miss += m; st = b["stats"]
            if db.execute("insert or ignore into build values(?,?,?,?,?,?,?,?,?)", (b["id"], s, b["className"], b["ascendancy"], b["level"], b["leagueType"], b["mainSkill"], st.get("CombinedDPS"), st.get("TotalEHP"))).rowcount:
                db.executemany("insert into build_piece values(?,?)", [(b["id"], u) for u in sorted(ps)])
    db.commit()
    for t in ("entity", "fact", "build", "build_piece"): print(t, db.execute(f"select count(*) from {t}").fetchone()[0])
    print("unmatched top:", miss.most_common(12))
if __name__ == "__main__":
    if len(sys.argv) > 1:
        main(*sys.argv[1:])
    elif directory := os.getenv("SCOUT_DATA"):
        root = pathlib.Path(directory)
        main(root / "entities.json", None, root / "scout.db")
    else:
        sys.exit("Set SCOUT_DATA to the directory containing entities.json.")
