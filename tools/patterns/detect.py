"""Pattern detection, split-half confirmation, and shuffle control."""

from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass
import hashlib
import math
import random
import re
from statistics import median
from typing import Any, Sequence

from tools.search.loop3 import EXTRA
from tools.search.race import HARD, TRADE
from .loader import kind_family
from .models import (
    Catalog,
    FactRecord,
    PATTERN_TYPES,
    PAYOFF_OPS,
    PRODUCE_OPS,
    Pattern,
    PieceObs,
    SCALE_LABELS,
    SCALE_ORDER,
    ShuffleControl,
)

MIN_BUILDS = 8
MIN_ASCENDANCIES = 3
MIN_TRANSFER_CLASSES = 3
MIN_HALF_BUILDS = 2
MIN_HALF_ASCENDANCIES = 1
TRANSFER_MIN_BEAT_SHARE = 0.60
TRANSFER_MAX_WORSE_LOG = math.log(0.95)  # -0.051293...: not more than 5% worse
DEFAULT_SHUFFLE_TRIALS = 10
DEFAULT_SHUFFLE_SEED = 20261225

_SLOT_NUM_RE = re.compile(r"\s+\d+$")

# Support eligibility/restriction clauses are not gameplay catches.
_SUPPORT_RESTRICTION_RE = re.compile(r"^(?:Cannot Support|Does not Support)\b", re.I)

# Player-beneficial lines that contain words like "reduced", "less", "cannot", or "take".
# These must NEVER be quoted as catches/costs.
_BENEFIT_LINE_RE = re.compile(
    r"(?:"
    r"\b(?:reduced|less)\s+(?:[\w\s]{0,25})?(?:duration|effect|potency)\s+(?:of\s+[\w\s]+?\s+)?on\s+you\b|"
    r"\breduced\s+(?:ignite|freeze|chill|shock|bleeding|poison|ailment|curse|debuff|stun)\s+(?:duration|effect)\b|"
    r"\b(?:reduced|less)\s+(?:[\w\s]{0,20})?damage\s+taken\b|"
    r"\btake\s+(?:no\s+extra|-\d+)\s+[\w\s]*damage\b|"
    r"^-\d+\s+(?:[\w\s]{0,20})?damage\s+taken\b|"
    r"\breduced\s+armour\s+break\s+taken\b|"
    r"\breduced\s+slowing\s+potency\b|"
    r"\breduced\s+[\w\s]*penalty\b|"
    r"\b(?:reduced|less)\s+(?:[\w\s]{0,15})?(?:cost|reservation|charges?\s+used|attribute\s+requirements?|requirements?)\b|"
    r"\b(?:cost|costs|costing|require|requires|requiring|reserve|reserves|reserving)\s+(?:significantly\s+|much\s+)?(?:\d+%\s+)?less\b|"
    r"\breduced\s+(?:[\w\s]{0,20})?(?:detonation\s+time|cooldown|delay|fuse\s+duration|reload\s+time|recovery\s+time)\b|"
    r"^-[\d.]+\s+(?:seconds?\s+to\s+[\w\s]*(?:delay|timer|cooldown)|[\w\s]*requirement)\b|"
    r"\bless\s+knockback\s+distance\b|"
    r"\bcannot\s+be\s+(?:frozen|ignited|shocked|chilled|stunned|light\s+stunned|heavy\s+stunned|blinded|poisoned|cursed|slowed|evaded|critically\s+hit|electrocuted|damaged|bleeding|maimed|pinned|hindered|empowered|modified\s+to\s+below|knocked\s+back|reflected)\b|"
    r"\byou\s+cannot\s+be\b|"
    r"\b(?:hits?|attacks?)\s+cannot\s+(?:be\s+evaded|inflict\s+[\w\s]+\s+on\s+you)\b|"
    r"\bdamaging\s+ailments\s+cannot\s+be\s+inflicted\s+on\s+you\b|"
    r"\bcannot\s+die\b|"
    r"^(?:enemies|targets|parried\s+enemies)\b|"
    r"\benemies\b[^.;]*\b(?:deal|have|take|cannot)\b|"
    r"\bof\s+targets\b|"
    r"\b(?:causing|making)\s+targets\s+to\s+take\b|"
    r"\bdoesn't\s+cause\s+you\s+to\s+take\s+extra\s+damage\b|"
    r"\bused\s+when\s+you\s+take\b|"
    r"\buntil\s+you\s+take\s+no\s+damage\b|"
    r"\bless\s+than\s+\d+\b|\bor\s+less\b"
    r")",
    re.I,
)

# Real player cost lines beyond HARD, TRADE, and EXTRA.
_REAL_COST_RE = re.compile(
    r"(?:"
    r"^-(?:\d+|\(\d+-\d+\))%?\s+(?:to\s+(?:(?:all\s+)?(?:maximum\s+)?(?:elemental|fire|cold|lightning|chaos)\s+resistances?|maximum\s+(?:life|mana|energy\s+shield)|strength|dexterity|intelligence|all\s+attributes|accuracy\s+rating|amount\s+of\s+damage\s+prevented)|increased\s+spirit\s+reservation|metre\s+to\s+dodge\s+roll)|"
    r"\byou\s+have\s+no\s+(?:spirit|armour|evasion|energy\s+shield|elemental\s+resistances|life\s+regeneration|mana\s+regeneration)\b|"
    r"\bmaximum\s+life\s+is\s+1\b|"
    r"\b(?:you\s+)?take\s+(?:\(\d+-\d+\)%|\d+%?|(?:physical|fire|cold|lightning|chaos)\s+damage\s+equal\s+to)\s+(?:[\w\s]{0,30})?damage\b|"
    r"\byou\s+take\s+(?:\(\d+-\d+\)%|\d+%)\s+(?:increased|more)\s+(?:[\w\s]{0,20})?damage\b|"
    r"\btake\s+(?:\(\d+-\d+\)|\d+)\s+(?:physical|fire|cold|lightning|chaos)\s+damage\b|"
    r"\blose\s+(?:\d+%?\s+|\(\d+-\d+\)%?\s+|all\s+|a\s+)|"
    r"\bsacrifice(?:s|d|ing)?\s+(?:\d|\(|your\b|a\b|all\b|life\b|mana\b|energy\b|minion|totem|corpse|charge)|"
    r"\bdraining\s+the\s+life\b|\bspend(?:s|ing)?\s+life\b|"
    r"\bat\s+the\s+(?:cost|expense)\s+of\b|"
    r"\bno\s+longer\b|"
    r"\bcannot\s+(?:deal\s+critical|critically\s+hit|break\s+armour|freeze|ignite|shock|chill|poison|bleed|inflict|leech|regenerate|recover|gain|block|evade|use|consume|apply|cause|hit|be\s+converted|crit)\b|"
    r"\bdeal(?:s|ing)?\s+(?:(?:\d+%|\(\d+-\d+\)%)\s+)?less\s+(?:[\w\s]{0,20})?damage\b|"
    r"\bhave\s+(?:(?:\d+%|\(\d+-\d+\)%)\s+)?less\s+(?:critical\s+hit|attack|cast|skill|area|accuracy|life|mana|energy\s+shield)\b|"
    r"\b(?:\d+%|\(\d+-\d+\)%)\s+(?:reduced|less)\s+(?:maximum\s+(?:life|mana|energy\s+shield)|life\s+regeneration|mana\s+regeneration|energy\s+shield\s+recharge|life\s+flask\s+recovery|life\s+recovered|armour\b(?!\s+break)|evasion|block\s+chance|elemental\s+resistances|chaos\s+resistance|(?:attack\s+|spell\s+|physical\s+|elemental\s+|fire\s+|cold\s+|lightning\s+|chaos\s+|hit\s+|critical\s+hit\s+|spell\s+area\s+|minimum\s+physical\s+attack\s+)?damage\b(?!\s+taken)|critical\s+hit\s+chance|accuracy\s+rating|(?:attack|cast|skill|movement|action)\s+speed\b(?!\s+penalty)|(?:presence\s+)?area\s+of\s+effect|projectile\s+speed|skill\s+effect\s+duration|curse\s+duration|poison\s+duration|freeze\s+duration\s+on\s+enemies|magnitude\s+of\s+poison|reservation\s+efficiency|effect\s+of\s+archon\s+buffs)\b|"
    r"\b(?:lowered\s+(?:maximum\s+life|area\s+of\s+effect)|longer\s+reload\s+time|gain\s+a\s+cooldown\b(?!\s+use)|one\s+less\s+cooldown\s+use|fired\s+in\s+random\s+directions|delay\s+between\s+each\s+shot|less\s+accurate|less\s+effective|unable\s+to\s+(?:take\s+or\s+)?deal\s+damage|take\s+more\s+damage|preventing\s+(?:having\s+more\s+than|it\s+from))\b"
    r")",
    re.I,
)


