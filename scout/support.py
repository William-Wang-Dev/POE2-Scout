"""Support SkillType restriction evaluator and weapon compatibility rules."""

from __future__ import annotations

import re
from typing import Any, Mapping, Sequence

_LOGIC_OPS = {"OR", "AND", "NOT"}

# Mapping from unique:<slot> to weapon type names used in skills["weapons"].
_MAIN_WEAPON_SLOTS: dict[str, frozenset[str]] = {
    "mace": frozenset({"One Hand Mace", "Two Hand Mace"}),
    "sword": frozenset({"One Hand Sword", "Two Hand Sword"}),
    "axe": frozenset({"One Hand Axe", "Two Hand Axe"}),
    "bow": frozenset({"Bow"}),
    "crossbow": frozenset({"Crossbow"}),
    "spear": frozenset({"Spear"}),
    "staff": frozenset({"Staff"}),
    "dagger": frozenset({"Dagger"}),
    "talisman": frozenset({"Talisman"}),
    "claw": frozenset({"Claw"}),
    "flail": frozenset({"Flail"}),
    "wand": frozenset({"Wand"}),
}

_ONE_HAND_WEAPONS: frozenset[str] = frozenset({
    "One Hand Mace",
    "One Hand Sword",
    "One Hand Axe",
    "Dagger",
    "Spear",
    "Claw",
    "Flail",
    "Wand",
    "Sceptre",
    "None",
})

_OFFHAND_ONE_HAND_SLOTS: frozenset[str] = frozenset({"shield", "focus", "sceptre"})

_ROMAN_TIER_VALUES: dict[str, int] = {"I": 1, "II": 2, "III": 3, "IV": 4, "V": 5}
_TIER_SUFFIX_RE = re.compile(r"^(.*?)\s+(I|II|III|IV|V)$")


def eval_skill_type_expr(tokens: Sequence[str], skill_types: set[str] | frozenset[str]) -> bool:
    """Evaluate a SkillType restriction token list against a skill's types.

    Tokens are SkillType names in postfix order with OR / AND / NOT operators.
    Bare lists (or multiple values remaining on the stack) mean any-of (OR).
    """
    if not tokens:
        return False
    stack: list[bool] = []
    for tok in tokens:
        if tok == "NOT":
            if stack:
                stack.append(not stack.pop())
        elif tok == "AND":
            if len(stack) >= 2:
                b = stack.pop()
                a = stack.pop()
                stack.append(a and b)
        elif tok == "OR":
            if len(stack) >= 2:
                b = stack.pop()
                a = stack.pop()
                stack.append(a or b)
        else:
            stack.append(tok in skill_types)
    return any(stack)


def support_fits_skill(support: Mapping[str, Any], skill: Mapping[str, Any]) -> bool:
    """Return True if a support entity can legally support a skill entity."""
    if not str(skill.get("kind", "")).startswith("skill:"):
        return False
    skill_types = set(skill.get("types") or ())
    requires = support.get("requires") or ()
    excludes = support.get("excludes") or ()
    if requires and not eval_skill_type_expr(requires, skill_types):
        return False
    if excludes and eval_skill_type_expr(excludes, skill_types):
        return False
    return True


def weapon_fits_seed(entity: Mapping[str, Any], seed: Mapping[str, Any]) -> bool:
    """Return True if `entity` is weapon-compatible with `seed` for player use.

    Only restricts items/skills when `seed` itself has weapon restrictions.
    """
    seed_weapons = set(seed.get("weapons") or ())
    if not seed_weapons:
        return True

    kind = str(entity.get("kind", ""))
    if kind.startswith("skill:"):
        ent_weapons = set(entity.get("weapons") or ())
        if not ent_weapons:
            return True
        return not seed_weapons.isdisjoint(ent_weapons)

    if kind.startswith("unique:"):
        slot = kind.split(":", 1)[1]
        if slot in _MAIN_WEAPON_SLOTS:
            return not seed_weapons.isdisjoint(_MAIN_WEAPON_SLOTS[slot])
        if slot == "quiver":
            return "Bow" in seed_weapons
        if slot in _OFFHAND_ONE_HAND_SLOTS:
            return not seed_weapons.isdisjoint(_ONE_HAND_WEAPONS)
    return True


def parse_support_tier(name: str) -> tuple[str, int]:
    """Split a tiered support name like 'Example II' into ('Example', 2)."""
    m = _TIER_SUFFIX_RE.match(name or "")
    if not m:
        return (name or "", 0)
    return (m.group(1), _ROMAN_TIER_VALUES[m.group(2)])


def collapse_support_tiers(entities: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
    """Collapse tiered supports (I/II/III/...) to only the highest tier."""
    best_tier: dict[tuple[str, str], tuple[int, str]] = {}
    for ent in entities:
        kind = str(ent.get("kind", ""))
        if not kind.startswith("support:"):
            continue
        base, tier = parse_support_tier(str(ent.get("name") or ""))
        if tier == 0:
            continue
        key = (kind, base.lower())
        cur = best_tier.get(key)
        uid = str(ent.get("uid", ""))
        if cur is None or (tier, uid) > cur:
            best_tier[key] = (tier, uid)

    keep_uids = {uid for _, uid in best_tier.values()}
    out: list[dict[str, Any]] = []
    for ent in entities:
        kind = str(ent.get("kind", ""))
        if kind.startswith("support:"):
            base, tier = parse_support_tier(str(ent.get("name") or ""))
            if tier > 0 and str(ent.get("uid", "")) not in keep_uids:
                continue
        out.append(ent)
    return out


def entity_quotable_strings(entity: Mapping[str, Any]) -> list[str]:
    """Return all strings valid as verbatim quote sources for an entity."""
    parts: list[str] = []
    for key in ("text", "types", "stats"):
        vals = entity.get(key)
        if isinstance(vals, list):
            for v in vals:
                if isinstance(v, str) and v:
                    parts.append(v)
    return parts


def quote_is_verbatim(entity: Mapping[str, Any], quote: str) -> bool:
    """Return True if `quote` is a non-empty verbatim substring of entity evidence."""
    if not isinstance(quote, str) or not quote.strip():
        return False
    return any(quote in src for src in entity_quotable_strings(entity))
