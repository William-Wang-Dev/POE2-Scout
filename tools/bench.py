"""Can the engine find what real ladder builds use? usage: python3 -m tools.bench scout.db [out.json]
Key = pieces in >=40% of builds sharing (ascendancy, main skill) and >=3x more common there than in all other builds.
Ascendancy nodes and the seed are excluded (the tool gets them for free)."""
import collections, json, math, re, sqlite3, sys
from scout.pack import build_pack
def bm25(D, seed, asc, n):
    T = lambda e: re.findall("[a-z]+", " ".join([e["name"] or ""] + e["text"]).lower())
    docs = [(e, collections.Counter(T(e))) for e in D if not e["kind"].startswith("asc:") or e["kind"] == "asc:" + asc]
    df = collections.Counter(w for _, c in docs for w in c); av = sum(sum(c.values()) for _, c in docs) / len(docs); q = set(T(seed))
    s = lambda c: sum(math.log(len(docs) / df[w]) * c[w] * 2.2 / (c[w] + 1.2 * (.25 + .75 * sum(c.values()) / av)) for w in q if c[w])
    return {e["uid"] for e, c in sorted(docs, key=lambda x: (-s(x[1]), x[0]["uid"]))[:n]}
def main(path, out=None, minb=4, n=120):
    db = sqlite3.connect(path); D = [json.loads(r[0]) for r in db.execute("select raw from entity")]; BY = {e["uid"]: e for e in D}
    norm = lambda u: re.sub(r" (I|II|III|IV|V)$", "", re.sub(r"#\d+$", "", u))
    B = {}
    for i, a, m in db.execute("select id,ascendancy,main_skill from build"): B[i] = (a, m, set())
    for i, u in db.execute("select build_id,uid from build_piece"): B[i][2].add(norm(u))
    G = collections.defaultdict(list)
    for i, (a, m, _) in B.items(): G[a, m].append(i)
    tot = collections.Counter(u for _, _, s in B.values() for u in s); popular = [u for u, _ in tot.most_common() if not u.startswith("asc:")][:n]
    granted = {m for e in D for t in e["text"] for m in re.findall(r"Grants Skill: (?:Level \([\d-]+\) )?(.+)", t)}
    # default weapon attacks and PoB pseudo-skills are not choices a player makes
    auto = {norm(e["uid"]) for e in D if e["kind"] == "skill:other" and e["name"] not in granted}
    rows, miss = [], collections.Counter()
    for (a, m), ids in sorted(G.items(), key=lambda x: -len(x[1])):
        seed = next((e for e in D if e["name"] == m and e["kind"].startswith("skill:")), None)
        if len(ids) < minb or not seed: continue
        c = collections.Counter(u for i in ids for u in B[i][2]); k = len(ids); key = set()
        for u, x in c.items():
            if u.startswith("asc:") or u == norm(seed["uid"]): continue
            other = (tot[u] - x) / (len(B) - k)
            if x / k >= .4 and x / k >= 3 * other: key.add(u)
        if len(key) < 3: continue
        try: P = {norm(e["uid"]) for e in build_pack(D, seed["uid"], a, limit=n)["entities"]}
        except ValueError as ex: print("skip", a, m, ex); continue
        W = {norm(u) for u in bm25(D, seed, a, n)}
        core = {u for u in key if u.split(":")[0].split("/")[0] in ("unique", "skill", "keystone")} - auto
        # fixed split: tune on dev, report test. Same ascendancy never appears in both.
        r = dict(split="test" if sum(map(ord, a)) % 5 < 2 else "dev", core=len(core), core_graph=len(core & P), core_bm25=len(core & W), core_popular=len(core & set(popular)), asc=a, skill=m, seed=seed['uid'], core_key=sorted(core), builds=k, key=len(key), graph=len(key & P), bm25=len(key & W), popular=len(key & set(popular)), found=sorted(key & P), missed=sorted(key - P))
        rows.append(r); miss.update(key - P)
    print(f"{'ascendancy':21}{'skill':26}{'n':>3}{'key':>5}{'graph':>7}{'bm25':>6}{'pop':>5}")
    for r in rows: print(f"{r['asc']:21}{r['skill'][:25]:26}{r['builds']:3}{r['key']:5}{r['graph']:7}{r['bm25']:6}{r['popular']:5}")
    for g in ("graph", "bm25", "popular"): print(g, "mean recall %.1f%%" % (100 * sum(r[g] / r["key"] for r in rows) / len(rows)), end=" | ")
    print()
    for sp in ("dev", "test"):
        R = [r for r in rows if r["split"] == sp and r["core"]]
        print(sp, len(R), "groups, build-defining pieces only:", {g: "%.1f%%" % (100 * sum(r["core_" + g] for r in R) / sum(r["core"] for r in R)) for g in ("graph", "bm25", "popular")}, sorted({r["asc"] for r in R}))
    K = collections.defaultdict(lambda: [0, 0])
    for r in rows:
        for u in r["found"]: K[u.split(":")[0].split("/")[0]][0] += 1; K[u.split(":")[0].split("/")[0]][1] += 1
        for u in r["missed"]: K[u.split(":")[0].split("/")[0]][1] += 1
    print("\nby kind found/total:", dict(K)); print("missed most:", miss.most_common(30))
    if out: json.dump(rows, open(out, "w", encoding="utf-8"), indent=1, ensure_ascii=False)
if __name__ == "__main__": main(*sys.argv[1:])
