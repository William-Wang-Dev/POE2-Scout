"""Pattern detection, split-half confirmation, and shuffle control."""

from __future__ import annotations

from collections import Counter, defaultdict
import hashlib
import math
import random
import re
from statistics import median
from typing import Any, Sequence

from .loader import kind_family
from .models import (
    Catalog,
    FactRecord,
    PATTERN_TYPES,
    PAYOFF_OPS,
    PRODUCE_OPS,
    Pattern,
    PieceObs,
    ShuffleControl,
)

MIN_BUILDS = 8
MIN_ASCENDANCIES = 3
MIN_TRANSFER_CLASSES = 3
MIN_HALF_BUILDS = 2
MIN_HALF_ASCENDANCIES = 1
DEFAULT_SHUFFLE_TRIALS = 10
DEFAULT_SHUFFLE_SEED = 20261225

# Prioritized catch-line matchers (inspired by tools/search/race.py HARD/TRADE/DRAWBACK).
_HARD_CATCH_RE = re.compile(
    r"(?<!skills which )(can only be used (?:after|while|if|when)|cannot be used until|"
    r"only takes effect if|gain an? [\w ]*requirement|usage condition)",
    re.I,
)
_TRADE_CATCH_RE = re.compile(
    r"area to be smaller|unable to inflict|cannot inflict|move slower|"
    r"cost(?:s|ing)? (?:significantly |much )?more|draining the life|spend(?:s|ing)? life|"
    r"sacrifice\w*|lose\b[^.;]*\blife\b|take\b[^.;]*\bdamage\b|deal no\b|"
    r"no longer\b|cannot gain\b|cannot recover\b|cannot regenerate\b|"
    r"\bless (?:life|mana|energy shield|attack speed|cast speed|skill speed|area|damage|regeneration)\b",
    re.I,
)
_DRAWBACK_CATCH_RE = re.compile(
    r"\b(cannot|can't|less|no longer|reduced|lose|loses|only|instead|"
    r"unable|never|prevent\w*|sacrifice\w*|does not|do not|deal no|"
    r"consume\w*|remov\w*|penalty|costs?|cooldown|slower|smaller)\b",
    re.I,
)
_SUPPORT_RESTRICTION_PREFIX_RE = re.compile(r"^(?:Cannot Support|Supports\b)", re.I)


def ascendancy_half(ascendancy: str) -> int:
    """Deterministic two-way split of ascendancies using a fixed SHA-256 hash."""
    digest = hashlib.sha256(
        f"poe2-scout-patterns-split-v1:{ascendancy}".encode("utf-8")
    ).digest()
    return digest[0] & 1


def _percentile(sorted_vals: Sequence[float], q: float) -> float:
    n = len(sorted_vals)
    if n == 0:
        return 0.0
    if n == 1:
        return float(sorted_vals[0])
    pos = q * (n - 1)
    lo = int(math.floor(pos))
    hi = int(math.ceil(pos))
    if lo == hi:
        return float(sorted_vals[lo])
    frac = pos - lo
    return float(sorted_vals[lo] * (1.0 - frac) + sorted_vals[hi] * frac)


def _iqr(vals: Sequence[float]) -> float:
    if len(vals) < 2:
        return 0.0
    s = sorted(vals)
    return _percentile(s, 0.75) - _percentile(s, 0.25)


def _mad_sigma(vals: Sequence[float], med: float) -> float:
    if len(vals) < 2:
        return 0.03
    devs = [abs(v - med) for v in vals]
    mad = float(median(devs))
    return max(1.4826 * mad, 0.03)


def _distinct_asc(obs_list: Sequence[PieceObs]) -> set[str]:
    return {o.ascendancy for o in obs_list if o.ascendancy and o.ascendancy.lower() != "unknown"}


def _distinct_classes(obs_list: Sequence[PieceObs]) -> set[str]:
    return {o.char_class for o in obs_list if o.char_class and o.char_class.lower() != "unknown"}


def _split_halves(obs_list: Sequence[PieceObs]) -> tuple[list[PieceObs], list[PieceObs]]:
    h0: list[PieceObs] = []
    h1: list[PieceObs] = []
    for o in obs_list:
        if not o.ascendancy or o.ascendancy.lower() == "unknown":
            continue
        if ascendancy_half(o.ascendancy) == 0:
            h0.append(o)
        else:
            h1.append(o)
    return h0, h1


def _dedup_observations(observations: Sequence[PieceObs]) -> list[PieceObs]:
    """Defensive deduplication to guarantee one observation per (build, uid)."""
    by_key: dict[tuple[str, str], list[PieceObs]] = defaultdict(list)
    for obs in observations:
        if not obs.build or not obs.uid or not math.isfinite(obs.gain_u):
            continue
        by_key[(obs.build, obs.uid)].append(obs)
    if len(by_key) == len(observations):
        return sorted(observations, key=lambda o: (o.build, o.uid))

    out: list[PieceObs] = []
    for key in sorted(by_key):
        grp = by_key[key]
        if len(grp) == 1:
            out.append(grp[0])
            continue
        first = grp[0]
        dps_vals = [o.gain_dps for o in grp if o.gain_dps is not None]
        surv_vals = [o.gain_survival for o in grp if o.gain_survival is not None]
        pts_vals = [o.points for o in grp if o.points is not None]
        pick_vals = [o.pick_rate for o in grp if o.pick_rate is not None]
        out.append(
            PieceObs(
                build=first.build,
                uid=first.uid,
                name=first.name,
                kind=first.kind,
                char_class=first.char_class,
                ascendancy=first.ascendancy,
                skill=first.skill,
                delivery=first.delivery,
                damage_type=first.damage_type,
                slot=first.slot,
                points=float(median(pts_vals)) if pts_vals else None,
                gain_u=float(median(o.gain_u for o in grp)),
                gain_dps=float(median(dps_vals)) if dps_vals else None,
                gain_survival=float(median(surv_vals)) if surv_vals else None,
                expert=any(o.expert for o in grp),
                source=first.source,
                pick_rate=float(median(pick_vals)) if pick_vals else None,
                review_quotes=tuple(sorted({q for o in grp for q in o.review_quotes})),
            )
        )
    return out


