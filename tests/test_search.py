from contextlib import redirect_stdout
from io import StringIO
import inspect
import math
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from tools.search.__main__ import schedule
from tools.search.methods import METHODS, Run, Space, search
from tools.search.race import (interactions, matched_pairs, objective, popularity, rebuild,
                               review, usage, utility)
from tools.search.report import comparison, counts, lower_bound, means, relative_rate, report_c


def space(pool="abcdef", sockets=2):
    return Space(tuple(pool), sockets, {i: frozenset([i]) for i in pool})


class Methods(unittest.TestCase):
    def test_fixed_additive(self):
        result = search("fixed", space(), lambda items: sum(map(ord, items)), 100)
        self.assertEqual(result["curve"][100]["found"], ("e", "f"))
        self.assertEqual(result["evaluations"], 7)
        self.assertTrue(result["exhausted"])

    def test_and_pair(self):
        def score(items):
            return 10 if {"a", "b"} <= items else len(items - {"a", "b"})

        for method, expected in (("fixed", 2), ("local", 10), ("mcts", 10)):
            result = search(method, space(), score, 100)
            self.assertEqual(result["curve"][100]["value"], expected)

    def test_seed_and_distinct_budget(self):
        for method in METHODS:
            pool = space("abcdefghijkl", 4)
            def run():
                seen = []
                def evaluate(items):
                    self.assertNotIn(items, seen)
                    seen.append(items)
                    return sum(map(ord, items))
                result = search(method, pool, evaluate, 30, 45, pool.pool if method == "popular" else None)
                self.assertEqual(result["evaluations"], len(seen))
                self.assertEqual(len(seen), 13 if method == "fixed" else 30)
                return seen, result
            self.assertEqual(run(), run())

    def test_illegal_costs_and_family_conflicts(self):
        pool = space()
        pool.families["a"] = frozenset("ab")
        self.assertFalse(pool.valid(["a", "b"]))
        self.assertFalse(pool.valid(["a", "a"]))
        self.assertFalse(pool.valid(["c", "d", "e"]))
        run = Run(pool, lambda items: -math.inf, 10, 0)
        self.assertEqual(run.score("ab"), -math.inf)
        run.score("ba")
        run.score("cd")
        self.assertEqual(len(run.scores), 2)
        self.assertEqual(run.invalid, 2)
        self.assertFalse(run.best)
        for method in METHODS:
            def evaluate(items):
                self.assertTrue(pool.valid(items))
                return len(items)
            search(method, pool, evaluate, 100, ranking=pool.pool if method == "popular" else None)

    def test_checkpoint_budget_and_monotonicity(self):
        pool = space(tuple(str(i) for i in range(120)), 4)
        for method in METHODS:
            result = search(method, pool, lambda items: sum(map(int, items)), 1000,
                            ranking=pool.pool if method == "popular" else None)
            self.assertEqual(list(result["curve"]), [100, 300, 1000])
            values = [p["value"] for p in result["curve"].values()]
            self.assertEqual(values, sorted(values))
            self.assertTrue(all(v is not None for v in values))

    def test_no_answer_channel(self):
        # Changing the answer while keeping all public inputs and the oracle
        # identical cannot change the queries, even for popular.
        catalog = {i: dict(name=i, text=[]) for i in "abcdefgh"}
        row = dict(dps=10, ehp=9, phys_hit=10, ele_hit=11, unmet={}, accepted=True)

        def trial(hidden):
            calls = []
            def ask(supports):
                calls.append(tuple(supports))
                return row
            def checked(method, domain, evaluate, budget, seed, ranking):
                self.assertEqual(set(vars(domain)), {"pool", "sockets", "families"})
                self.assertEqual(domain.pool, tuple(catalog))
                self.assertEqual(set(inspect.getclosurevars(evaluate.__wrapped__).nonlocals),
                                 {"ask", "unmet", "floors"})
                self.assertEqual(ranking is None, method != "popular")
                return search(method, domain, evaluate, budget, seed, ranking)
            info = dict(socketed=True, expert=list(hidden), pool=list(catalog), gem="gem",
                        families={i: [] for i in catalog}, base=row)
            with patch("tools.search.race.search", checked):
                rebuild(info, ask, catalog, [], "asc", 15, 2)
            self.assertEqual(calls[0], tuple(hidden))
            return calls[1:]
        self.assertEqual(trial("abcd"), trial("efgh"))
        with self.assertRaises(ValueError):
            search("fixed", space(), len, 10, ranking=["a"])


