"""Card validation and fenced-JSON parsing for poe2-scout."""

from __future__ import annotations

import json
import re
from collections import Counter, defaultdict, deque
from typing import Any, Mapping, Sequence

from scout.support import quote_is_verbatim, support_fits_skill

VALID_RISKS = frozenset({"safe", "odd", "wild"})
VALID_WEARERS = frozenset({"player", "ally"})
VALID_EDGE_TYPES = frozenset({"feed", "fix", "scale", "transfer", "grants"})
VALID_ACTORS = frozenset({"player", "ally", "enemy"})

# Slot limits per wearer (used_by). Weapons are unlimited (weapon sets).
SLOT_LIMITS: dict[str, int] = {
    "unique:body": 1,
    "unique:helmet": 1,
    "unique:gloves": 1,
    "unique:boots": 1,
    "unique:belt": 1,
    "unique:amulet": 1,
    "unique:ring": 2,
}

_FENCED_JSON_RE = re.compile(r"```(?:json)?\s*([\s\S]*?)\s*```", re.I)


def parse_cards_text(raw: str) -> list[Any]:
    """Parse cards from raw JSON or raw LLM output containing a fenced JSON block."""
    text = raw.strip()
    if not text:
        return []

    def _unwrap(obj: Any) -> list[Any]:
        if isinstance(obj, list):
            return obj
        if isinstance(obj, dict):
            if isinstance(obj.get("cards"), list):
                return obj["cards"]
            return [obj]
        return [obj]

    # 1. Try direct JSON parse
    try:
        return _unwrap(json.loads(text))
    except json.JSONDecodeError:
        pass

    # 2. Try fenced code blocks (prefer blocks starting with [ or {)
    for m in _FENCED_JSON_RE.finditer(text):
        block = m.group(1).strip()
        if not block:
            continue
        try:
            return _unwrap(json.loads(block))
        except json.JSONDecodeError:
            continue

    # 3. Fallback: try outermost [...] slice
    start = text.find("[")
    end = text.rfind("]")
    if start != -1 and end > start:
        try:
            return _unwrap(json.loads(text[start : end + 1]))
        except json.JSONDecodeError:
            pass

    raise ValueError("Could not parse a JSON array of cards from input text.")


