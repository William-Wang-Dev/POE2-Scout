# Search race results (2026-12-24; PoB model values, main-skill supports only, not in-game proof)
**Race 1, 40 dev builds, 1000 evaluations** (reach = at least 95% of expert damage; recovered = share of hidden expert supports found)
| Method | reach | recovered |
|---|---|---|
| random | 79.5% | 12.7% |
| popular | 82.5% | 30.1% |
| fixed node score | 95.0% | 23.2% |
| local (context score) | 99.5% | 22.8% |
| MCTS (plain UCT) | 81.5% | 10.0% |

fixed and local PASS vs random; MCTS FAILS. Lesson: model 1 exploited supports whose catch PoB ignores.
**Test D:** interaction |I| >= 0.03 in 0.83% of linked vs 0.26% of unlinked pairs (3.2x, 95% low 1.67) strict; 0.97% vs 0.28% exported. PASS, but strong interactions are rare either way.
**Loop 2, hidden ascendancies, run once, 40 builds, frozen penalty 0.1 and trust 0.03**
| Method | reach | recovered |
|---|---|---|
| random | 76.2% | 17.2% |
| popular | 65.0% | 27.4% |
| model 1 local | 100.0% | 27.3% |
| model 1 fixed | 95.0% | 28.5% |
| model 2 local | 97.5% | 34.8% |
| model 2 fixed | 90.0% | 35.5% |

Model 2 local minus model 1 local: +7.5 points (95% CI +3.5 to +11.5). PASS. Minus popular: +7.4 (CI +0.4 to +14.2).
Limits: rest of the build is given; no gear, tree or skill choice yet; hidden set is now used for this question. Settings: `python3 -m tools.search c ... --penalty 0.1 --trust 0.03`.
