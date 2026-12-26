# poe2-scout

**Read [THINKING.md](THINKING.md) before proposing up to two ideas.**

## Purpose

Turn a skill and ascendancy into cheap tests. Scout checks snapshot quotes, links, slots and some restrictions. It cannot simulate combat or prove viability. Every idea is **untested**.

## How it works

Use Python 3.11+ with SQLite FTS5 from the repo root. Export `PYTHONDONTWRITEBYTECODE=1`. Run `python3 -m scout.mcp` over stdio or `python3 -m scout ask get '{"name":"Sturdy Ally"}'`. Both accept `--db PATH` and `--no-ladder`.
Source `. ./env.sh` or set `POB_DIR`, `POB_LUAJIT` and `SCOUT_BUILDS`. Run `python3 -m scout batch FILE` with a JSON list of {tool,arguments} objects to reuse workers.

## Standard workflow for "I want to use skill X"

1. Resolve the skill with `search` and `get`. Use the player's ascendancy. If none is given, ask or state the assumption you use. Call `pack` with `seed`, `ascendancy` and optionally `weapon` and `limit`. Keep these arguments identical through check and render.
2. Infer **2 paths yourself**. Change the core interaction for each. Return fewer if evidence is thin. Read all restrictions, including “cannot”, “only”, “while”, cooldowns and caps. Treat “instead” as replacement. Trace who gains, spends and benefits.
3. Build a `cards` array. Use the field names below, replacing all placeholders. Give assumptions. Connect every piece to the seed.
4. With a build, start with `dream`. Use `plan` as an optional second step for uptime. For path cards, `measure` all pieces together. Pass its `evidence_id` as `cycle.measure_id` and attach both returned IDs. Only player pieces and applied links can be verified.
5. Call `check` then `render` with raw cards. Fix errors, read warnings and share the HTML path. UNMEASURED cards require explicit `allow_unmeasured:true` for render. **Report the cheapest test first** and what disproves it.

```json
{
  "title": "Short title",
  "risk": "odd",
  "evidence": {"measure":"<measure id>", "cycle":"<cycle id>"},
  "summary": "How the pieces interact",
  "pieces": [
    {"uid": "<seed uid>", "used_by": "player"},
    {"uid": "<support uid>", "used_by": "player", "on": "<seed uid>"}
  ],
  "chain": [{
    "from": "<seed uid>", "to": "<support uid>",
    "type": "scale", "actor": "player",
    "from_quote": "<exact substring>", "to_quote": "<exact substring>",
    "why": "Explain the connection"
  }],
  "assumptions": ["What has to be true"],
  "biggest_doubt": "Which rule might prevent this?",
  "cheapest_test": "Do this in game. Drop the idea if this result occurs."
}
```

Choose `risk` from safe, odd or wild. Edge `type` is feed, fix, scale, transfer or grants. Set `on` to the target skill uid for each support. Use player or ally for `used_by`. An `actor` may also be enemy.

## Tools

| Tool | Arguments and result |
| --- | --- |
| search | `query` matches all words. Optional `kind` accepts a family like skill or a full kind like skill:other. Default `limit` is 20. |
| get | `name` or uid returns `text`, translated gem `lines` with `unmodelled` flags, types and stats. Use uids for ambiguity. With PoB, `gem.stat_sets` shows level 20 (when available), quality 0/20 and seconds. |
| links | `name`, `ascendancy` and optional `limit` retrieve chains touching the named piece. |
| pack | `seed`, `ascendancy`, optional `weapon` and `limit` return compact entities and quoted edges. The entity budget defaults to 60 for all pack-based tools. Limits range from 1 to 120. |
| check | Pack arguments plus `cards` return each card with validation results. |
| render | Same inputs as check. Writes a unique standalone page under `out/`. |
| builds | Filter reference builds by `ascendancy`, `skill`, `limit`. DPS and EHP use exported settings. |
| weapons | `ascendancy` gives skills, passive text, class attribute gaps and capped holdings across sets. |
| inspect | `build` shows gear, skill sets, stats and passives including `weapon_passives` by set. |
| measure | `build`, optional `skill`, `stat_set`, `swaps`, ordered `toggles`. Use remove/add names or uids, slot for equipment or skill. Check damage, not_modelled, unmet and point costs. |
| dream | `build`, `skill`, optional `stat_set`, `swaps`, `weapon_set`. PoB floor and tested ceiling, ranked gaps, quoted suppliers and reference hit layers. |
| toggles | Search `query` for PoB names and labels. Pass names or `name=count`. |
| fill | `build`, `what` (supports or passives), `locked` uids, evaluation `budget`, optional `skill` and `swaps`. Replay returned support swaps in measure. |
| plan | Price quoted boss-fight actions with `python3 -m scout plan FILE`. Returns fractional U, chronological J, ranked relaxations and a 20-second timeline. |
| cycle | Check a prescribed rotation’s uptime and break-even and link calculator evidence to path cards. Use `plan` to search an action inventory for a rotation. |
| usage | `name` returns sampled build counts grouped by ascendancy and main skill when the ladder is installed and enabled. |
| loopholes | Optional `weapon`, `class`, `ascendancy`, `query`, `attack_only`, `all`, `limit`. Grouped rule-breaking lines with ModCache `blind` flags; untested. |
| sql | `query` accepts one read-only SELECT. Allow 100 rows, 48,000 bytes and one second. Check `truncated` and narrow the query if needed. |

See [calculator examples](tools/pobcalc/README.md) for rare swaps, normalization and plan inputs.

## Worked plan

Run `python3 -m scout plan examples/eviscerate-knight.json`. Set 2 uses two Engage presses to supply three Frenzy. Set 1 pays them to use Eviscerate. Compare the 30s and 60s `dps_U_J` rows with the quoted unread effects absent and present, then check the likely timeline for expiry during the swaps.

## Rules

- Use verbatim quotes only. Each must be a substring of one snapshot entry in `text`, `lines[].text`, `types` or `stats`. Keep inference in `why`. Never invent a piece or import another ascendancy's nodes.
- Say “untested”. Use only tool results for damage, shown as ranges labelled “calculator, not in-game”. Never claim proven results.
- Ladder counts are a capped sample, not popularity. Never scrape the sites listed as not used in DATA.md, including RankedBoost, Maxroll and poe.ninja.

## Data

`data/entities.json` comes from PathOfBuilding-PoE2. See DATA.md for sources. The optional ladder caps each ascendancy at 16 characters per snapshot.

For SQL, use `entity(uid, kind, name, text, raw)`, `fact(uid, actor, op, resource, quote)` and `search(uid, name, body)`. Join optional `build_piece.uid` to `entity.uid` and `build_piece.build_id` to `build.id`.

## Developing

Run `python3 -m unittest discover -s tests -t .` and the dev benchmark `python3 -m tools.score_dev` against `data/dev_bench.json`. Tune only on dev. Never look at or tune on test ascendancies. In exams always use `python3 -m scout.mcp --no-ladder` or `python3 -m scout ask --no-ladder ...`. Do not inspect ladder data by other means.