def find_catch_quote(
    uid: str,
    cat: Catalog,
    extra_quotes: Sequence[str] = (),
) -> tuple[str | None, int]:
    """Return (verbatim_quote, severity) where severity 3=HARD, 2=TRADE, 1=DRAWBACK, 0=none."""
    ent = cat.entities.get(uid)
    lines: list[str] = []
    if ent:
        lines.extend(ent.text)
    for q in extra_quotes:
        if q and q not in lines:
            lines.append(q)

    best_quote: str | None = None
    best_rank: tuple[int, int] = (0, 0)  # (severity, -len)

    def consider(candidate: str, is_restriction_prefix: bool) -> None:
        nonlocal best_quote, best_rank
        c = candidate.strip()
        if not c:
            return
        if _HARD_CATCH_RE.search(c):
            sev = 4
        elif _TRADE_CATCH_RE.search(c):
            sev = 3
        elif _DRAWBACK_CATCH_RE.search(c):
            sev = 1 if is_restriction_prefix else 2
        else:
            return
        rank = (sev, -len(c))
        if rank > best_rank:
            best_rank = rank
            best_quote = c

    for line in lines:
        s = line.strip()
        if not s:
            continue
        # Split long multi-sentence support descriptions into verbatim sentence substrings.
        sentences = (
            [seg.strip() for seg in re.split(r"(?<=[.!?])\s+", s) if seg.strip()]
            if len(s) > 140
            else [s]
        )
        for seg in sentences:
            is_prefix = bool(_SUPPORT_RESTRICTION_PREFIX_RE.match(seg))
            consider(seg, is_prefix)

    if best_quote is None:
        return None, 0
    # Collapse rank 4->3 (hard), 3->2 (trade), 2/1->1 (drawback)
    sev_map = {4: 3, 3: 2, 2: 1, 1: 1}
    return best_quote, sev_map[best_rank[0]]


def _leave_one_out_bg(
    uid: str,
    family: str,
    all_obs: Sequence[PieceObs],
    by_family: dict[str, list[PieceObs]],
    is_race: bool = False,
) -> tuple[float, float, bool]:
    """Return (bg_median, bg_sigma, has_bg) excluding candidate uid.

    For race files (c-<id>.json), unpicked pool supports (~50-100 per build) are
    not serialized, so recorded rows are top-of-pool selection-truncated; their
    true pool background median is 0.0 (unpicked).
    """
    if is_race:
        return 0.0, 0.06, False
    fam_obs = [o for o in by_family.get(family, ()) if o.uid != uid]
    if len(fam_obs) >= 16 and len({o.uid for o in fam_obs}) >= 4:
        fam_pool = [o.gain_u for o in fam_obs]
        med = float(median(fam_pool))
        return med, _mad_sigma(fam_pool, med), True
    global_obs = [o for o in all_obs if o.uid != uid]
    if len(global_obs) >= 16 and len({o.uid for o in global_obs}) >= 3:
        global_pool = [o.gain_u for o in global_obs]
        med = float(median(global_pool))
        return med, _mad_sigma(global_pool, med), True
    return 0.0, 0.03, False


def _passes_high_gain(
    gains: Sequence[float],
    bg_med: float,
    bg_sigma: float,
    has_bg: bool,
    *,
    min_abs: float = 0.08,
    min_excess: float = 0.04,
    min_z: float = 2.6,
    min_pos_share: float = 0.75,
    pos_floor: float = 0.04,
) -> tuple[bool, float, float]:
    if not gains:
        return False, 0.0, 0.0
    med = float(median(gains))
    eff_floor = max(pos_floor, bg_med + 0.02) if has_bg else pos_floor
    pos_share = sum(1 for g in gains if g >= eff_floor) / len(gains)
    if med < min_abs or pos_share < min_pos_share:
        return False, med, 0.0
    se_med = 1.2533 * bg_sigma / math.sqrt(len(gains))
    if has_bg:
        excess = med - bg_med
        z = excess / se_med if se_med > 0 else 0.0
        ok = excess >= min_excess and z >= min_z
        return ok, med, z
    z = med / se_med if se_med > 0 else 0.0
    return z >= min_z, med, z


def _half_high_gain_ok(
    half_obs: Sequence[PieceObs],
    bg_med: float,
    has_bg: bool,
    *,
    min_abs: float = 0.06,
    min_excess: float = 0.02,
    min_pos_share: float = 0.70,
    pos_floor: float = 0.04,
) -> bool:
    if len(half_obs) < MIN_HALF_BUILDS or len(_distinct_asc(half_obs)) < MIN_HALF_ASCENDANCIES:
        return False
    gains = [o.gain_u for o in half_obs]
    med = float(median(gains))
    eff_floor = max(pos_floor, bg_med + 0.01) if has_bg else pos_floor
    pos_share = sum(1 for g in gains if g >= eff_floor) / len(gains)
    if med < min_abs or pos_share < min_pos_share:
        return False
    if has_bg and med - bg_med < min_excess:
        return False
    return True


