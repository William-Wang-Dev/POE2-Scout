ww, I’d test **the parry build first**. It needs less equipment, and you can tell in a few fights whether it suits you.

I found four Perforate users among 848 sampled characters, including zero among 31 Knights. Neither combination below appeared in that sample. That's evidence they're unusual, although the sample is too small to establish league-wide popularity.

Both ideas are **untested**, and both passed Scout’s rule checks.

[Open the two build cards with game-text evidence](./Knight-Perforate.html) · [Download the calculation log](./Knight-calculations.json)

## 1. Parry, then drill through their armour

**Play like a duelist.** Catch an incoming attack, weaken the enemy with your counter, then punish it with the entire Perforate combination.

### Cheapest test

Use an existing sword that grants Parry. Find a durable rare with a predictable melee attack.

1. Parry its attack.
2. Immediately hold Perforate.
3. Watch whether the Parried debuff survives your opening stabs and lasts into the drill.
4. Repeat ten times.

**Drop this idea if the first stab consistently removes Parried**, or if you regularly miss the drill before the debuff expires.

### Pieces

| Owner | Skill | Supports |
|---|---|---|
| You | Perforate | Heft, Brutality II, Heavy Swing, Concentrated Area, Close Combat II |
| You | Sword Parry | Shattering Parry, Armour Demolisher II |
| Squire | Intimidate | None required |

Take **Esteemed Mentor** to unlock the Squire. Give it an inexpensive melee weapon.

Shattering Parry breaks armour when you successfully parry. Armour Demolisher II strengthens that break. Your Squire independently intimidates nearby enemies.

The interesting part is that Perforate doesn't explicitly consume Parried. Engage and Bloodied Blade do. Avoid those skills during your damage window.

### How to play

| Time | Action |
|---|---|
| 0–0.9s | Catch the incoming attack with Parry. |
| 0.9–1.7s | First Perforate stab. |
| 1.7–2.5s | Second stab. |
| 2.5–3.3s | Drill forward and inflict bleeding. |
| Afterwards | Keep attacking until another predictable attack comes. |

The Squire uses Intimidate alongside you. Its empowerment belongs to the Squire. You benefit from the enemy debuff.

Don't stand around waiting for another counter. Parrying also builds Heavy Stun on you.

### How strong could it be?

**Calculator, not in-game.** Single-greatsword Knight, level 20 Perforate.

| Situation | Estimated sustained DPS |
|---|---:|
| Ordinary Perforate, depending on enemy debuffs | 31,300–40,600 |
| Parry rotation, depending on waiting time | **37,800–42,700** |
| Parry rotation on the original dual-greatsword reference | 66,100–74,900 |

The dual-greatsword version requires Giant’s Blood and substantially more Strength. Start with one sword.

**Break-even:** On the single-sword reference, you can afford approximately **0.26 seconds of extra waiting** per counter against an already weakened enemy. At 0.7 seconds of waiting, ordinary attacking wins.

The calculator also suggests that roughly nine successful counters out of ten are needed if failed counters cost the same amount of time.

**Biggest doubt:** The actual Parried duration remaining after your counter animation. The model assumes a two-second window beginning when the counter connects. A shorter usable window can erase the advantage.

---

## 2. Give your Squire a mace and make it aggravate your bleeding

**Play like a two-person boss hunter.** You concentrate on applying strong bleeding. Your Squire breaks armour and pins the enemy, potentially making your existing bleeding considerably more dangerous.

### Cheapest test

If you already have Esteemed Mentor, give your Squire a spare physical-damage mace.

1. Socket Armour Breaker and Pin II on the Squire.
2. Confirm that it actually pins a durable enemy.
3. Add Rusted Spikes.
4. Apply bleeding with one Perforate drill, then stop attacking.
5. Watch the enemy's life drain when the Squire pins it. Repeat without Rusted Spikes.

Use stationary enemies so movement doesn't confuse the result. Compare the drain **between** the Squire's hits.

**Drop this idea if repeated Pins after your drill never accelerate the bleeding**, or if the Squire cannot pin meaningful enemies reliably.

### Pieces

| Owner | Skill | Supports |
|---|---|---|
| You | Perforate | Heft, Brutality II, Heavy Swing, Concentrated Area, Close Combat II |
| Squire | Armour Breaker | Pin II, Rusted Spikes, Armour Demolisher II |
| Squire | Intimidate | Shares the Squire's available sockets |

