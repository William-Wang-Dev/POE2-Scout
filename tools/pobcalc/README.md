# Path of Building calculator

Scout runs a trusted PoB checkout headlessly. Set `POB_DIR` and `POB_LUAJIT`
for native operation or use the offline, read-only container from setup.

```sh
python3 -m scout --no-ladder --characters characters measure '{"build":"my-build","skill":"Eviscerate","swaps":[{"on":"Eviscerate","remove":"Heft","add":"Rapid Attacks II"}],"toggles":["useFrenzyCharges","overrideFrenzyCharges=2"]}'
python3 -m scout --no-ladder --characters characters measure '{"build":"my-build","skill":"Cyclone","swaps":[{"slot":"Weapon 1","rare":{"type":"Two Hand Sword"}},{"slot":"Weapon 2","clear":true},{"remove":"Eviscerate","add":"Cyclone","supports":["Heft"]}]}'
```

Use a name or UID for each piece. A support swap can use the inspected skill
group index in `on` to select a copy of the skill. A skill swap can set level, supports and
weapon set. For equipment use the PoB slot name, including `Swap` for set 2.
Use `rare.type` with a weapon type, a base, or `current`. Pass `normalize`
with slots to also standardize the comparison body. Skill replacements inherit
level and links unless specified. New gems use zero quality.

Strict measurements clear optional combat settings, use a level 82 Pinnacle
target with the resistance penalty, and apply the loaded tree's campaign
rewards. Toggles apply in order. Check gear legality, actual links, unresolved
grants, unread lines and attributes or Spirit before interpreting a change.
Travel and extra passive point costs are reported. Check that the character
can pay them.

Dream's floor keeps the PoB effects of enabled gear and skills. Its ceiling is
the best of the conditions tested together. Supplier text may require another
action, a weapon swap or a different actor. A missing supplier means no
matching quote was found. A missing parser flag means the parser status is
unknown. Reference hit layer ranges are aggregate comparisons. The layers can
overlap.

All damage ranges are **calculator, not in-game**.
