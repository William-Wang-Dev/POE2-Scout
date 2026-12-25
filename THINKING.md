# How to think when you use poe2-scout
AGENTS.md says which tools exist. This file says how to reason with them.
Every rule comes from something that happened in four real explorations or from a measured result.
Item and skill names only illustrate a pattern. They are not recommendations. Do not start your search from them.
Sources: `Lich`, `Knight`, `Warbringer`, `Oracle` are the files in `docs/practice/` (§ = work log section). Other names are files in `docs/`.
"Survived" means the idea reached a final answer. Nothing here has been proven in game.

## 1. The job
1. Find one or two ways to play the player's skill that feel different and are cheap to test. (seen: v1-spec, Purpose)
2. You invent the loop and doubt it. Code measures it, does the arithmetic and checks the rules. (seen: v1-spec, Code owns / Agent owns)
3. The player tests in game. You never prove an idea, you only earn it a test. (seen: Lich §7)

**Good for the player** means all four of these:
- The player does something different, not the usual build with one support changed. (seen: Warbringer §5, novelty vs strength)
- The first test uses a spare gem or gear they already own, and one clear result ends it. (seen: Knight, "What I would spend first")
- It beats the best ordinary version at an uptime a person can reach, not only at 100%. (seen: Lich §3.11-3.13)
- The character still works: attributes, Spirit, resistances and health are paid for. (seen: Lich §3.7, Knight §3 row 2)

## 2. The thinking loop
Go back whenever a step says so. All four agents changed direction after a tool result. (seen: Lich §3, Knight §3, Warbringer §2, Oracle §2)
### Step 1. Which body am I measuring on? `search`, `get`, `builds`, `measure` with no swap
- Name the skill in every `measure` call. The default can be another skill. (seen: Lich §1, Soulrend was selected)
- Go on only if unmet attributes and Spirit are zero. `legal: true` does not tell you this. (seen: Lich §5, Knight §3 row 2, 72 Spirit short)
- Do not pick a build for its high exported number. The highest one was a bad baseline. (seen: Lich §3.1)
- With `--no-ladder`, `builds`, `measure` and `fill` are off. Then give no damage numbers. (seen: Knight §4)
### Step 2. What is the best ordinary way to play this? `measure`, `cycle`
- Improve the ordinary build first, and give it its own real button time. (seen: Lich §3.11, Warbringer §4)
- Measure your filler skill too. If it beats the baseline, it is the one to beat. One agent missed this: filler 85.6k, baseline 59.2k. (seen: Oracle Idea 2, Arc filler)
### Step 3. What loop could be different? `pack`, `links`, `search`
- Start from the payoff and trace backwards: who makes, holds and spends each thing it needs? (seen: strategy-round, codex §3)
- Use links to find pieces, never to rank them by power. Link scores added +0.002 where +0.03 was needed. (seen: power-results, test A)
- Look outside the pack as well. Packs held only about 45% of the pieces experts use. (seen: strategy-round, claude §2)
### Step 4. Does any line of text forbid it? `get` on every piece, by uid
- Read for "cannot", "only", "while", "instead", "consume", limits and cooldowns. On a clear ban, drop it or go back to step 3. (seen: Lich §2 Lightning Warp, Oracle §1.10)
- Do not guess what a piece does from its name. An "Anger" aura gave fire damage, not Rage. (seen: Warbringer §2.5)
### Step 5. Do others already play it? `usage`, once you have the idea and before long measuring
- If the core is common for this skill and ascendancy, drop it. (seen: Lich §2 Sigil of Power, 6 of 8 builds)
- Rare is not the same as good. Several unused ideas measured as weak. (seen: Warbringer §5, Oracle §5)
### Step 6. What does each piece really add? `measure`, strict first, then one toggle at a time
- Go on if the gain comes from your piece. If it comes from a toggle, ask who creates that state. (seen: Lich §3.2)
- If the number is zero, huge or unchanged, use section 3 before you decide anything. (seen: Knight §3 rows 3-5)
- Drop the idea if it still loses with every condition on. (seen: Lich §3.14, Knight §3 Crescendo)
### Step 7. Can a person keep it running? `cycle`, with pessimistic, likely and optimistic times
- Drop it if the needed uptime is above the highest possible uptime. (seen: Oracle §1.6, needed 18.4%, possible 5.9%)
- If only the supply fails, go back once: use it as a short burst or find another supplier. (seen: Warbringer §2.4, Oracle §2 Snap)
- `WORTH_TESTING` only means your assumed times add up. It does not make them true. (seen: Lich §5, assumed timings)
- Check that step time and payoff time agree in each case. Sorting once mixed them and broke a 10s immunity. (seen: Oracle §3, range-sorting trap)
### Step 8. What did I give up, and does it still win? `measure`, `cycle` again
- Count what you removed: support, points, helper skill, resistance. One lost Wither stack moved break-even from 41% to 80%. (seen: Lich §3.12)
- Test again on a simpler, cheaper setup. The gain can shrink a lot. (seen: Knight §3, one sword instead of two)
- Remove steps from the loop. The simpler version can win. (seen: Knight §3, direct Parry beat the Sand Scour version)
### Step 9. Will the player learn something in ten minutes? `check`, `render`
- Stop with two strong ideas. Every agent ended with two after dropping 8 to 19. (seen: ideas dropped, all four logs)
- A card that passes `check` is still untested. It cannot judge ally behaviour, timing or debuff ownership. (seen: Knight §4, last point)
### Each time you drop an idea
- Write what killed it and on which body. The same armour and two bleed supports failed on one build and led another. (seen: Knight §2 vs Warbringer Play Style 1)
- Ask if the blocker points to a new search. A forbidden teleport led to a better source of the same ground. (seen: Lich §3.5)

