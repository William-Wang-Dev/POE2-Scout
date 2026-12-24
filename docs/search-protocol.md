# Search race protocol v1 (frozen 2026-12-24, before any result)
Question: can a search with the calculator as judge rebuild what expert players chose, when nobody tells it the answer? Which method does it best? PoB model values, not in-game proof.

## Test C: rebuild the main skill's supports
Builds: dev ascendancies, level >= 90, strict mode, chosen damage skill is a socketed gem with >= 4 enabled supports. Take proven_strong builds first, then highest power; at most 3 per main skill; 40 builds.
Hide ALL supports of the chosen damage skill's gem group. Tell the search only the skill, the number of empty sockets and the rest of the build. Pool: every support in scout.db that PoB accepts for the skill; no hint about which were hidden, or their gem level (use one standard level and quality for all, and re-measure the expert set at that same level).
Rules for all methods: no support twice, no two tiers of one support family, unmet attribute and Spirit needs no worse than in the expert build, each survival number >= 95% of the expert build's. An illegal set scores as worthless and still costs one evaluation.
Goal value: log strict damage of the whole set in this build.
Methods, same budget each (record best-so-far at 100, 300 and 1000 evaluations):
1. random: random legal sets.
2. popular: most used supports for this skill in builds of OTHER ascendancies (all skills when < 5 such builds), then random swaps from it.
3. fixed: score each support once alone, take the best ones by that fixed score.
4. local: context scores. Add the best next support given those already chosen, then keep swapping one, then two at a time; restart when stuck.
5. mcts: Monte Carlo tree search (UCT, progressive widening), one support per tree level.
Methods 3-5 may see no ladder data. Five seeds for random methods; report the mean.
Metrics per build: found damage / expert damage; reaches >= 95% of expert (yes/no); share of hidden supports recovered exactly (tier ignored).
Pass (at 1000): a method reaches >= 95% of expert damage in >= 70% of builds, and in >= 10 points more builds than random, build-bootstrap 95% lower bound > 0. Beating popular is reported separately.
Experts also pick supports for area, comfort or sustain, so more damage than the expert is not proof of a better build.

## Test D: do linked pairs really interact?
60 dev builds. Up to 60 linked and 60 unlinked pairs per build, matched by piece kinds, never including the main skill. Linked = LinkScorer graph component >= 3.0 in either direction; unlinked = 0 in both. Remove a, b and both: I = U(both removed) - U(a removed) - U(b removed) + U(intact), U = 0.5 ln dps + 0.5 min(ln ehp, ln phys_hit, ln ele_hit). Run strict and exported.
Pass: |I| >= 0.03 occurs at least 1.5 times as often in linked pairs, build-bootstrap 95% lower bound of the ratio > 1.

Hidden ascendancies are not touched. A failed test is reported as failed.

# Loop 2: model with catches and trust (written after race 1, before any loop 2 result)
Race 1 showed the search exploits supports whose catch PoB ignores (Zerphi's Infamy, Hit and Run, Minion Pact, Concentrated Area).
Model 2 goal value of a set = log strict damage - penalty * (supports with a trade-off the calculator ignores) + trust * sum of log usage share (all skills, OTHER ascendancies only). Supports with a hard usage condition (Glory gained as a requirement, "cannot be used until", "can only be used after", "only takes effect if") are not allowed; they belong in a separate "test in game" list.
Tune penalty in {0, 0.1, 0.2, 0.4}, then trust in {0.03, 0.1, 0.2}, on the dev builds of race 1 with method local, 1000 evaluations, 1 seed. Choose the highest share of recovered expert supports among settings that reach >= 95% of expert damage in >= 70% of builds.
Final check, run ONCE on 40 builds of the hidden ascendancies (same selection rule), 2 seeds: random, popular, model 1 fixed and local, model 2 local.
Pass: model 2 reaches >= 95% of expert damage in >= 70% of builds AND recovers >= 5 points more expert supports than model 1 local, build-bootstrap 95% lower bound > 0. Comparison with popular is reported either way. Trust pulls towards common choices, so novelty must be judged separately.
Frozen after dev tuning: penalty 0.1, trust 0.03 (dev recovery 37.6%, reach 100%; model 1 local 22.8%, popular 30.1%).
