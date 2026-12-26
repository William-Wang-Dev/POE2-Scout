# Blind test

Written before any result. Question: does an agent with this tool reach ideas
like those in strong community builds it has not been shown?

**Characters.** The 35 hidden sword characters, run once. The visible half is
for practice only.

**The agent gets** ascendancy, weapon type, level, a plain body with standard
rares, the game text, the six commands, and number ranges from the visible half.
No web, no ladder, no character files, no usage counts.

**It returns** one JSON: main skill, damage type, up to five supports, three
uniques, three keystones, and who supplies each condition, with quotes.
First with the skill open, then with the main skill given.

**Score**, by script, 0 to 100: average overlap of main skill (open track only),
damage type, supports, key uniques, keystones and condition suppliers, against
the closest hidden character with the same ascendancy and weapon. Every part is
also shown alone. Illegal answers score zero.

**Compared with** random legal picks, the most common pieces of the visible
half, and the same agent with game text and plain Path of Building only.

**Pass:** at least 10 points above random and above the same agent without the
tool, with the 95% interval above zero. The gap to "most common pieces" is
always reported, pass or fail.

**Memory.** A model may remember popular builds. This cannot be prevented, so
the result that counts is tool against no tool. Ten characters are repeated with
names replaced by codes, and the difference is reported.

**Known leaks.** Some hidden Knights' Squire gems, and usage counts of a few
Eviscerate supports over all characters, were looked at by the maintainer.
No agent saw a list of them, but the published case study names one support.

**Improving a strong build.** After the answers are locked, the agent sees the
build and may change up to three pieces. A change counts if plain Path of
Building damage rises at least 5% with conditions the character can supply,
requirements stay met, and life and maximum hits do not fall. `fill` with the
same budget is the opponent. Lines the calculator cannot read count as unproven.

## Clarifications

Added after a practice run on the visible half, before the hidden half was
opened.

- **Main skill** is the skill with the highest plain Path of Building damage,
  leaving out default weapon attacks and block skills.
- A character whose main skill is not a sword skill, or does under 5,000 damage
  per second there, is listed separately and not scored. In the visible half many
  characters only carry a sword in the second weapon set, so fewer than 35 hidden
  characters will be scored. The number is reported.
- **Damage type** is the type with the largest average hit of the main skill in
  Path of Building.
- **Conditions** count only if the main skill or its supports use them, and only
  if the supplier's own game text says it makes them. Gains on kill do not count.
- Runs with coded names have no calculator in either arm, because it cannot read
  the codes.
