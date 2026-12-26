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
_ALWAYS_TWO_HAND_SLOTS: frozenset[str] = frozenset({"bow", "crossbow", "staff", "talisman"})
_TWO_HAND_WEAPON_TYPES: frozenset[str] = frozenset({
    "Two Hand Mace",
    "Two Hand Sword",
    "Two Hand Axe",
    "Staff",
    "Bow",
    "Crossbow",
    "Talisman",
})
_TWO_HAND_MACE_BASE_RE = re.compile(
    r"\b(?:greatclub|greathammer|forgehammer|maul|sledge)\b",
    re.I,
)
_TWO_HAND_SWORD_BASE_RE = re.compile(
    r"\b(?:longsword|greatsword|bastard\s+sword|claymore|blade)\b",
    re.I,
)
_TWO_HAND_AXE_BASE_RE = re.compile(
    r"\b(?:greataxe|poleaxe|halberd|bardiche)\b",
    re.I,
)
_TWO_HAND_TEXT_RE = re.compile(r"\btwo-?handed\b|\btwo\s+hand\b", re.I)
_ROMAN_TIER_VALUES: dict[str, int] = {"I": 1, "II": 2, "III": 3, "IV": 4, "V": 5}
_TIER_SUFFIX_RE = re.compile(r"^(.*?)\s+(I|II|III|IV|V)$")
_VARIANT_SUFFIX_RE = re.compile(r"#\d+$")
_GRANTS_SKILL_NAME_RE = re.compile(
    r"Grants\s+Skill:\s*(?:Level\s*(?:\(\d+-\d+\)|\d+)\s*)?(.+?)(?:\s*$|\s*\()",
    re.I,
)
_PLAIN_STAT_LINE_RE = re.compile(
    r"^\s*[+\-]?\(?[\d.\-]+\)?%?\s+(?:to|increased|reduced|more|less)\s+",
    re.I,
)
_MECHANICAL_PASSIVE_RE = re.compile(
    r"\b(?:when|while|if|on|per|every|each|instead|cannot|chance|gain|gains|"
    r"companions?|minions?|allies|ally|totems?|traps?|banners?|warcr(?:y|ies)|"
    r"curs(?:e|es|ed)|mark(?:s|ed)?|consum(?:e|es|ed|ing)|spend|spent|"
    r"preserv|convert|extra|infusion|remnant|additional|share|"
    r"trigger|explod|recent|aggravat|sunder|overflow|lucky|unlucky|"
    r"penetrat|ignor|recoup|doubl|triple|halv|shapeshift|stealth|parr|"
    r"glory|valour|rage|charge|charges|cull|wither|exposure|impale|"
    r"electrocute|pin|daze|hinder|maim|blind|aftershock|fissure|hazard|"
    r"corpse|offering|flask|charm|presence|aura|herald|stance|guard|"
    r"thorns|unarmed|surrounded|low\s+life|full\s+life|low\s+mana|"
    r"leech|block|deflect|dodge|reload|bolt|grenade|ammunition|heat|"
    r"spirit|socket|empower|combo|volatile|plant|overgrow|"
    r"critical\s+weakness|arcane\s+surge|onslaught|tailwind|unholy\s+might|"
    r"maximum\s+(?:power|frenzy|endurance|charge|rage|glory|valour|infusion|"
    r"companion|minion|totem|curse|mark|poison|bleed|ignite|shock|trap|banner|hazard|limit))\b",
    re.I,
)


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


def supports_fitting_skill(
    supports: Sequence[Mapping[str, Any]], skill: Mapping[str, Any],
) -> list[bool]:
    """Return one SkillType check per link after applying support-added types."""
    if not str(skill.get("kind", "")).startswith("skill:"):
        return [False] * len(supports)
    types = set(skill.get("types") or ())
    minion_types = set(skill.get("minion_types") or ())

    def fits(support):
        required_types = types if support.get("ignores_minion_types") else types | minion_types
        requires = support.get("requires") or ()
        excludes = support.get("excludes") or ()
        return ((not requires or eval_skill_type_expr(requires, required_types))
                and (not excludes or not eval_skill_type_expr(excludes, types)))

    while True:
        accepted = [fits(support) for support in supports]
        added = {kind for support, valid in zip(supports, accepted) if valid
                 for kind in support.get("adds_types", ())} - types
        if not added:
            return accepted
        types.update(added)


def is_two_handed_weapon(entity: Mapping[str, Any]) -> tuple[bool, str]:
    """Return (True, weapon_category) if `entity` is a two-handed weapon unique."""
    kind = str(entity.get("kind", ""))
    if not kind.startswith("unique:"):
        return (False, "")
    slot = kind.split(":", 1)[1]
    if slot in _ALWAYS_TWO_HAND_SLOTS:
        return (True, slot)
    text = [t for t in (entity.get("text") or ()) if isinstance(t, str) and t.strip()]
    base = text[0] if text else ""
    if slot == "mace":
        if _TWO_HAND_MACE_BASE_RE.search(base) or _TWO_HAND_TEXT_RE.search(base):
            return (True, "mace")
    elif slot == "sword":
        if _TWO_HAND_SWORD_BASE_RE.search(base) or _TWO_HAND_TEXT_RE.search(base):
            return (True, "sword")
    elif slot == "axe":
        if _TWO_HAND_AXE_BASE_RE.search(base) or _TWO_HAND_TEXT_RE.search(base):
            return (True, "axe")
    return (False, "")