def _check_single_card(
    card: Any,
    by_uid: Mapping[str, Mapping[str, Any]],
    seed_uid: str,
    asc_name: str,
) -> list[str]:
    errors: list[str] = []
    if not isinstance(card, dict):
        return ["Card must be a JSON object."]

    # Required string fields
    for field in ("title", "summary", "biggest_doubt", "cheapest_test"):
        val = card.get(field)
        if not isinstance(val, str) or not val.strip():
            errors.append(f"Missing or empty required field: {field}.")

    risk = card.get("risk")
    if not isinstance(risk, str) or risk not in VALID_RISKS:
        errors.append(f"Invalid risk {risk!r}; expected one of {sorted(VALID_RISKS)}.")

    assumptions = card.get("assumptions")
    if (
        not isinstance(assumptions, list)
        or not assumptions
        or not all(isinstance(a, str) and a.strip() for a in assumptions)
    ):
        errors.append("Missing or invalid required field: assumptions must be a non-empty list of strings.")

    # Pieces
    raw_pieces = card.get("pieces")
    if not isinstance(raw_pieces, list) or not raw_pieces:
        errors.append("Field 'pieces' must be a non-empty list.")
        raw_pieces = []

    piece_uids: set[str] = set()
    slot_counts: Counter[tuple[str, str]] = Counter()
    skills_in_pieces: list[Mapping[str, Any]] = []
    supports_in_pieces: list[tuple[str, Mapping[str, Any]]] = []
    expected_asc_kind = f"asc:{asc_name}" if asc_name else ""

    for idx, piece in enumerate(raw_pieces):
        if not isinstance(piece, dict):
            errors.append(f"Piece #{idx} must be an object.")
            continue
        uid = piece.get("uid")
        used_by = piece.get("used_by")
        if not isinstance(uid, str) or not uid.strip():
            errors.append(f"Piece #{idx} missing valid uid.")
            continue
        if not isinstance(used_by, str) or used_by not in VALID_WEARERS:
            errors.append(f"Piece {uid!r} has invalid used_by {used_by!r}; expected 'player' or 'ally'.")
            used_by = "player"

        piece_uids.add(uid)
        ent = by_uid.get(uid)
        if ent is None:
            errors.append(f"Unknown piece uid not in pack: {uid!r}.")
            # Still check foreign ascendancy prefix if obvious
            if uid.startswith("asc:") and expected_asc_kind and not uid.startswith(expected_asc_kind + "/"):
                errors.append(f"Foreign ascendancy piece {uid!r}; expected ascendancy {asc_name!r}.")
            continue

        kind = str(ent.get("kind", ""))
        if kind.startswith("asc:") and expected_asc_kind and kind != expected_asc_kind:
            errors.append(f"Foreign ascendancy piece {uid!r} ({kind}); expected {expected_asc_kind}.")

        if kind in SLOT_LIMITS:
            slot_counts[(used_by, kind)] += 1
        elif kind.startswith("skill:"):
            skills_in_pieces.append(ent)
        elif kind.startswith("support:"):
            supports_in_pieces.append((uid, ent))

    # Seed must be included
    if seed_uid and seed_uid not in piece_uids:
        errors.append(f"Seed piece missing from pieces: {seed_uid!r}.")

    # Slot limits per wearer
    for (wearer, slot), count in sorted(slot_counts.items()):
        limit = SLOT_LIMITS[slot]
        if count > limit:
            errors.append(
                f"Slot limit exceeded for {wearer} on {slot}: {count} equipped (max {limit})."
            )

    # Support restrictions: every support must fit at least one skill in pieces
    for sup_uid, sup_ent in supports_in_pieces:
        if not any(support_fits_skill(sup_ent, sk) for sk in skills_in_pieces):
            errors.append(f"Support {sup_uid!r} does not fit any skill among pieces.")

    # Chain edges
    raw_chain = card.get("chain")
    if not isinstance(raw_chain, list):
        errors.append("Field 'chain' must be a list of edges.")
        raw_chain = []

    adj: dict[str, set[str]] = defaultdict(set)
    for idx, edge in enumerate(raw_chain):
        if not isinstance(edge, dict):
            errors.append(f"Chain edge #{idx} must be an object.")
            continue

        fr = edge.get("from")
        to = edge.get("to")
        etype = edge.get("type")
        actor = edge.get("actor")
        fq = edge.get("from_quote")
        tq = edge.get("to_quote")
        why = edge.get("why")

        if not isinstance(etype, str) or etype not in VALID_EDGE_TYPES:
            errors.append(f"Chain edge #{idx} has invalid type {etype!r}.")
        if not isinstance(actor, str) or actor not in VALID_ACTORS:
            errors.append(f"Chain edge #{idx} has invalid actor {actor!r}.")
        if not isinstance(why, str) or not why.strip():
            errors.append(f"Chain edge #{idx} missing non-empty 'why'.")

        from_ent = by_uid.get(fr) if isinstance(fr, str) else None
        to_ent = by_uid.get(to) if isinstance(to, str) else None

        if from_ent is None:
            errors.append(f"Chain edge #{idx} references unknown 'from' entity {fr!r}.")
        else:
            if not quote_is_verbatim(from_ent, fq if isinstance(fq, str) else ""):
                errors.append(f"Chain edge #{idx} from_quote not found verbatim in {fr!r}.")
            fk = str(from_ent.get("kind", ""))
            if fk.startswith("asc:") and expected_asc_kind and fk != expected_asc_kind:
                errors.append(f"Chain edge #{idx} uses foreign ascendancy {fr!r}.")

        if to_ent is None:
            errors.append(f"Chain edge #{idx} references unknown 'to' entity {to!r}.")
        else:
            if not quote_is_verbatim(to_ent, tq if isinstance(tq, str) else ""):
                errors.append(f"Chain edge #{idx} to_quote not found verbatim in {to!r}.")
            tk = str(to_ent.get("kind", ""))
            if tk.startswith("asc:") and expected_asc_kind and tk != expected_asc_kind:
                errors.append(f"Chain edge #{idx} uses foreign ascendancy {to!r}.")

        if isinstance(fr, str) and isinstance(to, str):
            if fr not in piece_uids:
                errors.append(f"Chain edge #{idx} 'from' entity {fr!r} is not listed in pieces.")
            if to not in piece_uids:
                errors.append(f"Chain edge #{idx} 'to' entity {to!r} is not listed in pieces.")
            if fr in piece_uids and to in piece_uids:
                adj[fr].add(to)
                adj[to].add(fr)

    # Connectivity: every piece must be connected to the seed through chain edges
    if seed_uid and seed_uid in piece_uids:
        visited: set[str] = {seed_uid}
        q: deque[str] = deque([seed_uid])
        while q:
            cur = q.popleft()
            for nxt in adj.get(cur, ()):
                if nxt not in visited:
                    visited.add(nxt)
                    q.append(nxt)
        disconnected = sorted(piece_uids - visited)
        if disconnected:
            errors.append(
                f"Pieces not connected to seed via chain: {', '.join(disconnected)}."
            )

    return errors


def check_cards(cards: Sequence[Any], pack: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Validate candidate build cards against the evidence pack."""
    entities = pack.get("entities") or ()
    by_uid: dict[str, Mapping[str, Any]] = {}
    for ent in entities:
        if isinstance(ent, Mapping) and isinstance(ent.get("uid"), str):
            by_uid[ent["uid"]] = ent

    seed_uid = str(pack.get("seed") or "")
    asc_name = str(pack.get("ascendancy") or "")

    if not isinstance(cards, (list, tuple)):
        return [{"card": cards, "ok": False, "errors": ["Cards input must be a list."]}]

    results: list[dict[str, Any]] = []
    for card in cards:
        errs = _check_single_card(card, by_uid, seed_uid, asc_name)
        results.append({"card": card, "ok": len(errs) == 0, "errors": errs})
    return results
