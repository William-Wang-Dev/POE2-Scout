"""Card validation and fenced-JSON parsing for poe2-scout."""

from __future__ import annotations

import functools
import json
import pathlib
import re
from collections import Counter, defaultdict, deque
from typing import Any, Mapping, Sequence

from scout.facts import (
    ELEMENTAL_AILMENT_RESOURCES,
    Fact,
    _find_resources,
    extract_facts,
    is_combat_charge,
)
from scout.evidence import verified
from scout.support import (
    can_wield_two_hand_in_one_hand,
    companion_restrictions,
    equipment_granted_skill_names,
    granted_skill_names,
    is_two_handed_weapon,
    offhand_slot,
    quote_is_verbatim,
    skill_is_melee_warcry_or_mark,
    skill_requires_two_handed,
    support_fit_reason,
    two_hand_offhand_compatible,
    weapon_is_non_talisman_melee_martial,
)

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

_ROOT = pathlib.Path(__file__).resolve().parent.parent
_FENCED_JSON_RE = re.compile(r"```(?:json)?\s*([\s\S]*?)\s*```", re.I)

# Limits on active effects (e.g. one storm or totem) do not limit gem copies.
_COPY_LIMIT_RE = re.compile(
    r"\b(?:only (?:equip|socket|use|have) (?:one|1) copy of this (?:skill|gem)"
    r"|(?:only|limited to) (?:one|1) copy of this (?:skill|gem)"
    r"|only (?:equip|socket|have) (?:one|1) of this skill gem"
    r"|(?:only|limited to) (?:one|1) (?:active )?skill gem of (?:this|each) type"
    r"|cannot (?:equip|socket|use|have) (?:more than (?:one|1)|multiple) cop(?:y|ies) of this (?:skill|gem))\b",
    re.I,
)

# Lockout patterns
_SKILL_LOCKOUT_RE = re.compile(
    r"\bcannot\s+(?:gain|generate|recover|build\s+up|accumulate)\s+([^.,;]+?)\s+"
    r"while\s+(?:using\s+this\s+skill|this\s+skill\s+is\s+active)\b",
    re.I,
)
_STATE_LOCKOUT_RE = re.compile(
    r"\bcannot\s+(?:gain|generate|recover|build\s+up|accumulate)\s+([^.,;]+?)\s+while\s+([^.,;]+)",
    re.I,
)
_SUPPORT_NO_GENERATE_RE = re.compile(
    r"\b(?:cannot(?:\s+themselves)?|unable\s+to|prevent(?:s|ing)?\s+(?:it|them)\s+from)\s+"
    r"(?:gain(?:ing)?|generat(?:e|ing))\s+([^.,;]+)",
    re.I,
)
_SUPPORT_NO_INFLICT_RE = re.compile(
    r"\b(?:cannot(?:\s+themselves)?|unable\s+to|prevent(?:s|ing)?\s+(?:it|them)\s+from)\s+"
    r"(?:inflict(?:ing)?|apply(?:ing)?|break(?:ing)?|caus(?:e|ing)|build(?:ing)?\s+up)\s+([^.,;]+)",
    re.I,
)
_SUPPORT_NO_CONSUME_RE = re.compile(
    r"\b(?:cannot(?:\s+themselves)?|unable\s+to|prevent(?:s|ing)?\s+(?:it|them)\s+from)\s+"
    r"(?:consum(?:e|ing)|spend(?:ing)?)\s+([^.,;]+)",
    re.I,
)

