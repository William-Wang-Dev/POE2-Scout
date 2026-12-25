"""Loop 3 metrics. Pair before bootstrapping, resample entire builds."""
from collections import defaultdict
from itertools import product
import json
from statistics import fmean

from .loop3 import METHODS, PENALTIES, TRUSTS, rankings
from .report import lower_bound, verdict


def averages(points):
    return {k: fmean(v) if (v := [p[k] for p in points if p[k] is not None]) else None
            for k in points[0]}


def build_metrics(row, tuning=None):
    points = defaultdict(list)
    if row["test"] == "e":
        for slot in row["slots"]:
            if not slot["qualifies"]:
                continue
            orders = slot["rankings"] if tuning is None else rankings(
                slot["candidates"], *tuning, row["settings"]["seeds"])
            for method, runs in orders.items():
                for order in runs:
                    expert = slot["expert"]
                    rank = order.index(expert)+1 if expert in order else None
                    points[method].append(dict(hit5=bool(rank and rank <= 5), mrr=1/rank if rank else 0))
    else:
        for run in row["runs"]:
            points[run["method"]].append({k: run[k] for k in ("regained", "reached", "recovered")})
    return {method: averages(values) for method, values in points.items()}


def metric(test, pairs):
    if test == "f":
        return fmean(v for _, v in pairs)
    groups = defaultdict(list)
    for asc, v in pairs:
        groups[asc].append(v)
    return fmean(map(fmean, groups.values()))


def aggregate(test, builds, method, key):
    values = [(a, m[method][key]) for a, m in builds if m[method][key] is not None]
    return metric(test, values) if values else float("nan")


def checks(test, builds, method, draws=10000):
    e = test == "e"
    key = "hit5" if e else "reached"
    passed = e or aggregate(test, builds, method, key) >= .7 - 1e-12
    details = []
    for ref in (("random", "popular") if e else ("random",)):
        pairs = [(a, m[method][key]-m[ref][key]) for a, m in builds]
        delta = metric(test, pairs)
        low = lower_bound(pairs, lambda sample: metric(test, sample), draws)
        passed &= delta >= (.05 if e else .10) - 1e-12 and low > 1e-12
        details.append(f"vs {ref} {delta:+.2%} (95% lower {low:+.2%})")
    return passed, ", ".join(details)


def consistent(rows):
    settings = rows[0]["settings"]
    if any(row["settings"] != settings for row in rows):
        raise ValueError("mixed experiment settings")
    return settings


def report_loop(test, rows):
    settings = consistent(rows)
    errors = sum("error" in row for row in rows)
    skips = sum("skip" in row for row in rows)
    full = settings["split"] == "final" and len(rows) == settings["population"] and not errors
    complete_methods = set(settings.get("methods", METHODS[test])) == set(METHODS[test])
    full &= complete_methods
    if test == "f":
        full &= settings["budget"] == 1000
    print(test.upper(), settings["split"], f'{len(rows)}/{settings["population"]} builds',
          f'{len(rows)-skips-errors} completed, {skips} skips, {errors} errors,',
          f'penalty {settings["penalty"]:g}, trust {settings["trust"]:g}, seeds {settings["seeds"]}',
          "" if full else "(dev or partial, no protocol verdict)")
    grouped = defaultdict(list)
    for row in rows:
        if "skip" not in row and "error" not in row:
            b = row["ascendancy"], build_metrics(row)
            grouped["overall"].append(b)
            grouped[row["class"]].append(b)
    for group, builds in grouped.items():
        enough = group == "overall" or len(builds) >= 5
        print(group, len(builds), "builds", "" if enough else "(descriptive only, fewer than 5)")
        passed = False
        for method, values in builds[0][1].items():
            print(f"  {method:9}", " ".join(
                f"{k} {aggregate(test, builds, method, k):.3f}" for k in values))
            if complete_methods and enough and (method == "model2" if test == "e" else method != "random"):
                ok, detail = checks(test, builds, method)
                passed |= ok
                print("   ", detail, verdict(ok) if full else "")
        if full and enough:
            print(test.upper(), group, verdict(passed))


def dev_rows(directory, test):
    rows = [json.loads(p.read_text(encoding="utf-8")) for p in sorted(directory.glob(test+"-*.json"))]
    if not rows or consistent(rows)["split"] != "dev":
        raise ValueError("tuning requires dev results")
    usable = [r for r in rows if "skip" not in r and "error" not in r]
    if not usable:
        raise ValueError("no eligible builds")
    return usable


def tune_e(directory):
    rows = dev_rows(directory, "e")
    if len(rows) < 30:
        print(f"WARNING: tune-e has only {len(rows)} eligible dev builds (fewer than 30).")
    scores = {}
    for pair in product(PENALTIES, TRUSTS):
        builds = [(r["ascendancy"], build_metrics(r, pair)) for r in rows]
        scores[pair] = aggregate("e", builds, "model2", "hit5")
        print(*pair, f"hit@5 {scores[pair]:.4f}")
    print("best dev penalty and trust", *max(scores, key=scores.get))


def tune_f(directories):
    scores = {}
    reference = None
    for directory in directories:
        rows = dev_rows(directory, "f")
        settings = rows[0]["settings"]
        cohort = ([(r["id"], r["cut"]) for r in rows],
                  {k: v for k, v in settings.items() if k not in ("penalty", "trust")})
        if reference is not None and reference != cohort:
            raise ValueError("different F cohorts or settings")
        reference = cohort
        builds = [(r["ascendancy"], build_metrics(r)) for r in rows]
        reach, found = (aggregate("f", builds, "model2", k) for k in ("reached", "recovered"))
        pair = settings["penalty"], settings["trust"]
        print(*pair, f"reach {reach:.4f} recovered {found:.4f}")
        if reach >= .7:
            scores[pair] = found
    if scores:
        print("best qualifying dev penalty and trust supplied", *max(sorted(scores), key=scores.get))
    else:
        print("No supplied setting reaches 70%")
