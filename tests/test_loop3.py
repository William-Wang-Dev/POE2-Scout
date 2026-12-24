from contextlib import contextmanager, redirect_stdout
import inspect
from io import StringIO
import json
import math
from pathlib import Path
import sqlite3
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from tools.search import loop3
from tools.search.__main__ import save
from tools.search.experiment import balanced, execute, export, patterns
from tools.search.paths import Tree, rank, search_tree
from tools.search.report import report
from tools.search.summary import build_metrics, checks, metric, report_loop, tune_e, tune_f


def measure(value):
    return dict(dps=math.exp(value*2), ehp=3, phys_hit=1, ele_hit=2, legal=True)


def graph():
    # Two four-point branches, one unallocated. No label on either path.
    nodes = {}
    for branch in (0, 4):
        for i in range(branch+1, branch+5):
            links = [i-1 if i != branch+1 else 0]
            if i != branch+4:
                links.append(i+1)
            nodes[i] = dict(name=str(i), kind="Notable" if i % 4 == 0 else "Normal",
                            edit=True, mode=0, links=links)
    nodes[0] = dict(kind="ClassStart", mode=0, edit=False, links=[1, 5])
    return nodes


class Methods(unittest.TestCase):
    def test_scoring(self):
        values = {"A": 1, "B": 2, "C": 3}
        hints = {k: loop3.features(dict(text=[line]), count, 10)
                 for k, line, count in (("A", "Gain", 10), ("B", "Lose 5% of maximum Life", 1),
                                        ("C", "can only be used while frozen", 0))}
        for method, expected in (("model1", "CBA"), ("model2", "AB"), ("popular", "ABC")):
            order = rank(method, values, values.get, loop3.costs(method, hints, 2, .03), 0)
            self.assertEqual(order, list(expected))
        self.assertEqual(rank("random", "ABC", None, {}, 2), rank("random", "CAB", None, {}, 2))
        self.assertTrue(loop3.features(dict(text=["unable to inflict poison"]), 0, 1)["catch"])

    def test_per_point_and_shared_travel(self):
        pool = Tree(frozenset({0}), {0: [1, 2], 1: [0], 2: [0, 3, 4], 3: [2], 4: [2]},
                    frozenset({1, 3, 4}), 3)
        score = lambda pick: sum({1: 4, 2: 0, 3: 10, 4: 6}[i] for i in pick)
        prices = {1: 6, 3: 8, 4: 1}
        self.assertEqual(search_tree("popular", pool, score, prices, 10, 0)[0], {1, 2, 3})
        self.assertEqual(search_tree("greedy", pool, score, {}, 10, 0)[0], {2, 3, 4})
        self.assertEqual(pool.drop({2, 3, 4}, 3), {2, 4})
        self.assertEqual(pool.drop({2, 3}, 3), set())
        prices = {1: 0, 3: None, 4: -10}
        self.assertEqual(search_tree("model2", pool, score, prices, 10, 0)[0], {1})

    def test_drop_refill_and_repeatable_budget(self):
        pool = Tree(frozenset({0}), {0: [1, 2, 3], 1: [0], 2: [0], 3: [0]}, frozenset({1, 2, 3}), 2)
        def score(pick):
            return 10 if pick == {2, 3} else 5 if 1 in pick else len(pick)
        self.assertEqual(search_tree("greedy", pool, score, {}, 10, 0)[0], {1})
        self.assertEqual(search_tree("local", pool, score, {}, 10, 0)[0], {2, 3})
        for method in loop3.METHODS["f"]:
            for budget in (1, 2, 5):
                def trail():
                    seen = []
                    def log(pick):
                        self.assertLessEqual(len(pick), 2)
                        self.assertNotIn(pick, seen)
                        seen.append(pick)
                        return score(pick)
                    found, n = search_tree(method, pool, log, {1: 0, 2: 0, 3: 0}, budget, 6)
                    self.assertLessEqual(n, budget)
                    self.assertEqual(n, len(seen))
                    return seen, found
                self.assertEqual(trail(), trail())

    def test_cut_and_modes(self):
        nodes = graph()
        self.assertEqual(loop3.removal(nodes, set(range(5)), [0]), {1, 2, 3, 4})
        self.assertEqual(loop3.removal(nodes, set(range(4)), [0]), set())
        nodes[4]["mode"], nodes[4]["edit"] = 1, False
        self.assertFalse(loop3.removal(nodes, set(range(5)), [0]))
        nodes[2]["mode"], nodes[2]["edit"] = 2, False
        self.assertNotIn(4, loop3.remaining(nodes, {0, 1, 2}, 4).notables)

    def test_virtual_root_survives_refund_and_seeds_travel(self):
        nodes = graph()
        nodes[0]["links"] = [5]
        nodes[9] = dict(kind="ClassStart", mode=0, edit=False, links=[1])
        nodes[1]["links"] = [9, 2]
        allocated = set(range(5))
        # Without the grant, the branch was already detached before the refund.
        self.assertFalse(loop3.removal(nodes, allocated, [0]))
        def ask(**op):
            if "tree" in op:
                return dict(nodes=nodes, allocated=sorted(allocated), roots=[0, 9])
            return measure(len(op.get("add", [])))
        result = loop3.passives(ask, {}, [], "own", 0, 0, 1, 10)
        self.assertEqual(result["cut"], [1, 2, 3, 4])
        self.assertEqual({s["node"] for s in result["singles"]}, {4, 8})
        self.assertTrue(all(s["points"] == 4 for s in result["singles"]))

    def test_radius_grants_cannot_chain(self):
        nodes = graph()
        nodes[4]["providers"] = [0]
        nodes[8]["providers"] = [4]
        self.assertEqual(loop3.reachable(nodes, {0, 4, 8}, [0]), {0, 4})

    def test_no_hidden_tree_in_method_inputs(self):
        def trial(branch):
            trace = []
            def ask(**op):
                if "tree" in op:
                    return dict(nodes=graph(), allocated=[0, *branch], roots=[0])
                return measure(len(op.get("add", [])))
            def spy(method, pool, evaluate, costs, budget, seed):
                self.assertEqual(set(inspect.getclosurevars(evaluate).nonlocals), {"ask", "base", "probes"})
                self.assertEqual(pool.start, {0})
                self.assertEqual(pool.notables, {4, 8})
                result = search_tree(method, pool, evaluate, costs, budget, seed)
                trace.append((pool, costs, result))
                return result
            with patch("tools.search.loop3.search_tree", spy):
                result = loop3.passives(ask, {}, [], "own", 0, 0, 1, 10)
            self.assertEqual(result["cut"], list(branch))
            self.assertEqual(len(result["singles"]), 2)
            for s in result["singles"]:
                self.assertAlmostEqual(s["per_point"], 1.)
            return trace
        self.assertEqual(trial(range(1, 5)), trial(range(5, 9)))

    def test_no_hidden_item_in_method_inputs(self):
        def trial(expert):
            trace = []
            def ask(**op):
                if "uniques" in op:
                    return dict(equipped={"Weapon 1": expert}, types=dict.fromkeys("abc", "bow"),
                                pool={"Weapon 1": list("abc")})
                if "unique" not in op:
                    return dict(legal=False, reason="skill")
                return measure({"a": 2, "b": 3, "c": 1}[op["unique"]])
            def spy(method, pool, evaluate, costs, seed):
                self.assertEqual(pool, ("a", "b", "c"))
                self.assertIsInstance(evaluate.__self__, dict)
                trace.append((pool, evaluate.__self__, costs))
                return rank(method, pool, evaluate, costs, seed)
            with patch("tools.search.loop3.rank", spy):
                result = loop3.slots(ask, {}, [], "own", 0, 0, 2)
            self.assertEqual(result["slots"][0]["base"], measure(1))
            self.assertEqual(result["slots"][0]["candidates"][2]["gain_u"], 0)
            return trace
        self.assertEqual(trial("a"), trial("b"))