def _summarize_context(obs_list: Sequence[PieceObs]) -> tuple[dict[str, Any], str]:
    pos = [o for o in obs_list if o.gain_u > 0.02] or list(obs_list)
    n = len(pos)

    def top_tags(values: Sequence[str]) -> list[tuple[str, int]]:
        cnt = Counter(v for v in values if v and v.lower() != "unknown")
        return sorted(cnt.items(), key=lambda kv: (-kv[1], kv[0]))

    deliveries = top_tags([o.delivery for o in pos])
    damages = top_tags([o.damage_type for o in pos])
    classes = top_tags([o.char_class for o in pos])

    ctx: dict[str, Any] = {
        "delivery": [f"{k} ({v}/{n})" for k, v in deliveries[:3]],
        "damage_type": [f"{k} ({v}/{n})" for k, v in damages[:3]],
        "class": [f"{k} ({v}/{n})" for k, v in classes[:4]],
    }

    parts: list[str] = []
    if deliveries:
        top_d, top_dc = deliveries[0]
        if top_dc / n >= 0.60:
            parts.append(f"delivery={top_d} ({top_dc}/{n})")
        else:
            parts.append("delivery=" + "/".join(k for k, _ in deliveries[:2]))
    if damages:
        top_e, top_ec = damages[0]
        if top_ec / n >= 0.60:
            parts.append(f"damage={top_e} ({top_ec}/{n})")
        else:
            parts.append("damage=" + "/".join(k for k, _ in damages[:2]))
    if classes:
        if len(classes) >= 3 and classes[0][1] / n < 0.60:
            parts.append(f"classes=broad ({len(classes)}: {', '.join(k for k, _ in classes[:3])})")
        else:
            parts.append("classes=" + ", ".join(f"{k} ({v})" for k, v in classes[:3]))

    return ctx, ("; ".join(parts) if parts else "context unspecified")


def _ladder_rate(
    uid: str,
    cat: Catalog,
    char_class: str | None = None,
) -> float | None:
    if char_class:
        denom = cat.ladder_builds_by_class.get(char_class, 0)
        if denom < 5:
            return None
        return cat.ladder_piece_by_class.get((uid, char_class), 0) / denom
    if cat.ladder_total_builds < 20:
        return None
    return cat.ladder_piece_builds.get(uid, 0) / cat.ladder_total_builds


def _log_comb(n: int, k: int) -> float:
    if k < 0 or k > n:
        return -math.inf
    return math.lgamma(n + 1) - math.lgamma(k + 1) - math.lgamma(n - k + 1)


def _fisher_right_tail_p(a: int, b: int, c: int, d: int) -> float:
    """One-sided Fisher's exact test p-value for over-representation in cell (a)."""
    n = a + b + c + d
    r1 = a + b
    c1 = a + c
    if n <= 0 or r1 <= 0 or c1 <= 0:
        return 1.0
    denom = _log_comb(n, r1)
    hi = min(r1, c1)
    if a > hi:
        return 0.0
    total = 0.0
    for k in range(a, hi + 1):
        lp = _log_comb(c1, k) + _log_comb(n - c1, r1 - k) - denom
        total += math.exp(lp)
    return min(1.0, max(0.0, total))


def _detect_traps(
    by_uid: dict[str, list[PieceObs]],
    all_obs: Sequence[PieceObs],
    by_family: dict[str, list[PieceObs]],
    cat: Catalog,
) -> list[Pattern]:
    patterns: list[Pattern] = []
    bg_expert_rate = (
        sum(1 for o in all_obs if o.expert) / len(all_obs) if all_obs else 0.0
    )

    for uid in sorted(by_uid):
        grp = by_uid[uid]
        if len(grp) < MIN_BUILDS:
            continue
        ascs = _distinct_asc(grp)
        if len(ascs) < MIN_ASCENDANCIES:
            continue

        # Must have expert=False evidence showing experts almost never use this piece.
        n_exp = sum(1 for o in grp if o.expert)
        exp_rate = n_exp / len(grp)
        if exp_rate > 0.10 or (len(grp) < 15 and n_exp > 1):
            continue
        # If ladder usage is populated, verify experts rarely use it on ladder too.
        lad_rate = _ladder_rate(uid, cat)
        if lad_rate is not None and lad_rate > 0.03:
            continue

        # Must look like an ignored catch in game text.
        extra_quotes = [q for o in grp for q in o.review_quotes]
        quote, sev = find_catch_quote(uid, cat, extra_quotes)
        if not quote or sev < 1:
            continue

        fam = kind_family(grp[0].kind)
        is_race = all(o.source == "race" for o in grp)
        bg_med, bg_sigma, has_bg = _leave_one_out_bg(uid, fam, all_obs, by_family, is_race=is_race)
        ok, med_gain, z = _passes_high_gain(
            [o.gain_u for o in grp],
            bg_med,
            bg_sigma,
            has_bg,
            min_abs=0.12 if is_race else 0.08,
            min_excess=0.04,
            min_z=2.6,
            min_pos_share=0.75,
            pos_floor=0.08 if is_race else 0.04,
        )
        if not ok:
            continue

        # Split-half confirmation
        h0, h1 = _split_halves(grp)
        confirmed = (
            _half_high_gain_ok(
                h0, bg_med, has_bg, min_abs=0.10 if is_race else 0.06, pos_floor=0.08 if is_race else 0.04
            )
            and _half_high_gain_ok(
                h1, bg_med, has_bg, min_abs=0.10 if is_race else 0.06, pos_floor=0.08 if is_race else 0.04
            )
            and (sum(1 for o in h0 if o.expert) / len(h0) <= 0.10)
            and (sum(1 for o in h1 if o.expert) / len(h1) <= 0.10)
        )

        name = grp[0].name
        classes = _distinct_classes(grp)
        lad_note = f", ladder {lad_rate:.1%}" if lad_rate is not None else ""
        summary = (
            f"calculator median gain {med_gain:+.2f} U across {len(grp)} builds "
            f"({len(ascs)} ascendancies), expert use {n_exp}/{len(grp)} ({exp_rate:.0%}{lad_note})"
        )
        patterns.append(
            Pattern(
                pattern_id=f"trap:{uid}",
                pattern_type="trap",
                subject=name,
                uid=uid,
                confidence="confirmed" if confirmed else "tentative",
                builds=len(grp),
                ascendancies=len(ascs),
                classes=len(classes),
                score=med_gain * math.log1p(len(grp)) * (1.0 + 0.15 * sev),
                summary=summary,
                quote=quote,
                metrics={
                    "median_gain_u": round(med_gain, 4),
                    "z_score": round(z, 2),
                    "expert_builds": n_exp,
                    "expert_rate": round(exp_rate, 4),
                    "bg_expert_rate": round(bg_expert_rate, 4),
                    "catch_severity": sev,
                },
            )
        )
    return patterns


