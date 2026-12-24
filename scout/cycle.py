"""Step-by-step combo cycle simulator and break-even calculator for poe2-scout."""

from __future__ import annotations

import math
from dataclasses import dataclass, replace
from typing import Any, Mapping, Sequence

VALID_ACTORS = frozenset({"player", "ally", "enemy"})
SCENARIOS = ("pessimistic", "likely", "optimistic")
CALCULATOR_LABEL = "calculator, not in-game"
_EPS = 1e-12
_MAX_EVENTS = 60_000
_MAX_ZERO_TIME_LOOPS = 256


@dataclass(frozen=True)
class _ResourceDef:
    key: tuple[str, str]  # (holder, name)
    cap: float | None
    start: float
    expiry: float | None


@dataclass(frozen=True)
class _StepSpec:
    name: str
    actor: str
    seconds: float
    repeat: int
    parallel: bool
    produces: tuple[tuple[tuple[str, str], float, float | None], ...]
    consumes: tuple[tuple[tuple[str, str], float], ...]


@dataclass
class _PipelineState:
    name: str
    steps: list[_StepSpec]
    step_idx: int = 0
    rep_idx: int = 0
    phase: str = "ready"  # ready | running | waiting | done
    end_t: float = 0.0
    active_step: _StepSpec | None = None
    cycles_completed: int = 0
    cycle_had_exec: bool = False
    cycle_start_t: float = 0.0
    waited_for: set[tuple[str, str]] | None = None

    def __post_init__(self) -> None:
        if self.waited_for is None:
            self.waited_for = set()

    def advance(self, now: float) -> bool:
        """Advance to the next repetition/step. Return True if a cycle wrapped."""
        step = self.steps[self.step_idx]
        self.rep_idx += 1
        if self.rep_idx < step.repeat:
            return False
        self.rep_idx = 0
        self.step_idx += 1
        if self.step_idx >= len(self.steps):
            self.step_idx = 0
            self.cycles_completed += 1
            return True
        return False


def _is_number(val: Any) -> bool:
    return isinstance(val, (int, float)) and not isinstance(val, bool)


def _check_finite(val: Any, field: str, *, allow_zero: bool = True, as_int: bool = False) -> float:
    if not _is_number(val):
        raise ValueError(f"{field} must be a number, got {val!r}.")
    num = float(val)
    if not math.isfinite(num):
        raise ValueError(f"{field} must be finite, got {val!r}.")
    if allow_zero:
        if num < 0.0:
            raise ValueError(f"{field} must be >= 0, got {val!r}.")
    else:
        if num <= 0.0:
            raise ValueError(f"{field} must be > 0, got {val!r}.")
    if as_int:
        if int(num) != num or num < 1:
            raise ValueError(f"{field} must be an integer >= 1, got {val!r}.")
    return num


def _unwrap_assumed(raw: Any, field: str, assumed: list[str]) -> Any:
    """Support optional {'value'|'range': ..., 'assumed': True} wrappers."""
    if isinstance(raw, Mapping) and ("value" in raw or "range" in raw):
        if raw.get("assumed"):
            assumed.append(field)
        return raw["value"] if "value" in raw else raw["range"]
    return raw


def _parse_triple(
    raw: Any,
    field: str,
    *,
    higher_is_better: bool,
    assumed: list[str],
    allow_zero: bool = True,
    as_int: bool = False,
) -> tuple[float, float, float]:
    """Parse scalar or [pessimistic, likely, optimistic] into ordered (pess, likely, opt)."""
    val = _unwrap_assumed(raw, field, assumed)
    if _is_number(val):
        n = _check_finite(val, field, allow_zero=allow_zero, as_int=as_int)
        return (n, n, n)
    if isinstance(val, (list, tuple)):
        if len(val) != 3:
            raise ValueError(
                f"{field} range must contain exactly 3 values [pessimistic, likely, optimistic], got {len(val)}."
            )
        nums = [
            _check_finite(item, f"{field}[{idx}]", allow_zero=allow_zero, as_int=as_int)
            for idx, item in enumerate(val)
        ]
        lo, mid, hi = sorted(nums)
        return (lo, mid, hi) if higher_is_better else (hi, mid, lo)
    raise ValueError(
        f"{field} must be a number or 3-element [pessimistic, likely, optimistic] list, got {raw!r}."
    )


def _split_holder_key(raw_key: str) -> tuple[str | None, str]:
    if not isinstance(raw_key, str) or not raw_key.strip():
        raise ValueError(f"Resource name must be a non-empty string, got {raw_key!r}.")
    if ":" in raw_key:
        prefix, rest = raw_key.split(":", 1)
        if prefix in VALID_ACTORS:
            if not rest.strip():
                raise ValueError(f"Resource name after holder prefix cannot be empty: {raw_key!r}.")
            return prefix, rest.strip()
        raise ValueError(
            f"Invalid resource holder {prefix!r} in {raw_key!r}; expected one of {sorted(VALID_ACTORS)}."
        )
    return None, raw_key.strip()


def _format_key(key: tuple[str, str]) -> str:
    return f"{key[0]}:{key[1]}"


def _lookup_range_override(ranges: Mapping[str, Any], *paths: str) -> Any:
    for p in paths:
        if p in ranges:
            return ranges[p]
    return None


def _merge_active_time(intervals: Sequence[tuple[float, float]], start: float, end: float) -> float:
    """Return total duration covered by union of intervals clipped to [start, end]."""
    if end <= start:
        return 0.0
    clipped: list[tuple[float, float]] = []
    for a, b in intervals:
        lo = max(start, a)
        hi = min(end, b)
        if hi > lo:
            clipped.append((lo, hi))
    if not clipped:
        return 0.0
    clipped.sort()
    total = 0.0
    cur_a, cur_b = clipped[0]
    for a, b in clipped[1:]:
        if a <= cur_b:
            if b > cur_b:
                cur_b = b
        else:
            total += cur_b - cur_a
            cur_a, cur_b = a, b
    total += cur_b - cur_a
    return total


