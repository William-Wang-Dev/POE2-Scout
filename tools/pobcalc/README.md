# Headless PoB measurements

These are Path of Building model outputs. In-game behavior is untested. The tool measures the IDs it receives. The caller owns eligibility, item-ID deduplication and the dev/test split in the [power protocol](../../docs/power-protocol.md). In particular, `all` includes the entire index.

Use Python 3.11+, Git and an existing PathOfBuilding-PoE2 checkout. Set `POB_DIR` to its root and `POB_LUAJIT` to the LuaJIT binary, or pass `--pob-dir` and `--luajit`. The native runner defaults to `luajit` on PATH. It looks for the luautf8 rock in the sibling `rocks/lib/lua/5.1` directory of the LuaJIT prefix. Set `LUA_CPATH` if installed elsewhere. The default `LUA_PATH` is `../runtime/lua/?.lua;../runtime/lua/?/init.lua;;` from the checkout's src directory.

Alternatively add `--runtime podman` with the local image `localhost/poe2-pob-headless:2` built from the adjacent Containerfile. It uses no network, a read-only container and read-only mounts of the checkout and script. Both runners receive XML and matching data over stdin. The native runner requires a trusted checkout and blocks Lua file opens for writing.

```sh
python3 -m tools.pobcalc base --builds "$POB_BUILDS" --ids ids.txt --mode strict --out strict.jsonl --jobs 4
python3 -m tools.pobcalc base --builds "$POB_BUILDS" --ids ids.txt --mode exported --out exported.jsonl
python3 -m tools.pobcalc ablate --builds "$POB_BUILDS" --ids ids.txt --mode strict --db scout.db --out ablate.jsonl
python3 -m unittest tests.test_pobcalc
```

Set `POB_BUILDS` to the 2026-12-23 builds directory for integration tests. IDs are whitespace separated, without .xml. For base, `--ids all` uses the adjacent index.json or sorted XML filenames if absent. For ablation, only the entity table is needed. An entity-only database can be created with `python3 -m tools.builddb data/entities.json . scout.db` **at a new path**. That command replaces its output.

Each worker starts a fresh process for one build, including all its ablations. The default `--timeout 120` is in seconds per build. Completed builds are flushed as they finish. Resume with identical input files, PoB revision, database and settings. Base skips an existing (id, mode). Ablation reloads the baseline and skips existing occurrences of each (id, mode, uid) in order. Multiple copies of a gem can share a UID. The chosen group comes first, then other enabled groups in PoB order, equipped slots and sorted node IDs. The row schema cannot identify the slot of duplicate copies. A partial final JSON fragment is discarded on resume. Errors count as completed rows. Remove the affected build's rows before retrying it. Use a single writer per output.

## Inputs

Checked against PoB commit `ca45d2aca3ea35499fd9ae3912897dc6c7b331f5`. Both modes operate on the loaded active spec, item set, skill set and config set. Both reset the whole **Enemy Stats** section of Modules/ConfigOptions.lua and `enemySizePreset`, `enemyRadius` to PoB defaults, set `enemyIsBoss=Pinnacle`, `enemyLevel=82`, and `resistancePenalty=-60`, then rebuild via ConfigTab and OnFrame. This regenerates the boss's damage, mitigation and penetration placeholders. Exported keeps the remaining config inputs, placeholders and custom modifiers. Custom modifiers may affect the boss.

Strict deliberately uses an allowlist. It keeps only these exported config inputs before the common settings are applied.

```
DisableEHPGainOnBlock EHPUnluckyWorstOf armourCalculationMode
ailmentMode cooldownMode physMode lifeRegenMode resourceGainMode
warcryMode repeatMode ruthlessSupportMode ChanceToIgnoreEnemyPhysicalDamageReductionMode
```

