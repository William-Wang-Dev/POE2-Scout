"""Rule-breaking line finder for poe2-scout.

Lists single rule-breaking sentences grouped by kind of break, filtered by
class/ascendancy/weapon and flagged with PoB ModCache unread status (`blind`).
Every surfaced line is untested.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
from typing import Any, Mapping, Sequence

from scout.support import (
    _MAIN_WEAPON_SLOTS, _OFFHAND_ONE_HAND_SLOTS, _ONE_HAND_WEAPONS, _TWO_HAND_WEAPON_TYPES,
    collapse_duplicate_variants, collapse_support_tiers, entity_text, is_low_value_skill, is_two_handed_weapon,
)
from scout.weapons import TYPES as WEAPON_TYPES, compatible as weapon_compatible

ROOT = Path(__file__).resolve().parent.parent
UNVERIFIED = "untested"
GROUPS: tuple[str, ...] = (
    "forges_state", "keeps_state", "removes_cost", "raises_cap",
    "moves_actor", "changes_enemy", "replaces", "partial",
)
_FALLBACK_CLASS_ASCS: dict[str, tuple[str, ...]] = {
    "duelist": ("knight", "master_at_arms"), "warrior": ("titan", "warbringer", "smith_of_kitava"),
    "ranger": ("deadeye", "pathfinder"), "witch": ("infernalist", "blood_mage", "lich"),
    "sorceress": ("stormweaver", "chronomancer", "disciple_of_varashta"),
    "monk": ("invoker", "acolyte_of_chayula", "martial_artist"),
    "mercenary": ("witchhunter", "gemling_legionnaire", "tactician"),
    "huntress": ("amazon", "ritualist"), "druid": ("oracle", "shaman"),
    "shadow": ("assassin", "infiltrator"), "marauder": ("spirit_walker",),
}
_WEAPON_FAMILIES: dict[str, frozenset[str]] = {
    **_MAIN_WEAPON_SLOTS, "sceptre": frozenset({"Sceptre"}), "trap": frozenset({"Trap"}), "unarmed": frozenset({"None"}),
}
_ATTACK_NO_WEAP = frozenset({"Attack", "Warcry", "Buff", "Mark"})
_MODCACHE_CACHE: dict[tuple[str, int, int], "ModCache"] = {}
_TREE_CACHE: dict[tuple[str, int, int], dict[str, tuple[str, ...]]] = {}

_SENT_SPLIT_RE = re.compile(r"(?<=[.!?])\s+")
_MODCACHE_LINE_RE = re.compile(r'^c\["((?:[^"\\]|\\.)*)"\]=\{(nil|\{.*),(nil|"((?:[^"\\]|\\.)*)")\}$')
_LUA_UNESC_RE = re.compile(r"\\(.)")
_RANGE_NUM_RE = re.compile(r"\(\s*\d+(?:\.\d+)?\s*[-–]\s*\d+(?:\.\d+)?\s*\)|[+-]?\d+(?:\.\d+)?")
_ALPHA_RE = re.compile(r"[a-z]{2,}")
_WS_RE = re.compile(r"\s+")
_GRANTS_RE = re.compile(r"Grants\s+Skill:\s*(?:Level\s*(?:\(\d+-\d+\)|\d+)\s*)?(.+?)(?:\s*$|\s*\()", re.I)

_MINION_RE = re.compile(r"\b(?:minions?|skeletons?|zombies?|spectres?|undead|offerings?)\b", re.I)
_TOTEM_RE = re.compile(r"\b(?:totems?|ballistae?)\b", re.I)
_SHAPESHIFT_RE = re.compile(r"\b(?:shapeshift(?:s|ed|ing)?|werewolf|bear\s+form|wolf\s+form|wyvern|talismans?)\b", re.I)
_SPELL_ONLY_RE = re.compile(r"\b(?:supports?\s+spells?\b|spell\s+skills?\b|fire\s+spells?\b|cold\s+spells?\b|lightning\s+spells?\b|chaos\s+spells?\b|nova\s+skills?\b)", re.I)
_WEAPON_STEMS = {
    "bow": r"bows?|quivers?", "crossbow": r"crossbows?", "mace": r"maces?", "sword": r"swords?",
    "axe": r"axes?", "spear": r"spears?", "staff": r"(?:quarter)?staves|(?:quarter)?staff",
    "dagger": r"daggers?", "claw": r"claws?", "flail": r"flails?", "talisman": r"talismans?",
    "wand": r"wands?", "sceptre": r"sceptres?",
}
_OTHER_WEAPON_RE: dict[str, re.Pattern[str]] = {
    fam: re.compile(rf"\b(?:(?:with|wielding)\s+(?:an?\s+)?(?:{st})|(?:{st})\s+(?:attacks?|skills?|damage|bolts?))\b", re.I)
    for fam, st in _WEAPON_STEMS.items()
}
_OTHER_WEAPON_RE["unarmed"] = re.compile(r"\b(?:while\s+unarmed|unarmed\s+(?:attacks?|melee|damage)|both\s+of\s+your\s+hand\s+slots\s+are\s+empty)\b", re.I)

_CANNOT_SUPPORT_RE = re.compile(r"^\s*cannot\s+support\b", re.I)
_REDUCED_CAP_RE = re.compile(r"\b(?:reduced|less)\s+maximum\b|-\d+\s+to\s+maximum\b", re.I)
_RULES: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("partial", re.compile(
        r"(?:^\+?\(?[1-9]\d?(?:-\d+)?\)?%\s+of\s+(?:armour|damage)\s+(?:also\s+applies|is\s+taken)\b|"
        r"\b\(?[1-9]\d?(?:-\d+)?\)?%\s+chance\s+(?:to\s+not|not\s+to|for\s+[^.,;]*\s+to\s+not)\s+(?:consume|spend|remove|lose|expend)|"
        r"\bchance\s+to\s+skip\s+spending\b|\b(?:inherent\s+loss|decay)\b[^.,;]*\b\d+%\s+slower\b|"
        r"\b\d+%\s+slower\b[^.,;]*(?:inherent\s+loss|decay|expire|expiry))", re.I)),
    ("moves_actor", re.compile(
        r"\b(?:instead\s+of\s+(?:you|your\b(?!\s+(?:location|hand)))|"
        r"affect(?:s|ing)?\s+(?:allies|companions?|minions?)\b[^.,;]*\binstead\s+of\s+you|"
        r"taken\s+from\s+(?:your\s+)?(?:allies|companions?|minions?|totems?|mana|energy\s+shield|guard)\s+before|"
        r"share\s+[^.,;]*\bwith\s+(?:your\s+)?(?:allies|companions?|minions?)|"
        r"if\s+you\s+would\s+gain\s+a\s+charge,\s*(?:allies|companions?|minions?)|"
        r"(?:allies|companions?|minions?)(?:\s+in\s+your\s+presence)?\s+(?:also\s+)?(?:gain|inherit|receive|use)\b[^.,;]*\byour\b|"
        r"damage\s+taken\s+by\s+(?:your\s+)?(?:allies|companions?|minions?|totems?)|"
        r"when\s+[^.,;]*\b(?:you\s+or\s+(?:an?\s+|your\s+)?(?:ally|allies|companion|minion)|(?:an?\s+|your\s+)?(?:ally|allies|companion|minion)\s+(?:dies|blocks|parries|hits|kills|is\s+hit|takes|gains))|"
        r"sacrifices?\s+(?:a\s+|an\s+|your\s+)?(?:minion|companion|totem)\s+instead)\b", re.I)),
    ("keeps_state", re.compile(
        r"\b(?:(?:is|are)\s+not\s+removed|do(?:es)?\s+not\s+remove|cannot\s+be\s+removed|never\s+removed|without\s+removing|"
        r"do(?:es)?\s+not\s+expire|cannot\s+expire|never\s+expire|infinite\s+duration|"
        r"no\s+longer\s+(?:loses?|lose|expires?|removed|decays?)|(?:do(?:es)?\s+not|cannot|never)\s+(?:lose|decay)\b|"
        r"(?:unaffected|not\s+affected)\s+by\b)\b", re.I)),
    ("changes_enemy", re.compile(
        r"\b(?:below\s+0|below\s+zero|negative\s+(?:armour|resistances?)|"
        r"(?:enemies|enemy|targets?|monsters?)\b[^.,;]*\b(?:treated\s+as|set\s+to|inverted|have\s+no\s+(?:armour|evasion|resistances?)|cannot\s+(?:evade|block|regenerate))|"
        r"culling\s+strike\s+threshold\b|(?:enemies|enemy|targets?|monsters?)\b[^.,;]*\b(?:low\s+life|ailment|stun|freeze|shock)\s+threshold\b|"
        r"hits?\s+(?:ignore|cannot\s+be\s+evaded)|(?:armour|resistances?)\s+(?:is|are)\s+(?:treated\s+as|set\s+to|inverted)|"
        r"(?:raises?|increases?|doubles?)\s+(?:the\s+)?(?:enemy|enemies'?|target|targets'?)\s+(?:armour|evasion|resistances?|life|maximum\s+life|threshold))\b", re.I)),
    ("forges_state", re.compile(
        r"\b(?<!not\s)(?<!never\s)(?:count(?:s)?\s+as|treated\s+as|as\s+though|as\s+if|"
        r"always\s+(?:on|count(?:s)?\s+as|considered)|considered\s+(?:to\s+be\s+)?(?:on\s+|at\s+)?)\b", re.I)),
    ("removes_cost", re.compile(
        r"\b(?:do(?:es)?\s+not\s+(?:consume|spend|expend|require)|without\s+(?:consuming|spending|expending)|"
        r"no\s+longer\s+(?:consumes?|spends?|expends?|requires?|costs?)|"
        r"(?:uses?|costs?|spends?|consumes?|requires?)\s+(?:no|0)\s+(?:charges?|mana|life|rage|spirit|cooldown|energy|cost)|"
        r"(?:skills?|attacks?|spells?|flasks?|charms?)\s+(?:have|has)\s+no\s+(?:mana\s+|life\s+|spirit\s+|charge\s+)?(?:cost|charges?)|"
        r"no\s+(?:mana|life|spirit|charge)\s+cost|(?<!that\s)(?<!if\s)(?<!when\s)(?:has|have)\s+no\s+cooldown(?!\s+uses)|"
        r"(?:doesn't|does\s+not)\s+prevent\b)\b", re.I)),
    ("raises_cap", re.compile(
        r"\b(?:(?:have|has)\s+no\s+limit|no\s+(?:maximum\s+)?limit|unlimited|without\s+limit|"
        r"(?:can\s+)?overflow(?:s)?\b|excess\s+[a-z\s]{2,28}\s+is\s+applied\s+to|"
        r"double(?:d|s)?\s+(?:their\s+|your\s+)?maximum|maximum\s+[^.,;]{2,28}\s+is\s+doubled)|"
        r"(?:\+\(?[\d.\-]+\)?\s*(?:to\s+)?maximum|\badditional\s+maximum|\bcan\s+(?:have|inflict|apply|summon|place|hold)\s+(?:an\s+)?additional)\b[^.,;]*"
        r"\b(?:charges?|rage|glory|valour|combo|bleed(?:s|ing)?|poisons?|ignites?|shocks?|curses?|marks?|impales?|wither(?:ed)?|"
        r"totems?|minions?|companions?|traps?|banners?|infusions?|remnants?|aftershocks?|hazards?|fissures?|tailwind)\b", re.I)),
    ("replaces", re.compile(
        r"\b(?:instead\s+of|no\s+longer|count(?:s)?\s+as|applies?\s+to\b[^.,;]*\bas\s+well|"
        r"also\s+(?:applies|apply|contributes|contribute|affects|affect)\s+to|"
        r"consumes?\s+parried\b[^.,;]*\bto\s+grant\b[^.,;]*\bcharges?)\b", re.I)),
)


def _slug(s: str) -> str: return re.sub(r"[^a-z0-9]+", "_", (s or "").strip().lower()).strip("_")
def _norm_mod(line: str) -> str: return _WS_RE.sub(" ", _RANGE_NUM_RE.sub("#", (line or "").strip().lower())).strip()


def _detect_pob_dir(root: Path = ROOT) -> Path | None:
    if not os.getenv("POB_DIR"):
        try: import tools.pobcalc  # noqa: F401
        except Exception: pass
    if os.getenv("POB_DIR"):
        return Path(os.environ["POB_DIR"])
    for env_file in (root / "env.sh", root / "local/env.sh"):
        if env_file.is_file():
            try:
                if m := re.search(r"""\bPOB_DIR=(?:"([^"]+)"|'([^']+)'|([^\s#]+))""", env_file.read_text(encoding="utf-8", errors="replace")):
                    return Path(next(g for g in m.groups() if g))
            except OSError:
                pass
    return root / "local/pob" if (root / "local/pob/src/Data/ModCache.lua").is_file() else None