# Hard usage condition patterns
_HARD_BLOCK_RE = re.compile(r"\bcannot\s+be\s+used\s+until\s+you\s+have\s+blocked\b", re.I)
_HARD_COMBO_RE = re.compile(
    r"\bcannot\s+be\s+used\s+until\s+enough\s+combo\b|\brequires\s+\d+\s+combo\s+to\s+use\b",
    re.I,
)
_HARD_MINION_RE = re.compile(r"\bonly\s+takes\s+effect\s+if\s+you\s+have\s+a\s+minion\b", re.I)
_HARD_CAN_ONLY_RES_RE = re.compile(
    r"(?<!skills which )\bcan\s+only\s+be\s+used\s+(?:while|when|if)\s+([^.,;]+)",
    re.I,
)
_HARD_REQUIRES_TO_USE_RE = re.compile(
    r"\brequires\s+(?:at\s+least\s+(?:one|\d+)\s+|\d+\s+|a\s+|maximum\s+)?([^.,;]+?)\s+to\s+use\b",
    re.I,
)
_HARD_GAIN_REQ_RE = re.compile(r"\bgain\s+an?\s+([\w\s]{1,24}?)\s+requirement\b", re.I)
_HARD_SPEND_LIFE_RE = re.compile(r"\bwhen\s+you\s+spend\s+life\s+on\s+skills\b", re.I)
_SELF_PAY_HIT_RE = re.compile(r"\bbuild\s+\w+\s+when\s+hitting\b", re.I)
_PAYS_LIFE_COST_RE = re.compile(
    r"\bcost(?:s)?\s+life\b|\bspend\s+life\b|\blife\s+instead\s+of\s+mana\b|\bsacrifice\s+[^.,;]*life\b",
    re.I,
)
_PAYS_BLOCK_RE = re.compile(r"\bchance\s+to\s+block\b|\bblock\s+all\b|\bblocked\b|\bblocking\b", re.I)
_BEHAVIORAL_COND_RE = re.compile(
    r"(?<!skills which )\b(?:"
    r"can\s+only\s+be\s+used\s+after\s+you\s+have\s+moved|"
    r"cannot\s+be\s+used\s+unless\s+you\s+have\s+been\s+stationary|"
    r"require\s+you\s+to\s+have\s+travelled|"
    r"cannot\s+be\s+used\s+while\s+energy\s+shield\s+is\s+full"
    r")\b",
    re.I,
)
_NO_BODY_ARMOUR_RE = re.compile(r"\bcan(?:'t|not)\s+use\s+body\s+armour\b", re.I)
_NO_MINION_SUPPORT_RE = re.compile(r"\bcannot\s+support\s+skills\s+used\s+by\s+minions\b", re.I)
_USE_YOURSELF_RE = re.compile(r"\byou\s+use\s+(?:or\s+trigger\s+)?yourself\b", re.I)
_CATCH_WARN_RE = re.compile(
    r"\b(?:deal\s+no\s+\w+\s+damage|cannot\s+evade|cannot\s+block|"
    r"cannot\s+(?:recover|regenerate)\s+(?:life|mana|energy\s+shield)|"
    r"cannot\s+have\s+energy\s+shield|"
    r"you\s+take\s+(?:\(\d+-\d+\)|\d+)%\s+of\s+damage\s+from\s+blocked\s+hits|"
    r"no\s+(?:life|mana|energy\s+shield)\s+regeneration)\b",
    re.I,
)


@functools.lru_cache(maxsize=1)
def _load_default_catalog() -> tuple[dict[str, Mapping[str, Any]], frozenset[str]]:
    path = _ROOT / "data" / "entities.json"
    if not path.is_file():
        return ({}, frozenset())
    raw = json.loads(path.read_text(encoding="utf-8"))
    by_uid: dict[str, Mapping[str, Any]] = {}
    for ent in raw:
        if isinstance(ent, Mapping) and isinstance(ent.get("uid"), str):
            by_uid[ent["uid"]] = ent
    equip_granted = frozenset(equipment_granted_skill_names(raw))
    return (by_uid, equip_granted)


def load_entity_catalog(
    pack: Mapping[str, Any],
    entities: Sequence[Mapping[str, Any]] | None = None,
) -> tuple[dict[str, Mapping[str, Any]], frozenset[str]]:
    """Build combined entity lookup (database catalog overlaid with pack entities)."""
    if entities is not None:
        by_uid: dict[str, Mapping[str, Any]] = {}
        for ent in entities:
            if isinstance(ent, Mapping) and isinstance(ent.get("uid"), str):
                by_uid[ent["uid"]] = ent
        equip_granted = set(equipment_granted_skill_names(entities))
    else:
        default_by_uid, default_equip = _load_default_catalog()
        by_uid = dict(default_by_uid)
        equip_granted = set(default_equip)

    pack_entities = pack.get("entities") or ()
    for ent in pack_entities:
        if isinstance(ent, Mapping) and isinstance(ent.get("uid"), str):
            by_uid[ent["uid"]] = ent
            if str(ent.get("kind", "")).startswith("unique:"):
                equip_granted.update(granted_skill_names(ent))

    return (by_uid, frozenset(equip_granted))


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