Strict clears every other config input, every placeholder and all custom modifier blocks. This includes skill options, temporary buffs, recent events, charges, stacks, minion conditions, enemy conditions, nearby counts, overrides and legacy keys. It restores current life and mana to 100%, current ES placeholder to 100% and distance placeholder to 20. It keeps enabled equipment, gems, reservations, innate effects, skill selections and automatically derived conditions. PoB may generate charges or buffs through these sources.

Base rows include `main_combined_dps`, PoB's player CombinedDPS for the configured main group after mode settings. This can be zero. The separate `dps` field uses Scout's sustained damage selection across groups. Exported mode still normalizes the encounter. Loading a historical passive tree leaves skill data and calculation rules at the checkout revision.

### Campaign

The checkout implements rewards as detached `isQuestReward` passives. Some exports already allocate them. Both modes apply the listed nodes only where the active tree marks them as quest rewards. They allocate missing rewards and normalize choices with PoB's SwitchVariantNode. Each successful row records the loaded `campaign.tree_version` and the applied `campaign.rewards` with node IDs and one-based option numbers. The 0_5 tree has no detached rewards, so the list is empty. The full 1_0 package supplies 100 Spirit and 15% each elemental resistance before modifiers. These are assumptions for comparison, independent of the player's choices.

| Nodes | Rewards |
| --- | --- |
| 14354, 46213, 55625 | Spirit skulls, 30 + 30 + 40 |
| 34570, 49123, 49308 | 10% each cold, fire and lightning resistance |
| 7855, 30762, 61559 | Fire, lightning and cold tattoos, 5% each |
| 9654, 17386, 48343 | Eye of Hinekora, Candlemass' Essence, Mysterious Vial |
| 22820, 52660, 61963, 64768 | Kabala Clan Relic, Venom Draught of Clarity, Kaom's Lesson, mana recovery from flasks |

Exported logbook boons remain as allocated. The runner adds no endgame boons.

## Reading the numbers

The runner builds fresh CALCULATOR environments, selecting each enabled group's weapon set through PoB. It compares all of the group's active effects and each selected summon’s minion attacks. It preserves the configured skill part and stat set, also checking separate **Damage over Time** stat sets. Unselected alternatives such as Cold-Infused Spark would assume extra resources. The winner supplies the defensive outputs too. Elemental max hit is the minimum of fire, cold and lightning. Non-finite values such as infinite chaos max hit serialize as null. Unresolved damage is null with an error.

* Normal skills use CombinedDPS once. For average-hit display or missing/zero CombinedDPS, use the positive components of TotalDPS and TotalDotDPS. Average-hit mode in CalcOffence puts a hit value into CombinedDPS and skips DoT. This fallback excludes the hit of a minion self-explosion with no sustained rate. PoB's hit rates can still overstate conditional, triggered or cooldown-limited damage. The fallback lacks CombinedDPS-specific cull and reservation adjustments.
* For `5d66ebc071ad`, main group 7 is Soul Extraction. Its raw CombinedDPS is zero in average mode, with 1,027,493.07 TotalDotDPS. Group 9 is Essence Drain with stat set 2 selected, giving 811,574.70 CombinedDPS in the original export. Soul Extraction wins the raw sustained comparison. The integration tests use an internal original-input switch for this diagnosis and Spark parity. Both CLI modes always normalize the encounter and campaign.
* Player and minion outputs compete independently. Minion DPS uses PoB's active skill count, which can be a manually configured count and can overstate non-stacking DoTs. No rotation, resource uptime, summon availability, projectile overlaps, simultaneous skill totals or additional totem counts are inferred. Multiple stat sets are alternatives. Unsustained or unsupported mechanics may be misranked even when a value resolves.
* Ablation intersects tools.builddb.pieces matches with enabled gems, equipped uniques and allocated Notable nodes. The kind is the full entity kind. Unmatched pieces, keystones and small passives are omitted. Each intervention disables one gem or uses PoB's empty slot or removeNodes calculation override. The allocated tree stays intact. The override also adjusts PoB's allocated notable count. Removing a grant suppresses its generated group. Recalculation does not resocket gems, reassign passives or repair invalid equipment.
* Ratios are after / before for the same gem, effect, part, stat set and minion skill. Removing the chosen source itself gives zero DPS. A missing or nonpositive denominator gives a null ratio and an error. Temporary edits are restored even after a Lua exception, and PoB's skill caches are wiped between calculations. If the untouched winner's measurements change at the end, every new ratio for the build is invalidated. This check cannot detect transient interactions that cancel out by the final measurement.

