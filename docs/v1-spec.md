# Version 1 spec (frozen 2026-12-25, from a three-agent strategy round)
Purpose: an agent proposes little-explored play styles; code does everything that has one right answer; the player tests in game.

## Code owns (one right answer)
Retrieval, quotes, slots, which support is on which skill, two-hand/off-hand, Squire limits, spending more of a resource than is gained, swap measurement, filling supports and passives, cycle arithmetic and break-even, catch flags, novelty counts.
## Agent owns (live reasoning)
The loop idea, who gains/holds/spends, unclear wording ("instead", "counts as"), timing assumptions, reading a calculator zero or a too-good gain, tolerating a drawback, fun and difference, the one observation that kills the idea.

## Tools added to scout.mcp and `python3 -m scout ask` (existing tools stay)
- `builds {ascendancy?, skill?, limit}` -> starting builds: id, level, skill, calculated dps and survival. Reference bodies, not recommendations.
- `measure {build, swaps:[{remove?, add?, slot?}], toggles:[named PoB condition], skill?}` -> before/after dps, ehp, phys_hit, ele_hit, speed; legality; unmet attribute/Spirit; unparsed lines; catches; which toggle creates how much of the change. Base is strict; only the named toggles are switched on.
- `toggles {query}` -> matching PoB condition names and labels.
- `fill {build, locked:[uids], what: supports|passives, budget}` -> frozen search from tools/search (supports penalty 0.1 trust 0.03; passives 0 and 0), with catches.
- `cycle {steps:[{name, actor, seconds, repeat?, produces?, consumes?, parallel?}], resources:{name:{cap, start}}, payoff:{step, seconds, dps_on}, setup_dps, best_alternative_dps, ranges}` -> uptime and damage for pessimistic/likely/optimistic, break-even uptime, highest possible uptime, bottleneck, verdict DEAD | NEEDS_UPTIME | WORTH_TESTING, and which inputs were assumed. Implemented by scout/cycle.py: `cycle(spec: dict) -> dict`, raising ValueError with a clear message.
- `check` also accepts any database piece (not only the pack), needs `on` for each support (the skill it sits on), and reports: unfit support for that skill, two-hand plus off-hand, Squire using an item-granted or non-melee skill, a lockout ("cannot gain X while") that blocks the card's own loop, hard usage conditions without a piece that pays them.
Damage numbers in answers must come from these tools, be shown as ranges, and be labelled "calculator, not in-game".