def _resources_match(res_a: str, res_b: str) -> bool:
    if res_a == res_b:
        return True
    if res_a == "charge" and is_combat_charge(res_b):
        return True
    if res_b == "charge" and is_combat_charge(res_a):
        return True
    if res_a == "elemental_ailment" and res_b in ELEMENTAL_AILMENT_RESOURCES:
        return True
    if res_b == "elemental_ailment" and res_a in ELEMENTAL_AILMENT_RESOURCES:
        return True
    return False


def _piece_produces(facts: Sequence[Fact], resource: str, *, actor: str | None = None) -> bool:
    for f in facts:
        if f.op not in ("produce", "inflict", "share"):
            continue
        if actor is not None and f.actor != actor and f.actor != "enemy":
            continue
        if _resources_match(f.resource, resource):
            return True
    return False


def _piece_consumes(facts: Sequence[Fact], resource: str) -> bool:
    return any(f.op == "consume" and _resources_match(f.resource, resource) for f in facts)


def _check_single_card(
    card: Any,
    by_uid: Mapping[str, Mapping[str, Any]],
    seed_uid: str,
    asc_name: str,
    equip_granted_names: frozenset[str],
) -> tuple[list[str], list[str]]:
    errors: list[str] = []
    warnings: list[str] = []

    def warn(msg: str) -> None:
        if msg not in warnings:
            warnings.append(msg)

    if not isinstance(card, dict):
        return (["Card must be a JSON object."], [])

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

    skill_copies = Counter()
    piece_uids: set[str] = set()
    wearers_by_uid: dict[str, set[str]] = defaultdict(set)
    slot_counts: Counter[tuple[str, str]] = Counter()
    resolved_pieces: list[tuple[str, str, Mapping[str, Any], Mapping[str, Any]]] = []
    supports_in_pieces: list[tuple[str, str, Mapping[str, Any], Mapping[str, Any]]] = []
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
        wearers_by_uid[uid].add(used_by)
        ent = by_uid.get(uid)
        if ent is None:
            errors.append(f"Unknown piece uid not in database: {uid!r}.")
            if uid.startswith("asc:") and expected_asc_kind and not uid.startswith(expected_asc_kind + "/"):
                errors.append(f"Foreign ascendancy piece {uid!r}; expected ascendancy {asc_name!r}.")
            continue

        kind = str(ent.get("kind", ""))
        if kind.startswith("asc:") and expected_asc_kind and kind != expected_asc_kind:
            errors.append(f"Foreign ascendancy piece {uid!r} ({kind}); expected {expected_asc_kind}.")

        resolved_pieces.append((uid, used_by, piece, ent))
        if kind.startswith("skill:"):
            key = (used_by, ent.get("id") or uid)
            skill_copies[key] += 1
            if skill_copies[key] == 2:
                evidence = next((line for line in ent.get("text", []) if _COPY_LIMIT_RE.search(line)), None)
                limit = ent.get("max_copies") == 1 or any(
                    line in ("max_skill_gem_copies=1", "maximum_copies_of_this_gem=1")
                    for line in ent.get("stats", []))
                message = f"Second copy of active skill {uid!r} for {used_by}."
                if evidence or limit:
                    errors.append(f"{message} {evidence or 'Gem copy limit is 1.'}")
                else:
                    warn(f"{message} No explicit gem copy limit found. Verify in game.")
        if kind in SLOT_LIMITS:
            slot_counts[(used_by, kind)] += 1
        elif kind.startswith("support:"):
            supports_in_pieces.append((uid, used_by, piece, ent))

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

    # Check "Can't use Body Armour" per wearer
    for wearer in VALID_WEARERS:
        for uid, w, _, ent in resolved_pieces:
            if w != wearer:
                continue
            for line in ent.get("text") or ():
                if isinstance(line, str) and _NO_BODY_ARMOUR_RE.search(line):
                    if slot_counts.get((wearer, "unique:body"), 0) > 0:
                        errors.append(
                            f"Body armour forbidden for {wearer} by {uid!r}: {line!r}."
                        )

    # Two-hand plus off-hand check per wearer
    for wearer in sorted(VALID_WEARERS):
        w_pieces = [(u, p, e) for u, w, p, e in resolved_pieces if w == wearer]
        has_one_hand_rule = any(can_wield_two_hand_in_one_hand(e) for _, _, e in w_pieces)
        two_hand_items: list[tuple[str, Mapping[str, Any], str]] = []
        offhand_items: list[tuple[str, Mapping[str, Any], str]] = []
        has_one_hand_weapon = False

        for u, _, e in w_pieces:
            is_2h, cat = is_two_handed_weapon(e)
            if is_2h:
                two_hand_items.append((u, e, cat))
            elif str(e.get("kind", "")).startswith("unique:"):
                oh = offhand_slot(e)
                if oh:
                    offhand_items.append((u, e, oh))
                elif str(e.get("kind", "")).split(":", 1)[1] in (
                    "mace", "sword", "axe", "spear", "dagger", "claw", "flail", "wand"
                ):
                    has_one_hand_weapon = True

        for w_uid, w_ent, w_cat in two_hand_items:
            w_text = [t for t in (w_ent.get("text") or ()) if isinstance(t, str) and t.strip()]
            base_quote = w_text[0] if w_text else w_cat
            for o_uid, o_ent, o_slot in offhand_items:
                if not two_hand_offhand_compatible(w_cat, o_slot, has_one_hand_rule=has_one_hand_rule):
                    errors.append(
                        f"Two-hand plus off-hand conflict for {wearer}: {w_uid!r} "
                        f"({w_cat}, {base_quote!r}) cannot be paired with {o_uid!r} ({o_slot})."
                    )

        # Skills requiring exclusively two-handed weapons paired with incompatible off-hand
        if offhand_items and not has_one_hand_weapon and not two_hand_items:
            for u, _, e in w_pieces:
                req_2h, cats = skill_requires_two_handed(e)
                if not req_2h:
                    continue
                weap_list = ", ".join(e.get("weapons") or ())
                for o_uid, _, o_slot in offhand_items:
                    if not any(
                        two_hand_offhand_compatible(c, o_slot, has_one_hand_rule=has_one_hand_rule)
                        for c in cats
                    ):
                        errors.append(
                            f"Two-hand skill plus off-hand conflict for {wearer}: {u!r} "
                            f"(weapons: {weap_list!r}) cannot be paired with {o_uid!r} ({o_slot})."
                        )

    # Support 'on' and fit checks
    supports_by_skill: dict[str, list[tuple[str, str, Mapping[str, Any]]]] = defaultdict(list)
    has_companion_or_minion_skill = any(
        bool({"Companion", "CreatesCompanion", "Minion", "CreatesMinion"} & set(e.get("types") or ()))
        for _, _, _, e in resolved_pieces
    )
    for sup_uid, sup_wearer, sup_piece, sup_ent in supports_in_pieces:
        target_uid = sup_piece.get("on")
        if not isinstance(target_uid, str) or not target_uid.strip():
            errors.append(
                f"Support {sup_uid!r} is missing required 'on' field naming the skill uid it sits on."
            )
            continue
        target_uid = target_uid.strip()
        if target_uid not in piece_uids:
            errors.append(
                f"Support {sup_uid!r} targets skill {target_uid!r} via 'on', which is not listed in pieces."
            )
            continue
        target_ent = by_uid.get(target_uid)
        if target_ent is None:
            errors.append(
                f"Support {sup_uid!r} targets unknown skill {target_uid!r} via 'on'."
            )
            continue
        if not str(target_ent.get("kind", "")).startswith("skill:"):
            errors.append(
                f"Support {sup_uid!r} targets {target_uid!r} ({target_ent.get('kind')}), which is not a skill."
            )
            continue
        if sup_wearer not in wearers_by_uid.get(target_uid, set()):
            errors.append(
                f"Support {sup_uid!r} (used_by={sup_wearer!r}) does not match wearer of target skill {target_uid!r}."
            )
        reason = support_fit_reason(sup_ent, target_ent)
        if reason is not None:
            errors.append(f"Support {sup_uid!r} does not fit skill {target_uid!r}: {reason}.")
        supports_by_skill[target_uid].append((sup_uid, sup_wearer, sup_ent))

        if sup_wearer == "ally":
            for line in sup_ent.get("text") or ():
                if not isinstance(line, str):
                    continue
                if _NO_MINION_SUPPORT_RE.search(line) and has_companion_or_minion_skill:
                    errors.append(
                        f"Support {sup_uid!r} cannot support ally/minion skill {target_uid!r}: {line!r}."
                    )
                    break
                if _USE_YOURSELF_RE.search(line) or "UsedByProxy" in (sup_ent.get("excludes") or ()):
                    warn(
                        f"Support {sup_uid!r} on ally skill {target_uid!r} may not work for proxies/allies: {line!r}."
                    )
                    break

    # Chain edges
    raw_chain = card.get("chain")
    if not isinstance(raw_chain, list):
        errors.append("Field 'chain' must be a list of edges.")
        raw_chain = []

    adj: dict[str, set[str]] = defaultdict(set)
    valid_edges: list[Mapping[str, Any]] = []
    card_item_granted_uids: set[str] = set()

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
                valid_edges.append(edge)
                if (
                    etype == "grants"
                    and from_ent is not None
                    and str(from_ent.get("kind", "")).startswith("unique:")
                ):
                    card_item_granted_uids.add(to)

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

    # Companion / ally equipment & skill restrictions derived verbatim from card pieces
    comp_rules: dict[str, tuple[str, str]] = {}
    card_item_granted_names: set[str] = set()
    for uid, _, _, ent in resolved_pieces:
        if str(ent.get("kind", "")).startswith("unique:"):
            card_item_granted_names.update(granted_skill_names(ent))
        for rkey, quote in companion_restrictions(ent).items():
            comp_rules.setdefault(rkey, (uid, quote))

    if comp_rules:
        no_eq = comp_rules.get("no_equipment_skills")
        melee_only = comp_rules.get("melee_warcry_mark_only")
        weap_only = comp_rules.get("non_talisman_melee_weapons")

        for uid, used_by, _, ent in resolved_pieces:
            if used_by != "ally":
                continue
            kind = str(ent.get("kind", ""))
            sname = str(ent.get("name", "")).strip().lower()
            types = set(ent.get("types") or ())

            if kind.startswith("skill:"):
                if no_eq is not None:
                    is_equip_skill = (
                        uid in card_item_granted_uids
                        or (
                            kind == "skill:other"
                            and (
                                sname in card_item_granted_names
                                or sname in equip_granted_names
                                or "OnlyGrantedFromOffhand" in types
                            )
                        )
                    )
                    if is_equip_skill:
                        src_uid, quote = no_eq
                        errors.append(
                            f"Ally cannot use equipment-granted skill {uid!r} "
                            f"(restricted by {src_uid!r}: {quote!r})."
                        )
                if melee_only is not None and not skill_is_melee_warcry_or_mark(ent):
                    src_uid, quote = melee_only
                    errors.append(
                        f"Ally cannot use non-melee skill {uid!r} "
                        f"(restricted by {src_uid!r}: {quote!r})."
                    )
            elif kind.startswith("unique:") and weap_only is not None:
                if not weapon_is_non_talisman_melee_martial(ent):
                    src_uid, quote = weap_only
                    errors.append(
                        f"Ally cannot equip non-melee/talisman weapon {uid!r} ({kind}) "
                        f"(restricted by {src_uid!r}: {quote!r})."
                    )

    # Precompute extracted facts per resolved piece
    facts_by_uid: dict[str, list[Fact]] = {}
    for uid, _, _, ent in resolved_pieces:
        if uid not in facts_by_uid:
            facts_by_uid[uid] = extract_facts(ent)

    # Lockout checks ("cannot gain X while" / support generation/inflict/consume lockouts)
    _check_lockouts(
        resolved_pieces=resolved_pieces,
        supports_by_skill=supports_by_skill,
        valid_edges=valid_edges,
        facts_by_uid=facts_by_uid,
        errors=errors,
        warn=warn,
    )

    # Hard usage condition checks
    _check_hard_usage_conditions(
        resolved_pieces=resolved_pieces,
        facts_by_uid=facts_by_uid,
        errors=errors,
        warn=warn,
    )

    # Worth-thinking-about catch warnings (never reject for lack of popularity)
    for uid, _, _, ent in resolved_pieces:
        for line in ent.get("text") or ():
            if isinstance(line, str) and _CATCH_WARN_RE.search(line):
                warn(f"Drawback on {uid!r} to verify: {line!r}.")

    return (errors, warnings)


