# Forge protocol

Written 2026-12-25, before any Forge code or result. Numbers are calculator, not in-game.

**Goal.** Design a whole legal character from an empty body that kills as fast as possible and stays alive. Damage is the objective. Survival is a floor to pass, not a score to maximise.

**Question.** Can search from an empty body reach the strength of proven builds without seeing them?

## Fair comparison
- Same level, passive points, gem levels, quality and gear budget on both sides.
- Gear budget: one fixed rare standard for every slot. Up to three uniques. No corrupted, mirrored or fractured extras.
- Reference: the real build keeps its ascendancy, tree, gems and up to three of its uniques. Its rares are replaced by the same standard, with affixes chosen by the same optimiser. Report its original strength beside it.
- Both sides are scored by the same fight model.

## Fight model
- A condition counts only when the build contains its supplier. Each has a stated uptime with a low, likely and high value.
- Score is likely damage per second over the whole cycle, including setup. Report low and high.
- Damage parts of one skill are listed separately. Any overlap is a stated assumption and is the same for both sides.

## Floors
Physical hit, elemental hit and EHP each reach at least 90% of the fair reference. Elemental resistances are 75%. No unmet attributes or Spirit. Costs are sustainable or flagged.

## Data
- Development: Knight sword builds.
- Stage 1 test: Master at Arms and other sword builds, one run.
- Stage 2 test: mace builds of every class. **Sealed.** Nobody reads, measures or summarises them before the Stage 1 code is frozen. Earlier work has seen a few Sunder builds. That is a known leak.
- The search never reads ladder usage.

## Gates
| Gate | Pass | Fail |
|---|---|---|
| 0: can it build a body? Knight with Eviscerate, Cyclone, Charged Slash. Fixed skill, one search budget of 5,000 evaluations, best of 3 seeds | 2 of 3 reach 85% of the fair reference | Best skill under 70%. Then start from real bodies instead |
| 1: sword test | 85% of reference on 70% of cases, and at least 15 points above random start with the same local search | Under 50% of cases |
| 2: mace test, no scoring changes allowed | Same as gate 1 | Under 50% of cases |

Between pass and fail is unclear and is reported that way. A bug fix after a test is allowed only when it is wrong for both sides. It is listed.

**Similar** is recorded, not scored: same weapon setup, same main damage part, same top three damage layers.

## Amendment, 2026-12-25, written before any hidden result

Two rounds on the same three Knights have used them up as evidence. They stay
as regression checks. Gate 0 is replaced by the **taste test**: does the model
rank the pieces experts chose above legal alternatives? Expert choice is
evidence, not truth. Players also buy comfort, defence and what they can
afford, so passing means "worth searching with", never "the numbers are right".

Pass marks, on hidden sword characters only, averaged per character and then
per family of similar builds, with 95% intervals:

| Check | Pass |
|---|---|
| Main damage loop can be scored | 90% of characters |
| Rank of offensive choices against credible alternatives (50 = random) | mean 70, lower bound 60 |
| Gain over plain calculator damage | 5 points, lower bound above 0 |
| Offensive or supply pieces the model calls worthless | 10% at most, upper bound 15% |
| Impossible or unsupplied conditions earn nothing | 100% of prepared cases |

Too few independent characters means "inconclusive", not "passed". The other
hidden attack characters are reported next to this and do not count.

Rules for repairs: each needs game text or a measurement as its reason.
Popularity is never a reason. Results for uncommon choices are shown
separately, so the model is not trained to repeat the crowd.

Gates 1 and 2 stay as tests of the search. A fair reference below 80% of its
original without a listed cause is unresolved, not a win.

**Joining ideas to the search.** An idea locks its few pieces and the search
fills the rest. A line the calculator cannot read is scored twice, absent and
present, and its costs are paid both times. An agent's own multiplier is never
used. If the size is unknown, report the smallest effect that would beat the
best alternative. Ideas are ranked by expected gain for each minute of
in-game testing.