The Squire uses a mace. You keep your sword.

The key wording on Rusted Spikes is:

> When Supported Skills Pin a target, they also Aggravate Bleeding on that target.

It doesn't explicitly require the person who caused the Pin to have inflicted the bleeding. That's the interaction worth testing.

### How to play

| Time | You | Squire |
|---|---|---|
| 0–1.6s | Start the Perforate sequence. | Start breaking armour. |
| 1.6–2.4s | Drill and apply bleeding. | Continue attacking with the mace. |
| 2.4–4s | Stay close and start another sequence. | Ideally finish breaking armour and Pin the bleeding target. |
| 4–8s | Keep attacking or dodge dangerous attacks. | Refresh Intimidate and continue building Pin. |

The Squire acts independently. These timings are targets, not commands you can guarantee.

Pin II prevents the supported mace attack from stunning. That is an acceptable trade here if the Pin interaction works.

### How strong could it be?

**Calculator, not in-game.** Same single-greatsword reference as the first idea.

| Situation | Estimated sustained DPS |
|---|---:|
| Ordinary Perforate with armour broken and Intimidate | 37,300–40,600 |
| Squire rotation across pessimistic to optimistic timings | **37,200–47,200** |
| Strong bleeding window with favourable enemy conditions | 50,900–55,600 |

The middle rotation estimate is approximately 42,600 DPS. It assumes the Squire can break armour in two landed attacks, maintain Intimidate around 80% of the time and produce two seconds of useful aggravated bleeding every eight seconds.

**Break-even:** Under those assumptions, aggravated bleeding needs to be active approximately **12% of the fight**, or about one useful second every eight seconds.

If the Squire cannot fully break armour, that requirement rises to approximately **46%**. I would abandon the setup at that point unless the bleeding test is exceptionally good.

**Biggest doubt:** Whether Rusted Spikes can aggravate somebody else's bleeding, followed closely by whether the Squire's AI can Pin at the right moment. Armour Breaker also knocks enemies back, which can make you miss.

This is the more experimental idea. It has the more interesting payoff if it works.

---

## What I would spend first

| Priority | Test | Investment |
|---|---|---|
| 1 | Parry followed immediately by Perforate | Existing sword |
| 2 | Shattering Parry and Armour Demolisher II | Two support gems |
| 3 | Squire with Armour Breaker and Pin II | Spare mace and gems |
| 4 | Rusted Spikes aggravation test | One additional support |
| 5 | Optimise equipment and passive points | Only after passing the tests |

You don't need the complete five-support Perforate setup for the mechanical tests. Start with the gems you already own.

# WORK LOG

## 1. Evidence and measurement method

I used the supplied local Scout database, its Path of Building calculator and its cycle simulator. No web access. I left the tool's code and original build files unchanged.

The sample contained:

| Piece | All 848 characters | 31 Knights |
|---|---:|---:|
| Perforate | 4 | 0 |
| Shattering Parry | 5 | 1 |
| Armour Breaker | 14 | 0 |
| Rusted Spikes | 0 | 0 |
| Intimidate | 69 | 12 |

These are capped snapshot counts. Squire equipment can also be missing from the source data.

I screened five Knight references with Perforate swaps. I selected the level 98 Knight `291b6398f9f2` for deeper testing because it had a suitable physical sword setup, Parry, Esteemed Mentor and no unmet requirements in the relevant measurements.

I made separate temporary calculator inputs to select Perforate's Drill damage component. I also made a single-sword comparison with Giant's Blood removed.

The final single-sword reference had approximately 47,300 calculated effective health, 3,967 life and a 6,913 physical maximum hit before Intimidate. Both final player setups reported zero unmet Strength, Dexterity, Intelligence and Spirit.

The calculator does not establish that the Squire can afford its own equipment or maintain its rotation.

## 2. Ideas I dropped

