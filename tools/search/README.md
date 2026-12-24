# Running the dev search race

Use the [frozen protocol](../../docs/search-protocol.md) and [PoB setup](../pobcalc/README.md). Provide a dev ID file and the matching populated Scout database with build metadata and entities. The runner checks each supplied ID against the dev split before opening any XML. Only those IDs contribute usage. Base JSONL can contain other IDs, which are skipped.

```sh
python3 -m tools.search c --builds "$POB_BUILDS" --ids "$IDS" --base "$BASE" --db "$DB" --out "$OUT"
python3 -m tools.search d --builds "$POB_BUILDS" --ids "$IDS" --base "$BASE" --db "$DB" --out "$OUT"
python3 -m tools.search report "$OUT"
```

Add `--runtime podman` to use the offline image. Defaults are seven concurrent builds, 40 builds for C and 60 for D. Use `--limit` to run a subset. C defaults to `--seeds 5 --budget 1000`. D always samples up to 60 matched pairs of pairs per build and mode. Use the same input files, PoB checkout, settings and a single writer when resuming. Each completed build or ineligible C candidate becomes one atomic JSON file. A failed worker or restoration check leaves the build pending. Use a fresh directory for a different experiment.

## Reading C

* C uses the existing within-ascendancy power ranks on resolved strict rows at level 90 or higher. Ties use build ID. PoB confirms socketed status and support count. The pool uses PoB's compatibility check on the bare chosen skill and requires a socketable gem. The full set is checked again after insertion. Attribute and Spirit deficits and the three survival floors use the standardized expert row.
* The search receives the socket count, pool, conflicts and a value callback. Only popular receives an ordering by other dev ascendancies' build counts. Usage comes from enabled groups in active XML skill sets. Fewer than five matching builds triggers the all-skill fallback. Popular tries single swaps from the starting set.
* Runs count distinct sets independently, including worthless probes. The worker can reuse a previous calculation across runs. Only full sets win. Fixed and local reserve a full recommendation at checkpoints using available scores. Greedy construction can consume the whole budget in large pools. Local tries first improvements in one- then two-swap neighborhoods, sampling up to a tenth of the budget per neighborhood (minimum 20) before moving on or restarting. MCTS widens at twice the square root of visits plus one and uses random completions. Fixed runs once.
* Each run stores its curve, evaluation counts and exhaustion flag. An exhausted run carries its best set forward. No legal recommendation gives zero recovery and zero ratio. Review `expert`, `runs[].curve[checkpoint].names` and `review` for possible ignored drawbacks. These text matches are warnings. They cannot establish which rules PoB implements.
* Each seed yields a ratio, a binary reach indicator and a tier-insensitive recovery fraction. The report averages those metrics within each build and then across builds. It bootstraps paired differences in reach against random and popular.

## Reading D

D shuffles supplied IDs with seed 0, excluding known unresolved baselines. It uses each mode's own untouched winner. Pairs use enabled piece occurrences, exclude the chosen source and match the unordered pair of full entity kinds. The same build ID seeds sampling in both modes. A missing or nonpositive log input excludes that match on both sides. The report counts omissions and uses pooled event frequencies, resampling whole builds. Positive events against zero controls give an infinite ratio. A 0/0 sample contributes zero conservatively to the bootstrap lower bound. If both observed rates are zero the ratio is undefined and the conditions fail.

Both tests use the 2.5th percentile of 10,000 build bootstrap draws with seed 20261224. Partial reports show the individual checks without declaring a full protocol verdict. All findings are PoB model measurements. In-game behavior is untested.

## Loop 3

Use the [frozen protocol](../../docs/loop3-protocol.md) and the [worker setup and limitations](../pobcalc/README.md). Provide a matching base file, ID file, XML directory and populated database as for C.