def _check_lockouts(
    *,
    resolved_pieces: Sequence[tuple[str, str, Mapping[str, Any], Mapping[str, Any]]],
    supports_by_skill: Mapping[str, Sequence[tuple[str, str, Mapping[str, Any]]]],
    valid_edges: Sequence[Mapping[str, Any]],
    facts_by_uid: Mapping[str, Sequence[Fact]],
    errors: list[str],
    warn: Any,
) -> None:
    # Active non-companion skills per wearer
    skills_by_wearer: dict[str, list[tuple[str, Mapping[str, Any]]]] = defaultdict(list)
    for uid, used_by, _, ent in resolved_pieces:
        if str(ent.get("kind", "")).startswith("skill:"):
            skills_by_wearer[used_by].append((uid, ent))

    # 1. Skill-level "cannot gain X while using this Skill" lockouts
    for uid, used_by, _, ent in resolved_pieces:
        if not str(ent.get("kind", "")).startswith("skill:"):
            continue
        for line in ent.get("text") or ():
            if not isinstance(line, str):
                continue
            m = _SKILL_LOCKOUT_RE.search(line)
            if not m:
                continue
            locked_resources = _find_resources(m.group(1))
            if not locked_resources:
                continue

            # Other usable skills on the SAME wearer that could generate the resource outside `uid`
            other_wearer_skills = [
                (suid, sent)
                for suid, sent in skills_by_wearer.get(used_by, ())
                if suid != uid
                and not ({"Companion", "CreatesCompanion", "Minion", "CreatesMinion"} & set(sent.get("types") or ()))
            ]

            blocked_this_line = False
            for lres in locked_resources:
                # 1a. A support directly `on` this skill tries to produce lres for the same actor
                for sup_uid, sup_wearer, _ in supports_by_skill.get(uid, ()):
                    if sup_wearer != used_by:
                        continue
                    if _piece_produces(facts_by_uid.get(sup_uid, ()), lres, actor=used_by):
                        errors.append(
                            f"Lockout blocks loop on {uid!r} ({used_by}): support {sup_uid!r} "
                            f"produces {lres} during {uid!r}, forbidden by {line!r}."
                        )
                        blocked_this_line = True

                # 1b. Chain edge claims `uid` triggers a same-actor generator of lres,
                # OR a non-skill same-actor generator feeds lres into `uid` with no other skill on `used_by`.
                for edge in valid_edges:
                    if edge.get("actor") != used_by:
                        continue
                    fr, to = str(edge.get("from", "")), str(edge.get("to", ""))
                    if fr == uid and to != uid:
                        # Edge from locked skill -> generator piece
                        to_ent = next((e for u, w, _, e in resolved_pieces if u == to and w == used_by), None)
                        if to_ent is not None and not str(to_ent.get("kind", "")).startswith("skill:"):
                            if _piece_produces(facts_by_uid.get(to, ()), lres, actor=used_by):
                                errors.append(
                                    f"Lockout blocks loop on {uid!r} ({used_by}): chain gains {lres} "
                                    f"via {to!r} during {uid!r}, forbidden by {line!r}."
                                )
                                blocked_this_line = True
                    elif to == uid and fr != uid:
                        fr_ent = next((e for u, w, _, e in resolved_pieces if u == fr and w == used_by), None)
                        if fr_ent is not None and not str(fr_ent.get("kind", "")).startswith("skill:"):
                            if _piece_produces(facts_by_uid.get(fr, ()), lres, actor=used_by):
                                if not other_wearer_skills:
                                    errors.append(
                                        f"Lockout blocks loop on {uid!r} ({used_by}): {fr!r} must supply "
                                        f"{lres} during {uid!r} with no other {used_by} skill, forbidden by {line!r}."
                                    )
                                    blocked_this_line = True

            if not blocked_this_line:
                warn(f"Lockout on {uid!r} ({used_by}): {line!r} (must generate resource outside this skill).")

    # 2. Support-level lockouts ("cannot generate X", "cannot inflict X", "cannot consume X")
    for target_uid, sups in supports_by_skill.items():
        target_facts = facts_by_uid.get(target_uid, ())
        for sup_uid, sup_wearer, sup_ent in sups:
            for line in sup_ent.get("text") or ():
                if not isinstance(line, str):
                    continue

                # 2a. Support forbids generating a resource on target skill
                mg = _SUPPORT_NO_GENERATE_RE.search(line)
                if mg:
                    for lres in _find_resources(mg.group(1)):
                        target_makes = _piece_produces(target_facts, lres, actor=sup_wearer)
                        other_sup_makes = any(
                            ouid != sup_uid and _piece_produces(facts_by_uid.get(ouid, ()), lres, actor=sup_wearer)
                            for ouid, ow, _ in sups
                            if ow == sup_wearer
                        )
                        edge_claims = any(
                            e.get("from") == target_uid
                            and e.get("actor") == sup_wearer
                            and e.get("type") in ("feed", "transfer")
                            and any(_resources_match(r, lres) for r in _find_resources(str(e.get("from_quote", ""))))
                            for e in valid_edges
                        )
                        if target_makes or other_sup_makes or edge_claims:
                            errors.append(
                                f"Lockout blocks loop on {target_uid!r}: support {sup_uid!r} "
                                f"forbids generating {lres} ({line!r})."
                            )

                # 2b. Support forbids inflicting an enemy debuff on target skill
                mi = _SUPPORT_NO_INFLICT_RE.search(line)
                if mi:
                    for lres in _find_resources(mi.group(1)):
                        edge_claims = any(
                            e.get("from") == target_uid
                            and e.get("type") in ("feed", "fix", "scale")
                            and any(_resources_match(r, lres) for r in _find_resources(str(e.get("from_quote", ""))))
                            and any(_resources_match(r, lres) for r in _find_resources(str(e.get("to_quote", ""))))
                            for e in valid_edges
                        )
                        if edge_claims:
                            errors.append(
                                f"Lockout blocks loop on {target_uid!r}: support {sup_uid!r} "
                                f"forbids inflicting {lres} ({line!r})."
                            )

                # 2c. Support forbids consuming a resource on target skill
                mc = _SUPPORT_NO_CONSUME_RE.search(line)
                if mc:
                    for lres in _find_resources(mc.group(1)):
                        if _piece_consumes(target_facts, lres):
                            errors.append(
                                f"Lockout blocks loop on {target_uid!r}: support {sup_uid!r} "
                                f"forbids consuming {lres} ({line!r})."
                            )

    # 3. Non-skill state lockouts (e.g. "Invocation Skills cannot gain Energy while Triggering Spells")
    for uid, used_by, _, ent in resolved_pieces:
        kind = str(ent.get("kind", ""))
        if kind.startswith("skill:") or kind.startswith("support:"):
            continue
        for line in ent.get("text") or ():
            if not isinstance(line, str):
                continue
            ms = _STATE_LOCKOUT_RE.search(line)
            if not ms:
                continue
            locked_res = _find_resources(ms.group(1))
            if not locked_res:
                continue
            warn(f"Lockout on {uid!r}: {line!r}.")


