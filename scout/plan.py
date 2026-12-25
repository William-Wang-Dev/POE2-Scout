"""Price a quoted action inventory with a fractional bound and chronological replay."""
from collections import defaultdict
from dataclasses import dataclass
from itertools import combinations
from math import ceil, inf
import json

from scout.plan_input import ACTORS, EPS, STATE_LIMIT, Action, Inventory, StateLimit, Stock, number

SCENARIOS = ("low", "likely", "high")


def simplex(objective, constraints):
    """Primal simplex, with a feasible slack basis and Bland pivot ordering."""
    n, m = len(objective), len(constraints)
    table = [row + [float(i == j) for j in range(m)] + [rhs]
             for i, (row, rhs) in enumerate(constraints)]
    table.append([-value for value in objective] + [0.] * (m + 1))
    basis = list(range(n, n + m))
    for _ in range(10_000):
        col = next((j for j, value in enumerate(table[-1][:-1]) if value < -EPS), None)
        if col is None:
            counts = [0.] * n
            for i, j in enumerate(basis):
                if j < n:
                    counts[j] = max(0., table[i][-1])
            return sum(a * b for a, b in zip(counts, objective)), counts
        candidates = [i for i in range(m) if table[i][col] > EPS]
        if not candidates:
            break
        ratios = {i: table[i][-1] / table[i][col] for i in candidates}
        best = min(ratios.values())
        i = min((i for i in candidates if ratios[i] <= best + EPS), key=basis.__getitem__)
        pivot = [value / table[i][col] for value in table[i]]
        for k, row in enumerate(table):
            if k != i and abs(row[col]) > EPS:
                table[k] = [value - row[col] * p for value, p in zip(row, pivot)]
        table[i], basis[i] = pivot, col
    raise ValueError("Action bound did not converge.")


def supply(action, stock):
    if stock.startswith("leech:"):
        return float(stock[6:] in action.leech)
    rate, duration = action.leech.get(stock, (0, 0))
    return action.gains.get(stock, 0) + rate * duration


def upper(actions, stocks, seconds, swap, start_set, free=()):
    # Prorate one mandatory transition over time spent in a non-start set.
    # The prorated total cannot exceed the time of one real transition.
    rows = [([a.seconds * (1 + swap / seconds * ("swap" not in free
              and a.weapon_set not in (0, start_set))) if a.actor == actor else 0
              for a in actions], seconds) for actor in ACTORS]
    reachable = set()
    for _ in actions:
        possible = {k: s.start + s.rate * seconds + sum(
            supply(actions[i], k) * seconds / actions[i].seconds for i in reachable)
            for k, s in stocks.items() if k not in free}
        more = {i for i, a in enumerate(actions) if all(
            a.need(k) <= min(stocks[k].cap, value) + EPS for k, value in possible.items())}
        if more <= reachable:
            break
        reachable |= more
    for k, stock in stocks.items():
        if k not in free:
            rows.append(([a.spends.get(k, 0) + a.bound_cost.get(k, 0) - supply(a, k) for a in actions],
                         stock.start + stock.rate * seconds))
            if stock.expires < inf and not (stock.rate or stock.decay or any(k in a.leech for a in actions)):
                for actor in ACTORS:
                    demand = [a.seconds if a.actor == actor and (need := a.needs.get(k))
                              and need[0] and need[2] else 0 for a in actions]
                    if any(demand):
                        rows.append(([d - stock.expires * bool(a.gains.get(k)) for d, a in zip(demand, actions)],
                                     stock.expires * bool(stock.start)))
    for button in sorted({a.button for a in actions if a.cooldown}):
        if button not in free:
            group = [a for a in actions if a.button == button]
            rows.append(([a.cooldown if a.button == button else 0 for a in actions],
                         seconds + max(a.cooldown for a in group)))
    if len(reachable) < len(actions):
        rows.append(([float(i not in reachable) for i in range(len(actions))], 0))
    return simplex([a.damage for a in actions], rows)


@dataclass
class Use:
    action: Action
    end: float
    event: int
    hit: int = 0
    levels: tuple = ()
    invalid: bool = False