class _ResourcePool:
    """Tracks per-(holder, resource) stacks with cap and per-lot expiry."""

    def __init__(self, defs: Mapping[tuple[str, str], _ResourceDef]) -> None:
        self.defs: dict[tuple[str, str], _ResourceDef] = dict(defs)
        self.lots: dict[tuple[str, str], list[list[float]]] = {}
        self.expired_counts: dict[tuple[str, str], int] = {}
        self.capped_counts: dict[tuple[str, str], int] = {}
        self.deficit_counts: dict[tuple[str, str], int] = {}
        self.peak_stock: dict[tuple[str, str], float] = {}
        self.min_stock: dict[tuple[str, str], float] = {}

        for key, rdef in self.defs.items():
            init_amt = rdef.start
            if rdef.cap is not None and init_amt > rdef.cap:
                init_amt = rdef.cap
            self.lots[key] = []
            if init_amt > _EPS:
                exp = rdef.expiry if rdef.expiry is not None else math.inf
                self.lots[key].append([exp, init_amt])
            self.peak_stock[key] = init_amt
            self.min_stock[key] = init_amt

    def ensure_key(self, key: tuple[str, str]) -> _ResourceDef:
        rdef = self.defs.get(key)
        if rdef is None:
            rdef = _ResourceDef(key=key, cap=None, start=0.0, expiry=None)
            self.defs[key] = rdef
            self.lots[key] = []
            self.peak_stock[key] = 0.0
            self.min_stock[key] = 0.0
        return rdef

    def expire(self, now: float) -> set[tuple[str, str]]:
        expired_keys: set[tuple[str, str]] = set()
        for key, stack in self.lots.items():
            if not stack:
                continue
            kept = [lot for lot in stack if lot[0] > now + _EPS]
            if len(kept) != len(stack):
                self.lots[key] = kept
                self.expired_counts[key] = self.expired_counts.get(key, 0) + (len(stack) - len(kept))
                expired_keys.add(key)
                cur = self.amount(key)
                if cur < self.min_stock[key]:
                    self.min_stock[key] = cur
        return expired_keys

    def next_expiry(self, keys: Sequence[tuple[str, str]] | set[tuple[str, str]], now: float) -> float:
        earliest = math.inf
        for key in keys:
            for exp, amt in self.lots.get(key, ()):
                if amt > _EPS and exp > now + _EPS and exp < earliest:
                    earliest = exp
        return earliest

    def amount(self, key: tuple[str, str]) -> float:
        return sum(lot[1] for lot in self.lots.get(key, ()))

    def missing(self, consumes: Sequence[tuple[tuple[str, str], float]]) -> list[tuple[str, str]]:
        miss: list[tuple[str, str]] = []
        for key, amt in consumes:
            if amt <= _EPS:
                continue
            if self.amount(key) + _EPS < amt:
                miss.append(key)
        return miss

    def consume(self, consumes: Sequence[tuple[tuple[str, str], float]]) -> None:
        for key, amt in consumes:
            if amt <= _EPS:
                continue
            self.ensure_key(key)
            need = amt
            stack = self.lots[key]
            # FIFO: consume soonest-expiring lots first
            while need > _EPS and stack:
                lot = stack[0]
                if lot[1] <= need + _EPS:
                    need -= lot[1]
                    stack.pop(0)
                else:
                    lot[1] -= need
                    need = 0.0
            cur = self.amount(key)
            if cur < self.min_stock[key]:
                self.min_stock[key] = cur

    def produce(
        self,
        produces: Sequence[tuple[tuple[str, str], float, float | None]],
        now: float,
    ) -> set[tuple[str, str]]:
        changed: set[tuple[str, str]] = set()
        for key, amt, override_expiry in produces:
            if amt <= _EPS:
                continue
            rdef = self.ensure_key(key)
            eff_exp = override_expiry if override_expiry is not None else rdef.expiry
            exp_t = now + eff_exp if eff_exp is not None else math.inf
            stack = self.lots[key]
            stack.append([exp_t, amt])
            stack.sort(key=lambda item: item[0])

            if rdef.cap is not None:
                total = self.amount(key)
                if total > rdef.cap + _EPS:
                    overflow = total - rdef.cap
                    self.capped_counts[key] = self.capped_counts.get(key, 0) + 1
                    # Drop oldest/soonest-expiring lots when capped
                    while overflow > _EPS and stack:
                        lot = stack[0]
                        if lot[1] <= overflow + _EPS:
                            overflow -= lot[1]
                            stack.pop(0)
                        else:
                            lot[1] -= overflow
                            overflow = 0.0
            cur = self.amount(key)
            if cur > self.peak_stock[key]:
                self.peak_stock[key] = cur
            changed.add(key)
        return changed

    def snapshot(self, now: float) -> tuple[tuple[str, tuple[tuple[float | None, float], ...]], ...]:
        items: list[tuple[str, tuple[tuple[float | None, float], ...]]] = []
        for key in sorted(self.lots):
            lots_norm = tuple(
                (None if math.isinf(exp) else round(exp - now, 6), round(amt, 6))
                for exp, amt in self.lots[key]
                if amt > _EPS
            )
            items.append((_format_key(key), lots_norm))
        return tuple(items)


