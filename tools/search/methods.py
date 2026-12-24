"""Black-box maximizers. Only popular takes a usage ranking."""
from dataclasses import dataclass, field
from itertools import combinations
from math import inf, log, sqrt
from random import Random

CHECKPOINTS = (100, 300, 1000)
METHODS = ("random", "popular", "fixed", "local", "mcts")


@dataclass(frozen=True)
class Space:
    pool: tuple[str, ...]
    sockets: int
    families: dict[str, frozenset[str]]

    def valid(self, items):
        used = set()
        for item in items:
            if item not in self.families or used & self.families[item]:
                return False
            used.update(self.families[item])
        return len(items) <= self.sockets and len(items) == len(set(items))

    def fill(self, start, order):
        items = frozenset(start)
        for item in order:
            if len(items) == self.sockets:
                break
            if self.valid(items | {item}):
                items = items | {item}
        return items


class Finished(Exception):
    pass


class Run:
    def __init__(self, space, evaluate, budget, seed):
        self.space = space
        self.evaluate = evaluate
        self.budget = budget
        self.rng = Random(seed)
        self.scores = {}
        self.best = ()
        self.value = -inf
        self.curve = {}
        self.invalid = 0

    def score(self, items):
        items = frozenset(items)
        if items in self.scores:
            return self.scores[items]
        value = self.evaluate(items) if self.space.valid(items) else -inf
        self.scores[items] = value
        self.invalid += value == -inf
        # Partial probes inform construction, but cannot win the race.
        if len(items) == self.space.sockets and value > self.value:
            self.value, self.best = value, tuple(sorted(items))
        n = len(self.scores)
        if n in CHECKPOINTS or n == self.budget:
            self.record(n)
        if n == self.budget:
            raise Finished
        return value

    def record(self, n):
        self.curve[n] = dict(found=self.best, value=self.value if self.best else None)

    def shuffle(self, items):
        return self.rng.sample(items, len(items))

    def starts(self):
        # Fall back to exhaustive iteration near saturation on small domains.
        for _ in range(self.budget * 3):
            items = self.space.fill([], self.shuffle(self.space.pool))
            if len(items) == self.space.sockets and items not in self.scores:
                yield items
        for items in combinations(self.space.pool, self.space.sockets):
            if self.space.valid(items) and frozenset(items) not in self.scores:
                yield frozenset(items)

    def random(self):
        for items in self.starts():
            self.score(items)

    def popular(self, ranking):
        start = self.space.fill([], ranking)
        if len(start) == self.space.sockets:
            self.score(start)
            for items in self.neighbors(start, 1):
                self.score(items)

    def construct(self, fixed):
        selected = frozenset()
        pool = self.space.pool if fixed else self.shuffle(self.space.pool)
        while len(selected) < self.space.sockets:
            scores = {}
            for item in pool:
                if item in selected or not self.space.valid(selected | {item}):
                    continue
                # Reserve a probe at each deadline for a full recommendation
                # from the scores available so far.
                if len(self.scores) + 1 in (*CHECKPOINTS, self.budget):
                    top = self.space.fill(selected, sorted(scores, key=scores.get, reverse=True))
                    if len(top) == self.space.sockets:
                        self.score(top)
                scores[item] = self.score(selected | {item})
            if not scores:
                break
            order = sorted(scores, key=scores.get, reverse=True)
            if fixed:
                selected = self.space.fill(selected, order)
                break
            selected = selected | {order[0]}
        if len(selected) == self.space.sockets:
            self.score(selected)
        return selected

    def fixed(self):
        self.construct(True)

    def neighbors(self, items, width):
        outside = [i for i in self.space.pool if i not in items]
        drops = list(combinations(sorted(items), width))
        for add in combinations(self.shuffle(outside), width):
            for drop in self.shuffle(drops):
                candidate = items.difference(drop).union(add)
                if self.space.valid(candidate):
                    yield candidate

    def improve(self, items):
        # First improvement. Limit each neighborhood sample so two-way
        # moves and restarts get a turn even on large pools.
        value = self.score(items)
        for width in (1, 2):
            probes = 0
            for candidate in self.neighbors(items, width):
                probes += candidate not in self.scores
                if self.score(candidate) > value:
                    return candidate
                if probes >= max(20, self.budget // 10):
                    break

    def local(self):
        items = self.construct(False)
        starts = self.starts()
        if len(items) < self.space.sockets:
            items = next(starts, None)
        while items:
            items = self.improve(items) or next(starts, None)

    def mcts(self):
        root = Node(frozenset())
        repeats = 0
        fallback = self.starts()
        while True:
            path = [root]
            node = root
            while len(node.items) < self.space.sockets:
                if node.actions is None:
                    node.actions = [x for x in self.shuffle(self.space.pool)
                                    if x not in node.items and self.space.valid(node.items | {x})]
                if node.actions and len(node.children) < 2 * sqrt(node.visits + 1):
                    child = Node(node.items | {node.actions.pop()})
                    node.children.append(child)
                    path.append(child)
                    node = child
                    break
                if not node.children:
                    break
                node = max(node.children, key=lambda child: child.uct(node.visits))
                path.append(node)
            items = self.space.fill(node.items, self.shuffle(self.space.pool))
            if len(items) < self.space.sockets or items in self.scores:
                repeats += 1
            else:
                repeats = 0
            if repeats >= 50:
                # Check exhaustion and restart the tree on a fresh rollout.
                fresh = next(fallback, None)
                if fresh is None:
                    return
                self.score(fresh)
                root = Node(frozenset())
                repeats = 0
                continue
            value = self.score(items) if len(items) == self.space.sockets else -inf
            for ancestor in path:
                ancestor.visits += 1
                ancestor.total += value if value != -inf else -100


@dataclass
class Node:
    items: frozenset
    children: list = field(default_factory=list)
    actions: list | None = None
    visits: int = 0
    total: float = 0

    def uct(self, parent_visits):
        return self.total / self.visits + sqrt(2 * log(parent_visits) / self.visits)


def search(method, space, evaluate, budget, seed=0, ranking=None):
    if method not in METHODS or (ranking is not None) != (method == "popular"):
        raise ValueError("only popular requires a ranking")
    run = Run(space, evaluate, budget, seed)
    try:
        if ranking is None:
            getattr(run, method)()
        else:
            run.popular(ranking)
    except Finished:
        pass
    for n in (*CHECKPOINTS, budget):
        if n <= budget and n not in run.curve:
            run.record(n)
    return dict(method=method, seed=seed, evaluations=len(run.scores), invalid=run.invalid,
                exhausted=len(run.scores) < budget, curve=run.curve)