| Idea | Why I dropped it |
|---|---|
| Bloodied Blade into Blood Stance and Perforate | Bloodied Blade consumes Parried when using that route. It competes with the parry damage window. Blood Nova overlap was also unverified. |
| Sand Scour before every drill | Skipping the opening attacks looked attractive. Accounting for Sand Scour's animation and the lost stab damage made it weaker on the single-sword reference. |
| Gladiator's Prowess for both stances | Requires dual swords and a dependable Frenzy supply for automatic entry. Too many conditions without a measured payoff. |
| Sandblast extended through Perforate's Sand Disks | The interaction is plausible, but it requires Glory, repeated Sand Stance access and reliable disk creation. I couldn't demonstrate that the extension justified the setup. |
| Greentusk charge generation through Engage | The wording around counting as consuming Parried needs an in-game test. Perforate itself doesn't require Frenzy Charges, so this added complexity without a demonstrated advantage. |
| Squire applying Parry through equipment | Explicitly prohibited by the Squire's skill restrictions. |
| Bloodhound's Mark with Compound Fracture | Mechanically plausible, but three of the four sampled Perforate characters already used those pieces. Poor fit for the novelty request. |
| Crescendo II double drill | Even granting two complete drills, the lost support socket outweighed the benefit in both tested replacements. |
| Rending Apex directly on Perforate | Provides armour break but sacrifices a damaging support. Putting armour break on Parry or the Squire preserves that socket. |
| Deep Cuts II | Stronger bleeding failed to compensate for the hit damage lost in the tested combinations. |
| Open Wound II | Performed poorly in the calculator and showed little of its expected conditional benefit. Insufficient evidence to recommend it. |
| Slicing Stance passive route | Interesting measured benefit, but the route needed five extra passive points. I couldn't establish a fair, paid-for improvement. |
| Aggravation passive | Requires an existing bleed older than four seconds. The calculator also flagged its important modifier as unparsed. |
| Apron of Emiran | Automatic aggravated bleeding worked in the model, but the reference lost substantial effective health and elemental resistance. |
| The Smiling Knight | The helmet swap left attribute deficits, and the critical-hit aggravation modifier was unparsed. |
| Squire using Lockdown instead of Intimidate | The original middle estimate barely broke even. Retaining Intimidate and using a stronger Armour Breaker gem produced a better balance. |
| Squire using Empire's Grasp | Reversed knockback is interesting, but adding a specific unique before establishing the Pin interaction makes the initial test unnecessarily expensive. |
| Banner-centred burst | Large conditional gains appeared, but Glory generation, placement and actual banner coverage weren't demonstrated. I excluded those gains from the final comparison. |

I also excluded nodes belonging to Master at Arms and spear-based final-strike equipment. They aren't appropriate foundations for this Knight sword build.

## 3. Tool results that changed my mind

All damage figures in this section are **calculator, not in-game**.

| Finding | How it changed the decision |
|---|---|
| No sampled Perforate Knights | I moved from looking for an existing build to adapting compatible Knight references. |
| The first reference had a 72 Spirit deficit | I discarded its apparently legal result. Another reference also lacked Strength. |
| Ready Stance and aggravated bleeding toggles initially gave zero improvement | I investigated which part of Perforate was being calculated. |
| The ordinary gem swap selected Strikes | I switched to separate Drill inputs. The previous results weren't measuring the main mechanic. |
| Aggravated bleeding became substantial on the Drill component | Bleeding became a serious candidate instead of a secondary bonus. |
| Moving and aggravated bleeding did not stack | I restricted the Squire recommendation to stationary targets where aggravation adds value. |
| Parry gave zero benefit on some references and a meaningful gain on others | I selected a reference with an actual usable sword Parry. |
| Full armour break produced a much larger gain than partial break | I added Armour Demolisher II and made full armour break an explicit test condition. |
| Removing Shattering Parry while leaving the enemy-state toggle active preserved the calculated benefit | I treated toggles as conditional ceilings, never proof that the build creates the condition. |
| Two Crescendo variants produced 56,000–57,700 sustained DPS against a roughly 61,900 control | I dropped the double-drill idea despite its attractive uptime. |
| The parry-to-Sand-Scour rotation appeared profitable under favourable assumptions | I initially shortlisted it. |
| Direct Parry into the full combination beat the Sand Scour version | I changed the first recommendation to the simpler direct combination. |
| The original body used two greatswords and Giant's Blood | I rebuilt the comparison around one sword to remove the expensive equipment assumption. |
| The single-sword parry advantage became much smaller | I tightened the allowable waiting time and added a counter-success threshold. |
| The first Squire model barely broke even after armour rebuilding time | I changed the Squire's skills and recalculated the overlapping windows. |
| Pin alone added no measured damage | I counted only the separately measured aggravation benefit. |

## 4. Where the tool was confusing, incomplete or misleading