def _simulate_scenario(
    steps: list[_StepSpec],
    resource_defs: dict[tuple[str, str], _ResourceDef],
    payoff_step: str,
    payoff_seconds: float,
    dps_on: float,
    setup_dps: float,
    best_alt_dps: float,
) -> dict[str, Any]:
    pool = _ResourcePool(resource_defs)

    # Check static cap < consume impossibility
    cap_too_low: list[tuple[str, str]] = []
    for st in steps:
        for key, amt in st.consumes:
            rdef = pool.ensure_key(key)
            if rdef.cap is not None and amt > rdef.cap + _EPS:
                cap_too_low.append(key)

    main_steps = [s for s in steps if not s.parallel]
    par_by_actor: dict[str, list[_StepSpec]] = {}
    for s in steps:
        if s.parallel:
            par_by_actor.setdefault(s.actor, []).append(s)

    pipelines: list[_PipelineState] = []
    for actor, psteps in par_by_actor.items():
        pipelines.append(_PipelineState(name=f"parallel:{actor}", steps=psteps))
    if main_steps:
        pipelines.append(_PipelineState(name="main", steps=main_steps))

    # Map which resources each pipeline can produce
    prod_by_pipe: dict[str, set[tuple[str, str]]] = {}
    for pipe in pipelines:
        produced: set[tuple[str, str]] = set()
        for st in pipe.steps:
            for key, amt, _ in st.produces:
                if amt > _EPS:
                    produced.add(key)
        prod_by_pipe[pipe.name] = produced

    produced_by_other: dict[str, set[tuple[str, str]]] = {}
    for pipe in pipelines:
        others: set[tuple[str, str]] = set()
        for other_name, keys in prod_by_pipe.items():
            if other_name != pipe.name:
                others.update(keys)
        produced_by_other[pipe.name] = others

    # Reference cycle time for warm-up and measurement horizons
    pipe_periods = [
        sum(st.seconds * st.repeat for st in pipe.steps)
        for pipe in pipelines
    ]
    positive_periods = [p for p in pipe_periods if p > _EPS]
    t_ref = max(positive_periods) if positive_periods else 1.0
    max_expiry = max(
        (r.expiry for r in pool.defs.values() if r.expiry is not None),
        default=0.0,
    )
    t_warm = max(25.0 * t_ref, 3.0 * max_expiry, 3.0 * payoff_seconds, 1.0)
    t_max = t_warm + max(80.0 * t_ref, 10.0 * payoff_seconds, 10.0)

    intervals: list[tuple[float, float]] = []
    payoff_times: list[float] = []
    payoff_attempts = 0
    payoff_failures = 0
    payoff_missing_keys: set[tuple[str, str]] = set()
    waited_on_parallel = False
    instant_infinite_payoff = False

    seen_states: dict[Any, float] = {}
    exact_window: tuple[float, float] | None = None

    now = 0.0
    events = 0

    def _finish_step(pipe: _PipelineState, st: _StepSpec) -> set[tuple[str, str]]:
        nonlocal exact_window
        changed = pool.produce(st.produces, now)
        if st.name == payoff_step:
            payoff_times.append(now)
            if payoff_seconds > _EPS:
                intervals.append((now, now + payoff_seconds))
            if now >= t_warm - _EPS and exact_window is None:
                # Snapshot AFTER producing and BEFORE advancing is equivalent to after advancing;
                # advance first below, then check state? Check state right after step advances.
                pass
        return changed

    def _pipe_snapshot() -> tuple[Any, ...]:
        out: list[Any] = []
        for p in pipelines:
            rem = round(p.end_t - now, 6) if p.phase == "running" else None
            out.append((p.name, p.step_idx, p.rep_idx, p.phase, rem))
        return tuple(out)

    while events < _MAX_EVENTS and now <= t_max + _EPS and exact_window is None:
        events += 1
        expired_keys = pool.expire(now)
        produced_now: set[tuple[str, str]] = set()
        payoff_fired_now = False

        # 1. Complete any running pipelines whose step finishes at `now`
        # Parallel pipelines complete before main so producers resolve before consumers.
        for pipe in pipelines:
            if pipe.phase == "running" and pipe.end_t <= now + _EPS:
                st = pipe.active_step
                pipe.active_step = None
                pipe.phase = "ready"
                if st is not None:
                    produced_now.update(_finish_step(pipe, st))
                    if st.name == payoff_step:
                        payoff_fired_now = True
                    wrapped = pipe.advance(now)
                    if wrapped:
                        pipe.cycle_had_exec = False
                        pipe.cycle_start_t = now

        # 2. Wake waiting pipelines if resources changed (produced or expired)
        if produced_now or expired_keys:
            for pipe in pipelines:
                if pipe.phase == "waiting":
                    pipe.phase = "ready"

        # 3. Execute ready pipelines (including 0-second steps) until stable at `now`
        zero_guard = 0
        made_progress = True
        while made_progress and zero_guard < _MAX_ZERO_TIME_LOOPS and exact_window is None:
            made_progress = False
            zero_guard += 1
            for pipe in pipelines:
                if pipe.phase != "ready":
                    continue
                st = pipe.steps[pipe.step_idx]
                if st.name == payoff_step:
                    payoff_attempts += 1
                missing = pool.missing(st.consumes)
                if not missing:
                    pool.consume(st.consumes)
                    pipe.cycle_had_exec = True
                    if st.seconds <= _EPS:
                        produced_now.update(_finish_step(pipe, st))
                        if st.name == payoff_step:
                            payoff_fired_now = True
                        wrapped = pipe.advance(now)
                        if wrapped:
                            if now <= pipe.cycle_start_t + _EPS:
                                # Entire cycle took 0 time!
                                if payoff_fired_now and payoff_seconds > _EPS and not st.consumes:
                                    instant_infinite_payoff = True
                                    break
                                if zero_guard >= 16 and payoff_fired_now and payoff_seconds > _EPS:
                                    instant_infinite_payoff = True
                                    break
                            pipe.cycle_had_exec = False
                            pipe.cycle_start_t = now
                        made_progress = True
                        # Wake any waiting pipeline right away
                        if produced_now:
                            for wp in pipelines:
                                if wp.phase == "waiting":
                                    wp.phase = "ready"
                    else:
                        pipe.phase = "running"
                        pipe.active_step = st
                        pipe.end_t = now + st.seconds
                        made_progress = True
                else:
                    for mk in missing:
                        pool.deficit_counts[mk] = pool.deficit_counts.get(mk, 0) + 1
                    if st.name == payoff_step:
                        payoff_failures += 1
                        payoff_missing_keys.update(missing)

                    other_can_make = [
                        mk for mk in missing
                        if mk in produced_by_other[pipe.name]
                        and any(
                            op.phase in ("ready", "running")
                            for op in pipelines
                            if op.name != pipe.name and mk in prod_by_pipe[op.name]
                        )
                    ]
                    self_can_make = [mk for mk in missing if mk in prod_by_pipe[pipe.name]]
                    if other_can_make and not self_can_make:
                        pipe.phase = "waiting"
                        pipe.waited_for.update(other_can_make)
                        if pipe.name == "main":
                            waited_on_parallel = True
                    else:
                        wrapped = pipe.advance(now)
                        if wrapped:
                            if not pipe.cycle_had_exec and now <= pipe.cycle_start_t + _EPS:
                                # Full cycle without any step running or time passing -> stalled
                                if other_can_make:
                                    pipe.phase = "waiting"
                                    pipe.waited_for.update(other_can_make)
                                    if pipe.name == "main":
                                        waited_on_parallel = True
                                else:
                                    pipe.phase = "done"
                            else:
                                pipe.cycle_had_exec = False
                                pipe.cycle_start_t = now
                                made_progress = True
                        else:
                            made_progress = True

            if instant_infinite_payoff:
                break

        if instant_infinite_payoff:
            break

        # 4. Exact steady-state period detection on payoff triggers after warm-up
        if payoff_fired_now and now >= t_warm - _EPS and exact_window is None:
            sig = (pool.snapshot(now), _pipe_snapshot())
            prev_t = seen_states.get(sig)
            if prev_t is not None and now - prev_t > 1e-9:
                exact_window = (prev_t, now)
                break
            seen_states[sig] = now

        # 5. Advance to the next event time
        next_t = math.inf
        for pipe in pipelines:
            if pipe.phase == "running" and pipe.end_t < next_t:
                next_t = pipe.end_t
        for pipe in pipelines:
            if pipe.phase == "waiting":
                # Also wake if a resource this step already holds expires while waiting
                st = pipe.steps[pipe.step_idx]
                held_keys = [k for k, _ in st.consumes if k not in pipe.waited_for]
                if held_keys:
                    exp_t = pool.next_expiry(held_keys, now)
                    if exp_t < next_t:
                        next_t = exp_t

        if math.isinf(next_t):
            break
        if next_t <= now + _EPS:
            next_t = now + 1e-9
        now = next_t

    # Compute steady-state uptime
    if payoff_seconds <= _EPS:
        uptime = 0.0
        window_seconds = 0.0
    elif instant_infinite_payoff:
        uptime = 1.0
        window_seconds = 0.0
    elif exact_window is not None:
        w_start, w_end = exact_window
        window_seconds = w_end - w_start
        active = _merge_active_time(intervals, w_start, w_end)
        uptime = min(1.0, max(0.0, active / window_seconds))
    else:
        # Check if payoffs kept firing after warm-up or stalled earlier
        late_payoffs = [t for t in payoff_times if t >= t_warm - _EPS]
        if not late_payoffs:
            uptime = 0.0
            window_seconds = max(0.0, now - t_warm)
        elif len(late_payoffs) >= 2 and late_payoffs[-1] - late_payoffs[0] > _EPS:
            w_start = late_payoffs[0]
            w_end = late_payoffs[-1]
            window_seconds = w_end - w_start
            active = _merge_active_time(intervals, w_start, w_end)
            uptime = min(1.0, max(0.0, active / window_seconds))
        else:
            w_start = t_warm
            w_end = max(now, w_start)
            window_seconds = w_end - w_start
            if window_seconds <= _EPS:
                uptime = 1.0 if intervals else 0.0
            else:
                active = _merge_active_time(intervals, w_start, w_end)
                uptime = min(1.0, max(0.0, active / window_seconds))

    # Effective DPS: dps_on while payoff is ON, setup_dps while payoff is OFF
    damage = uptime * dps_on + (1.0 - uptime) * setup_dps

    # Break-even uptime for this scenario
    be_uptime, be_status = _break_even(dps_on, setup_dps, best_alt_dps)

    # Identify bottleneck for this scenario
    bottleneck = _diagnose_bottleneck(
        steps=steps,
        payoff_step=payoff_step,
        payoff_seconds=payoff_seconds,
        uptime=uptime,
        dps_on=dps_on,
        setup_dps=setup_dps,
        best_alt_dps=best_alt_dps,
        payoff_times=payoff_times,
        payoff_failures=payoff_failures,
        payoff_missing_keys=payoff_missing_keys,
        cap_too_low=cap_too_low,
        pool=pool,
        waited_on_parallel=waited_on_parallel,
    )

    late = [t for t in payoff_times if t >= t_warm - _EPS]
    loop_seconds = (late[-1] - late[0]) / (len(late) - 1) if len(late) > 1 else None
    return {
        "loop_seconds": loop_seconds,
        "payoff_seconds": payoff_seconds,
        "uptime": uptime,
        "damage": damage,
        "break_even_uptime": be_uptime,
        "break_even_status": be_status,
        "best_alternative_dps": best_alt_dps,
        "dps_on": dps_on,
        "setup_dps": setup_dps,
        "bottleneck": bottleneck,
        "payoff_triggers": len(payoff_times),
        "payoff_failures": payoff_failures,
        "steady_state_window_seconds": window_seconds,
        "exact_period_found": exact_window is not None,
        "resource_peaks": {_format_key(k): v for k, v in sorted(pool.peak_stock.items())},
        "resource_mins": {_format_key(k): v for k, v in sorted(pool.min_stock.items())},
    }