class ModCache:
    def __init__(self, exact: dict[str, bool], norm: dict[str, bool]):
        self.exact, self.norm = exact, norm

    def is_blind(self, full_line: str, sent: str) -> bool | None:
        for text in (full_line.strip(), sent.strip()):
            if text in self.exact:
                val = self.exact[text]
                return False if (val and ("(" in text or "#" in text) and self.norm.get(_norm_mod(text)) is False) else val
            if (nv := self.norm.get(_norm_mod(text))) is not None:
                return nv
        return None


def load_modcache(modcache_path: str | Path | None = None) -> tuple[ModCache | None, dict[str, Any]]:
    path = Path(modcache_path) if modcache_path is not None else ((d / "src/Data/ModCache.lua") if (d := _detect_pob_dir()) else None)
    if path is None or not path.is_file():
        return None, {"available": False, "note": "ModCache.lua not installed; blind is null."}
    try:
        st = path.stat()
        ckey = (str(path.resolve()), st.st_mtime_ns, st.st_size)
        if ckey not in _MODCACHE_CACHE:
            exact: dict[str, bool] = {}
            norm: dict[str, bool] = {}
            unesc = lambda s: _LUA_UNESC_RE.sub(lambda m: {"n": "\n", "t": "\t", "r": "\r"}.get(m.group(1), m.group(1)), s)
            with path.open("r", encoding="utf-8", errors="replace") as fh:
                for raw in fh:
                    if not (m := _MODCACHE_LINE_RE.match(raw.rstrip("\r\n"))) or not (k := unesc(m.group(1)).strip()):
                        continue
                    blind = True if m.group(2) == "nil" else (False if m.group(4) is None else bool(_ALPHA_RE.search(unesc(m.group(4)).lower())))
                    exact[k] = False if (k in exact and not exact[k]) else blind
                    nk = _norm_mod(k)
                    norm[nk] = False if (nk in norm and not norm[nk]) else blind
            _MODCACHE_CACHE[ckey] = ModCache(exact, norm)
        mc = _MODCACHE_CACHE[ckey]
        return mc, {"available": True, "entries": len(mc.exact)}
    except OSError as exc:
        return None, {"available": False, "note": f"Could not read ModCache.lua ({exc}); blind is null."}


