# What agents did by hand that code could do

Source: the four work logs in `logs/`. Names are short for those files.
Ranked by how many of the four agents hit it, then by the damage it did to their conclusions.
The logs record almost no working time. The only timing is in gap 13. "Cost" below is therefore mostly error or blocked work.
These are gaps as reported in the logs. The scout code is not in this repository, so nobody has checked here whether some are already fixed.

## Ranked gaps

| # | Agents | Done by hand | Cost | What code should do | Seen |
|---|---|---|---|---|---|
| 1 | 4/4 | Split damage into parts: opening hit, finisher, bleed or other ticking damage, alternate skill form | Wrong conclusion at first: the finisher's bonuses showed zero because another part was measured. Needed edited build files and paired `measure` calls | `measure` returns hit, each damage over time, average hit and duration separately, and accepts a skill part (stat set) | Knight §3 rows 3-5, §4, §5; Warbringer §4; Lich §6.3; Oracle §3 (`statSetIndex`) |
| 2 | 4/4 | Built a fair ordinary baseline: better supports, real button time, refunded nodes | Changed verdicts. A stronger baseline killed ideas that had looked good. Oracle's filler skill beat its baseline and was not used as the comparison | One call that finds the best ordinary version on the same body, with the same toggles and its own cycle, and uses it as `best_alternative_dps` | Lich §3.11, §6.5; Warbringer §4; Knight §5; Oracle §4 and Idea 2 range |
| 3 | 4/4 | Looked up real values in PoB data: `#` values, cast time, cooldown, quality, level limits, legacy status | Much file reading. Units were wrong by 1000x, a stat name was misread, and a legacy gem looked usable | `get` shows level-20 values, quality, cast time, cooldown, correct units, display text and a legacy flag. Hide legacy gems by default | Warbringer §2.1, §4; Oracle §3, §4; Lich §5, §6.2, §6.7; Knight §4 |
| 4 | 4/4 | Combined overlapping windows, missed triggers and refreshes, then worked around `cycle` input rules | A sorting rule produced an impossible 58.8% uptime. Missed refreshes changed a verdict. Movement or payoff time was labelled setup | `cycle` supports overlapping and joint conditions, miss rates, one shared duration for a step and its payoff, minimum repeat times, clear input errors and correct bottleneck labels | Oracle §3; Knight §4, §5; Lich §3.13, §5, §6.9; Warbringer §3 |
| 5 | 4/4 | Chose supports and passives because `fill` did not suit the new idea | Blocked, or gave poor results: wrong target skill, lower defence, unmet Intelligence, could not lock a new support | `fill` accepts `skill`, `swaps` and locks on newly added pieces, and enforces defence and requirements | Lich §5, §6.1; Knight §4; Warbringer §3; Oracle §3 |
| 6 | 4/4 | Worked around swaps `measure` cannot do: ascendancy, keystone, skill inside a meta gem, item-granted skill, ally's own gear | Largest unchecked claim in the logs (+263%) came from multiplying a stand-in skill by hand | Support these swaps. Until then, return "cannot measure" and list what is missing | Oracle §3, §4; Warbringer §3; Knight §4 (Squire); Lich §2 (Byrnabas) |
| 7 | 3/4 | Found out why a number did not move: wrong weapon set, unparsed text, unmodelled mechanic | A shield swap looked neutral but was really -49%. Useful boots looked worthless. No warning for the wrong weapon slot or for Impale | Warn on every zero change and give the reason: inactive slot, condition off, unparsed, not modelled, or real zero | Warbringer §3 (weapon slot, Impale); Lich §3.4, §3.6; Knight §4 (wrong weapon set) |
| 8 | 3/4 | Compared resistances, health, Spirit and attributes, and priced the pieces removed | One lost helper effect moved break-even from 41% to 80%. Two reference builds were 59 and 72 Spirit short, the second while marked legal | One `usable` result covering attributes, Spirit, resistances and health lost, plus the cost of each removed piece | Lich §3.7, §3.12, §6.4, §6.8; Knight §3, §4; Warbringer Play Style 1 |
| 9 | 3/4 | Hunted for the right uid behind a shared name | Small delay at the start of work | Return the choices with kind and one line of text, and prefer the player's version | Lich §5; Knight §4; Oracle §3 |
| 10 | 2/4 | Decided which toggle belongs to which piece, and whether the piece really creates it | Toggle gains stayed after the piece was removed. A near-match toggle did nothing | Map each piece to its toggles, mark them "assumed", and test automatically with the piece removed | Knight §3 (Shattering Parry); Lich §5, §6.6 |
| 11 | 2/4 | Read build files with custom scripts: active weapon set, flasks, shared notables, connected nodes | Custom parsing in both cases | A `build_info` tool that shows these, including which nodes can be refunded | Warbringer §4; Oracle §4 |
| 12 | 2/4 | Worked out how unusual a combination is from counts of single pieces | Single counts do not show pairs, and build lists differ from usage counts | Count the whole core for one skill and ascendancy, with the sample size and missing data | Lich §6.10; Knight §1, §4 |
| 13 | 2/4 | Waited for each `toggles` call | About 5-6s per call, 22s for four | Keep the calculator running, or cache the toggle list | Warbringer §3; Oracle §3 |
| 14 | 1/4 | Caught the limit of one copy per skill gem | A planned loop had to be redesigned | `check` and `measure` reject duplicate active gems, including inside meta gems | Oracle §1.11, §4 |
| 15 | 1/4 | Filtered false links caused by shared words | Noise in the pack | Match the mechanic, not the word ("icy shield" is not a shield) | Warbringer §3 |

## If only three are built

Build 1, 2 and 7. They decide whether an agent measures the right thing, compares it fairly and understands a zero.
Gap 6 is next, because it removes the reason to calculate damage by hand.

## Stays with the agent

The loop idea, unclear wording, realistic timings, whether a drawback is acceptable, whether it is fun and different, and the one observation that kills it. (seen: Lich §7, Knight §6, Warbringer §5, Oracle §5, v1-spec)