def replay(order, stocks, horizon, swap, weapon, free=()):
    amount = {k: s.start for k, s in stocks.items()}
    expiry = {k: s.expires for k, s in stocks.items()}
    leech, busy, due = {}, {}, {}
    damage, now, events = 0., 0., []
    actions = [a for group in order.values() for a in group]
    channel_keys = {k for a in actions for k in a.channel}
    levels = {k: {0, s.cap} for k, s in stocks.items()}
    for a in actions:
        for k in a.needs.keys() | a.spends.keys() | a.bound_cost.keys():
            levels[k].update((a.need(k), a.needs.get(k, (0, inf, False))[1]))
        for s in a.states:
            if s.stock not in channel_keys:
                levels[s.stock].update(s.thresholds())
        for p in a.profiles.values():
            for k, cost in p.cost.items():
                levels[k].add(cost + a.spends.get(k, 0))
    channel, channel_end = None, -inf

    def value(k):
        return float(k[6:] in leech) if k.startswith("leech:") else amount[k]

    def grant(k, gain):
        if gain:
            amount[k] = min(stocks[k].cap, amount[k] + gain)
            expiry[k] = now + stocks[k].expires

    def pay(cost):
        for k, v in cost.items():
            amount[k] = max(0., amount[k] - v)

    def state(a):
        return tuple(s.level(value(s.stock)) for s in a.states)

    def holds(a):
        return all(k in free or not through or lo - EPS <= value(k) <= hi + EPS
                   for k, (lo, hi, through) in a.needs.items())

    def segment(use, selected):
        a = use.action
        use.levels = selected
        use.end = now + a.profile(selected).duration(use.hit, a.parts)
        begin = events[use.event][0]
        events[use.event] = begin, use.end, a.name, a.actor

    while now < horizon + EPS:
        for actor, use in tuple(busy.items()):
            if isinstance(use, tuple):
                if use[0] <= now + EPS:
                    weapon = use[1]
                    del busy[actor]
                continue
            a = use.action
            use.invalid |= not holds(a)
            if use.end > now + EPS:
                continue
            del busy[actor]
            if actor == "player" and a.channel:
                channel_end = now
            if use.invalid:
                continue
            # Timed effects marked through must still exist at the hit. Consumable
            # states are sampled before payment and consumed only on a completed hit.
            current = tuple(min(v, s.level(value(s.stock))) if s.through else v
                            for s, v in zip(a.states, use.levels))
            profile = a.profile(current)
            damage += profile.hit(use.hit, a.parts)
            for s, active in zip(a.states, current):
                if active and s.consume:
                    pay({s.stock: s.consume})
            for k, gain in profile.gains.items():
                if k in stocks:
                    grant(k, gain)
            for k, (rate, duration) in (profile.leech if a.profiles else a.leech).items():
                if amount[k] < stocks[k].cap - EPS:
                    leech[k] = rate, now + duration
            use.hit += 1
            if use.hit == a.parts:
                for k, gain in a.gains.items():
                    grant(k, gain)
            else:
                segment(use, state(a))
                busy[actor] = use

        for actor in ACTORS:
            if actor in busy:
                continue
            for a in order.get(actor, ()):
                delay = swap if a.weapon_set not in (0, weapon) and "swap" not in free else 0
                end = now + delay + a.seconds
                if end > horizon + EPS or (a.button not in free and now + delay + EPS < due.get(a.button, 0)):
                    continue
                reset = actor == "player" and (delay or channel != a.name or channel_end < now - EPS)
                selected = tuple(0 if reset and s.stock in channel_keys else v for s, v in zip(a.states, state(a)))
                profile = a.profile(selected)
                cost = {k: a.spends.get(k, 0) + profile.cost.get(k, 0)
                        for k in a.spends.keys() | profile.cost.keys()}
                if any(k not in free and not (max(lo, cost.get(k, 0)) <=
                        (0 if reset and k in channel_keys else value(k)) + EPS <= hi + 2 * EPS)
                       for k, (lo, hi, _) in (a.needs | {k: (0, inf, False) for k in cost.keys() - a.needs.keys()}).items()):
                    continue
                end = now + delay + profile.duration(0, a.parts)
                end_limit = now + delay + a.longest if a.parts > 1 else end
                if end_limit > horizon + EPS or any(k not in free and through and expiry[k] <= end_limit + EPS
                                              and not stocks[k].decay for k, (_, _, through) in a.needs.items()):
                    continue
                if reset:
                    for k in channel_keys:
                        amount[k] = 0.
                if delay:
                    channel = None
                    busy[actor] = now + delay, a.weapon_set
                    events.append((now, now + delay, f"swap to set {a.weapon_set}", actor))
                    break
                pay(cost)
                pay(profile.soft or a.soft)
                due[a.button] = now + (profile.cooldown if a.profiles else a.cooldown)
                weapon = a.weapon_set or weapon
                if actor == "player":
                    channel = a.name if a.channel else None
                use = Use(a, end, len(events))
                events.append((now, end, a.name, actor))
                segment(use, selected)
                busy[actor] = use
                break

        leech = {k: p for k, p in leech.items() if amount[k] < stocks[k].cap - EPS}
        player = busy.get("player")
        active = player.action.channel if isinstance(player, Use) else ()
        rates = {k: (s.rate if k not in channel_keys or k in active else 0)
                 + leech.get(k, (0, 0))[0] - (s.decay if now >= expiry[k] - EPS else 0)
                 for k, s in stocks.items()}
        boundaries = [horizon, *(b[0] if isinstance(b, tuple) else b.end for b in busy.values()),
                      *due.values(), *expiry.values(), *(end for _, end in leech.values())]
        for k, rate in rates.items():
            if abs(rate) > EPS:
                boundaries.extend(now + (v - amount[k]) / rate for v in levels[k] if v <= stocks[k].cap)
        end = min((t for t in boundaries if t > now + EPS), default=inf)
        if end > horizon + EPS:
            break
        for k, s in stocks.items():
            amount[k] = min(s.cap, max(0., amount[k] + rates[k] * (end - now)))
            if now < expiry[k] <= end + EPS and not s.decay:
                amount[k] = 0.
        leech = {k: (rate, until) for k, (rate, until) in leech.items()
                 if end < until - EPS and amount[k] < stocks[k].cap - EPS}
        now = end
    return damage, sorted(events)


