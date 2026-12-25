import argparse
from collections import Counter
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from contextlib import closing
import json
import os
from pathlib import Path
import random
import re
import sqlite3
import time

from tools.pobcalc import Entities, METRICS, Runtime
from tools.pobcalc.worker import worker
from tools.power.links import LinkScorer
from tools.power.metrics import compute_ascendancy_power, is_dev_ascendancy, is_valid_positive_number
from .methods import METHODS
from .race import Timed, interactions, rebuild, usage
from .report import means, report


def inputs(args):
    ids = list(dict.fromkeys(args.ids.read_text(encoding="utf-8").split()))
    if not ids or not all(re.fullmatch(r"[a-zA-Z0-9_-]+", i) for i in ids):
        raise ValueError("expected a nonempty dev ID file")
    with closing(sqlite3.connect(args.db.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        meta = {}
        for i in ids:
            row = db.execute("SELECT ascendancy, level FROM build WHERE id=?", (i,)).fetchone()
            if not row or is_dev_ascendancy(row[0]) == (getattr(args, "split", "dev") == "final"):
                raise ValueError("ID missing from scout.db or outside the chosen split")
            meta[i] = row
        entities = [json.loads(raw) for raw, in db.execute("SELECT raw FROM entity ORDER BY rowid")]
    strict = {}
    unresolved = set()
    with args.base.open(encoding="utf-8") as f:
        for line in f:
            match = re.search(r'"id"\s*:\s*"([^"]+)"', line)
            if not match or match[1] not in meta:
                continue
            r = json.loads(line)
            asc, level = meta[r["id"]]
            if r.get("error") or not all(is_valid_positive_number(r.get(k)) for k in METRICS):
                unresolved.add(r["id"])
            elif r["mode"] == "strict" and level >= 90:
                strict[r["id"]] = dict(r, ascendancy=asc)
    if args.command in ("c", "e", "f"):
        power = compute_ascendancy_power(list(strict.values()))
        order = sorted(strict, key=lambda i: (not power[i]["proven_strong"], -power[i]["power"], i))
        return [(i, strict[i]["skill"], meta[i][0]) for i in order], entities, meta
    random.Random(0).shuffle(ids)
    return [(i, None, meta[i][0]) for i in ids if i not in unresolved], entities, meta


def save(path, result):
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(result, allow_nan=False, ensure_ascii=False) + "\n", encoding="utf-8")
    temp.replace(path)


def schedule(args, candidates, task):
    # Reserve both a build slot and a skill slot until PoB confirms eligibility.
    # An ineligible build releases both. Reconsider deferred IDs in rank order.
    limit = min(args.limit, 40 if args.command == "c" else 60)
    occupied = Counter()
    pending = {}
    done = set()
    with ThreadPoolExecutor(args.jobs) as executor:
        while True:
            for i, skill, asc in candidates:
                if sum(occupied.values()) >= limit or len(pending) >= args.jobs:
                    break
                if i in done or (skill and occupied[skill] >= 3):
                    continue
                done.add(i)
                path = args.out / f"{args.command}-{i}.json"
                if path.exists():
                    row = json.loads(path.read_text(encoding="utf-8"))
                    if row["settings"] != [args.budget, args.seeds]:
                        raise ValueError("resume requires the same budget and seeds")
                    if "skip" not in row:
                        occupied[skill] += 1
                    continue
                occupied[skill] += 1
                pending[executor.submit(task, i, skill, asc)] = (path, skill)
            if not pending:
                break
            for future in wait(pending, return_when=FIRST_COMPLETED).done:
                path, skill = pending.pop(future)
                result = future.result()
                if "skip" in result:
                    occupied[skill] -= 1
                save(path, result)
                print(path.stem, result.get("skip", "complete"), round(result["elapsed"], 2), "s", flush=True)


def run(args):
    if args.command in ("e", "f"):
        from .experiment import execute
        return execute(args, inputs(args), save)
    candidates, raw, meta = inputs(args)
    entities = Entities(args.db)
    runtime = Runtime(args.pob_dir, args.luajit, args.runtime)
    catalog = {e["id"]: e for e in raw if e["kind"].startswith("support:")}

    def xml(i):
        return (args.builds / (i + ".xml")).read_text(encoding="utf-8")

    if args.command == "c":
        # Usage is observable even when the calculator couldn't resolve DPS.
        known = {i: asc for i, (asc, _) in meta.items()}
        if args.usage_ids:
            with closing(sqlite3.connect(args.db.resolve().as_uri() + "?mode=ro", uri=True)) as db:
                known = {i: db.execute("SELECT ascendancy FROM build WHERE id=?", (i,)).fetchone()[0]
                         for i in args.usage_ids.read_text(encoding="utf-8").split()}
        records = [(asc, usage(xml(i), catalog)) for i, asc in known.items()]
        model = None if args.penalty is None else dict(penalty=args.penalty, trust=args.trust)
    else:
        scorer = LinkScorer(raw)

    def task(i, skill, asc):
        start = time.perf_counter()
        result = dict(id=i, test=args.command, settings=[args.budget, args.seeds])
        data = xml(i)
        if args.command == "c":
            with worker(runtime, data, i, "strict", entities, sorted(catalog)) as (info, channel):
                if skill != info["base"]["skill"]:
                    raise ValueError(f"{i}: strict skill changed since base measurement")
                ask = Timed(channel)
                result.update(rebuild(info, ask, catalog, records, asc, args.budget, args.seeds,
                                      args.methods.split(","), model))
                result.update(skill=skill, timing=ask.stats())
                if "runs" in result:
                    result["means"] = {n: means(result, n) for n in result["runs"][0]["curve"]}
        else:
            for mode in ("strict", "exported"):
                with worker(runtime, data, i, mode, entities) as (info, channel):
                    ask = Timed(channel)
                    result[mode] = interactions(info, ask, entities.kinds, scorer, i)
                    result[mode]["timing"] = ask.stats()
        return dict(result, elapsed=time.perf_counter()-start)

    args.out.mkdir(parents=True, exist_ok=True)
    schedule(args, candidates, task)


def main():
    parser = argparse.ArgumentParser(description="Frozen dev search race")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("report").add_argument("out", type=Path)
    commands.add_parser("tune-e").add_argument("out", type=Path)
    commands.add_parser("tune-f").add_argument("dirs", nargs="+", type=Path)
    for name in ("c", "d", "e", "f"):
        sub = commands.add_parser(name)
        for option in ("builds", "ids", "base", "db", "out"):
            sub.add_argument("--"+option, type=Path, required=True)
        for option, default in dict(limit={"c": 40, "d": 60}.get(name, 10**9), budget=1000, seeds=5, jobs=7).items():
            sub.add_argument("--"+option, type=int, default=default)
        if name == "c":
            sub.add_argument("--methods", default=",".join(METHODS))
        elif name in ("e", "f"):
            from .loop3 import METHODS as LOOP_METHODS
            sub.add_argument("--methods", default=",".join(LOOP_METHODS[name]))
        if name != "d":
            sub.add_argument("--split", choices=["dev", "final"], default="dev")
            sub.add_argument("--penalty", type=float, help="turns on model 2")
            sub.add_argument("--trust", type=float, default=0)
            sub.add_argument("--usage-ids", type=Path)
        sub.add_argument("--runtime", choices=["native", "podman"], default="native")
        sub.add_argument("--pob-dir", type=Path, default=os.getenv("POB_DIR"))
        sub.add_argument("--luajit", default=os.getenv("POB_LUAJIT", "luajit"))
    args = parser.parse_args()
    if args.command.startswith("tune-"):
        from .summary import tune_e, tune_f
        return tune_e(args.out) if args.command == "tune-e" else tune_f(args.dirs)
    if args.command in ("e", "f"):
        from .loop3 import PENALTIES, TRUSTS
        args.methods = args.methods.split(",")
        if not set(args.methods) <= set(LOOP_METHODS[args.command]) or len(set(args.methods)) != len(args.methods):
            parser.error("invalid methods")
        if args.penalty is None:
            args.penalty = 0.
        if args.penalty not in PENALTIES or args.trust not in TRUSTS:
            parser.error("use the frozen penalty and trust grid")
    if args.command == "report":
        report(args.out)
        return
    if not args.pob_dir or args.out.resolve().is_relative_to(args.pob_dir.resolve()):
        parser.error("set POB_DIR and choose an output directory outside PoB")
    if min(args.limit, args.budget, args.seeds, args.jobs) < 1:
        parser.error("numeric options must be positive")
    run(args)


if __name__ == "__main__":
    main()
