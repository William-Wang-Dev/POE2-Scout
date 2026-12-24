import argparse
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
import json
import math
import os
from pathlib import Path
import subprocess

from . import Entities, Runtime, measure


def ids(source, builds):
    if source == "all":
        index = builds.parent / "index.json"
        if index.exists():
            names = [entry["id"] for entry in json.loads(index.read_text())["builds"]]
        else:
            names = sorted(p.stem for p in builds.glob("*.xml"))
    else:
        names = Path(source).read_text().split()
    return list(dict.fromkeys(names))


def completed(path, mode, ablate):
    seen = defaultdict(Counter)
    if path.exists():
        with path.open("rb+") as f:
            while line := f.readline():
                try:
                    row = json.loads(line)
                except ValueError:
                    if line.endswith(b"\n"):
                        raise
                    # Discard only an incomplete final write after interruption.
                    f.truncate(f.tell() - len(line))
                    break
                if ("uid" in row) != ablate:
                    raise ValueError("output belongs to a different command")
                if row["mode"] == mode:
                    seen[row["id"]][row.get("uid")] += 1
                if not line.endswith(b"\n"):
                    f.write(b"\n")
    return seen


def main():
    parser = argparse.ArgumentParser(description="Measure exported builds in headless PoB")
    parser.add_argument("command", choices=["base", "ablate"])
    parser.add_argument("--builds", type=Path, required=True)
    parser.add_argument("--ids", required=True, help="whitespace-separated IDs file or all (base)")
    parser.add_argument("--mode", choices=["strict", "exported"], required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--db", type=Path)
    parser.add_argument("--jobs", type=int, default=1)
    parser.add_argument("--timeout", type=float, default=120, help="seconds per build")
    parser.add_argument("--runtime", choices=["native", "podman"], default="native")
    parser.add_argument("--pob-dir", type=Path, default=os.getenv("POB_DIR"))
    parser.add_argument("--luajit", default=os.getenv("POB_LUAJIT", "luajit"))
    args = parser.parse_args()
    ablate = args.command == "ablate"
    if ablate and (args.mode != "strict" or args.ids == "all" or not args.db):
        parser.error("ablate requires --mode strict, --db and an IDs file")
    if args.jobs < 1 or not math.isfinite(args.timeout) or args.timeout <= 0:
        parser.error("jobs and timeout must be positive")
    if not args.pob_dir or not (args.pob_dir / "src/HeadlessWrapper.lua").is_file():
        parser.error("set POB_DIR or --pob-dir to the PoB checkout")
    if args.out.resolve().is_relative_to(args.pob_dir.resolve()):
        parser.error("output cannot be inside PoB")
    runtime = Runtime(args.pob_dir, args.luajit, args.runtime, args.timeout)
    commit = subprocess.check_output(["git", "-C", args.pob_dir, "rev-parse", "HEAD"], text=True).strip()
    entities = Entities(args.db) if ablate else None
    names = ids(args.ids, args.builds)
    seen = completed(args.out, args.mode, ablate)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("a", encoding="utf-8") as out, ThreadPoolExecutor(args.jobs) as pool:
        futures = [pool.submit(measure, runtime, args.builds, name, args.mode, commit, entities, seen[name])
                   for name in names if None not in seen[name]]
        for future in as_completed(futures):
            for row in future.result():
                out.write(json.dumps(row, allow_nan=False, ensure_ascii=False) + "\n")
            out.flush()


if __name__ == "__main__":
    main()
