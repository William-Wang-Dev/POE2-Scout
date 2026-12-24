"""Protocol metrics: mid-ranks, tie-aware AUC, bootstrap CIs, splits, power, and loss."""

from __future__ import annotations

import math
import random
from collections import defaultdict
from typing import Any, Mapping, Sequence


def is_dev_ascendancy(name: str) -> bool:
    """Protocol split rule: dev ascendancies have sum(map(ord, name)) % 5 >= 2."""
    return sum(map(ord, name)) % 5 >= 2


def matches_split(ascendancy: str, split: str) -> bool:
    """Check whether an ascendancy belongs to split ('dev', 'final', or 'all')."""
    if split == "all":
        return True
    if split == "dev":
        return is_dev_ascendancy(ascendancy)
    if split == "final":
        return not is_dev_ascendancy(ascendancy)
    raise ValueError(f"Unknown split {split!r}; expected 'dev', 'final', or 'all'.")


def is_valid_positive_number(val: Any) -> bool:
    """Return True if val is a finite numeric scalar strictly greater than 0."""
    return (
        isinstance(val, (int, float))
        and not isinstance(val, bool)
        and math.isfinite(val)
        and val > 0.0
    )


def percentile_ranks(values: Sequence[float]) -> list[float]:
    """Compute mid-ranks in (0, 1): (count_less + 0.5 * count_equal) / n."""
    n = len(values)
    if n == 0:
        return []
    order = sorted(range(n), key=lambda i: values[i])
    ranks = [0.0] * n
    i = 0
    while i < n:
        j = i + 1
        vi = values[order[i]]
        while j < n and values[order[j]] == vi:
            j += 1
        # i elements strictly less, (j - i) elements equal
        r = (i + 0.5 * (j - i)) / n
        for k in range(i, j):
            ranks[order[k]] = r
        i = j
    return ranks


def _slice_pairwise_auc(
    targets: Sequence[float],
    scores: Sequence[float],
) -> tuple[float, int]:
    """Return (weighted_concordant_sum, num_comparable_pairs) in O(m log m) with ties = 0.5."""
    m = len(targets)
    if m < 2:
        return 0.0, 0

    uniq_scores = sorted(set(scores))
    score_rank = {s: idx + 1 for idx, s in enumerate(uniq_scores)}
    size = len(uniq_scores)
    bit = [0] * (size + 1)
    exact_cnt = [0] * (size + 1)

    def bit_add(idx: int, delta: int) -> None:
        while idx <= size:
            bit[idx] += delta
            idx += idx & -idx

    def bit_sum(idx: int) -> int:
        total = 0
        while idx > 0:
            total += bit[idx]
            idx -= idx & -idx
        return total

    order = sorted(range(m), key=lambda i: targets[i])
    concordant = 0.0
    n_pairs = 0
    prev_total = 0

    i = 0
    while i < m:
        j = i + 1
        yi = targets[order[i]]
        while j < m and targets[order[j]] == yi:
            j += 1
        # Query all elements in this equal-target group against strictly smaller targets
        if prev_total > 0:
            for k in range(i, j):
                r = score_rank[scores[order[k]]]
                less_s = bit_sum(r - 1)
                eq_s = exact_cnt[r]
                concordant += less_s + 0.5 * eq_s
                n_pairs += prev_total
        # Insert this equal-target group
        for k in range(i, j):
            r = score_rank[scores[order[k]]]
            bit_add(r, 1)
            exact_cnt[r] += 1
            prev_total += 1
        i = j

    return concordant, n_pairs


def pairwise_auc(
    targets: Sequence[float],
    scores: Sequence[float],
    groups: Sequence[Any] | None = None,
) -> tuple[float | None, int]:
    """Pairwise ranking accuracy (AUC) over pairs with target_i != target_j; ties count 0.5.

    If `groups` is provided, only pairs sharing the same non-None group are compared
    (e.g. same-skill pairs within an ascendancy).
    Returns `(None, 0)` when there are no comparable pairs.
    """
    if len(targets) != len(scores):
        raise ValueError("targets and scores must have equal length")
    if len(targets) < 2:
        return None, 0

    if groups is None:
        conc, pairs = _slice_pairwise_auc(targets, scores)
        if pairs == 0:
            return None, 0
        return conc / pairs, pairs

    if len(groups) != len(targets):
        raise ValueError("groups must have same length as targets")

    by_group: dict[Any, list[int]] = defaultdict(list)
    for idx, g in enumerate(groups):
        if g is not None and g != "":
            by_group[g].append(idx)

    total_conc = 0.0
    total_pairs = 0
    for idxs in by_group.values():
        if len(idxs) < 2:
            continue
        sub_y = [targets[i] for i in idxs]
        sub_s = [scores[i] for i in idxs]
        conc, pairs = _slice_pairwise_auc(sub_y, sub_s)
        total_conc += conc
        total_pairs += pairs

    if total_pairs == 0:
        return None, 0
    return total_conc / total_pairs, total_pairs


