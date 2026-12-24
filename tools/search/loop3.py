"""Experiment side of the loop 3 boundary."""
from collections import Counter
from itertools import combinations
from math import log, inf
from random import Random
import re
from xml.etree import ElementTree as ET

from .paths import rank, search_tree, Tree
from .race import HARD, TRADE, utility

METHODS = {"e": ("random", "popular", "model1", "model2"),
           "f": ("random", "popular", "greedy", "local", "model2")}
PENALTIES = (0., .05, .1, .2)
TRUSTS = (0., .01, .03, .1)
EXTRA = re.compile(r"\b(?:cannot (?:gain|recover|regenerate|leech|block|evade|use|deal)|"
                   r"no (?:life|mana|energy shield) regeneration|lose (?:\d+%? (?:of |life|mana)|all )|"
                   r"you take \d+% of damage from blocked hits|deal no|you have no elemental resistances)\b", re.I)


def usage(xml):
    root = ET.fromstring(xml)
    items = root.find("Items")
    equipped = {}
    if items is not None:
        names = {}
        for item in items.findall("Item"):
            lines = (item.text or "").strip().splitlines()
            if len(lines) > 1 and lines[0].strip() in ("Rarity: UNIQUE", "Rarity: RELIC"):
                names[item.get("id")] = lines[1].strip()
        active = items.find(f"""ItemSet[@id='{items.get("activeItemSet", "1")}']""")
        for slot in (items if active is None else active).findall("Slot"):
            if slot.get("itemId") in names:
                equipped[slot.get("name")] = names[slot.get("itemId")]
    tree = root.find("Tree")
    nodes = set()
    if tree is not None and tree.findall("Spec"):
        spec = tree.findall("Spec")[int(tree.get("activeSpec", 1))-1]
        nodes = {int(i) for i in spec.get("nodes", "").split(",") if i}
    return equipped, nodes


def frequencies(records, asc, slot=None):
    others = [data for a, data in records if a != asc]
    if slot is not None:
        return Counter(gear[slot] for gear, _ in others if slot in gear), len(others)
    return Counter(i for _, nodes in others for i in nodes), len(others)


def features(entity, count, total):
    text = " ".join(entity["text"])
    return dict(count=count, log_share=log((count+1)/(total+1)), hard=bool(HARD.search(text)),
                catch=bool(TRADE.search(text) or EXTRA.search(text)))


def costs(method, features, penalty, trust):
    if method == "popular":
        return {i: f["count"] for i, f in features.items()}
    if method == "model2":
        return {i: None if f["hard"] else trust*f["log_share"] - penalty*f["catch"]
                for i, f in features.items()}
    return {}


def survival(row):
    return min(row[k] for k in ("ehp", "phys_hit", "ele_hit"))


def gains(row, base):
    if utility(row) is None or utility(base) is None:
        return dict(gain_u=None, gain_dps=None, gain_survival=None)
    return dict(gain_u=utility(row)-utility(base), gain_dps=log(row["dps"]/base["dps"]),
                gain_survival=log(survival(row)/survival(base)))


def identity(entity):
    return {k: entity[k] for k in ("uid", "kind", "name")}


def rankings(candidates, penalty, trust, seeds, methods=METHODS["e"]):
    values = {c["name"]: c["gain_u"] for c in candidates if c["gain_u"] is not None}
    pool = tuple(sorted(values))
    hints = {c["name"]: c["features"] for c in candidates if c["name"] in values}
    return {method: [rank(method, pool, values.__getitem__, costs(method, hints, penalty, trust), s)
                     for s in range(seeds)] for method in methods}


def slots(ask, catalog, records, asc, penalty, trust, seeds, methods=METHODS["e"]):
    info = ask(uniques=True)
    results = []
    for slot, expert in sorted((info["equipped"] or {}).items()):
        empty = ask(slot=slot)
        standard = ask(slot=slot, unique=expert)
        rows = {expert: standard}
        base = empty
        required = slot.startswith("Weapon ") and empty.get("reason") == "skill"
        eligible = standard.get("legal") and utility(standard) is not None
        if eligible and (required or (utility(empty) is not None and
                                      utility(standard)-utility(empty) >= .03 - 1e-12)):
            for name in info["pool"][slot]:
                if name not in rows:
                    rows[name] = ask(slot=slot, unique=name)
            if required:
                base = min((r for r in rows.values() if r.get("legal") and utility(r) is not None),
                           key=utility)
        counts, total = frequencies(records, asc, slot)
        candidates = []
        for name, row in sorted(rows.items()):
            if not row.get("legal"):
                continue
            kind = "unique:" + info["types"][name]
            entity = catalog.get(name, dict(kind=kind, name=name, uid=kind+"/"+name, text=[]))
            candidates.append(dict(**identity(entity), **gains(row, base), dps=row.get("dps"),
                                   survival=survival(row) if utility(row) is not None else None,
                                   unparsed=row.get("unparsed", []),
                                   features=features({"text": row.get("lines", entity["text"])},
                                                     counts[name], total)))
        qualifies = bool(eligible and utility(base) is not None and utility(standard)-utility(base) >= .03 - 1e-12)
        result = dict(slot=slot, expert=expert, required=required, base=base, candidates=candidates,
                      rejected=Counter(r.get("reason", "error") for r in rows.values() if not r.get("legal")),
                      qualifies=qualifies)
        if qualifies:
            result["rankings"] = rankings(candidates, penalty, trust, seeds, methods)
        results.append(result)
    return dict(slots=results, **({} if any(r["qualifies"] for r in results)
                                  else dict(skip="no qualifying unique")))