def _load_tree_classes(pob_dir: Path | None) -> dict[str, tuple[str, ...]]:
    tp = (pob_dir / "src/TreeData/1_0/tree.json") if pob_dir else None
    if tp is None or not tp.is_file():
        return {}
    try:
        st = tp.stat()
        ckey = (str(tp.resolve()), st.st_mtime_ns, st.st_size)
        if ckey not in _TREE_CACHE:
            raw = json.loads(tp.read_text(encoding="utf-8"))
            _TREE_CACHE[ckey] = {
                _slug(c["name"]): tuple(_slug(a["name"]) for a in (c.get("ascendancies") or ()) if a.get("name"))
                for c in (raw.get("classes") or ()) if c.get("name") and c.get("ascendancies")
            }
        return _TREE_CACHE[ckey]
    except (OSError, ValueError):
        return {}


def _resolve_weapon(weapon: str | None) -> tuple[str | None, frozenset[str] | None]:
    if weapon is None: return None, None
    ql = weapon.strip().casefold()
    for wt in WEAPON_TYPES:
        if wt.casefold() == ql: return wt, frozenset({wt})
    fam = ql[:-1] if ql.endswith("s") and ql[:-1] in _WEAPON_FAMILIES else ql
    if fam in _WEAPON_FAMILIES: return fam, _WEAPON_FAMILIES[fam]
    raise ValueError(f"Unknown weapon {weapon!r}.")