## Persistent measurements

Use `tools.pobcalc.worker.worker(runtime, xml, build_id, mode, entities, catalog)` as a context manager. It yields `(info, ask)` and remeasures the untouched build on normal exit. Publish results only after the context exits successfully. The timeout applies to each reply. Native and offline Podman use the same stream.

The first JSON line includes `worker=true`, the usual `xml`, `id`, `mode`, `by` fields and optionally a `catalog` of support skill IDs. Each reply is a line prefixed with `POBCALC `. The initial reply includes the base row, piece occurrences, chosen gem, enabled expert supports, and the compatible pool and families when requested. Each later line describes an independent edit.

* `{"supports":["SupportPiercePlayerThree"]}` replaces every support in the chosen group with the specified skill IDs at level 1 and quality 0. An empty list clears the supports. Check `accepted` for whether all inserted gems appear in the chosen skill's applied effects.
* `{"remove":[2,3]}` removes two occurrences. Use one-based indices into `info["pieces"]`. The worker temporarily clears equipment selections, disables gems, updates support colour counts and combines node overrides.
* `{"recheck":true}` measures the intact target. EOF ends the worker.

Rows include nonnegative unmet Str, Dex, Int and Spirit amounts from PoB. An intervention can return an error. Each new request starts from the original build.

### Gear and passive interventions

The worker loads `loop3.lua` on first use. These calls use the same fixed damage target and the same final intact-build check as support interventions.

* `{"uniques":true}` returns equipped titles, PoB families and a preliminary pool for each equipped unique slot. This excludes flasks, jewels and charms. PoB parses its own unique database with 0.5 affix range and its database quality normalization. Use Current for labelled versions/variants and PoB's selected defaults for other choices, including generated items. No imported rolls, corruption or socketed augments are copied to the replacement.
* `{"slot":"Belt","unique":"Headhunter"}` evaluates one replacement. Omit `unique` to empty the slot. Check `legal` and `reason` on the reply. Adding `"raw":true` returns the serialized item for a fresh XML comparison. PoB checks level, class, slot, both hands (including keystone exceptions) and main skill compatibility. The worker temporarily updates both slot selections alongside repItem so item lookups agree. The preliminary pool still needs these pair and skill checks. An empty required weapon can return an unusable skill.
* `{"tree":true}` returns the current spec's node graph keyed by decimal ID string, its allocations and class roots. `{"cut":[...],"add":[...]}` takes integer IDs. Both lists are relative to the intact tree, and re-adding a cut node costs one point. `{"hide":[...]}` stores a validated cut for later `{"add":[...]}` requests. An explicit cut overrides that default, including `"cut":[]`. The stored IDs never change the intact build or `recheck`.
* Only shared, ordinary travel and notable nodes are editable. Retain ascendancies, conditional or multiple-choice nodes, sockets, keystones, free allocations and weapon-specific allocations. Paths cannot use weapon-set points to connect shared nodes or a different set. PoB's existing radius grants can satisfy detached nodes without providing new path roots. New attribute choices always use Strength, including re-added travel. Unchanged choices stay as exported. The worker checks points against the refunded amount, without trying to fix an imported tree's original point total.

The snapshot test in `tests/test_pobcalc.py` compares the overrides against fresh processes loading independently edited XML for two belts, a cut, and a cut plus a new path with an attribute choice. It also checks a two-handed bow against an occupied off hand, invalid slots, connectivity, budget and restoration.