def reachable(nodes, allocated, roots):
    """Mirror Lua connected(): only linked nodes can provide a radius grant."""
    seen = set(roots)
    queue = list(roots)
    for i in queue:
        mode = nodes[i]["mode"]
        for j in nodes[i]["links"]:
            if j in allocated and j not in seen and (not mode or nodes[j]["mode"] == mode):
                seen.add(j)
                queue.append(j)
    return seen | {i for i in allocated-seen if seen.intersection(nodes[i].get("providers", ()))}


def removal(nodes, allocated, roots, seed=0, locked=frozenset()):
    """Sample uniformly from feasible sets, independently of any measurement."""
    # Refunding a pre-existing disconnected component cannot be reversed legally.
    if not allocated <= reachable(nodes, allocated, roots):
        return frozenset()
    notable = sorted(i for i in allocated - locked if nodes[i]["edit"] and nodes[i]["kind"] == "Notable")
    choices = [c for n in range(1, 4) for c in combinations(notable, n)]
    Random(seed).shuffle(choices)
    for choice in choices:
        cut = refund(nodes, allocated, roots, choice)
        if 4 <= len(cut) <= 15 and not cut.intersection(locked):
            return cut
    return frozenset()


def refund(nodes, allocated, roots, choice):
    """Prune travel only when it strands no other non-travel allocations."""
    cut = set(choice)
    kept = allocated - cut
    seen = reachable(nodes, kept, roots)
    detached = kept - seen
    if any(not nodes[i]["edit"] or nodes[i]["kind"] != "Normal" for i in detached):
        return frozenset()
    cut |= detached
    # Prune newly dangling travel only. Leave unrelated pre-existing leaves.
    pending = list(cut)
    for i in pending:
        for j in nodes[i]["links"]:
            if (j in seen and nodes[j]["edit"] and nodes[j]["kind"] == "Normal"
                    and sum(k in seen for k in nodes[j]["links"]) <= 1):
                seen.remove(j)
                cut.add(j)
                pending.append(j)
    return frozenset(cut) if seen <= reachable(nodes, allocated-cut, roots) else frozenset()


def remaining(nodes, kept, points, roots=None):
    # Detached allocations granted by a radius cannot seed travel.
    # Alternate class starts are roots even though they cost no allocated point.
    connected = set(roots) if roots is not None else {i for i in kept if nodes[i]["kind"] == "ClassStart"}
    queue = list(connected)
    for i in queue:
        for j in nodes[i]["links"]:
            if j in kept and not nodes[j]["mode"] and j not in connected:
                connected.add(j)
                queue.append(j)
    start = frozenset(connected)
    allowed = start.union(i for i, n in nodes.items() if n["edit"] and i not in kept)
    links = {i: tuple(sorted(j for j in nodes[i]["links"] if j in allowed)) for i in allowed}
    notables = frozenset(i for i in allowed-start if nodes[i]["kind"] == "Notable")
    direct = frozenset(i for i in notables if start.intersection(nodes[i].get("providers", ())))
    return Tree(start, links, notables, points, direct)


def evaluator(ask, base, probes):
    def evaluate(pick):
        if not pick:
            return 0.
        if pick not in probes:
            row = ask(add=sorted(pick))
            if not row.get("legal"):
                raise ValueError(f"invalid tree intervention: {row}")
            probes[pick] = gains(row, base)
        value = probes[pick]["gain_u"]
        return value if value is not None else -inf
    return evaluate


def passives(ask, catalog, records, asc, penalty, trust, seeds, budget, methods=METHODS["f"]):
    tree = ask(tree=True)
    nodes = {int(i): n for i, n in tree["nodes"].items()}
    allocated = frozenset(tree["allocated"])
    cut = removal(nodes, allocated, tree["roots"])
    if not cut:
        return dict(skip="no connected removal")
    pool = remaining(nodes, allocated-cut, len(cut), tree["roots"])
    base = ask(hide=sorted(cut))
    if not base.get("legal") or utility(base) is None:
        return dict(skip="unresolved remaining tree", base=base)
    expert = cut & pool.notables
    counts, total = frequencies(records, asc)
    hints = {i: features({"text": nodes[i].get("stats") or catalog.get(i, {}).get("text", [])},
                         counts[i], total) for i in pool.notables}
    probes = {}
    evaluate = evaluator(ask, base, probes)
    runs = []
    for method in methods:
        prices = costs(method, hints, penalty, trust)
        for seed in range(seeds):
            pick, n = search_tree(method, pool, evaluate, prices, budget, seed)
            runs.append(dict(method=method, seed=seed, evaluations=n, found=sorted(pick),
                             gain=evaluate(pick), recovered=len(pick & expert)/len(expert)))
    # Score the removed allocation through the identical channel after all searches.
    target = evaluate(cut)
    singles = []
    for pick, values in probes.items():
        names = pick & pool.notables
        if len(names) == 1:
            i, = names
            name = nodes[i]["name"]
            entity = catalog.get(i, dict(uid=f"notable/{name}", name=name, kind="notable"))
            gain = values["gain_u"]
            singles.append(dict(node=i, path=sorted(pick), points=len(pick), **identity(entity),
                                unparsed=nodes[i].get("unparsed", []), **values,
                                per_point=gain/len(pick) if gain is not None else None))
    result = dict(cut=sorted(cut), expert=sorted(expert), singles=singles, base=base,
                  target=target if target != -inf else None, runs=runs)
    for run in runs:
        run.update(regained=run["gain"]/target if target > 0 else None,
                   reached=run["gain"] >= .95*target - 1e-12 if target != -inf else False)
    if target == -inf:
        result.update(skip="unresolved expert")
    return result
