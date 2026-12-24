"""Unit tests, hand-computed cases, edge cases, and randomised invariants for scout/cycle.py."""

from __future__ import annotations

import math
import random
import unittest

from scout.cycle import CALCULATOR_LABEL, cycle


class CycleHandComputed(unittest.TestCase):
    def test_exact_build_and_spend_cycle(self):
        # 2x 1.0s build (2.0s) + 1.0s spend = 3.0s cycle, 1.0s payoff -> uptime = 1/3
        # damage = (1/3)*1000 + (2/3)*200 = 466.666666...
        # break-even: (600 - 200) / (1000 - 200) = 0.5 -> DEAD (1/3 < 0.5)
        res = cycle({
            "steps": [
                {"name": "build", "actor": "player", "seconds": 1.0, "repeat": 2, "produces": {"power_charge": 1}},
                {"name": "spend", "actor": "player", "seconds": 1.0, "consumes": {"power_charge": 2}},
            ],
            "resources": {"power_charge": {"cap": 3, "start": 0}},
            "payoff": {"step": "spend", "seconds": 1.0, "dps_on": 1000},
            "setup_dps": 200,
            "best_alternative_dps": 600,
        })
        self.assertAlmostEqual(res["uptime"]["likely"], 1.0 / 3.0, places=9)
        self.assertAlmostEqual(res["uptime"]["pessimistic"], 1.0 / 3.0, places=9)
        self.assertAlmostEqual(res["uptime"]["optimistic"], 1.0 / 3.0, places=9)
        self.assertAlmostEqual(res["damage"]["likely"], 1000.0 / 3.0 + 400.0 / 3.0, places=9)
        self.assertAlmostEqual(res["break_even_uptime"], 0.5, places=9)
        self.assertAlmostEqual(res["highest_possible_uptime"], 1.0 / 3.0, places=9)
        self.assertEqual(res["verdict"], "DEAD")
        self.assertEqual(res["assumed"], [])
        self.assertEqual(res["label"], CALCULATOR_LABEL)

    def test_exact_multi_cycle_accumulation(self):
        # Produces 1 per 1.0s step, consumes 2 in 0.5s payoff, 1.0s buff.
        # Cycle 1: build (1.0s -> 1 charge), spend fails (0s).
        # Cycle 2: build (1.0s -> 2 charges), spend succeeds (0.5s -> payoff 1.0s).
        # Steady-state period = 2.5s, uptime = 1.0 / 2.5 = 0.4.
        # damage = 0.4 * 1200 + 0.6 * 200 = 480 + 120 = 600.
        # break-even vs 500: (500 - 200) / (1200 - 200) = 0.3 -> WORTH_TESTING.
        res = cycle({
            "steps": [
                {"name": "build", "actor": "player", "seconds": 1.0, "produces": {"charge": 1}},
                {"name": "spend", "actor": "player", "seconds": 0.5, "consumes": {"charge": 2}},
            ],
            "resources": {"charge": {"cap": 3, "start": 0}},
            "payoff": {"step": "spend", "seconds": 1.0, "dps_on": 1200},
            "setup_dps": 200,
            "best_alternative_dps": 500,
        })
        self.assertAlmostEqual(res["uptime"]["likely"], 0.4, places=9)
        self.assertAlmostEqual(res["damage"]["likely"], 600.0, places=9)
        self.assertAlmostEqual(res["break_even_uptime"], 0.3, places=9)
        self.assertEqual(res["verdict"], "WORTH_TESTING")

    def test_resource_expiry_blocks_then_allows(self):
        base = {
            "steps": [
                {"name": "build", "actor": "player", "seconds": 1.0, "produces": {"charge": 1}},
                {"name": "spend", "actor": "player", "seconds": 0.5, "consumes": {"charge": 2}},
            ],
            "resources": {"charge": {"cap": 3, "start": 0, "expiry": 0.8}},
            "payoff": {"step": "spend", "seconds": 1.0, "dps_on": 1000},
            "setup_dps": 100,
            "best_alternative_dps": 400,
        }
        # First charge expires at t=1.8 before second arrives at t=2.0 -> never reaches 2
        res_fail = cycle(base)
        self.assertAlmostEqual(res_fail["uptime"]["likely"], 0.0, places=9)
        self.assertAlmostEqual(res_fail["damage"]["likely"], 100.0, places=9)
        self.assertIn("expiry", res_fail["bottleneck"].lower())
        self.assertEqual(res_fail["verdict"], "DEAD")

        # With expiry=1.5s, first charge lasts until t=2.5 > 2.0 -> reaches 2 and fires every 2.5s
        longer = dict(base, resources={"charge": {"cap": 3, "start": 0, "expiry": 1.5}})
        res_ok = cycle(longer)
        self.assertAlmostEqual(res_ok["uptime"]["likely"], 0.4, places=9)
        self.assertAlmostEqual(res_ok["damage"]["likely"], 0.4 * 1000 + 0.6 * 100, places=9)
        self.assertEqual(res_ok["verdict"], "WORTH_TESTING")

    def test_per_holder_isolation_and_transfer(self):
        # Player produces power_charge (on player); ally tries to consume power_charge (on ally) -> fails!
        no_share = cycle({
            "steps": [
                {"name": "gen", "actor": "player", "seconds": 1.0, "produces": {"power_charge": 1}},
                {"name": "use", "actor": "ally", "seconds": 1.0, "consumes": {"power_charge": 1}},
            ],
            "resources": {"power_charge": {"cap": 3, "start": 0}},
            "payoff": {"step": "use", "seconds": 1.0, "dps_on": 1000},
            "setup_dps": 100,
            "best_alternative_dps": 400,
        })
        self.assertAlmostEqual(no_share["uptime"]["likely"], 0.0, places=9)
        self.assertEqual(no_share["verdict"], "DEAD")

        # Player explicitly transfers/produces ally:power_charge -> succeeds! (uptime = 1 / 2 = 0.5)
        with_share = cycle({
            "steps": [
                {"name": "gen", "actor": "player", "seconds": 1.0, "produces": {"ally:power_charge": 1}},
                {"name": "use", "actor": "ally", "seconds": 1.0, "consumes": {"ally:power_charge": 1}},
            ],
            "resources": {"ally:power_charge": {"cap": 3, "start": 0}},
            "payoff": {"step": "use", "seconds": 1.0, "dps_on": 1000},
            "setup_dps": 100,
            "best_alternative_dps": 400,
        })
        self.assertAlmostEqual(with_share["uptime"]["likely"], 0.5, places=9)
        self.assertAlmostEqual(with_share["damage"]["likely"], 550.0, places=9)
        self.assertEqual(with_share["verdict"], "WORTH_TESTING")

    def test_ranges_directionality_and_needs_uptime_verdict(self):
        # Step time: [0.5, 1.5, 2.0] -> pess=2.0, likely=1.5, opt=0.5 (high end is pessimistic for times!)
        # Payoff step: 0.5s -> total cycle pess=2.5, likely=2.0, opt=1.0
        # Payoff duration: 1.0s -> uptime pess=0.4, likely=0.5, opt=1.0
        # dps_on: [800, 1000, 1200] -> pess=800, likely=1000, opt=1200 (low end is pessimistic for damage!)
        # setup_dps: 200, best_alt: 700
        # damage: pess = 0.4*800 + 0.6*200 = 440; likely = 0.5*1000 + 0.5*200 = 600; opt = 1.0*1200 = 1200
        # likely (600) < 700, optimistic (1200) > 700 -> NEEDS_UPTIME!
        res = cycle({
            "steps": [
                {"name": "setup", "actor": "player", "seconds": [0.5, 1.5, 2.0], "produces": {"c": 1}},
                {"name": "spend", "actor": "player", "seconds": 0.5, "consumes": {"c": 1}},
            ],
            "resources": {"c": {"cap": 3, "start": 0}},
            "payoff": {"step": "spend", "seconds": 1.0, "dps_on": [800, 1000, 1200]},
            "setup_dps": 200,
            "best_alternative_dps": 700,
        })
        self.assertAlmostEqual(res["uptime"]["pessimistic"], 0.4, places=9)
        self.assertAlmostEqual(res["uptime"]["likely"], 0.5, places=9)
        self.assertAlmostEqual(res["uptime"]["optimistic"], 1.0, places=9)
        self.assertAlmostEqual(res["damage"]["pessimistic"], 440.0, places=9)
        self.assertAlmostEqual(res["damage"]["likely"], 600.0, places=9)
        self.assertAlmostEqual(res["damage"]["optimistic"], 1200.0, places=9)
        self.assertAlmostEqual(res["break_even_uptime"], (700 - 200) / (1000 - 200), places=9)
        self.assertAlmostEqual(res["highest_possible_uptime"], 1.0, places=9)
        self.assertEqual(res["verdict"], "NEEDS_UPTIME")

        # Also verify top-level `ranges` override works identically
        res_override = cycle({
            "steps": [
                {"name": "setup", "actor": "player", "seconds": 1.5, "produces": {"c": 1}},
                {"name": "spend", "actor": "player", "seconds": 0.5, "consumes": {"c": 1}},
            ],
            "resources": {"c": {"cap": 3, "start": 0}},
            "payoff": {"step": "spend", "seconds": 1.0, "dps_on": 1000},
            "setup_dps": 200,
            "best_alternative_dps": 700,
            "ranges": {
                "steps.setup.seconds": [2.0, 1.5, 0.5],
                "payoff.dps_on": [800, 1000, 1200],
            },
        })
        self.assertEqual(res_override["uptime"], res["uptime"])
        self.assertEqual(res_override["damage"], res["damage"])
        self.assertEqual(res_override["verdict"], "NEEDS_UPTIME")


