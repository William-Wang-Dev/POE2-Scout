# Loop 3 protocol (frozen 2026-12-25, before any result): uniques and passives, all classes
PoB model values, strict mode, not in-game proof. Build choice as in Test C (proven_strong first, then power) but balanced: up to 3 builds per ascendancy, at most 3 per main skill per class. Dev ascendancies for tuning, hidden ascendancies once at the end.
Goal value U = 0.5 ln dps + 0.5 min(ln ehp, ln phys_hit, ln ele_hit), relative to the build with the hidden pieces removed.

## Test E: which unique belongs in this slot?
For each build, take each equipped unique (not flasks, charms, jewels) whose removal lowers U by >= 0.03. Empty the slot. Candidates: every unique in the game data that can legally go in that slot for this build (level, class, weapon type the main skill needs, two-hand/off-hand rules). All candidates and the expert's unique use the same standard rolls. Do not tell the method the hidden name. If the emptied slot is the weapon the skill needs, U is measured relative to the worst legal candidate.
Rankings compared: random; popular (use in the same slot, OTHER ascendancies); model 1 (U gain alone); model 2 (U gain - penalty * catch + trust * ln usage share, usage from OTHER ascendancies).
Metric: expert unique in top 5 (hit@5) and mean reciprocal rank, averaged per build, then ascendancy.

## Test F: where should freed passive points go?
For each build remove up to 3 notables plus the travel nodes only they need, keeping the tree connected; choose the removable set with a fixed seed among sets freeing 4 to 15 points. The method gets the remaining tree and the number of free points; it must return a connected legal set within them. No ascendancy points.
Methods, 1000 evaluations: random legal paths; popular (notable use in OTHER ascendancies per point); value per point greedy (gain of a notable with its travel nodes / points, recomputed after each pick); local (that, then drop-and-refill moves); model 2 local (same with catch and trust terms).
Metric: share of the removed U regained; share reaching >= 95% of the expert's U gain; share of removed notables found again.

## Tuning and pass
Penalty in {0, 0.05, 0.1, 0.2} and trust in {0, 0.01, 0.03, 0.1}, tuned per test on dev only (E by hit@5, F by notables found among settings with >= 70% reach).
E passes if model 2 hit@5 beats random AND popular by >= 5 points on hidden ascendancies, build-bootstrap 95% lower bound > 0 for both. F passes if a method reaches >= 95% in >= 70% of builds and beats random by >= 10 points, lower bound > 0. Report per class; do not claim per-class success from fewer than 5 builds.
Frozen after dev tuning (before hidden run): E penalty 0, trust 0.01; F penalty 0.0, trust 0.0.