- **No-ladder mode disables measurement.** It also disables builds and fill. I used the standard player-facing workflow with the supplied local reference corpus.
- **The build list and usage counts differ.** Usage includes sampled characters whose complete calculator input is unavailable.
- **The default Perforate swap measures the wrong component for this question.** Scout's normal swap interface doesn't expose the Drill stat-set selector.
- **The calculator exposes a Perforate spike-overlap option.** It appears unrelated to the current drill implementation and produced no useful change.
- **Perforate's reported attack speed isn't its drill tick rate.** The underlying skill data specifies a 150-millisecond drill interval.
- **The ready-state toggle doesn't simulate skipping attacks.** The time saved must be modelled independently.
- **The calculator's drill implementation estimates a 0.8-second duration.** I treated that as an assumption requiring confirmation.
- **Armour break duration is inconsistent in the local calculator data.** Its configuration tooltip says 12 seconds, while another game constant says 15 seconds. I used 12.
- **A numerical armour-break amount does not automatically activate the full-break condition.** Even entering an amount exceeding estimated armour produced a different result.
- **The legality flag is separate from unmet requirements.** A legal result can still be unusable.
- **Newly added skills can select the wrong weapon set.** Adding Sand Scour failed initially. Replacing an existing sword-compatible skill group resolved it.
- **Parry, War Banner, Defensive Stance and Lockdown have ambiguous names.** Explicit entity IDs were necessary.
- **The Squire calculator is incomplete.** Measuring its Armour Breaker directly checked the player's sword. I separately verified the support combination using a mace-compatible player setup. That establishes gem compatibility only.
- **The condition toggles don't establish ownership or frequency.** Intimidate, Parried, aggravated bleeding and armour break must each be established in game.
- **Automatic support filling was disappointing.** Its 60-evaluation result selected a flask-consuming support and produced approximately 44,800–61,300 DPS across the suggested and original setups, favouring the original.
- **Automatic passive filling traded defence for damage.** It increased the reference's damage while reducing effective health from about 43,000 to 37,500. I declined the trade.
- **Cycle's interface required an explicit resources object.** Its public interface also required assumed fields to be supplied through the ranges structure.
- **Cycle's bottleneck labels can be misleading.** It sometimes identified the period spent benefiting from broken armour as setup time.
- **The checker validates card structure and selected restrictions.** It cannot prove the Squire AI, timing, cross-actor aggravation or actual debuff behaviour.

## 5. What I calculated manually that the code should eventually handle

I used Scout's measured damage values and fed the following calculations back into its cycle simulator.

- Selecting the Drill component through temporary build inputs.
- Separating opening-strike damage from drill damage.
- Estimating the persistent bleed component from the aggravated-bleeding toggle difference.
- Carrying one existing bleed through subsequent attacks without stacking every drill hit.
- Dividing the two-second Parried window between opening stabs and the remaining drill contact.
- Accounting for missed counters, waiting time and shortened drill contact.
- Comparing the full combo against the Ready Stance shortcut.
- Estimating the armour threshold and number of successful armour-breaking hits.
- Combining Squire attack cadence, armour rebuilding, Intimidate uptime and useful aggravated-bleed uptime.
- Comparing against an alternative that already has strong enemy debuffs.

For the final Squire model, the assumed inputs were:

| Input | Pessimistic | Middle | Optimistic |
|---|---:|---:|---:|
| Time per landed mace attack | 2.5s | 1.25s | 1s |
| Attacks needed to break armour | 2 | 2 | 2 |
| Intimidate refresh | 16s | 10s | 8s |
| Successful Pin interval | 12s | 8s | 6s |
| Useful aggravated bleeding per Pin | 0s | 2s | 3s |

These timings are hypotheses. The estimated overlapping windows assume independence, which the actual Squire AI may invalidate.

## 6. What still required judgment

I had to decide whether the interactions were interesting enough to play, whether their setup costs were tolerable, whether a damage increase justified losing defence, and which unverified mechanics deserved an inexpensive experiment.

The two biggest conclusions are different.

**The parry idea is a timing experiment.** You can establish its value with an ordinary sword and a predictable enemy.

**The Squire idea is a mechanics experiment.** Establish cross-actor bleeding aggravation before investing in anything else. If that works consistently, it's the more interesting discovery.

The original tool code remains unchanged. The checked HTML report and detailed calculation log are saved in the shared workspace.