def _detect_transfer(
    by_uid: dict[str, list[PieceObs]],
    all_obs: Sequence[PieceObs],
    by_family: dict[str, list[PieceObs]],
    cat: Catalog,
    trap_uids: set[str],
) -> list[Pattern]:
    patterns: list[Pattern] = []

    for uid in sorted(by_uid):
        grp = by_uid[uid]
        if len(grp) < MIN_BUILDS:
            continue

        # Hard-catch exploits belong in trap, not transfer.
        extra_quotes = [q for o in grp for q in o.review_quotes]
        _, catch_sev = find_catch_quote(uid, cat, extra_quotes)
        if catch_sev >= 3:
            continue

        # Check if piece is a trap (has catch and unused everywhere).
        # Still allow transfer if experts DO use it in some "home" class (real cross-class transfer).
        by_cls: dict[str, list[PieceObs]] = defaultdict(list)
        for o in grp:
            if o.char_class and o.char_class.lower() != "unknown":
                by_cls[o.char_class].append(o)

        if len(by_cls) < MIN_TRANSFER_CLASSES:
            continue

        fam = kind_family(grp[0].kind)
        is_race = all(o.source == "race" for o in grp)
        bg_med, bg_sigma, has_bg = _leave_one_out_bg(uid, fam, all_obs, by_family, is_race=is_race)

        home_classes: list[str] = []
        transfer_classes: list[str] = []
        transfer_obs: list[PieceObs] = []

        for cls_name in sorted(by_cls):
            c_obs = by_cls[cls_name]
            n_exp_c = sum(1 for o in c_obs if o.expert)
            exp_rate_c = n_exp_c / len(c_obs)
            lad_rate_c = _ladder_rate(uid, cat, cls_name)

            if exp_rate_c >= 0.25 or (lad_rate_c is not None and lad_rate_c >= 0.05):
                home_classes.append(cls_name)
                continue

            if len(c_obs) < 2:
                continue
            gains_c = [o.gain_u for o in c_obs]
            med_c = float(median(gains_c))
            p_floor = 0.08 if is_race else 0.02
            pos_c = sum(1 for g in gains_c if g > p_floor) / len(gains_c)
            min_c = 0.12 if is_race else max(0.08, (bg_med + 0.03) if has_bg else 0.08)
            if (
                med_c >= min_c
                and pos_c >= 0.70
                and exp_rate_c <= 0.15
                and (lad_rate_c is None or lad_rate_c <= 0.05)
            ):
                transfer_classes.append(cls_name)
                transfer_obs.extend(c_obs)

        if uid in trap_uids and not home_classes:
            continue

        if len(transfer_classes) < MIN_TRANSFER_CLASSES:
            continue
        if len(transfer_obs) < MIN_BUILDS:
            continue
        ascs = _distinct_asc(transfer_obs)
        if len(ascs) < MIN_ASCENDANCIES:
            continue

        ok, med_gain, z = _passes_high_gain(
            [o.gain_u for o in transfer_obs],
            bg_med,
            bg_sigma,
            has_bg,
            min_abs=0.12 if is_race else 0.08,
            min_excess=0.04,
            min_z=2.6,
            min_pos_share=0.75,
            pos_floor=0.08 if is_race else 0.04,
        )
        if not ok:
            continue

        n_exp = sum(1 for o in transfer_obs if o.expert)
        exp_rate = n_exp / len(transfer_obs)
        if exp_rate > 0.15:
            continue

        h0, h1 = _split_halves(transfer_obs)
        confirmed = (
            _half_high_gain_ok(
                h0, bg_med, has_bg, min_abs=0.10 if is_race else 0.06, pos_floor=0.08 if is_race else 0.04
            )
            and _half_high_gain_ok(
                h1, bg_med, has_bg, min_abs=0.10 if is_race else 0.06, pos_floor=0.08 if is_race else 0.04
            )
            and len(_distinct_classes(h0)) >= 1
            and len(_distinct_classes(h1)) >= 1
            and (sum(1 for o in h0 if o.expert) / len(h0) <= 0.15)
            and (sum(1 for o in h1 if o.expert) / len(h1) <= 0.15)
        )

        name = grp[0].name
        cls_list = ", ".join(transfer_classes[:5])
        home_note = f"; already used by experts in {', '.join(home_classes[:2])}" if home_classes else ""
        summary = (
            f"median gain {med_gain:+.2f} U in {len(transfer_classes)} underused classes "
            f"({cls_list}; {len(transfer_obs)} builds, {len(ascs)} ascendancies), "
            f"expert use {n_exp}/{len(transfer_obs)} ({exp_rate:.0%}){home_note}"
        )
        patterns.append(
            Pattern(
                pattern_id=f"transfer:{uid}",
                pattern_type="transfer",
                subject=name,
                uid=uid,
                confidence="confirmed" if confirmed else "tentative",
                builds=len(transfer_obs),
                ascendancies=len(ascs),
                classes=len(transfer_classes),
                score=med_gain * len(transfer_classes) * math.log1p(len(transfer_obs)),
                summary=summary,
                context={
                    "underused_classes": transfer_classes,
                    "home_classes": home_classes,
                },
                metrics={
                    "median_gain_u": round(med_gain, 4),
                    "z_score": round(z, 2),
                    "expert_builds": n_exp,
                    "expert_rate": round(exp_rate, 4),
                    "underused_class_count": len(transfer_classes),
                },
            )
        )
    return patterns


