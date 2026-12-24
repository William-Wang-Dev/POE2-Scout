"""Experiment adapters. Keep labels and review data on this side of the evaluator."""
from collections import Counter, defaultdict
from functools import cache
from itertools import combinations
import math
from random import Random
import re
from time import perf_counter
from xml.etree import ElementTree

from tools.pobcalc import METRICS
from tools.power.metrics import is_valid_positive_number
from .methods import METHODS, Space, search


class Timed:
    def __init__(self, ask):
        self.ask = ask
        self.calls = 0
        self.seconds = 0
        self.errors = Counter()

    def __call__(self, **op):
        start = perf_counter()
        row = self.ask(**op)
        self.seconds += perf_counter() - start
        self.calls += 1
        if row.get("error"):
            self.errors[row["error"]] += 1
        return row

    def stats(self):
        return dict(calls=self.calls, seconds=self.seconds, errors=self.errors)


def usage(xml, catalog):
    """Enabled groups in the active skill set, indexed by skill ID."""
    skills = ElementTree.fromstring(xml).find("Skills")
    groups = defaultdict(set)
    if skills is None:
        return groups
    active = skills.get("activeSkillSet", "1")
    group_set = skills.find(f"SkillSet[@id='{active}']")
    for group in (skills if group_set is None else group_set).findall("Skill"):
        if group.get("enabled") == "false":
            continue
        ids = {g.get("skillId") for g in group.findall("Gem") if g.get("enabled") != "false"}
        supports = ids.intersection(catalog)
        for skill in ids - supports - {None}:
            groups[skill].update(supports)
    return groups


def popularity(records, ascendancy, gem, pool):
    others = [groups for asc, groups in records if asc != ascendancy]
    matches = [groups[gem] for groups in others if gem in groups]
    fallback = len(matches) < 5
    source = [set().union(*g.values()) for g in others] if fallback else matches
    counts = Counter(item for group in source for item in group)
    return sorted(pool, key=lambda x: (-counts[x], x)), len(matches), fallback


def objective(row, unmet, floors):
    if (not row.get("accepted") or not is_valid_positive_number(row.get("dps"))
            or any(row["unmet"][key] > limit for key, limit in unmet.items())
            or any(not is_valid_positive_number(row.get(k)) or row[k] < v
                   for k, v in floors.items())):
        return -math.inf
    return math.log(row["dps"])


def evaluator(ask, unmet, floors):
    # No expert IDs, usage, worker metadata or baseline score. Memoize pure
    # PoB calls across runs; each Run separately charges its first set visit.
    @cache
    def evaluate(items):
        return objective(ask(supports=sorted(items)), unmet, floors)
    return evaluate


DRAWBACK = re.compile(r"\b(cannot|can't|less|no longer|reduced|lose|loses|only|instead|"
                      r"unable|never|prevent\w*|sacrifice\w*|does not|do not|deal no|"
                      r"consume\w*|remov\w*|penalty|costs?)\b", re.I)


def family(name):
    return re.sub(r" (?:I{1,3}|IV|V|VI{1,3}|IX|X)$", "", name)


def review(point, expert, catalog, damage):
    names = [catalog[i]["name"] for i in point["found"]]
    hits = Counter(map(family, names)) & Counter(map(family, expert))
    ratio = math.exp(point["value"]) / damage if names else 0
    warnings = {catalog[i]["name"]: [t for t in catalog[i]["text"] if DRAWBACK.search(t)]
                for i in point["found"]}
    # Allow for the log/exp round trip at exactly the threshold.
    reached = ratio >= .95 or math.isclose(ratio, .95, rel_tol=1e-14)
    point.update(names=names, ratio=ratio, reached=reached, recovered=hits.total()/len(expert),
                 review={k: v for k, v in warnings.items() if v})


HARD = re.compile(r"(?<!skills which )(can only be used (?:after|while|if|when)|cannot be used until|"
                  r"only takes effect if|gain an? [\w ]*requirement)", re.I)
TRADE = re.compile(r"area to be smaller|unable to inflict|cannot inflict|move slower|cost more|"
                   r"cost(?:s|ing)? (?:significantly |much )more", re.I)