@dataclass(frozen=True)
class _ScaleConfig:
    sigma_floor: float
    min_abs: float
    half_min_abs: float
    transfer_min_abs: float
    transfer_min_z: float
    pos_floor: float
    half_pos_floor: float
    min_excess: float
    half_min_excess: float
    min_pos_share: float
    half_min_pos_share: float
    bg_zero_floor: bool
    nz_lo: float
    nz_hi: float
    nz_iqr: float
    nz_signal_p75: float
    high_cut_floor: float
    high_cut_fallback: float
    unit: str
    fmt_digits: int


_SCALE_CONFIGS: dict[str, _ScaleConfig] = {
    "test_e": _ScaleConfig(
        sigma_floor=0.02,
        min_abs=0.03,
        half_min_abs=0.02,
        transfer_min_abs=0.02,
        transfer_min_z=2.0,
        pos_floor=0.005,
        half_pos_floor=0.005,
        min_excess=0.02,
        half_min_excess=0.01,
        min_pos_share=0.65,
        half_min_pos_share=0.60,
        bg_zero_floor=True,
        nz_lo=-0.02,
        nz_hi=0.015,
        nz_iqr=0.035,
        nz_signal_p75=0.03,
        high_cut_floor=0.03,
        high_cut_fallback=0.015,
        unit="U",
        fmt_digits=2,
    ),
    "test_f": _ScaleConfig(
        sigma_floor=0.002,
        min_abs=0.005,
        half_min_abs=0.003,
        transfer_min_abs=0.004,
        transfer_min_z=2.0,
        pos_floor=0.002,
        half_pos_floor=0.001,
        min_excess=0.003,
        half_min_excess=0.002,
        min_pos_share=0.70,
        half_min_pos_share=0.65,
        bg_zero_floor=True,
        nz_lo=-0.002,
        nz_hi=0.0015,
        nz_iqr=0.004,
        nz_signal_p75=0.003,
        high_cut_floor=0.005,
        high_cut_fallback=0.003,
        unit="U/pt",
        fmt_digits=3,
    ),
    "race": _ScaleConfig(
        sigma_floor=0.06,
        min_abs=0.12,
        half_min_abs=0.10,
        transfer_min_abs=0.12,
        transfer_min_z=2.0,
        pos_floor=0.08,
        half_pos_floor=0.08,
        min_excess=0.04,
        half_min_excess=0.02,
        min_pos_share=0.75,
        half_min_pos_share=0.70,
        bg_zero_floor=True,
        nz_lo=-0.02,
        nz_hi=0.015,
        nz_iqr=0.035,
        nz_signal_p75=0.03,
        high_cut_floor=0.12,
        high_cut_fallback=0.08,
        unit="race score",
        fmt_digits=2,
    ),
    "ablate": _ScaleConfig(
        sigma_floor=0.03,
        min_abs=0.08,
        half_min_abs=0.06,
        transfer_min_abs=0.08,
        transfer_min_z=2.6,
        pos_floor=0.04,
        half_pos_floor=0.04,
        min_excess=0.04,
        half_min_excess=0.02,
        min_pos_share=0.75,
        half_min_pos_share=0.70,
        bg_zero_floor=False,
        nz_lo=-0.02,
        nz_hi=0.015,
        nz_iqr=0.035,
        nz_signal_p75=0.03,
        high_cut_floor=0.08,
        high_cut_fallback=0.05,
        unit="U",
        fmt_digits=2,
    ),
    "pieces": _ScaleConfig(
        sigma_floor=0.03,
        min_abs=0.08,
        half_min_abs=0.06,
        transfer_min_abs=0.08,
        transfer_min_z=2.6,
        pos_floor=0.04,
        half_pos_floor=0.04,
        min_excess=0.04,
        half_min_excess=0.02,
        min_pos_share=0.75,
        half_min_pos_share=0.70,
        bg_zero_floor=False,
        nz_lo=-0.02,
        nz_hi=0.015,
        nz_iqr=0.035,
        nz_signal_p75=0.03,
        high_cut_floor=0.08,
        high_cut_fallback=0.05,
        unit="U",
        fmt_digits=2,
    ),
}


def _cfg_for(scale: str) -> _ScaleConfig:
    return _SCALE_CONFIGS.get(scale, _SCALE_CONFIGS["pieces"])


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


def _mad_sigma(vals: Sequence[float], med: float, floor: float = 0.03) -> float:
    if len(vals) < 2:
        return floor
    devs = [abs(v - med) for v in vals]
    mad = float(median(devs))
    return max(1.4826 * mad, floor)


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
    """Defensive deduplication to guarantee one observation per (scale, build, uid)."""
    by_key: dict[tuple[str, str, str], list[PieceObs]] = defaultdict(list)
    for obs in observations:
        if not obs.build or not obs.uid or not math.isfinite(obs.gain_u):
            continue
        by_key[(obs.scale, obs.build, obs.uid)].append(obs)
    if len(by_key) == len(observations):
        return sorted(observations, key=lambda o: (o.scale, o.build, o.uid))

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
        raw_vals = [o.raw_gain_u for o in grp if o.raw_gain_u is not None]
        pick_vals = [o.pick_rate for o in grp if o.pick_rate is not None]
        beats_vals = [o.beats_expert for o in grp if o.beats_expert is not None]
        rep_names = [o.replaced_name for o in grp if o.replaced_name]
        rep_name = (
            sorted(Counter(rep_names).items(), key=lambda kv: (-kv[1], kv[0]))[0][0]
            if rep_names
            else ""
        )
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
                scale=first.scale,
                raw_gain_u=float(median(raw_vals)) if raw_vals else None,
                beats_expert=any(beats_vals) if beats_vals else None,
                replaced_name=rep_name,
                pick_rate=float(median(pick_vals)) if pick_vals else None,
                review_quotes=tuple(sorted({q for o in grp for q in o.review_quotes})),
            )
        )
    return out


def _iter_entity_segments(
    uid: str,
    cat: Catalog,
    extra_quotes: Sequence[str] = (),
) -> list[str]:
    ent = cat.entities.get(uid)
    lines: list[str] = []
    if ent:
        lines.extend(ent.text)
        for st in ent.stats:
            if st and st not in lines:
                lines.append(st)
    for q in extra_quotes:
        if q and q not in lines:
            lines.append(q)

    segs: list[str] = []
    for line in lines:
        s = line.strip()
        if not s:
            continue
        parts = [seg.strip() for seg in re.split(r"(?<=[.!?])\s+", s) if seg.strip()]
        segs.extend(parts or [s])
    return segs