def _break_even(dps_on: float, setup_dps: float, best_alt: float) -> tuple[float | None, str]:
    """Compute break-even uptime solving u*dps_on + (1-u)*setup_dps == best_alt."""
    if setup_dps >= best_alt - _EPS and dps_on >= best_alt - _EPS:
        return (0.0, "always_better")
    if dps_on <= best_alt + _EPS and setup_dps < best_alt - _EPS:
        return (None, "never_better")
    denom = dps_on - setup_dps
    if abs(denom) <= _EPS:
        if setup_dps >= best_alt - _EPS:
            return (0.0, "always_better")
        return (None, "never_better")
    u = (best_alt - setup_dps) / denom
    if u <= 0.0:
        return (0.0, "always_better")
    if u > 1.0 + _EPS:
        return (None, "never_better")
    return (min(1.0, max(0.0, u)), "needs_uptime")


def _diagnose_bottleneck(
    *,
    steps: list[_StepSpec],
    payoff_step: str,
    payoff_seconds: float,
    uptime: float,
    dps_on: float,
    setup_dps: float,
    best_alt_dps: float,
    payoff_times: list[float],
    payoff_failures: int,
    payoff_missing_keys: set[tuple[str, str]],
    cap_too_low: list[tuple[str, str]],
    pool: _ResourcePool,
    waited_on_parallel: bool,
) -> str:
    if payoff_seconds <= _EPS:
        return "no payoff duration (payoff.seconds is 0)"

    if uptime <= _EPS:
        if cap_too_low:
            names = ", ".join(_format_key(k) for k in sorted(set(cap_too_low)))
            return f"resource cap below required consume amount ({names})"
        expired_missing = [k for k in sorted(payoff_missing_keys) if pool.expired_counts.get(k, 0) > 0]
        if expired_missing:
            names = ", ".join(_format_key(k) for k in expired_missing)
            return f"resource expiry before payoff ({names})"
        if payoff_missing_keys:
            names = ", ".join(_format_key(k) for k in sorted(payoff_missing_keys))
            return f"resource deficit ({names} unavailable for payoff)"
        return "payoff never fires in steady state"

    if dps_on <= best_alt_dps + _EPS and setup_dps < best_alt_dps - _EPS:
        return "payoff dps_on does not exceed best_alternative_dps"

    if uptime >= 1.0 - 1e-9:
        return "none (buff duration meets or exceeds refresh interval; uptime capped at 1)"

    if waited_on_parallel:
        par_names = [s.name for s in steps if s.parallel]
        label = ", ".join(par_names) if par_names else "parallel setup"
        return f"parallel setup cadence ({label})"

    if payoff_failures > 0 and payoff_missing_keys:
        names = ", ".join(_format_key(k) for k in sorted(payoff_missing_keys))
        return f"resource generation rate ({names})"

    setup_steps = [s for s in steps if not s.parallel and s.name != payoff_step and s.seconds > _EPS]
    if setup_steps:
        slowest = max(setup_steps, key=lambda s: s.seconds * s.repeat)
        return f"setup time ({slowest.name}: {slowest.seconds * slowest.repeat:.3g}s per cycle)"

    return f"cycle refresh time ({payoff_step})"