### Limits specific to E and F

These are **untested** model predictions. The strict configuration and damage limitations above still apply.

* PoB can leave unsupported or partially parsed modifier lines out of its calculations. Check `unparsed` on candidates and single notables. A parsed modifier can still require conditions that strict mode clears. Text catches are independent of parser coverage.
* CALCULATOR does not recreate MAIN's skill groups. The worker suppresses removed item, passive and default weapon grants, checks existing weapon-pair defaults and updates matching item grants. It does not create newly granted skill groups or reselect the winner. New auras, summons, reservations, granted skills and their supports can therefore be missing. Generated unique options, variable implicit skill levels and standard rolls can differ materially from the equipped item.
* PoB may toggle conditional equipment, charm or socket availability, or grant extra passives on a full UI rebuild. Overrides use the loaded spec and existing groups. They do not reconstruct every dependency, weapon-set reconciliation, radius, transformed passive, or item-triggered grant. The consistency tests cover particular cases only.
* Attribute and Spirit shortfalls remain diagnostic. The E/F protocol specifies slot/weapon legality and passive points. These experiments do not repair other equipment, reallocate attributes to meet requirements, resocket gems or enforce C's survival floors. No resource uptime or combat simulation is inferred.

## Scout tools

Set `POB_DIR` to the checkout, `SCOUT_BUILDS` to the directory of build XMLs and `POB_LUAJIT` to the native executable. For the offline image set `POB_RUNTIME=podman` in place of `POB_LUAJIT`. Use a matching Scout database for the build index and support usage prior. With `--no-ladder`, set `--characters DIR` or `SCOUT_CHARACTERS` to a separate directory of local XMLs for `inspect`, `measure`, `fill` and `plan`. The ladder index, usage and support prior stay disabled.

```sh
python3 -m scout ask builds '{"ascendancy":"Knight","skill":"Eviscerate","limit":3}'
python3 -m scout ask toggles '{"query":"Frenzy Charges"}'
python3 -m scout ask measure '{"build":"24dd25543c27","skill":"Eviscerate","toggles":["useFrenzyCharges","overrideFrenzyCharges=2"]}'
python3 -m scout ask measure '{"build":"24dd25543c27","swaps":[{"slot":"Eviscerate","remove":"Heft","add":"Rapid Attacks II"},{"slot":"Belt","add":"Headhunter"}]}'
python3 -m scout ask measure '{"build":"24dd25543c27","skill":"Cyclone","swaps":[{"remove":"Eviscerate","add":"Cyclone","supports":["Heft"]}]}'
python3 -m scout ask measure '{"build":"24dd25543c27","swaps":[{"add":"notable/Sturdy Ally"}]}'
python3 -m scout ask fill '{"build":"24dd25543c27","locked":["support:sup_str/Heft"],"what":"supports","budget":50}'
```

All figures are **calculator, not in-game**. Report ranges and keep ideas untested. The index contains exported estimates. Measure starts from strict settings every time, applies the swaps together and then adds conditions in caller order. Each delta includes interactions with earlier toggles. A bare count means one. The tool does not infer prerequisite conditions. Skill replacements inherit the previous level unless given `level`, and the previous supports unless given `supports`. New gems have zero quality. Use `skill` to select the damage target after edits. When it names a replacement, the old gem supplies the comparison. Missing grants and unresolved damage need manual review. Check unmet attributes and Spirit separately from structural legality. Passive edits report the extra shared points needed, assuming new attribute travel takes Strength. They do not establish that the character has those points available.

Fill uses a deterministic seed and counts evaluations. Support search refills unlocked enabled sockets on the strict winner, uses local search with penalty 0.1 and trust 0.03 and reads other dev ascendancies in the configured sample. Passive search refills one eligible 4–15 point branch using model2 with both weights zero. It can leave points unused. No edit is saved. Each MCP server retains one worker per measured build until shutdown, checking the intact baseline after each operation. Each CLI invocation runs a new server instance.