def find_catch_quote(
    uid: str,
    cat: Catalog,
    extra_quotes: Sequence[str] = (),
) -> tuple[str | None, int]:
    """Return (verbatim_quote, severity) for a REAL player cost.

    Severity:
      3 = HARD usage condition (tools.search.race.HARD)
      2 = TRADE or EXTRA real cost (tools.search.race.TRADE / tools.search.loop3.EXTRA)
      1 = other real player cost
      0 = no real cost found (benefits like 'reduced Ignite Duration on you' or
          'less Damage taken' are filtered out)
    """
    best_quote: str | None = None
    best_rank: tuple[int, int] = (0, 0)  # (severity, -len)

    for seg in _iter_entity_segments(uid, cat, extra_quotes):
        if _SUPPORT_RESTRICTION_RE.match(seg):
            continue
        if HARD.search(seg):
            sev = 3
        elif _BENEFIT_LINE_RE.search(seg):
            continue
        elif TRADE.search(seg) or EXTRA.search(seg):
            sev = 2
        elif _REAL_COST_RE.search(seg):
            sev = 1
        else:
            continue
        rank = (sev, -len(seg))
        if rank > best_rank:
            best_rank = rank
            best_quote = seg

    if best_quote is None:
        return None, 0
    return best_quote, best_rank[0]


def has_hard_condition(
    uid: str,
    cat: Catalog,
    extra_quotes: Sequence[str] = (),
) -> bool:
    """Return True if the piece matches HARD usage condition."""
    _, sev = find_catch_quote(uid, cat, extra_quotes)
    return sev >= 3


def _leave_one_out_bg(
    uid: str,
    family: str,
    scale: str,
    all_obs: Sequence[PieceObs],
    by_family: dict[str, list[PieceObs]],
) -> tuple[float, float, bool]:
    """Return (bg_median, bg_sigma, has_bg) strictly within one scale, excluding candidate uid."""
    cfg = _cfg_for(scale)
    if scale == "race":
        return 0.0, cfg.sigma_floor, False

    def pool_vals(items: Sequence[PieceObs]) -> list[float]:
        if scale == "test_e":
            return [o.gain_u for o in items if o.uid != uid and not o.expert]
        return [o.gain_u for o in items if o.uid != uid]

    fam_pool = pool_vals(by_family.get(family, ()))
    if len(fam_pool) >= 16 and len({o.uid for o in by_family.get(family, ()) if o.uid != uid}) >= 4:
        med = float(median(fam_pool))
        return med, _mad_sigma(fam_pool, med, floor=cfg.sigma_floor), True

    global_pool = pool_vals(all_obs)
    if len(global_pool) >= 16 and len({o.uid for o in all_obs if o.uid != uid}) >= 3:
        med = float(median(global_pool))
        return med, _mad_sigma(global_pool, med, floor=cfg.sigma_floor), True

    return 0.0, cfg.sigma_floor, False


def _passes_high_gain(
    gains: Sequence[float],
    bg_med: float,
    bg_sigma: float,
    has_bg: bool,
    cfg: _ScaleConfig,
    *,
    min_abs: float | None = None,
    min_excess: float | None = None,
    min_z: float = 2.6,
    min_pos_share: float | None = None,
    pos_floor: float | None = None,
) -> tuple[bool, float, float]:
    if not gains:
        return False, 0.0, 0.0
    eff_min_abs = cfg.min_abs if min_abs is None else min_abs
    eff_min_excess = cfg.min_excess if min_excess is None else min_excess
    eff_pos_share = cfg.min_pos_share if min_pos_share is None else min_pos_share
    eff_pos_floor = cfg.pos_floor if pos_floor is None else pos_floor

    ref_bg = max(0.0, bg_med) if cfg.bg_zero_floor else bg_med
    med = float(median(gains))
    floor_val = max(eff_pos_floor, ref_bg + 0.5 * eff_min_excess) if has_bg else eff_pos_floor
    pos_share = sum(1 for g in gains if g >= floor_val) / len(gains)
    if med < eff_min_abs or pos_share < eff_pos_share:
        return False, med, 0.0
    se_med = 1.2533 * bg_sigma / math.sqrt(len(gains))
    if has_bg:
        excess = med - ref_bg
        z = excess / se_med if se_med > 0 else 0.0
        ok = excess >= eff_min_excess and z >= min_z
        return ok, med, z
    z = med / se_med if se_med > 0 else 0.0
    return z >= min_z, med, z


def _half_high_gain_ok(
    half_obs: Sequence[PieceObs],
    bg_med: float,
    has_bg: bool,
    cfg: _ScaleConfig,
    *,
    min_abs: float | None = None,
    min_excess: float | None = None,
    min_pos_share: float | None = None,
    pos_floor: float | None = None,
) -> bool:
    if len(half_obs) < MIN_HALF_BUILDS or len(_distinct_asc(half_obs)) < MIN_HALF_ASCENDANCIES:
        return False
    eff_min_abs = cfg.half_min_abs if min_abs is None else min_abs
    eff_min_excess = cfg.half_min_excess if min_excess is None else min_excess
    eff_pos_share = cfg.half_min_pos_share if min_pos_share is None else min_pos_share
    eff_pos_floor = cfg.half_pos_floor if pos_floor is None else pos_floor

    ref_bg = max(0.0, bg_med) if cfg.bg_zero_floor else bg_med
    gains = [o.gain_u for o in half_obs]
    med = float(median(gains))
    floor_val = max(eff_pos_floor, ref_bg + 0.5 * eff_min_excess) if has_bg else eff_pos_floor
    pos_share = sum(1 for g in gains if g >= floor_val) / len(gains)
    if med < eff_min_abs or pos_share < eff_pos_share:
        return False
    if has_bg and med - ref_bg < eff_min_excess:
        return False
    return True


def _format_pct_delta(log_delta: float) -> str:
    pct = (math.exp(log_delta) - 1.0) * 100.0
    return f"{pct:+.0f}%"


def _join_plain(items: Sequence[str]) -> str:
    vals = [x for x in items if x]
    if not vals:
        return ""
    if len(vals) == 1:
        return vals[0]
    if len(vals) == 2:
        return f"{vals[0]} and {vals[1]}"
    return ", ".join(vals[:-1]) + f", and {vals[-1]}"


def _atomic_token_counts(raw_values: Sequence[str]) -> list[tuple[str, int]]:
    """Split slash-joined tags, deduplicate per observation, and count unique tokens."""
    cnt: Counter[str] = Counter()
    for raw in raw_values:
        if not raw:
            continue
        seen_obs: set[str] = set()
        for part in raw.split("/"):
            tok = part.strip().lower()
            if tok and tok != "unknown" and tok not in seen_obs:
                seen_obs.add(tok)
                cnt[tok] += 1
    return sorted(cnt.items(), key=lambda kv: (-kv[1], kv[0]))


def _collapse_damage_tokens(ranked: list[tuple[str, int]], n: int) -> str:
    """Turn ranked atomic damage counts into plain words with zero duplicate tokens."""
    if not ranked or n <= 0:
        return ""
    top_tok, top_cnt = ranked[0]
    if top_cnt / n >= 0.65 and (len(ranked) < 2 or ranked[1][1] / n < 0.40):
        return top_tok

    chosen: list[str] = []
    seen: set[str] = set()
    for tok, cnt in ranked:
        if len(chosen) >= 3:
            break
        if cnt / n < 0.20 and chosen:
            break
        if tok not in seen:
            seen.add(tok)
            chosen.append(tok)

    # Collapse fire + cold + lightning into elemental, removing redundant element names.
    if {"fire", "cold", "lightning"} <= seen:
        collapsed: list[str] = []
        added_elem = False
        for tok in chosen:
            if tok in ("fire", "cold", "lightning", "elemental"):
                if not added_elem:
                    collapsed.append("elemental")
                    added_elem = True
            else:
                collapsed.append(tok)
        chosen = collapsed
    elif "elemental" in seen:
        chosen = [t for t in chosen if t not in ("fire", "cold", "lightning")]

    # Final defensive deduplication preserving order
    deduped = list(dict.fromkeys(chosen))[:2]
    return _join_plain(deduped)


