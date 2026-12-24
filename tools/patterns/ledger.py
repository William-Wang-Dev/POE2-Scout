"""Append-only pattern ledger with stable IDs and idempotent same-date reviews."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Sequence

from .models import PATTERN_TYPES, Pattern, ShuffleControl

SCHEMA_VERSION = 1


def empty_ledger() -> dict[str, Any]:
    return {
        "schema_version": SCHEMA_VERSION,
        "reviews": [],
        "patterns": {},
    }


def load_ledger(path: Path | None) -> dict[str, Any]:
    if path is None or not path.is_file():
        return empty_ledger()
    text = path.read_text(encoding="utf-8").strip()
    if not text:
        return empty_ledger()
    data = json.loads(text)
    if not isinstance(data, dict):
        raise ValueError(f"Invalid ledger JSON in {path}: expected object")
    data.setdefault("schema_version", SCHEMA_VERSION)
    data.setdefault("reviews", [])
    data.setdefault("patterns", {})
    return data


def save_ledger(path: Path, ledger: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(
        json.dumps(ledger, indent=2, ensure_ascii=False, allow_nan=False) + "\n",
        encoding="utf-8",
    )
    tmp.replace(path)


def update_ledger(
    ledger: dict[str, Any],
    *,
    review_date: str,
    patterns: Sequence[Pattern],
    shuffle: ShuffleControl,
    total_builds: int,
    total_ascendancies: int,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Apply a review to the ledger without deleting prior-date history.

    Re-running on the same date with identical data produces the exact same ledger.
    Returns (updated_ledger, summary_dict).
    """
    existing_patterns: dict[str, dict[str, Any]] = ledger.get("patterns") or {}
    found_by_id: dict[str, Pattern] = {p.pattern_id: p for p in patterns}

    new_patterns: dict[str, dict[str, Any]] = {}
    all_ids = sorted(set(existing_patterns) | set(found_by_id))

    counts = {"new": 0, "holding": 0, "broken": 0}
    newly_broken: list[dict[str, Any]] = []
    status_by_id: dict[str, str] = {}

    for pid in all_ids:
        old = existing_patterns.get(pid)
        cur = found_by_id.get(pid)

        # Keep all history entries from dates other than review_date intact (never delete history).
        prior_hist: list[dict[str, Any]] = []
        if old and isinstance(old.get("history"), list):
            prior_hist = [
                dict(h) for h in old["history"] if isinstance(h, dict) and h.get("date") != review_date
            ]
        prior_present_dates = [h["date"] for h in prior_hist if h.get("present")]
        earlier_present = any(d < review_date for d in prior_present_dates)

        if cur is not None:
            status = "holding" if earlier_present else "new"
            first_seen = (
                min(prior_present_dates + [review_date])
                if prior_present_dates
                else review_date
            )
            last_seen = max(prior_present_dates + [review_date])
            entry = {
                "date": review_date,
                "present": True,
                "status": status,
                "confidence": cur.confidence,
                "scale": cur.scale,
                "builds": cur.builds,
                "ascendancies": cur.ascendancies,
                "classes": cur.classes,
                "metrics": cur.metrics,
            }
            history = sorted(prior_hist + [entry], key=lambda h: str(h.get("date", "")))
            rec = {
                "id": pid,
                "type": cur.pattern_type,
                "scale": cur.scale,
                "subject": cur.subject,
                "uid": cur.uid,
                "first_seen": first_seen,
                "last_seen": last_seen,
                "status": status,
                "confidence": cur.confidence,
                "summary": cur.summary,
                "quote": cur.quote,
                "history": history,
            }
            counts[status] += 1
            status_by_id[pid] = status
            new_patterns[pid] = rec
        else:
            # Previously tracked pattern not present in this review -> broken (never deleted).
            assert old is not None
            first_seen = old.get("first_seen") or (
                min(prior_present_dates) if prior_present_dates else review_date
            )
            last_seen = (
                max(prior_present_dates)
                if prior_present_dates
                else old.get("last_seen", first_seen)
            )
            entry = {
                "date": review_date,
                "present": False,
                "status": "broken",
                "confidence": "none",
                "scale": old.get("scale", ""),
                "builds": 0,
                "ascendancies": 0,
                "classes": 0,
                "metrics": {},
            }
            history = sorted(prior_hist + [entry], key=lambda h: str(h.get("date", "")))
            rec = {
                "id": pid,
                "type": old.get("type", ""),
                "scale": old.get("scale", ""),
                "subject": old.get("subject", pid),
                "uid": old.get("uid"),
                "first_seen": first_seen,
                "last_seen": last_seen,
                "status": "broken",
                "confidence": old.get("confidence", "tentative"),
                "summary": old.get("summary", ""),
                "quote": old.get("quote"),
                "history": history,
            }
            counts["broken"] += 1
            status_by_id[pid] = "broken"
            new_patterns[pid] = rec
            if prior_present_dates:
                newly_broken.append(rec)

    prior_reviews = [
        dict(r)
        for r in (ledger.get("reviews") or ())
        if isinstance(r, dict) and r.get("date") != review_date
    ]
    review_entry = {
        "date": review_date,
        "builds": total_builds,
        "ascendancies": total_ascendancies,
        "patterns_found": len(patterns),
        "confirmed": sum(1 for p in patterns if p.confidence == "confirmed"),
        "tentative": sum(1 for p in patterns if p.confidence != "confirmed"),
        "counts_by_type": {
            t: sum(1 for p in patterns if p.pattern_type == t) for t in PATTERN_TYPES
        },
        "shuffle_control": {
            "trials": shuffle.trials,
            "expected_total": dict(shuffle.expected_total),
            "expected_confirmed": dict(shuffle.expected_confirmed),
        },
    }
    reviews = sorted(prior_reviews + [review_entry], key=lambda r: str(r.get("date", "")))

    updated = {
        "schema_version": SCHEMA_VERSION,
        "reviews": reviews,
        "patterns": new_patterns,
    }
    summary = {
        "counts": counts,
        "status_by_id": status_by_id,
        "broken_patterns": newly_broken,
    }
    return updated, summary