def _check_hard_usage_conditions(
    *,
    resolved_pieces: Sequence[tuple[str, str, Mapping[str, Any], Mapping[str, Any]]],
    facts_by_uid: Mapping[str, Sequence[Fact]],
    errors: list[str],
    warn: Any,
) -> None:
    def _card_pays_resource(resource: str, exclude_uid: str) -> bool:
        for u, _, _, e in resolved_pieces:
            if u == exclude_uid:
                continue
            kind = str(e.get("kind", ""))
            types = set(e.get("types") or ())
            if resource == "block":
                if kind == "unique:shield" or "ActiveBlock" in types or "ShieldSkill" in types:
                    return True
                if any(isinstance(t, str) and _PAYS_BLOCK_RE.search(t) for t in (e.get("text") or ())):
                    return True
            if resource == "minion":
                if types & {"CreatesMinion", "Minion", "CreatesCompanion", "Companion", "CreatesSkeletonMinion", "CreatesUndeadMinion", "CreatesDemonMinion"}:
                    return True
            if resource == "combo":
                if "ComboStacking" in types:
                    return True
            if resource == "life_cost":
                if any(isinstance(t, str) and _PAYS_LIFE_COST_RE.search(t) for t in (e.get("text") or ())):
                    return True
            if _piece_produces(facts_by_uid.get(u, ()), resource):
                return True
        return False

    for uid, _, _, ent in resolved_pieces:
        for line in ent.get("text") or ():
            if not isinstance(line, str) or not line.strip():
                continue

            if _BEHAVIORAL_COND_RE.search(line):
                warn(f"Usage condition on {uid!r} to verify in game: {line!r}.")
                continue

            if _HARD_BLOCK_RE.search(line):
                if not _card_pays_resource("block", uid):
                    errors.append(
                        f"Unpaid hard usage condition on {uid!r} (needs a piece that provides Block): {line!r}."
                    )
                continue

            if _HARD_COMBO_RE.search(line):
                if not _card_pays_resource("combo", uid):
                    errors.append(
                        f"Unpaid hard usage condition on {uid!r} (needs a piece that builds Combo): {line!r}."
                    )
                continue

            if _HARD_MINION_RE.search(line):
                if not _card_pays_resource("minion", uid):
                    errors.append(
                        f"Unpaid hard usage condition on {uid!r} (needs a Minion source): {line!r}."
                    )
                continue

            if _HARD_GAIN_REQ_RE.search(line):
                if _SELF_PAY_HIT_RE.search(line):
                    continue
                if _HARD_SPEND_LIFE_RE.search(line):
                    if not (_card_pays_resource("life_cost", uid) or _card_pays_resource("glory", uid)):
                        errors.append(
                            f"Unpaid hard usage condition on {uid!r} "
                            f"(needs a piece that spends Life on skills or generates Glory): {line!r}."
                        )
                    continue
                mg = _HARD_GAIN_REQ_RE.search(line)
                if mg:
                    req_res = _find_resources(mg.group(1))
                    unpaid = [r for r in req_res if not _card_pays_resource(r, uid)]
                    if unpaid:
                        errors.append(
                            f"Unpaid hard usage condition on {uid!r} "
                            f"(needs {', '.join(unpaid)}): {line!r}."
                        )
                continue

            mc = _HARD_CAN_ONLY_RES_RE.search(line)
            if mc:
                req_res = _find_resources(mc.group(1))
                unpaid = [r for r in req_res if not _card_pays_resource(r, uid)]
                if unpaid:
                    errors.append(
                        f"Unpaid hard usage condition on {uid!r} "
                        f"(needs {', '.join(unpaid)}): {line!r}."
                    )
                continue

            mr = _HARD_REQUIRES_TO_USE_RE.search(line)
            if mr:
                req_text = mr.group(1)
                if re.search(r"\bno\b", req_text, re.I):
                    continue
                req_res = _find_resources(req_text)
                unpaid = [r for r in req_res if not _card_pays_resource(r, uid)]
                if unpaid:
                    errors.append(
                        f"Unpaid hard usage condition on {uid!r} "
                        f"(needs {', '.join(unpaid)}): {line!r}."
                    )


def check_cards(
    cards: Sequence[Any],
    pack: Mapping[str, Any],
    entities: Sequence[Mapping[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """Validate candidate build cards against the evidence pack and full entity database."""
    by_uid, equip_granted_names = load_entity_catalog(pack, entities=entities)

    seed_uid = str(pack.get("seed") or "")
    asc_name = str(pack.get("ascendancy") or "")

    if not isinstance(cards, (list, tuple)):
        return [{
            "card": cards,
            "ok": False,
            "errors": ["Cards input must be a list."],
            "warnings": [],
        }]

    results: list[dict[str, Any]] = []
    for card in cards:
        errs, warns = _check_single_card(card, by_uid, seed_uid, asc_name, equip_granted_names)
        measured = not errs and verified(card, pack)
        results.append({
            "measured": measured,
            "measurement": "MEASURED" if measured else "UNMEASURED",
            "card": card,
            "ok": len(errs) == 0,
            "errors": errs,
            "warnings": warns,
        })
    return results