def solve(actions, stocks, horizon, swap, start, free=(), previous=()):
    bound, counts = upper(actions, stocks, horizon, swap, start, free)
    suppliers = {k for a in actions for k in a.needs.keys() | a.spends.keys() | a.bound_cost.keys()}
    rate = lambda i: actions[i].damage / actions[i].seconds
    orders = [range(len(actions)), sorted(range(len(actions)), key=rate, reverse=True),
              sorted(range(len(actions)), key=lambda i: (counts[i] > EPS, rate(i)), reverse=True),
              sorted(range(len(actions)), key=lambda i: (bool(actions[i].gains.keys() & suppliers), rate(i)),
                     reverse=True)]
    winner = max(previous, default=(0., []), key=lambda r: r[0])
    for indices in dict.fromkeys(map(tuple, orders)):
        order = {actor: [actions[i] for i in indices if actions[i].actor == actor] for actor in ACTORS}
        candidate = replay(order, stocks, horizon, swap, start, free)
        if candidate[0] > winner[0]:
            winner = candidate
    if winner[0] > bound + max(EPS, bound * 1e-8):
        raise AssertionError("Replay exceeded its fractional bound.")
    return max(bound, winner[0]), winner


def plan(scout, spec):
    if not spec.get("build") or not 1 <= len(spec["fight_seconds"]) <= 4 or not 1 <= len(spec["actions"]) <= 64:
        raise ValueError("Supply a build, 1–4 fight lengths and 1–64 actions.")
    times = sorted({number(t, .001) for t in spec["fight_seconds"]})
    start = spec.get("start_set", 1)
    if times[-1] > 300 or type(start) is not int or start not in (1, 2, 3):
        raise ValueError("Fight lengths are capped at 300 seconds and start_set must be 1, 2 or 3.")
    inventory = Inventory(scout, spec, start)
    cases, saved = {}, {}
    labels = ("absent", "present") if inventory.claims else ("baseline",)
    try:
        for label in labels:
            cases[label] = {}
            for scenario in SCENARIOS:
                actions, stocks, swap = inventory.compile(scenario, label == "present")
                key = repr((actions, stocks, swap))
                if key not in saved:
                    saved[key] = {t: solve(actions, stocks, t, swap, start) for t in times}
                results = saved[key]
                cases[label][scenario] = {str(t): [ceil(bound / t), round(play[0] / t, 3)]
                                          for t, (bound, play) in results.items()}
                if scenario == "likely":
                    likely = actions, stocks, swap, results
    except StateLimit:
        raise ValueError(f"Calculator state cap reached ({STATE_LIMIT} combinations per plan). "
                         "Reduce stock caps or use wider calculator steps.") from None
    actions, stocks, swap, results = likely
    t = times[-1]
    bound, play = results[t]
    out = diagnostics(actions, stocks, swap, start, t, bound, play)
    no_effect = inventory.no_effect()
    return dict(label="untested · calculator, not in-game", dps_U_J=cases, **out,
                diagnostics=f"{labels[-1]}, likely, {t:g} s", squire_damage="not calculated",
                claims=len(inventory.claims), calculator_states=len(inventory.rows), state_cap=STATE_LIMIT,
                no_effect=sorted({toggle for _, toggle in no_effect}),
                no_effect_by_action={name: [t for a, t in no_effect if a == name]
                                     for name, _ in no_effect})