def _resolve_ascs(entities: Sequence[Mapping[str, Any]], cls_name: str | None, asc_name: str | None) -> frozenset[str] | None:
    present = {_slug(e["kind"].split(":", 1)[1]): e["kind"].split(":", 1)[1] for e in entities if str(e.get("kind", "")).startswith("asc:")}
    cmap = {**_FALLBACK_CLASS_ASCS, **_load_tree_classes(_detect_pob_dir())}
    cls_slugs = set(cmap[_slug(cls_name)]) if (cls_name and _slug(cls_name) in cmap) else None
    if cls_name is not None and cls_slugs is None: raise ValueError(f"Unknown class {cls_name!r}.")
    if asc_name is not None:
        aslug = _slug(asc_name)
        if cls_slugs is not None and aslug not in cls_slugs: raise ValueError(f"Ascendancy {asc_name!r} does not belong to class {cls_name!r}.")
        if aslug not in (set(present) | {s for vals in cmap.values() for s in vals}): raise ValueError(f"Unknown ascendancy {asc_name!r}.")
        return frozenset({present.get(aslug, asc_name.strip())})
    return frozenset(present[s] for s in cls_slugs if s in present) if cls_slugs is not None else None


def classify_sentence(sent: str) -> str | None:
    if _CANNOT_SUPPORT_RE.search(sent): return None
    for grp, pat in _RULES:
        if grp == "raises_cap" and _REDUCED_CAP_RE.search(sent): continue
        if pat.search(sent): return grp
    return None