def _parse_resource_effects(
    raw: Any,
    *,
    field: str,
    step_actor: str,
    declared_holder: Mapping[str, str],
    declared_names: set[str],
    is_produce: bool,
    assumed: list[str],
) -> tuple[list[tuple[tuple[str, str], tuple[float, float, float], tuple[float | None, float | None, float | None]]], set[tuple[str, str]]]:
    """Parse produces/consumes mapping or list into per-scenario triples."""
    out: list[tuple[tuple[str, str], tuple[float, float, float], tuple[float | None, float | None, float | None]]] = []
    undeclared: set[tuple[str, str]] = set()
    if raw is None:
        return out, undeclared

    entries: list[tuple[str, Any, str | None, Any]] = []
    if isinstance(raw, Mapping):
        for rkey, rval in raw.items():
            if isinstance(rval, Mapping) and ("amount" in rval or "holder" in rval or "expiry" in rval):
                entries.append((rkey, rval.get("amount", 1), rval.get("holder"), rval.get("expiry")))
            else:
                entries.append((rkey, rval, None, None))
    elif isinstance(raw, (list, tuple)):
        for idx, item in enumerate(raw):
            if not isinstance(item, Mapping) or "resource" not in item:
                raise ValueError(f"{field}[{idx}] must be an object with 'resource'.")
            entries.append((
                item["resource"],
                item.get("amount", 1),
                item.get("holder"),
                item.get("expiry"),
            ))
    else:
        raise ValueError(f"{field} must be a mapping or list, got {raw!r}.")

    for rkey, raw_amt, explicit_holder, raw_exp in entries:
        prefix_holder, res_name = _split_holder_key(rkey)
        if explicit_holder is not None:
            if explicit_holder not in VALID_ACTORS:
                raise ValueError(f"{field}.{rkey} has invalid holder {explicit_holder!r}.")
            holder = explicit_holder
        elif prefix_holder is not None:
            holder = prefix_holder
        elif res_name in declared_holder:
            holder = declared_holder[res_name]
        else:
            holder = step_actor

        amt_triple = _parse_triple(
            raw_amt,
            f"{field}.{rkey}",
            higher_is_better=is_produce,
            assumed=assumed,
            allow_zero=True,
        )
        if raw_exp is not None:
            exp_triple: tuple[float | None, float | None, float | None] = _parse_triple(
                raw_exp,
                f"{field}.{rkey}.expiry",
                higher_is_better=True,
                assumed=assumed,
                allow_zero=False,
            )
        else:
            exp_triple = (None, None, None)

        full_key = (holder, res_name)
        if res_name not in declared_names and _format_key(full_key) not in declared_names:
            undeclared.add(full_key)
        out.append((full_key, amt_triple, exp_triple))

    return out, undeclared