def _collapse_delivery_tokens(ranked: list[tuple[str, int]], n: int) -> str:
    if not ranked or n <= 0:
        return ""
    top_tok, top_cnt = ranked[0]
    if top_cnt / n >= 0.65:
        return top_tok
    deduped = list(dict.fromkeys(tok for tok, cnt in ranked[:2] if cnt / n >= 0.20))
    return _join_plain(deduped or [top_tok])


def _normalize_slot_display(obs_list: Sequence[PieceObs]) -> str:
    raw_slots = [o.slot.strip() for o in obs_list if o.slot and o.slot.strip()]
    if not raw_slots:
        return ""
    generic = {"support", "passive", "notable", "other", "skill"}
    norm = [_SLOT_NUM_RE.sub("", s) for s in raw_slots]
    cnt = Counter(s for s in norm if s.lower() not in generic)
    if not cnt:
        return ""
    top_s, top_n = sorted(cnt.items(), key=lambda kv: (-kv[1], kv[0]))[0]
    if top_n / len(obs_list) >= 0.70:
        return top_s
    return ""


def _summarize_where(
    obs_list: Sequence[PieceObs],
    *,
    include_slot: bool = True,
    include_classes: bool = True,
) -> tuple[dict[str, Any], str]:
    """Plain-English summary of where a pattern holds, with no duplicate wording."""
    if not obs_list:
        return {}, "across observed builds"

    pos = [o for o in obs_list if o.gain_u > 0.0] or list(obs_list)
    n = len(pos)

    deliveries = _atomic_token_counts([o.delivery for o in pos])
    damages = _atomic_token_counts([o.damage_type for o in pos])
    cls_cnt = Counter(
        o.char_class for o in pos if o.char_class and o.char_class.lower() != "unknown"
    )
    classes = sorted(cls_cnt.items(), key=lambda kv: (-kv[1], kv[0]))

    del_phrase = _collapse_delivery_tokens(deliveries, n)
    dmg_phrase = _collapse_damage_tokens(damages, n)
    slot_phrase = _normalize_slot_display(pos) if include_slot else ""

    ctx: dict[str, Any] = {
        "slot": slot_phrase,
        "delivery": [f"{k} ({v}/{n})" for k, v in deliveries[:3]],
        "damage_type": [f"{k} ({v}/{n})" for k, v in damages[:3]],
        "class": [f"{k} ({v}/{n})" for k, v in classes[:4]],
    }

    parts: list[str] = []
    if slot_phrase:
        parts.append(f"in {slot_phrase}")

    if del_phrase and dmg_phrase:
        if " and " not in del_phrase and " and " not in dmg_phrase:
            parts.append(f"for {del_phrase} {dmg_phrase} builds")
        else:
            parts.append(f"for {del_phrase} builds ({dmg_phrase})")
    elif del_phrase:
        parts.append(f"for {del_phrase} builds")
    elif dmg_phrase:
        parts.append(f"for {dmg_phrase} builds")

    if include_classes and classes:
        cls_names = [k for k, _ in classes]
        if len(cls_names) == 1:
            parts.append(f"in {cls_names[0]}")
        elif len(cls_names) <= 3:
            parts.append(f"across {_join_plain(cls_names)}")
        else:
            parts.append(f"across {len(cls_names)} classes including {_join_plain(cls_names[:3])}")

    return ctx, (" ".join(parts) if parts else "across observed builds")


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


def _obs_beats_expert(o: PieceObs, scale: str, cfg: _ScaleConfig) -> bool:
    if o.beats_expert is not None:
        return bool(o.beats_expert)
    return (not o.expert) and (o.gain_u >= cfg.pos_floor)


def _eval_group_for_gain(grp: list[PieceObs], scale: str) -> list[PieceObs]:
    """In Test E, expert=True rows are self-comparisons (adv_u == 0); evaluate non-expert comparisons."""
    if scale == "test_e":
        return [o for o in grp if not o.expert]
    return grp


def _detect_traps(
    scale: str,
    by_uid: dict[str, list[PieceObs]],
    all_obs: Sequence[PieceObs],
    by_family: dict[str, list[PieceObs]],
    cat: Catalog,
    claimed_uids: set[str],
) -> list[Pattern]:
    patterns: list[Pattern] = []
    cfg = _cfg_for(scale)
    scale_label = SCALE_LABELS.get(scale, scale)
    bg_expert_rate = (
        sum(1 for o in all_obs if o.expert) / len(all_obs) if all_obs else 0.0
    )

    for uid in sorted(by_uid):
        if uid in claimed_uids:
            continue
        grp = by_uid[uid]
        eval_grp = _eval_group_for_gain(grp, scale)
        if len(eval_grp) < MIN_BUILDS:
            continue
        ascs = _distinct_asc(eval_grp)
        if len(ascs) < MIN_ASCENDANCIES:
            continue

        # Must have a REAL player cost or HARD usage condition in game text.
        extra_quotes = [q for o in grp for q in o.review_quotes]
        quote, sev = find_catch_quote(uid, cat, extra_quotes)
        if not quote or sev < 1:
            continue

        is_hard = sev >= 3
        n_exp = sum(1 for o in grp if o.expert)
        exp_rate = n_exp / len(grp)
        lad_rate = _ladder_rate(uid, cat)

        # Non-HARD traps require that experts rarely use the piece.
        # HARD pieces (Defect 3) can NEVER be value or transfer; list under trap whenever high-gain.
        if not is_hard:
            if exp_rate > 0.15 or (len(grp) < 12 and n_exp > 1):
                continue
            if lad_rate is not None and lad_rate > 0.05:
                continue

        fam = kind_family(grp[0].kind)
        bg_med, bg_sigma, has_bg = _leave_one_out_bg(uid, fam, scale, all_obs, by_family)
        ok, med_gain, z = _passes_high_gain(
            [o.gain_u for o in eval_grp],
            bg_med,
            bg_sigma,
            has_bg,
            cfg,
        )
        if not ok:
            continue

        h0, h1 = _split_halves(eval_grp)
        h0_all, h1_all = _split_halves(grp)
        exp_halves_ok = is_hard or (
            bool(h0_all)
            and bool(h1_all)
            and (sum(1 for o in h0_all if o.expert) / len(h0_all) <= 0.15)
            and (sum(1 for o in h1_all if o.expert) / len(h1_all) <= 0.15)
        )
        confirmed = (
            _half_high_gain_ok(h0, bg_med, has_bg, cfg)
            and _half_high_gain_ok(h1, bg_med, has_bg, cfg)
            and exp_halves_ok
        )

        name = grp[0].name
        classes = _distinct_classes(eval_grp)
        ctx, where_txt = _summarize_where(eval_grp)
        lad_note = f", ladder {lad_rate:.1%}" if lad_rate is not None else ""
        hard_note = "; hard usage condition" if is_hard else ""
        val_str = f"{med_gain:+.{cfg.fmt_digits}f} {cfg.unit}"
        summary = (
            f"[{scale_label}] calculator median {val_str} {where_txt} "
            f"({len(eval_grp)} builds, {len(ascs)} ascendancies), "
            f"expert use {n_exp}/{len(grp)} ({exp_rate:.0%}{lad_note}){hard_note}"
        )
        patterns.append(
            Pattern(
                pattern_id=f"trap:{scale}:{uid}",
                pattern_type="trap",
                subject=name,
                uid=uid,
                confidence="confirmed" if confirmed else "tentative",
                builds=len(eval_grp),
                ascendancies=len(ascs),
                classes=len(classes),
                score=med_gain * math.log1p(len(eval_grp)) * (1.0 + 0.15 * sev),
                summary=summary,
                scale=scale,
                quote=quote,
                context=ctx,
                metrics={
                    "scale": scale,
                    "median_gain": round(med_gain, 5),
                    "z_score": round(z, 2),
                    "expert_builds": n_exp,
                    "expert_rate": round(exp_rate, 4),
                    "bg_expert_rate": round(bg_expert_rate, 4),
                    "catch_severity": sev,
                    "hard": is_hard,
                },
            )
        )
        claimed_uids.add(uid)
    return patterns