def _detect_value(
    by_uid: dict[str, list[PieceObs]],
    all_obs: Sequence[PieceObs],
    by_family: dict[str, list[PieceObs]],
    trap_uids: set[str],
) -> list[Pattern]:
    patterns: list[Pattern] = []

    for uid in sorted(by_uid):
        if uid in trap_uids:
            continue
        grp = by_uid[uid]
        if len(grp) < MIN_BUILDS:
            continue
        fam = kind_family(grp[0].kind)
        is_race = all(o.source == "race" for o in grp)
        bg_med, bg_sigma, has_bg = _leave_one_out_bg(uid, fam, all_obs, by_family, is_race=is_race)

        # Try overall piece first; if diluted across contexts, try single delivery or damage slice.
        candidates: list[tuple[str, list[PieceObs]]] = [("", grp)]
        matched_overall = False

        for scope_label, subset in candidates:
            if len(subset) < MIN_BUILDS:
                continue
            ascs = _distinct_asc(subset)
            if len(ascs) < MIN_ASCENDANCIES:
                continue
            ok, med_gain, z = _passes_high_gain(
                [o.gain_u for o in subset],
                bg_med,
                bg_sigma,
                has_bg,
                min_abs=0.12 if is_race else 0.08,
                min_excess=0.04,
                min_z=2.6,
                min_pos_share=0.75,
                pos_floor=0.08 if is_race else 0.04,
            )
            if not ok:
                if not scope_label:
                    # Add context slices only when overall did not pass.
                    by_del: dict[str, list[PieceObs]] = defaultdict(list)
                    by_dmg: dict[str, list[PieceObs]] = defaultdict(list)
                    for o in grp:
                        if o.delivery:
                            by_del[o.delivery].append(o)
                        if o.damage_type:
                            by_dmg[o.damage_type].append(o)
                    for d_key in sorted(by_del):
                        if len(by_del[d_key]) >= MIN_BUILDS:
                            candidates.append((f"delivery={d_key}", by_del[d_key]))
                    for e_key in sorted(by_dmg):
                        if len(by_dmg[e_key]) >= MIN_BUILDS:
                            candidates.append((f"damage={e_key}", by_dmg[e_key]))
                continue

            h0, h1 = _split_halves(subset)
            confirmed = _half_high_gain_ok(
                h0, bg_med, has_bg, min_abs=0.10 if is_race else 0.06, pos_floor=0.08 if is_race else 0.04
            ) and _half_high_gain_ok(
                h1, bg_med, has_bg, min_abs=0.10 if is_race else 0.06, pos_floor=0.08 if is_race else 0.04
            )
            ctx, ctx_text = _summarize_context(subset)
            classes = _distinct_classes(subset)
            pts = [o.gain_u / o.points for o in subset if o.points and o.points > 0]
            pts_note = f" ({median(pts):+.3f} U/pt)" if len(pts) >= len(subset) // 2 and pts else ""
            pid = f"value:{uid}" if not scope_label else f"value:{uid}@{scope_label}"
            subj = grp[0].name if not scope_label else f"{grp[0].name} ({scope_label})"
            summary = (
                f"median gain {med_gain:+.2f} U{pts_note} across {len(subset)} builds "
                f"({len(ascs)} ascendancies, {len(classes)} classes); {ctx_text}"
            )
            patterns.append(
                Pattern(
                    pattern_id=pid,
                    pattern_type="value",
                    subject=subj,
                    uid=uid,
                    confidence="confirmed" if confirmed else "tentative",
                    builds=len(subset),
                    ascendancies=len(ascs),
                    classes=len(classes),
                    score=med_gain * math.log1p(len(subset)),
                    summary=summary,
                    context=ctx,
                    metrics={
                        "median_gain_u": round(med_gain, 4),
                        "z_score": round(z, 2),
                        "positive_share": round(
                            sum(1 for o in subset if o.gain_u > 0.02) / len(subset), 4
                        ),
                    },
                )
            )
            if not scope_label:
                matched_overall = True
                break
            if matched_overall:
                break

    return patterns


