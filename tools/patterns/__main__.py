"""CLI entry point: python3 -m tools.patterns review ..."""

from __future__ import annotations

import argparse
from datetime import date as _date
from pathlib import Path
import sys

from . import run_review
from .detect import DEFAULT_SHUFFLE_TRIALS


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python3 -m tools.patterns",
        description="Repeatable pattern review tool for poe2-scout.",
    )
    sub = parser.add_subparsers(dest="command", required=True)
    rev = sub.add_parser(
        "review",
        help="Analyze search/ablation/piece results, update ledger, and write report.",
    )
    rev.add_argument(
        "--db",
        type=Path,
        default=Path("scout.db"),
        help="Path to scout.db (entity, fact, build tables).",
    )
    rev.add_argument(
        "--inputs",
        type=Path,
        nargs="*",
        default=[],
        help="Input files or directories (pieces.jsonl, c-<id>.json, ablate.jsonl).",
    )
    rev.add_argument(
        "--ledger",
        type=Path,
        required=True,
        help="Path to ledger JSON file.",
    )
    rev.add_argument(
        "--out",
        type=Path,
        required=True,
        help="Path to output Markdown report.",
    )
    rev.add_argument(
        "--date",
        default=None,
        help="Review date in YYYY-MM-DD format (defaults to today).",
    )
    rev.add_argument(
        "--shuffles",
        type=int,
        default=DEFAULT_SHUFFLE_TRIALS,
        help="Number of shuffle-control trials (default: 10).",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command == "review":
        review_date = args.date or _date.today().isoformat()
        if args.shuffles < 0:
            parser.error("--shuffles must be non-negative")
        result, _, _ = run_review(
            db_path=args.db,
            input_paths=args.inputs,
            ledger_path=args.ledger,
            out_path=args.out,
            review_date=review_date,
            shuffle_trials=args.shuffles,
        )
        print(
            f"Pattern review ({result.date}): {len(result.patterns)} patterns "
            f"({sum(1 for p in result.patterns if p.confidence == 'confirmed')} confirmed) "
            f"from {result.total_builds} builds / {result.total_ascendancies} ascendancies -> {args.out}"
        )
        return 0
    return 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
