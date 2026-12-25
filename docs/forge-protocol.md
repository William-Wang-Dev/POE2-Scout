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
