"""Data structures for the poe2-scout pattern review tool."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


PATTERN_TYPES: tuple[str, ...] = (
    "value",
    "transfer",
    "blind_spot",
    "trap",
    "mechanic",
)

PRODUCE_OPS: frozenset[str] = frozenset({"produce", "inflict", "share"})
PAYOFF_OPS: frozenset[str] = frozenset(
    {"payoff_after", "consume", "scale_per", "raise_max", "gain_from_player"}
)


@dataclass(frozen=True)
class EntityInfo:
    uid: str
    kind: str
    name: str
    text: tuple[str, ...]
    stats: tuple[str, ...] = ()
    types: tuple[str, ...] = ()
    skill_id: str | None = None
    elements: frozenset[str] = frozenset()
    delivery: frozenset[str] = frozenset()


@dataclass(frozen=True)
class FactRecord:
    uid: str
    actor: str
    op: str
    resource: str
    quote: str


@dataclass(frozen=True)
class BuildMeta:
    build_id: str
    char_class: str
    ascendancy: str
    main_skill: str
    level: int = 0


@dataclass
class Catalog:
    entities: dict[str, EntityInfo] = field(default_factory=dict)
    by_skill_id: dict[str, str] = field(default_factory=dict)
    by_name_family: dict[tuple[str, str], str] = field(default_factory=dict)
    by_name: dict[str, str] = field(default_factory=dict)
    facts_by_uid: dict[str, list[FactRecord]] = field(default_factory=dict)
    builds: dict[str, BuildMeta] = field(default_factory=dict)
    # Ladder usage from scout.db (build + build_piece):
    ladder_total_builds: int = 0
    ladder_builds_by_class: dict[str, int] = field(default_factory=dict)
    ladder_piece_builds: dict[str, int] = field(default_factory=dict)
    ladder_piece_by_class: dict[tuple[str, str], int] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class PieceObs:
    """One deduplicated (build, piece) measurement observation."""

    build: str
    uid: str
    name: str
    kind: str
    char_class: str
    ascendancy: str
    skill: str
    delivery: str
    damage_type: str
    slot: str
    points: float | None
    gain_u: float
    gain_dps: float | None
    gain_survival: float | None
    expert: bool
    source: str  # "pieces" | "ablate" | "race"
    pick_rate: float | None = None
    review_quotes: tuple[str, ...] = ()


@dataclass
class LoadResult:
    observations: list[PieceObs]
    raw_rows: int
    collapsed_duplicates: int
    skipped_rows: int
    notes: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class Pattern:
    pattern_id: str
    pattern_type: str
    subject: str
    uid: str | None
    confidence: str  # "confirmed" | "tentative"
    builds: int
    ascendancies: int
    classes: int
    score: float
    summary: str
    quote: str | None = None
    context: dict[str, Any] = field(default_factory=dict)
    metrics: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class ShuffleControl:
    trials: int
    expected_total: dict[str, float]
    expected_confirmed: dict[str, float]


@dataclass
class ReviewResult:
    date: str
    patterns: list[Pattern]
    shuffle: ShuffleControl
    total_builds: int
    total_ascendancies: int
    total_classes: int
    total_observations: int
    raw_rows: int
    collapsed_duplicates: int
    skipped_rows: int
    notes: list[str]
    ledger_summary: dict[str, Any] = field(default_factory=dict)
