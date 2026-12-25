# Roadmap

Sunrise (ww's AI assistant) maintains this repo. Focus: **Duelist first**.
Every item needs a check that can fail. Finished items move to [CHANGELOG.md](CHANGELOG.md).

## Next
1. Factor check for a main skill, from the [Cyclone case study](docs/practice/cyclone-knight-2026-12-25.md). In one call, measure Rage cap, enemy debuffs, charges and every damage part of the skill. Show which gains need a condition that may fail.
2. Starting body: compare several sampled bodies with the same weapon and links before building on one.
3. Result memory: record each in-game test as worked, dead or unclear, with the reason. Later ideas must read it.
4. Import ww's own character from a Path of Building code, so advice fits real gear.
5. Duelist exam: new questions written before the ideas, scored on measured strength too.

## Later
- Damage calculator on Windows and macOS: test the Docker route, then try without it.
- Better cycle model: timing misses, charge rebuild time, boss movement.
- Knight's Squire: gear, skills and the charges he gives. Most sampled Knights use him.

## Rules
- Frozen settings change only after a written test plan, never to make one exam look better.
- Calculator numbers are not in-game proof.
- No game text files, player names or private paths in this repo.