def _detect_transfer(
    scale: str,
    by_uid: dict[str, list[PieceObs]],
    all_obs: Sequence[PieceObs],
    by_family: dict[str, list[PieceObs]],
    cat: Catalog,
    claimed_uids: set[str],
) -> list[Pattern]:
    if scale == "ablate":
        return []
    patterns: list[Pattern] = []
    cfg = _cfg_for(scale)
    scale_label = SCALE_LABELS.get(scale, scale)

    for uid in sorted(by_uid):
        if uid in claimed_uids:
            continue
        grp = by_uid[uid]
        if len(grp) < MIN_BUILDS:
            continue

        # Defect 3: HARD pieces can NEVER be transfer.
        extra_quotes = [q for o in grp for q in o.review_quotes]
        if has_hard_condition(uid, cat, extra_quotes):
            continue

        by_cls: dict[str, list[PieceObs]] = defaultdict(list)
        for o in grp:
            if o.char_class and o.char_class.lower() != "unknown":
                by_cls[o.char_class].append(o)
        if len(by_cls) < MIN_TRANSFER_CLASSES:
            continue

        fam = kind_family(grp[0].kind)
        bg_med, bg_sigma, has_bg = _leave_one_out_bg(uid, fam, scale, all_obs, by_family)
        ref_bg = max(0.0, bg_med) if cfg.bg_zero_floor else bg_med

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
            if exp_rate_c > 0.15 or (lad_rate_c is not None and lad_rate_c > 0.05):
                continue

            beat_c = sum(1 for o in c_obs if _obs_beats_expert(o, scale, cfg)) / len(c_obs)
            eval_c = _eval_group_for_gain(c_obs, scale) or c_obs
            med_c = float(median(o.gain_u for o in eval_c))
            min_c = max(cfg.transfer_min_abs, ref_bg + 0.5 * cfg.min_excess) if has_bg else cfg.transfer_min_abs

            if beat_c >= TRANSFER_MIN_BEAT_SHARE and med_c >= min_c:
                transfer_classes.append(cls_name)
                transfer_obs.extend(c_obs)

        if len(transfer_classes) < MIN_TRANSFER_CLASSES:
            continue
        if len(transfer_obs) < MIN_BUILDS:
            continue
        ascs = _distinct_asc(transfer_obs)
        if len(ascs) < MIN_ASCENDANCIES:
            continue

        beat_obs = [o for o in transfer_obs if _obs_beats_expert(o, scale, cfg)]
        beat_share = len(beat_obs) / len(transfer_obs)
        if beat_share < TRANSFER_MIN_BEAT_SHARE:
            continue

        n_exp = sum(1 for o in transfer_obs if o.expert)
        exp_rate = n_exp / len(transfer_obs)
        if exp_rate > 0.15:
            continue

        eval_transfer = _eval_group_for_gain(transfer_obs, scale)
        if len(eval_transfer) < MIN_BUILDS:
            continue

        # Defect 2: neither damage nor survival more than 5% worse in the median.
        dps_vals = [o.gain_dps for o in eval_transfer if o.gain_dps is not None]
        surv_vals = [o.gain_survival for o in eval_transfer if o.gain_survival is not None]
        med_dps = float(median(dps_vals)) if dps_vals else None
        med_surv = float(median(surv_vals)) if surv_vals else None
        if med_dps is not None and med_dps < TRANSFER_MAX_WORSE_LOG - 1e-12:
            continue
        if med_surv is not None and med_surv < TRANSFER_MAX_WORSE_LOG - 1e-12:
            continue

        ok, med_gain, z = _passes_high_gain(
            [o.gain_u for o in eval_transfer],
            bg_med,
            bg_sigma,
            has_bg,
            cfg,
            min_abs=cfg.transfer_min_abs,
            min_z=cfg.transfer_min_z,
            min_pos_share=TRANSFER_MIN_BEAT_SHARE,
            pos_floor=1e-9 if scale in ("test_e", "test_f") else cfg.pos_floor,
        )
        if not ok:
            continue

        # Split-half confirmation
        h0, h1 = _split_halves(transfer_obs)

        def half_transfer_ok(h_obs: list[PieceObs]) -> bool:
            if (
                len(h_obs) < MIN_HALF_BUILDS
                or len(_distinct_asc(h_obs)) < MIN_HALF_ASCENDANCIES
                or len(_distinct_classes(h_obs)) < 1
            ):
                return False
            if sum(1 for o in h_obs if o.expert) / len(h_obs) > 0.15:
                return False
            h_beat = sum(1 for o in h_obs if _obs_beats_expert(o, scale, cfg)) / len(h_obs)
            if h_beat < TRANSFER_MIN_BEAT_SHARE:
                return False
            h_eval = _eval_group_for_gain(h_obs, scale) or h_obs
            if not _half_high_gain_ok(
                h_eval,
                bg_med,
                has_bg,
                cfg,
                min_pos_share=TRANSFER_MIN_BEAT_SHARE,
                pos_floor=1e-9 if scale in ("test_e", "test_f") else cfg.half_pos_floor,
            ):
                return False
            hd = [o.gain_dps for o in h_eval if o.gain_dps is not None]
            hs = [o.gain_survival for o in h_eval if o.gain_survival is not None]
            if hd and float(median(hd)) < TRANSFER_MAX_WORSE_LOG - 1e-12:
                return False
            if hs and float(median(hs)) < TRANSFER_MAX_WORSE_LOG - 1e-12:
                return False
            return True

        confirmed = half_transfer_ok(h0) and half_transfer_ok(h1)

        # Defect 2: state what it replaced most often.
        rep_counts = Counter(o.replaced_name for o in beat_obs if o.replaced_name)
        top_replaced: str | None = None
        top_replaced_n = 0
        rep_phrase = ""
        if rep_counts:
            top_replaced, top_replaced_n = sorted(
                rep_counts.items(), key=lambda kv: (-kv[1], kv[0])
            )[0]
            rep_phrase = f", most often replacing {top_replaced} ({top_replaced_n}/{len(beat_obs)})"

        name = grp[0].name
        ctx, where_txt = _summarize_where(transfer_obs, include_classes=False)
        ctx["underused_classes"] = transfer_classes
        ctx["home_classes"] = home_classes
        if top_replaced:
            ctx["most_replaced"] = top_replaced

        cls_list = _join_plain(transfer_classes[:5])
        home_note = (
            f"; experts already use it in {_join_plain(home_classes[:2])}"
            if home_classes
            else ""
        )
        delta_parts: list[str] = []
        if med_dps is not None:
            delta_parts.append(f"DPS {_format_pct_delta(med_dps)}")
        if med_surv is not None:
            delta_parts.append(f"survival {_format_pct_delta(med_surv)}")
        delta_note = f", median {', '.join(delta_parts)}" if delta_parts else ""
        val_str = f"{med_gain:+.{cfg.fmt_digits}f} {cfg.unit}"

        summary = (
            f"[{scale_label}] beats expert piece in {len(beat_obs)}/{len(transfer_obs)} builds "
            f"({beat_share:.0%}; median {val_str}{delta_note}){rep_phrase}, "
            f"{where_txt} in {len(transfer_classes)} underused classes "
            f"({cls_list}; {len(ascs)} ascendancies), "
            f"expert use {n_exp}/{len(transfer_obs)} ({exp_rate:.0%}){home_note}"
        )
        patterns.append(
            Pattern(
                pattern_id=f"transfer:{scale}:{uid}",
                pattern_type="transfer",
                subject=name,
                uid=uid,
                confidence="confirmed" if confirmed else "tentative",
                builds=len(transfer_obs),
                ascendancies=len(ascs),
                classes=len(transfer_classes),
                score=med_gain * len(transfer_classes) * math.log1p(len(transfer_obs)),
                summary=summary,
                scale=scale,
                context=ctx,
                metrics={
                    "scale": scale,
                    "median_gain": round(med_gain, 5),
                    "beat_share": round(beat_share, 4),
                    "median_adv_dps": round(med_dps, 5) if med_dps is not None else None,
                    "median_adv_survival": round(med_surv, 5) if med_surv is not None else None,
                    "most_replaced": top_replaced,
                    "most_replaced_count": top_replaced_n,
                    "z_score": round(z, 2),
                    "expert_builds": n_exp,
                    "expert_rate": round(exp_rate, 4),
                    "underused_class_count": len(transfer_classes),
                },
            )
        )
        claimed_uids.add(uid)
    return patterns