def _detect_blind_spots(
    by_uid: dict[str, list[PieceObs]],
    all_obs: Sequence[PieceObs],
    cat: Catalog,
) -> list[Pattern]:
    patterns: list[Pattern] = []
    if not all_obs:
        return patterns

    all_gains_sorted = sorted(o.gain_u for o in all_obs)
    # Guard: if the entire dataset is near-zero everywhere, calculator has no non-zero signal.
    if _percentile(all_gains_sorted, 0.75) < 0.03:
        return patterns

    n_all = len(all_obs)
    n_all_exp = sum(1 for o in all_obs if o.expert)
    bg_exp_rate = n_all_exp / n_all if n_all else 0.0
    all_expert_only = n_all_exp == n_all

    exp_gains_all = [o.gain_u for o in all_obs if o.expert]
    bg_exp_med = float(median(exp_gains_all)) if exp_gains_all else 0.0

    for uid in sorted(by_uid):
        grp = by_uid[uid]
        exp_obs = [o for o in grp if o.expert]
        if len(exp_obs) < MIN_BUILDS:
            continue
        ascs = _distinct_asc(exp_obs)
        if len(ascs) < MIN_ASCENDANCIES:
            continue

        # When both expert=True and expert=False exist, verify experts choose this piece often.
        exp_rate = len(exp_obs) / len(grp)
        if not all_expert_only:
            min_rate = max(0.45, min(0.85, bg_exp_rate + 0.15))
            if exp_rate < min_rate:
                continue
            # Binomial z-score against background expert rate unless overwhelmingly expert-chosen.
            if exp_rate < 0.90 and bg_exp_rate < 0.80:
                se = math.sqrt(max(bg_exp_rate * (1.0 - bg_exp_rate), 1e-4) / len(grp))
                if (exp_rate - bg_exp_rate) / se < 1.65:
                    continue

        gains = [o.gain_u for o in exp_obs]
        med_gain = float(median(gains))
        iqr_val = _iqr(gains)
        near_zero_share = sum(1 for g in gains if -0.025 <= g <= 0.02) / len(gains)

        # Must be tightly near zero, not noisy zero-mean spread.
        if not (-0.02 <= med_gain <= 0.015):
            continue
        if near_zero_share < 0.75 or iqr_val > 0.035:
            continue
        if all_expert_only and bg_exp_med >= 0.04 and med_gain > bg_exp_med - 0.025:
            continue

        # Split-half confirmation on expert observations (and expert rate in each half)
        h0_exp, h1_exp = _split_halves(exp_obs)
        h0_all, h1_all = _split_halves(grp)

        def half_ok(h_exp: list[PieceObs], h_all: list[PieceObs]) -> bool:
            if len(h_exp) < MIN_HALF_BUILDS or len(_distinct_asc(h_exp)) < MIN_HALF_ASCENDANCIES:
                return False
            if not all_expert_only and h_all:
                if len(h_exp) / len(h_all) < max(0.40, bg_exp_rate + 0.05):
                    return False
            hg = [o.gain_u for o in h_exp]
            hmed = float(median(hg))
            hnz = sum(1 for g in hg if -0.025 <= g <= 0.02) / len(hg)
            return (-0.02 <= hmed <= 0.015) and (hnz >= 0.70)

        confirmed = half_ok(h0_exp, h0_all) and half_ok(h1_exp, h1_all)

        name = grp[0].name
        classes = _distinct_classes(exp_obs)
        lad_rate = _ladder_rate(uid, cat)
        lad_note = f", ladder {lad_rate:.1%}" if lad_rate is not None else ""
        if all_expert_only:
            choose_txt = f"used in {len(exp_obs)} expert builds ({len(ascs)} ascendancies{lad_note})"
        else:
            choose_txt = (
                f"chosen by experts in {len(exp_obs)}/{len(grp)} builds "
                f"({exp_rate:.0%}, {len(ascs)} ascendancies{lad_note})"
            )
        summary = (
            f"{choose_txt}, but calculator median gain is {med_gain:+.3f} U (IQR {iqr_val:.3f})"
        )
        patterns.append(
            Pattern(
                pattern_id=f"blind_spot:{uid}",
                pattern_type="blind_spot",
                subject=name,
                uid=uid,
                confidence="confirmed" if confirmed else "tentative",
                builds=len(exp_obs),
                ascendancies=len(ascs),
                classes=len(classes),
                score=len(exp_obs) * (0.5 + exp_rate) * near_zero_share,
                summary=summary,
                metrics={
                    "median_gain_u": round(med_gain, 4),
                    "iqr": round(iqr_val, 4),
                    "near_zero_share": round(near_zero_share, 4),
                    "expert_builds": len(exp_obs),
                    "evaluated_builds": len(grp),
                    "expert_rate": round(exp_rate, 4),
                },
            )
        )
    return patterns


def _uid_mechanic_tags(
    facts_by_uid: dict[str, list[FactRecord]],
) -> dict[str, set[tuple[str, str]]]:
    tags: dict[str, set[tuple[str, str]]] = {}
    for uid, flist in facts_by_uid.items():
        s: set[tuple[str, str]] = set()
        for f in flist:
            if not f.resource:
                continue
            if f.op in PRODUCE_OPS:
                s.add(("produces", f.resource))
            elif f.op in PAYOFF_OPS:
                s.add(("pays_off", f.resource))
        if s:
            tags[uid] = s
    return tags