class Race(unittest.TestCase):
    def test_legality(self):
        row = dict(accepted=True, dps=9, ehp=95, phys_hit=96, ele_hit=97,
                   unmet=dict(Spirit=1, Dex=0, Int=0, Str=2))
        def score(**changes):
            return objective({**row, **changes}, row["unmet"], dict(ehp=95, phys_hit=95, ele_hit=95))
        self.assertEqual(score(), math.log(9))
        for k in row["unmet"]:
            self.assertEqual(score(unmet={**row["unmet"], k: 3}), -math.inf)
        for k in ("ehp", "phys_hit", "ele_hit"):
            self.assertEqual(score(**{k: 94}), -math.inf)
        self.assertEqual(score(accepted=False), -math.inf)
        self.assertEqual(score(dps=0), -math.inf)

    def test_popular_excludes_whole_ascendancy(self):
        xml = """<Root><Skills activeSkillSet="1"><SkillSet id="1">
          <Skill><Gem skillId="s"/><Gem skillId="b"/><Gem skillId="a" enabled="false"/></Skill>
          <Skill enabled="false"><Gem skillId="s"/><Gem skillId="c"/></Skill>
          </SkillSet></Skills></Root>"""
        groups = usage(xml, set("abc"))
        self.assertEqual(groups, {"s": {"b"}})
        records = [("own", {"s": {"a"}})]*20 + [("other", {"t": {"c"}})]*8
        self.assertEqual(popularity(records+[("other", groups)]*4, "own", "s", "abc"),
                         (["c", "b", "a"], 4, True))
        self.assertEqual(popularity(records+[("other", groups)]*5, "own", "s", "abc"),
                         (["b", "a", "c"], 5, False))

    def test_review(self):
        point = dict(found=["a"], value=math.log(10))
        review(point, ["Ice II", "Other"], {"a": dict(name="Ice I", text=["Cannot freeze"])}, 10)
        self.assertEqual(point["recovered"], .5)
        self.assertTrue(point["reached"])
        self.assertEqual(point["review"], {"Ice I": ["Cannot freeze"]})

    def test_pairs_and_utility(self):
        class Graph:
            def score_components(self, a, b):
                return {"graph": {("b", "a"): 3, ("a", "c"): 2}.get((a, b), 0)}
        pieces = [dict(uid=i, main=i == "d") for i in "abcd"]
        kinds = dict.fromkeys("abcd", "support")
        self.assertEqual(matched_pairs(pieces, kinds, Graph(), 0), [((1, 2), (2, 3))])
        base = dict(skill="toy", dps=4, ehp=3, ele_hit=2, phys_hit=5)
        self.assertAlmostEqual(utility(base), .5*math.log(8))
        self.assertIsNone(utility(dict(base, dps=0)))
        calls = []
        def ask(remove):
            calls.append(remove)
            return dict(base, dps=1 if remove == (1, 2) else 4)
        result = interactions(dict(base=base, pieces=pieces), ask, kinds, Graph(), 0)
        self.assertEqual(len(calls), 5)
        self.assertAlmostEqual(result["matches"][0]["linked"]["interaction"], -math.log(2))
        kinds["a"] = "unique"
        self.assertEqual(matched_pairs(pieces, kinds, Graph(), 0), [])

    def test_report_math(self):
        matches = [dict(linked={"interaction": a}, unlinked={"interaction": b})
                   for a, b in [(-.03, .04), (.1, 0), (.02, -.02), (None, .1)]]
        self.assertEqual(counts(matches), (2, 1, 3))
        self.assertEqual(relative_rate([(2, 1, 3), (2, 0, 7)]), 4)
        self.assertEqual(lower_bound([(2, 1, 3)]*3, relative_rate, 100), 2)
        self.assertEqual(comparison([1, 1], [.5, .5]), (.5, .5))
        def run(method, value):
            point = dict(ratio=value, reached=value >= .95, recovered=.5)
            return dict(method=method, curve=dict.fromkeys(["100", "300", "1000"], point),
                        evaluations=1000, exhausted=False)
        row = dict(settings=[1000, 2], runs=[run(m, 1) for m in METHODS]+[run("random", .8)])
        self.assertEqual(means(row, 100)["random"]["reached"], .5)
        output = StringIO()
        with redirect_stdout(output):
            report_c([row]*2)
        self.assertIn("vs random +50.00% >=10pp PASS", output.getvalue())
        self.assertIn("partial", output.getvalue())

    def test_resume_and_skill_cap(self):
        with tempfile.TemporaryDirectory() as temp:
            args = SimpleNamespace(out=Path(temp), command="c", limit=4, jobs=3, budget=100, seeds=2)
            candidates = [(str(i), "a" if i < 5 else "b", "dev") for i in range(7)]
            def task(i, skill, asc):
                return dict(settings=[100, 2], elapsed=0, **({"skip": True} if i == "0" else {}))
            with redirect_stdout(StringIO()):
                schedule(args, candidates, task)
                schedule(args, candidates, lambda *args: self.fail("reran completed build"))
            self.assertEqual(sorted(p.stem for p in args.out.glob("*.json")),
                             ["c-0", "c-1", "c-2", "c-3", "c-5"])
