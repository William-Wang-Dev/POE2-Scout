Every build idea below is **untested** in game. All damage figures come from Path of Building via `scout` (**calculator, not in-game**), shown as ranges across strict (no combat toggles) and active-combat setups on the level-100 Warbringer Shield Wall reference body `dbe9853aa05d` (baseline meta Warcry-shatter Shield Wall: **102.6k–356.7k** 1-segment `CombinedDPS`, **66.7k** EHP; realistic 2-button Warcry cycle effective DPS: **53.3k–254.8k**, likely **217.1k**, calculator, not in-game). Sampled ladder counts come from the capped PoB Redux snapshot (up to 16 characters per ascendancy per snapshot — not league-wide popularity): 25 of 26 sampled Warbringer Shield Wall builds run `Warcaller's Bellow` + Warcry shatter (`Infernal Cry` / `Fortifying Cry`).

---

## Play Style 1: Aggravated Bleed + Haemocrystals Hit-and-Run

Instead of standing still alternating Shield Wall and zero-cooldown Warcries every second, you turn Shield Wall into a **single massive Physical Bleed bomb**, let Warbringer's negative Armour Break (`Anvil's Weight` + `Imploding Impacts`) multiply the hit and therefore the post-mitigation Bleed, unconditionally **Aggravate** that Bleed (`Apron of Emiran`), and kite/block for 5–6 seconds while the boss drains — shattering walls with `Shield Charge` (linked with `Haemocrystals`) or `Guillotine` (granted by `Apron of Emiran`) and clearing packs with `Herald of Blood`.

**Novelty (capped ladder sample):** **0 / 26** sampled Warbringer Shield Wall builds use `Bleed III`, `Deep Cuts II`, `Open Wound II`, `Concoct II`, `Apron of Emiran`, `Haemocrystals`, or `Herald of Blood`.

### Cheapest test (do this first)
Socket **Bleed III + Deep Cuts II** into your existing Shield Wall, keep `Anvil's Weight` + `Imploding Impacts`, break a map boss's armour, shatter **one** Shield Wall, and stop attacking for 5 seconds.
- **Drop the idea if:** the boss's health bar barely ticks down during those 5 seconds (meaning negative Armour Break is not multiplying Shield Wall's Bleed in game the way PoB calculates), or equipping `Apron of Emiran` does not roughly double the drain rate on a stationary boss.

### Loop timeline (zero-flask sustain with `Open Wound II`, ~5.75s cycle)
- **`t = 0.00s → 0.70s` (Player):** Cast `Shield Wall` (`Bleed III + Deep Cuts II + Open Wound II + Heavy Swing + Heft`).
- **`t = 0.70s → 1.15s` (Player):** Shatter the wall with `Shield Charge` (`Haemocrystals` + `Bloodthirst`) — or `Guillotine` from `Apron of Emiran` for Cull. This triggers the wall explosion, breaks enemy armour below 0 (`Anvil's Weight` + `Imploding Impacts`), applies a **5.75s Aggravated Bleed**, and on every subsequent cycle pops **4 `Haemocrystals` fragments** (each dealing 8% of remaining Bleed damage in an AoE, 0.5s CD) off the existing Bleed.
- **`t = 1.15s → 5.75s` (Player):** Move, dodge, raise shield, or maintain Rage/Warcries while the **Aggravated Bleed ticks at 100% uptime**; repeat at `t = 5.75s`.
- **Optional Boss-Burst Swap (`Concoct II`):** Swap `Open Wound II` → `Concoct II` with an *"of the Ample"* Ultimate Life Flask (127 max charges → 38 charges spent per cast = **+114% more Bleed magnitude**). That gives **3 full burst cycles (~15s)** from a full flask before charges run low; on long add-less bosses, swap back to `Open Wound II`.