```sh
python3 -m tools.search e --split dev --builds "$POB_BUILDS" --ids "$IDS" --usage-ids "$IDS" --base "$BASE" --db "$DB" --out "$OUT" --penalty 0.1 --trust 0.03
python3 -m tools.search f --split dev --builds "$POB_BUILDS" --ids "$IDS" --usage-ids "$IDS" --base "$BASE" --db "$DB" --out "$OUT" --penalty 0.1 --trust 0.03
python3 -m tools.search report "$OUT"
python3 -m tools.search tune-e "$OUT"
```

The example weights illustrate the CLI. Select them separately on dev. E reranks all 16 settings from saved values offline. For F run each grid pair in a separate directory and use `python3 -m tools.search tune-f DIR1 DIR2 ...` to compare matching dev runs. F needs new probes because the weights can change the path. For cheaper tuning use `--methods model2` consistently across the grid. The highest notable recovery among settings reaching 70% wins. Ties use ascending penalty then trust. Use frozen settings and all methods for the one final run, with `--split final` and the appropriate ID files.

* Defaults are five seeds, seven workers, budget 1000 and both weights zero. `--methods` accepts comma-separated names. Use `--limit 4 --jobs 4` for a smoke run. E exhausts legal candidates regardless of budget. F charges distinct nonempty sets per method and seed, sharing only raw worker calculations. Each build has an atomic JSON file. Resume by repeating the command. Keep inputs, checkout and settings fixed and use one writer. Completed runs regenerate `pieces.jsonl` deterministically from the build files, including both tests when they share an output directory.
* Both use C's strict level-90+ power ordering, taking up to three per ascendancy and up to three per skill within each class before interventions. A build without an eligible problem is recorded as skipped. Other-ascendancy usage comes from active XML item sets by exact slot and active specs by node ID. By default the supplied build IDs provide usage. An explicit `--usage-ids` accepts a dev reference list. Counts include unresolved builds. The smoothed share is (count + 1) / (other builds + 1).
* Gains subtract the reference's utility as defined for D. `gain_dps` and `gain_survival` are natural log ratios, with survival the minimum of EHP and physical and elemental maximum hits. Their mean is `gain_u`. E stores absolute DPS and survival too. Each problem standardizes the tested slot only. Use its empty state as reference, or the lowest finite legal U if the weapon is required. An unusable target, missing standard item or undefined expert/reference prevents scoring. Only slots clearing 0.03 enter rankings. Single-item rows include standardized eligibility probes even on nonqualifying slots. A PoB-only generated unique uses a family/title UID if absent from Scout.
* E compares random, popular, model1 and model2. Ties use seeded shuffles of sorted candidates. F draws a fixed seed-0 permutation of one- to three-notable sets and takes the first connected 4–15 point refund after pruning dependent and newly dangling travel. It uses shortest currently available paths to the next notable. Each pick updates travel costs. Random keeps the best of sampled complete paths, stopping after 100 consecutive repeats or the budget. Popular fills by count per incremental point. Greedy takes positive marginal U per point. Local drops a notable and stranded travel, excludes that notable during greedy refill, and repeats on first improvement. Model2 uses local with additive adjustments per notable. Early exhaustion and unused points are allowed. All reported gains use raw U. F stores paths and raw gains per point for each distinct single-notable probe. Recovery ratios are uncapped. Nonpositive expert gains have undefined regained share and still use the literal reach threshold.
* Model2 reuses HARD (exclude) and TRADE (one binary penalty) from race.py. Added general trade phrases cover cannot gain/recover/regenerate/leech/block/evade/use/deal, no life/mana/energy shield regeneration, losing a numeric amount of life or mana or a percentage of a resource, losing all, taking a percentage of blocked hit damage, dealing no damage and having no elemental resistances. No name-based rules. These warnings can miss drawbacks and can match beneficial effects.
* Reports average seeds and slots within build and then average E by ascendancy, F by build. Paired bootstrap draws resample whole builds and recompute those averages. The lower bound is the 2.5th percentile of 10,000 draws as in C. Verdicts require the complete final cohort and methods, with budget 1000 for F. Classes under five eligible builds get descriptive rows only. These PoB predictions are untested in game.
