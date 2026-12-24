"""Loop 3 methods. No build, worker metadata, labels or review rows here."""
from collections import deque
from dataclasses import dataclass
from math import inf
from random import Random


def rank(method, pool, evaluate, costs, seed):
    order = sorted(pool)
    Random(seed).shuffle(order)  # also break ties independently of export order
    if method == "random":
        return order
    if method == "popular":
        return sorted(order, key=costs.get, reverse=True)
    if method == "model2":
        order = [i for i in order if costs[i] is not None]
    elif method != "model1":
        raise ValueError(method)
    return sorted(order, key=lambda i: evaluate(i) + costs.get(i, 0), reverse=True)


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


def search_tree(method, pool, evaluate, costs, budget, seed):
    rng = Random(seed)
    scores = {frozenset(): 0.}
    empty = frozenset()

    def score(pick):
        if pick not in scores:
            adjustment = sum(costs[i] for i in sorted(pick & pool.notables)) if method == "model2" else 0
            scores[pick] = evaluate(pick) + adjustment
        return scores[pick]

    def fill(pick, banned=None):
        while len(scores) <= budget:
            paths = pool.paths(pick)
            options = sorted(i for i in paths if i != banned and costs.get(i, 0) is not None)
            if not options:
                break
            rng.shuffle(options)
            if method == "random":
                pick |= paths[options[0]]
            elif method == "popular":
                pick |= paths[max(options, key=lambda i: costs[i]/len(paths[i]))]
            else:
                best, rate = pick, 0.
                for i in options:
                    candidate = pick | paths[i]
                    if len(scores) > budget and candidate not in scores:
                        break
                    gain = (score(candidate) - score(pick)) / len(paths[i])
                    if gain > rate:
                        best, rate = candidate, gain
                if best == pick:
                    break
                pick = best
        return pick

    if method == "random":
        # Probe complete random legal paths. Bound repeated draws near saturation.
        best = empty
        repeats = 0
        while len(scores) <= budget and repeats < 100:
            pick = fill(empty)
            repeats = repeats + 1 if pick in scores else 0
            if score(pick) > score(best):
                best = pick
    elif method in ("popular", "greedy", "local", "model2"):
        best = fill(empty)
        score(best)
        if method in ("local", "model2"):
            while len(scores) <= budget:
                drops = sorted(best & pool.notables)
                rng.shuffle(drops)
                for i in drops:
                    partial = pool.drop(best, i)
                    score(partial)
                    other = fill(partial, i)
                    if score(other) > score(best):
                        best = other
                        break
                    if len(scores) > budget:
                        break
                else:
                    break
    else:
        raise ValueError(method)
    if scores[best] == -inf:
        best = empty
    return best, len(scores)-1
