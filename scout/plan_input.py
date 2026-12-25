"""Validate the action inventory and cache its calculator profiles."""
from collections import defaultdict
from dataclasses import dataclass, field
from functools import lru_cache
from itertools import product
from math import floor, inf, isfinite, prod
import json
import re

from scout.support import quote_is_verbatim
from scout.power import skill_price

EPS = 1e-8
ACTORS = ("squire", "other", "player")
KILL = re.compile(r"\b(?:on kill|kill(?:ing|ed|s)?\b|on death)", re.I)
PARRY_GAIN = re.compile(r"\b(?:applies|applying|inflicts)\s+(?:the\s+)?Parried\b", re.I)
POOLS = {"mana", "life", "energyshield", "rage", "ward", "soul"}
STATE_LIMIT = 1024


@dataclass
class Stock:
    cap: float
    start: float = 0
    decay: float = 0
    expires: float = inf
    rate: float = 0


@dataclass
class State:
    stock: str
    toggle: str
    step: float
    minimum: float
    cap: float
    consume: float
    through: bool

    def level(self, value):
        value = min(value, self.cap)
        if value + EPS < self.minimum:
            return 0
        return floor((value + EPS) / self.step) * self.step if self.step else 1

    def thresholds(self):
        if not self.step:
            return (self.minimum,) if self.cap >= self.minimum else ()
        count = floor((self.cap + EPS) / self.step)
        if count >= STATE_LIMIT:
            raise StateLimit
        return {self.minimum, *(i * self.step for i in range(1, count + 1))} if self.minimum <= self.cap else ()

    def setting(self, level):
        return f"{self.toggle}={level:g}" if self.step else self.toggle


@dataclass
class Profile:
    seconds: float
    damage: float
    cost: dict = field(default_factory=dict)
    gains: dict = field(default_factory=dict)
    leech: dict = field(default_factory=dict)
    first: float = 1
    followup: float = 1
    ramp: float = 0
    padding: float = 0
    cooldown: float = 0
    soft: dict = field(default_factory=dict)

    def duration(self, hit, parts):
        return self.seconds * (self.followup if hit else self.first) + (self.padding if hit + 1 == parts else 0)

    def hit(self, hit, parts):
        return self.damage * (1 + self.ramp * hit) / (1 + self.ramp * (parts - 1) / 2)


@dataclass
class Action:
    name: str
    actor: str
    weapon_set: int
    seconds: float
    damage: float = 0
    needs: dict = field(default_factory=dict)
    spends: dict = field(default_factory=dict)
    gains: dict = field(default_factory=dict)
    soft: dict = field(default_factory=dict)
    leech: dict = field(default_factory=dict)
    cooldown: float = 0
    skill: str = ""
    states: tuple = ()
    profiles: dict = field(default_factory=dict)
    parts: int = 1
    channel: tuple = ()
    longest: float = 0
    # Calculator costs in the fractional relaxation can be lower than the live cost.
    bound_cost: dict = field(default_factory=dict)

    @property
    def button(self):
        return f"cooldown:{self.actor}/{self.skill or self.name}"

    def need(self, stock):
        return max(self.spends.get(stock, 0) + self.bound_cost.get(stock, 0),
                   self.needs.get(stock, (0, inf, False))[0])

    def profile(self, levels):
        if self.profiles:
            return self.profiles[levels]
        return Profile(self.seconds, self.damage)


class StateLimit(ValueError):
    """The exact state table would exceed the request budget."""


def fields(value, allowed):
    if not isinstance(value, dict) or set(value) - set(allowed.split()):
        raise ValueError(f"Expected an object with fields {allowed}.")
    return value


def number(value, minimum=0):
    if type(value) not in (int, float) or not isfinite(value) or not minimum <= value <= 1e9:
        raise ValueError(f"Expected a finite number between {minimum} and 1e9.")
    return float(value)


def toggle_name(toggle):
    return toggle.partition("=")[0] if isinstance(toggle, str) else toggle["name"]