def granted_skill_names(entity: Mapping[str, Any]) -> set[str]:
    """Return lowercase skill names granted by `entity`'s 'Grants Skill:' lines."""
    out: set[str] = set()
    for line in entity_text(entity):
        if not isinstance(line, str) or "grants skill" not in line.lower():
            continue
        m = _GRANTS_SKILL_NAME_RE.search(line)
        if m:
            sname = m.group(1).strip().lower()
            if sname:
                out.add(sname)
    return out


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


def normalize_entity_uid(uid: str) -> str:
    """Strip trailing '#N' variant suffixes from an entity uid."""
    return _VARIANT_SUFFIX_RE.sub("", uid or "")


def is_plain_stat_passive(entity: Mapping[str, Any]) -> bool:
    """Return True if a notable consists solely of plain unconditional numeric stat lines."""
    if str(entity.get("kind", "")) != "notable":
        return False
    lines = [t.strip() for t in (entity.get("text") or ()) if isinstance(t, str) and t.strip()]
    if not lines:
        return True
    return all(_PLAIN_STAT_LINE_RE.match(line) and not _MECHANICAL_PASSIVE_RE.search(line) for line in lines)


def is_low_value_skill(entity: Mapping[str, Any], seed_uid: str) -> bool:
    """Return True for internal support-granted sub-skills or textless pseudo-skills."""
    if entity.get("uid") == seed_uid:
        return False
    kind = str(entity.get("kind", ""))
    if not kind.startswith("skill:"):
        return False
    if kind.startswith("skill:sup_"):
        return True
    if "SkillGrantedBySupport" in (entity.get("types") or ()):
        return True
    if kind == "skill:other":
        text = [t for t in (entity.get("text") or ()) if isinstance(t, str) and t.strip()]
        if not text:
            return True
    return False


def foreign_asc_only_skills(
    all_entities: Sequence[Mapping[str, Any]],
    asc_kind: str,
) -> set[str]:
    """Return lowercase skill names granted exclusively by foreign ascendancies."""
    granters: dict[str, set[str]] = {}
    for ent in all_entities:
        ekind = str(ent.get("kind", ""))
        for line in ent.get("text") or ():
            if not isinstance(line, str) or "grants skill" not in line.lower():
                continue
            m = _GRANTS_SKILL_NAME_RE.search(line)
            if m:
                sname = m.group(1).strip().lower()
                if sname:
                    granters.setdefault(sname, set()).add(ekind)

    foreign_only: set[str] = set()
    for sname, kinds in granters.items():
        if asc_kind in kinds:
            continue
        if kinds and all(k.startswith("asc:") for k in kinds):
            foreign_only.add(sname)
    return foreign_only


def collapse_duplicate_variants(
    entities: Sequence[dict[str, Any]],
    seed_uid: str,
) -> list[dict[str, Any]]:
    """Drop duplicate '#N' variants that add no distinct text or types over their base entity."""
    by_uid = {e["uid"]: e for e in entities}
    seen_asc_sig: set[tuple[str, tuple[str, ...]]] = set()
    out: list[dict[str, Any]] = []

    for ent in entities:
        uid = ent["uid"]
        if uid == seed_uid:
            out.append(ent)
            continue
        kind = str(ent.get("kind", ""))
        base_uid = normalize_entity_uid(uid)
        text_sig = tuple(t.strip() for t in entity_text(ent))
        type_sig = tuple(ent.get("types") or ())

        if kind.startswith("asc:"):
            asc_sig = (base_uid, text_sig)
            if uid != base_uid and asc_sig in seen_asc_sig:
                continue
            seen_asc_sig.add(asc_sig)
            out.append(ent)
            continue

        if uid != base_uid and base_uid in by_uid:
            base = by_uid[base_uid]
            base_text = tuple(t.strip() for t in entity_text(base))
            base_types = tuple(base.get("types") or ())
            if not text_sig and type_sig == base_types:
                continue
            if text_sig == base_text and type_sig == base_types:
                continue
        out.append(ent)
    return out


def entity_text(entity: Mapping[str, Any]) -> list[str]:
    """Return unique description and stat lines in snapshot order."""
    lines = list(entity.get("text") or ())
    lines.extend(row["text"] for row in entity.get("lines") or ())
    return list(dict.fromkeys(line for line in lines if isinstance(line, str) and line.strip()))


def entity_quotable_strings(entity: Mapping[str, Any]) -> list[str]:
    """Return all strings valid as verbatim quote sources for an entity."""
    parts = entity_text(entity)
    for key in ("types", "stats"):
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
    return any(quote in line for line in entity_quotable_strings(entity))
