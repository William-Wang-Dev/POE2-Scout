# Proven-power results v1 (2026-12-24, dev ascendancies only; PoB model values, not in-game proof)
Rules: power-protocol.md. Hidden ascendancies and patch 0.5.5 were NOT scored, because dev already failed.

| Test | Baseline AUC | With tool | Change | Needed | Verdict |
|---|---|---|---|---|---|
| A across builds, strict | 0.658 | 0.660 | +0.002 (95% low -0.013) | +0.03 | FAIL |
| A exported | 0.615 | 0.611 | -0.004 | +0.03 | FAIL |
| B inside builds, strict | 0.723 | 0.722 | -0.000 | +0.05 | FAIL |
| B exported | 0.710 | 0.710 | 0.000 | +0.05 | FAIL |

283 dev builds, 24,343 single-piece removals per mode. B excludes the main skill itself (decided before results were seen).
**Meaning.** Do not use mechanic recipes or link scores to rank ideas by power. Links still find related pieces (separate recall benchmark). Level and gear explain more.
**Traps found.** Exported condition toggles raise the median build's damage 1.6x but Eviscerate's 10.8x (21 builds). Main skill explains ~74% of exported log-DPS variance. Strict mode ignores toggled charges/buffs; exported mode assumes them always on. Neither proves a combo can be sustained.
**Next option.** Use tools/pobcalc to measure swaps directly instead of predicting power.