def _detect_unexplained(
    scale: str,
    by_uid: dict[str, list[PieceObs]],
    all_obs: Sequence[PieceObs],
    by_family: dict[str, list[PieceObs]],
    cat: Catalog,
    claimed_uids: set[str],
) -> list[Pattern]:
    """Model likes it, experts rarely use it, and no real cost is found in text."""
    if scale == "ablate":
        return []
    patterns: list[Pattern] = []
    cfg = _cfg_for(scale)
    scale_label = SCALE_LABELS.get(scale, scale)

    for uid in sorted(by_uid):
        if uid in claimed_uids:
            continue
        grp = by_uid[uid]
        eval_grp = _eval_group_for_gain(grp, scale)
        if len(eval_grp) < MIN_BUILDS:
            continue
        ascs = _distinct_asc(eval_grp)
        if len(ascs) < MIN_ASCENDANCIES:
            continue

        # Must have NO real cost in text (pieces with a real cost belong in trap or value).
        extra_quotes = [q for o in grp for q in o.review_quotes]
        _, sev = find_catch_quote(uid, cat, extra_quotes)
        if sev >= 1:
            continue

        n_exp = sum(1 for o in grp if o.expert)
        exp_rate = n_exp / len(grp)
        if exp_rate > 0.15 or (len(grp) < 12 and n_exp > 1):
            continue
        lad_rate = _ladder_rate(uid, cat)
        if lad_rate is not None and lad_rate > 0.05:
            continue

        fam = kind_family(grp[0].kind)
        bg_med, bg_sigma, has_bg = _leave_one_out_bg(uid, fam, scale, all_obs, by_family)
        ok, med_gain, z = _passes_high_gain(
            [o.gain_u for o in eval_grp],
            bg_med,
            bg_sigma,
            has_bg,
            cfg,
        )
        if not ok:
            continue

        h0, h1 = _split_halves(eval_grp)
        h0_all, h1_all = _split_halves(grp)
        confirmed = (
            _half_high_gain_ok(h0, bg_med, has_bg, cfg)
            and _half_high_gain_ok(h1, bg_med, has_bg, cfg)
            and bool(h0_all)
            and bool(h1_all)
            and (sum(1 for o in h0_all if o.expert) / len(h0_all) <= 0.15)
            and (sum(1 for o in h1_all if o.expert) / len(h1_all) <= 0.15)
        )

        name = grp[0].name
        classes = _distinct_classes(eval_grp)
        ctx, where_txt = _summarize_where(eval_grp)
        lad_note = f", ladder {lad_rate:.1%}" if lad_rate is not None else ""
        val_str = f"{med_gain:+.{cfg.fmt_digits}f} {cfg.unit}"
        summary = (
            f"[{scale_label}] calculator median {val_str} {where_txt} "
            f"({len(eval_grp)} builds, {len(ascs)} ascendancies), "
            f"expert use {n_exp}/{len(grp)} ({exp_rate:.0%}{lad_note}); no catch found in text"
        )
        patterns.append(
            Pattern(
                pattern_id=f"unexplained:{scale}:{uid}",
                pattern_type="unexplained",
                subject=name,
                uid=uid,
                confidence="confirmed" if confirmed else "tentative",
                builds=len(eval_grp),
                ascendancies=len(ascs),
                classes=len(classes),
                score=med_gain * math.log1p(len(eval_grp)),
                summary=summary,
                scale=scale,
                quote=None,
                context=ctx,
                metrics={
                    "scale": scale,
                    "median_gain": round(med_gain, 5),
                    "z_score": round(z, 2),
                    "expert_builds": n_exp,
                    "expert_rate": round(exp_rate, 4),
                    "catch_found": False,
                },
            )
        )
        claimed_uids.add(uid)
    return patterns


def _detect_value(
    scale: str,
    by_uid: dict[str, list[PieceObs]],
    all_obs: Sequence[PieceObs],
    by_family: dict[str, list[PieceObs]],
    cat: Catalog,
    claimed_uids: set[str],
) -> list[Pattern]:
    patterns: list[Pattern] = []
    cfg = _cfg_for(scale)
    scale_label = SCALE_LABELS.get(scale, scale)

    for uid in sorted(by_uid):
        if uid in claimed_uids:
            continue
        grp = by_uid[uid]
        # Defect 3: HARD pieces can NEVER be value.
        extra_quotes = [q for o in grp for q in o.review_quotes]
        if has_hard_condition(uid, cat, extra_quotes):
            continue

        eval_grp = _eval_group_for_gain(grp, scale)
        if len(eval_grp) < MIN_BUILDS:
            continue

        fam = kind_family(grp[0].kind)
        bg_med, bg_sigma, has_bg = _leave_one_out_bg(uid, fam, scale, all_obs, by_family)

        # Try overall piece first; if diluted across contexts, try single delivery or damage slice
        # and keep at most ONE winning slice per piece.
        candidates: list[tuple[str, str, list[PieceObs]]] = [("", "", eval_grp)]
        slice_matches: list[Pattern] = []

        for scope_key, scope_plain, subset in candidates:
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
                cfg,
            )
            if not ok:
                if not scope_key:
                    by_del: dict[str, list[PieceObs]] = defaultdict(list)
                    by_dmg: dict[str, list[PieceObs]] = defaultdict(list)
                    for o in eval_grp:
                        if o.delivery:
                            for tok in dict.fromkeys(
                                t.strip().lower() for t in o.delivery.split("/") if t.strip()
                            ):
                                by_del[tok].append(o)
                        if o.damage_type:
                            for tok in dict.fromkeys(
                                t.strip().lower() for t in o.damage_type.split("/") if t.strip()
                            ):
                                by_dmg[tok].append(o)
                    for d_key in sorted(by_del):
                        if len(by_del[d_key]) >= MIN_BUILDS:
                            candidates.append((f"delivery={d_key}", f"{d_key} builds", by_del[d_key]))
                    for e_key in sorted(by_dmg):
                        if len(by_dmg[e_key]) >= MIN_BUILDS:
                            candidates.append((f"damage={e_key}", f"{e_key} builds", by_dmg[e_key]))
                continue

            h0, h1 = _split_halves(subset)
            confirmed = _half_high_gain_ok(h0, bg_med, has_bg, cfg) and _half_high_gain_ok(
                h1, bg_med, has_bg, cfg
            )
            ctx, where_txt = _summarize_where(subset)
            classes = _distinct_classes(subset)
            pid = f"value:{scale}:{uid}" if not scope_key else f"value:{scale}:{uid}@{scope_key}"
            subj = grp[0].name if not scope_key else f"{grp[0].name} ({scope_plain})"
            val_str = f"{med_gain:+.{cfg.fmt_digits}f} {cfg.unit}"
            summary = (
                f"[{scale_label}] median {val_str} {where_txt} "
                f"({len(subset)} builds, {len(ascs)} ascendancies)"
            )
            pat = Pattern(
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
                scale=scale,
                context=ctx,
                metrics={
                    "scale": scale,
                    "median_gain": round(med_gain, 5),
                    "z_score": round(z, 2),
                    "positive_share": round(
                        sum(1 for o in subset if o.gain_u > cfg.pos_floor / 2.0) / len(subset), 4
                    ),
                },
            )
            if not scope_key:
                patterns.append(pat)
                claimed_uids.add(uid)
                slice_matches.clear()
                break
            slice_matches.append(pat)

        if slice_matches:
            best_slice = sorted(
                slice_matches,
                key=lambda p: (0 if p.confidence == "confirmed" else 1, -p.score, -p.builds, p.pattern_id),
            )[0]
            patterns.append(best_slice)
            claimed_uids.add(uid)

    return patterns