class Protocol(unittest.TestCase):
    def test_isolate_report_and_retry_failed_build(self):
        attempts = []
        @contextmanager
        def fake_worker(runtime, xml, i, mode, entities):
            attempts.append(i)
            yield dict(base=dict(skill="s", delivery="d")), lambda **op: dict(equipped={})
            if len(attempts) == 1:
                raise ValueError("restoration failed")

        with tempfile.TemporaryDirectory() as temp, redirect_stdout(StringIO()) as out, \
                patch("tools.search.experiment.worker", fake_worker):
            path = Path(temp)
            args = SimpleNamespace(command="e", out=path, builds=path, db=path/"db",
                                   methods=["random"], split="dev", usage_ids=None, limit=3,
                                   jobs=1, penalty=0, trust=0, budget=1000, seeds=1,
                                   pob_dir=path, luajit="luajit", runtime="native")
            db = sqlite3.connect(args.db)
            db.executescript("""CREATE TABLE build(id, class);
                INSERT INTO build VALUES ('a', 'c'), ('b', 'c'), ('c', 'c');
                CREATE TABLE entity(uid, kind, name, raw);""")
            db.close()
            for i in "ab":
                (path/f"{i}.xml").write_text("<Root/>")
            (path/"c.xml").write_text("<bad")
            inputs = ([(i, "s", "asc") for i in "abc"], [], dict.fromkeys("abc", ("asc", 90)))
            execute(args, inputs, save)
            failed = path/"e-a.json"
            self.assertIn("restoration failed", json.loads(failed.read_text())["error"])
            self.assertIn("ParseError", json.loads((path/"e-c.json").read_text())["error"])
            self.assertEqual((path/"pieces.jsonl").read_text(), "")
            report(path)
            self.assertIn("0 completed, 1 skips, 2 errors", out.getvalue())
            (path/"c.xml").write_text("<Root/>")
            execute(args, inputs, save)
            self.assertEqual(attempts, ["a", "b", "a", "c"])
            self.assertIn("skip", json.loads(failed.read_text()))
            args.seeds += 1
            with self.assertRaisesRegex(ValueError, "same settings"):
                execute(args, inputs, save)

    def test_selection(self):
        rows = [(i, "x" if i < 6 else "y", "A" if i < 4 else "B") for i in range(10)]
        chosen = balanced(rows, {i: i//5 for i in range(10)})
        self.assertEqual([i for i, _, _ in chosen], [0, 1, 2, 5, 6, 7])

    def test_usage_and_slot_exclusion(self):
        xml = """<Root><Items activeItemSet="2"><Item id="1">Rarity: UNIQUE
        A</Item><ItemSet id="1"><Slot name="Ring 2" itemId="1"/></ItemSet>
        <ItemSet id="2"><Slot name="Ring 1" itemId="1"/></ItemSet></Items>
        <Tree activeSpec="2"><Spec nodes="3"/><Spec nodes="4,5"/></Tree></Root>"""
        record = loop3.usage(xml)
        self.assertEqual(record, ({"Ring 1": "A"}, {4, 5}))
        records = [("own", record)]*10 + [("other", record)]
        self.assertEqual(loop3.frequencies(records, "own", "Ring 1"), ({"A": 1}, 1))
        self.assertEqual(loop3.frequencies(records, "own", "Ring 2"), ({}, 1))
        self.assertEqual(loop3.frequencies(records, "own"), ({4: 1, 5: 1}, 1))

    def test_metrics_and_pass(self):
        order = ["abcdef", "bcdefa"]
        row = dict(test="e", slots=[dict(qualifies=True, expert="a", rankings={"random": order})])
        m = build_metrics(row)["random"]
        self.assertEqual(m["hit5"], .5)
        self.assertAlmostEqual(m["mrr"], 7/12)
        pairs = [("A", 0), ("A", 0), ("B", 1)]
        self.assertEqual(metric("e", pairs), .5)
        self.assertEqual(metric("f", pairs), 1/3)
        def sample(x, y, z):
            return [("A", dict(model2=dict(hit5=x, reached=x), random=dict(hit5=y, reached=y),
                               popular=dict(hit5=z)))]*5
        for test, values, passed in (("e", (.5, .45, .45), True), ("e", (.6, .2, .56), False),
                                     ("f", (.7, .6, 0), True), ("f", (.69, 0, 0), False)):
            self.assertEqual(checks(test, sample(*values), "model2", 100)[0], passed)
        self.assertFalse(checks("e", sample(1, 0, 0) + sample(0, .8, .8), "model2", 500)[0])

    def test_patterns_tuning_and_verdict(self):
        settings = dict(split="dev", seeds=1, penalty=0, trust=0, budget=1000, population=4)
        piece = dict(name="A", kind="unique:ring", uid="unique:ring/A",
                     features=loop3.features(dict(text=[]), 0, 1), **loop3.gains(measure(.1), measure(0)))
        slot = dict(qualifies=True, expert="A", slot="Ring 1", candidates=[piece],
                    rankings={m: [["A"]] for m in loop3.METHODS["e"]})
        row = dict(id="a", test="e", skill="s", delivery="d", ascendancy="asc", settings=settings,
                   slots=[slot], **{"class": "toy"})
        f = dict(row, test="f", slots=[], cut=[1], expert=[1], singles=[dict(piece, node=1, points=4)],
                 runs=[dict(method="model2", regained=1, reached=True, recovered=.5)])
        columns = "test build class ascendancy skill delivery uid name kind slot points gain_u gain_dps gain_survival expert"
        self.assertEqual(set(next(patterns(row))), set(columns.split()))
        with tempfile.TemporaryDirectory() as temp, redirect_stdout(StringIO()) as out:
            path = Path(temp)
            (path/"e-a.json").write_text(json.dumps(row))
            (path/"f-a.json").write_text(json.dumps(f))
            export(path)
            export(path)
            lines = (path/"pieces.jsonl").read_text().splitlines()
            self.assertEqual(len(lines), 2)
            self.assertTrue(all(json.loads(line)["expert"] for line in lines))
            tune_e(path)
            tune_f([path])
            self.assertIn("fewer than 30", out.getvalue())
            self.assertEqual(out.getvalue().count("hit@5"), 16)
            self.assertIn("best qualifying", out.getvalue())
            settings.update(split="final")
            (path/"e-a.json").write_text(json.dumps(row))
            with self.assertRaises(ValueError):
                tune_e(path)
            report_loop("e", [row]*4)
            self.assertIn("overall FAIL", out.getvalue())
            self.assertIn("descriptive only", out.getvalue())
            self.assertNotIn("toy FAIL", out.getvalue())
            with redirect_stdout(StringIO()) as partial:
                report_loop("e", [row]*3 + [dict(settings=settings, error="worker failed")])
            self.assertIn("no protocol verdict", partial.getvalue())
            self.assertNotIn("overall FAIL", partial.getvalue())