class CycleEdgeCases(unittest.TestCase):
    def test_always_better(self):
        res = cycle({
            "steps": [{"name": "hit", "actor": "player", "seconds": 1.0}],
            "resources": {},
            "payoff": {"step": "hit", "seconds": 0.5, "dps_on": 1000},
            "setup_dps": 600,
            "best_alternative_dps": 500,
        })
        self.assertAlmostEqual(res["break_even_uptime"], 0.0, places=9)
        self.assertEqual(res["break_even"]["status"], "always_better")
        self.assertEqual(res["verdict"], "WORTH_TESTING")

    def test_never_better(self):
        res = cycle({
            "steps": [{"name": "hit", "actor": "player", "seconds": 1.0}],
            "resources": {},
            "payoff": {"step": "hit", "seconds": 4.0, "dps_on": 500},
            "setup_dps": 200,
            "best_alternative_dps": 600,
        })
        self.assertIsNone(res["break_even_uptime"])
        self.assertEqual(res["break_even"]["status"], "never_better")
        self.assertEqual(res["verdict"], "DEAD")
        self.assertAlmostEqual(res["uptime"]["likely"], 1.0, places=9)

    def test_no_payoff(self):
        res = cycle({
            "steps": [{"name": "hit", "actor": "player", "seconds": 1.0}],
            "resources": {},
            "payoff": {"step": "hit", "seconds": 0.0, "dps_on": 5000},
            "setup_dps": 200,
            "best_alternative_dps": 400,
        })
        self.assertAlmostEqual(res["uptime"]["likely"], 0.0, places=9)
        self.assertAlmostEqual(res["damage"]["likely"], 200.0, places=9)
        self.assertIn("no payoff", res["bottleneck"].lower())
        self.assertEqual(res["verdict"], "DEAD")

    def test_resource_deficit_and_finite_start_drains_to_zero(self):
        # Starts with 2 charges, no producer -> fires twice during warm-up, then 0 steady-state uptime
        res = cycle({
            "steps": [{"name": "spend", "actor": "player", "seconds": 1.0, "consumes": {"c": 1}}],
            "resources": {"c": {"cap": 5, "start": 2}},
            "payoff": {"step": "spend", "seconds": 1.0, "dps_on": 2000},
            "setup_dps": 100,
            "best_alternative_dps": 400,
        })
        self.assertAlmostEqual(res["uptime"]["likely"], 0.0, places=9)
        self.assertAlmostEqual(res["damage"]["likely"], 100.0, places=9)
        self.assertIn("deficit", res["bottleneck"].lower())
        self.assertEqual(res["verdict"], "DEAD")

    def test_cap_below_consume(self):
        res = cycle({
            "steps": [
                {"name": "gen", "actor": "player", "seconds": 1.0, "produces": {"c": 2}},
                {"name": "spend", "actor": "player", "seconds": 0.5, "consumes": {"c": 3}},
            ],
            "resources": {"c": {"cap": 2, "start": 0}},
            "payoff": {"step": "spend", "seconds": 2.0, "dps_on": 2000},
            "setup_dps": 100,
            "best_alternative_dps": 400,
        })
        self.assertAlmostEqual(res["uptime"]["likely"], 0.0, places=9)
        self.assertIn("cap", res["bottleneck"].lower())
        self.assertEqual(res["verdict"], "DEAD")

    def test_parallel_ally_setup(self):
        # Ally produces enemy:daze every 2.0s in parallel; player takes 0.5s to consume it, buff lasts 1.0s.
        # Refresh cadence = max(2.0, 0.5) = 2.0s -> uptime = 1.0 / 2.0 = 0.5.
        par = cycle({
            "steps": [
                {"name": "ally_daze", "actor": "ally", "seconds": 2.0, "parallel": True, "produces": {"enemy:daze": 1}},
                {"name": "consume", "actor": "player", "seconds": 0.5, "consumes": {"enemy:daze": 1}},
            ],
            "resources": {"enemy:daze": {"cap": 1, "start": 0, "expiry": 4.0}},
            "payoff": {"step": "consume", "seconds": 1.0, "dps_on": 1000},
            "setup_dps": 200,
            "best_alternative_dps": 500,
        })
        self.assertAlmostEqual(par["uptime"]["likely"], 0.5, places=9)
        self.assertAlmostEqual(par["damage"]["likely"], 600.0, places=9)
        self.assertEqual(par["verdict"], "WORTH_TESTING")

        # Same steps sequentially: 2.0 + 0.5 = 2.5s -> uptime = 1.0 / 2.5 = 0.4 (< parallel!)
        seq = cycle({
            "steps": [
                {"name": "ally_daze", "actor": "ally", "seconds": 2.0, "parallel": False, "produces": {"enemy:daze": 1}},
                {"name": "consume", "actor": "player", "seconds": 0.5, "consumes": {"enemy:daze": 1}},
            ],
            "resources": {"enemy:daze": {"cap": 1, "start": 0, "expiry": 4.0}},
            "payoff": {"step": "consume", "seconds": 1.0, "dps_on": 1000},
            "setup_dps": 200,
            "best_alternative_dps": 500,
        })
        self.assertAlmostEqual(seq["uptime"]["likely"], 0.4, places=9)
        self.assertGreater(par["uptime"]["likely"], seq["uptime"]["likely"])

        # Ally faster than player (ally 1.0s, player 1.5s) -> limited by player's 1.5s -> uptime = 1.0/1.5
        fast_ally = cycle({
            "steps": [
                {"name": "ally_daze", "actor": "ally", "seconds": 1.0, "parallel": True, "produces": {"enemy:daze": 1}},
                {"name": "consume", "actor": "player", "seconds": 1.5, "consumes": {"enemy:daze": 1}},
            ],
            "resources": {"enemy:daze": {"cap": 1, "start": 0}},
            "payoff": {"step": "consume", "seconds": 1.0, "dps_on": 1000},
            "setup_dps": 200,
            "best_alternative_dps": 500,
        })
        self.assertAlmostEqual(fast_ally["uptime"]["likely"], 2.0 / 3.0, places=9)

    def test_buff_longer_than_refresh_interval_capped_at_one(self):
        res = cycle({
            "steps": [
                {"name": "gen", "actor": "player", "seconds": 1.0, "produces": {"c": 1}},
                {"name": "buff", "actor": "player", "seconds": 0.5, "consumes": {"c": 1}},
            ],
            "resources": {"c": {"cap": 3, "start": 0}},
            "payoff": {"step": "buff", "seconds": 6.0, "dps_on": 1000},
            "setup_dps": 200,
            "best_alternative_dps": 800,
        })
        self.assertAlmostEqual(res["uptime"]["likely"], 1.0, places=9)
        self.assertAlmostEqual(res["damage"]["likely"], 1000.0, places=9)
        self.assertEqual(res["verdict"], "WORTH_TESTING")

    def test_payoff_step_with_no_time(self):
        # Sequential setup (2.0s) + 0.0s payoff step + 1.0s buff -> uptime = 0.5
        r_seq = cycle({
            "steps": [
                {"name": "setup", "actor": "player", "seconds": 2.0, "produces": {"c": 1}},
                {"name": "proc", "actor": "player", "seconds": 0.0, "consumes": {"c": 1}},
            ],
            "resources": {"c": {"cap": 3, "start": 0}},
            "payoff": {"step": "proc", "seconds": 1.0, "dps_on": 1000},
            "setup_dps": 200,
            "best_alternative_dps": 500,
        })
        self.assertAlmostEqual(r_seq["uptime"]["likely"], 0.5, places=9)

        # Parallel ally setup (2.0s) + 0.0s payoff step + 3.0s buff -> capped at 1.0
        r_par = cycle({
            "steps": [
                {"name": "ally", "actor": "ally", "seconds": 2.0, "parallel": True, "produces": {"enemy:m": 1}},
                {"name": "proc", "actor": "player", "seconds": 0.0, "consumes": {"enemy:m": 1}},
            ],
            "resources": {"enemy:m": {"cap": 1, "start": 0}},
            "payoff": {"step": "proc", "seconds": 3.0, "dps_on": 1000},
            "setup_dps": 200,
            "best_alternative_dps": 500,
        })
        self.assertAlmostEqual(r_par["uptime"]["likely"], 1.0, places=9)

        # Standalone 0.0s payoff step with no resource requirement and positive buff -> 1.0
        r_inst = cycle({
            "steps": [{"name": "proc", "actor": "player", "seconds": 0.0}],
            "resources": {},
            "payoff": {"step": "proc", "seconds": 1.0, "dps_on": 1000},
            "setup_dps": 200,
            "best_alternative_dps": 500,
        })
        self.assertAlmostEqual(r_inst["uptime"]["likely"], 1.0, places=9)

    def test_assumed_tracking_and_no_hidden_default_timings(self):
        # Missing step.seconds raises ValueError
        with self.assertRaisesRegex(ValueError, "seconds"):
            cycle({
                "steps": [{"name": "s", "actor": "player"}],
                "resources": {},
                "payoff": {"step": "s", "seconds": 1.0, "dps_on": 1000},
                "setup_dps": 100,
                "best_alternative_dps": 500,
            })

        # Missing payoff.seconds raises ValueError
        with self.assertRaisesRegex(ValueError, "seconds"):
            cycle({
                "steps": [{"name": "s", "actor": "player", "seconds": 1.0}],
                "resources": {},
                "payoff": {"step": "s", "dps_on": 1000},
                "setup_dps": 100,
                "best_alternative_dps": 500,
            })

        # Missing best_alternative_dps raises ValueError
        with self.assertRaisesRegex(ValueError, "best_alternative_dps"):
            cycle({
                "steps": [{"name": "s", "actor": "player", "seconds": 1.0}],
                "resources": {},
                "payoff": {"step": "s", "seconds": 1.0, "dps_on": 1000},
                "setup_dps": 100,
            })

        # Unknown payoff.step raises ValueError
        with self.assertRaisesRegex(ValueError, "payoff.step"):
            cycle({
                "steps": [{"name": "s", "actor": "player", "seconds": 1.0}],
                "resources": {},
                "payoff": {"step": "nope", "seconds": 1.0, "dps_on": 1000},
                "setup_dps": 100,
                "best_alternative_dps": 500,
            })

        # Tracks caller-marked AND left-assumed (omitted setup_dps, omitted cap, undeclared resource)
        res = cycle({
            "steps": [
                {
                    "name": "build",
                    "actor": "player",
                    "seconds": {"value": 1.0, "assumed": True},
                    "produces": {"r1": 1, "r2": 1},
                },
                {"name": "spend", "actor": "player", "seconds": 1.0, "consumes": {"r1": 1, "r2": 1}},
            ],
            "resources": {"r1": {"start": 0}},
            "payoff": {"step": "spend", "seconds": 1.0, "dps_on": 1000, "assumed": ["dps_on"]},
            "best_alternative_dps": 400,
            "assumed": ["custom_timing"],
        })
        assumed = set(res["assumed"])
        self.assertIn("custom_timing", assumed)
        self.assertIn("steps.build.seconds", assumed)
        self.assertIn("payoff.dps_on", assumed)
        self.assertIn("setup_dps", assumed)
        self.assertIn("resources.r1.cap", assumed)
        self.assertIn("resources.player:r2", assumed)

    def test_validation_errors(self):
        for bad in (
            "not a dict",
            {},
            {"steps": []},
            {"steps": [{"name": "a", "actor": "boss", "seconds": 1.0}], "payoff": {"step": "a", "seconds": 1, "dps_on": 1}, "best_alternative_dps": 1},
            {"steps": [{"name": "a", "actor": "player", "seconds": -1.0}], "payoff": {"step": "a", "seconds": 1, "dps_on": 1}, "best_alternative_dps": 1},
            {"steps": [{"name": "a", "actor": "player", "seconds": float("nan")}], "payoff": {"step": "a", "seconds": 1, "dps_on": 1}, "best_alternative_dps": 1},
            {"steps": [{"name": "a", "actor": "player", "seconds": [1.0, 2.0]}], "payoff": {"step": "a", "seconds": 1, "dps_on": 1}, "best_alternative_dps": 1},
            {"steps": [{"name": "a", "actor": "player", "seconds": True}], "payoff": {"step": "a", "seconds": 1, "dps_on": 1}, "best_alternative_dps": 1},
        ):
            with self.assertRaises(ValueError, msg=f"Should fail for {bad!r}"):
                cycle(bad)  # type: ignore[arg-type]


