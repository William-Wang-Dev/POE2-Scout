"""Rebuild numeric Dream ranges from a supplied local character directory or manifest."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import math
from pathlib import Path
from subprocess import TimeoutExpired
import sys
from tempfile import NamedTemporaryFile

from scout.dream import LAYERS, REFERENCE
from scout.power import character_source, runtime, xml_path


def ranges(rows):
    cohorts = {}
    for delivery in ("attack", "spell"):
        eligible = sorted((r for r in rows if r["delivery"] == delivery),
                          key=lambda r: r["damage"]["hit_dps"], reverse=True)
        strong = eligible[:math.ceil(len(eligible) / 4)]
        observed = {}
        for layer in LAYERS:
            values = [r["layers"].get(layer) for r in strong]
            values = sorted(max(v) if isinstance(v, list) else v for v in values if v is not None)
            if values:
                observed[layer] = [round(values[math.ceil(p * len(values)) - 1], 6)
                                   for p in (0.1, 0.9)] + [len(values)]
        cohorts[delivery] = dict(n=len(strong), eligible=len(eligible), ranges=observed)
    return dict(n=len(rows), cohorts=cohorts)


def characters(path, exclude_swords=False):
    directory, manifest = character_source(path)
    if manifest is None:
        if directory.is_dir() and not exclude_swords:
            return directory, sorted(p.stem for p in directory.glob("*.xml") if not p.is_symlink())
        raise ValueError("Provide a character directory or a manifest JSON to exclude sword entries.")
    return directory, sorted(Path(row["file"]).stem for row in manifest
                             if not exclude_swords or not row["sword"])


def rebuild(source, workers=2, exclude_swords=False):
    directory, ids = characters(source, exclude_swords)
    runner = runtime()

    def evaluate(build):
        try:
            xml = xml_path(directory, build, "the character directory").read_text(encoding="utf-8")
            row = runner.run(xml=xml, id=build, mode="strict", dream_reference=True)
            if not row:
                return None
            if row.get("error"):
                raise ValueError(row["error"])
            if row.get("delivery") in ("attack", "spell") and row["damage"]["hit_dps"] > 0:
                return row
        except (ValueError, KeyError, OSError, TimeoutExpired) as exc:
            print(f"{build}: {exc}", file=sys.stderr)
        return None

    with ThreadPoolExecutor(max_workers=workers) as pool:
        return ranges([row for row in pool.map(evaluate, ids) if row is not None])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--characters", type=Path, required=True)
    parser.add_argument("--out", type=Path, default=REFERENCE)
    parser.add_argument("--workers", type=int, choices=range(1, 5), default=2)
    parser.add_argument("--exclude-swords", action="store_true", help="Exclude sword entries from a manifest")
    args = parser.parse_args()
    data = rebuild(args.characters, args.workers, args.exclude_swords)
    with NamedTemporaryFile(dir=args.out.parent, mode="w", encoding="utf-8", delete=False) as out:
        json.dump(data, out, indent=2)
        out.write("\n")
    Path(out.name).replace(args.out)


if __name__ == "__main__":
    main()