def entity_passes(
    ent: Mapping[str, Any], allowed_ascs: frozenset[str] | None, foreign_skills: frozenset[str],
    weapon_types: frozenset[str] | None, attack_only: bool, include_all: bool,
) -> bool:
    kind, types = str(ent.get("kind", "")), set(ent.get("types") or ())
    if (kind.startswith("asc:") and allowed_ascs is not None and kind.split(":", 1)[1] not in allowed_ascs) or is_low_value_skill(ent, ""):
        return False
    if kind.startswith("skill:") and str(ent.get("name", "")).lower() in foreign_skills:
        return False
    if not include_all and (((types & {"Minion", "CreatesMinion"}) and "Companion" not in types)
                            or (types & {"SummonsTotem", "TotemsAreBallistae", "Shapeshift", "UsableWhileShapeshifted"})
                            or kind == "unique:talisman"):
        return False
    if weapon_types is None:
        return True
    if kind.startswith("skill:"):
        if ent.get("weapons"):
            return any(weapon_compatible(ent, wt) for wt in weapon_types)
        if attack_only:
            return bool(types & _ATTACK_NO_WEAP) and not ("Spell" in types and not (types & {"Warcry", "Buff", "Mark"}))
        return not ("ShieldSkill" in types and weapon_types.isdisjoint(_ONE_HAND_WEAPONS))
    if kind.startswith("support:"):
        req = set(ent.get("requires") or ())
        return any(weapon_compatible(ent, wt) for wt in weapon_types) and not (attack_only and "Spell" in req and not (req & {"Attack", "Hit", "Damage", "Warcry", "Buff", "Mark"}))
    if kind.startswith("unique:"):
        slot = kind.split(":", 1)[1]
        if slot in _MAIN_WEAPON_SLOTS:
            is_2h, _ = is_two_handed_weapon(ent)
            return (not weapon_types.isdisjoint(_MAIN_WEAPON_SLOTS[slot])
                    and not (is_2h and weapon_types.isdisjoint(_TWO_HAND_WEAPON_TYPES))
                    and not (not is_2h and weapon_types.isdisjoint(_ONE_HAND_WEAPONS)))
        if slot == "quiver":
            return "Bow" in weapon_types
        if slot in _OFFHAND_ONE_HAND_SLOTS:
            return not weapon_types.isdisjoint(_ONE_HAND_WEAPONS) and not (attack_only and slot in ("focus", "sceptre"))
    return True


def sentence_passes(sent: str, weapon_types: frozenset[str] | None, allowed_fams: frozenset[str], attack_only: bool, include_all: bool) -> bool:
    if (not include_all and (_MINION_RE.search(sent) or _TOTEM_RE.search(sent) or _SHAPESHIFT_RE.search(sent))) or (attack_only and _SPELL_ONLY_RE.search(sent)):
        return False
    if weapon_types is not None:
        mentioned = {f for f, pat in _OTHER_WEAPON_RE.items() if pat.search(sent)}
        if mentioned and mentioned.isdisjoint(allowed_fams):
            return False
        if weapon_types.isdisjoint(_ONE_HAND_WEAPONS) and re.search(r"\bwith\s+one[- ]handed\b|\bwhile\s+wielding\s+a\s+shield\b|\bwhile\s+dual\s+wielding\b", sent, re.I):
            return False
        if weapon_types.isdisjoint(_TWO_HAND_WEAPON_TYPES) and re.search(r"\bwith\s+two[- ]handed\b", sent, re.I):
            return False
    return True