class CycleRandomisedInvariants(unittest.TestCase):
    def test_randomised_invariants(self):
        rng = random.Random(20261225)
        for trial in range(150):
            s1 = round(rng.uniform(0.2, 3.0), 2)
            s2 = round(rng.uniform(0.0, 2.0), 2)
            ps = round(rng.uniform(0.0, 5.0), 2)
            cap = rng.randint(1, 5)
            start = rng.randint(0, cap)
            prod = rng.randint(1, 3)
            cons = rng.randint(1, 4)
            rep = rng.randint(1, 3)
            exp = round(rng.uniform(0.4, 8.0), 2) if rng.random() < 0.5 else None
            par = rng.random() < 0.35
            delta = round(rng.uniform(0.05, 2.5), 2)
            setup_dps = round(rng.uniform(0.0, 400.0), 1)
            dps_on = round(rng.uniform(setup_dps, 2000.0), 1)
            alt_dps = round(rng.uniform(100.0, 1500.0), 1)

            res_cfg = {"cap": cap, "start": start}
            if exp is not None:
                res_cfg["expiry"] = exp
            rkey = "enemy:r" if par else "player:r"

            # Include ranges on step time and dps_on to check scenario monotonicity too
            s1_range = [round(s1 + delta, 2), s1, max(0.05, round(s1 * 0.7, 2))]
            dps_range = [round(dps_on * 0.8, 1), dps_on, round(dps_on * 1.2, 1)]

            base_spec = {
                "steps": [
                    {
                        "name": "setup",
                        "actor": "ally" if par else "player",
                        "seconds": s1_range,
                        "repeat": rep,
                        "parallel": par,
                        "produces": {rkey: prod},
                    },
                    {
                        "name": "pay",
                        "actor": "player",
                        "seconds": s2,
                        "consumes": {rkey: cons},
                    },
                ],
                "resources": {rkey: res_cfg},
                "payoff": {"step": "pay", "seconds": ps, "dps_on": dps_range},
                "setup_dps": setup_dps,
                "best_alternative_dps": alt_dps,
            }

            slower_spec = {
                **base_spec,
                "steps": [
                    {**base_spec["steps"][0], "seconds": [round(x + delta, 2) for x in s1_range]},
                    base_spec["steps"][1],
                ],
            }

            r_base = cycle(base_spec)
            r_slow = cycle(slower_spec)

            # Invariant 1: uptime always in [0, 1] and ordered pess <= likely <= opt
            for res in (r_base, r_slow):
                up = res["uptime"]
                dm = res["damage"]
                for sc in ("pessimistic", "likely", "optimistic"):
                    self.assertGreaterEqual(up[sc], 0.0, msg=f"trial {trial}")
                    self.assertLessEqual(up[sc], 1.0, msg=f"trial {trial}")
                    self.assertTrue(math.isfinite(dm[sc]), msg=f"trial {trial}")
                    # Invariant 2: no resource below 0 or above cap
                    scen = res["scenarios"][sc]
                    for rk, vmin in scen["resource_mins"].items():
                        self.assertGreaterEqual(vmin, -1e-9, msg=f"trial {trial} {rk} min={vmin}")
                    for rk, vmax in scen["resource_peaks"].items():
                        self.assertLessEqual(vmax, cap + 1e-9, msg=f"trial {trial} {rk} peak={vmax} > cap={cap}")

                self.assertLessEqual(up["pessimistic"], up["likely"] + 1e-6, msg=f"trial {trial}")
                self.assertLessEqual(up["likely"], up["optimistic"] + 1e-6, msg=f"trial {trial}")
                self.assertLessEqual(dm["pessimistic"], dm["likely"] + 1e-6, msg=f"trial {trial}")
                self.assertLessEqual(dm["likely"], dm["optimistic"] + 1e-6, msg=f"trial {trial}")

            # Invariant 3: more setup time NEVER raises uptime
            for sc in ("pessimistic", "likely", "optimistic"):
                self.assertLessEqual(
                    r_slow["uptime"][sc],
                    r_base["uptime"][sc] + 1e-6,
                    msg=f"trial {trial} {sc}: slower uptime {r_slow['uptime'][sc]} > base {r_base['uptime'][sc]}",
                )


if __name__ == "__main__":
    unittest.main()
