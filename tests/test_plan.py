"""Plan arithmetic, evidence and normal Scout entry points."""
import itertools
import json
import random
import unittest
from unittest.mock import patch

from scout.mcp import Scout, dispatch
from scout.plan import Action, Stock, replay, solve, upper


def blow(name, damage=0, **kwargs):
    return Action(name, kwargs.pop("actor", "player"), kwargs.pop("weapon_set", 1),
                  kwargs.pop("seconds", 1), damage, **kwargs)


class PlanSolverTests(unittest.TestCase):
    def test_fractional_bound_dominates_exhaustive_rotations_and_relaxes_monotonically(self):
        rng = random.Random(42)
        for _ in range(24):
            stock = {"charge": Stock(3, rng.randrange(3), expires=rng.choice([2, 4]))}
            actions = [blow("charge", gains={"charge": 1}),
                       blow("burst", rng.randrange(1, 21), spends={"charge": 2},
                            weapon_set=rng.randrange(1, 3), cooldown=rng.randrange(3)),
                       blow("filler", rng.randrange(1, 11))]
            groups = (), ("charge",), ("cooldown:player/burst",), ("swap",)
            bounds = {g: upper(actions, stock, 4, .25, 1, g)[0] for g in groups}
            for first, second in itertools.combinations(groups[1:], 2):
                self.assertGreaterEqual(upper(actions, stock, 4, .25, 1, first+second)[0] + 1e-7,
                                        max(bounds[first], bounds[second]))
            # Independent integral enumeration including one-second waits.
            def visit(left, amount, age, due, ws):
                best = 0
                for a in [*actions, blow("wait", weapon_set=0)]:
                    elapsed = a.seconds + (.25 if a.weapon_set not in (0, ws) else 0)
                    pay = a.spends.get("charge", 0)
                    if elapsed > left or amount < pay or a.name == "burst" and left > due:
                        continue
                    step = .25 if a.weapon_set not in (0, ws) else 0
                    if age + step >= stock["charge"].expires and pay:
                        continue
                    remaining = amount - pay if age + elapsed < stock["charge"].expires else 0
                    gain = a.gains.get("charge", 0)
                    best = max(best, a.damage + visit(
                        left - elapsed, min(3, remaining + gain), 0 if gain else age + elapsed,
                        left - step - a.cooldown if a.name == "burst" else due,
                        a.weapon_set or ws))
                return best

            for g in groups[1:]:
                self.assertGreaterEqual(bounds[g] + 1e-7, bounds[()])
            self.assertLessEqual(visit(4, stock["charge"].start, 0, 4, 1), bounds[()] + 1e-7)
            bound, (damage, _) = solve(actions, stock, 4, .25, 1)
            self.assertLessEqual(damage, bound)

    def test_cap_payment_expiry_and_swaps(self):
        stocks = {"charge": Stock(1), "banner": Stock(1, 1, expires=1.5)}
        supply = blow("supply", weapon_set=2, gains={"charge": 3})
        payoff = blow("payoff", 20, spends={"charge": 1}, gains={"charge": 1})
        banner = blow("too late", 100, seconds=2, needs={"banner": (1, 1, True)})
        damage, events = replay({"player": [banner, payoff, supply]}, stocks, 4, .5, 1)
        self.assertEqual(damage, 40)
        self.assertEqual(events[:3], [(0, .5, "swap to set 2", "player"),
                                      (.5, 1.5, "supply", "player"),
                                      (1.5, 2, "swap to set 1", "player")])
        self.assertNotIn("too late", [e[2] for e in events])

    def test_parallel_squire_supplies_and_cooldown_shared_by_variants(self):
        supply = blow("help", actor="squire", weapon_set=0, gains={"mark": 1})
        first = blow("attack", 10, needs={"mark": (1, 1, False)}, cooldown=2, skill="attack")
        second = blow("variant", 12, needs={"mark": (1, 1, False)}, cooldown=2, skill="attack")
        _, (damage, events) = solve([supply, first, second], {"mark": Stock(1)}, 4, 0, 1)
        self.assertEqual(damage, 24)
        self.assertIn((1, 2, "variant", "player"), events)
        self.assertIn((1, 2, "help", "squire"), events)

    def test_leech_stops_at_full_before_next_attack(self):
        stocks = {"mana": Stock(10, 10), "leech:mana": Stock(1)}
        sustain = blow("sustain", 1, spends={"mana": 1}, leech={"mana": (10, 2)})
        active = blow("leech bonus", 10, needs={"leech:mana": (1, 1, False)}, seconds=.1)
        _, events = replay({"player": [active, sustain]}, stocks, 3, 0, 1)
        self.assertEqual(events[0][2], "sustain")
        self.assertEqual(events[1][2], "leech bonus")
        self.assertEqual(sum(event[2] == "leech bonus" for event in events), 2)


