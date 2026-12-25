"""Balanced build selection, atomic resume and pattern export for E/F."""
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextlib import closing
from hashlib import sha256
import json
import re
import sqlite3
import time
from xml.etree.ElementTree import ParseError

from tools.pobcalc import Entities, Runtime
from tools.pobcalc.worker import worker
from tools.power.metrics import is_dev_ascendancy
from .loop3 import slots, passives, usage
from .race import Timed


def balanced(candidates, classes):
    by_skill, by_asc = Counter(), Counter()
    for i, skill, asc in candidates:
        key = classes[i], skill
        if by_skill[key] < 3 and by_asc[asc] < 3:
            by_skill[key] += 1
            by_asc[asc] += 1
            yield i, skill, asc


def patterns(row):
    if "error" in row:
        return
    fields = ("skill", "delivery", "ascendancy", "class", "test")
    common = dict(build=row["id"], **{k: row[k] for k in fields})
    keys = ("uid", "name", "kind", "gain_u", "gain_dps", "gain_survival")
    for slot in row.get("slots", []):
        for c in slot["candidates"]:
            yield dict(common, slot=slot["slot"], points=0, expert=c["name"] == slot["expert"],
                       **{k: c[k] for k in keys})
    for c in row.get("singles", []):
        yield dict(common, slot=None, points=c["points"], expert=c["node"] in row["expert"],
                   **{k: c[k] for k in keys})


def export(directory):
    temp = directory / "pieces.tmp"
    with temp.open("w", encoding="utf-8") as f:
        for path in sorted(directory.glob("[ef]-*.json")):
            for piece in patterns(json.loads(path.read_text(encoding="utf-8"))):
                print(json.dumps(piece, allow_nan=False, ensure_ascii=False), file=f)
    temp.replace(directory / "pieces.jsonl")


def execute(args, inputs, save):
    candidates, raw, meta = inputs
    known = {i: asc for i, (asc, _) in meta.items()}
    with closing(sqlite3.connect(args.db.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        classes = {i: db.execute("SELECT class FROM build WHERE id=?", (i,)).fetchone()[0]
                   for i in meta}
        if args.usage_ids:
            known = {}
            for i in args.usage_ids.read_text(encoding="utf-8").split():
                r = db.execute("SELECT ascendancy FROM build WHERE id=?", (i,)).fetchone()
                if not re.fullmatch(r"[a-zA-Z0-9_-]+", i) or not r or (args.split == "dev" and not is_dev_ascendancy(r[0])):
                    raise ValueError("usage file requires known IDs, dev only on the dev split")
                known[i] = r[0]
    selected = list(balanced(candidates, classes))
    args.out.mkdir(parents=True, exist_ok=True)
    cohort = json.dumps([selected, sorted(known.items())]).encode()
    settings = dict(methods=args.methods, split=args.split, budget=args.budget, seeds=args.seeds, penalty=args.penalty,
                    trust=args.trust, population=len(selected), cohort=sha256(cohort).hexdigest())
    entities = Entities(args.db)
    runtime = Runtime(args.pob_dir, args.luajit, args.runtime)

    def xml(i):
        return (args.builds / (i + ".xml")).read_text(encoding="utf-8")

    # Selected XMLs can also be usage inputs. A bad one must not abort the
    # entire run before its worker even starts.
    records, input_errors = [], {}
    scheduled = {i for i, _, _ in selected[:args.limit]}
    for i, asc in known.items():
        try:
            records.append((asc, usage(xml(i))))
        except (OSError, ParseError, ValueError, IndexError) as exc:
            if i not in scheduled:
                raise
            input_errors[i] = exc
            print(f"Excluding unreadable usage input {i}: {exc}", flush=True)
    if args.command == "e":
        adapter = slots
        options = {}
        catalog = {e["name"]: e for e in raw if e["kind"].startswith("unique:")}
    else:
        adapter = passives
        options = {"budget": args.budget}
        catalog = {e["node"]: e for e in raw if e["kind"] == "notable"}

    def task(i, skill, asc):
        start = time.perf_counter()
        if i in input_errors:
            raise input_errors[i]
        with worker(runtime, xml(i), i, "strict", entities) as (info, channel):
            if info["base"]["skill"] != skill:
                raise ValueError(f"{i}: strict skill changed since base measurement")
            ask = Timed(channel)
            result = adapter(ask, catalog, records, asc, args.penalty, args.trust, args.seeds,
                             methods=args.methods, **options)
            if ask.errors:
                raise ValueError(f"{i}: {ask.errors}")
        return dict(result, test=args.command, id=i, skill=skill, ascendancy=asc,
                    delivery=info["base"]["delivery"], settings=settings, timing=ask.stats(),
                    elapsed=time.perf_counter()-start, **{"class": classes[i]})

    def failure(i, exc):
        return dict(test=args.command, id=i, settings=settings, error=f"{type(exc).__name__}: {exc}")

    pending = {}
    with ThreadPoolExecutor(args.jobs) as executor:
        for i, skill, asc in selected[:args.limit]:
            path = args.out / f"{args.command}-{i}.json"
            if path.exists():
                previous = json.loads(path.read_text(encoding="utf-8"))
                if previous["settings"] != settings:
                    raise ValueError("resume requires the same settings")
                if "error" not in previous:
                    continue
            pending[executor.submit(task, i, skill, asc)] = (path, i)
        for future in as_completed(pending):
            path, i = pending[future]
            try:
                row = future.result()
            except Exception as exc:
                row = failure(i, exc)
            try:
                save(path, row)
            except (TypeError, ValueError) as exc:  # unserializable result
                row = failure(i, exc)
                save(path, row)
            if "error" in row:
                print(path.stem, row["error"], flush=True)
            else:
                print(path.stem, row.get("skip", "complete"), round(row["elapsed"], 2), "s", flush=True)
    export(args.out)