### Core pieces
- **Active skills:** `Shield Wall`, `Shield Charge` (or `Guillotine` granted by `Apron of Emiran`), `Herald of Blood` (clear explosions + Bleed scaling).
- **Ascendancy:** `Anvil's Weight` (`"Break Armour equal to 10% of Hit Damage dealt"`), `Imploding Impacts` (`"You can Break Enemy Armour to below 0"`, `"Fully Broken Armour you inflict increases all Damage Taken from Hits instead"`).
- **Unique:** `Apron of Emiran` (`"Bleeding you inflict is Aggravated"`, `"Grants Skill: Level (1-20) Guillotine"`). Keep a **high-Armour rare Tower Shield (1,500–2,000+ Armour)** — do not swap to low-armour unique shields.
- **Supports on `Shield Wall`:** `Bleed III`, `Deep Cuts II`, `Open Wound II` (infinite sustain) **or** `Concoct II` (15s boss burst), `Heavy Swing`, `Heft`.
- **Supports on `Shield Charge`:** `Haemocrystals`, `Bloodthirst` (Rage on hitting Bleeding enemies).
- **Tree direction:** Pick up `Bleeding Out` (`"Bleeding you inflict deals damage 10% faster"`, `"15% increased Bleeding Duration"`), `Barbed Head`, `Bloodletting`.

### Calculator range (calculator, not in-game)
Measured on `dbe9853aa05d` (swapping chest to `Apron of Emiran` and 5 Shield Wall supports; meta baseline is **102.6k–356.7k** `CombinedDPS`, **66.7k** EHP):
- **Zero-flask sustain (`Open Wound II`):** **226.8k–488.7k** `CombinedDPS` (adding 6 points for `Bleeding Out`: **240.2k–513.0k**); isolated **pure Aggravated Bleed DPS alone = 124.5k (strict) – 224.7k (Armour Broken + 30 Rage + Empowered)**, EHP drops **66.7k → 46.2k–46.5k** from losing the rare Armour chest (and you must patch Cold/Lightning resistances).
- **Flask-burst (`Concoct II` + 127-charge Ample Life Flask):** **359.1k–727.6k** `CombinedDPS`; isolated **pure Aggravated Bleed DPS alone = 256.9k (strict) – 463.5k (full toggles)**.

### Cycle & break-even (calculator, not in-game)
- **`Open Wound II` sustain (`verdict: WORTH_TESTING`):** Pure Bleed uptime **83.3% / 100% / 100%** (pessimistic / likely / optimistic), effective pure Bleed DPS **103.8k / 224.7k / 224.7k** (excluding the shatter Hit and `Haemocrystals`). Break-even Bleed uptime vs Meta 2-button Warcry cycle (likely **217.1k**, mobile boss **152.0k**): **96.6%** (stationary boss) / **67.7%** (mobile boss); never beats an idealized 100%-uptime stationary 356.7k meta dummy on pure Bleed alone.
- **`Concoct II` steady-state (`verdict: NEEDS_UPTIME`):** Bottleneck is **`flask_regen`**. At 1.25–1.75 charges/s passive regen (`Alchemist's Boon` + `Dread Banner` + tree) vs 38 charges/cast, steady-state uptime collapses to **16.4%–23.0%** (**42.3k–106.7k** DPS, below the **46.9%** likely break-even). Only clears break-even in steady state if you build ~3.25 charges/s (`Keelhaul` + `Alchemist's Boon` + flask nodes on a 75-charge flask → **73.9%** uptime, **342.4k** DPS) or use it strictly as a **15s boss-burst swap**.

### Biggest doubt
**Single Bleed vs. multi-segment shotgunning.** PoB's `CombinedDPS` calculates **one** wall segment Hit plus **one** Bleed. In game, meta Hit Shield Wall overlaps multiple exploding segments on a stationary boss (multiplying Hit damage by 3–5×), whereas **only your single strongest Bleed** ticks at once. On bosses that stand still and let you shotgun overlapping segments nonstop, meta Hit spam will out-DPS pure Bleed; this playstyle shines when boss movement, mechanics, or dodging cuts Hit uptime below ~50% while your Aggravated Bleed keeps ticking.

---

## Play Style 2: No-Warcry Totem Auto-Shatter Fortress