def find_loopholes(
    entities: Sequence[Mapping[str, Any]], *, weapon: str | None = None, cls: str | None = None,
    ascendancy: str | None = None, query: str | None = None, attack_only: bool = True,
    include_all: bool = False, limit: int = 300, modcache_path: str | Path | None = None,
) -> dict[str, Any]:
    """Return filtered rule-breaking sentences grouped by kind of break."""
    if not isinstance(limit, int) or isinstance(limit, bool) or not (1 <= limit <= 500):
        raise ValueError("limit must be an integer from 1 to 500.")
    canon_weapon, weapon_types = _resolve_weapon(weapon)
    allowed_fams = frozenset(f for f, wts in _WEAPON_FAMILIES.items() if weapon_types and not weapon_types.isdisjoint(wts))
    allowed_ascs = _resolve_ascs(entities, cls, ascendancy)
    modcache, mc_info = load_modcache(modcache_path)
    q_words = [w.lower() for w in re.findall(r"\w+", query or "")]

    cleaned = collapse_duplicate_variants(collapse_support_tiers(sorted(entities, key=lambda e: str(e.get("uid", "")))), "")
    foreign_skills: set[str] = set()
    if allowed_ascs is not None:
        granters: dict[str, set[str]] = {}
        for ent in cleaned:
            for line in entity_text(ent):
                if isinstance(line, str) and "grants skill" in line.lower() and (m := _GRANTS_RE.search(line)):
                    granters.setdefault(m.group(1).strip().lower(), set()).add(str(ent.get("kind", "")))
        ok = {f"asc:{a}" for a in allowed_ascs}
        foreign_skills = {s for s, ks in granters.items() if ks and all(k.startswith("asc:") for k in ks) and ks.isdisjoint(ok)}

    buckets: dict[str, list[dict[str, Any]]] = {g: [] for g in GROUPS}
    seen: set[tuple[str, str]] = set()
    for ent in cleaned:
        if not entity_passes(ent, allowed_ascs, frozenset(foreign_skills), weapon_types, attack_only, include_all):
            continue
        uid, is_gem = str(ent["uid"]), str(ent.get("kind", "")).startswith(("skill:", "support:"))
        lines = [(line, None) for line in ent.get("text") or () if isinstance(line, str)]
        lines.extend((row["text"], row) for row in ent.get("lines") or ())
        for raw_line, translated in lines:
            sentences = [raw_line] if translated else _SENT_SPLIT_RE.split(raw_line)
            for sent in (s.strip() for s in sentences if s.strip()):
                if not sentence_passes(sent, weapon_types, allowed_fams, attack_only, include_all):
                    continue
                brk = classify_sentence(sent)
                if brk is None or (q_words and not all(w in f"{uid} {sent}".lower() for w in q_words)) or (uid, sent) in seen:
                    continue
                seen.add((uid, sent))
                blind = translated.get("unmodelled", False) if translated else (
                    None if (is_gem or modcache is None) else modcache.is_blind(raw_line, sent)
                )
                match = {"uid": uid, "quote": sent, "blind": blind}
                if translated and (condition := translated.get("condition")):
                    match["condition"] = condition
                buckets[brk].append(match)

    trimmed: dict[str, list[dict[str, Any]]] = {}
    remaining = limit
    for g in GROUPS:
        buckets[g].sort(key=lambda r: (0 if r["blind"] is True else (1 if r["blind"] is False else 2), r["uid"], r["quote"]))
        if rows := buckets[g][:remaining]:
            trimmed[g] = rows
            remaining -= len(rows)

    counts = {g: len(trimmed[g]) for g in GROUPS if g in trimmed}
    return {
        "label": UNVERIFIED,
        "filters": {"class": cls, "ascendancy": ascendancy, "weapon": canon_weapon,
                    "attack_only": attack_only, "all": include_all, "query": query, "limit": limit},
        "modcache": mc_info, "counts": counts, "total": sum(counts.values()), "groups": trimmed,
    }
