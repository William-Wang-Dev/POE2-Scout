Most Oracle Spark characters in the PoB Redux sample run the same self-cast template: **Forced Outcome + The Unseen Path + Entwined Realities + The Lesser Harm**, with **Eldritch Battery + Mind Over Matter**, **Pierce III**, and **Kalandra's Touch** (baseline reference body `88f5043c2366`: **59.2k strict / 101.0k combat DPS**, calculator, not in-game).

Below are **2 untested Oracle Spark playstyles** that drop **Entwined Realities** for Oracle ascendancy nodes almost nobody uses with Spark (**Converging Paths**: 0 Oracle builds in sample; **Unnamed Heartwood + Spell Totem + Spark**: 0 builds in sample). Both passed all `check` validations with zero errors, and both clear break-even in `cycle` even under pessimistic timing.

---

## Idea 1: Electrocute-Chain Temporal Visage Spark (Boss-Cloning Chain Burst)

Instead of piercing through a lone boss and wasting extra projectile hits, you make Spark build **Electrocution** (without losing **Shock**), rip a **5-second Temporal Visage** beside the boss with Oracle's **Moment of Vulnerability**, and wear **Snakepit** in your **Right Ring** slot so every Spark hitting the boss automatically **Chains +1** directly onto its Visage. At gem level 20–20/20, the Visage copies **98%–118%** of the damage it takes back onto the boss—turning single-target Spark into roughly double hits during the Visage window.

### Loop as a Timeline (Single-Target Boss)
- **0.0s – 4.7s (initial) / 9.7s–14.7s (later cycles with post-Electrocute threshold scaling):** Cast **Spark** (linked with **Electrocute**). Every hit crits via **Forced Outcome**, applies **Shock**, and fills the boss's Electrocution buildup until the **Primed for Electrocution** indicator appears (shown by Moment of Vulnerability).
- **+0.3s:** Tap **Moment of Vulnerability** while moving (0.65s base cast time, ~0.3s with cast speed; 1s cooldown; 10s per-enemy immunity). A **Temporal Visage** spawns right next to the boss for the boss's Electrocution duration (**5.0s base**).
- **Next 5.0s (Payoff Window):** Unload **Spark** into the boss. Every Spark that hits the boss **Chains +1** (via Right-Ring **Snakepit**) onto the adjacent Visage (and Sparks hitting the Visage chain onto the boss). If Spark finishes Electrocuting the boss right after, the boss is also immobilized next to its Visage for the full window.
- **Repeat** once the 10.0s per-enemy immunity expires and the boss is Primed again.

### Pieces
- **Ascendancy (8 pts):** `The Lesser Harm` -> `Forced Outcome` (4 pts), `Immobilisation Buildup` -> `Converging Paths` (grants **Moment of Vulnerability**, 2 pts; **0** Oracle builds in sample), `The Unseen Path` (2 pts). Drops `Entwined Realities`.
- **Main Skill (`skill:act_int/Spark`):** Replace `Pierce III` with **`Electrocute`** (`support:sup_dex/Electrocute`, **0** Oracle builds in sample; keeps Shock active, unlike `Eonyr's Thunder`). Keep `Esh's Radiance`, `Vilenta's Propulsion`, `Zenith II`, `Efficiency II`.
- **Ring (Right Slot):** **`Snakepit`** (`unique:ring/Snakepit`, **0** Oracle Spark builds in sample; *"Right ring slot: Projectiles from Spells Chain +1 times"*, *"Projectiles from Spells cannot Pierce"*). Replaces `Kalandra's Touch`.
- **Utility Skill:** **`Moment of Vulnerability`** (`skill:other/Moment of Vulnerability`, 20% quality pushes damage share from 98% -> **118%**).