def diagnostics(actions, stocks, swap, start, t, bound, play):
    limits = sorted({k for a in actions for k in a.needs.keys() | a.spends.keys() | a.bound_cost.keys() | a.soft.keys()}
                    | {a.button for a in actions if a.cooldown}
                    | ({"swap"} if swap and any(a.weapon_set not in (0, start) for a in actions) else set()))
    solved, ranked, pairs = {(): (0., 0.)}, [], []
    replays = {(): play}
    for size in (1, 2):
        for group in combinations(limits, size):
            subsets = list(combinations(group, size - 1))
            u, j = solve(actions, stocks, t, swap, start, group, [replays[g] for g in subsets])
            replays[group] = j
            delta = solved[group] = ((u - bound) / t, (j[0] - play[0]) / t)
            if size == 1:
                ranked.append([group[0], *(round(v, 3) for v in delta)])
            elif max(extra := [v - sum(solved[g][i] for g in subsets) for i, v in enumerate(delta)]) > EPS:
                pairs.append([*group, *(round(v, 3) for v in extra)])
    ranked.sort(key=lambda r: (-max(r[1:]), r[0]))
    pairs.sort(key=lambda r: -max(r[2:]))
    need = []
    for k, du, dj in ranked[:3]:
        names = [name for _, _, name, _ in replays[k,][1]]
        choices = [a for a in actions if a.name in names and a.need(k) > 0]
        if (du or dj) and choices:
            a = max(choices, key=lambda a: a.damage)
            location = f" in set {a.weapon_set}" if a.weapon_set else ""
            cost = a.spends.get(k, 0) + a.bound_cost.get(k, 0)
            need.append(f"{cost:g} {k} every {t / names.count(a.name):.2g} s for {a.name}{location}" if cost
                        else f"Keep {k} active for {a.name}{location}")
    timeline = []
    for begin, end, name, actor in play[1]:
        if begin >= 20:
            break
        name = name if actor == "player" else f"{actor}: {name}"
        if timeline and timeline[-1][2] == name and abs(timeline[-1][1] - begin) < .001:
            timeline[-1][1] = round(min(end, 20), 3)
            timeline[-1][3] += 1
        else:
            timeline.append([round(begin, 3), round(min(end, 20), 3), name, 1])
    if len(json.dumps(timeline).encode()) >= 2800:
        bins = defaultdict(lambda: defaultdict(int))
        for begin, _, name, count in timeline:
            bins[int(begin // 2) * 2][name] += count
        timeline = [[begin, min(begin + 2, t, 20),
                     [f"{name[:24]} ×{count}" for name, count in sorted(
                         counts.items(), key=lambda p: -p[1])[:3]], sum(counts.values())]
                    for begin, counts in bins.items()]
    return dict(relaxed_limit_delta_U_J=ranked[:10], relaxations_tested=len(solved) - 1,
                pair_extra_U_J=pairs[:8], need=" | ".join(need) or "No priced stock shortfall found.",
                timeline_seconds=timeline)