### Dream

```sh
python3 -m scout dream --no-ladder --characters CHARACTERS BUILD "Eviscerate" --weapon-set 1
python3 -m tools.dream_reference --characters CHARACTERS --workers 2
```

`dream` uses the same swap selection as `measure`. Its floor clears optional fight conditions on a level 82 Pinnacle target and keeps PoB's treatment of enabled equipment and skills, including average warcry effects. It tests a finite catalogue of PoB conditions with fixed inputs, including the measured Rage cap and PoB's default debuff values unless an explicit stack count is shown. Its solo and pair gains show DPS added over the floor. With up to seven damage-changing conditions it tests compatible subsets. For larger sets it tries maximal compatible groups and extends the four best results at each size. The best observed result is a condition ceiling. Use `plan` separately to price uptime.

Supplier quotes are leads from the game snapshot and can depend on an action, hit, other socket or weapon set. Scout checks the active set and also quotes configured active gems from other sets when found. Verify any required weapon swap. A null supplier means Scout found no matching character quote. A null `pob_reads` means parser status is unknown. A separate `usage_count` appears when ladder data is enabled. Usage does not enter the ranking.

Layers describe PoB's floor hit calculation. Ranges on the character give the spread across damage types or hands. Flat base includes the skill's damage effectiveness and gem level. Gain as extra compares total base before and after PoB's conversion and gain calculation. Increased and more show the modifiers PoB reports in the non-critical damage-type breakdown. Crit is PoB's chance-weighted crit multiplier. The enemy hit multiplier includes both mitigation and damage taken effects. A null layer marks a quantity the tool could not isolate. Repeats count additional PoB repeats. Hit rate reflects PoB's modeled hits and accuracy. These figures can overlap and should not be multiplied to reconstruct DPS.

The reference script measures the strict winner of each level 90+ character and ranks hit attacks and hit spells separately by PoB hit DPS. It records the 10th and 90th percentiles and the number of observations for each layer among the top quarter, using the upper endpoint of any hand or damage-type range. Dream marks a layer low when even its upper endpoint falls below the reference range. The bundled ranges exclude sword entries in the supplied development manifest. To rebuild with that manifest, pass its JSON filename to `--characters` and add `--exclude-swords`. A manifest lists XML files in a sibling directory with the same basename. The numeric result stores no character names or game text.

## Previous patch check

PoB `ca45d2ac` can load the Forbidden Rites tree. It is unsuitable for reproducing historical damage. All figures below are **calculator, not in-game**. In-game outcomes remain untested.

The first 40 IDs in the supplied 2026-09-17 list cover Oracle, Shaman and Amazon. All 40 succeeded in both strict and exported mode and reported `0_5` with zero detached campaign nodes. For each build, divide the exported result by the published `index.json` CombinedDPS. Include zero numerators. All 40 denominators were positive.

| Exported field | Median ratio | Within 0.90–1.10 inclusive |
| --- | ---: | ---: |
| `main_combined_dps` | 0.250 | 4/40 |
| `dps` | 1.134 | 2/40 |

The second row mixes 17 CombinedDPS, 19 TotalDPS plus TotalDotDPS and 4 TotalDPS results. Exported mode changes encounter settings, so the discrepancy cannot be attributed solely to patch drift.

For the catalog check, compare distinct enabled gem skill IDs (name fallback), unique names in XML and ordinary notable IDs allocated in the active spec. Use the September PoB revision [ce566eac](https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2/tree/ce566eac45ea8a86477f513c7ee65a1ebe60014e) as a historical approximation. The index does not establish the publisher's exact PoB revision. Run the same `tools/corpus.py` extraction with the tree path set to `0_5` and remove the extra indentation around the old EnemyExplode and ThornsPlayer definitions so the parser sees them. Compare the resulting text arrays directly to `data/entities.json`. Changes include wording and capitalization. Unique templates can differ from rolled equipment saved in XML.

