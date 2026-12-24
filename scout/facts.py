"""Generic regex-based typed-fact extraction for game entities."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Mapping

ALL_CHARGE_RESOURCES = ("power_charge", "frenzy_charge", "endurance_charge", "charge")

VALID_ACTORS = frozenset({"player", "ally", "enemy"})
VALID_OPS = frozenset({
    "produce",
    "consume",
    "require",
    "inflict",
    "share",
    "gain_from_player",
    "scale_per",
    "raise_max",
    "payoff_after",
    "grant_skill",
    "downside",
})


@dataclass(frozen=True)
class Fact:
    actor: str
    op: str
    resource: str
    quote: str


def is_combat_charge(resource: str) -> bool:
    """Return True if resource is a specific combat charge type (not flask/charm)."""
    return resource.endswith("_charge") and resource not in ("flask_charge", "charm_charge")


# Non-type words that can precede "charge(s)" without naming a specific charge type.
_NON_CHARGE_PREFIXES = frozenset({
    "a", "an", "the", "your", "their", "its", "our", "his", "her", "own",
    "this", "that", "these", "those", "such", "each", "every", "any", "all",
    "both", "some", "no", "not", "non", "one", "two", "three", "four", "five",
    "single", "double", "half", "first", "last", "next", "new", "other",
    "another", "same", "maximum", "max", "minimum", "min", "additional",
    "extra", "remaining", "more", "less", "increased", "reduced", "higher",
    "lower", "total", "base", "current", "active", "full", "empty", "stored",
    "missing", "unspent", "insufficient", "enough", "required", "random",
    "gain", "gained", "gaining", "grant", "granted", "granting", "generate",
    "generated", "generating", "consume", "consumed", "consuming", "spend",
    "spent", "spending", "expend", "expended", "expending", "remove",
    "removed", "removing", "share", "shared", "sharing", "lose", "lost",
    "losing", "have", "has", "had", "with", "without", "from", "into", "onto",
    "for", "per", "of", "to", "in", "on", "at", "by", "as", "or", "and",
    "if", "when", "while", "than", "can", "cannot", "may", "will", "would",
    "could", "should", "used", "using", "use", "skill", "skills", "attack",
    "attacks", "spell", "spells", "hit", "hits", "ally", "allies", "enemy",
    "enemies", "target", "targets", "weapon", "weapons", "combat", "type",
    "types", "elemental", "flask", "charm", "life", "mana",
})

_TYPED_CHARGE_RE = re.compile(r"\b([a-z]{3,16})\s+charges?\b", re.I)
_LISTED_CHARGES_RE = re.compile(
    r"\b([a-z]{3,16}),\s*([a-z]{3,16})\s+(?:or|and)\s+([a-z]{3,16})\s+charges?\b",
    re.I,
)

# Generic mechanic/resource regexes (no entity names).
# Ordered from more specific to less specific.
_RESOURCE_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("flask_charge", re.compile(r"\b(?:life|mana)?\s*flask\s+charges?\b", re.I)),
    ("charm_charge", re.compile(r"\bcharm\s+charges?\b", re.I)),
    ("power_charge", re.compile(r"\bpower\s+charges?\b", re.I)),
    ("frenzy_charge", re.compile(r"\bfrenzy\s+charges?\b", re.I)),
    ("endurance_charge", re.compile(r"\bendurance\s+charges?\b", re.I)),
    ("rage", re.compile(r"\brage\b", re.I)),
    ("glory", re.compile(r"\bglory\b", re.I)),
    ("valour", re.compile(r"\bvalour\b", re.I)),
    ("strength", re.compile(r"\bstrength\b", re.I)),
    ("dexterity", re.compile(r"\bdexterity\b", re.I)),
    ("intelligence", re.compile(r"\bintelligence\b", re.I)),
    ("parried", re.compile(r"\bparr(?:y|ied|ies|ying)\b", re.I)),
    ("daze", re.compile(r"\bdaz(?:e|ed|es|ing)\b", re.I)),
    ("bleeding", re.compile(r"\bbleed(?:s|ing)?\b|\bblood\s+loss\b", re.I)),
    ("freeze", re.compile(r"\bfreez(?:e|es|ing)\b|\bfrozen\b", re.I)),
    ("chill", re.compile(r"\bchill(?:s|ed|ing)?\b", re.I)),
    ("ignite", re.compile(r"\bignit(?:e|es|ed|ing)\b|\bflammability\b", re.I)),
    ("shock", re.compile(r"\bshock(?:s|ed|ing)?\b", re.I)),
    ("electrocute", re.compile(r"\belectrocut(?:e|es|ed|ing|ion)\b", re.I)),
    ("poison", re.compile(r"\bpoison(?:s|ed|ing)?\b", re.I)),
    ("pin", re.compile(r"\bpinn(?:ed|ing)\b|\bpin\b", re.I)),
    ("blind", re.compile(r"\bblind(?:s|ed|ing)?\b", re.I)),
    ("heavy_stun", re.compile(r"\bheavy\s+stunn?(?:ed|ing|s)?\b|\bheavily\s+stunned\b", re.I)),
    ("armour_break", re.compile(r"\b(?:fully\s+)?broken\s+armour\b|\barmour\s+break\b|\bbreak(?:s|ing)?\s+(?:\w+\s+)?armour\b|\bsunder\b", re.I)),
    ("exposure", re.compile(r"\bexposure\b", re.I)),
    ("withered", re.compile(r"\bwither(?:ed|s|ing)?\b", re.I)),
    ("maim", re.compile(r"\bmaim(?:s|ed|ing)?\b", re.I)),
    ("hinder", re.compile(r"\bhinder(?:s|ed|ing)?\b", re.I)),
    ("impale", re.compile(r"\bimpal(?:e|es|ed|ing)\b", re.I)),
    ("curse", re.compile(r"\bcurs(?:e|es|ed|ing)\b", re.I)),
    ("mark", re.compile(r"\bmark(?:s|ed|ing)?\b", re.I)),
    ("corpse", re.compile(r"\bcorpses?\b", re.I)),
    ("companion", re.compile(r"\bcompanions?\b", re.I)),
    ("minion", re.compile(r"\bminions?\b|\bskeletons?\b", re.I)),
    ("totem", re.compile(r"\btotems?\b|\bballistae?\b", re.I)),
    ("trap", re.compile(r"\btraps?\b", re.I)),
    ("banner", re.compile(r"\bbanners?\b", re.I)),
    ("warcry", re.compile(r"\bwarcr(?:y|ies)\b", re.I)),
    ("offering", re.compile(r"\bofferings?\b", re.I)),
    ("block", re.compile(r"\bblock(?:s|ed|ing)?\b", re.I)),
    ("deflect", re.compile(r"\bdeflect(?:s|ed|ing|ion)?\b", re.I)),
    ("dodge_roll", re.compile(r"\bdodge\s+roll(?:s|ed|ing)?\b", re.I)),
    ("low_life", re.compile(r"\blow\s+life\b", re.I)),
    ("full_life", re.compile(r"\bfull\s+life\b", re.I)),
    ("low_mana", re.compile(r"\blow\s+mana\b", re.I)),
    ("life_leech", re.compile(r"\blife\s+leech\b|\bleech(?:es|ed|ing)?\b[^.,;]*\blife\b", re.I)),
    ("mana_leech", re.compile(r"\bmana\s+leech\b|\bleech(?:es|ed|ing)?\b[^.,;]*\bmana\b", re.I)),
    ("life_flask", re.compile(r"\blife\s+flasks?\b", re.I)),
    ("mana_flask", re.compile(r"\bmana\s+flasks?\b", re.I)),
    ("flask", re.compile(r"\bflasks?\b", re.I)),
    ("charm", re.compile(r"\bcharms?\b", re.I)),
    ("stance", re.compile(r"\bstances?\b", re.I)),
    ("shapeshift", re.compile(r"\bshapeshift(?:s|ed|ing)?\b", re.I)),
    ("stealth", re.compile(r"\bstealth\b", re.I)),
    ("guard", re.compile(r"\bguard\b", re.I)),
    ("infusion", re.compile(r"\binfusions?\b", re.I)),
    ("remnant", re.compile(r"\bremnants?\b", re.I)),
    ("combo", re.compile(r"\bcombo\b", re.I)),
    ("aftershock", re.compile(r"\baftershocks?\b", re.I)),
    ("unholy_might", re.compile(r"\bunholy\s+might\b", re.I)),
    ("onslaught", re.compile(r"\bonslaught\b", re.I)),
    ("arcane_surge", re.compile(r"\barcane\s+surge\b", re.I)),
    ("tailwind", re.compile(r"\btailwind\b", re.I)),
    ("surrounded", re.compile(r"\bsurrounded\b", re.I)),
    ("thorns", re.compile(r"\bthorns\b", re.I)),
    ("volatile", re.compile(r"\bvolatiles?\b", re.I)),
    ("hazard", re.compile(r"\bhazards?\b", re.I)),
    ("plant", re.compile(r"\bplants?\b|\bovergrow\b", re.I)),
    ("unarmed", re.compile(r"\bunarmed\b", re.I)),
    ("shrine", re.compile(r"\bshrines?\b", re.I)),
    ("honourbound", re.compile(r"\bhonourbound\b", re.I)),
    ("cull", re.compile(r"\bculling\s+strike\b|\bcull(?:s|ed|ing)?\b", re.I)),
)

_ENEMY_DEBUFFS = frozenset({
    "daze", "parried", "bleeding", "freeze", "chill", "ignite", "shock",
    "electrocute", "poison", "pin", "blind", "heavy_stun", "armour_break",
    "exposure", "withered", "maim", "hinder", "impale", "curse", "mark", "cull",
})

_ATTRIBUTES = frozenset({"strength", "dexterity", "intelligence"})

_GRANTS_SKILL_RE = re.compile(
    r"Grants\s+Skill:\s*(?:Level\s*(?:\(\d+-\d+\)|\d+)\s*)?(.+?)(?:\s*$|\s*\()",
    re.I,
)
_SHARE_CHARGES_RE = re.compile(
    r"\bshare\s+charges?\b|\bif\s+you\s+would\s+gain\s+a\s+charge,\s*allies\b",
    re.I,
)
_GENERIC_CHARGE_RE = re.compile(r"\bcharges?\b", re.I)
_ALLY_WORD_RE = re.compile(r"\b(?:allies|ally|companions?|minions?)\b", re.I)
_COMPANION_WORD_RE = re.compile(r"\bcompanions?\b", re.I)
_MINION_WORD_RE = re.compile(r"\bminions?\b", re.I)

_GAIN_FROM_PLAYER_RE = re.compile(
    r"\b(?:companions?|minions?|allies(?:\s+in\s+your\s+presence)?)\s+"
    r"(?:also\s+)?(?:gain|inherit|have|regenerate|receive|get|use)\b[^.;]*\b(?:your|yours)\b",
    re.I,
)
_SHARE_WITH_ALLIES_RE = re.compile(
    r"\b(?:share\b[^.;]*\b(?:allies|companions?|minions?)|"
    r"you\s+and\s+allies(?:\s+in\s+your\s+presence)?\s+(?:have|gain)\s+(?!\d+%)|"
    r"allies(?:\s+in\s+your\s+presence)?\s+(?:also\s+)?(?:gain|have)\s+(?!\d+%|\+))",
    re.I,
)
_SUMMON_CREATE_RE = re.compile(
    r"\b(?:summon|summons|summoning|create|creates|creating|raise|raises|raising|animate|animates|animating)\b",
    re.I,
)

_SCALE_PER_RE = re.compile(
    r"\b(?:per\s+(?:\d+\s+)?|every\s+(?:\d+\s+)?|for\s+each\s+(?:\w+\s+)?|proportional\s+to\s+(?:your\s+)?)"
    r"([a-z][a-z\s]{1,28})",
    re.I,
)
_RAISE_MAX_RE = re.compile(
    r"(?:\+\(?[\d.\-]+\)?\s*(?:to\s+)?(?:maximum|additional)|"
    r"\bmaximum\b[^.,;]*\b(?:increased|more|double|\+)|"
    r"\b(?:increased|more|double)\b[^.,;]*\bmaximum\b|"
    r"\badditional\b[^.,;]*(?:charge|companion|minion|totem|trap|banner|curse|mark|poison|bleed|ignite|shock|infusion))",
    re.I,
)
_PCT_ATTR_RE = re.compile(
    r"\b\d+%\s+(?:increased|more)\s+(strength|dexterity|intelligence|all\s+attributes|attributes)\b",
    re.I,
)
_FLAT_ATTR_LINE_RE = re.compile(
    r"^\s*\+?\(?[\d.\-]+\)?\s+to\s+(?:strength|dexterity|intelligence|all\s+attributes)(?:\s+and\s+(?:strength|dexterity|intelligence))*\s*$",
    re.I,
)
_PRESERVE_OR_AMPLIFY_RE = re.compile(
    r"\b(?:"
    r"(?:do|does|will|chance\s+to|chance\s+for\s+[^.,;]*to)\s+not\s+(?:consume|remove|expend|spend)|"
    r"chance\s+not\s+to\s+(?:consume|remove|expend|spend)|"
    r"are\s+not\s+removed|"
    r"without\s+(?:consuming|removing|spending)|"
    r"count\s+as\s+consuming|"
    r"preserve(?:s|d|ing)?|"
    r"benefits?\s+of\s+[^.,;]*doubled|"
    r"significantly\s+less|"
    r"inherent\s+loss\s+[^.,;]*slower|"
    r"lasts?\s+for\s+an\s+additional|"
    r"chance\s+to\s+generate\s+an\s+additional"
    r")\b",
    re.I,
)
_CONSUME_RE = re.compile(
    r"\b(?:consume|consumes|consuming|consumed|spend|spends|spending|spent|"
    r"expend|expends|expending|detonate|detonates|detonating|sacrifice|sacrifices|sacrificing|"
    r"remove|removes|removing)\b",
    re.I,
)
_NEGATED_CONSUME_RE = re.compile(
    r"\b(?:not\s+(?:to\s+)?(?:consume|remove|expend|spend)|"
    r"not\s+removed|without\s+(?:consuming|removing|spending)|"
    r"count\s+as\s+consuming)\b",
    re.I,
)
_PRODUCE_RE = re.compile(
    r"\b(?:gain|gains|gaining|grant|grants|granting|generate|generates|generating|"
    r"create|creates|creating|summon|summons|summoning|raise|raises|raising|"
    r"enter|enters|entering|become|becomes|recover|recovers|restore|restores|"
    r"count\s+as\s+on|are\s+always\s+on)\b",
    re.I,
)
_INFLICT_RE = re.compile(
    r"\b(?:inflict|inflicts|inflicting|apply|applies|applying|cause|causes|causing|"
    r"chance\s+to|all\s+hits|hits?\s+always|aggravate|sunder|break|breaks|breaking|"
    r"contributes?\s+to|buildup)\b",
    re.I,
)
_PAYOFF_AFTER_RE = re.compile(
    r"\b(?:if\s+you(?:'ve|\s+have)|after\s+(?:you\s+)?|when\s+you\s+|"
    r"on\s+(?:block|parry|kill|hit|crit|consume|spend|dodge)|"
    r"recently|in\s+the\s+past\s+\d+|"
    r"equal\s+to\s+\d+%\s+of\s+damage\s+blocked)\b",
    re.I,
)
_REQUIRE_RE = re.compile(
    r"\b(?:require|requires|requiring|while\s+|if\s+|against\s+|supports?\s+|"
    r"skills?\s+(?:which|that)\s+require|with\s+a\s+|when\s+on\s+)\b",
    re.I,
)
_DOWNSIDE_RE = re.compile(
    r"\b(?:cannot\b|instead\b|lose\b|loses\b|losing\b|sacrifice\b|"
    r"take\s+[^.,;]*damage|deal\s+no\b|reduced\s+maximum|less\s+maximum|"
    r"penalty|insufficient)\b",
    re.I,
)
_CLAUSE_SPLIT_RE = re.compile(
    r"[.;]|,\s*|\band\b|\bequal\s+to\b|\bto\b(?=\s+(?:gain|grant|explode|trigger|deal|consume|generate|inflict|create))",
    re.I,
)

# SkillType token -> list of (actor, op, resource)
_SKILL_TYPE_FACTS: dict[str, tuple[tuple[str, str, str], ...]] = {
    "GeneratesCharges": (("player", "produce", "charge"),),
    "ConsumesCharges": (("player", "consume", "charge"),),
    "RequiresCharges": (("player", "require", "charge"),),
    "CannotConsumeCharges": (("player", "downside", "charge"),),
    "SkillConsumesPowerChargesOnUse": (("player", "consume", "power_charge"),),
    "SkillConsumesFrenzyChargesOnUse": (("player", "consume", "frenzy_charge"),),
    "SkillConsumesEnduranceChargesOnUse": (("player", "consume", "endurance_charge"),),
    "SkillConsumesBleeding": (("enemy", "consume", "bleeding"),),
    "SkillConsumesFreeze": (("enemy", "consume", "freeze"),),
    "SkillConsumesIgnite": (("enemy", "consume", "ignite"),),
    "SkillConsumesShock": (("enemy", "consume", "shock"),),
    "SkillConsumesParried": (("enemy", "consume", "parried"),),
    "ConsumesFullyBrokenArmour": (("enemy", "consume", "armour_break"),),
    "ConsumesRage": (("player", "consume", "rage"),),
    "ConsumesInfusion": (("player", "consume", "infusion"),),
    "GeneratesInfusion": (("player", "produce", "infusion"),),
    "GeneratesRemnants": (("player", "produce", "remnant"),),
    "CanGainGlory": (("player", "require", "glory"), ("player", "consume", "glory")),
    "CreatesCompanion": (("player", "produce", "companion"), ("player", "produce", "ally")),
    "CreatesPackCompanion": (("player", "produce", "companion"), ("player", "produce", "ally")),
    "Companion": (("player", "produce", "companion"), ("player", "produce", "ally")),
    "CreatesMinion": (("player", "produce", "minion"), ("player", "produce", "ally")),
    "CreatesSkeletonMinion": (("player", "produce", "minion"), ("player", "produce", "ally")),
    "CreatesUndeadMinion": (("player", "produce", "minion"), ("player", "produce", "ally")),
    "CreatesDemonMinion": (("player", "produce", "minion"), ("player", "produce", "ally")),
    "Minion": (("player", "produce", "minion"), ("player", "produce", "ally")),
    "SummonsTotem": (("player", "produce", "totem"),),
    "TotemsAreBallistae": (("player", "produce", "totem"),),
    "ThrowsTrap": (("player", "produce", "trap"),),
    "Banner": (("player", "require", "banner"), ("player", "produce", "banner")),
    "Warcry": (("player", "produce", "warcry"),),
    "AppliesCurse": (("enemy", "inflict", "curse"),),
    "Mark": (("enemy", "inflict", "mark"),),
    "ActiveBlock": (("player", "produce", "block"),),
    "ReadiedStance": (("player", "produce", "stance"),),
    "EntersReadiedStance": (("player", "produce", "stance"),),
    "Shapeshift": (("player", "produce", "shapeshift"),),
    "ComboStacking": (("player", "produce", "combo"),),
}


def is_preserve_or_amplify(text: str) -> bool:
    """Return True if a quote preserves, saves, doubles, or counts-as-consuming a resource."""
    return bool(_PRESERVE_OR_AMPLIFY_RE.search(text or ""))


def _find_resources(text: str) -> list[str]:
    found: list[str] = []
    seen: set[str] = set()

    def add_res(r: str) -> None:
        if r not in seen:
            seen.add(r)
            found.append(r)

    # 1. Fixed mechanic patterns
    for res, pat in _RESOURCE_PATTERNS:
        if pat.search(text):
            if res == "flask" and ("life_flask" in seen or "mana_flask" in seen or "flask_charge" in seen):
                continue
            if res == "charm" and "charm_charge" in seen:
                continue
            add_res(res)

    # 2. Listed charge forms ("a, b or c charges")
    for lm in _LISTED_CHARGES_RE.finditer(text):
        for grp in lm.groups():
            w = grp.lower()
            if w not in _NON_CHARGE_PREFIXES:
                add_res(f"{w}_charge")

    # 3. Dynamic single typed charge ("<word> charge(s)")
    for tm in _TYPED_CHARGE_RE.finditer(text):
        w = tm.group(1).lower()
        if w not in _NON_CHARGE_PREFIXES:
            add_res(f"{w}_charge")

    # 4. Generic "charge(s)" only if no specific charge (or flask/charm charge) was matched
    if _GENERIC_CHARGE_RE.search(text):
        if not any(r.endswith("_charge") for r in seen):
            add_res("charge")

    return found


def _default_actor(text: str, res: str) -> str:
    if res in _ENEMY_DEBUFFS:
        return "enemy"
    if _ALLY_WORD_RE.search(text):
        return "ally"
    return "player"


def extract_facts(entity: Mapping[str, Any]) -> list[Fact]:
    """Extract typed Fact records from an entity's text and SkillTypes."""
    facts: list[Fact] = []
    seen: set[tuple[str, str, str]] = set()

    def add(actor: str, op: str, resource: str, quote: str) -> None:
        key = (actor, op, resource)
        if key not in seen and quote:
            seen.add(key)
            facts.append(Fact(actor=actor, op=op, resource=resource, quote=quote))

    kind = str(entity.get("kind", ""))

    # 1. Text lines
    for line in entity.get("text") or ():
        if not isinstance(line, str) or not line.strip():
            continue

        # Grants Skill: X
        gm = _GRANTS_SKILL_RE.search(line)
        if gm:
            skill_name = gm.group(1).strip().lower()
            if skill_name:
                add("player", "grant_skill", skill_name, line)

        # Skip pure flat attribute stat lines (e.g. "+15 to str")
        if _FLAT_ATTR_LINE_RE.match(line):
            continue

        # Share Charges -> covers every combat charge type!
        if _SHARE_CHARGES_RE.search(line):
            for ch in ALL_CHARGE_RESOURCES:
                add("ally", "share", ch, line)
            add("ally", "require", "ally", line)
            continue

        # Ally gain_from_player ("companions gain your <stat>", "allies in your presence gain ... your ...")
        if _GAIN_FROM_PLAYER_RE.search(line):
            line_res = _find_resources(line)
            if _COMPANION_WORD_RE.search(line):
                add("ally", "require", "companion", line)
            elif _MINION_WORD_RE.search(line):
                add("ally", "require", "minion", line)
            else:
                add("ally", "require", "ally", line)
            transferred = [r for r in line_res if r not in ("companion", "minion")]
            if not transferred:
                if re.search(r"\bweapon\b", line, re.I):
                    transferred.append("weapon_damage")
                elif re.search(r"\bmaximum\s+life\b|\blife\b", line, re.I):
                    transferred.append("player_life")
            for res in transferred:
                if res == "charge":
                    for ch in ALL_CHARGE_RESOURCES:
                        add("ally", "share", ch, line)
                else:
                    add("ally", "gain_from_player", res, line)
            continue

        # Share other buffs/resources with allies in presence
        if _SHARE_WITH_ALLIES_RE.search(line):
            line_res = [r for r in _find_resources(line) if r not in ("companion", "minion")]
            if line_res:
                if _COMPANION_WORD_RE.search(line):
                    add("ally", "require", "companion", line)
                elif _MINION_WORD_RE.search(line):
                    add("ally", "require", "minion", line)
                else:
                    add("ally", "require", "ally", line)
                for res in line_res:
                    if res == "charge":
                        for ch in ALL_CHARGE_RESOURCES:
                            add("ally", "share", ch, line)
                    else:
                        add("ally", "share", res, line)

        # Percentage attribute stacking ("% increased <attr>", "% increased attributes")
        for pm in _PCT_ATTR_RE.finditer(line):
            attr = pm.group(1).lower()
            if "attribute" in attr:
                for a in ("strength", "dexterity", "intelligence"):
                    add("player", "raise_max", a, line)
            else:
                add("player", "raise_max", attr, line)

        # scale_per ("per 25 <attr>", "every 10 rage", "for each charge", "proportional to your <attr>")
        for sm in _SCALE_PER_RE.finditer(line):
            tail = sm.group(1)
            for res in _find_resources(tail):
                actor = "ally" if _ALLY_WORD_RE.search(line) and res not in _ENEMY_DEBUFFS else "player"
                add(actor, "scale_per", res, line)

        # raise_max ("+1 to max charges", "+4 to max rage", "double their max glory")
        if _RAISE_MAX_RE.search(line) and not re.search(r"\breduced\s+maximum\b|\bless\s+maximum\b", line, re.I):
            for res in _find_resources(line):
                if res not in _ATTRIBUTES:
                    add(_default_actor(line, res), "raise_max", res, line)

        # Preserve / save / double / count-as-consuming lines
        is_preserve_line = is_preserve_or_amplify(line)
        if is_preserve_line:
            line_res = [r for r in _find_resources(line) if r not in _ATTRIBUTES]
            # Handle "flasks/charms you use to not consume charges" cleanly as flask_charge/charm_charge
            if "charge" in line_res:
                if re.search(r"\bflasks?\b", line, re.I):
                    line_res = ["flask_charge" if r == "charge" else r for r in line_res]
                elif re.search(r"\bcharms?\b", line, re.I):
                    line_res = ["charm_charge" if r == "charge" else r for r in line_res]
            for res in line_res:
                add(_default_actor(line, res), "raise_max", res, line)

        # Clause-level verb/resource extraction
        clauses = [c.strip() for c in _CLAUSE_SPLIT_RE.split(line) if c.strip()]
        has_payoff_line = bool(_PAYOFF_AFTER_RE.search(line))
        has_downside_line = bool(_DOWNSIDE_RE.search(line))

        for clause in clauses:
            c_res = _find_resources(clause)
            if not c_res:
                continue
            neg_consume = bool(_NEGATED_CONSUME_RE.search(clause))
            is_consume = bool(_CONSUME_RE.search(clause)) and not neg_consume
            is_produce = bool(_PRODUCE_RE.search(clause))
            is_inflict = bool(_INFLICT_RE.search(clause))
            is_payoff = bool(_PAYOFF_AFTER_RE.search(clause))
            is_require = bool(_REQUIRE_RE.search(clause))
            is_downside = bool(_DOWNSIDE_RE.search(clause))

            for res in c_res:
                if res in _ATTRIBUTES:
                    continue
                if neg_consume and is_preserve_line:
                    continue
                actor = _default_actor(clause, res)

                # Payoff-after-consuming/spending ("if you've consumed a charge in the past 8 seconds")
                # should emit payoff_after, NOT consume!
                if is_consume and (is_payoff or (has_payoff_line and re.search(r"\b(?:consumed|spent|used)\b", clause, re.I))):
                    add(actor, "payoff_after", res, line)
                elif is_consume:
                    add(actor, "consume", res, line)
                elif is_payoff and not is_produce:
                    add(actor, "payoff_after", res, line)
                elif res == "block" and re.search(r"\bblocked\b|\bon\s+block\b", clause, re.I):
                    add("player", "payoff_after", "block", line)
                elif is_produce and res not in _ENEMY_DEBUFFS:
                    if res in ("companion", "minion", "totem", "trap"):
                        if (
                            not kind.startswith("support:")
                            and not re.search(r"\bsupports?\s+skills?\b", clause, re.I)
                            and _SUMMON_CREATE_RE.search(clause)
                        ):
                            add("player", "produce", res, line)
                            if res in ("companion", "minion"):
                                add("player", "produce", "ally", line)
                        else:
                            add("ally" if res in ("companion", "minion") else "player", "require", res, line)
                    else:
                        add(actor, "produce", res, line)
                elif is_inflict and res in _ENEMY_DEBUFFS:
                    add("enemy", "inflict", res, line)
                elif is_downside:
                    add(actor, "downside", res, line)
                elif is_require:
                    add(actor, "require", res, line)
                else:
                    if res in _ENEMY_DEBUFFS and re.search(r"\b(hits?|attacks?|spells?|damage)\b", clause, re.I):
                        add("enemy", "inflict", res, line)
                    elif res in ("companion", "minion", "totem", "trap", "banner", "warcry", "offering", "block",
                                 "low_life", "full_life", "low_mana", "life_leech", "mana_leech", "flask",
                                 "life_flask", "mana_flask", "charm", "stance", "shapeshift", "stealth",
                                 "guard", "infusion", "remnant", "combo", "aftershock", "thorns",
                                 "surrounded", "unarmed", "glory", "valour", "rage"):
                        if is_payoff or has_payoff_line:
                            add(actor, "payoff_after", res, line)
                        elif has_downside_line:
                            add(actor, "downside", res, line)
                        else:
                            add(actor, "require", res, line)

    # 2. Skill types evidence
    for st in entity.get("types") or ():
        mapped = _SKILL_TYPE_FACTS.get(st)
        if mapped:
            for actor, op, res in mapped:
                add(actor, op, res, st)

    # 3. Companion/ally usability hint
    if kind.startswith("skill:") and any(f.resource == "companion" and f.op == "produce" for f in facts):
        q = next((f.quote for f in facts if f.resource == "companion"), "")
        if q:
            add("player", "produce", "ally", q)

    return facts