def _raw_val(o: PieceObs) -> float:
    return o.raw_gain_u if o.raw_gain_u is not None else o.gain_u


def _detect_blind_spots(
    scale: str,
    by_uid: dict[str, list[PieceObs]],
    all_obs: Sequence[PieceObs],
    cat: Catalog,
    claimed_uids: set[str],
) -> list[Pattern]:
    patterns: list[Pattern] = []
    if not all_obs:
        return patterns
    cfg = _cfg_for(scale)
    scale_label = SCALE_LABELS.get(scale, scale)

    all_raw_sorted = sorted(_raw_val(o) for o in all_obs)
    # Guard: if the entire dataset is near-zero everywhere, calculator has no non-zero signal.
    if _percentile(all_raw_sorted, 0.75) < cfg.nz_signal_p75:
        return patterns

    n_all = len(all_obs)
    n_all_exp = sum(1 for o in all_obs if o.expert)
    bg_exp_rate = n_all_exp / n_all if n_all else 0.0
    all_expert_only = n_all_exp == n_all

    exp_raw_all = [_raw_val(o) for o in all_obs if o.expert]
    bg_exp_med = float(median(exp_raw_all)) if exp_raw_all else 0.0

    nz_lo = cfg.nz_lo
    nz_hi = cfg.nz_hi
    nz_tol_lo = nz_lo * 1.25
    nz_tol_hi = nz_hi * 1.35

    for uid in sorted(by_uid):
        if uid in claimed_uids:
            continue
        grp = by_uid[uid]
        exp_obs = [o for o in grp if o.expert]
        if len(exp_obs) < MIN_BUILDS:
            continue
        ascs = _distinct_asc(exp_obs)
        if len(ascs) < MIN_ASCENDANCIES:
            continue

        exp_rate = len(exp_obs) / len(grp)
        if not all_expert_only:
            if bg_exp_rate < 0.10:
                min_rate = max(0.15, bg_exp_rate * 3.0)
            else:
                min_rate = max(0.45, min(0.85, bg_exp_rate + 0.15))
            if exp_rate < min_rate:
                continue
            if exp_rate < 0.90 and bg_exp_rate < 0.80:
                se = math.sqrt(max(bg_exp_rate * (1.0 - bg_exp_rate), 1e-4) / len(grp))
                if (exp_rate - bg_exp_rate) / se < 1.65:
                    continue

        gains = [_raw_val(o) for o in exp_obs]
        med_gain = float(median(gains))
        iqr_val = _iqr(gains)
        near_zero_share = sum(1 for g in gains if nz_tol_lo <= g <= nz_tol_hi) / len(gains)

        if not (nz_lo <= med_gain <= nz_hi):
            continue
        if near_zero_share < 0.75 or iqr_val > cfg.nz_iqr:
            continue
        if all_expert_only and bg_exp_med >= cfg.nz_signal_p75 and med_gain > bg_exp_med - cfg.nz_signal_p75 * 0.6:
            continue

        h0_exp, h1_exp = _split_halves(exp_obs)
        h0_all, h1_all = _split_halves(grp)

        def half_ok(h_exp: list[PieceObs], h_all: list[PieceObs]) -> bool:
            if len(h_exp) < MIN_HALF_BUILDS or len(_distinct_asc(h_exp)) < MIN_HALF_ASCENDANCIES:
                return False
            if not all_expert_only and h_all:
                h_min = max(0.12, bg_exp_rate * 2.0) if bg_exp_rate < 0.10 else max(0.40, bg_exp_rate + 0.05)
                if len(h_exp) / len(h_all) < h_min:
                    return False
            hg = [_raw_val(o) for o in h_exp]
            hmed = float(median(hg))
            hnz = sum(1 for g in hg if nz_tol_lo <= g <= nz_tol_hi) / len(hg)
            return (nz_lo <= hmed <= nz_hi) and (hnz >= 0.70)

        confirmed = half_ok(h0_exp, h0_all) and half_ok(h1_exp, h1_all)

        name = grp[0].name
        classes = _distinct_classes(exp_obs)
        ctx, where_txt = _summarize_where(exp_obs)
        lad_rate = _ladder_rate(uid, cat)
        lad_note = f", ladder {lad_rate:.1%}" if lad_rate is not None else ""
        if all_expert_only:
            choose_txt = f"used in {len(exp_obs)} expert builds ({len(ascs)} ascendancies{lad_note})"
        else:
            choose_txt = (
                f"chosen by experts in {len(exp_obs)}/{len(grp)} builds "
                f"({exp_rate:.0%}, {len(ascs)} ascendancies{lad_note})"
            )
        bs_scale_note = (
            f"{scale_label}; empty-slot gain"
            if scale == "test_e"
            else (f"{scale_label}; raw U/pt" if scale == "test_f" else scale_label)
        )
        digits = max(3, cfg.fmt_digits)
        summary = (
            f"[{bs_scale_note}] {choose_txt} {where_txt}, "
            f"but calculator median is {med_gain:+.{digits}f} {cfg.unit} (IQR {iqr_val:.{digits}f})"
        )
        patterns.append(
            Pattern(
                pattern_id=f"blind_spot:{scale}:{uid}",
                pattern_type="blind_spot",
                subject=name,
                uid=uid,
                confidence="confirmed" if confirmed else "tentative",
                builds=len(exp_obs),
                ascendancies=len(ascs),
                classes=len(classes),
                score=len(exp_obs) * (0.5 + exp_rate) * near_zero_share,
                summary=summary,
                scale=scale,
                context=ctx,
                metrics={
                    "scale": scale,
                    "median_raw_gain": round(med_gain, 5),
                    "iqr": round(iqr_val, 5),
                    "near_zero_share": round(near_zero_share, 4),
                    "expert_builds": len(exp_obs),
                    "evaluated_builds": len(grp),
                    "expert_rate": round(exp_rate, 4),
                },
            )
        )
        claimed_uids.add(uid)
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
    scale: str,
    all_obs: Sequence[PieceObs],
    facts_by_uid: dict[str, list[FactRecord]],
) -> list[Pattern]:
    if not all_obs or not facts_by_uid:
        return []
    cfg = _cfg_for(scale)
    scale_label = SCALE_LABELS.get(scale, scale)

    eval_obs = [o for o in all_obs if not o.expert] if scale == "test_e" else list(all_obs)
    if not eval_obs:
        return []

    uid_tags = _uid_mechanic_tags(facts_by_uid)
    if not uid_tags:
        return []

    gains_sorted = sorted(o.gain_u for o in eval_obs)
    bg_med = _percentile(gains_sorted, 0.50)
    ref_bg = max(0.0, bg_med) if cfg.bg_zero_floor else bg_med
    p75 = _percentile(gains_sorted, 0.75)
    high_cut = max(cfg.high_cut_floor, p75)

    def is_high(o: PieceObs, cut: float) -> bool:
        return o.gain_u >= cut and (o.gain_u > ref_bg + 0.5 * cfg.min_excess if ref_bg >= cut else True)

    high_flags = [is_high(o, high_cut) for o in eval_obs]
    n_total = len(eval_obs)
    n_high_total = sum(high_flags)
    if n_high_total < MIN_BUILDS:
        high_cut = max(cfg.high_cut_fallback, p75)
        high_flags = [is_high(o, high_cut) for o in eval_obs]
        n_high_total = sum(high_flags)
    if n_high_total < MIN_BUILDS or n_high_total == n_total:
        return []

    tag_indices: dict[tuple[str, str], list[int]] = defaultdict(list)
    for idx, o in enumerate(eval_obs):
        for tag in uid_tags.get(o.uid, ()):
            tag_indices[tag].append(idx)

    half_total = [0, 0]
    half_high_total = [0, 0]
    obs_half: list[int] = []
    for idx, o in enumerate(eval_obs):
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

        high_obs = [eval_obs[i] for i in high_idxs]
        high_builds = {o.build for o in high_obs}
        if len(high_builds) < MIN_BUILDS:
            continue
        high_ascs = _distinct_asc(high_obs)
        if len(high_ascs) < MIN_ASCENDANCIES:
            continue
        high_pieces = {o.uid for o in high_obs}
        if len(high_pieces) < 2:
            continue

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

        builds_all = {eval_obs[i].build for i in idxs}
        build_high_share = len(high_builds) / len(builds_all)

        if lift < 1.5 or (rate_in - rate_out) < 0.15 or p_val > 0.005 or build_high_share < 0.45:
            continue

        half_ok = True
        for h in (0, 1):
            h_idxs = [i for i in idxs if obs_half[i] == h]
            h_high = [i for i in h_idxs if high_flags[i]]
            h_high_obs = [eval_obs[i] for i in h_high]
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
        ctx, where_txt = _summarize_where(high_obs, include_slot=False)
        ctx.update({"role": role, "resource": resource, "top_pieces": top_pieces})
        summary = (
            f"[{scale_label}] {len(high_pieces)} pieces in {len(high_builds)} high-gain builds "
            f"({len(high_ascs)} ascendancies) {where_txt}; {rate_in:.0%} high-gain rate vs "
            f"{rate_out:.0%} baseline ({lift:.1f}x lift, Fisher p={p_val:.4g}). "
            f"Top pieces: {', '.join(top_pieces)}"
        )
        patterns.append(
            Pattern(
                pattern_id=f"mechanic:{scale}:{role}:{resource}",
                pattern_type="mechanic",
                subject=f"{role}: {resource}",
                uid=None,
                confidence="confirmed" if half_ok else "tentative",
                builds=len(high_builds),
                ascendancies=len(high_ascs),
                classes=len(classes),
                score=lift * (rate_in - rate_out) * math.log1p(len(high_builds)),
                summary=summary,
                scale=scale,
                context=ctx,
                metrics={
                    "scale": scale,
                    "high_gain_pieces": len(high_pieces),
                    "high_rate": round(rate_in, 4),
                    "baseline_rate": round(rate_out, 4),
                    "lift": round(lift, 3),
                    "fisher_p": round(p_val, 6),
                    "high_cut": round(high_cut, 5),
                },
            )
        )
    return patterns


