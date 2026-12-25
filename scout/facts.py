"""Generic regex-based typed-fact extraction for game entities."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Mapping

from scout.support import entity_text

ALL_CHARGE_RESOURCES = ("power_charge", "frenzy_charge", "endurance_charge", "charge")
ALL_INFUSION_RESOURCES = ("fire_infusion", "cold_infusion", "lightning_infusion", "infusion")
ELEMENTAL_AILMENT_RESOURCES = frozenset({"freeze", "chill", "ignite", "shock", "electrocute"})
IMMOBILISE_RESOURCES = frozenset({"freeze", "pin", "heavy_stun", "electrocute"})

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


@dataclass(frozen=True)
class EntityProfile:
    elements: frozenset[str]
    ailments: frozenset[str]
    delivery: frozenset[str]
    weapons: frozenset[str]
    defenses: frozenset[str]
    gem_attr: str
    is_spirit_buff: bool


def is_combat_charge(resource: str) -> bool:
    """Return True if resource is a specific combat charge type (not flask/charm)."""
    return resource.endswith("_charge") and resource not in ("flask_charge", "charm_charge")


def is_typed_infusion(resource: str) -> bool:
    """Return True if resource is a specific elemental infusion type."""
    return resource in ("fire_infusion", "cold_infusion", "lightning_infusion")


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
    ("fire_infusion", re.compile(r"\bfire\s+infusions?\b", re.I)),
    ("cold_infusion", re.compile(r"\bcold\s+infusions?\b", re.I)),
    ("lightning_infusion", re.compile(r"\blightning\s+infusions?\b", re.I)),
    ("infusion", re.compile(r"\binfusions?\b", re.I)),
    ("remnant", re.compile(r"\bremnants?\b", re.I)),
    ("herald", re.compile(r"\bheralds?\b", re.I)),
    ("elemental_ailment", re.compile(r"\belemental\s+ailments?\b", re.I)),
    ("immobilise", re.compile(r"\bimmobilis(?:e|ed|es|ing)\b", re.I)),
    ("ammunition", re.compile(r"\b(?:ammunition|crossbows?|reloads?|reloading|crossbow\s+bolts?|loaded\s+bolts?)\b", re.I)),
    ("grenade", re.compile(r"\bgrenades?\b", re.I)),
    ("heat", re.compile(r"\bheat\b", re.I)),
    ("fissure", re.compile(r"\bfissures?\b", re.I)),
    ("detonator", re.compile(r"\bdetonators?\b|\bflammable\b|\bgas\s+cloud\b", re.I)),
    ("storm", re.compile(r"\bstorm\s+spells?\b", re.I)),
    ("aura", re.compile(r"\bauras?\b", re.I)),
    ("presence", re.compile(r"\bin\s+your\s+presence\b", re.I)),
    ("shield", re.compile(r"(?<!energy\s)\bshields?\b", re.I)),
    ("meta_energy", re.compile(r"\binvocation\b|\binvoked\b|\bgains?\s+energy(?!\s+shield)\b|\btriggers?\s+socketed\b|\bconsume\s+\d+%\s+less\s+energy(?!\s+shield)\b|\bmaximum\s+energy(?!\s+shield)\b", re.I)),
    ("empower", re.compile(r"\bempower(?:s|ed|ing)?\b", re.I)),
    ("damage_over_time", re.compile(r"\bdamage\s+over\s+time\b|\bdecay\b", re.I)),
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
    "elemental_ailment", "immobilise",
})

_ATTRIBUTES = frozenset({"strength", "dexterity", "intelligence"})

_CONVERSION_TO_ELEM_RE = re.compile(
    r"\b(?:convert(?:s|ed|ing)?\b[^.,;]*\bto\s+|"
    r"as\s+extra\s+|"
    r"takes?\s+|deals?\s+)"
    r"(fire|cold|lightning|chaos)\s+damage(?:\s+instead\b)?",
    re.I,
)
_CONVERSION_GUARD_RE = re.compile(
    r"\b(?:convert|extra|instead)\b",
    re.I,
)
_MECH_CORE_STAT_RE = re.compile(
    r"\b(?:recharge|convert|instead|recoup|overflow|sacrifice|before\s+life|"
    r"no\s+mana|no\s+spirit|reservation|reserve|remnant|spend|spent|cost|"
    r"additional\s+mana|extra\s+lightning|extra\s+damage|per\s+\d+|every\s+\d+|"
    r"for\s+each|when\s+|while\s+|if\s+you|cannot\s+recover|double|doubled|"
    r"50%\s+less|100%\s+of|trigger|store|based\s+on|equal\s+to|maximum\s+life\s+is\s+1)\b",
    re.I,
)
_ES_WORD_RE = re.compile(r"\benergy\s+shield\b", re.I)
_MANA_WORD_RE = re.compile(r"\bmana\b", re.I)
_MANA_EXEMPTION_RE = re.compile(r"\binsufficient mana (?:doesn't|does not) prevent\b", re.I)
_SPIRIT_WORD_RE = re.compile(r"\bspirit\b", re.I)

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
_NEGATED_CONSUME_BLOCK_RE = re.compile(
    r"\b(?:cannot|can't|unable\s+to|never)\b[^.,;]*?\b"
    r"(?:consume|consumes|consuming|spend|spends|spending|expend|expends|expending|"
    r"detonate|detonates|detonating|sacrifice|sacrifices|sacrificing|remove|removes|removing)\b|"
    r"\bprevent(?:s|ing)?\b[^.,;]*?\bfrom\s+"
    r"(?:consuming|spending|expending|detonating|sacrificing|removing)\b",
    re.I,
)
_NEGATED_PRODUCE_RE = re.compile(
    r"\b(?:cannot|can't|unable\s+to|never|no\s+longer|do(?:es)?\s+not)\b[^.,;]*?\b"
    r"(?:gain|gains|gaining|grant|grants|granting|generate|generates|generating|"
    r"create|creates|creating|summon|summons|summoning|raise|raises|raising|"
    r"enter|enters|entering|become|becomes|recover|recovers|restore|restores|"
    r"build\s*up|buildup)\b|"
    r"\bprevent(?:s|ing)?\b[^.,;]*?\bfrom\s+"
    r"(?:gaining|granting|generating|creating|summoning|raising|recovering|restoring|building)\b",
    re.I,
)
_NEGATED_INFLICT_RE = re.compile(
    r"\b(?:cannot|can't|unable\s+to|never|no\s+longer|do(?:es)?\s+not)\b[^.,;]*?\b"
    r"(?:inflict|inflicts|inflicting|apply|applies|applying|cause|causes|causing|"
    r"break|breaks|breaking|contributes?\s+to|build\s*up|buildup)\b|"
    r"\bprevent(?:s|ing)?\b[^.,;]*?\bfrom\s+"
    r"(?:inflicting|applying|causing|breaking|contributing|building)\b",
    re.I,
)
_CANNOT_SUPPORT_RE = re.compile(r"\bcannot\s+support\b", re.I)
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
    r"[.;]|,\s*|\b(?:and|but)\b|\bequal\s+to\b|"
    r"(?<!\bunable )(?<!\bnot )\bto\b(?=\s+(?:gain|grant|explode|trigger|deal|consume|generate|inflict|create))",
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
    "IsBlasphemy": (("enemy", "inflict", "curse"), ("player", "produce", "aura")),
    "Mark": (("enemy", "inflict", "mark"),),
    "Herald": (("player", "produce", "herald"),),
    "Aura": (("player", "produce", "aura"),),
    "AffectsPresence": (("player", "require", "presence"),),
    "ShieldSkill": (("player", "require", "shield"),),
    "CrossbowSkill": (("player", "require", "ammunition"),),
    "CrossbowAmmoSkill": (("player", "produce", "ammunition"),),
    "CreatesFissure": (("player", "produce", "fissure"),),
    "Detonator": (("player", "consume", "detonator"),),
    "Storm": (("player", "produce", "storm"),),
    "Plant": (("player", "produce", "plant"),),
    "Meta": (("player", "require", "meta_energy"),),
    "GeneratesEnergy": (("player", "produce", "meta_energy"),),
    "Invocation": (("player", "consume", "meta_energy"),),
    "EmpowersOtherSkill": (("player", "produce", "empower"),),
    "DamageOverTime": (("enemy", "inflict", "damage_over_time"),),
    "AppliesDecay": (("enemy", "inflict", "damage_over_time"),),
    "ActiveBlock": (("player", "produce", "block"),),
    "ReadiedStance": (("player", "produce", "stance"),),
    "EntersReadiedStance": (("player", "produce", "stance"),),
    "Shapeshift": (("player", "produce", "shapeshift"),),
    "ComboStacking": (("player", "produce", "combo"),),
}


# Single-pass word-indexed trigger dispatch for fast resource discovery.
_WORD_LOWER_RE = re.compile(r"[a-z]+")
_RESOURCE_ORDER: dict[str, int] = {res: idx for idx, (res, _) in enumerate(_RESOURCE_PATTERNS)}
_RESOURCE_BY_NAME: dict[str, re.Pattern[str]] = dict(_RESOURCE_PATTERNS)

# 3-char word prefixes that can trigger each resource pattern (strictly over-approximates matches).
_RESOURCE_TRIGGERS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("flask_charge", ("fla",)),
    ("charm_charge", ("cha",)),
    ("power_charge", ("pow",)),
    ("frenzy_charge", ("fre",)),
    ("endurance_charge", ("end",)),
    ("rage", ("rag",)),
    ("glory", ("glo",)),
    ("valour", ("val",)),
    ("strength", ("str",)),
    ("dexterity", ("dex",)),
    ("intelligence", ("int",)),
    ("parried", ("par",)),
    ("daze", ("daz",)),
    ("bleeding", ("ble", "blo")),
    ("freeze", ("fre", "fro")),
    ("chill", ("chi",)),
    ("ignite", ("ign", "fla")),
    ("shock", ("sho",)),
    ("electrocute", ("ele",)),
    ("poison", ("poi",)),
    ("pin", ("pin",)),
    ("blind", ("bli",)),
    ("heavy_stun", ("hea",)),
    ("armour_break", ("arm", "sun")),
    ("exposure", ("exp",)),
    ("withered", ("wit",)),
    ("maim", ("mai",)),
    ("hinder", ("hin",)),
    ("impale", ("imp",)),
    ("curse", ("cur",)),
    ("mark", ("mar",)),
    ("corpse", ("cor",)),
    ("companion", ("com",)),
    ("minion", ("min", "ske")),
    ("totem", ("tot", "bal")),
    ("trap", ("tra",)),
    ("banner", ("ban",)),
    ("warcry", ("war",)),
    ("offering", ("off",)),
    ("block", ("blo",)),
    ("deflect", ("def",)),
    ("dodge_roll", ("dod",)),
    ("low_life", ("low",)),
    ("full_life", ("ful",)),
    ("low_mana", ("low",)),
    ("life_leech", ("lee",)),
    ("mana_leech", ("lee",)),
    ("life_flask", ("fla",)),
    ("mana_flask", ("fla",)),
    ("flask", ("fla",)),
    ("charm", ("cha",)),
    ("stance", ("sta",)),
    ("shapeshift", ("sha",)),
    ("stealth", ("ste",)),
    ("guard", ("gua",)),
    ("fire_infusion", ("fir",)),
    ("cold_infusion", ("col",)),
    ("lightning_infusion", ("lig",)),
    ("infusion", ("inf",)),
    ("remnant", ("rem",)),
    ("herald", ("her",)),
    ("elemental_ailment", ("ele",)),
    ("immobilise", ("imm",)),
    ("ammunition", ("amm", "cro", "rel", "loa")),
    ("grenade", ("gre",)),
    ("heat", ("hea",)),
    ("fissure", ("fis",)),
    ("detonator", ("det", "fla", "gas")),
    ("storm", ("sto",)),
    ("aura", ("aur",)),
    ("presence", ("pre",)),
    ("shield", ("shi",)),
    ("meta_energy", ("inv", "gai", "tri", "con", "max")),
    ("empower", ("emp",)),
    ("damage_over_time", ("dam", "dec")),
    ("combo", ("com",)),
    ("aftershock", ("aft",)),
    ("unholy_might", ("unh",)),
    ("onslaught", ("ons",)),
    ("arcane_surge", ("arc",)),
    ("tailwind", ("tai",)),
    ("surrounded", ("sur",)),
    ("thorns", ("tho",)),
    ("volatile", ("vol",)),
    ("hazard", ("haz",)),
    ("plant", ("pla", "ove")),
    ("unarmed", ("una",)),
    ("shrine", ("shr",)),
    ("honourbound", ("hon",)),
    ("cull", ("cul",)),
)

_PREFIX_TO_RES: dict[str, list[tuple[str, re.Pattern[str]]]] = {}
for _r_name, _trigs in _RESOURCE_TRIGGERS:
    _r_pat = _RESOURCE_BY_NAME[_r_name]
    for _tr in _trigs:
        _PREFIX_TO_RES.setdefault(_tr, []).append((_r_name, _r_pat))
# Ensure any pattern without explicit trigger still gets checked as fallback.
_UNTAGGED_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = tuple(
    (res, pat) for res, pat in _RESOURCE_PATTERNS if res not in {r for r, _ in _RESOURCE_TRIGGERS}
)


def is_preserve_or_amplify(text: str) -> bool:
    """Return True if a quote preserves, saves, doubles, or counts-as-consuming a resource."""
    return bool(_PRESERVE_OR_AMPLIFY_RE.search(text or ""))


def _find_resources(text: str) -> list[str]:
    found: list[str] = []
    seen: set[str] = set()
    tl = text.lower()

    def add_res(r: str) -> None:
        if r not in seen:
            seen.add(r)
            found.append(r)

    # 1. Fixed mechanic patterns gated by 3-char word prefixes
    candidates: list[tuple[str, re.Pattern[str]]] = []
    cand_seen: set[str] = set()
    for w in _WORD_LOWER_RE.findall(tl):
        if len(w) >= 3:
            bucket = _PREFIX_TO_RES.get(w[:3])
            if bucket:
                for item in bucket:
                    if item[0] not in cand_seen:
                        cand_seen.add(item[0])
                        candidates.append(item)
    for item in _UNTAGGED_PATTERNS:
        if item[0] not in cand_seen:
            cand_seen.add(item[0])
            candidates.append(item)

    if candidates:
        candidates.sort(key=lambda x: _RESOURCE_ORDER[x[0]])
        for res, pat in candidates:
            if res == "flask" and ("life_flask" in seen or "mana_flask" in seen or "flask_charge" in seen):
                continue
            if res == "charm" and "charm_charge" in seen:
                continue
            if res == "infusion" and any(r in seen for r in ("fire_infusion", "cold_infusion", "lightning_infusion")):
                continue
            if pat.search(text):
                add_res(res)

    if "charge" in tl:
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
    lines = entity_text(entity)
    neg_inflict_res = {
        res for line in lines for clause in _CLAUSE_SPLIT_RE.split(line)
        if not _CANNOT_SUPPORT_RE.search(clause) and _NEGATED_INFLICT_RE.search(clause)
        for res in _find_resources(clause)
    }

    # 1. Text lines
    for line in lines:
        if _MANA_EXEMPTION_RE.search(line):
            for resource in _find_resources(_MANA_EXEMPTION_RE.split(line, maxsplit=1)[1]):
                add("player", "require", resource, line)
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

        # Damage conversion / extra element lines ("converts X% to cold damage", "as extra fire damage")
        if _CONVERSION_GUARD_RE.search(line):
            for cm in _CONVERSION_TO_ELEM_RE.finditer(line):
                elem = cm.group(1).lower()
                add("player", "produce", f"{elem}_conversion", line)

        # Mechanical energy shield, mana, and spirit rules (skip plain flat/percent stat lines)
        if _MECH_CORE_STAT_RE.search(line):
            is_down = bool(_DOWNSIDE_RE.search(line))
            is_scl = bool(_SCALE_PER_RE.search(line))
            if _ES_WORD_RE.search(line):
                op_es = "scale_per" if is_scl else ("downside" if is_down else "require")
                add("player", op_es, "energy_shield", line)
            if _MANA_WORD_RE.search(line) and "mana flask" not in line.lower():
                op_m = "scale_per" if is_scl else ("downside" if is_down else "require")
                add("player", op_m, "mana", line)
            if _SPIRIT_WORD_RE.search(line):
                op_sp = "scale_per" if is_scl else ("downside" if is_down else "require")
                add("player", op_sp, "spirit", line)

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
            if _CANNOT_SUPPORT_RE.search(clause):
                continue
            c_res = _find_resources(clause)
            if not c_res:
                continue
            neg_consume = bool(_NEGATED_CONSUME_RE.search(clause))
            neg_consume_block = bool(_NEGATED_CONSUME_BLOCK_RE.search(clause))
            neg_produce = bool(_NEGATED_PRODUCE_RE.search(clause))
            neg_inflict = bool(_NEGATED_INFLICT_RE.search(clause))
            is_consume = bool(_CONSUME_RE.search(clause)) and not neg_consume and not neg_consume_block
            is_produce = bool(_PRODUCE_RE.search(clause)) and not neg_produce
            is_inflict = bool(_INFLICT_RE.search(clause)) and not neg_inflict
            is_payoff = bool(_PAYOFF_AFTER_RE.search(clause))
            is_require = bool(_REQUIRE_RE.search(clause))
            is_downside = bool(_DOWNSIDE_RE.search(clause)) or neg_produce or neg_inflict or neg_consume_block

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
                    if (
                        res in _ENEMY_DEBUFFS
                        and not is_downside
                        and not neg_inflict
                        and res not in neg_inflict_res
                        and re.search(r"\b(hits?|attacks?|spells?|damage)\b", clause, re.I)
                    ):
                        add("enemy", "inflict", res, line)
                    elif res in ("companion", "minion", "totem", "trap", "banner", "warcry", "offering", "block",
                                 "low_life", "full_life", "low_mana", "life_leech", "mana_leech", "flask",
                                 "life_flask", "mana_flask", "charm", "stance", "shapeshift", "stealth",
                                 "guard", "infusion", "fire_infusion", "cold_infusion", "lightning_infusion",
                                 "remnant", "herald", "ammunition", "grenade", "heat", "fissure",
                                 "detonator", "storm", "aura", "presence", "shield", "meta_energy",
                                 "empower", "damage_over_time", "combo", "aftershock", "thorns",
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


_PROFILE_TYPE_ELEMENTS: dict[str, str] = {
    "Fire": "fire",
    "Cold": "cold",
    "Lightning": "lightning",
    "Chaos": "chaos",
    "Physical": "physical",
    "CausesBurning": "fire",
}
_PROFILE_TYPE_DELIVERY: dict[str, str] = {
    "Attack": "attack",
    "Spell": "spell",
    "Melee": "melee",
    "RangedAttack": "ranged",
    "Projectile": "projectile",
    "ProjectilesFromUser": "projectile",
    "Barrageable": "projectile",
    "Area": "area",
    "Slam": "slam",
    "Strike": "strike",
    "DamageOverTime": "dot",
    "AppliesDecay": "dot",
    "Channel": "channel",
    "Nova": "nova",
    "Totemable": "totemable",
    "SummonsTotem": "totem",
    "CreatesMinion": "minion",
    "Minion": "minion",
    "Companion": "companion",
    "CreatesCompanion": "companion",
    "ThrowsTrap": "trap",
    "Warcry": "warcry",
    "Banner": "banner",
    "AppliesCurse": "curse",
    "IsBlasphemy": "curse",
    "Mark": "mark",
    "Herald": "herald",
    "Aura": "aura",
    "Meta": "meta",
    "Invocation": "meta",
    "TriggersOtherSkill": "meta",
    "ShieldSkill": "shield",
    "Shapeshift": "shapeshift",
    "UsableWhileShapeshifted": "shapeshift",
    "Storm": "storm",
    "Plant": "plant",
    "CrossbowSkill": "ammo",
    "CrossbowAmmoSkill": "ammo",
    "Detonator": "detonator",
    "CreatesFissure": "fissure",
    "EmpowersOtherSkill": "empower",
    "GeneratesInfusion": "infusion",
    "ConsumesInfusion": "infusion",
    "GeneratesRemnants": "remnant",
}
_PROFILE_WEAPON_MAP: dict[str, tuple[str, ...]] = {
    "Bow": ("bow",),
    "Crossbow": ("crossbow",),
    "One Hand Mace": ("mace", "one_handed"),
    "Two Hand Mace": ("mace", "two_handed"),
    "One Hand Sword": ("sword", "one_handed"),
    "Two Hand Sword": ("sword", "two_handed"),
    "One Hand Axe": ("axe", "one_handed"),
    "Two Hand Axe": ("axe", "two_handed"),
    "Spear": ("spear", "one_handed"),
    "Staff": ("staff", "two_handed"),
    "Wand": ("wand", "one_handed"),
    "Dagger": ("dagger", "one_handed"),
    "Claw": ("claw", "one_handed"),
    "Flail": ("flail", "one_handed"),
    "Talisman": ("talisman", "two_handed"),
    "Sceptre": ("sceptre", "one_handed"),
    "None": ("unarmed",),
}
_FIRE_WORD_AFTER = frozenset({
    "damage", "spell", "spells", "attack", "attacks", "skill", "skills",
    "resistance", "resistances", "infusion", "infusions", "exposure",
    "penetration", "affinity", "infused", "remnant", "remnants", "ground",
    "nova", "explosion", "hit", "hits", "ailment", "ailments",
})
_FIRE_WORD_BEFORE = frozenset({"of", "as", "extra", "non", "from", "with", "deals", "dealing"})

_WORD_EXACT_PROFILE: dict[str, tuple[tuple[str, str], ...]] = {
    # Elements & ailments
    "ignite": (("el", "fire"), ("ail", "ignite"), ("del", "dot")),
    "ignites": (("el", "fire"), ("ail", "ignite"), ("del", "dot")),
    "ignited": (("el", "fire"), ("ail", "ignite"), ("del", "dot")),
    "igniting": (("el", "fire"), ("ail", "ignite"), ("del", "dot")),
    "flammability": (("el", "fire"), ("ail", "ignite")),
    "burning": (("el", "fire"), ("del", "dot")),
    "cold": (("el", "cold"),),
    "ice": (("el", "cold"),),
    "frost": (("el", "cold"),),
    "freeze": (("el", "cold"), ("ail", "freeze")),
    "freezes": (("el", "cold"), ("ail", "freeze")),
    "freezing": (("el", "cold"), ("ail", "freeze")),
    "frozen": (("el", "cold"), ("ail", "freeze")),
    "chill": (("el", "cold"), ("ail", "chill")),
    "chills": (("el", "cold"), ("ail", "chill")),
    "chilled": (("el", "cold"), ("ail", "chill")),
    "chilling": (("el", "cold"), ("ail", "chill")),
    "lightning": (("el", "lightning"),),
    "shock": (("el", "lightning"), ("ail", "shock")),
    "shocks": (("el", "lightning"), ("ail", "shock")),
    "shocked": (("el", "lightning"), ("ail", "shock")),
    "shocking": (("el", "lightning"), ("ail", "shock")),
    "electrocute": (("el", "lightning"), ("ail", "electrocute")),
    "electrocutes": (("el", "lightning"), ("ail", "electrocute")),
    "electrocuted": (("el", "lightning"), ("ail", "electrocute")),
    "electrocuting": (("el", "lightning"), ("ail", "electrocute")),
    "electrocution": (("el", "lightning"), ("ail", "electrocute")),
    "chaos": (("el", "chaos"),),
    "poison": (("el", "chaos"), ("ail", "poison"), ("del", "dot")),
    "poisons": (("el", "chaos"), ("ail", "poison"), ("del", "dot")),
    "poisoned": (("el", "chaos"), ("ail", "poison"), ("del", "dot")),
    "poisoning": (("el", "chaos"), ("ail", "poison"), ("del", "dot")),
    "poisonous": (("el", "chaos"), ("ail", "poison"), ("del", "dot")),
    "wither": (("el", "chaos"), ("ail", "withered")),
    "withers": (("el", "chaos"), ("ail", "withered")),
    "withered": (("el", "chaos"), ("ail", "withered")),
    "withering": (("el", "chaos"), ("ail", "withered")),
    "decay": (("el", "chaos"), ("del", "dot")),
    "physical": (("el", "physical"),),
    "bleed": (("el", "physical"), ("ail", "bleeding"), ("del", "dot")),
    "bleeds": (("el", "physical"), ("ail", "bleeding"), ("del", "dot")),
    "bleeding": (("el", "physical"), ("ail", "bleeding"), ("del", "dot")),
    "impale": (("el", "physical"),),
    "impales": (("el", "physical"),),
    "impaled": (("el", "physical"),),
    "impaling": (("el", "physical"),),
    "sunder": (("el", "physical"), ("ail", "armour_break")),
    "sundered": (("el", "physical"), ("ail", "armour_break")),
    "pin": (("ail", "pin"),),
    "pinned": (("ail", "pin"),),
    "pinning": (("ail", "pin"),),
    "daze": (("ail", "daze"),),
    "dazed": (("ail", "daze"),),
    "dazes": (("ail", "daze"),),
    "dazing": (("ail", "daze"),),
    # Delivery
    "attack": (("del", "attack"),),
    "attacks": (("del", "attack"),),
    "spell": (("del", "spell"),),
    "spells": (("del", "spell"),),
    "melee": (("del", "melee"),),
    "projectile": (("del", "projectile"),),
    "projectiles": (("del", "projectile"),),
    "barrage": (("del", "projectile"),),
    "chain": (("del", "projectile"),),
    "chaining": (("del", "projectile"),),
    "fork": (("del", "projectile"),),
    "forking": (("del", "projectile"),),
    "pierce": (("del", "projectile"),),
    "pierces": (("del", "projectile"),),
    "piercing": (("del", "projectile"),),
    "slam": (("del", "slam"),),
    "slams": (("del", "slam"),),
    "strike": (("del", "strike"),),
    "strikes": (("del", "strike"),),
    "channel": (("del", "channel"),),
    "channelled": (("del", "channel"),),
    "channelling": (("del", "channel"),),
    "curse": (("del", "curse"),),
    "curses": (("del", "curse"),),
    "cursed": (("del", "curse"),),
    "cursing": (("del", "curse"),),
    "blasphemy": (("del", "curse"), ("del", "aura")),
    "mark": (("del", "mark"),),
    "marks": (("del", "mark"),),
    "marked": (("del", "mark"),),
    "marking": (("del", "mark"),),
    "herald": (("del", "herald"),),
    "heralds": (("del", "herald"),),
    "aura": (("del", "aura"),),
    "auras": (("del", "aura"),),
    "warcry": (("del", "warcry"),),
    "warcries": (("del", "warcry"),),
    "banner": (("del", "banner"),),
    "banners": (("del", "banner"),),
    "totem": (("del", "totem"),),
    "totems": (("del", "totem"),),
    "ballista": (("del", "totem"),),
    "ballistae": (("del", "totem"),),
    "minion": (("del", "minion"),),
    "minions": (("del", "minion"),),
    "skeleton": (("del", "minion"),),
    "skeletons": (("del", "minion"),),
    "companion": (("del", "companion"),),
    "companions": (("del", "companion"),),
    "shapeshift": (("del", "shapeshift"),),
    "shapeshifted": (("del", "shapeshift"),),
    "shapeshifting": (("del", "shapeshift"),),
    "wolf": (("del", "shapeshift"),),
    "werewolf": (("del", "shapeshift"),),
    "bear": (("del", "shapeshift"),),
    "wyvern": (("del", "shapeshift"),),
    "ammunition": (("del", "ammo"), ("weap", "crossbow")),
    "crossbow": (("del", "ammo"), ("weap", "crossbow")),
    "crossbows": (("del", "ammo"), ("weap", "crossbow")),
    "reload": (("del", "ammo"), ("weap", "crossbow")),
    "reloads": (("del", "ammo"), ("weap", "crossbow")),
    "reloading": (("del", "ammo"), ("weap", "crossbow")),
    "grenade": (("del", "grenade"),),
    "grenades": (("del", "grenade"),),
    "storm": (("del", "storm"),),
    "plant": (("del", "plant"),),
    "plants": (("del", "plant"),),
    "overgrow": (("del", "plant"),),
    "overgrown": (("del", "plant"),),
    "vines": (("del", "plant"),),
    "infusion": (("del", "infusion"),),
    "infusions": (("del", "infusion"),),
    "remnant": (("del", "remnant"),),
    "remnants": (("del", "remnant"),),
    "invocation": (("del", "meta"),),
    "invoked": (("del", "meta"),),
    "meta": (("del", "meta"),),
    "detonate": (("del", "detonator"),),
    "detonates": (("del", "detonator"),),
    "detonator": (("del", "detonator"),),
    "detonators": (("del", "detonator"),),
    "flammable": (("del", "detonator"),),
    "fissure": (("del", "fissure"),),
    "fissures": (("del", "fissure"),),
    "rage": (("del", "rage"),),
    "charge": (("del", "charge"),),
    "charges": (("del", "charge"),),
    "critical": (("del", "crit"),),
    # Defenses
    "mana": (("def", "mana"),),
    "armour": (("def", "armour"),),
    "evasion": (("def", "evasion"),),
    "evade": (("def", "evasion"),),
    "block": (("def", "block"), ("del", "shield")),
    "blocks": (("def", "block"), ("del", "shield")),
    "blocked": (("def", "block"), ("del", "shield")),
    "blocking": (("def", "block"), ("del", "shield")),
    "parry": (("def", "block"),),
    "parried": (("def", "block"),),
    "parries": (("def", "block"),),
    "deflect": (("def", "deflect"),),
    "deflection": (("def", "deflect"),),
    "spirit": (("def", "spirit"),),
    "reservation": (("def", "spirit"),),
    "ward": (("def", "ward"),),
    # Weapons (non-ambiguous)
    "bow": (("weap", "bow"),),
    "bows": (("weap", "bow"),),
    "quiver": (("weap", "bow"), ("weap", "quiver")),
    "quivers": (("weap", "bow"), ("weap", "quiver")),
    "mace": (("weap", "mace"),),
    "maces": (("weap", "mace"),),
    "sword": (("weap", "sword"),),
    "swords": (("weap", "sword"),),
    "axe": (("weap", "axe"),),
    "axes": (("weap", "axe"),),
    "spear": (("weap", "spear"),),
    "spears": (("weap", "spear"),),
    "staff": (("weap", "staff"),),
    "staves": (("weap", "staff"),),
    "quarterstaff": (("weap", "staff"),),
    "quarterstaves": (("weap", "staff"),),
    "wand": (("weap", "wand"),),
    "wands": (("weap", "wand"),),
    "dagger": (("weap", "dagger"),),
    "daggers": (("weap", "dagger"),),
    "talisman": (("weap", "talisman"),),
    "talismans": (("weap", "talisman"),),
    "sceptre": (("weap", "sceptre"),),
    "sceptres": (("weap", "sceptre"),),
    "buckler": (("weap", "shield"), ("del", "shield")),
    "unarmed": (("weap", "unarmed"),),
}


def extract_profile(entity: Mapping[str, Any]) -> EntityProfile:
    """Extract coarse combat profile (elements, ailments, delivery, weapons, defenses)."""
    elements: set[str] = set()
    ailments: set[str] = set()
    delivery: set[str] = set()
    weapons: set[str] = set()
    defenses: set[str] = set()

    kind = str(entity.get("kind", ""))
    types = entity.get("types") or ()
    type_set = set(types)

    for st in types:
        el = _PROFILE_TYPE_ELEMENTS.get(st)
        if el:
            elements.add(el)
        dl = _PROFILE_TYPE_DELIVERY.get(st)
        if dl:
            delivery.add(dl)
        if st == "Bow":
            weapons.add("bow")
        elif st == "Spear":
            weapons.add("spear")
        elif st == "ShieldSkill":
            weapons.add("shield")
        elif st in ("CrossbowSkill", "CrossbowAmmoSkill"):
            weapons.add("crossbow")

    for w in entity.get("weapons") or ():
        for mapped in _PROFILE_WEAPON_MAP.get(w, ()):
            weapons.add(mapped)

    if kind.startswith("unique:"):
        slot = kind.split(":", 1)[1]
        if slot == "quiver":
            weapons.add("bow")
            weapons.add("quiver")
        elif slot in ("bow", "crossbow", "mace", "sword", "axe", "spear", "staff", "wand", "dagger", "claw", "flail", "talisman", "sceptre", "shield", "focus"):
            weapons.add(slot)
        if slot == "shield":
            defenses.add("block")
            delivery.add("shield")
        elif slot == "focus":
            defenses.add("energy_shield")
            delivery.add("spell")

    gem_attr = ""
    if kind.endswith("_str"):
        gem_attr = "str"
    elif kind.endswith("_dex"):
        gem_attr = "dex"
    elif kind.endswith("_int"):
        gem_attr = "int"

    is_spirit_buff = (
        kind.startswith("skill:")
        and "HasReservation" in type_set
        and "Persistent" in type_set
        and "CreatesMinion" not in type_set
        and "CreatesCompanion" not in type_set
    )
    if is_spirit_buff:
        delivery.add("spirit_buff")

    parts = [str(entity.get("name") or ""), *entity_text(entity)]
    blob_low = " ".join(parts).lower()
    if blob_low:
        words = _WORD_LOWER_RE.findall(blob_low)
        buckets = {
            "el": elements,
            "ail": ailments,
            "del": delivery,
            "weap": weapons,
            "def": defenses,
        }
        allow_arrow_bow = not (
            kind.startswith("skill:") and ("CreatesMinion" in type_set or "Minion" in type_set or ("Spell" in type_set and "Attack" not in type_set))
        )
        n_w = len(words)
        for i, w in enumerate(words):
            prev_w = words[i - 1] if i > 0 else ""
            next_w = words[i + 1] if i + 1 < n_w else ""

            mapped = _WORD_EXACT_PROFILE.get(w)
            if mapped:
                for b_key, val in mapped:
                    buckets[b_key].add(val)

            if w == "elemental":
                elements.update(("fire", "cold", "lightning"))
                if next_w in ("ailment", "ailments"):
                    ailments.add("elemental_ailment")
            elif w == "fire":
                # Distinguish fire element from the verb "fire a projectile/arrow/bolt/volley"
                if (
                    next_w in _FIRE_WORD_AFTER
                    or prev_w in _FIRE_WORD_BEFORE
                    or (prev_w == "to" and i >= 2 and words[i - 2] in ("convert", "converts", "converted"))
                ):
                    elements.add("fire")
            elif w in ("shield", "shields"):
                if prev_w == "energy":
                    defenses.add("energy_shield")
                else:
                    weapons.add("shield")
                    delivery.add("shield")
            elif w in ("arrow", "arrows"):
                delivery.add("projectile")
                if allow_arrow_bow and not entity.get("weapons"):
                    weapons.add("bow")
            elif w == "blood" and next_w == "loss":
                elements.add("physical")
                ailments.add("bleeding")
                delivery.add("dot")
            elif w == "armour" and next_w in ("break", "breaks", "breaking"):
                elements.add("physical")
                ailments.add("armour_break")
            elif w == "broken" and next_w == "armour":
                elements.add("physical")
                ailments.add("armour_break")
            elif w in ("heavy", "heavily") and next_w in ("stun", "stuns", "stunned", "stunning"):
                ailments.add("heavy_stun")
            elif w == "damage" and next_w == "over" and i + 2 < n_w and words[i + 2] == "time":
                delivery.add("dot")
            elif w == "presence" and prev_w == "your":
                delivery.add("aura")
            elif w == "energy" and next_w != "shield" and prev_w in ("gain", "gains", "gaining", "maximum", "less", "more", "consume"):
                delivery.add("meta")
            elif w == "socketed" and prev_w in ("trigger", "triggers", "triggering"):
                delivery.add("meta")
            elif w == "gas" and next_w == "cloud":
                delivery.add("detonator")
            elif w == "life" and (prev_w in ("maximum", "low") or next_w in ("leech", "flask", "flasks")):
                defenses.add("life")
            elif w == "handed" and prev_w == "two":
                weapons.add("two_handed")

    return EntityProfile(
        elements=frozenset(elements),
        ailments=frozenset(ailments),
        delivery=frozenset(delivery),
        weapons=frozenset(weapons),
        defenses=frozenset(defenses),
        gem_attr=gem_attr,
        is_spirit_buff=is_spirit_buff,
    )