def _detect_mechanics(
    all_obs: Sequence[PieceObs],
    facts_by_uid: dict[str, list[FactRecord]],
) -> list[Pattern]:
    if not all_obs or not facts_by_uid:
        return []

    uid_tags = _uid_mechanic_tags(facts_by_uid)
    if not uid_tags:
        return []

    gains_sorted = sorted(o.gain_u for o in all_obs)
    bg_med = _percentile(gains_sorted, 0.50)
    p75 = _percentile(gains_sorted, 0.75)
    high_cut = max(0.08, p75)

    def is_high(o: PieceObs, cut: float) -> bool:
        return o.gain_u >= cut and (o.gain_u > bg_med + 0.015 if bg_med >= cut else True)

    high_flags = [is_high(o, high_cut) for o in all_obs]
    n_total = len(all_obs)
    n_high_total = sum(high_flags)
    if n_high_total < MIN_BUILDS:
        high_cut = max(0.05, p75)
        high_flags = [is_high(o, high_cut) for o in all_obs]
        n_high_total = sum(high_flags)
    if n_high_total < MIN_BUILDS or n_high_total == n_total:
        return []

    # Pre-index observations per (role, resource)
    tag_indices: dict[tuple[str, str], list[int]] = defaultdict(list)
    for idx, o in enumerate(all_obs):
        for tag in uid_tags.get(o.uid, ()):
            tag_indices[tag].append(idx)

    # Pre-compute split-half totals for confirmation
    half_total = [0, 0]
    half_high_total = [0, 0]
    obs_half: list[int] = []
    for idx, o in enumerate(all_obs):
        if o.ascendancy and o.ascendancy.lower() != "unknown":
            h = ascendancy_half(o.ascendancy)
            obs_half.append(h)
            half_total[h] += 1
            if high_flags[idx]:
                half_high_total[h] += 1
        else:
            obs_half.append(-1)

    patterns: list[Pattern] = []
    for tag in sorted(tag_indices):
        role, resource = tag
        idxs = tag_indices[tag]
        high_idxs = [i for i in idxs if high_flags[i]]
        if not high_idxs:
            continue

        high_obs = [all_obs[i] for i in high_idxs]
        high_builds = {o.build for o in high_obs}
        if len(high_builds) < MIN_BUILDS:
            continue
        high_ascs = _distinct_asc(high_obs)
        if len(high_ascs) < MIN_ASCENDANCIES:
            continue
        high_pieces = {o.uid for o in high_obs}
        if len(high_pieces) < 2:
            continue

        # 2x2 over-representation table across deduplicated (build, uid) observations
        a = len(high_idxs)
        b = len(idxs) - a
        c = n_high_total - a
        d = (n_total - n_high_total) - b
        if a + b == 0 or c + d == 0:
            continue
        rate_in = a / (a + b)
        rate_out = c / (c + d)
        lift = rate_in / max(rate_out, 1e-6)
        p_val = _fisher_right_tail_p(a, b, c, d)

        # Build-level consistency check: builds containing this mechanic should genuinely see high gains.
        builds_all = {all_obs[i].build for i in idxs}
        build_high_share = len(high_builds) / len(builds_all)

        if lift < 1.5 or (rate_in - rate_out) < 0.15 or p_val > 0.005 or build_high_share < 0.45:
            continue

        # Split-half confirmation
        half_ok = True
        for h in (0, 1):
            h_idxs = [i for i in idxs if obs_half[i] == h]
            h_high = [i for i in h_idxs if high_flags[i]]
            h_high_obs = [all_obs[i] for i in h_high]
            if (
                len({o.build for o in h_high_obs}) < MIN_HALF_BUILDS
                or len(_distinct_asc(h_high_obs)) < MIN_HALF_ASCENDANCIES
                or not h_idxs
            ):
                half_ok = False
                break
            ha = len(h_high)
            hb = len(h_idxs) - ha
            hc = half_high_total[h] - ha
            hd = (half_total[h] - half_high_total[h]) - hb
            if hc + hd <= 0:
                half_ok = False
                break
            hr_in = ha / (ha + hb)
            hr_out = hc / (hc + hd)
            if hr_in < hr_out * 1.25 or (hr_in - hr_out) < 0.10:
                half_ok = False
                break

        piece_counts = Counter(o.name for o in high_obs)
        top_pieces = [nm for nm, _ in sorted(piece_counts.items(), key=lambda kv: (-kv[1], kv[0]))[:3]]
        classes = _distinct_classes(high_obs)
        summary = (
            f"{len(high_pieces)} pieces in {len(high_builds)} high-gain builds "
            f"({len(high_ascs)} ascendancies); {rate_in:.0%} high-gain rate vs "
            f"{rate_out:.0%} baseline ({lift:.1f}x lift, Fisher p={p_val:.4g}). "
            f"Top pieces: {', '.join(top_pieces)}"
        )
        patterns.append(
            Pattern(
                pattern_id=f"mechanic:{role}:{resource}",
                pattern_type="mechanic",
                subject=f"{role}: {resource}",
                uid=None,
                confidence="confirmed" if half_ok else "tentative",
                builds=len(high_builds),
                ascendancies=len(high_ascs),
                classes=len(classes),
                score=lift * (rate_in - rate_out) * math.log1p(len(high_builds)),
                summary=summary,
                context={"role": role, "resource": resource, "top_pieces": top_pieces},
                metrics={
                    "high_gain_pieces": len(high_pieces),
                    "high_rate": round(rate_in, 4),
                    "baseline_rate": round(rate_out, 4),
                    "lift": round(lift, 3),
                    "fisher_p": round(p_val, 6),
                    "high_cut": round(high_cut, 4),
                },
            )
        )
    return patterns


def _rank_patterns(patterns: list[Pattern]) -> list[Pattern]:
    type_order = {t: i for i, t in enumerate(PATTERN_TYPES)}
    return sorted(
        patterns,
        key=lambda p: (
            type_order.get(p.pattern_type, 99),
            0 if p.confidence == "confirmed" else 1,
            -p.score,
            -p.builds,
            p.pattern_id,
        ),
    )


def detect_patterns(
    observations: Sequence[PieceObs],
    cat: Catalog,
) -> list[Pattern]:
    """Run all 5 pattern detectors on deduplicated build-piece observations."""
    obs = _dedup_observations(observations)
    if not obs:
        return []

    by_uid: dict[str, list[PieceObs]] = defaultdict(list)
    by_family: dict[str, list[PieceObs]] = defaultdict(list)
    for o in obs:
        by_uid[o.uid].append(o)
        by_family[kind_family(o.kind)].append(o)

    traps = _detect_traps(by_uid, obs, by_family, cat)
    trap_uids = {p.uid for p in traps if p.uid}
    transfers = _detect_transfer(by_uid, obs, by_family, cat, trap_uids)
    values = _detect_value(by_uid, obs, by_family, trap_uids)
    blind_spots = _detect_blind_spots(by_uid, obs, cat)
    mechanics = _detect_mechanics(obs, cat.facts_by_uid)

    return _rank_patterns(values + transfers + blind_spots + traps + mechanics)


