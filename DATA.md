# Data sources
- Game text: PathOfBuilding-PoE2, commit ca45d2ac (item data (c) Grinding Gear Games). Local use; check rights before publishing this repo.
- Ladder builds: PoB Redux build corpus, https://github.com/pobredux/corpus-public, CC BY 4.0, commit 9101af8b. Sampled from poe.ninja by its authors, names removed, up to 16 characters per ascendancy per snapshot, so counts are not league-wide play rates. Squire gear may be missing.
- Not used: RankedBoost (terms forbid automated access), Maxroll (robots.txt blocks Claude agents), poe.ninja (blocks bots; its docs reserve build data).
Rebuild: python3 -m tools.builddb data/entities.json <corpus>/poe2/conquerors-of-wraeclast scout.db day-3 2026-12-23
Benchmark: python3 -m tools.bench scout.db out/bench.json   (tune on dev ascendancies, report test)
