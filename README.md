# poe2-scout

Find Path of Exile 2 game text and use plain Path of Building (PoB) to price
build changes. Ideas remain untested. See [THINKING.md](THINKING.md) for the
workflow and [DATA.md](DATA.md) for the snapshot sources.

## Setup

Use Python 3.11+ with SQLite FTS5. Run `python3 setup_scout.py` from the repo
root, or `py -3 setup_scout.py` on Windows. Use `--no-ladder --no-calculator`
for game text alone. For an existing calculator set `POB_DIR` and
`POB_LUAJIT`, or use the settings written by setup.

```sh
python3 -m scout.mcp --no-ladder --characters characters
python3 -m scout --no-ladder search '{"query":"Perfect Strike"}'
python3 -m scout --no-ladder search '{"for_skill":"Summon Squire","ascendancy":"Knight","limit":120}'
python3 -m scout --no-ladder search '{"view":"loopholes","weapon":"sword","query":"parried"}'
python3 -m scout --no-ladder measure '{"query":"Frenzy Charges"}'
python3 -m scout --no-ladder --characters characters dream '{"build":"my-build","skill":"Eviscerate","weapon_set":1}'
```

The same six commands take the same JSON objects in MCP and the CLI.

| Command | Arguments and results |
| --- | --- |
| `search` | `query` matches all its words. `kind` filters by family or full kind. Use `for_skill` with `ascendancy` and optional `weapon` for graph ranking. Use `view: "loopholes"` with optional `query`, `weapon`, `class`, `ascendancy`, `attack_only` or `all` for verbatim lines with blind flags. Use `view: "weapons"` with `ascendancy` to see weapon skills, passive text and attribute gaps. |
| `get` | `name` takes a name or UID. Returns text, translated stat lines with unread flags, and PoB gem details if configured. Optional ladder data adds a separate `usage_count`. |
| `inspect` | `build` takes an XML basename without its extension. Returns gear, skills, weapon sets, passives, attributes, and PoB candidates. Each candidate's `stat_sets` lists its damaging variants. With no build, use optional `ascendancy`, `skill` and `limit` to list references. |
| `measure` | `build`, optional `skill`, `stat_set`, `weapon_set`, `swaps`, `normalize` and ordered `toggles`. Use `query` alone to find toggles. Use `quotes: [{uid,quote}]` with or without a build to check text. |
| `dream` | `build` and `skill`, optional `stat_set`, `weapon_set` and `swaps`. Tests compatible PoB conditions and returns the floor, the best tested ceiling, quoted suppliers and up to four leads per target within the output limit. |
| `fill` | `build`, `what` (`supports` or `passives`), optional `locked` UIDs, `budget`, `skill`, `stat_set` and `swaps`. Pass `skill` with `stat_set` to optimize that part within the PoB evaluation budget. |

Use `--no-ladder` to disable ladder builds and counts. Pass `--characters DIR`
or set `SCOUT_CHARACTERS` to use your XML files. A manifest JSON can instead
list allowed files in a sibling directory with the same basename. Without a
personal source, ladder-enabled character calls use `SCOUT_BUILDS`.
Without an export, run `python3 -m tools.plain_body Knight "Two Hand Sword" 95 Cyclone characters/plain.xml` with PoB configured.
Repeat `--support NAME` for optional links. Inspect reports `unspent_passive_points`.

Each `candidates[].stat_sets[]` entry contains the exact `stat_set` name to
pass with the candidate's `skill_id` to `measure`, `dream` or `fill`, and
either PoB `dps` and `hit_types` or a short calculation `error`.
`hit_types` sums average hit by type across both
hands. Damage is calculator, not in-game. Entries can include snapshot
`conditions` as `{uid, quote}` objects. For example, an alternate part can
require timed input or an enemy state. Dream's floor and ceiling apply to
the selected part. The candidate's top-level `stat_set` and `hit_types` still
describe the original selection.

In `measure`, `mode: "strict"` and `strict_after` describe the calculation
before adding toggles, and the requirements for the selected part (including
the default) and any `stronger_stat_set` appear only in `conditions` or `need`.

## Alternate snapshot

Set `SCOUT_DATA` to a directory containing `entities.json` in the same format
as the default catalog. Both entry points use that directory's `scout.db`,
or build the entity index in memory if the database is absent.
Re-run setup to refresh support-added types, or run `python3 -m tools.corpus "$POB_DIR" "$SCOUT_DATA/entities.json"` and rebuild the alternate index below.

```sh
export SCOUT_DATA=./coded-snapshot
python3 -m tools.builddb
python3 -m scout --no-ladder search '{"query":"C8"}'
```

On PowerShell, set `$env:SCOUT_DATA = "./coded-snapshot"`. The builder replaces
`scout.db` in that directory. Restart MCP after rebuilding. `--db PATH` can
select a database explicitly.

## Read the result

Check applied links, legality, unmet Spirit and attributes, and unparsed
lines. See the [calculator guide](tools/pobcalc/README.md) for swap examples.
PoB may ignore a line. Each Dream toggle assumes the condition is available
on the hit. Read the supplier's game text before paying for it.

Run `python3 -m unittest discover -s tests -t .` for local tests.