class ExampleScout(Scout):
    def lookup(self, name):
        lines = {
            "condition": ["Deal more Damage while Marked.", "Applies Mark on Hit"],
            "dash": ["Each enemy killed by this dash grants a Frenzy Charge."],
            "claim": ["Use the skill while Marked even without Mana."],
        }
        return dict(uid=name, text=lines[name], lines=[
            dict(text="Normal monsters grant 1 Frenzy Charge")] if name == "dash" else [])

    def measure(self, **args):
        return dict(legal=True, after=dict(
            weapon_set=args["weapon_set"], dps=100 if args["toggles"] else 10,
            action=dict(seconds=1, cooldown=0, damage_rate=1, cost={"mana": 2},
                        per_second={"mana": 2}, pools={"mana": dict(cap=2, rate=0, leech_rate=0,
                                                                 leech_seconds=0, on_hit=0)})))


class PlanToolTests(unittest.TestCase):
    def setUp(self):
        self.scout = ExampleScout()
        self.quote = dict(uid="condition", quote="while Marked")
        self.action = dict(name="Strike", actor="player", weapon_set=1, skill="Strike",
                           toggles=["marked"], conditions={"marked": "Mark"},
                           needs={"Mark": 1}, quotes={"marked": self.quote, "Mark": self.quote})
        self.spec = dict(build="mock", fight_seconds=[3, 4], stocks=[dict(name="Mark", cap=1)],
                         actions=[self.action])

    def test_unsupplied_condition_and_false_quote(self):
        result = self.scout.plan(**self.spec)
        self.assertEqual(result["dps_U_J"]["baseline"]["likely"]["4.0"], [0, 0])
        self.action["quotes"]["marked"] = dict(uid="condition", quote="free damage")
        response = dispatch(self.scout, dict(jsonrpc="2.0", id=1, method="tools/call",
                                             params=dict(name="plan", arguments=self.spec)))
        self.assertTrue(response["result"]["isError"])

    def test_kill_gated_gain_cannot_be_cherry_picked(self):
        for short in ("grants a Frenzy Charge", "Normal monsters grant 1 Frenzy Charge"):
            self.spec["stocks"].append(dict(name="Frenzy", cap=3))
            self.action["needs"]["Frenzy"] = 1
            self.action["quotes"]["Frenzy"] = dict(uid="dash", quote=short)
            self.spec["actions"].append(dict(name="Dash", actor="other", seconds=1,
                                             gains={"Frenzy": 1}, quotes={"Frenzy": dict(uid="dash", quote=short)}))
            self.spec["stocks"][0]["start"] = 1
            result = self.scout.plan(**self.spec)
            self.assertEqual(result["dps_U_J"]["baseline"]["likely"]["4.0"], [0, 0])
            self.spec["stocks"].pop()
            self.spec["actions"].pop()

    def test_claim_keeps_partial_payment_and_returns_both_cases(self):
        self.spec["stocks"][0]["start"] = 1
        self.spec["unread_claims"] = [dict(uid="claim", quote="even without Mana",
                                          test="Watch the pool below cost.",
                                          effect=dict(actions=["Strike"], requires="Mark", costs={"mana": "partial"}))]
        result = self.scout.call("plan", self.spec)
        self.assertFalse(result["isError"], result)
        payload = result["content"][0]["text"]
        self.assertLess(len(payload.encode()), 6000)
        rows = json.loads(payload)["dps_U_J"]
        self.assertEqual(rows["absent"]["likely"]["4.0"], [25, 25])
        self.assertEqual(rows["present"]["likely"]["4.0"], [100, 100])

    def test_agent_cannot_submit_damage_or_shorten_calculator_animation(self):
        for field, value in (("damage", 999), ("seconds", .5)):
            self.action[field] = value
            result = self.scout.call("plan", self.spec)
            self.assertTrue(result["isError"])
            del self.action[field]

    def test_complementary_limits_only_pay_off_when_both_are_relaxed(self):
        self.spec["stocks"].append(dict(name="Second Mark", cap=1))
        self.action["needs"]["Second Mark"] = 1
        self.action["quotes"]["Second Mark"] = self.quote
        result = self.scout.plan(**self.spec)
        pair = next(row for row in result["pair_extra_U_J"] if row[:2] == ["Mark", "Second Mark"])
        self.assertEqual(pair[2:], [25, 25])

    def test_no_effect_checks_fixed_and_optional_toggles_and_counts_cost_changes(self):
        self.spec["stocks"][0]["start"] = 1
        self.action["states"] = [dict(stock="Mark", toggle="ignored"), dict(stock="Mark", toggle="free")]
        self.action["quotes"].update(ignored=self.quote, free=self.quote)

        def measure(**args):
            row = ExampleScout.measure(self.scout, **args)
            row["after"]["dps"] = 100 if "marked" in args["toggles"] else 10
            if "free" in args["toggles"]:
                row["after"]["action"]["cost"]["mana"] = 0
                row["after"]["action"]["per_second"]["mana"] = 0
            return row

        self.scout.measure = measure
        self.action["toggles"].append("ignoredFixed")
        self.action["conditions"]["ignoredFixed"] = "Mark"
        self.action["quotes"]["ignoredFixed"] = self.quote
        result = self.scout.plan(**self.spec)
        self.assertEqual(result["no_effect"], ["ignored", "ignoredFixed"])
        self.assertEqual(result["no_effect_by_action"], {"Strike": ["ignored", "ignoredFixed"]})

    def test_shared_channel_clock_prices_a_smaller_state_table(self):
        def measure(**args):
            row = ExampleScout.measure(self.scout, **args)
            row["after"]["dps"] = 10 + len(args["toggles"])
            return row

        self.scout.measure = measure
        quote = self.quote
        states = [dict(stock="Rage", toggle="rage", levels="value"),
                  dict(stock="Channel", toggle="channelTime", levels="value"),
                  dict(stock="Movement", toggle="moving", min=.5),
                  dict(stock="Banner", toggle="planted"),
                  dict(stock="leech:mana", toggle="conditionLeechingMana"),
                  dict(stock="Extra", toggle="extra")]
        spec = dict(build="mock", fight_seconds=[6], stocks=[
            dict(name="Rage", cap=30), dict(name="Channel", cap=2, rate=1, quote=quote),
            dict(name="Movement", cap=2, rate=1, quote=quote), dict(name="Banner", cap=1),
            dict(name="Extra", cap=1, start=1, expires=60), dict(name="mana", cap=20, start=20)],
            actions=[
                dict(name="Spin", actor="player", skill="Spin", channel=["Channel", "Movement"],
                     states=states, gains={"Rage": 5}, quotes={"Rage": quote, **{s["toggle"]: quote for s in states}}),
                dict(name="Plant", actor="other", seconds=1, gains={"Banner": 1}, quotes={"Banner": quote})])
        grouped = self.scout.plan(**spec)
        self.assertEqual(grouped["calculator_states"], 31 * 4 * 2**3)
        spec["stocks"][1]["expires"] = 1000  # Break the shared clock, beyond this fight's horizon.
        with patch("scout.plan_input.STATE_LIMIT", 2048):
            full = self.scout.plan(**spec)
        self.assertEqual(full["calculator_states"], 31 * 6 * 2**3)
        for field in ("dps_U_J", "timeline_seconds", "relaxed_limit_delta_U_J", "no_effect"):
            self.assertEqual(grouped[field], full[field], field)

    def test_channel_ramp_rounds_down_and_resets_after_one_second_refill(self):
        requests = []

        def measure(**args):
            requests.append(args["toggles"])
            level = int(args["toggles"][0].split("=")[1]) if args["toggles"] else 0
            return dict(legal=True, after=dict(weapon_set=1, dps=10 + 10 * level,
                        action=dict(seconds=1, damage_rate=1, cooldown=0, cost={},
                                    pools={}, per_second={})))

        self.scout.measure = measure
        quote = self.quote
        result = self.scout.plan(
            build="mock", fight_seconds=[6], stocks=[
                dict(name="Channel", cap=2, rate=1.5, quote=quote),
                dict(name="Fuel", cap=3, start=2), dict(name="Refill", cap=1, start=1)],
            actions=[
                dict(name="Spin", actor="player", skill="Spin", channel=["Channel"],
                     states=[dict(stock="Channel", toggle="channelTime", levels="value")],
                     spends={"Fuel": 1}, quotes={"Fuel": quote, "channelTime": quote}),
                dict(name="Refill", actor="player", seconds=1, needs={"Fuel": {"max": 0}},
                     spends={"Refill": 1}, gains={"Fuel": 3}, quotes={"Fuel": quote, "Refill": quote})])
        # Two hits at levels 0, 1. Refill breaks the channel. Then hit at levels 0, 1, 2.
        self.assertEqual(result["dps_U_J"]["baseline"]["likely"]["6.0"][1], (10 + 20 + 10 + 20 + 30) / 6)
        self.assertEqual(result["timeline_seconds"], [[0., 2., "Spin", 2], [2., 3., "Refill", 1],
                                                     [3., 6., "Spin", 3]])
        self.assertEqual(requests, [[], ["channelTime=1"], ["channelTime=2"]])