| Set | Distinct | Unknown | Changed text |
| --- | ---: | ---: | ---: |
| Gems, first 40 | 356 | 0 | 218 |
| Uniques, first 40 | 59 | 6 | 23 |
| Notables, first 40 | 352 | 10 | 98 |
| Gems, all 357 | 745 | 1 | 459 |
| Uniques, all 357 | 199 | 7 | 91 |
| Notables, all 357 | 730 | 12 | 207 |

The bundled 0_5 tree retained the historical stats of all 730 sampled notables. The notable differences above concern Scout's 1_0 catalog. Skill definitions and calculation rules come from the running checkout.

For the 1_0 regression, run strict base before and after on the first ten unflagged, nonduplicate builds with an ascendancy in the [2026-12-23 public index](https://github.com/pobredux/corpus-public/blob/9101af8b/poe2/conquerors-of-wraeclast/2026-12-23/index.json). All ten loaded 1_0 with 16 rewards. Every existing field matched revision `89f8e6b`. After removing only the two new fields, both outputs had SHA-256 `d0618dff278971d0829bf8bbc677c46bf7349b651f0a21647c6ba6ea66201ad7` when serialized as a dictionary keyed by build ID with Python `json.dumps(rows_by_id, sort_keys=True, separators=(',', ':'))`.

## Standard rare comparisons

Use the Scout CLI with the local PoB runtime. The first call compares two identical normalized main hands. The second installs a different main hand and skill, clears the off hand, refunds Giant's Blood and asks PoB to fill five sockets.

```sh
python3 -m scout ask weapons '{"ascendancy":"Master at Arms"}'
python3 -m scout ask measure '{"build":"a5517fa4ffa3","skill":"Eviscerate","normalize":["Weapon 1"],"swaps":[{"slot":"Weapon 1","rare":{"type":"Two Hand Sword"}}]}'
python3 -m scout ask fill '{"build":"63d45313f56a","skill":"Sunder","what":"supports","swaps":[{"slot":"Weapon 1","rare":{"type":"Two Hand Mace"}},{"slot":"Weapon 2","clear":true},{"remove":"Giant\u0027s Blood"},{"remove":"Eviscerate","add":"Sunder","level":19,"supports":[],"weapon_set":1}]}'
python3 -m scout ask pack '{"seed":"Guillotine","ascendancy":"Knight","weapon":"Flail"}'
```

`rare.type` accepts a weapon type, a PoB base name or `current` for the standard base of the equipped type. Explicit names let you test other bases at the same item level. A type selects the highest native physical damage per second among visible non-unique attack bases requiring level 60–80, breaking ties by base name. Runeforged bases and ammunition-blocking crossbows are excluded from automatic selection. Staff means a martial quarterstaff. Wands, sceptres and caster staves lack this physical attack package.

**Item level 80, quality 20**, native implicits and no socketed augments. Required character levels are separate. No listed attack base in this snapshot requires level 80. The package uses the highest spawnable tier at item level 80 in each family, with PoB's midpoint rounding and tag weights from Data/ModItem.lua. The raw item and affix IDs are in `standard_weapons`.

| Affix | PoB ID suffix | Midpoint in the supplied snapshot |
| --- | --- | --- |
| Local increased physical | Percent7 | 162% |
| Local flat physical | Damage9 or DamageTwoHand9 | 33–55 one-hand and bow, 43–72 other two-hand |
| Local attack speed | Speed8 or Speed5 | 27% melee, 18% ranged |
| Local increased critical chance | Chance6 | 62% |
| All skill levels in category | Weapon4 | +3 one-hand and bow, +4 other two-hand. Melee for spear and other melee weapons, projectile for bows and crossbows, trap for traps |

`normalize` lists weapon slots to standardize before comparison. The same standards carry into the after state unless explicitly replaced. Use `Weapon 1` and `Weapon 2` for set 1, append ` Swap` for set 2 or ` Set 3` for Manifold Master. A skill swap can specify `weapon_set` to bind the new group. PoB checks the final hands, including keystone exceptions. Check `legal`, `unmet`, inactive-slot warnings and missing grants separately. Clearing a hand loses its stats. Keep that cost consistent. Support fill returns the entire swap list for replay with the same build and skill in measure. Passive fill reports its branch edits relative to the swapped scenario.

`weapons` counts primary active gem IDs with compatible weapon restrictions, including unrestricted gems. A compatible off hand is assumed where needed. It reports direct text matches, base requirements above starting attributes and distinct builds holding each type in any weapon set of the active item set. Counts overlap. Missing XMLs reduce coverage and absent ladder access gives null counts. These capped samples cannot establish popularity. Pack filtering uses snapshot restrictions with ordinary hand rules. Check unusual hand combinations directly in measure.

## Linking calculator evidence

A legal measure with resolved damage returns an `evidence_id`. Pass it as `measure_id` to cycle. Omit `payoff.dps_on` to inherit that result, or match the likely DPS. Standalone cycle estimates remain available without evidence. Use the linked IDs on a raw card as `"evidence":{"measure":"measure-…","cycle":"cycle-…"}`. Keep both JSON records in `out/`. The tools check content hashes, linkage, ascendancy, target seed, optional weapon, player pieces and support targets against the calculated scenario. Structural `ok` is separate from `measured`. Ally assignments cannot be verified. Local records assume a trusted workspace. Neither piece presence nor a cycle verdict proves an interaction. With `allow_unmeasured:true` (direct CLI `--allow-unmeasured`), unverified ideas are labelled UNMEASURED.

## Duelist comparison on the 2026-12-23 snapshot

Untested, **calculator, not in-game**. Each range runs from no supports to Heft alone, with a level 19, zero-quality replacement for Eviscerate. The two right columns keep the same attack across all four weapons. All cases use strict settings, set 1, empty off hand, standard rares and Giant's Blood refunded. Each had zero unmet attributes and Spirit. No other points changed.

| Base | Selected skill | Master at Arms DPS | Knight DPS | Master at Arms with Guillotine | Knight with Guillotine |
| --- | --- | ---: | ---: | ---: | ---: |
| Greatsword | Cyclone | 20,730–24,542 | 14,710–17,723 | 15,382–18,314 | 12,009–14,174 |
| Massive Greathammer | Sunder | 36,547–41,937 | 28,944–33,096 | 13,252–15,483 | 10,489–12,137 |
| Abyssal Flail | Guillotine | 4,987–5,880 | 5,558–6,509 | 4,987–5,880 | 5,558–6,509 |
| Grand Spear | Rapid Assault | 1,142–1,342 | 1,356–1,596 | 5,425–6,366 | 6,000–6,980 |

Master at Arms `a5517fa4ffa3` retains Sword Damage, Sword Speed and several two-handed branches. On Knight `63d45313f56a` the inspected allocations showed no explicit sword or two-handed bonuses after refunding Giant's Blood. Both still have their original gear and other skill groups. Guillotine has a 10-second cooldown. Sunder uses Wave, Rapid Assault uses Normal Strikes and Cyclone uses its ordinary variant. These are isolated PoB outputs. They omit rotation and multi-part timing. The sword beats the mace on the shared attack, so the Sunder result alone cannot establish a weapon advantage.

Reproduce with either ID, changing `rare.type` and both references to the new skill together. For the lower endpoint replace the support list with `[]`. Use `current` for the normalized sword.

```sh
python3 -m scout ask measure '{"build":"a5517fa4ffa3","skill":"Sunder","swaps":[{"slot":"Weapon 1","rare":{"type":"Two Hand Mace"}},{"slot":"Weapon 2","clear":true},{"remove":"Giant\u0027s Blood"},{"remove":"Eviscerate","add":"Sunder","level":19,"supports":["Heft"],"weapon_set":1}]}'
```

## Pricing an action inventory

Run `python3 -m scout plan examples/eviscerate-knight.json` or call `plan` with the same JSON over MCP. Set `SCOUT_BUILDS` to the directory containing the chosen build XML. Use the same `build`, `swaps` and `normalize` fields as `measure`. Each player skill is measured in its requested `weapon_set` and `stat_set`. A plan uses measured animation time and costs. An explicit `seconds` can add time. Actor-only actions need an explicit duration. Squire and other actor damage is unpriced.

- `fight_seconds` lists the boss fight lengths. `start_set` defaults to 1 and `swap_seconds` prices each transition. A named assumption such as `"$swap"` selects a value from a `{low,likely,high}` entry in `assumptions`.
- A stock has `name`, `start`, `cap` and optional `rate`, `decay` and `expires`. A gain refreshes the lifetime. The stock empties at expiry or begins decaying if `decay` is set. Omitted calculator pools inherit measured capacity and recovery. Conditions such as `leech:mana` use the live recovery state and stop at full mana.
- Each action carries `needs`, `spends`, `gains` and `quotes` keyed by stock or calculator toggle. Quote references are inline `{uid,quote}` pairs or names in the top-level `quotes` map. A requirement can be a quantity or `{min,max,through}`. Bind fixed `toggles` to requirements in `conditions`. Boss plans credit zero kills.
- To price ally-applied Parried, bind `parryActive` to a stock supplied solely by quoted non-player gains that apply or inflict Parried. The worker uses PoB's own Parry debuff when the player cannot supply it. Both `measure` and `plan` list toggles under `no_effect` when removing them leaves damage, speed and costs unchanged. Plans also list them per action in `no_effect_by_action`.
- Declare optional conditions once on the action. For example, `"states":[{"stock":"Rage","toggle":"multiplierRage","levels":"value"},{"stock":"Banner","toggle":"bannerPlanted","through":true}]`. The replay prices the stock level at the start of each hit or channel tick. Boolean states use `min` (default 1). Numeric states round down to multiples of `step` (default 1). With `through:true`, the damage bonus must also survive to the hit. States sharing a stock agree on `through`. The planner caches prices and caps the plan at 1,024 priced combinations. Stocks that advance on the same channel clock are priced together.
- List channel-scoped stocks in the action's `channel` field. Their rates accrue during consecutive ticks of that action. A different player action, swap, or idle gap resets them. Use a stock with `rate:1` for elapsed seconds, or give it quoted gains for a stack ramp.
- Use quoted `parts` for multiple hits in a single use. A state's `consume` spends that stock per credited hit. The planner uses calculator burst timing and per-hit scaling when exposed. For a live warcry's empowered hits, tie `conditionEmpowered` and `warcryMode=MAX` to the same stock. A warcry can supply that stock with a quoted gain of `{"calculator":"empowers"}`. Older fixed mixtures can use `partial` entries with `{parts,without,quote}`.
- `unread_claims` entries have `uid`, `quote`, an in-game `test`, and an `effect` with target `actions`. Effects can add `gains`, `keeps` listed stocks the action normally spends, or override `costs` behind a positive stock gate in `requires`. A retained stock keeps its original expiry. `partial` pays as much of the cost as the pool holds. `waive` pays zero. The result scores all claims absent and all claims present.

Each `dps_U_J` entry contains a fractional upper bound and the best feasible replay the search found for that inventory. The replay fills actor clocks independently, pays before gains, and includes swaps, cooldowns, expiry and caps. The likely diagnostics cover the longest fight and price each stock, cooldown and swap relaxation alone and in pairs. A positive pair extra is the gain above the sum of the individual gains. The ceiling ignores ordering and can be loose. Both figures are untested and **calculator, not in-game**. Support effects missing from the calculator stay unpriced.
