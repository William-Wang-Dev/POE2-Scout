"""Self-contained prompt builder for inferring build path cards from an evidence pack."""

from __future__ import annotations

import json
from typing import Any, Mapping


def _format_entity(ent: Mapping[str, Any]) -> str:
    uid = str(ent.get("uid", ""))
    kind = str(ent.get("kind", ""))
    lines = [f"- {uid} ({kind})"]
    weapons = ent.get("weapons") or []
    if weapons:
        lines.append(f"  weapons: {', '.join(weapons)}")
    types = ent.get("types") or []
    if types:
        lines.append(f"  types: {', '.join(types)}")
    requires = ent.get("requires") or []
    if requires:
        lines.append(f"  requires: {', '.join(requires)}")
    excludes = ent.get("excludes") or []
    if excludes:
        lines.append(f"  excludes: {', '.join(excludes)}")
    text = ent.get("text") or []
    if text:
        lines.append("  text:")
        lines.extend(f"    * {t}" for t in text)
    for row in ent.get("lines") or ():
        labels = [tag for tag in (row.get("condition"), "unmodelled" if row.get("unmodelled") else None) if tag]
        annotation = f" ({', '.join(labels)})" if labels else ""
        lines.append(f"    * {row['text']}{annotation}")
    stats = [s for s in ent.get("stats") or [] if "frame" not in s and "animation" not in s]
    if stats and kind.startswith("skill"):
        lines.append("  stats: " + ", ".join(stats[:14]))
    return "\n".join(lines)


def _format_chain(chain: Mapping[str, Any], idx: int) -> str:
    score = chain.get("score", 0)
    parts = [f"{idx}. (score {score})"]
    for edge in chain.get("edges") or ():
        parts.append(
            f"   {edge.get('from')} --[{edge.get('type')} | actor={edge.get('actor')}]--> {edge.get('to')}"
            f"\n     from_quote: {json.dumps(edge.get('from_quote', ''), ensure_ascii=False)}"
            f"\n     to_quote: {json.dumps(edge.get('to_quote', ''), ensure_ascii=False)}"
            f"\n     why: {edge.get('why', '')}"
        )
    return "\n".join(parts)


def build_prompt(pack: Mapping[str, Any], n: int = 4) -> str:
    """Build a self-contained LLM prompt from an evidence pack."""
    seed = str(pack.get("seed", ""))
    asc = str(pack.get("ascendancy", ""))
    entities = list(pack.get("entities") or ())
    chains = list(pack.get("chains") or ())

    header = f"""You are a Path of Exile 2 build researcher finding plausible, UNPROVEN build paths to test in game.

Target seed skill: {seed}
Target ascendancy: {asc}
Maximum cards to return: {n}

# Rules (follow every rule strictly)
1. Return ONLY a JSON array of at most {n} build cards inside a ```json fenced block.
2. Fewer cards beats weak cards: if only 1 or 2 ideas have strong mechanical evidence, return fewer than {n}.
3. Use ONLY entities listed in the Evidence Pack below. Never invent items, skills, notables, or text outside this pack.
4. Every piece uid in "pieces" and every "from"/"to" in "chain" must exist in the Evidence Pack. The seed ({seed}) MUST be in "pieces", and every other piece MUST connect to the seed through "chain" edges.
5. Every "from_quote" and "to_quote" MUST be an exact, verbatim substring of that entity's "text", "lines" text, "types", or "stats" shown below. Do not paraphrase quotes. Quote from one entry.
6. Each card must use a DIFFERENT core mechanic (no near-duplicate variations).
7. Risk levels: set "risk" to "safe", "odd", or "wild". Try to include one of each if the evidence supports it.
8. Name who holds or triggers each resource ("actor": "player", "ally", or "enemy") and who equips or uses each piece ("used_by": "player" or "ally").
9. Treat the word "instead" as a strict replacement: if text says "X instead of Y", then Y no longer happens — never assume you get both.
10. Respect equipment and support rules:
    - Per wearer ("used_by"), at most 1 body, 1 helmet, 1 gloves, 1 boots, 1 belt, 1 amulet, and 2 rings. Do not pair a two-handed weapon with an incompatible off-hand on the same wearer.
    - Every support gem in "pieces" MUST include "on": "<skill uid>" naming the skill in "pieces" it supports, match that skill's "used_by", and fit that skill (check its requires/excludes against the skill's types).
    - Never include ascendancy nodes from any ascendancy other than {asc}.
11. Write in simple, clear English for a non-native English reader. Use short sentences and plain words.
12. "cheapest_test" must be a quick in-game check doable in a few minutes AND must state what exact result kills (disproves) the idea.
14. Before you return a card, read every text line of every piece in it and look for a rule that forbids the idea ("cannot", "only", "while", a limit, a cooldown). If one line breaks the idea, drop the card. If a line is unclear, make it the "biggest_doubt".
13. "biggest_doubt" must name the single mechanical question most likely to fail in game.

# Required Output Schema
```json
[
  {{
    "title": "Short plain-English build idea title",
    "risk": "safe | odd | wild",
    "summary": "One short sentence explaining the core interaction.",
    "pieces": [
      {{"uid": "{seed}", "used_by": "player"}},
      {{"uid": "<pack entity uid>", "used_by": "player | ally"}},
      {{"uid": "<support uid if used>", "used_by": "player | ally", "on": "<skill uid in pieces>"}}
    ],
    "chain": [
      {{
        "from": "<uid A>",
        "to": "<uid B>",
        "type": "feed | fix | scale | transfer | grants",
        "actor": "player | ally | enemy",
        "from_quote": "<exact verbatim substring from A text/types/stats>",
        "to_quote": "<exact verbatim substring from B text/types/stats>",
        "why": "Plain-English explanation of how A connects to B."
      }}
    ],
    "assumptions": [
      "One mechanical assumption that must hold in game"
    ],
    "biggest_doubt": "The riskiest assumption that could break this idea.",
    "cheapest_test": "A 2-minute test in game, and the exact result that kills the idea."
  }}
]
```

# Evidence Pack
## Entities ({len(entities)})
"""

    entity_blocks = [_format_entity(e) for e in entities]
    entities_text = "\n".join(entity_blocks)

    # Include top candidate chains while keeping total prompt comfortably under 115,000 chars.
    max_total = 115000
    chains_header = f"\n\n## Connected Chains (top suggestions from {len(chains)} total)\n"
    chain_blocks: list[str] = []
    cur_len = len(header) + len(entities_text) + len(chains_header)
    for idx, ch in enumerate(chains[:45], start=1):
        blk = _format_chain(ch, idx)
        if cur_len + len(blk) + 1 > max_total:
            break
        chain_blocks.append(blk)
        cur_len += len(blk) + 1

    if chain_blocks:
        return header + entities_text + chains_header + "\n".join(chain_blocks) + "\n"
    return header + entities_text + "\n"
