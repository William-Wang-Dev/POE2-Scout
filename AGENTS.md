# poe2-scout

**Read [THINKING.md](THINKING.md) before proposing up to two ideas.**

## Purpose

Scout helps an agent find game information and turn a skill and ascendancy into
cheap tests. Plain Path of Building (PoB) supplies all damage numbers.
Scout cannot simulate combat or prove viability. Every idea is **untested**.

## Use Scout

Run from the repo root with Python 3.11+ and SQLite FTS5.
Set `PYTHONDONTWRITEBYTECODE=1`. Run `python3 -m scout.mcp` over stdio or
`python3 -m scout COMMAND 'JSON'`. Both accept `--no-ladder`, `--characters`
and `--db`. See [README.md](README.md) for setup and `SCOUT_DATA`.

- `search` finds game text. Supply `for_skill` and `ascendancy` for ranked
  related pieces. Use `view: "loopholes"` for rule-breaking lines or
  `view: "weapons"` with an ascendancy for gear and skill requirements.
- `get` reads a piece by name or UID. It shows text, translated lines and PoB
  gem details when available. Any `usage_count` is a capped ladder sample.
- `inspect` reads a build's gear, skill sets, stats and per-type average hits.
  With no build ID it lists enabled ladder references.
- `measure` checks swaps together in PoB. Use `query` alone to find toggle
  names. Pass `quotes` as `{uid, quote}` objects to check exact wording.
- `dream` tests the selected skill's floor and always-on ceiling and hunts
  for quoted suppliers. `partial` on Armour break means the quote does
  not promise a full break.
- `fill` searches support sets or a passive branch by PoB results. Replay
  its changes in `measure`.
- Use `python3 -m tools.plain_body` for a neutral XML if the player has no export.

Use the player's ascendancy. If none is given, state your assumption. Follow
[THINKING.md](THINKING.md), give each idea a different core interaction, and
return fewer if evidence is thin. Lead with the cheapest in-game test and the
result that disproves it.

Quote verbatim from a snapshot entry's text, lines, types, or stats. Keep
inference separate. Never import another ascendancy's nodes. Report damage
ranges as **calculator, not in-game**. Read the actual set, skill part, links,
requirements, and PoB warnings. Check who supplies each condition in game.

## Data and development

Use `--no-ladder` and only explicitly supplied character files in blind tests.
Never inspect test ascendancies for development or use ladder data around the
flag. Never scrape the sites excluded in [DATA.md](DATA.md).

Run `python3 -m unittest discover -s tests -t .` after changes.
