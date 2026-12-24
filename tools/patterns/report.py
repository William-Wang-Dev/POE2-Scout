"""Plain short English Markdown report for a pattern review."""

from __future__ import annotations

from collections import defaultdict
from pathlib import Path

from .detect import MIN_ASCENDANCIES, MIN_BUILDS
from .models import (
    PATTERN_TYPES,
    Pattern,
    ReviewResult,
    SCALE_HEADINGS,
    SCALE_LABELS,
    SCALE_ORDER,
)

MAX_PER_TYPE = 5

_SECTION_TITLES: dict[str, str] = {
    "value": "1. Value (large median gain with context)",
    "transfer": "2. Transfer (beats expert in >= 60% of builds across >= 3 underused classes, <= 5% DPS/survival loss)",
    "blind_spot": "3. Blind Spots (experts choose often, calculator rates near zero)",
    "trap": "4. Traps (calculator rates high with real cost or hard usage condition)",
    "unexplained": "5. Unexplained (model likes it, experts rarely use it, no catch found in text)",
    "mechanic": "6. Mechanics (resources over-represented among high gains)",
}

_TYPE_LABELS: dict[str, str] = {
    "value": "value",
    "transfer": "transfer",
    "blind_spot": "blind spot",
    "trap": "trap",
    "unexplained": "unexplained",
    "mechanic": "mechanic",
}


def _ordered_scales(scales: set[str]) -> list[str]:
    return [s for s in SCALE_ORDER if s in scales] + sorted(
        s for s in scales if s not in SCALE_ORDER
    )


def _format_bullet(p: Pattern, status: str) -> str:
    bullet = f"- **{p.subject}** [`{p.confidence}`, `{status}`] — {p.summary}."
    if p.quote:
        bullet += f' Catch: "{p.quote}"'
    return bullet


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
    if result.scales:
        scale_names = ", ".join(SCALE_LABELS.get(s, s) for s in result.scales)
        lines.append(
            f"- Scales kept separate (never mixed in one ranking): {scale_names}."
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

        by_scale: dict[str, list[Pattern]] = defaultdict(list)
        for p in items:
            by_scale[p.scale].append(p)
        scales_in_section = _ordered_scales(set(by_scale))

        if len(scales_in_section) == 1:
            sc_items = by_scale[scales_in_section[0]]
            for p in sc_items[:max_per_type]:
                status = status_by_id.get(p.pattern_id, "new")
                lines.append(_format_bullet(p, status))
            if len(sc_items) > max_per_type:
                lines.append(
                    f"- ({len(sc_items) - max_per_type} more passed the bar; capped at {max_per_type} per type.)"
                )
        else:
            for sc in scales_in_section:
                sc_items = by_scale[sc]
                heading = SCALE_HEADINGS.get(sc, sc)
                lines.append("")
                lines.append(f"### {heading}")
                for p in sc_items[:max_per_type]:
                    status = status_by_id.get(p.pattern_id, "new")
                    lines.append(_format_bullet(p, status))
                if len(sc_items) > max_per_type:
                    lines.append(
                        f"- ({len(sc_items) - max_per_type} more passed the bar in this scale; "
                        f"capped at {max_per_type} per scale.)"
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