def _percentile_sorted(sorted_vals: Sequence[float], q: float) -> float:
    """Linear-interpolated percentile at q in [0, 1] from a non-empty sorted sequence."""
    n = len(sorted_vals)
    if n == 1:
        return float(sorted_vals[0])
    pos = q * (n - 1)
    lo = int(math.floor(pos))
    hi = int(math.ceil(pos))
    if lo == hi:
        return float(sorted_vals[lo])
    frac = pos - lo
    return float(sorted_vals[lo] * (1.0 - frac) + sorted_vals[hi] * frac)


def class_bootstrap_ci(
    class_deltas: Sequence[float],
    n_boot: int = 10_000,
    seed: int = 20261224,
) -> dict[str, float] | None:
    """Deterministic class-level bootstrap CI for mean delta across classes.

    Returns None when fewer than 2 classes are available.
    """
    k = len(class_deltas)
    if k < 2:
        return None
    vals = [float(x) for x in class_deltas]
    rng = random.Random(seed)
    boot = []
    inv_k = 1.0 / k
    for _ in range(n_boot):
        s = 0.0
        for _ in range(k):
            s += vals[rng.randrange(k)]
        boot.append(s * inv_k)
    boot.sort()
    return {
        "mean": sum(vals) * inv_k,
        "ci95_low": _percentile_sorted(boot, 0.025),
        "ci95_high": _percentile_sorted(boot, 0.975),
        "ci90_low": _percentile_sorted(boot, 0.05),
        "median": _percentile_sorted(boot, 0.50),
        "n_boot": float(n_boot),
    }


def compute_ascendancy_power(
    records: Sequence[Mapping[str, Any]],
) -> dict[str, dict[str, Any]]:
    """Compute within-ascendancy damage rank, survival rank, power, and proven_strong.

    Each record must provide: id, ascendancy, dps, ehp, phys_hit, ele_hit.
    """
    by_asc: dict[str, list[Mapping[str, Any]]] = defaultdict(list)
    for rec in records:
        by_asc[str(rec["ascendancy"])].append(rec)

    out: dict[str, dict[str, Any]] = {}
    for asc, grp in by_asc.items():
        dmg_r = percentile_ranks([float(r["dps"]) for r in grp])
        ehp_r = percentile_ranks([float(r["ehp"]) for r in grp])
        phys_r = percentile_ranks([float(r["phys_hit"]) for r in grp])
        ele_r = percentile_ranks([float(r["ele_hit"]) for r in grp])
        for i, rec in enumerate(grp):
            surv_r = min(ehp_r[i], phys_r[i], ele_r[i])
            pwr = min(dmg_r[i], surv_r)
            out[str(rec["id"])] = {
                "damage_rank": dmg_r[i],
                "ehp_rank": ehp_r[i],
                "phys_rank": phys_r[i],
                "ele_rank": ele_r[i],
                "survival_rank": surv_r,
                "power": pwr,
                "proven_strong": bool(dmg_r[i] > 0.5 and surv_r > 0.5),
            }
    return out


_LOSS_RATIO_FLOOR = 1e-9
_ABLATE_RATIO_FIELDS = ("dps_ratio", "ehp_ratio", "phys_hit_ratio", "ele_hit_ratio")


def compute_ablation_loss(row: Mapping[str, Any]) -> tuple[float | None, str | None]:
    """Compute Test B ablation loss = max(log drop in damage, log drop in survival).

    Ratio = after / before. Any error or null/invalid ratio is dropped with a reason.
    """
    if row.get("error"):
        return None, "error"

    parsed: dict[str, float] = {}
    for key in _ABLATE_RATIO_FIELDS:
        val = row.get(key)
        if val is None:
            return None, "null_ratio"
        if (
            not isinstance(val, (int, float))
            or isinstance(val, bool)
            or not math.isfinite(val)
            or val < 0.0
        ):
            return None, "invalid_ratio"
        parsed[key] = float(val)

    dmg_drop = -math.log(max(parsed["dps_ratio"], _LOSS_RATIO_FLOOR))
    surv_drop = max(
        -math.log(max(parsed["ehp_ratio"], _LOSS_RATIO_FLOOR)),
        -math.log(max(parsed["phys_hit_ratio"], _LOSS_RATIO_FLOOR)),
        -math.log(max(parsed["ele_hit_ratio"], _LOSS_RATIO_FLOOR)),
    )
    return max(dmg_drop, surv_drop), None


def required_positive_classes(n_classes: int, target_num: int, target_den: int = 10) -> int:
    """Protocol positive-class bar: at least target_num (and target_num/target_den if n > 10)."""
    return int(math.ceil((target_num / target_den) * max(n_classes, target_den)))
