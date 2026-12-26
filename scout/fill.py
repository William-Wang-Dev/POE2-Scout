"""Budgeted search over PoB support combinations and connected passive paths."""
from collections import deque
from dataclasses import dataclass
from itertools import combinations
from math import inf
from random import Random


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

    def score(self, items):
        items = frozenset(items)
        if items in self.scores:
            return self.scores[items]
        value = self.evaluate(items) if self.space.valid(items) else -inf
        self.scores[items] = value
        # Partial probes inform construction, but cannot win the race.
        if len(items) == self.space.sockets and value > self.value:
            self.value, self.best = value, tuple(sorted(items))
        n = len(self.scores)
        if n == self.budget:
            raise Finished
        return value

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

    def construct(self):
        selected = frozenset()
        pool = self.shuffle(self.space.pool)
        while len(selected) < self.space.sockets:
            scores = {}
            for item in pool:
                if item in selected or not self.space.valid(selected | {item}):
                    continue
                # Reserve a probe at each deadline for a full recommendation
                # from the scores available so far.
                if len(self.scores) + 1 == self.budget:
                    top = self.space.fill(selected, sorted(scores, key=scores.get, reverse=True))
                    if len(top) == self.space.sockets:
                        self.score(top)
                scores[item] = self.score(selected | {item})
            if not scores:
                break
            order = sorted(scores, key=scores.get, reverse=True)
            selected = selected | {order[0]}
        if len(selected) == self.space.sockets:
            self.score(selected)
        return selected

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
        items = self.construct()
        starts = self.starts()
        if len(items) < self.space.sockets:
            items = next(starts, None)
        while items:
            items = self.improve(items) or next(starts, None)

def search_supports(space, evaluate, budget):
    run = Run(space, evaluate, budget, 0)
    try:
        run.local()
    except Finished:
        pass
    return run.best, len(run.scores)


@dataclass(frozen=True)
class Tree:
    # Fixed allocation is already connected. Only expose the shared frontier.
    start: frozenset
    links: dict
    notables: frozenset
    points: int
    direct: frozenset = frozenset()

    def paths(self, picked):
        """One shortest path per next notable, charging shared travel once."""
        room = self.points - len(picked)
        if room <= 0:
            return {}
        seen = set(self.start | picked)
        queue = deque((i, ()) for i in sorted(seen-self.direct))
        paths = {i: frozenset({i}) for i in self.direct - picked}
        while queue:
            i, path = queue.popleft()
            for j in self.links[i]:
                if j in seen:
                    continue
                seen.add(j)
                route = path + (j,)
                if j in self.notables:
                    if j in paths:
                        continue
                    paths[j] = frozenset(route)
                elif len(route) < room:
                    queue.append((j, route))
        return paths

    def drop(self, picked, target):
        """Keep only connected branches leading to other picked notables."""
        keep = set(picked - {target})
        seen = set(self.start)
        queue = list(seen)
        for i in queue:
            for j in self.links[i]:
                if j in keep and j not in seen:
                    seen.add(j)
                    queue.append(j)
        keep &= seen | self.direct
        while True:
            leaves = {i for i in keep - self.notables
                      if sum(j in keep or j in self.start for j in self.links[i]) <= 1}
            if not leaves:
                return frozenset(keep)
            keep -= leaves


def search_tree(pool, evaluate, budget):
    rng = Random(0)
    scores = {frozenset(): 0.}

    def score(pick):
        if pick not in scores and len(scores) <= budget:
            scores[pick] = evaluate(pick)
        return scores.get(pick, -inf)

    def fill(pick, banned=None):
        while len(scores) <= budget:
            paths = pool.paths(pick)
            options = sorted(i for i in paths if i != banned)
            rng.shuffle(options)
            best, rate = pick, 0.
            for i in options:
                candidate = pick | paths[i]
                gain = (score(candidate) - score(pick)) / len(paths[i])
                if gain > rate:
                    best, rate = candidate, gain
            if best == pick:
                break
            pick = best
        return pick

    best = fill(frozenset())
    while len(scores) <= budget:
        drops = sorted(best & pool.notables)
        rng.shuffle(drops)
        for i in drops:
            other = fill(pool.drop(best, i), i)
            if score(other) > score(best):
                best = other
                break
        else:
            break
    return best, len(scores) - 1


def reachable(nodes, allocated, roots):
    """Mirror Lua connected(): only linked nodes can provide a radius grant."""
    seen = set(roots)
    queue = list(roots)
    for i in queue:
        mode = nodes[i]["mode"]
        for j in nodes[i]["links"]:
            if j in allocated and j not in seen and (not mode or nodes[j]["mode"] == mode):
                seen.add(j)
                queue.append(j)
    return seen | {i for i in allocated-seen if seen.intersection(nodes[i].get("providers", ()))}


def removal(nodes, allocated, roots, seed=0, locked=frozenset()):
    """Sample uniformly from feasible sets, independently of any measurement."""
    # Refunding a pre-existing disconnected component cannot be reversed legally.
    if not allocated <= reachable(nodes, allocated, roots):
        return frozenset()
    notable = sorted(i for i in allocated - locked if nodes[i]["edit"] and nodes[i]["kind"] == "Notable")
    choices = [c for n in range(1, 4) for c in combinations(notable, n)]
    Random(seed).shuffle(choices)
    for choice in choices:
        cut = refund(nodes, allocated, roots, choice)
        if 4 <= len(cut) <= 15 and not cut.intersection(locked):
            return cut
    return frozenset()


def refund(nodes, allocated, roots, choice):
    """Prune travel only when it strands no other non-travel allocations."""
    cut = set(choice)
    kept = allocated - cut
    seen = reachable(nodes, kept, roots)
    detached = kept - seen
    if any(not nodes[i]["edit"] or nodes[i]["kind"] != "Normal" for i in detached):
        return frozenset()
    cut |= detached
    # Prune newly dangling travel only. Leave unrelated pre-existing leaves.
    pending = list(cut)
    for i in pending:
        for j in nodes[i]["links"]:
            if (j in seen and nodes[j]["edit"] and nodes[j]["kind"] == "Normal"
                    and sum(k in seen for k in nodes[j]["links"]) <= 1):
                seen.remove(j)
                cut.add(j)
                pending.append(j)
    return frozenset(cut) if seen <= reachable(nodes, allocated-cut, roots) else frozenset()


def remaining(nodes, kept, points, roots=None):
    # Detached allocations granted by a radius cannot seed travel.
    # Alternate class starts are roots even though they cost no allocated point.
    connected = set(roots) if roots is not None else {i for i in kept if nodes[i]["kind"] == "ClassStart"}
    queue = list(connected)
    for i in queue:
        for j in nodes[i]["links"]:
            if j in kept and not nodes[j]["mode"] and j not in connected:
                connected.add(j)
                queue.append(j)
    start = frozenset(connected)
    allowed = start.union(i for i, n in nodes.items() if n["edit"] and i not in kept)
    links = {i: tuple(sorted(j for j in nodes[i]["links"] if j in allowed)) for i in allowed}
    notables = frozenset(i for i in allowed-start if nodes[i]["kind"] == "Notable")
    direct = frozenset(i for i in notables if start.intersection(nodes[i].get("providers", ())))
    return Tree(start, links, notables, points, direct)


