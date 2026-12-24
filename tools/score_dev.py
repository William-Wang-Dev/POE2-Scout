"""Recall of build-defining pieces on the DEV ascendancies. usage: python3 -m tools.score_dev [min_percent]"""
import json, pathlib, re, sys
from scout.pack import build_pack
R = pathlib.Path(__file__).resolve().parent.parent / "data"
def main(minimum=0):
    D = json.loads((R / "entities.json").read_text(encoding="utf8")); G = json.loads((R / "dev_bench.json").read_text(encoding="utf8"))
    norm = lambda u: re.sub(r" (I|II|III|IV|V)$", "", re.sub(r"#\d+$", "", u)); hit = tot = base = 0
    for g in G:
        P = {norm(e["uid"]) for e in build_pack(D, g["seed"], g["asc"], limit=120)["entities"]}; k = set(g["core_key"])
        hit += len(k & P); tot += len(k); base += g["core_bm25"]
        print(f"{g['asc']:22}{g['skill'][:24]:25}{len(k & P):3}/{len(k):<3} missed: {', '.join(u.split('/',1)[1] for u in sorted(k - P))[:150]}")
    print(f"DEV recall {100*hit/tot:.1f}%  (keyword baseline {100*base/tot:.1f}%)"); return 100 * hit / tot >= float(minimum)
if __name__ == "__main__": sys.exit(0 if main(*sys.argv[1:]) else 1)
