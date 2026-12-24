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