def cycle(spec: dict[str, Any]) -> dict[str, Any]:
    """Simulate a combo loop step by step and evaluate break-even and verdict."""
    if not isinstance(spec, Mapping):
        raise ValueError("cycle spec must be a dict.")

    assumed: list[str] = []

    raw_ranges = spec.get("ranges")
    if raw_ranges is None:
        ranges: Mapping[str, Any] = {}
    elif isinstance(raw_ranges, Mapping):
        ranges = raw_ranges
    else:
        raise ValueError("ranges must be a dict when provided.")

    # Caller-marked assumed fields
    for src in (spec.get("assumed"), ranges.get("assumed")):
        if src is None:
            continue
        if not isinstance(src, (list, tuple)) or not all(isinstance(x, str) and x.strip() for x in src):
            raise ValueError("assumed must be a list of non-empty strings.")
        for item in src:
            assumed.append(item.strip())

    # 1. Resources
    raw_resources = spec.get("resources")
    if raw_resources is None:
        raw_resources = {}
    elif not isinstance(raw_resources, Mapping):
        raise ValueError("resources must be a dict.")

    declared_holder: dict[str, str] = {}
    declared_names: set[str] = set()
    # Templates: either specific (holder, name) or holder-agnostic ("*", name)
    res_templates: dict[tuple[str, str], tuple[
        tuple[float | None, float | None, float | None],
        tuple[float, float, float],
        tuple[float | None, float | None, float | None],
    ]] = {}

    lockouts = {}
    for rkey, rcfg in raw_resources.items():
        if not isinstance(rcfg, Mapping):
            raise ValueError(f"resources[{rkey!r}] must be a dict.")
        prefix_holder, res_name = _split_holder_key(rkey)
        cfg_holder = rcfg.get("holder")
        if cfg_holder is not None:
            if cfg_holder not in VALID_ACTORS:
                raise ValueError(f"resources[{rkey!r}].holder must be one of {sorted(VALID_ACTORS)}, got {cfg_holder!r}.")
            if prefix_holder is not None and prefix_holder != cfg_holder:
                raise ValueError(f"Conflicting holders in resources[{rkey!r}]: {prefix_holder!r} vs {cfg_holder!r}.")
            eff_holder: str | None = cfg_holder
        else:
            eff_holder = prefix_holder

        declared_names.add(rkey)
        if eff_holder is not None and res_name not in declared_holder and prefix_holder is None:
            declared_holder[res_name] = eff_holder
        if eff_holder is None:
            declared_names.add(res_name)

        res_assumed = rcfg.get("assumed")
        if res_assumed is True:
            assumed.append(f"resources.{rkey}")
        elif isinstance(res_assumed, (list, tuple)):
            for f in res_assumed:
                if isinstance(f, str) and f.strip():
                    assumed.append(f"resources.{rkey}.{f.strip()}")

        cap_raw = _lookup_range_override(ranges, f"resources.{rkey}.cap")
        if cap_raw is None:
            cap_raw = rcfg.get("cap")
        if cap_raw is None:
            cap_triple: tuple[float | None, float | None, float | None] = (None, None, None)
            assumed.append(f"resources.{rkey}.cap")
        else:
            cap_triple = _parse_triple(
                cap_raw,
                f"resources.{rkey}.cap",
                higher_is_better=True,
                assumed=assumed,
                allow_zero=True,
            )

        start_raw = _lookup_range_override(ranges, f"resources.{rkey}.start")
        if start_raw is None:
            start_raw = rcfg.get("start")
        if start_raw is None:
            start_triple = (0.0, 0.0, 0.0)
        else:
            start_triple = _parse_triple(
                start_raw,
                f"resources.{rkey}.start",
                higher_is_better=True,
                assumed=assumed,
                allow_zero=True,
            )

        exp_raw = _lookup_range_override(ranges, f"resources.{rkey}.expiry", f"resources.{rkey}.duration")
        if exp_raw is None:
            exp_raw = rcfg.get("expiry") if "expiry" in rcfg else rcfg.get("duration")
        if exp_raw is None:
            exp_triple: tuple[float | None, float | None, float | None] = (None, None, None)
        else:
            exp_triple = _parse_triple(
                exp_raw,
                f"resources.{rkey}.expiry",
                higher_is_better=True,
                assumed=assumed,
                allow_zero=False,
            )

        if any(word in res_name.casefold() for word in ("immunity", "lockout")):
            lockouts[rkey] = exp_triple

        tpl_key = (eff_holder if eff_holder is not None else "*", res_name)
        res_templates[tpl_key] = (cap_triple, start_triple, exp_triple)

    # 2. Steps
    raw_steps = spec.get("steps")
    if not isinstance(raw_steps, (list, tuple)) or not raw_steps:
        raise ValueError("steps must be a non-empty list of step objects.")

    parsed_steps_by_scen: list[list[_StepSpec]] = [[], [], []]
    step_names: set[str] = set()
    used_resource_keys: set[tuple[str, str]] = set()
    undeclared_keys: set[tuple[str, str]] = set()

    for idx, raw_st in enumerate(raw_steps):
        if not isinstance(raw_st, Mapping):
            raise ValueError(f"steps[{idx}] must be a dict.")
        name = raw_st.get("name")
        if not isinstance(name, str) or not name.strip():
            raise ValueError(f"steps[{idx}].name must be a non-empty string.")
        name = name.strip()
        if name in step_names:
            raise ValueError(f"Duplicate step name {name!r}.")
        step_names.add(name)

        actor = raw_st.get("actor")
        if not isinstance(actor, str) or actor not in VALID_ACTORS:
            raise ValueError(
                f"Step {name!r} has invalid actor {actor!r}; expected one of {sorted(VALID_ACTORS)}."
            )

        st_assumed = raw_st.get("assumed")
        if isinstance(st_assumed, str) and st_assumed.strip():
            assumed.append(f"steps.{name}.{st_assumed.strip()}")
        elif st_assumed is True:
            assumed.append(f"steps.{name}")
        elif isinstance(st_assumed, (list, tuple)):
            for f in st_assumed:
                if isinstance(f, str) and f.strip():
                    assumed.append(f"steps.{name}.{f.strip()}")

        sec_raw = _lookup_range_override(ranges, f"steps.{name}.seconds", f"{name}.seconds")
        if sec_raw is None:
            sec_raw = raw_st.get("seconds")
        if sec_raw is None:
            raise ValueError(f"Step {name!r} is missing required 'seconds' timing (no default timings).")
        sec_triple = _parse_triple(
            sec_raw,
            f"steps.{name}.seconds",
            higher_is_better=False,
            assumed=assumed,
            allow_zero=True,
        )

        rep_raw = _lookup_range_override(ranges, f"steps.{name}.repeat", f"{name}.repeat")
        if rep_raw is None:
            rep_raw = raw_st.get("repeat", 1)
        rep_triple = _parse_triple(
            rep_raw,
            f"steps.{name}.repeat",
            higher_is_better=False,
            assumed=assumed,
            allow_zero=False,
            as_int=True,
        )

        parallel = raw_st.get("parallel", False)
        if not isinstance(parallel, bool):
            raise ValueError(f"Step {name!r} field 'parallel' must be a boolean, got {parallel!r}.")

        prod_list, prod_undecl = _parse_resource_effects(
            raw_st.get("produces"),
            field=f"steps.{name}.produces",
            step_actor=actor,
            declared_holder=declared_holder,
            declared_names=declared_names,
            is_produce=True,
            assumed=assumed,
        )
        cons_list, cons_undecl = _parse_resource_effects(
            raw_st.get("consumes"),
            field=f"steps.{name}.consumes",
            step_actor=actor,
            declared_holder=declared_holder,
            declared_names=declared_names,
            is_produce=False,
            assumed=assumed,
        )
        undeclared_keys.update(prod_undecl)
        undeclared_keys.update(cons_undecl)
        for k, _, _ in prod_list:
            used_resource_keys.add(k)
        for k, _, _ in cons_list:
            used_resource_keys.add(k)

        for s_idx in range(3):
            parsed_steps_by_scen[s_idx].append(
                _StepSpec(
                    name=name,
                    actor=actor,
                    seconds=sec_triple[s_idx],
                    repeat=int(rep_triple[s_idx]),
                    parallel=parallel,
                    produces=tuple((k, amt[s_idx], exp[s_idx]) for k, amt, exp in prod_list),
                    consumes=tuple((k, amt[s_idx]) for k, amt, _ in cons_list),
                )
            )

    for uk in sorted(undeclared_keys):
        assumed.append(f"resources.{_format_key(uk)}")

    # Build concrete per-scenario resource definitions for all referenced & explicitly-held resources
    res_defs_by_scen: list[dict[tuple[str, str], _ResourceDef]] = [{}, {}, {}]
    concrete_keys: set[tuple[str, str]] = set(used_resource_keys)
    for (h, rname) in res_templates:
        if h != "*":
            concrete_keys.add((h, rname))
        elif not any(rn == rname for _, rn in concrete_keys):
            concrete_keys.add(("player", rname))

    for holder, rname in sorted(concrete_keys):
        tpl = res_templates.get((holder, rname)) or res_templates.get(("*", rname))
        if tpl is None:
            for s_idx in range(3):
                res_defs_by_scen[s_idx][(holder, rname)] = _ResourceDef(
                    key=(holder, rname), cap=None, start=0.0, expiry=None
                )
        else:
            cap_t, start_t, exp_t = tpl
            for s_idx in range(3):
                res_defs_by_scen[s_idx][(holder, rname)] = _ResourceDef(
                    key=(holder, rname),
                    cap=cap_t[s_idx],
                    start=start_t[s_idx],
                    expiry=exp_t[s_idx],
                )

    # 3. Payoff
    raw_payoff = spec.get("payoff")
    if not isinstance(raw_payoff, Mapping):
        raise ValueError("payoff must be a dict with 'step', 'seconds', and 'dps_on'.")
    payoff_step = raw_payoff.get("step")
    if not isinstance(payoff_step, str) or not payoff_step.strip():
        raise ValueError("payoff.step must be a non-empty step name.")
    payoff_step = payoff_step.strip()
    if payoff_step not in step_names:
        raise ValueError(f"payoff.step {payoff_step!r} does not match any step in steps.")

    p_assumed = raw_payoff.get("assumed")
    if p_assumed is True:
        assumed.append("payoff")
    elif isinstance(p_assumed, (list, tuple)):
        for f in p_assumed:
            if isinstance(f, str) and f.strip():
                assumed.append(f"payoff.{f.strip()}")

    payoff_sec_raw = _lookup_range_override(ranges, "payoff.seconds")
    if payoff_sec_raw is None:
        payoff_sec_raw = raw_payoff.get("seconds")
    if payoff_sec_raw is None:
        raise ValueError("payoff is missing required 'seconds' duration (no default timings).")
    payoff_sec_triple = _parse_triple(
        payoff_sec_raw,
        "payoff.seconds",
        higher_is_better=True,
        assumed=assumed,
        allow_zero=True,
    )

    # A range used for both the payoff action and its benefit is one clock.
    # A different duration (e.g. 0.5s to apply a 4s DoT) is independent.
    idx = next(i for i, step in enumerate(parsed_steps_by_scen[0]) if step.name == payoff_step)
    action = tuple(steps[idx].seconds for steps in parsed_steps_by_scen)
    if action == payoff_sec_triple[::-1]:
        for steps, duration in zip(parsed_steps_by_scen, payoff_sec_triple):
            steps[idx] = replace(steps[idx], seconds=duration)

    dps_on_raw = _lookup_range_override(ranges, "payoff.dps_on", "dps_on")
    if dps_on_raw is None:
        dps_on_raw = raw_payoff.get("dps_on")
    if dps_on_raw is None:
        raise ValueError("payoff is missing required 'dps_on'.")
    dps_on_triple = _parse_triple(
        dps_on_raw,
        "payoff.dps_on",
        higher_is_better=True,
        assumed=assumed,
        allow_zero=True,
    )

    # 4. setup_dps and best_alternative_dps
    setup_dps_raw = _lookup_range_override(ranges, "setup_dps")
    if setup_dps_raw is None:
        setup_dps_raw = spec.get("setup_dps")
    if setup_dps_raw is None:
        setup_dps_triple = (0.0, 0.0, 0.0)
        assumed.append("setup_dps")
    else:
        setup_dps_triple = _parse_triple(
            setup_dps_raw,
            "setup_dps",
            higher_is_better=True,
            assumed=assumed,
            allow_zero=True,
        )

    alt_dps_raw = _lookup_range_override(ranges, "best_alternative_dps")
    if alt_dps_raw is None:
        alt_dps_raw = spec.get("best_alternative_dps")
    if alt_dps_raw is None:
        raise ValueError("Missing required 'best_alternative_dps'.")
    alt_dps_triple = _parse_triple(
        alt_dps_raw,
        "best_alternative_dps",
        higher_is_better=False,
        assumed=assumed,
        allow_zero=True,
    )

    # 5. Replay all 3 scenarios
    warnings = []
    scen_results: dict[str, dict[str, Any]] = {}
    for s_idx, s_name in enumerate(SCENARIOS):
        scen_results[s_name] = _simulate_scenario(
            steps=parsed_steps_by_scen[s_idx],
            resource_defs=res_defs_by_scen[s_idx],
            payoff_step=payoff_step,
            payoff_seconds=payoff_sec_triple[s_idx],
            dps_on=dps_on_triple[s_idx],
            setup_dps=setup_dps_triple[s_idx],
            best_alt_dps=alt_dps_triple[s_idx],
        )

        period = scen_results[s_name]["loop_seconds"]
        for key, durations in lockouts.items():
            duration = durations[s_idx]
            if duration is not None and period is not None and duration + 1e-9 < period:
                warnings.append(f"{s_name}: {key} ({duration:g}s) is shorter than the loop ({period:g}s).")

    uptime_out = {s: scen_results[s]["uptime"] for s in SCENARIOS}
    damage_out = {s: scen_results[s]["damage"] for s in SCENARIOS}
    highest_possible_uptime = uptime_out["optimistic"]

    likely_res = scen_results["likely"]
    opt_res = scen_results["optimistic"]

    # Determine overall verdict
    if likely_res["break_even_status"] == "always_better":
        verdict = "WORTH_TESTING"
    elif likely_res["damage"] > likely_res["best_alternative_dps"] + 1e-9:
        verdict = "WORTH_TESTING"
    elif opt_res["break_even_status"] == "always_better" or opt_res["damage"] > opt_res["best_alternative_dps"] + 1e-9:
        verdict = "NEEDS_UPTIME"
    else:
        verdict = "DEAD"

    # Deduplicate assumed preserving order
    dedup_assumed: list[str] = []
    seen_assumed: set[str] = set()
    for item in assumed:
        if item not in seen_assumed:
            seen_assumed.add(item)
            dedup_assumed.append(item)

    return {
        "uptime": uptime_out,
        "damage": damage_out,
        "break_even_uptime": likely_res["break_even_uptime"],
        "break_even": {
            "pessimistic": scen_results["pessimistic"]["break_even_uptime"],
            "likely": likely_res["break_even_uptime"],
            "optimistic": opt_res["break_even_uptime"],
            "status": likely_res["break_even_status"],
        },
        "highest_possible_uptime": highest_possible_uptime,
        "bottleneck": likely_res["bottleneck"],
        "verdict": verdict,
        "assumed": dedup_assumed,
        "warnings": warnings,
        "label": CALCULATOR_LABEL,
        "scenarios": scen_results,
    }