## 3. Read the calculator like this
### Zero or unchanged number: not yet a verdict, check in this order
- Wrong part of the skill: a finisher's bonus showed zero because the opening hits were measured. (seen: Knight §3 rows 3-5)
- Wrong slot: a swap into the inactive weapon set changed nothing and gave no warning. (seen: Warbringer §3, first point)
- Condition is off: a ground effect gave nothing until enemy contact was switched on. (seen: Lich §3.6)
- Wrong toggle: "High Mana" did nothing for a support that "Full Mana" activated. (seen: Lich §5)
- Not modelled: experts pick some pieces in 59-100% of builds where the calculator says +0.000. (seen: patterns §3)
- Really zero: if none of these apply, count nothing for it. Pin alone added no damage. (seen: Knight §3, last row)
### Huge gain: assume something is free that should cost
- Look for a state that is always on. Toggles raise the median build 1.6x, but one skill 10.8x. (seen: power-results, Traps found)
- Look for a resource that runs out. A 727.6k peak became 42-107k once flask charges were counted. (seen: Warbringer Play Style 1, cycle)
- Look for a drawback the calculator ignores. Our first search model exploited exactly such supports. (seen: search-results, Race 1 lesson)
### Toggle: it says "if this is true", never "this build makes it true"
- Remove the piece and keep the toggle on. If the gain stays, the number does not prove the piece works. (seen: Knight §3, Shattering Parry)
- Do not add toggle gains together. Two bleed bonuses did not stack. (seen: Knight §3, moving and aggravated bleeding)
- Do not let one state be both consumed and still active. (seen: Lich §2, shocked ground + Drain Ailments)
### Unparsed line, missing grant or null damage: unknown, not zero
- Do not put a number on it. Drop it or make it the thing the player tests. (seen: Lich §3.4)
- An empty `unparsed` list is not proof either. Impale is not modelled and gave no warning. (seen: Warbringer §3, Impale)
### What the fields hide
- Combined DPS can assume nonstop use and count only one of several hits. (seen: Warbringer §4 and Biggest doubt)
- "Speed" can be a cooldown, not a cast time. Never feed it to `cycle` unchecked. (seen: Lich §5, Frost Wall)
- Times in text can be 1000 times too big: milliseconds are printed as seconds. (seen: Oracle §3, Lich §5)
- Averages over many builds may not transfer. A shield rated +0.61 across 8 builds cut another build by 49%. (seen: patterns §1, Warbringer §1.2)

