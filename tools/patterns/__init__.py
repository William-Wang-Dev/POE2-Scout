"""Repeatable pattern review tool for poe2-scout."""

from __future__ import annotations

from datetime import date as _date
from pathlib import Path
from typing import Sequence

from .detect import (
    DEFAULT_SHUFFLE_SEED,
    DEFAULT_SHUFFLE_TRIALS,
    ascendancy_half,
    detect_patterns,
    find_catch_quote,
    has_hard_condition,
    run_shuffle_control,
)
from .ledger import load_ledger, save_ledger, update_ledger
from .loader import load_catalog, load_inputs
from .models import (
    Catalog,
    PATTERN_TYPES,
    Pattern,
    PieceObs,
    ReviewResult,
    SCALE_LABELS,
    SCALE_ORDER,
    ShuffleControl,
)
from .report import MAX_PER_TYPE, render_report, write_report


def run_review(
    *,
    db_path: Path | None,
    input_paths: Sequence[Path],
    ledger_path: Path | None = None,
    out_path: Path | None = None,
    review_date: str | None = None,
    shuffle_trials: int = DEFAULT_SHUFFLE_TRIALS,
    shuffle_seed: int = DEFAULT_SHUFFLE_SEED,
) -> tuple[ReviewResult, dict, str]:
    """Run a full pattern review, update ledger, and render report."""
    date_str = review_date or _date.today().isoformat()
    cat = load_catalog(db_path)
    loaded = load_inputs(input_paths, cat)
    notes = list(cat.notes) + list(loaded.notes)

    patterns = detect_patterns(loaded.observations, cat)
    shuffle = run_shuffle_control(
        loaded.observations, cat, trials=shuffle_trials, seed=shuffle_seed
    )

    total_builds = len({o.build for o in loaded.observations})
    total_ascs = len(
        {o.ascendancy for o in loaded.observations if o.ascendancy and o.ascendancy.lower() != "unknown"}
    )
    total_classes = len(
        {o.char_class for o in loaded.observations if o.char_class and o.char_class.lower() != "unknown"}
    )
    seen_scales = {o.scale for o in loaded.observations}
    scales = tuple(
        [s for s in SCALE_ORDER if s in seen_scales]
        + sorted(s for s in seen_scales if s not in SCALE_ORDER)
    )

    ledger = load_ledger(ledger_path)
    updated_ledger, ledger_summary = update_ledger(
        ledger,
        review_date=date_str,
        patterns=patterns,
        shuffle=shuffle,
        total_builds=total_builds,
        total_ascendancies=total_ascs,
    )

    result = ReviewResult(
        date=date_str,
        patterns=patterns,
        shuffle=shuffle,
        total_builds=total_builds,
        total_ascendancies=total_ascs,
        total_classes=total_classes,
        total_observations=len(loaded.observations),
        raw_rows=loaded.raw_rows,
        collapsed_duplicates=loaded.collapsed_duplicates,
        skipped_rows=loaded.skipped_rows,
        notes=notes,
        scales=scales,
        ledger_summary=ledger_summary,
    )
    report_text = render_report(result, max_per_type=MAX_PER_TYPE)

    if ledger_path is not None:
        save_ledger(ledger_path, updated_ledger)
    if out_path is not None:
        write_report(out_path, report_text)

    return result, updated_ledger, report_text


__all__ = [
    "Catalog",
    "PATTERN_TYPES",
    "Pattern",
    "PieceObs",
    "ReviewResult",
    "SCALE_LABELS",
    "SCALE_ORDER",
    "ShuffleControl",
    "ascendancy_half",
    "detect_patterns",
    "find_catch_quote",
    "has_hard_condition",
    "load_catalog",
    "load_inputs",
    "load_ledger",
    "render_report",
    "run_review",
    "run_shuffle_control",
    "save_ledger",
    "update_ledger",
    "write_report",
]