class Inventory:
    def __init__(self, scout, spec, start):
        self.spec, self.start, self.scout = spec, start, scout
        self.evidence = lru_cache(maxsize=None)(self.evidence)
        self.rows = {}
        self.probe_rows = {}
        self.probes = []
        self.claims = []
        names = {a["name"] for a in spec["actions"]}
        for claim in spec.get("unread_claims", []):
            fields(claim, "uid quote effect test")
            self.quote(claim)
            effect = fields(claim["effect"], "actions gains costs requires keeps")
            if not claim.get("test") or not effect.get("actions") or set(effect["actions"]) - names:
                raise ValueError("Unread claims need a test and existing target actions.")
            self.claims.append((claim, scout.lookup(claim["uid"])))

    def evidence(self, uid, exact, stock):
        entity = self.scout.lookup(uid)
        lines = list(entity.get("text", [])) + [line["text"] for line in entity.get("lines", [])]
        if uid != entity["uid"] or not quote_is_verbatim(entity, exact) or not any(exact in line for line in lines):
            raise ValueError(f"Quote must occur verbatim in text or lines for {uid}.")
        sentences = [sentence for line in lines for sentence in re.split(r"(?<=[.!?])\s+", line)]
        return "\n".join(sentence for sentence in sentences if exact in sentence or (
            stock and stock.casefold() in sentence.casefold() and KILL.search(sentence)
            and re.search(r"\b(?:grant|gain)s?\b", sentence, re.I)))

    def quote(self, ref, stock=""):
        if isinstance(ref, str):
            ref = self.spec.get("quotes", {}).get(ref)
        if not isinstance(ref, dict) or not isinstance(ref.get("uid"), str) or not isinstance(ref.get("quote"), str):
            raise ValueError("Every gain, condition, and cost override needs a {uid, quote} reference.")
        return self.evidence(ref["uid"], ref["quote"], stock)

    def measure(self, raw, toggles, parry, probe=False):
        spec = self.spec
        skill, stat, ws = raw["skill"], raw.get("stat_set"), raw.get("weapon_set") or self.start
        external = any(toggle_name(t).casefold() == "parryactive" for t in toggles) and parry
        requested = tuple(sorted(json.dumps(t, sort_keys=True) for t in toggles))
        key = skill, stat, ws, requested, external
        if key not in self.rows and key not in self.probe_rows:
            if not probe and len(self.rows) >= STATE_LIMIT:
                raise StateLimit
            result = self.scout.measure(build=spec["build"], swaps=spec.get("swaps", ()), normalize=spec.get("normalize", ()),
                                        skill=skill, stat_set=stat, toggles=[json.loads(t) for t in requested],
                                        weapon_set=ws, _plan=True, _external_parry=external)
            row = result["after"]
            if not result["legal"] or any((row.get("unmet") or {}).values()) or row.get("delivery") == "minion":
                if probe:
                    return None
                raise ValueError(f"Unavailable player action {skill}: {row.get('reason') or 'requirements or actor'}.")
            (self.probe_rows if probe else self.rows)[key] = row
        return self.rows[key] if key in self.rows else self.probe_rows[key]

    def no_effect(self):
        unchanged, changed = set(), set()
        for raw, toggles, parry, row in self.probes:
            for i, toggle in enumerate(toggles):
                key = raw["name"], toggle_name(toggle)
                if key not in changed:
                    without = self.measure(raw, toggles[:i] + toggles[i+1:], parry, probe=True)
                    if without is not None and skill_price(row) == skill_price(without):
                        unchanged.add(key)
                    else:
                        changed.add(key)
        return sorted(unchanged - changed)

    def compile(self, scenario, present):
        spec, quote = self.spec, self.quote

        def val(value, minimum=0):
            if isinstance(value, str) and value.startswith("$"):
                value = spec["assumptions"][value[1:]]
            return number(value[scenario] if isinstance(value, dict) else value, minimum)

        stocks = {}
        for raw in spec.get("stocks", []):
            fields(raw, "name cap start decay expires rate quote")
            name = raw["name"]
            if (not isinstance(name, str) or not name.strip() or len(name) > 60 or name in stocks
                    or name == "swap" or name.startswith(("leech:", "cooldown:"))):
                raise ValueError(f"Invalid or duplicate stock {name!r}.")
            rate, decay = val(raw.get("rate", 0)), val(raw.get("decay", 0))
            if rate and KILL.search(quote(raw.get("quote"))):
                raise ValueError("A boss kill cannot supply continuous stock.")
            expires = val(raw["expires"], .001) if "expires" in raw else (0 if decay else inf)
            stocks[name] = Stock(val(raw["cap"]), val(raw.get("start", 0)), decay, expires, rate)
            if stocks[name].start > stocks[name].cap:
                raise ValueError(f"{name} starts above its cap.")
        claim_gains = {k for claim, _ in self.claims for k in claim["effect"].get("gains", {})}
        mutable = claim_gains | POOLS
        parry_sources = defaultdict(list)
        channels = defaultdict(list)
        for raw in spec["actions"]:
            mutable |= raw.get("spends", {}).keys() | raw.get("gains", {}).keys()
            mutable.update(s["stock"] for s in raw.get("states", []) if s.get("consume"))
            for k in raw.get("channel", []):
                channels[k].append(raw["name"])
            for k, gain in raw.get("gains", {}).items():
                if isinstance(gain, dict) and gain.get("calculator") == "empowers":
                    parry_sources[k].append(False)
                elif val(gain):
                    line = quote(raw.get("quotes", {}).get(k), k)
                    if not KILL.search(line):
                        parry_sources[k].append(raw["actor"] != "player" and bool(PARRY_GAIN.search(line)))
        parried = {k for k, s in stocks.items() if not (s.start or s.rate or k in claim_gains or k in channels or k in POOLS)
                   and parry_sources[k] and all(parry_sources[k])}
        clocks = {k: (tuple(owners), s.rate) for k, s in stocks.items()
                  if (owners := channels.get(k)) and k not in mutable and not s.decay and s.expires == inf}
        actions, pools = [], defaultdict(list)
        for raw in spec["actions"]:
            action = self.action(raw, stocks, pools, val, present, parried, clocks)
            if any(a.name == action.name for a in actions):
                raise ValueError("Action names must be distinct.")
            actions.append(action)
        for k, rows in pools.items():
            if k not in stocks and (cap := min(r["cap"] for r in rows)) > 0:
                stocks[k] = Stock(cap, cap, rate=min(r["rate"] for r in rows))
            if k in stocks:
                stocks["leech:" + k] = Stock(1)
        for a in actions:
            keys = a.gains.keys() | a.needs.keys() | a.spends.keys() | {s.stock for s in a.states}
            for p in a.profiles.values():
                keys |= p.cost.keys() | p.soft.keys()
                p.leech = {k: v for k, v in p.leech.items() if k in stocks}
            if keys - stocks.keys() or any(k.startswith("leech:") for k in a.gains.keys() | a.spends.keys()):
                raise ValueError(f"{a.name}: unknown stock or direct leech mutation.")
        return actions, stocks, val(spec.get("swap_seconds", 0))

    def action(self, raw, stocks, pools, val, present, parried, clocks):
        fields(raw, "name actor weapon_set skill stat_set toggles seconds needs spends gains cooldown quotes "
                    "conditions parts partial states channel")
        name, actor, ws = raw["name"], raw["actor"], raw.get("weapon_set", 0)
        if not isinstance(name, str) or not name.strip() or len(name) > 60:
            raise ValueError("Action names must have 1–60 characters.")
        if actor not in ACTORS or type(ws) is not int or ws not in (0, 1, 2, 3) or ws and actor != "player":
            raise ValueError(f"Invalid actor or weapon set for {name}.")
        a = Action(name, actor, ws, 0, skill=raw.get("skill", ""))
        ref = raw.get("quotes", {})

        def quote(k, stock=""):
            return self.quote(ref.get(k), stock)

        for k, need in raw.get("needs", {}).items():
            quote(k)
            if isinstance(need, dict) and {"min", "max", "through"} & need.keys():
                fields(need, "min max through")
                a.needs[k] = val(need.get("min", 0)), val(need["max"]) if "max" in need else inf, need.get("through", False)
            else:
                a.needs[k] = val(need, .000001), inf, False
        computed = {}
        for key in ("spends", "gains"):
            for k, value in raw.get(key, {}).items():
                line = quote(k, k if key == "gains" else "")
                if key != "gains" or not KILL.search(line):
                    if key == "gains" and isinstance(value, dict) and value.get("calculator") == "empowers":
                        computed[k] = "empowers"
                    else:
                        getattr(a, key)[k] = val(value)
        a.channel = tuple(raw.get("channel", ()))
        if any(k not in stocks or stocks[k].start for k in a.channel):
            raise ValueError(f"{name}: channel stocks must be declared with zero start.")
        claims = [(c, e) for c, e in self.claims if present and name in c["effect"]["actions"]]
        for c, _ in claims:
            effect = c["effect"]
            for k, gain in effect.get("gains", {}).items():
                if not KILL.search(self.quote(c, k)):
                    a.gains[k] = a.gains.get(k, 0) + val(gain)
            for k in effect.get("keeps", ()):
                if KILL.search(self.quote(c)):
                    continue
                if k not in a.spends:
                    raise ValueError(f"{name}: can only keep a stock this action spends.")
                a.needs[k] = max(a.need(k), a.needs.get(k, (0, inf, False))[0]), *a.needs.get(k, (0, inf, False))[1:]
                del a.spends[k]
        if actor != "player" or not a.skill:
            if (computed or any(c["effect"].get("costs") for c, _ in claims)
                    or any(k in raw for k in ("toggles", "partial", "parts", "states", "channel"))):
                raise ValueError(f"{name}: calculator options require a player skill.")
            a.seconds = val(raw["seconds"], .001)
            a.cooldown = val(raw.get("cooldown", 0))
            if actor == "squire" and a.gains.keys() - stocks.keys():
                raise ValueError("Squire flows must name a declared stock.")
            return a
        toggles = raw.get("toggles", [])
        names = set()
        parry = False
        for toggle in toggles:
            key = toggle_name(toggle)
            names.add(key.casefold())
            quote(key)
            gate = raw.get("conditions", {}).get(key)
            if gate not in a.needs or a.needs[gate] == (0, inf, False):
                raise ValueError(f"{name}: bind {key} to a stock requirement in conditions.")
            self.check_leech(key, gate)
            if key.casefold().startswith("conditionleeching") and a.needs[gate][0] < 1:
                raise ValueError(f"{name}: leech toggles need positive live leech.")
            if key.casefold() == "parryactive" and gate in parried and a.needs[gate][0] > 0:
                parry = True
        states = []
        for state in raw.get("states", []):
            fields(state, "stock toggle levels step min consume through")
            k, toggle = state["stock"], state["toggle"]
            quote(toggle)
            self.check_leech(toggle, k)
            if toggle.casefold() in names or state.get("levels") not in (None, "value"):
                raise ValueError(f"{name}: duplicate toggle or unknown state level mode.")
            names.add(toggle.casefold())
            if k not in stocks and not k.startswith("leech:"):
                raise ValueError(f"{name}: unknown state stock {k!r}.")
            cap = 1 if k.startswith("leech:") else stocks[k].cap
            step = val(state.get("step", 1), .000001) if state.get("levels") else 0
            consume = val(state.get("consume", 0))
            if consume and (k in a.spends or k in a.channel or k.startswith("leech:")
                            or any(s.stock == k and s.consume for s in states)):
                raise ValueError(f"{name}: a state can consume each available stock once per part.")
            states.append(State(k, toggle, step, max(consume, val(state.get("min", 1 if not step else step), .000001)),
                                cap, consume, state.get("through", False)))
        a.states = tuple(states)
        grouped = defaultdict(list)
        for i, state in enumerate(states):
            grouped[state.stock].append((i, state))
        by_clock = defaultdict(list)
        for stock, group in grouped.items():
            if len({s.through for _, s in group}) != 1:
                raise ValueError(f"{name}: states sharing a stock must agree on through.")
            by_clock[clocks.get(stock, stock)].extend(group)
        axes = []
        for group in by_clock.values():
            # Unmodified stocks with the same channel owners and rate share one clock.
            # Each sampled clock value determines all their levels, including at the cap.
            points = {0, *(v for _, s in group for v in s.thresholds())}
            axes.append(sorted({tuple((i, s.level(v)) for i, s in group) for v in points}))
        if prod(map(len, axes)) > STATE_LIMIT:
            raise StateLimit
        parts = val(raw.get("parts", 1), 1)
        if parts != int(parts) or parts > 64:
            raise ValueError(f"{name}: parts must be an integer from 1 to 64.")
        if parts > 1:
            quote("parts")
        a.parts = int(parts)
        costs, durations, rates, damages = [], [], [], []
        for point in product(*axes):
            levels = tuple(v for _, v in sorted(entry for group in point for entry in group))
            dynamic = [s.setting(level) for s, level in zip(states, levels) if level]
            active = [*toggles, *dynamic]
            external = parry or any(level and s.stock in parried and s.toggle.casefold() == "parryactive"
                                    for s, level in zip(states, levels))
            row = self.measure(raw, active, external)
            if active:
                self.probes.append((raw, active, external, row))
            stats = row["action"]
            for k, stat in computed.items():
                gain = number(stats[stat])
                if a.gains.setdefault(k, gain) != gain:
                    raise ValueError(f"{name}: calculator stock gains vary by state.")
            a.weapon_set, a.skill = row["weapon_set"], row.get("skill", a.skill)
            profile = self.profile(raw, stats, row["dps"], active, a.parts, val, external)
            for c, entity in claims:
                self.claim_cost(a, profile, stats, c, entity)
            for k, pool in stats["pools"].items():
                pools[k].append(pool)
            costs.append(profile.cost)
            durations.append([profile.duration(i, a.parts) for i in range(a.parts)])
            damages.append([profile.hit(i, a.parts) for i in range(a.parts)])
            profile.cooldown = max(stats["cooldown"], val(raw.get("cooldown", 0)))
            rates.append(profile.cooldown)
            a.profiles[levels] = profile
        a.seconds, a.damage = sum(map(min, zip(*durations))), sum(map(max, zip(*damages)))
        a.longest = sum(map(max, zip(*durations)))
        a.cooldown = min(rates)
        a.bound_cost = {k: min(c.get(k, 0) for c in costs) for k in set().union(*costs)}
        # Bound flows by the largest possible recovery in any state.
        for p in a.profiles.values():
            for k in p.gains.keys() | p.leech.keys():
                rate, duration = p.leech.get(k, (0, 0))
                recovery = (p.gains.get(k, 0) + rate * duration) * a.parts
                a.leech[k] = max(recovery, a.leech.get(k, (0, 1))[0]), 1
        return a

    @staticmethod
    def check_leech(key, stock):
        lower = key.casefold()
        if lower.startswith("conditionleeching") and (
                not stock.startswith("leech:") or lower.removeprefix("conditionleeching") not in ("", stock[6:])):
            raise ValueError(f"{key} needs a matching live leech stock.")

    def profile(self, raw, stats, dps, toggles, parts, val, parry):
        natural = number(stats["seconds"], .000001)
        unit = (dps or 0.) / (stats["damage_rate"] or 1)
        ramp = stats.get("previous_hit_more") or 0
        if ramp and stats["burst_hits"] != parts:
            raise ValueError(f"{raw['name']}: calculator burst requires {stats['burst_hits']} parts.")
        first, followup = 1., 1.
        if speed := stats.get("followup_speed"):
            followup = parts / (speed + parts)
            first = (speed + 1) * followup
        # Older plans can still describe fixed mixtures of calculator states.
        remaining = parts
        for partial in raw.get("partial", []):
            fields(partial, "parts without quote")
            self.quote(partial.get("quote"))
            count = val(partial["parts"], 1)
            remaining -= count
            if (raw.get("states") or count != int(count) or remaining < 0
                    or any(t not in toggles for t in partial["without"])):
                raise ValueError(f"{raw['name']}: invalid partial-use toggle selection. Use states for a burst ramp.")
            base = self.measure(raw, [t for t in toggles if t not in partial["without"]], parry)
            b = base["action"]
            unit += count / parts * ((base["dps"] or 0.) / (b["damage_rate"] or 1) - (dps or 0.) / (stats["damage_rate"] or 1))
            natural += count / parts * (b["seconds"] - stats["seconds"])
        duration = natural * parts
        seconds = val(raw.get("seconds", duration), .001)
        if seconds + EPS < duration:
            raise ValueError(f"{raw['name']}: seconds is below the calculator's {duration:.4g}s.")
        p = Profile(natural, unit, first=first, followup=followup, ramp=0 if raw.get("partial") else ramp / 100, padding=max(0., seconds - duration))
        p.cost = {k: amount or stats["per_second"][k] * duration
                  for k, amount in stats["cost"].items() if amount or stats["per_second"][k]}
        for k, pool in stats["pools"].items():
            if pool["leech_rate"] > 0 and pool["leech_seconds"] > 0:
                p.leech[k] = pool["leech_rate"], pool["leech_seconds"]
            if pool["on_hit"] > 0:
                p.gains[k] = pool["on_hit"] * natural
        return p

    def claim_cost(self, a, p, stats, claim, entity):
        effect = claim["effect"]
        if entity.get("kind", "").startswith("support:") and entity["id"] not in stats["supports"]:
            raise ValueError(f"{a.name}: {entity['name']} is not applied to the measured skill.")
        if entity.get("kind", "").startswith("unique:"):
            cited = claim["quote"].casefold()
            hand = "off" if "off-hand" in cited else "main" if "main hand" in cited else None
            if hand and stats["hands"].get(hand) != entity["name"]:
                raise ValueError(f"{a.name}: the claim needs {entity['name']} in the {hand} hand.")
        if (gate := effect.get("requires")) and a.needs.get(gate, (0,))[0] <= 0:
            raise ValueError(f"{a.name}: unread claim requires a positive stock gate.")
        for k, mode in effect.get("costs", {}).items():
            if mode not in ("partial", "waive") or k not in p.cost or not gate:
                raise ValueError(f"{a.name}: a cost claim needs an existing cost, a gate and partial or waive.")
            if not KILL.search(self.quote(claim)):
                amount = p.cost.pop(k)
                if mode == "partial":
                    a.soft[k] = 0  # Actual payment follows the selected profile.
                    p.soft[k] = amount
