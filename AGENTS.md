# poe2-scout

## Purpose

Help a Path of Exile 2 player turn a skill and ascendancy into a few distinct build ideas they can test cheaply. You do the reasoning. Scout retrieves evidence, checks cards and writes an HTML report.

## What it can and cannot do

Evidence comes from real game text in a local snapshot. Connections are hypotheses. Scout can check quotations, pack membership, connectivity, equipment slots, ascendancy and some support restrictions. It cannot prove a mechanic works in game, simulate combat or guarantee viability. Every idea is **untested**, even when it passes every check.

## How it works

Run from the repo root with Python 3.11+ and SQLite FTS5. No pip installs, API keys, network or database download are needed. The MCP client configuration in `.mcp.json` starts `python3 -m scout.mcp` over stdio. The server accepts `--db PATH` and `--no-ladder`.

Without MCP, use `python3 -m scout ask <tool> '<json args>'`. The same flags work after `ask`. For example, try these commands.

```sh
python3 -m scout ask search '{"query":"companions strength","kind":"notable"}'
python3 -m scout ask get '{"name":"Sturdy Ally"}'
python3 -m scout ask pack '{"seed":"Summon Squire","ascendancy":"Knight","limit":60}'
```

Scout extracts facts about actors, operations and resources. It follows named references and shared mechanics up to three hops from the seed and from ascendancy nodes, then joins paths. Scores rank leads for investigation. Read the underlying lines before drawing conclusions.

## Standard workflow for "I want to use skill X"

1. Resolve the skill with `search` and `get`. Use the player's ascendancy. If none is given, ask or state the assumption you use. Call `pack` with `seed`, `ascendancy` and optionally `limit`. Keep these arguments identical through check and render.
2. Infer **3–5 different paths yourself**. Change the core interaction for each. Return fewer if evidence is thin. Read all restrictions, including “cannot”, “only”, “while”, cooldowns and caps. Treat “instead” as replacement. Trace who gains, spends and benefits.
3. Build a `cards` array. Use the field names below, replacing all placeholders. Each card needs a nonempty assumptions list. Include the seed in pieces and connect every piece to it. Copy edges from the pack when appropriate.
4. Call `check` with the pack arguments and `cards`. Inspect each `ok` and `errors`. Repair or drop failures and check again. Check the actual support target yourself, since Scout only tests whether some listed skill fits.
5. Call `render` with the same arguments and raw cards. It checks again. Share the returned HTML path. **Report the cheapest test first** with the exact observation that would disprove the idea. Then give the untested mechanism, quotes, assumptions and biggest doubt.

```json
{
  "title": "Short title",
  "risk": "odd",
  "summary": "How the pieces interact",
  "pieces": [
    {"uid": "<seed uid>", "used_by": "player"},
    {"uid": "<other uid>", "used_by": "ally"}
  ],
  "chain": [{
    "from": "<seed uid>", "to": "<other uid>",
    "type": "feed", "actor": "ally",
    "from_quote": "<exact substring>", "to_quote": "<exact substring>",
    "why": "Explain the connection"
  }],
  "assumptions": ["What has to be true"],
  "biggest_doubt": "Which rule might prevent this?",
  "cheapest_test": "Do this in game. Drop the idea if this result occurs."
}
```

Choose `risk` from safe, odd or wild. Edge `type` is feed, fix, scale, transfer or grants. Use player or ally for `used_by`. An `actor` may also be enemy.

## Tools

| Tool | Arguments and result |
| --- | --- |
| search | `query` matches all words. Optional `kind` accepts a family like skill or a full kind like skill:other. Default `limit` is 20. |
| get | `name` or uid in the `name` field returns complete text, types and stats. Use a uid to disambiguate. |
| links | `name`, `ascendancy` and optional `limit` retrieve chains touching the named piece. |
| pack | `seed`, `ascendancy` and optional `limit` return compact entities and quoted edges. The entity budget defaults to 60 for all pack-based tools. Limits range from 1 to 120. |
| check | Pack arguments plus `cards` return each card with validation results. |
| render | Same inputs as check. Writes a unique standalone page under `out/`. |
| builds | Filter reference builds by `ascendancy`, `skill`, `limit`. DPS and EHP use exported settings. |
| measure | `build`, optional `skill`, `swaps`, `toggles`. Use names or uids in `remove` and `add`, `slot` for equipment or supported skill, `supports` for whole gems. Starts strict. Toggle deltas apply in order. |
| toggles | Search `query` for PoB names and labels. Pass names or `name=count`. |
| fill | `build`, `what` (supports or passives), `locked` uids, evaluation `budget`. |
| cycle | Estimate uptime and break-even from `steps`, `resources`, `payoff`, `setup_dps`, `best_alternative_dps` and `ranges`. |
| usage | `name` returns sampled build counts grouped by ascendancy and main skill when the ladder is installed and enabled. |
| sql | `query` accepts one read-only SELECT. Allow 100 rows, 48,000 bytes and one second. Check `truncated` and narrow the query if needed. |

## Rules

- Use verbatim quotes only. Each must be a substring of one entry in that piece's `text`, `types` or `stats`. Keep inference in `why`. Never invent a piece or import another ascendancy's nodes.
- Say “untested”. Use only tool results for damage, shown as ranges labelled “calculator, not in-game”. Never claim proven results.
- Ladder counts are a capped sample, not popularity. Never scrape the sites listed as not used in DATA.md, including RankedBoost, Maxroll and poe.ninja.

## Data

`data/entities.json` comes from PathOfBuilding-PoE2. Without a populated `scout.db`, Scout builds entity, fact and search tables in memory. Missing ladder data means usage is unknown. See DATA.md for commits, attribution, rights and rebuild instructions. The optional PoB Redux corpus samples up to 16 characters per ascendancy per snapshot. Squire gear can be missing.

For SQL, use `entity(uid, kind, name, text, raw)`, `fact(uid, actor, op, resource, quote)` and `search(uid, name, body)`. Join optional `build_piece.uid` to `entity.uid` and `build_piece.build_id` to `build.id`.

## Developing

Run `python3 -m unittest discover -s tests -t .` and the dev benchmark `python3 -m tools.score_dev` against `data/dev_bench.json`. Tune only on dev. Never look at or tune on test ascendancies. In exams always use `python3 -m scout.mcp --no-ladder` or `python3 -m scout ask --no-ladder ...`. Do not inspect ladder data by other means.
