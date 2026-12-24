"""CLI for proven-power protocol v1 (Tests A and B).

Usage:
  python3 -m tools.power a --db scout.db --corpus DIR --base base.jsonl --split dev|final|all --out a.json
  python3 -m tools.power b --db scout.db --base base.jsonl --ablate ablate.jsonl --split dev|final|all --out b.json
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Mapping, Sequence

from tools.power.test_a import run_test_a
from tools.power.test_b import run_test_b


def _fmt_num(val: float | None, signed: bool = False) -> str:
    if val is None:
        return "n/a"
    return f"{val:+.4f}" if signed else f"{val:.4f}"


def format_test_a_report(res: Mapping[str, Any]) -> str:
    """Format a compact terminal table for Test A."""
    lines: list[str] = []

    def _emit_mode(title: str, block: Mapping[str, Any]) -> None:
        c = block["counts"]
        m = block["metrics"]
        conds = block["conditions"]
        lines.append(f"=== Test A ({title}, split={block['split']}) -> {block['verdict']} ===")
        lines.append(
            f"Builds: {c['builds_resolved']}/{c['builds_eligible']} resolved "
            f"(unknown={c['builds_unknown']}, clusters={c['clusters']}, "
            f"merged_dups={c['duplicate_clusters_merged']}, classes={c['classes']}, "
            f"ascendancies={c['ascendancies']}, pairs={c['pairs']}, same_skill_pairs={c['same_skill_pairs']})"
        )
        if c["builds_unknown"] or c["unknown_reasons"]:
            reasons = ", ".join(f"{k}={v}" for k, v in c["unknown_reasons"].items()) or "none"
            lines.append(f"Unknown builds: {c['builds_unknown']} ({reasons})")
        lines.append(
            f"AUC: baseline={_fmt_num(m['auc_base'])}  full={_fmt_num(m['auc_full'])}  "
            f"delta={_fmt_num(m['delta'], signed=True)}"
        )
        lines.append(f"{'Condition':<32} {'Value':>14} {'Bar':>12}  Status")
        lines.append("-" * 74)

        c1 = conds["delta_ge_0.03"]
        lines.append(f"{'delta AUC >= 0.03':<32} {_fmt_num(c1['value'], signed=True):>14} {'>= +0.0300':>12}  {c1['status']}")

        c2 = conds["bootstrap_ci95_low_gt_0"]
        lines.append(f"{'class bootstrap 95% low > 0':<32} {_fmt_num(c2['value'], signed=True):>14} {'> 0.0000':>12}  {c2['status']}")

        c3 = conds["positive_classes_ge_7_of_10"]
        pos_str = f"{c3['value']}/{c3['n_classes']}"
        req_str = f">= {c3['required']}"
        lines.append(f"{'positive classes >= 7/10':<32} {pos_str:>14} {req_str:>12}  {c3['status']}")

        c4 = conds["no_eviscerate_positive"]
        lines.append(f"{'without Eviscerate > 0':<32} {_fmt_num(c4['value'], signed=True):>14} {'> 0.0000':>12}  {c4['status']}")

        c5 = conds["same_skill_positive"]
        lines.append(f"{'same-skill pairs > 0':<32} {_fmt_num(c5['value'], signed=True):>14} {'> 0.0000':>12}  {c5['status']}")

    _emit_mode("strict / main", res["main"])
    if res.get("sensitivity", {}).get("exported"):
        lines.append("")
        _emit_mode("exported / sensitivity", res["sensitivity"]["exported"])
    return "\n".join(lines)


def format_test_b_report(res: Mapping[str, Any]) -> str:
    """Format a compact terminal table for Test B."""
    lines: list[str] = []

    def _emit_mode(title: str, block: Mapping[str, Any]) -> None:
        c = block["counts"]
        m = block["metrics"]
        conds = block["conditions"]
        lines.append(f"=== Test B ({title}, split={block['split']}) -> {block['verdict']} ===")
        lines.append(
            f"Builds: {c['builds_used']} used / {c['builds_resolved']} resolved / {c['builds_eligible']} eligible "
            f"(unknown={c['builds_unknown']}, clusters={c['clusters']}, classes={c['classes']}, "
            f"ascendancies={c['ascendancies']}, pairs={c['pairs']})"
        )
        lines.append(
            f"Ablations: {c['ablate_rows_valid']} valid / {c['ablate_rows_total']} total "
            f"(dropped={c['ablate_rows_dropped']})"
        )
        if c["builds_unknown"] or c["unknown_reasons"]:
            reasons = ", ".join(f"{k}={v}" for k, v in c["unknown_reasons"].items()) or "none"
            lines.append(f"Unknown builds: {c['builds_unknown']} ({reasons})")
        lines.append(
            f"AUC: kind_only={_fmt_num(m['auc_kind_only'])}  link+kind={_fmt_num(m['auc_full'])}  "
            f"delta={_fmt_num(m['delta'], signed=True)}  raw_link={_fmt_num(m['auc_raw_link'])}"
        )
        lines.append(f"{'Condition':<32} {'Value':>14} {'Bar':>12}  Status")
        lines.append("-" * 74)

        c1 = conds["auc_ge_0.60"]
        lines.append(f"{'AUC >= 0.60':<32} {_fmt_num(c1['value']):>14} {'>= 0.6000':>12}  {c1['status']}")

        c2 = conds["delta_ge_0.05"]
        lines.append(f"{'delta over kind-only >= 0.05':<32} {_fmt_num(c2['value'], signed=True):>14} {'>= +0.0500':>12}  {c2['status']}")

        c3 = conds["positive_classes_ge_9_of_10"]
        pos_str = f"{c3['value']}/{c3['n_classes']}"
        req_str = f">= {c3['required']}"
        lines.append(f"{'positive classes >= 9/10':<32} {pos_str:>14} {req_str:>12}  {c3['status']}")

    _emit_mode("strict / main", res["main"])
    if res.get("sensitivity", {}).get("exported"):
        lines.append("")
        _emit_mode("exported / sensitivity", res["sensitivity"]["exported"])
    return "\n".join(lines)


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="python3 -m tools.power", description="Proven-power protocol v1 (Tests A and B).")
    sub = p.add_subparsers(dest="cmd", required=True)

    pa = sub.add_parser("a", help="Run Test A (across builds).")
    pa.add_argument("--db", required=True, type=Path, help="Path to scout.db")
    pa.add_argument("--corpus", required=True, type=Path, help="Path to corpus directory")
    pa.add_argument("--base", required=True, type=Path, help="Path to base.jsonl")
    pa.add_argument("--split", choices=("dev", "final", "all"), default="dev", help="Ascendancy split")
    pa.add_argument("--out", required=True, type=Path, help="Output JSON path")
    pa.add_argument("--snapshot", default=None, help="Optional snapshot filter")
    pa.add_argument("--seed", type=int, default=20261224, help="Bootstrap RNG seed")
    pa.add_argument("--n-boot", type=int, default=10_000, help="Bootstrap resamples")

    pb = sub.add_parser("b", help="Run Test B (inside builds).")
    pb.add_argument("--db", required=True, type=Path, help="Path to scout.db")
    pb.add_argument("--base", required=True, type=Path, help="Path to base.jsonl")
    pb.add_argument("--ablate", required=True, type=Path, help="Path to ablate.jsonl")
    pb.add_argument("--split", choices=("dev", "final", "all"), default="dev", help="Ascendancy split")
    pb.add_argument("--out", required=True, type=Path, help="Output JSON path")
    pb.add_argument("--corpus", default=None, type=Path, help="Optional corpus directory for XML support groups & dedup")
    pb.add_argument("--snapshot", default=None, help="Optional snapshot filter")

    return p


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.cmd == "a":
        res = run_test_a(
            db_path=args.db,
            corpus_dir=args.corpus,
            base_path=args.base,
            split=args.split,
            snapshot=args.snapshot,
            seed=args.seed,
            n_boot=args.n_boot,
        )
        report = format_test_a_report(res)
    elif args.cmd == "b":
        res = run_test_b(
            db_path=args.db,
            base_path=args.base,
            ablate_path=args.ablate,
            split=args.split,
            corpus_dir=args.corpus,
            snapshot=args.snapshot,
        )
        report = format_test_b_report(res)
    else:
        raise ValueError(f"Unknown command: {args.cmd}")

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(
        json.dumps(res, indent=2, sort_keys=True, ensure_ascii=False, allow_nan=False) + "\n",
        encoding="utf-8",
    )
    print(report)
    return 0


if __name__ == "__main__":
    sys.exit(main())
