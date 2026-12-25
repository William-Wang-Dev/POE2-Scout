"""Aggregate seeds within builds, then bootstrap whole builds, paired."""
from collections import defaultdict
import json
import math
from random import Random
from statistics import fmean

from .methods import METHODS, CHECKPOINTS


def lower_bound(builds, statistic, draws=10000):
    if len(builds) < 2:
        return math.nan
    rng = Random(20261224)
    samples = sorted(statistic(rng.choices(builds, k=len(builds))) for _ in range(draws))
    return samples[int(.025 * draws)]


def verdict(ok):
    return "PASS" if ok else "FAIL"


def means(row, n):
    grouped = defaultdict(list)
    for run in row["runs"]:
        curve = run["curve"]
        grouped[run["method"]].append(curve[n] if n in curve else curve[str(n)])
    return {method: {k: fmean(point[k] for point in points)
                     for k in ("ratio", "reached", "recovered")}
            for method, points in grouped.items()}


def comparison(values, reference):
    diffs = [a-b for a, b in zip(values, reference, strict=True)]
    return fmean(diffs), lower_bound(diffs, fmean)


def report_c(rows):
    (budget, seeds), = {tuple(row["settings"]) for row in rows}
    full = len(rows) == 40 and seeds == 5 and budget >= 1000
    print(f"C  {len(rows)}/40 builds, budget {budget}, seeds {seeds}",
          "" if full else "(partial, no protocol verdict)")
    print("Mean of seed metrics per build. Reach counts damage ratios >= 95%.")
    print("method      evals   ratio   reach   recovered   exhausted runs")
    checkpoints = [n for n in CHECKPOINTS if n <= budget]
    if budget < 1000 and budget not in checkpoints:
        checkpoints.append(budget)
    for n in checkpoints:
        builds = [means(row, n) for row in rows]
        for method in METHODS:
            ratio, reach, recovered = (fmean(b[method][k] for b in builds)
                                       for k in ("ratio", "reached", "recovered"))
            runs = [r for row in rows for r in row["runs"] if r["method"] == method]
            early = sum(r["exhausted"] and r["evaluations"] < n for r in runs)
            print(f"{method:10} {n:6} {ratio:7.3f} {reach:7.1%} {recovered:10.1%}   {early}/{len(runs)}")
    if 1000 not in checkpoints:
        print("1000-evaluation conditions unavailable")
        return
    rates = {m: [b[m]["reached"] for b in builds] for m in METHODS}
    passed = False
    for method, values in rates.items():
        delta, low = comparison(values, rates["random"])
        popular, pop_low = comparison(values, rates["popular"])
        checks = [fmean(values) >= .7, delta >= .10 - 1e-12, low > 1e-12]
        passed |= all(checks)
        print(f"{method:10} >=70% {verdict(checks[0])}, vs random {delta:+.2%} >=10pp "
              f"{verdict(checks[1])}, 95% lower {low:+.2%} >0 {verdict(checks[2])}, "
              f"combined {verdict(all(checks))}. vs popular {popular:+.2%} (lower {pop_low:+.2%})")
    if full:
        print("C", verdict(passed))
    print("Review found and expert names and potential drawbacks in each build JSON. "
          "Higher model damage does not establish a better build.")


def counts(matches):
    valid = [(p["linked"]["interaction"], p["unlinked"]["interaction"]) for p in matches]
    valid = [(a, b) for a, b in valid if a is not None and b is not None]
    return (sum(abs(a) >= .03 for a, _ in valid), sum(abs(b) >= .03 for _, b in valid), len(valid))


def relative_rate(builds):
    # Every retained match contributes one pair to each arm.
    a, b, _ = map(sum, zip(*builds))
    return a/b if b else math.inf if a else 0.


def report_d(rows):
    print(f"D  {len(rows)}/60 builds", "" if len(rows) == 60 else "(partial, no protocol verdict)")
    for mode in ("strict", "exported"):
        matches = [row[mode]["matches"] for row in rows]
        builds = [counts(group) for group in matches]
        a, b, n = map(sum, zip(*builds))
        missing = sum(map(len, matches))-n
        if not (a or b):
            print(f"{mode} |I| >= 0.03 linked 0/{n}, unlinked 0/{n}, "
                  f"{missing} undefined matches omitted, ratio undefined (0/0) >=1.5 FAIL, "
                  "95% lower undefined >1 FAIL, combined FAIL")
            continue
        rate = relative_rate(builds)
        low = lower_bound(builds, relative_rate)
        print(f"{mode} |I| >= 0.03 linked {a}/{n} ({a/(n or 1):.2%}), "
              f"unlinked {b}/{n} ({b/(n or 1):.2%}), {missing} undefined matches omitted, "
              f"ratio {rate:.3f} >=1.5 {verdict(rate >= 1.5)}, "
              f"95% lower {low:.3f} >1 {verdict(low > 1)}, "
              f"combined {verdict(rate >= 1.5 and low > 1)}")


def report(directory):
    found = False
    for test in ("c", "d", "e", "f"):
        rows = [json.loads(p.read_text(encoding="utf-8")) for p in sorted(directory.glob(test+"-*.json"))]
        if not rows:
            continue
        found = True
        if test in ("e", "f"):
            from .summary import report_loop
            report_loop(test, rows)
            rows = [row for row in rows if "error" not in row]
            if not rows:
                continue
        else:
            usable = [row for row in rows if "skip" not in row]
            print(f"{len(rows)-len(usable)} ineligible builds")
            if not usable:
                continue
            (report_c if test == "c" else report_d)(usable)
        stats = ([r["timing"] for r in rows] if test != "d" else
                 [r[m]["timing"] for r in usable for m in ("strict", "exported")])
        calls = sum(s["calls"] for s in stats)
        seconds = sum(s["seconds"] for s in stats)
        errors = sum(sum(s["errors"].values()) for s in stats)
        print(f"Warm PoB per worker {calls}/{seconds:.2f}s = {calls/(seconds or 1):.2f}/s, "
              f"{errors} calculation errors, {sum(r['elapsed'] for r in rows):.2f} worker seconds")
    if not found:
        raise ValueError(f"no race results in {directory}")