### Calculator Range *(calculator, not in-game)*
Measured on Oracle Spark reference body `88f5043c2366` after fairly refunding both disconnected `Entwined Realities` notables (`Lightning Quick` + `Touch the Arcane`, leaving 2 points unspent):
- **Baseline self-cast Spark (`88f5043c2366`):** `59.2k` strict / `101.0k` combat (`conditionCritRecently` + `conditionEnemyShocked`). EHP: `9,665`.
- **Off-Visage setup DPS (Snakepit + Electrocute, no Visage):** `57.4k` strict (`-3.0%`) / `96.2k` combat (`-4.7%`). **Tradeoff:** EHP drops to `7,689` (`-20%`) from losing the mirrored Breach Ring's Mana and resistances.
- **Active Visage window (`dps_on`, 1.60x pessimistic overlap / 1.98x lvl 20 / 2.18x lvl 20/20):** `91.8k – 125.1k` strict / `154.0k – 209.8k` combat.
- **Cycle-averaged DPS (`cycle` verdict: `WORTH_TESTING`):**
  - Strict: **`63.4k – 91.3k`** (likely **`76.2k`**, `+28.7%` over baseline)
  - Combat: **`106.4k – 153.0k`** (likely **`127.7k`**, `+26.4%` over baseline)

### Break-Even *(calculator, not in-game)*
- **Break-even Visage uptime:** **`3.2% – 5.2%`** (strict) / **`4.2% – 8.2%`** (combat; `5.0%` likely).
- **Simulated Visage uptime:** **`17.5%`** (pessimistic: 20s cycle, 3.5s effective overlap) / **`33.3%`** (likely: 15s cycle, 5.0s Visage) / **`50.0%`** (optimistic cap: 10s immunity floor).
- **Bottleneck:** Priming + 10s per-enemy immunity wait. Even if Electrocute's 15s threshold ramp stretches your cycle to 20s and only 60% of chained Sparks land, it still clears break-even by more than 2x.

### Cheapest Test *(do this first)*
Socket **Electrocute** into **Spark**, put **Snakepit** in your **Right Ring** slot, and respec 2 ascendancy points into **Converging Paths**. Walk into a map boss fight, wait for the Primed-for-Electrocution indicator, tap **Moment of Vulnerability**, and keep casting Spark.
- **Drop the idea if:** (a) Spark projectiles visibly fail to Chain between the boss and its Temporal Visage, or (b) Spark pushes the boss past Primed into full Electrocution so fast that you miss the `Moment of Vulnerability` window more than half the time.

### Biggest Doubt
Two real in-game risks PoB cannot simulate: (1) Spark hits rapidly and could skip past the Primed window straight into Electrocution before you react with `Moment of Vulnerability`, and (2) Snakepit's *"Projectiles from Spells cannot Pierce"* + Chain +1 has to actually treat the Temporal Visage as a valid chain target right next to the boss (and not hurt pack clear too badly—though you can swap Snakepit to the Left Ring for Fork if pack clear feels worse).

---

## Idea 2: Infusion-Fed Power-Charged Spark Spell Totems (Zero-Spirit Totem Swarm)

The few Oracle `Spell Totem` builds in the sample (3 builds, all using **Bonestorm**) take **Ancestral Bond**, paying **75 Spirit per totem** (225–300+ Spirit) and losing `Spell Totem`'s Power Charge damage multiplier. Instead, you socket **Spark** into **Spell Totem** without Ancestral Bond: your Spark Totems constantly **Shock** the boss (100% crit via **Forced Outcome**), you strip that Shock with zero-cooldown **Snap** (dropping 1–2 Lightning Infusion Remnants), you eat the Infusion with self-cast **Arc** (+100% more damage and immediate re-Shock), and **`Infusion of Power`** converts every consumed Infusion into a **Power Charge**. Every 3 Power Charges raises a **+60% more damage Spark Spell Totem** (`20% more` per Power Charge) with **0 Spirit reserved**, backed by Oracle's **Unnamed Heartwood** (+1 max totems = 3 totems at gem lvl 20 or 4 at lvl 23+, plus **6 seconds of casting after hitting 0 Life**).