def _rank_patterns(patterns: list[Pattern]) -> list[Pattern]:
    type_order = {t: i for i, t in enumerate(PATTERN_TYPES)}
    scale_order = {s: i for i, s in enumerate(SCALE_ORDER)}
    return sorted(
        patterns,
        key=lambda p: (
            type_order.get(p.pattern_type, 99),
            scale_order.get(p.scale, 99),
            p.scale,
            0 if p.confidence == "confirmed" else 1,
            -p.score,
            -p.builds,
            p.pattern_id,
        ),
    )


def _detect_patterns_for_scale(
    scale: str,
    obs: list[PieceObs],
    cat: Catalog,
) -> list[Pattern]:
    by_uid: dict[str, list[PieceObs]] = defaultdict(list)
    by_family: dict[str, list[PieceObs]] = defaultdict(list)
    for o in obs:
        by_uid[o.uid].append(o)
        by_family[kind_family(o.kind)].append(o)

    # Strictly one piece-level type per uid (precedence: trap -> transfer -> unexplained -> value -> blind_spot).
    claimed_uids: set[str] = set()
    traps = _detect_traps(scale, by_uid, obs, by_family, cat, claimed_uids)
    transfers = _detect_transfer(scale, by_uid, obs, by_family, cat, claimed_uids)
    unexplained = _detect_unexplained(scale, by_uid, obs, by_family, cat, claimed_uids)
    values = _detect_value(scale, by_uid, obs, by_family, cat, claimed_uids)
    blind_spots = _detect_blind_spots(scale, by_uid, obs, cat, claimed_uids)
    mechanics = _detect_mechanics(scale, obs, cat.facts_by_uid)

    return values + transfers + blind_spots + traps + unexplained + mechanics


def detect_patterns(
    observations: Sequence[PieceObs],
    cat: Catalog,
) -> list[Pattern]:
    """Run all pattern detectors independently per scale on deduplicated observations."""
    obs = _dedup_observations(observations)
    if not obs:
        return []

    by_scale: dict[str, list[PieceObs]] = defaultdict(list)
    for o in obs:
        by_scale[o.scale].append(o)

    scale_keys = [s for s in SCALE_ORDER if s in by_scale] + sorted(
        s for s in by_scale if s not in SCALE_ORDER
    )

    all_patterns: list[Pattern] = []
    for scale in scale_keys:
        all_patterns.extend(_detect_patterns_for_scale(scale, by_scale[scale], cat))

    # Guarantee globally that each piece uid appears in at most one piece-level type.
    type_priority = {
        "trap": 0,
        "transfer": 1,
        "unexplained": 2,
        "value": 3,
        "blind_spot": 4,
    }
    winning_type_by_uid: dict[str, str] = {}
    for p in all_patterns:
        if p.uid is None or p.pattern_type not in type_priority:
            continue
        prev = winning_type_by_uid.get(p.uid)
        if prev is None or type_priority[p.pattern_type] < type_priority[prev]:
            winning_type_by_uid[p.uid] = p.pattern_type

    filtered = [
        p
        for p in all_patterns
        if p.uid is None
        or p.pattern_type not in type_priority
        or winning_type_by_uid.get(p.uid) == p.pattern_type
    ]

    return _rank_patterns(filtered)


def _shuffle_once(
    obs: Sequence[PieceObs],
    cat: Catalog,
    rng: random.Random,
) -> tuple[list[PieceObs], Catalog]:
    """Permute gains, expert flags, and uid->fact/ladder mappings strictly within each scale."""
    if not obs:
        return [], cat

    by_scale: dict[str, list[PieceObs]] = defaultdict(list)
    for o in obs:
        by_scale[o.scale].append(o)

    shuffled_obs: list[PieceObs] = []
    for scale in sorted(by_scale):
        s_list = by_scale[scale]
        n = len(s_list)
        by_build: dict[str, list[int]] = defaultdict(list)
        for idx, o in enumerate(s_list):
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

        for idx, o in enumerate(s_list):
            g_src = s_list[gain_perm[idx]]
            e_src = s_list[exp_perm[idx]]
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
                    scale=o.scale,
                    raw_gain_u=g_src.raw_gain_u,
                    beats_expert=g_src.beats_expert,
                    replaced_name=g_src.replaced_name,
                    pick_rate=g_src.pick_rate,
                    review_quotes=o.review_quotes,
                )
            )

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