def model2(catalog, records, ascendancy, pool, penalty, trust):
    """Loop 2 adjustments per support: None forbids it, else a value added to log damage."""
    groups = [g for asc, by in records if asc != ascendancy for g in by.values() if g]
    counts = Counter(item for g in groups for item in g)
    adjust = {}
    for i in pool:
        text = " ".join(catalog[i]["text"])
        adjust[i] = None if HARD.search(text) else (
            trust * math.log((counts[i] + 1) / (len(groups) + 1)) - penalty * bool(TRADE.search(text)))
    return adjust


def rebuild(info, ask, catalog, records, asc, budget, seeds, methods=METHODS, model=None):
    hidden = info["expert"]
    if not info["socketed"] or len(hidden) < 4:
        return dict(skip="not a socketed damage gem with at least four enabled supports")
    expert = ask(supports=hidden)
    if not all(is_valid_positive_number(expert.get(k)) for k in METRICS):
        raise ValueError(f"unresolved standardized baseline: {expert}")
    pool = tuple(sorted(info["pool"]))
    families = {i: frozenset(info["families"][i]) | {family(catalog[i]["name"])}
                for i in pool}
    space = Space(pool, len(hidden), families)
    ranking, matches, fallback = popularity(records, asc, info["gem"], pool)
    evaluate = evaluator(ask, expert["unmet"], {k: .95*expert[k] for k in METRICS[1:]})
    adjust = {}
    if model:
        adjust = model2(catalog, records, asc, pool, **model)
        pool = tuple(i for i in pool if adjust[i] is not None)
        space = Space(pool, len(hidden), families)
        ranking = [i for i in ranking if adjust[i] is not None]
        plain = evaluate

        def evaluate(items):
            return plain(items) + sum(adjust[i] for i in items)
    runs = []
    for method in methods:
        for seed in range(1 if method == "fixed" else seeds):
            runs.append(search(method, space, evaluate, budget, seed,
                               ranking if method == "popular" else None))
    names = [catalog.get(i, {}).get("name", i) for i in hidden]
    for run in runs:
        for point in run["curve"].values():
            if adjust and point["found"]:  # report real damage, not the adjusted goal
                point["value"] -= sum(adjust[i] for i in point["found"])
            review(point, names, catalog, expert["dps"])
    return dict(expert=names, standardized=expert, original=info["base"], pool=len(pool),
                popular_matches=matches, popular_fallback=fallback, runs=runs)


def matched_pairs(pieces, kinds, scorer, seed):
    bins = defaultdict(lambda: ([], []))
    rng = Random(seed)
    main = {p["uid"] for p in pieces if p["main"]}
    ids = {i: p["uid"] for i, p in enumerate(pieces, 1) if p["uid"] not in main}
    for a, b in combinations(ids, 2):
        x, y = ids[a], ids[b]
        graph = max(scorer.score_components(x, y)["graph"], scorer.score_components(y, x)["graph"])
        key = tuple(sorted((kinds[x], kinds[y])))
        if graph >= 3 or graph == 0:
            bins[key][int(graph == 0)].append((a, b))
    matches = []
    for linked, unlinked in bins.values():
        rng.shuffle(linked)
        rng.shuffle(unlinked)
        matches.extend(zip(linked, unlinked))
    rng.shuffle(matches)
    return matches[:60]


def utility(row):
    if all(is_valid_positive_number(row.get(k)) for k in METRICS):
        return .5 * (math.log(row["dps"]) + math.log(min(row[k] for k in METRICS[1:])))


def interactions(info, ask, kinds, scorer, seed):
    pieces = info["pieces"]
    intact = utility(info["base"])
    if intact is None:
        raise ValueError("unresolved intact utility")

    @cache
    def removed(*indices):
        return utility(ask(remove=indices))

    def pair(a, b):
        x, y, both = removed(a), removed(b), removed(a, b)
        value = None if None in (x, y, both) else both - x - y + intact
        return dict(indices=[a, b], uids=[pieces[i-1]["uid"] for i in (a, b)], interaction=value)

    matches = [dict(linked=pair(*l), unlinked=pair(*u))
               for l, u in matched_pairs(pieces, kinds, scorer, seed)]
    return dict(skill=info["base"]["skill"], matches=matches)