## 4. Ways ideas die
The logs list 56 dropped ideas. Each is counted once by its main cause, as judged when writing this guide. Many had several.
- [ ] **It loses to what it replaced (16).** The lost socket, base stat or time was worth more. (seen: Warbringer §1.1-1.5, Knight §2 Crescendo)
- [ ] **Its condition or resource cannot be kept up (11).** No supplier, first hit only, on-kill only, long cooldown. (seen: Lich §2 Decay ideas, Oracle §1.7, §1.9)
- [ ] **The character cannot pay (9).** Spirit, attributes, passive points, resistances, health. (seen: Lich §2 Mysticism II and boots, Knight §2 Smiling Knight)
- [ ] **A rule forbids it or eats its fuel (9).** Wrong target, ally ban, one copy per gem, another consumer. (seen: Knight §2 Bloodied Blade, Squire Parry; Oracle §1.11)
- [ ] **It is not available (4).** Another ascendancy, a node the body lacks, a legacy gem. (seen: Oracle §1.1, Lich §2 Shock Conduction II)
- [ ] **It is already common (4).** (seen: Warbringer §1.8, Oracle §1.8, Knight §2 Bloodhound's Mark, Lich §2 Sigil of Power)
- [ ] **Its value cannot be shown (3).** (seen: Lich §2 Vile Communion, Warbringer §1.6, Knight §2 Greentusk)

## 5. Where unusual ideas came from
Copy the pattern of thought, not the example. Each example survived to a final answer and is untested.
- **Use time that is already free.** If damage continues while you move, let movement do a second job. Example: lead enemies over ground you made. (seen: Lich idea 2)
- **Protect a condition instead of adding damage.** Example: a wall keeps the shield full, and the full shield gives the damage. (seen: Lich idea 1)
- **Give a chore to another skill or ally.** The main skill keeps its sockets. Example: a counter or a squire breaks armour. (seen: Knight §2 Rending Apex)
- **Question the habit everyone pays for.** Example: 25 of 26 builds shout to break walls, so let totems do it. (seen: Warbringer Play Style 2)
- **Ask what a popular node really buys here.** Example: one bought only two notables, so leaving it cost 3-5%. (seen: Oracle §2, Entwined Realities)
- **Find wording that names no owner.** Example: "Aggravate Bleeding on that target" does not say whose bleeding. (seen: Knight idea 2)
- **Turn a loss into an input.** Example: removing a debuff makes a pickup, and the pickup makes a charge. (seen: Oracle Idea 2)
- **Give wasted hits a second target.** Example: chain between the boss and its copy. (seen: Oracle Idea 1)

## 6. You judge, code calculates
### Only you can judge
- Whether it is fun, different and worth the extra buttons. (seen: Lich §7)
- What unclear wording may mean, and which test settles it. (seen: Warbringer §5, ownership)
- Which times are realistic for a person, an enemy and an ally. (seen: Knight §5, Squire inputs)
- Whether lost health is acceptable. State the amount: two agents judged the same armour differently. (seen: Knight §2 Apron, Warbringer §5)
### Never do by hand
- Damage. A stand-in skill multiplied by hand gave the logs' boldest claim, +263%. If `measure` cannot do it, say "not measured". (seen: Oracle Idea 2 and §4)
- Uptime, break-even, usage counts, quote checks and slot checks. Use `cycle`, `usage` and `check`. (seen: v1-spec, Code owns)
- Filling the other sockets and points, if `fill` accepts your core. Its search reached 96-98% on hidden builds. (seen: search-results Loop 2, loop3-results F)
- But reject a `fill` result that targets another skill, lowers defence or leaves needs unmet. (seen: Lich §5, Knight §4)

## 7. How to answer the player
**Limit: 2 ideas, 150 words each, 350 words in total.** The logged answers ran 80 to 185 lines before the work log. (seen: all four logs)
Say "untested" once at the top. Put quotes, assumptions, uids and dropped ideas in the HTML report or leave them out. For each idea, in this order:
1. **What you do**, in one sentence a friend would understand. (seen: Lich, "Shoot first. Build the wall second.")
2. **Cheapest test**, with what to watch and "drop it if ...". A respec plus a new ring is not cheap. (seen: Knight idea 1 vs Oracle Idea 1)
3. **Pieces to change**, five at most. The first test does not need the full setup. (seen: Knight, "What I would spend first")
4. **One range** beside the ordinary build's range, same body and toggles, marked "calculator, not in-game". (seen: Lich summary table)
5. **What must go right**, in seconds or tries. Give the strictest limit you found. One answer left its 94% limit in the work log. (seen: Lich §3.13)
6. **Biggest doubt.** If it could remove most of the damage, say the range assumes it works. (seen: Warbringer Play Style 2, possible -80% rule)

## Think beyond the default weapon
- Look for a skill the switch unlocks. Sunder beat Cyclone on both Duelists, yet the sword beat the mace with Guillotine on both. Without skill synergy the case for switching can disappear. (strict `measure`, a5517fa4ffa3 and 63d45313f56a, set 1, standard rares, level 19, bare and Heft, empty off hand, Giant's Blood refunded)
- Check attributes first. Keeping Giant's Blood left the standard mace 72 Strength short and spear 74 Dexterity short on a5517fa4ffa3. (same bare tests with keystone retained)
- Count lost weapon passives and price the travel to replacements with `measure` before committing. The a5517fa4ffa3 tree has Sword Damage, Sword Speed and two-handed branches. A flail loses those bonuses. (PoB set 1 allocations, `measure.passive_points`, `weapons`)

## Hunt for loopholes
- Run `loopholes` for your weapon and class or ascendancy, and read the whole grouped list first—it is compact enough to scan in one minute.
- For each rule-breaking line, ask three questions: who pays from this state, what limited it before, and what does the calculator fail to see (`blind: true` or `null`)?
- Look for two-line loops where one line keeps or forges a state and another line spends or scales off it.
- Treat every line as an untested lead, never proof: check restrictions and ownership, then write the cheapest in-game test that can kill the idea.