Instead of taking `Warcaller's Bellow` and spending ~40% of your combat time pressing Warcry buttons to pop walls, you **drop Warcries completely**, take Warbringer's Totem branch (**`Answered Call` + `Wooden Wall`**), plant **two staggered `Shockwave Totems`** once every 12 seconds, and then **1-button spam `Shield Wall` nonstop**. Your staggered Totems slam ~3.7 times/sec to auto-shatter every wall the moment it spawns, summon `Ancestral Spirits` for free, project **`Font of Anger`** (+15% of all damage gained as extra Fire damage) and **`Font of Blood`** (Life Leech), and soak **30% of all incoming Hit damage** via `Wooden Wall`.

**Novelty (capped ladder sample):** **25 / 26** sampled Warbringer Shield Wall builds take `Warcaller's Bellow`; only **2 / 26** take `Answered Call` + `Wooden Wall`, only **1 / 26** drops `Warcaller's Bellow`, **1 / 26** uses `Font of Anger`, and **0 / 26** pair it with `Fortress II`.

### Cheapest test (do this first)
Buy/socket an unlinked **Level 1 `Shockwave Totem`** (no ascendancy respec needed yet), drop it next to a map boss, cast `Shield Wall` on top of it, and compare the boss HP chunk against shattering the exact same `Shield Wall` with a Warcry or `Leap Slam`.
- **Drop the idea immediately if:** `Shockwave Totem` does not shatter `Shield Wall` at all, **or** the explosion deals a tiny fraction (~10%) of a Warcry/Slam shatter (meaning the Totem triggered Shield Wall's `-80%` non-self penalty within 0.5s instead of the `+100%–140%` "destroyed by your Skills" multiplier).

### Loop timeline (~11.2s cycle, 1-button Shield Wall spam)
- **`t = 0.00s → 0.60s` (Player):** Drop **2 `Shockwave Totems`** (`Urgent Totems II` cuts 0.60s placement to ~0.30s each; `Answered Call` raises your cap to 2 and triggers `Ancestral Spirits` on each placement; `Wooden Wall` activates 30% Hit damage redirection).
- **`t = 0.60s → 11.22s` (Player + Totems in parallel):**
  - **Totems (Ally, parallel):** 2 staggered `Shockwave Totems` slam at ~1.87/s each (**~3.73 slams/s**, one slam every **~0.27s**), continuously shattering your walls and projecting `Font of Anger` (+15% extra Fire) + `Font of Blood` (12% Phys Leech aura).
  - **Player:** Hold/spam **`Shield Wall`** (`1.70` walls/s = **1 wall every 0.59s**, ~18 walls per totem cycle). `Rage III` generates +5 Rage per melee hit directly on Shield Wall so you sustain 30 Rage with zero Warcries; `Atalui's Bloodletting` converts Mana cost to Life for up to +40% extra Physical damage.
- **`t = 11.22s`:** Replant 2 `Shockwave Totems` (`base_totem_duration = 12s`) and repeat.

### Core pieces
- **Active skills:** `Shield Wall`, `Shockwave Totem` (`Slam`), `Ancestral Spirits` (triggered automatically by `Answered Call`).
- **Ascendancy:** `Answered Call` (`"+1 to maximum number of Summoned Totems"`, `"Trigger Ancestral Spirits when you Summon a Totem"`), `Wooden Wall` (`"30% of Damage from Hits is taken from your nearest Totem's Life before you"`), `Anvil's Weight`, `Imploding Impacts`. **No `Warcaller's Bellow`.**
- **Supports on `Shield Wall` (max DPS):** `Rapid Attacks II`, `Heavy Swing`, `Heft`, `Atalui's Bloodletting`, `Rage III` (self-sustains Rage with no Warcries).
  - **Optional Cage Variant:** Swap `Rage III` → **`Fortress II`** (`+100%` wall length in a 360° circle around the boss and your Totems, `-30%` Hit damage per segment) if you get Rage from tree (`Bestial Rage`) and want guaranteed Totem Slam + multi-segment overlap.
- **Supports on `Shockwave Totem`:** `Urgent Totems II` (+100% placement speed), `Font of Anger` (+15% extra Fire aura), `Font of Blood` (Leech aura), `Hardy Totems II` (keeps `Wooden Wall` totems alive), `Astral Projection`.

### Calculator range (calculator, not in-game)
- **High-end Shield Wall body (`dbe9853aa05d`, no `conditionEmpowered` toggle, 2,014-Armour rare shield):**
  - `Rage III` setup (`1.70` walls/s): **205.9k** (strict) → **323.3k** (Armour Broken) → **487.5k** (Armour Broken + 30 Rage), **66.7k** EHP (before `Wooden Wall`'s 30% hit redirection and before `Font of Anger`'s +15% extra Fire aura).
  - `Fortress II` circle-cage setup (`1.61` walls/s): **136.4k** (strict) → **215.4k** (Armour Broken) → **324.6k** (Armour Broken + 30 Rage) per segment, with double wall length in a circle.
- **Budget actual `Answered Call` + `Wooden Wall` Warbringer body (`d7fd59cec11d`, 1,493-Armour shield, upgraded supports):** **20.9k** (strict) → **39.8k** (Armour Broken) → **51.8k** (Armour Broken + 30 Rage); `Shockwave Totem` slam speed measured at **1.87 slams/s** per totem (DPS unresolved by calculator).

### Cycle & break-even (calculator, not in-game)
- **`verdict: WORTH_TESTING`:** Wall-casting uptime is **74.0% / 94.7% / 96.5%** (vs. Meta 2-button Warcry shatter's **52.0% / 60.9% / 71.4%**), giving effective 1-segment DPS of **152.3k / 306.1k / 470.3k** (pessimistic / likely / optimistic).
- **Break-even uptime:** **67.3%** (likely, vs. 217.1k Meta 2-button Warcry cycle) / **33.2%** (optimistic, vs. 162.0k Armour-Broken Meta).
- **Bottleneck:** `setup time (plant_two_totems: 0.6s per cycle)`. Because two staggered totems slam every ~0.27s while you cast Shield Wall every ~0.59s, the totems never starve your wall casts — you spend **~95%** of combat time casting Shield Wall instead of **~61%**.

### Biggest doubt
**Totem proxy ownership on Shield Wall's two hidden multipliers.** In `src/Data/Skills/act_str.lua:17442-17443` and `skill_stat_descriptions.lua:32057-32090`, Shield Wall has `+100% more Damage if destroyed by your Skills` (`+140%` at 20% quality) **and** `-80% less Damage if destroyed within 0.5 seconds by something other than you`. `ShockwaveTotemQuakePlayer` (`act_str.lua:17657`) carries both `SkillType.Slam` and `SkillType.UsedByTotem` / `SkillType.UsedByProxy`. Neither PoB nor Scout simulates whether a Totem Slam counts as *"your Skills"* (giving +100%–140% more) or *"something other than you"* (giving -80% less within 0.5s — a ~90% damage loss). Secondary doubt: whether `Rage III` on Shield Wall triggers from exploded wall segment hits in game (if not, take `Bestial Rage` or keep a single utility `Infernal Cry + Raging Cry`).

---

## WORK LOG

### 1. Ideas dropped and why
1. **`The Empty Roar` + `Giant's Blood` ("No-Warcry Always-Empowered Shield Wall"):** Killed by `measure` on Giant's Blood Warbringer `f9bbb3eca782`. Replacing the rare stat-stick mace (`+Melee Skill levels` + `Gain % as Extra Phys`) with `The Empty Roar` cut strict Shield Wall DPS nearly in half (**105.1k → 56.8k**, **-46%**, and **80.5k** even with Armour Break), on top of `Giant's Blood` halving Strength life and locking out Warcries (`"Cannot use Warcries"`).
2. **`Chernobog's Pillar` + `Renly's Training` + `Turtle Charm` (75% Block = +75% Extra Fire):** Killed by `measure` on `0ce025d8c18a` (once swapped into the *active* `Weapon 2 Swap` slot). Strict DPS collapsed **100.2k → 50.7k (-49.4%)** and EHP dropped **51.1k → 38.7k (-24%)** because `Shield Wall` scales linearly off `5–7 Phys per 15 Shield Armour`, so dropping from a 2,036-Armour rare Tower Shield to Chernobog's ~518 Armour cuts base flat damage by ~70%, which `+75%` extra Fire mathematically cannot recover.
3. **`Svalinn` Cast-on-Block + Lucky Block Shield Wall:** Killed by `measure` on `0ce025d8c18a` (`Weapon 2 Swap`). Same base-Armour trap as Chernobog's Pillar: strict DPS collapsed **100.2k → 40.4k (-59.6%)** and EHP dropped **51.1k → 33.2k (-35%)**.
4. **`Nightfall` (`Glacial Fortress`) Twin-Wall Cold-Crit Teleport Shatter (`Soaring Midnight` / `Embrace The Fall` + `Frost Wall` / `Eventide Petals` + `Verglas`):** Killed by PoB skill data + cycle timing + `measure`. `Nightfall` actually holds decent Armour (~1,338–1,472 → **74.9k** strict vs 102.6k rare, only -27%) and `Embrace The Fall` has huge base scaling (`14–22` per 15 Armour, `3.12×` mult, 15% base crit). However:
   - `Frost Wall` (`act_int.lua:10015-10023`) has **0.8s cast time + 3.0s cooldown** (1 stored use), so the 4-button combo (`Shield Wall` + `Frost Wall` + `Soaring Midnight` + `Embrace The Fall`) takes ~3.2s per wall shatter — ~3× slower than normal Shield Wall.
   - `Eventide Petals` (`Midnight Zenith`, `other.lua:11283-11292`) only grants 2 Arctic Petals per boss crit and requires 10 to spawn Ice Crystals (5 crits per trigger), so it cannot reset `Soaring Midnight`'s 4s CD every cycle against a single boss.
   - `measure` could not recreate `Nightfall`'s granted `Embrace The Fall` on a Warbringer body anyway.
5. **Rage-Poison Shield Wall (`Tacati's Ire` + `Poison III` + `Deadly Poison II`):** Killed by `measure` on `dbe9853aa05d`. Strict **131.0k** → full toggles **339.2k** — lost to both meta hit Shield Wall (**356.7k**) and Aggravated Bleed (**488.7k–727.6k**).
6. **Impale-Battery Shield Wall + `Skittering Stone II` Minion Swarm:** Dropped after inspecting `CalcOffence.lua:5465-5466` (`output.ImpaleChance = 0` — PoE2 Impale is unimplemented in PoB) and `measure` on `d7fd59cec11d` (slotting `Impale` + `Skittering Stone II` dropped measured Shield Wall DPS 20.6k → 16.3k with zero calculator visibility into Impale extraction or Skittering Stone DPS).
7. **`Zerphi's Infamy` + `Blood Magic` Glory Shield Wall:** Dropped after reading `sup_str.lua:8977-8978`: requires **50 Glory** at **5% of Life spent as Glory** = **1,000 Life spent on Skills per cast**, which forces self-damaging Warcry/skill spam just to cast one wall.
8. **Pure Fire / Ignite Warcry Shield Wall (`Infernal Cry` + `Fire Attunement` + `Searing Flame III`):** Dropped for novelty — 23/26 sampled Warbringer Shield Wall builds already run `Infernal Cry`, 18/26 `Herald of Ash`, 10/26 `Fire Attunement`, and 9/26 `Searing Flame III`.

### 2. Moments a tool result changed my mind
1. **`skill_stat_descriptions.lua:32086-32090` corrected my reading of `shield_wall_damage_+%_final_when_slammed=100`:** From `get`'s raw stat name, I initially thought **Slams** gave +100% more damage than Warcries. Reading the display text revealed it is `"{0}% more Damage if destroyed by your Skills"` (all of Slams, Warcries, and Shield Charge qualify).
2. **`measure` on `0ce025d8c18a` caught the Weapon-Set-2 trap AND killed `Chernobog's Pillar`:** My first swap on `Weapon 2` returned identical before/after DPS (`100,235`), forcing me to inspect the XML, discover `weaponSet="2"`, re-run on `Weapon 2 Swap`, and watch Chernobog's Pillar crash by -49.4%.
3. **`measure` on `dbe9853aa05d` promoted Aggravated Bleed from a wild guess to Play Style #1:** I expected Bleed to lose badly to Hit Shield Wall; instead, just swapping 5 supports (`Bleed III + Deep Cuts II + Open Wound II + Heavy Swing + Heft`) jumped strict DPS from **102.6k → 163.1k** (**226.8k** with `Apron of Emiran`, **488.7k** with Armour Break + 30 Rage + Empowered, and **727.6k** with `Concoct II`).
4. **`cycle` downgraded `Concoct II` from primary link to burst swap:** After `measure` showed **727.6k** DPS with `Concoct II`, inspecting `dbe9853aa05d.xml`'s flask (127 charges → 38 consumed/cast) and `act_dex.lua` / `act_str.lua` (`Alchemist's Boon` 0.67/s, `Dread Banner` 0.50/s) and running `cycle` proved steady-state `Concoct II` uptime crashes to **23.0%** (`NEEDS_UPTIME`, bottleneck: `flask_regen`), making `Open Wound II` (**100%** uptime, `WORTH_TESTING`) the honest sustain recommendation.
5. **`get` on `Font of Anger` fixed a bad assumption:** I assumed `Font of Anger` gave Rage to replace `Raging Cry`. `get` showed it actually grants **+15% of all damage as extra Fire damage** — which pushed me to check Rage generation and discover **`Rage III`** on Shield Wall (**205.9k → 487.5k** with `1.70` walls/s and zero Warcries).

### 3. Moments a tool was confusing, wrong, or missing
- **Silent no-op on inactive Weapon Set swaps (`measure`):** On `0ce025d8c18a` (`weaponSet="2"`), swapping `slot: "Weapon 2"` replaced the inactive Redblade Banner slot instead of the active `Weapon 2 Swap` slot, returning identical before/after DPS with **zero warning**.
- **Unsupported swap kinds (`scout/power.py:276`):** `measure` rejects both `asc:*` (`Unsupported swap kind asc.`) and `keystone:*` (`Unsupported swap kind keystone.`). I could not directly test `Turtle Charm`, `Answered Call`, `Wooden Wall`, `Giant's Blood`, or `Crimson Assault` on a clean reference body — I had to hunt for pre-existing ladder builds that already allocated them.
- **Item-granted skills are not recreated (`measure`):** Swapping in `Nightfall` or `Apron of Emiran` produced `missing_grants: ["Soaring Midnight"]` / `["Guillotine"]` and failed with `skill unavailable or grant not recreated: Embrace The Fall`. Also, `measure` mid-rolled `(1-20)` on `Grants Skill: Level (1-20) ...` to **Level 11** instead of endgame Level 18–20.
- **`Shockwave Totem` DPS is `null` in `measure`:** Querying `"skill": "Shockwave Totem"` on `d7fd59cec11d` returned `dps: null`, `dps_source: "TotalDotDPS"`, and `speed: 1.867` because the actual Slam lives on hidden sub-skill `ShockwaveTotemQuakePlayer`.
- **PoE2 Impale silently unmodeled:** `CalcOffence.lua:5465-5466` hardcodes `output.ImpaleChance = 0`, yet `measure` with `support:sup_dex/Impale` reported `unparsed: []` and zero warning.
- **`fill` cannot optimize a swapped build (`scout/power.py:396-402`):** `fill` only locks UIDs already present in the unmodified build XML (`Cannot verify lock on enabled piece support:sup_str/Bleed III`), and has no `swaps` parameter — making it unusable for filling supports/passives around a new archetype.
- **Weapon-set vs. shared passive notables (`measure`):** Refunding `Vocal Empowerment`, `Roaring Cries`, `Urgent Call`, or `Burning Strikes` on `dbe9853aa05d` failed with `Can only refund allocated shared notables.` or `Refund would disconnect other passives.`, and no `scout` tool exposes which notables on a build are shared vs. weapon-set or leaf nodes.
- **`cycle` CLI rejects top-level `assumed`:** `scout/cycle.py:798` explicitly accepts `spec.get("assumed")`, but `python3 -m scout ask cycle` threw `Unexpected argument 'assumed'` unless nested inside `ranges.assumed`.
- **`pack` keyword-matching noise:** `pack` linked `Shield Wall` to `Skeletal Frost Mage Minion` ("icy shield") and `Darkness Enthroned` ("as though it was a Shield") as `"produces shield needed by seed"`.
- **`toggles` latency:** Each `scout ask toggles` call took ~5–6s (chaining 4 calls took 22s), likely cold-booting LuaJIT per invocation.

### 4. What I did by hand that code should do
- **Parsed reference XMLs with Python** to see equipped Weapon Set (`weaponSet="2"`), active shield Armour, Life Flask max charges (`Bubbling Ultimate Life Flask of the Ample` = 127 charges), and which passive notables were shared vs. WeaponSet1/WeaponSet2. A `build_info` / `inspect` tool (or summary output from `measure`) should surface active weapon set, flasks, and shared/leaf notables.
- **Read raw PoB Lua files** (`act_str.lua`, `act_int.lua`, `act_dex.lua`, `other.lua`, `sup_str.lua`, `Bases/shield.lua`, `skill_stat_descriptions.lua`, `CalcOffence.lua`) to get display text for internal stat names, base shield Armour, skill cooldowns/cast times, level-20 values for `#` placeholders (`Alchemist's Boon`, `Dread Banner`, `Midnight Zenith`, `Embrace The Fall`), and to discover PoE2 Impale is hardcoded to `0`. `get` should render resolved level-20 numbers and display text instead of `#` and internal stat keys.
- **Decomposed Hit DPS vs. Bleed DPS by running differential `measure` calls** (with and without `Bleed III`) because `measure` only returns scalar `CombinedDPS` rather than `{hit_dps, bleed_dps, ignite_dps, poison_dps, avg_hit}`.
- **Computed Meta 2-button baseline cycle manually** before feeding `best_alternative_dps` into `cycle` (since PoB's `CombinedDPS` for Shield Wall assumes 100% cast uptime with 0s spent shattering).

### 5. What I had to judge myself
- **Segment-overlap vs. single-Bleed tradeoff:** PoB models 1 segment Hit + 1 Bleed, so judging when Aggravated Bleed is genuinely strong (mobile/dangerous pinnacle bosses, hit-and-run play, `Haemocrystals` + `Herald of Blood` clear) vs. where stationary multi-segment Hit shotgunning still wins is a gameplay judgment call.
- **Novelty vs. strength balance:** Deciding what counts as a genuinely *different* play style (not just swapping one damage support on meta Warcry Shield Wall — e.g., dropping pure Fire Warcry Shield Wall despite good numbers, and dropping `Nightfall` / `Chernobog's Pillar` / `The Empty Roar` despite 0% usage because the numbers or cycle died).
- **Ambiguous in-game rule ownership:** Judging which rules cannot be resolved from static game text (`Shockwave Totem` `UsedByProxy` vs. Shield Wall's `-80%` non-self timer; `Rage III` triggering on wall-segment explosion hits; negative Armour Break multiplying post-mitigation Bleed in game) and turning each into the **cheapest 10-second disproval test** for the player.
- **EHP / resistance / burst trade-offs:** Judging that `Apron of Emiran`'s EHP drop (66.7k → 46.2k on a raw chest swap) is fixable by moving resistances onto other rare slots, whereas `Concoct II`'s 38-charge flask drain is **not** sustainable on long add-less bosses and must be framed honestly as a burst swap with `Open Wound II` as the default.