*(Note on PoE2's one-copy-per-skill-gem rule: because `Spark` is socketed inside `Spell Totem`, `Arc`—not a second `Spark` gem—acts as your fast self-cast Infusion consumer on the same Lightning/Crit tree.)*

### Loop as a Timeline (Single-Target Boss)
- **0.0s – 1.0s (Opener):** Drop **Orb of Storms** (backup ranged Lightning Infusion) or cast **Arc** to Shock the boss.
- **Every ~0.65s – 1.50s (x3 to build 3 Power Charges):**
  1. Cast **Snap** (~0.26s cast, 0s cooldown, linked with **Abundant Remnants II** + **Harmonic Remnants II** + `Remnant Attraction` = ~1.55 Lightning Infusion Remnants/cast at +110% pickup range) to consume Shock and spawn Lightning Infusion Remnants.
  2. Step within pickup range and cast **Arc** (~0.38s cast, consumes Lightning Infusion for **+100% more damage**, re-Shocks with +50% Shock Effect, and triggers **`Infusion of Power`** -> **+1 Power Charge**; optional `Lust for Power`/`Thirst for Power` accelerates this).
- **Every ~3.0s – 4.8s (+0.35s summon):** Spend 3 Power Charges to summon a **20%-quality `Spell Totem` (Spark)** (`8.0s` base + `4.0s` from 20% quality = **12.0s duration**, **+60% more damage**, **0 Spirit reserved**).
- **Steady State:** Summoning 1 totem every `<= 4.0s` keeps all **3 Spark Spell Totems** active simultaneously (`4` at gem lvl 23+), each firing 100%-crit Sparks at `0.75x` player cast speed with `+60% more` damage (`1.20x` per totem -> **`3.60x`** across 3 totems), while `Unnamed Heartwood` stops boss AoEs from deleting totems before they get 6 extra seconds of casts.

### Pieces
- **Ascendancy (8 pts):** `The Lesser Harm` -> `Forced Outcome` (4 pts; confirmed in `8597aa38e795.xml` to give Spell Totem `CritChance=100`), `Totem Cast and Attack Speed` -> `Unnamed Heartwood` (2 pts; **0** Oracle Spark builds in sample), `The Unseen Path` (2 pts). Drops `Entwined Realities`.
- **Main Totem Link:** **`Spell Totem`** (`skill:act_str/Spell Totem`, 20% quality mandatory for 12s base duration; **0** Spark builds in sample) + **`Spark`** (`skill:act_int/Spark`) + 4 totem-legal supports: `Pierce III`, `Esh's Radiance`, `Vilenta's Propulsion`, **`Rapid Casting II`** (beats `Zenith II` in strict PoB and has no >90% Mana requirement; none of the 4 exclude `UsedByProxy`).
- **Infusion -> Charge Engine:**
  - **`Snap`** (`skill:act_int/Snap`, 20% qual) + **`Abundant Remnants II`** + **`Harmonic Remnants II`** (plus `Orb of Storms` as ranged backup).
  - **`Arc`** (`skill:act_int/Arc`, e.g., `Rapid Casting II` + `Lightning Mastery` + `Efficiency II`) — consumes Lightning Infusions and re-Shocks.
  - **`Infusion of Power`** (`notable/Infusion of Power`, **0** Oracle builds in sample: *"Gain a Power Charge when you consume an Elemental Infusion"*).
  - **`Valako's Tempest`** (`notable/Valako's Tempest`: +10% extra Lightning damage while you have a Totem; optionally `Tasalio's Torrent` for +10% Cold).

### Calculator Range *(calculator, not in-game)*
Because `measure` cannot swap a skill inside a meta gem (`Spell Totem`), per-totem DPS is derived from a measured **4-support Spark** on `88f5043c2366` (fairly refunding `Entwined Realities`'s 2 notables, removing the 5th support slot, adding `Infusion of Power` + `Valako's Tempest`, and replacing `Zenith II` with `Rapid Casting II`) scaled by `Spell Totem`'s exact game constants (`0.75x` cast speed × `1.60x` for 3 Power Charges = **`1.20x` per totem**):
- **Measured 4-support Spark proxy:** `62.1k` strict / `107.8k` combat (`conditionCritRecently` + `conditionEnemyShocked` + `conditionHaveTotem`; EHP `9,703`; 8 net passive points).
- **Measured self-cast `Arc` filler (3 supports, before its +100% infused multiplier):** `85.6k` strict / `154.6k` combat.
- **Active 3-totem barrage (`dps_on`, 2.16x pessimistic [~2 totems with Shock-dip] / 3.40x likely / 3.80x optimistic):** `134.2k – 236.1k` strict / `232.8k – 409.6k` combat.
- **Cycle-averaged DPS (`cycle` verdict: `WORTH_TESTING`, conservative `setup_dps` of `38k` strict / `65k` combat during lulls):**
  - Strict: **`97.5k – 236.1k`** (likely **`211.3k`**, `+257%` over `59.2k` baseline)
  - Combat: **`168.8k – 409.6k`** (likely **`366.5k`**, `+263%` over `101.0k` baseline)

### Break-Even *(calculator, not in-game)*
- **Break-even barrage uptime:** **`10.7% – 22.0%`** (strict) / **`10.4% – 21.5%`** (combat; `11.9%` likely).
- **Simulated barrage uptime:** **`61.9%`** (pessimistic: 1.5s per Snap+pickup+Arc cycle -> 4.85s per totem refresh) / **`100%`** (likely: 0.95s per charge -> 3.20s refresh <= 4.0s needed for 3 overlapping 12s totems).
- **Bottleneck:** Pessimistic case is bottlenecked by Remnant pickup speed (`ally:totem_refresh`); at `<= 1.2s` per Power Charge you cap 3-totem uptime at 100%.

### Cheapest Test *(do this first)*
Allocate **Unnamed Heartwood** and **Infusion of Power**, put **Spark** inside a **20%-quality Spell Totem** (keep your existing gear, no Ancestral Bond), and socket **Snap** (`Abundant Remnants II` + `Harmonic Remnants II`) and **Arc**. Fight a mobile map boss and time how fast you reach 3 active Spark Totems.
- **Drop the idea if:** (a) walking near the boss to collect `Snap`'s Remnants feels terrible or keeps getting you hit so you stall at 1 totem, or (b) `Spell Totem` drains your Mana per totem cast too fast even with `Unnamed Heartwood`'s 50% Cost Efficiency (making `Eb+MoM` untenable without switching to a Life/ES base).

### Biggest Doubt
**Remnant pickup friction and Shock flicker on mobile bosses:** unlike `Orb of Storms` and `Frost Bomb`, `Snap` does **not** have infinite Remnant pickup range, so even at +110% pickup radius (`Harmonic Remnants II` + `Remnant Attraction`) you must play at mid-range. Also, `Snap` removes Shock for ~0.25s until `Arc` or a totem re-applies it, and `measure` could not directly verify `Spell Totem`'s exact mana cost behavior when casting Spark in PoB.

---

# WORK LOG

## 1. Ideas Dropped and Why
1. **`Abyssal Apparition` + `Infusion of Power` + Cold-Infused Spark:** Dropped immediately on ownership check (`sql` showed `Abyssal Apparition` comes from `asc:Lich/Steward of Kulemak`, unavailable to Oracle).
2. **`Forced Outcome` ("Inevitable Critical Hits") + `Controlled Destruction`:** Dropped after checking PoB's `src/Modules/CalcOffence.lua:4160` (`if ... skillModList:Flag(cfg, "InevitableCriticalHits") and output.CritChance > 0 then`)—`Controlled Destruction` sets crit to 0 / prevents crits, so `Forced Outcome` cannot override it.
3. **`Cold Inhibitor` + `Infusion Inhibitor` Non-Consuming Spark:** Killed by both rules and math. First, `measure` returned `legal: False` when putting both on Spark (same support family) and `+0.0%` DPS (no PoB toggle for "holding a Cold Infusion"). Second, `src/Data/Skills/act_int.lua:20495-20656` shows lvl 20 Cold-Infused Spark jumps from 11–216 Lightning / 9 proj / 0.7s cast to **13–245 Lightning + 207–310 Cold / 16 proj / 0.5s cast / 11% base crit** (~3.4x base damage). Blocking Cold Infusion consumption for +15% more damage is a trap.
4. **`Call of the Brotherhood` Freeze-Priming `Moment of Vulnerability` Spark:** Killed by `measure` on `88f5043c2366`. Replacing `Kalandra's Touch` with `Call of the Brotherhood` crushed strict Spark DPS by **`-44.0%`** (`59.2k -> 33.1k`), and pairing it with `Snakepit` + `Rapid Casting II` was still **`-36.6%`** (`37.5k`, EHP `6,634`). Plus `Misc.lua` shows Freeze base duration is `4s` vs Electrocute's `5s`.
5. **`Original Sin` + `Withering Disintegration` Chaos Spark:** Killed by `measure` + ramp math. On `88f5043c2366`, `Original Sin` alone dropped DPS **`-24.6%`** (`59.2k -> 44.6k`). On Oracle `Withering Disintegration` body `9a6a3170f793` with 10 Withered stacks toggled, Spark only hit **`29.3k` DPS** (`17.2k` strict without Wither). Meanwhile `Withering Presence` (`act_int.lua`) only applies 1 Wither every `1.42s` for `6.0s` (~4 stacks steady-state), nowhere near 10 stacks, while costing Shock and an ultra-rare ring.
6. **`Fateful Vision` (`Align Fate`) Spark:** Killed by `Data/Skills/other.lua:430-550` + `cycle`. Base delay at lvl 20 is `9.15s` (`7.32s` with 1 valid spell, `5.63s` at 30% CDR) and `AlignFatePlayer` has `base_deal_no_damage` with only `+30% more` on one matching cast. Running `cycle` against dropping `Entwined Realities` returned **`DEAD`** (`96.8k – 97.4k` vs `101.0k` baseline; break-even `18.4%` vs max uptime `5.9%`). Even if the Visage dealt 100% full Spark damage, likely gain was only `+0.67%` (`101.7k` vs `101.0k`) for 2 ascendancy points and Spirit reservation.
7. **`Earthbound` Staff Triggered Spark:** Dropped because `Trigger Spark Skill on killing a Shocked Enemy` does zero work on single-target bosses without adds.
8. **`Choir of the Storm` + `Forced Outcome` Spark:** Dropped for low novelty—`usage` showed 2 Oracle Lightning Bolt builds (`ed0972315d6b`, `c4166313d15c`) already pair Spark with `Choir of the Storm`.
9. **`Combat Frenzy` + `Resonance` Power Charge engine for Spell Totems:** Dropped after checking `act_dex.lua` (`skill_combat_frenzy_x_ms_cooldown = 6100` ms at lvl 20 -> 18.3s for 3 charges, far too slow to sustain 12s totems).
10. **`Splinter Totem II` + `Unnamed Heartwood`:** Dropped on reading `Splinter Totem II` text (*"preventing having more than one active Totem"*), which wastes `Unnamed Heartwood`'s `+1 to maximum number of Summoned Totems`.
11. **Dual self-cast Cold-Infused `Spark` + `Spell Totem` (`Spark`):** Dropped after catching PoE2's one-copy-per-skill-gem restriction—you cannot equip two `Spark` gems, so I pivoted the self-cast Infusion consumer to **`Arc`** (which also removed the need for `Elemental Equilibrium`!).

## 2. Moments a Tool Result Changed My Mind
- **`measure` on `A1a` (`Snakepit` + `Electrocute`) vs `A2a` (`Call of the Brotherhood`):** I initially favored Cold/Freeze priming for `Moment of Vulnerability` because Freeze is safer defensively. Seeing `Call of the Brotherhood` lose `-44.0%` DPS while `Snakepit` + `Electrocute` actually **gained `+0.5%`** before Visage (`59.5k` vs `59.2k`)—plus discovering `ElectrocuteDuration = 5000ms` vs `FreezeDuration = 4s` in `Misc.lua` and confirming `Electrocute` has zero damage penalty and keeps Shock—completely flipped Idea 1 from Freeze to Electrocute.
- **Auditing `88f5043c2366`'s `Entwined Realities` nodes:** Checking connected components revealed `Entwined Realities` was only buying **2** disconnected notables (`Lightning Quick` and `Touch the Arcane`). That let me measure the true ascendancy-swap cost (`-3.0%` strict / `-4.7%` combat) instead of guessing.
- **`measure` on `B_proxy_alt` (`Rapid Casting II` replacing `Zenith II`):** In strict mode, `Zenith II` gave `0%` damage because PoB doesn't assume `>90% Mana`, whereas `Rapid Casting II` pushed the **4-support** Spark proxy to `62.1k` strict / `107.8k` combat—beating the baseline **5-support** Spark (`59.2k` strict / `101.0k` combat) while removing a fragile Mana condition.
- **`act_int.lua` inspection of `SnapPlayer` & `act_str.lua` inspection of `Spell Totem` quality:** Discovering `Snap` has **no cooldown** and 20% quality on `Spell Totem` adds **`+4.0s` base duration (`8s -> 12s`)** turned Idea 2 from a tight charge-starved loop (`Orb of Storms` + `Frost Bomb`) into a smooth 100%-uptime loop.
- **`cycle` on `Align Fate`:** Confirmed numerically (`DEAD` verdict, `5.9%` max uptime vs `18.4%` break-even) that `Align Fate` cannot even repay the 2 notables lost from `Entwined Realities`.

## 3. Moments a Tool Was Confusing, Wrong, or Missing
- **`get '{"name":"Spark"}'` and `usage '{"name":"Spark"}'` fail with ambiguity:** Spark exists under 4 UIDs (`skill:act_int/Spark`, `#2`, `sup_int/Spark`, `#2`), requiring UID disambiguation right at the start.
- **Misleading entity text scaling in `entities.json`:** `skill:act_int/Spark` displays `"500 seconds to Cast Time"` (actually `500 ms` for Cold-Infused Spark) and `Moment of Vulnerability` displays `"10000 second delay before enemy can be affected again"` (actually `10000 ms` = `10s`). Scout's exporter omits millisecond-to-second formatting from `stat_descriptions`.
- **`measure` cannot swap Ascendancy nodes, Keystones, or skills inside Meta gems (`scout/power.py:216-267`):**
  - Swapping `Bonestorm -> Spark` inside `Spell Totem` on `8597aa38e795` failed with `"Replace a socketed primary skill gem, not a grant."` because `Spell Totem` is index 0 (`self.groups[i][0]["id"] != src["id"]`).
  - Adding a new `Spell Totem` with `Spark` inside `supports` is also blocked (`if not support["kind"].startswith("support:")`).
  - Swapping `asc:Oracle/*` or `keystone/*` raises `Unsupported swap kind`.
  - No way to switch a skill's `statSetIndex` (e.g., Spark Base vs Cold-Infused Spark) in `measure`.
- **`toggles` cold-starts PoB on every CLI invocation:** Each `python3 -m scout ask toggles ...` booted LuaJIT from scratch (~5–6s each), and PoB has no toggle for "currently holding a Cold/Elemental Infusion" (`toggles '{"query":"infusion"}'` only returned `infusedChannellingInfusion` and `conditionInfusionConsumedRecently`).
- **`fill` cannot lock a newly added support:** Calling `fill` with `locked: ["support:sup_dex/Electrocute"]` on `88f5043c2366` errored with `"Cannot verify lock on enabled piece"` because `Electrocute` isn't on the baseline XML—meaning you can't optimize remaining supports around a newly introduced core support.
- **`cycle` range-sorting trap (`scout/cycle.py:102-125`):** `steps[i].seconds` sorts triples with `higher_is_better=False` (shorter = better), while `payoff.seconds` sorts with `higher_is_better=True` (longer = better). Passing `[3.5, 5.0, 5.0]` to both `steps[2].seconds` and `payoff.seconds` caused the optimistic scenario to pair a `3.5s` step duration with a `5.0s` payoff duration (`8.5s` total period -> `58.8%` uptime, violating the 10s immunity!). Had to catch and fix this by keeping the Visage step scalar `5.0s`.
- **PoB itself omits Oracle's active ascendancy payoffs:** Neither `time_rip_damage_share_%` (`Moment of Vulnerability`) nor `spellflux_*` (`Align Fate`) is wired into PoB's `Calc*` modules—both only appear in stat descriptions.

## 4. What I Did by Hand That Code Should Do
- **Meta-gem skill swaps in `measure`:** I had to proxy `Spell Totem` (`Spark`) by measuring a 4-support self-cast `Spark` on `88f5043c2366` and manually multiplying by `Spell Totem`'s `0.75x` cast speed, `1.60x` Power Charge multiplier, and totem count (`3x`). `measure` should support swapping/adding a skill inside Meta gems (`Spell Totem`, `Cast on Critical`, etc.).
- **Ascendancy/Keystone swap pricing:** Because `measure` rejects `asc:*` and `keystone` swaps, I wrote a quick Python graph-component check on `88f5043c2366.xml` + `tree.lua` to find which disconnected nodes `Entwined Realities` funded (`Lightning Quick`, `Touch the Arcane`) and refunded them by hand. Code should know ascendancy prerequisites and allow ascendancy/keystone swaps in `measure`.
- **Inspecting PoB Lua files for base mechanics (`act_int.lua`, `act_str.lua`, `other.lua`, `Misc.lua`, `CalcOffence.lua`):** Gem quality bonuses (`Spell Totem` +4s duration, `Moment of Vulnerability` +20% damage share), secondary `statSets` (Cold-Infused Spark), base cooldowns (`Snap` = 0s, `Combat Frenzy` = 6.1s), and ailment durations (`Electrocute` = 5s vs `Freeze` = 4s) were missing from `get` / `entities.json` and had to be grepped from PoB's Lua data.
- **Checking PoE2's one-copy-per-skill-gem limit:** Neither `check` nor `measure` enforces whether a build tries to run two separate copies of the same active skill gem (e.g., self-cast `Spark` + `Spell Totem` `Spark`).

## 5. What I Had to Judge Myself
- **True gameplay feel & boss-fight friction:** Whether a player can react cleanly to the `Primed for Electrocution` indicator before rapid Spark hits push straight into Electrocution (Idea 1), and whether mid-range Remnant pickup from `Snap` feels playable on mobile pinnacle bosses (Idea 2).
- **Unmodeled in-game interactions:** Whether `Snakepit` Chain +1 treats a Temporal Visage as a valid chain target and what realistic overlap fraction (`60%–100%`) holds on moving bosses; whether `Spell Totem`'s mana cost under `Unnamed Heartwood` (50% Cost Efficiency) stays sustainable on an `EB+MoM` body vs needing a Life/ES respec.
- **Post-Electrocute threshold scaling in `cycle`:** Turning `Misc.lua`'s `ElectrocuteThresholdModifier = 500` over `15s` into realistic cycle-length ranges (`10s` optimistic / `15s` likely / `20s` pessimistic) rather than naively assuming 100% back-to-back 10s cycles.
- **Novelty vs strength tradeoff:** Rejecting `Choir of the Storm` (already played on Oracle) and `Original Sin` / `Align Fate` (underplayed, but mathematically worse than baseline) to keep only two ideas that are both genuinely distinct from standard Oracle Spark and worth a player's time to test.