def _shuffle_once(
    obs: Sequence[PieceObs],
    cat: Catalog,
    rng: random.Random,
) -> tuple[list[PieceObs], Catalog]:
    """Permute gains, expert flags, and uid->fact/ladder mappings to simulate pure chance."""
    n = len(obs)
    if n == 0:
        return [], cat

    # Determine whether to permute within builds (when builds have multiple pieces) or globally.
    by_build: dict[str, list[int]] = defaultdict(list)
    for idx, o in enumerate(obs):
        by_build[o.build].append(idx)

    gain_perm = list(range(n))
    exp_perm = list(range(n))

    multi_builds = [idxs for idxs in by_build.values() if len(idxs) >= 3]
    small_idxs = [i for idxs in by_build.values() if len(idxs) < 3 for i in idxs]

    if len(multi_builds) >= len(by_build) / 2 and multi_builds:
        for idxs in multi_builds:
            g_shuf = list(idxs)
            e_shuf = list(idxs)
            rng.shuffle(g_shuf)
            rng.shuffle(e_shuf)
            for orig_i, gi, ei in zip(idxs, g_shuf, e_shuf):
                gain_perm[orig_i] = gi
                exp_perm[orig_i] = ei
        if len(small_idxs) >= 2:
            g_shuf = list(small_idxs)
            e_shuf = list(small_idxs)
            rng.shuffle(g_shuf)
            rng.shuffle(e_shuf)
            for orig_i, gi, ei in zip(small_idxs, g_shuf, e_shuf):
                gain_perm[orig_i] = gi
                exp_perm[orig_i] = ei
    else:
        rng.shuffle(gain_perm)
        rng.shuffle(exp_perm)

    shuffled_obs: list[PieceObs] = []
    for idx, o in enumerate(obs):
        g_src = obs[gain_perm[idx]]
        e_src = obs[exp_perm[idx]]
        shuffled_obs.append(
            PieceObs(
                build=o.build,
                uid=o.uid,
                name=o.name,
                kind=o.kind,
                char_class=o.char_class,
                ascendancy=o.ascendancy,
                skill=o.skill,
                delivery=o.delivery,
                damage_type=o.damage_type,
                slot=o.slot,
                points=o.points,
                gain_u=g_src.gain_u,
                gain_dps=g_src.gain_dps,
                gain_survival=g_src.gain_survival,
                expert=e_src.expert,
                source=o.source,
                pick_rate=g_src.pick_rate,
                review_quotes=o.review_quotes,
            )
        )

    # Permute uid -> facts and uid -> ladder usage among observed uids so null destroys alignment.
    observed_uids = sorted({o.uid for o in obs})
    perm_uids = list(observed_uids)
    rng.shuffle(perm_uids)
    uid_map = dict(zip(observed_uids, perm_uids))

    shuf_facts: dict[str, list[FactRecord]] = {}
    for orig_u, mapped_u in uid_map.items():
        if mapped_u in cat.facts_by_uid:
            shuf_facts[orig_u] = cat.facts_by_uid[mapped_u]

    shuf_ladder_piece: dict[str, int] = {}
    shuf_ladder_by_cls: dict[tuple[str, str], int] = {}
    if cat.ladder_total_builds > 0:
        classes = sorted(cat.ladder_builds_by_class)
        for orig_u, mapped_u in uid_map.items():
            if mapped_u in cat.ladder_piece_builds:
                shuf_ladder_piece[orig_u] = cat.ladder_piece_builds[mapped_u]
            for c in classes:
                cnt = cat.ladder_piece_by_class.get((mapped_u, c), 0)
                if cnt:
                    shuf_ladder_by_cls[(orig_u, c)] = cnt

    shuf_cat = Catalog(
        entities=cat.entities,
        by_skill_id=cat.by_skill_id,
        by_name_family=cat.by_name_family,
        by_name=cat.by_name,
        facts_by_uid=shuf_facts,
        builds=cat.builds,
        ladder_total_builds=cat.ladder_total_builds,
        ladder_builds_by_class=cat.ladder_builds_by_class,
        ladder_piece_builds=shuf_ladder_piece,
        ladder_piece_by_class=shuf_ladder_by_cls,
    )
    return shuffled_obs, shuf_cat


def run_shuffle_control(
    observations: Sequence[PieceObs],
    cat: Catalog,
    trials: int = DEFAULT_SHUFFLE_TRIALS,
    seed: int = DEFAULT_SHUFFLE_SEED,
) -> ShuffleControl:
    """Estimate how many patterns of each type pure chance would produce."""
    obs = _dedup_observations(observations)
    total_counts = {t: 0 for t in PATTERN_TYPES}
    conf_counts = {t: 0 for t in PATTERN_TYPES}
    if not obs or trials <= 0:
        return ShuffleControl(
            trials=max(0, trials),
            expected_total={t: 0.0 for t in PATTERN_TYPES},
            expected_confirmed={t: 0.0 for t in PATTERN_TYPES},
        )

    rng = random.Random(seed)
    for _ in range(trials):
        s_obs, s_cat = _shuffle_once(obs, cat, rng)
        found = detect_patterns(s_obs, s_cat)
        for p in found:
            total_counts[p.pattern_type] += 1
            if p.confidence == "confirmed":
                conf_counts[p.pattern_type] += 1

    return ShuffleControl(
        trials=trials,
        expected_total={t: round(total_counts[t] / trials, 2) for t in PATTERN_TYPES},
        expected_confirmed={t: round(conf_counts[t] / trials, 2) for t in PATTERN_TYPES},
    )
