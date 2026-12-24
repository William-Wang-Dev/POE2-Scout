# Proven-power protocol v1 (frozen 2026-12-24, before any result from it)
Question: do the tool's mechanic links explain why strong builds are strong? All power numbers are Path of Building (PoB) model values, not in-game proof.

**Why v1 replaces the pilot.** The pilot compared exported DPS across skills. Main skill alone explains ~74% of log-DPS variance, and every Eviscerate build exports with frenzy charges switched on. The pilot's "charges / empower" pattern is therefore not evidence.

**Builds.** Ladder snapshot 2026-12-23; ascended; level >= 90; no flags or duplicates; builds sharing >= 3 equipped item Unique IDs count as one. Older patch 0.5.5 (forbidden-rites 2026-09-17) is used for transfer only.
**Measurement.** Every build is recalculated by one PoB version against the same pinnacle boss. `strict`: optional player and enemy condition toggles off. `exported`: toggles as exported. Main result = strict; exported = sensitivity check.
**Damage** = the best enabled damage skill, including damage over time and minions. Unresolved builds are reported as unknown, never as weak. **Survival** = lowest of the ranks for EHP, physical max hit and lowest elemental max hit. **Power** = min(damage rank, survival rank) within ascendancy. Proven strong = both ranks > 0.5.

**Test A, across builds.** Leave one class out. Features: at most 40 mechanic facts and producer->payoff pairs, each in >= 15 training builds and >= 3 classes. Baseline: investment (level, points, league type, gem levels, item level, quality, runes, corrupted count). Metric: pair ranking accuracy (AUC) within ascendancy, averaged over ascendancies, then classes.
Pass: recipes add >= 0.03 AUC over baseline, class-bootstrap 95% lower bound > 0, positive in >= 7 of 10 classes, and still positive without Eviscerate builds and on same-skill pairs.
**Test B, inside builds.** Remove one piece at a time and recalculate. Loss = the larger of the log drops in damage and in survival. Metric: within a build, does the tool's link score to the main skill rank pieces with larger loss higher? Compare with piece kind only (support, notable, unique, skill, ...), leave one class out.
Pass: AUC >= 0.60, >= 0.05 above kind-only, and positive in >= 9 of 10 classes.
**Splits.** Tune only on dev ascendancies (`sum(map(ord, name)) % 5 >= 2`). The others are run once, at the end, by the gatekeeper.
**Stop rule.** A failed test is reported as failed. Recipes that fail A and B are not used to rank suggestions.
