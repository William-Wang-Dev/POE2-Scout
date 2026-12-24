"""Plain short English Markdown report for a pattern review."""

from __future__ import annotations

from collections import defaultdict
from pathlib import Path

from .detect import MIN_ASCENDANCIES, MIN_BUILDS
from .models import PATTERN_TYPES, Pattern, ReviewResult

MAX_PER_TYPE = 5

_SECTION_TITLES: dict[str, str] = {
    "value": "1. Value (large median gain with context)",
    "transfer": "2. Transfer (strong in >= 3 classes, rarely used by experts there)",
    "blind_spot": "3. Blind Spots (experts choose often, calculator rates near zero)",
    "trap": "4. Traps (calculator rates high, experts rarely use, likely catch)",
    "mechanic": "5. Mechanics (resources over-represented among high gains)",
}

_TYPE_LABELS: dict[str, str] = {
    "value": "value",
    "transfer": "transfer",
    "blind_spot": "blind spot",
    "trap": "trap",
    "mechanic": "mechanic",
}


def render_report(result: ReviewResult, max_per_type: int = MAX_PER_TYPE) -> str:
    lines: list[str] = []
    lines.append(f"# Pattern Review ({result.date})")
    lines.append("")
    lines.append(
        "These findings are Path of Building calculator values, not in-game proof. "
        "Every pattern is untested in game."
    )
    lines.append("")
    lines.append("## Scope and Honesty Checks")
    lines.append(
        f"- Analyzed **{result.total_builds}** builds across "
        f"**{result.total_ascendancies}** ascendancies and **{result.total_classes}** classes "
        f"({result.total_observations} deduplicated build-piece observations; "
        f"{result.collapsed_duplicates} duplicate/near-duplicate rows collapsed, "
        f"{result.skipped_rows} skipped)."
    )
    lines.append(
        f"- Minimum bar: at least {MIN_BUILDS} builds and {MIN_ASCENDANCIES} ascendancies "
        "per pattern (counted by builds and ascendancies, never rows)."
    )
    lines.append(
        "- Split-half check: ascendancies split into two halves by a fixed hash; "
        "`confirmed` holds in both halves, `tentative` holds overall only."
    )
    if result.shuffle.trials > 0:
        shuf_parts = [
            f"{_TYPE_LABELS[t]}: {result.shuffle.expected_total[t]:.1f} "
            f"({result.shuffle.expected_confirmed[t]:.1f} confirmed)"
            for t in PATTERN_TYPES
        ]
        lines.append(
            f"- Shuffle control ({result.shuffle.trials} random permutations — expected "
            f"patterns by pure chance): " + "; ".join(shuf_parts) + "."
        )
    if result.notes:
        lines.append("- Notes: " + "; ".join(result.notes) + ".")

    by_type: dict[str, list[Pattern]] = defaultdict(list)
    for p in result.patterns:
        by_type[p.pattern_type].append(p)

    status_by_id = result.ledger_summary.get("status_by_id") or {}

    for ptype in PATTERN_TYPES:
        lines.append("")
        lines.append(f"## {_SECTION_TITLES[ptype]}")
        items = by_type.get(ptype, [])
        if not items:
            lines.append(
                f"- None met the bar (minimum {MIN_BUILDS} builds and {MIN_ASCENDANCIES} ascendancies)."
            )
            continue

        shown = items[:max_per_type]
        for p in shown:
            status = status_by_id.get(p.pattern_id, "new")
            bullet = f"- **{p.subject}** [`{p.confidence}`, `{status}`] — {p.summary}."
            if p.quote:
                bullet += f' Catch: "{p.quote}"'
            lines.append(bullet)

        if len(items) > max_per_type:
            lines.append(
                f"- ({len(items) - max_per_type} more passed the bar; capped at {max_per_type} per type.)"
            )

    counts = result.ledger_summary.get("counts") or {}
    broken = result.ledger_summary.get("broken_patterns") or []
    lines.append("")
    lines.append("## Ledger Status")
    lines.append(
        f"- New: **{counts.get('new', 0)}** | Holding: **{counts.get('holding', 0)}** "
        f"| Broken: **{counts.get('broken', 0)}**"
    )
    for b in broken[:10]:
        lines.append(
            f"- Broken: **{b.get('subject', b.get('id'))}** (`{b.get('type', '')}`, "
            f"first seen {b.get('first_seen')}, last seen {b.get('last_seen')})."
        )

    return "\n".join(lines) + "\n"


def write_report(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(path)
