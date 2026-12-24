# poe2-scout

`poe2-scout` finds plausible, **unproven** Path of Exile 2 build paths around a seed skill and an ascendancy.

It does everything except the LLM call:
1. Retrieves connected game-text evidence (`pack`).
2. Builds a self-contained prompt you can paste into any LLM (`prompt`).
3. Checks the LLM's candidate build cards against the real game text and rules (`check`).
4. Renders verified cards (and rejected ones, with reasons) into one mobile-friendly dark HTML page (`render`).

Requires Python 3.11+ (standard library only, no external dependencies).

## The Four Commands

All commands accept `--data` (default `data/entities.json`), `--seed`, `--asc`, and `--out` (prints to stdout if omitted). You can also pass `--pack pack.json` to reuse an already built pack.

### 1. `pack` — Retrieve connected game evidence

Runs a bounded search (up to 3 hops from the seed skill and from the ascendancy's nodes, joining both) and writes a JSON evidence pack containing entities and verbatim-quoted chains.

```sh
python3 -m scout pack --data data/entities.json --seed "Summon Squire" --asc "Knight" --out out/pack.json
```

### 2. `prompt` — Create the LLM prompt

Turns an evidence pack into one self-contained prompt asking an external LLM for at most `-n` distinct build cards (`safe`, `odd`, `wild`) with verbatim quotes, actor clarity, assumptions, biggest doubt, and a quick in-game test.

```sh
python3 -m scout prompt --data data/entities.json --seed "Summon Squire" --asc "Knight" -n 4 --out out/prompt.txt
```

(Or reuse a saved pack: `python3 -m scout prompt --pack out/pack.json -n 4 --out out/prompt.txt`.)

### 3. `check` — Verify LLM output against game rules

Reads raw LLM text (including Markdown with a fenced ```` ```json ```` block) or a JSON file, and checks every card for:
- valid schema and required fields (`assumptions`, `biggest_doubt`, `cheapest_test`),
- known pack pieces and no foreign ascendancy nodes,
- exact verbatim quotes from each piece's text, types, or stats,
- every piece connected to the seed skill via chain edges,
- per-wearer equipment slot limits (`player` vs `ally`: 1 each of body/helmet/gloves/boots/belt/amulet, 2 rings; weapons unlimited),
- every support gem fitting at least one skill among the card's pieces.

```sh
python3 -m scout check --data data/entities.json --seed "Summon Squire" --asc "Knight" --cards out/llm_reply.txt --out out/checked.json
```

### 4. `render` — Build a self-contained HTML page

Renders checked results (or raw cards/LLM output, checking them automatically) into a single dark, mobile-first HTML file with no external assets. Every card is labeled **Untested idea** and highlights its **Cheapest Test**; rejected cards appear in a collapsed section with their error reasons.

```sh
python3 -m scout render --data data/entities.json --seed "Summon Squire" --asc "Knight" --cards out/checked.json --out out/page.html
```

## Running Tests

```sh
python3 -m unittest discover -s tests -v
```
