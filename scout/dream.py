"""Price a finite catalogue of combat conditions with PoB and find quoted leads."""
from functools import cached_property
from itertools import combinations
import json
import math
import re

from scout.database import ROOT
from scout.loopholes import (_WEAPON_FAMILIES, _resolve_ascs, _resolve_weapon,
                             entity_passes, load_modcache, sentence_passes)
from scout.power import LABEL, conditions, point_costs
from scout.support import entity_text, quote_is_verbatim, support_fits_skill

REFERENCE = ROOT / "data/dream_ranges.json"
MAX_BYTES = 5999
# Toggle, legal input, fact resource, search phrase. An empty phrase is a player/target state.
STATES = {
    "multiplierRage": (None, "rage", "rage"),
    "useFrenzyCharges": (True, "frenzy_charge", "frenzy charge"),
    "usePowerCharges": (True, "power_charge", "power charge"),
    "useEnduranceCharges": (True, "endurance_charge", "endurance charge"),
    "parryActive": (True, "parried", "parry"),
    "conditionEmpowered": (True, "empower", "empowered"),
    "warcryMode": ("MAX", "empower", "empower"),
    "conditionEnemyArmourBroken": (True, "armour_break", "break armour"),
    "conditionEnemyShocked": (True, "shock", "shock"),
    "conditionEnemyFrozen": (True, "freeze", "freeze"),
    "conditionEnemyChilled": (True, "chill", "chill"),
    "conditionEnemyIgnited": (True, "ignite", "ignite"),
    "conditionEnemyBleeding": (True, "bleeding", "bleeding"),
    "conditionEnemyPoisoned": (True, "poison", "poison"),
    "conditionEnemyDazed": (True, "daze", "daze"),
    "conditionEnemyHeavyStunned": (True, "heavy_stun", "heavy stun"),
    "conditionEnemyCursed": (True, "curse", "curse"),
    "conditionEnemyFireExposure": (True, "exposure", "fire exposure"),
    "conditionEnemyColdExposure": (True, "exposure", "cold exposure"),
    "conditionEnemyLightningExposure": (True, "exposure", "lightning exposure"),
    "multiplierWitheredStackCount": (10, "withered", "withered"),
    "bannerPlanted": (True, "banner", "banner"),
    "conditionLeechingLife": (True, "life_leech", "leech life"),
    "conditionLeechingMana": (True, "mana_leech", "leech mana"),
    "conditionFullLife": (True, "", ""),
    "conditionLowLife": (True, "", ""),
    "conditionFullMana": (True, "", ""),
    "conditionLowMana": (True, "", ""),
    "conditionEnemyFullLife": (True, "", ""),
    "conditionEnemyLowLife": (True, "", ""),
    "conditionMoving": (True, "", ""),
    "conditionStationary": (1, "", ""),
}
EXCLUSIVE = tuple(map(frozenset, (
    ("conditionFullLife", "conditionLowLife"),
    ("conditionFullLife", "conditionLeechingLife"),
    ("conditionFullMana", "conditionLowMana"),
    ("conditionFullMana", "conditionLeechingMana"),
    ("conditionEnemyFullLife", "conditionEnemyLowLife"),
    ("conditionMoving", "conditionStationary"),
)))
LAYERS = {
    "hits_per_second": ("increased attack speed", "more attack speed", "additional repeat"),
    "repeats": ("additional repeat", "strikes twice"),
    "flat_base": ("adds damage",),
    "gain_as_extra": ("gain damage as extra", "gains damage as extra"),
    "increased": ("increased damage",),
    "more": ("more damage",),
    "gem_level": ("level of skills",),
    "crit": ("critical hit chance", "critical damage bonus"),
    "enemy_hit_multiplier": ("penetrates resistance", "break armour", "invert resistances"),
    "resistance_or_armour_bypass": (),
}
SUPPLY = {
    **{f"{kind}_charge": rf"\b(?:gain|grants?|generates?)\b[^.,;]{{0,35}}\b{kind} charges?\b"
       for kind in ("frenzy", "power", "endurance")},
    "rage": r"\b(?:gain|grants?|generates?) (?:you )?(?:(?:up to your maximum|[\d()+#– -]+) )?rage\b",
    "parried": r"\b(?:appl\w*|inflict\w*) (?:(?:the|enemies with the) )?parried\b",
    "empower": r"\bempower(?:s|ing)? (?!medallion)\w",
    "armour_break": r"\bbreaks? (?:[\d%#+.()\-]+ )?armour\b",
    "freeze": r"\b(?:(?:chance to|always) freeze|freezes (?:all|nearby|the|enemies|targets))\b",
    "banner": r"\b(?:you can|activate the skill to) place .*\bbanner\b",
    "life_leech": r"\bleech(?:ed)? (?:as )?life\b",
    "mana_leech": r"\bleech(?:ed)? (?:as )?mana\b",
}
NO_SUPPLY = re.compile(r"\b(?:when you gain|if you would gain|magnitudes? of|"
                       r"(?:increased|more) chance to|"
                       r"cannot (?:gain|apply|inflict|shock|freeze|break|empower)|"
                       r"supports .{0,65}(?:which|that) (?:can )?(?:empower|inflict)|"
                       r"rare monsters grant|on dismembering|"
                       r"(?:on|per|for each) kill|(?:enemy|enemies) (?:killed|you kill|it culls)|when you kill)\b", re.I)
WATCH = {
    "frenzy_charge": "Count your Frenzy Charges just before the boss hit and see how many the skill spends.",
    "power_charge": "Count your Power Charges just before the boss hit and see how many the skill spends.",
    "endurance_charge": "Count your Endurance Charges just before the boss hit and see how many the skill spends.",
    "rage": "Watch your Rage counter through the setup and check how much remains at the boss hit.",
    "parried": "Check for the Parried debuff immediately before the payoff hit and again after any setup hit.",
    "empower": "Check that the payoff attack receives an Empower and that a setup attack did not spend it first.",
    "armour_break": "Check that the boss reaches fully broken Armour before the payoff hit.",
    "shock": "Check the boss’s displayed Shock magnitude when the payoff hits.",
    "freeze": "Check whether the boss is still Frozen on the payoff hit.",
    "withered": "Count Withered stacks on the boss when the payoff hits.",
}


def price_conditions(probe, names):
    floor = probe(())
    scores = {(): floor}
    for name in names:
        scores[name,] = probe((name,))
    live = {key[0] for key, dps in scores.items()
            if key and dps is not None and not math.isclose(dps, floor, rel_tol=1e-8)}
    # Sample known interactions even if an ingredient is inert on its own.
    interactions = (("conditionEmpowered", "warcryMode"),)
    pairs = set(combinations(sorted(live), 2))
    pairs.update(pair for pair in interactions if set(pair) <= names.keys())

    def compatible(key):
        return all(len(group.intersection(key)) <= 1 for group in EXCLUSIVE)

    def price(key):
        if key not in scores and compatible(key):
            scores[key] = probe(key)

    for key in sorted(pairs):
        price(key)
        if scores.get(key) is not None and scores[key] > floor:
            live.update(key)

    def ranked(size=None):
        return sorted((key for key, dps in scores.items()
                       if dps is not None and dps > floor and (size is None or len(key) == size)),
                      key=lambda key: (-scores[key], len(key), key))

    if len(live) <= 7:
        for size in range(3, len(live) + 1):
            for key in combinations(sorted(live), size):
                price(key)
    else:
        contested = set().union(*(group & live for group in EXCLUSIVE if len(group & live) > 1))
        shared = live - contested
        for size in range(len(contested) + 1):
            for choices in combinations(sorted(contested), size):
                pick = set(choices)
                if compatible(pick) and all(not compatible(pick | {name}) for name in contested - pick):
                    price(tuple(sorted(shared | pick)))
        for size in range(3, len(live) + 1):
            next_keys = {tuple(sorted((*key, name))) for key in ranked(size - 1)[:4] for name in live - set(key)}
            if not next_keys:
                break
            for key in sorted(next_keys):
                price(key)
    return floor, (ranked() or [()])[0], ranked(1), ranked(2)[:3], scores


def floor_row(power, session, skill=None, stat_set=None, swaps=(), weapon_set=None, **extra):
    op = dict(power.edits(session, skill, swaps).op, stat_set=stat_set, dream=True,
              toggles={"warcryMode": "AVERAGE"}, identify=True, **extra)
    if weapon_set is not None:
        op["weapon_set"] = weapon_set
    if skill and skill.startswith("skill:"):
        op["skill"] = power.scout.lookup(skill)["id"]
    row = session.ask(**op, dream_details=True)
    if not row.get("legal") or row["dps"] is None:
        raise ValueError(row.get("reason", "Unresolved PoB damage."))
    if op["add"] or op["cut"]:
        nodes = session.scenario_tree[0]
        _, asc = point_costs(nodes, op, session.info["inspection"]["ascendancy_points"], 0)
        if asc["allocated"] > 8:
            raise ValueError("More than 8 ascendancy points allocated.")
    return row, op


def slot_for(entity):
    family, _, kind = entity["kind"].partition(":")
    return kind if family == "unique" else {"support": "Support socket", "skill": "Skill socket"}.get(family, "Passive tree")


class Leads:
    def __init__(self, scout, row, ascendancy):
        self.scout, self.ascendancy = scout, ascendancy
        self.entities = {e["uid"]: e for e in scout.entities}
        by = scout.power.entities.by
        record = row["recorded"]
        self.slots = {by["node"].get(node): "Passive tree" for node in record["nodes"]}
        self.slots.update({by["unique"].get(name): slot for slot, name in (record["item_slots"] or {}).items()})
        for active, *supports in record["links"]:
            if active in by["skill"]:
                self.slots[by["skill"][active]] = "Active skill"
            for support in supports:
                if support in by["skill"]:
                    self.slots[by["skill"][support]] = self.entities.get(by["skill"].get(active), {}).get("name", "Support socket")
        for skill_id, weapon_set in (record.get("other_skills") or {}).items():
            if skill_id in by["skill"]:
                self.slots.setdefault(by["skill"][skill_id], f"Set {weapon_set} skill (verify swap)")
        self.target = self.entities.get(by["skill"].get(row["target_id"]), {})
        self.weapon = row.get("weapon_type")
        self.attack = row.get("delivery") == "attack" or "Attack" in self.target.get("types", ())
        self.hit_type = row.get("hit_type", "").lower()

    @cached_property
    def modcache(self):
        return load_modcache()[0]

    @cached_property
    def foreign_skills(self):
        return frozenset(name for name, in self.scout.db.execute("""
            SELECT resource FROM fact JOIN entity USING (uid) WHERE op='grant_skill'
            GROUP BY resource HAVING MIN(kind LIKE 'asc:%') = 1 AND MAX(kind = ?) = 0
        """, (f"asc:{self.ascendancy}",)))

    def quote(self, uid, line, blind=None):
        entity = self.entities[uid]
        if not quote_is_verbatim(entity, line):
            return None
        translated = next((r for r in entity.get("lines", []) if line in r["text"]), None)
        if translated is not None:
            blind = translated.get("unmodelled", False)
        elif blind is None and self.modcache and not entity.get("id"):
            blind = self.modcache.is_blind(line, line)
        return dict(uid=uid, quote=line, slot=self.slots.get(uid, slot_for(entity)),
                    pob_reads=None if blind is None else not blind)

    def supply(self, uid, resource, phrase):
        if not resource:
            return []
        expr = SUPPLY.get(resource, rf"\b(?:inflicts?|appl(?:y|ies|ying)|chance to|always) (?:(?:the|a|an|\d+%|#%) )?{re.escape(phrase)}\w*\b")
        if resource == "curse":
            expr = r"\bcurses? (?:a target|the target|all enemies|enemies)\b"
        entity = self.entities[uid]
        lines = []
        for line in entity_text(entity):
            for sentence in re.split(r"(?<=[.!?])\s+", line):
                supplied = re.split(r"\binstead of\b", sentence, maxsplit=1, flags=re.I)[0]
                match = re.search(expr, supplied, re.I)
                if not match or NO_SUPPLY.search(sentence):
                    continue
                if resource == "empower" and self.target:
                    requirement = re.search(r"\b(Slam|Strike|Spell|Attack)s?\b", supplied[match.start():], re.I)
                    if requirement and requirement[1].title() not in self.target.get("types", []):
                        continue
                lines.append(sentence)
        translated = {r["text"] for r in entity.get("lines", [])}
        return sorted(lines, key=lambda line: (line not in translated, len(line), line))

    def current(self, resource, phrase):
        for uid in sorted(self.slots.keys() & self.entities.keys(), key=lambda key: (self.slots[key].startswith("Set "), key)):
            slot = self.slots[uid]
            for line in self.supply(uid, resource, phrase):
                if (slot.startswith("Weapon 1") and re.search(r"while in (?:the )?off[- ]hand", line, re.I)
                        or slot.startswith("Weapon 2") and re.search(r"while in (?:the )?main[- ]hand", line, re.I)):
                    continue
                if match := self.quote(uid, line):
                    return match
        return None

    def find(self, phrases, resource=""):
        _, weapons = _resolve_weapon(self.weapon) if self.weapon else (None, None)
        families = frozenset(family for family, types in _WEAPON_FAMILIES.items()
                             if weapons and not weapons.isdisjoint(types))
        allowed = _resolve_ascs(self.scout.entities, None, self.ascendancy) if self.ascendancy not in (None, "", "None") else frozenset()
        found = {}
        for phrase in phrases:
            loopholes = self.scout.loopholes(query=phrase, ascendancy=self.ascendancy if allowed else None,
                                           weapon=self.weapon, attack_only=False, limit=30)["groups"]
            blind = {(r["uid"], r["quote"]): r["blind"] for rows in loopholes.values() for r in rows}
            hits = self.scout.search(phrase, limit=120)
            facts = self.scout.db.execute("SELECT DISTINCT uid FROM fact WHERE resource=? AND op IN ('produce','inflict')",
                                          (resource,)) if resource else ()
            for uid in dict.fromkeys([r["uid"] for r in hits] + [uid for uid, _ in blind] + [uid for uid, in facts]):
                entity = self.entities[uid]
                if not entity_passes(entity, allowed, self.foreign_skills, weapons, self.attack, True):
                    continue
                if not resource and entity["kind"].startswith("skill:") and not set(entity.get("types", ())) & {
                        "Buff", "Warcry", "Aura", "Curse", "Mark", "Persistent"}:
                    continue
                if not resource and any(line.endswith(":") and (
                        self.attack and re.search(r"\bspells?\b", line, re.I)
                        or not sentence_passes(line, weapons, families, self.attack, True))
                        for line in entity_text(entity)):
                    continue
                if not resource and entity["kind"].startswith("support:") and self.target:
                    if not support_fits_skill(entity, self.target):
                        continue
                words = phrase.casefold().split()
                lines = (self.supply(uid, resource, phrase) if resource else
                         [line for line in entity_text(entity) if all(word in line.casefold() for word in words)
                          and not re.search(r"\b(enemy|enemies|allies|minions|companions) (?:have|gain|deal)|\breduced\b|\bless\b", line, re.I)
                          and not (self.attack and re.search(r"\b(?:spell damage|cast speed|spells? (?:gain|deal|have))\b", line, re.I))])
                if translated := [line for line in lines if any(line == r["text"] for r in entity.get("lines", []))]:
                    lines = translated
                for line in lines:
                    if len(line) > 250 or (uid, line) in found or not sentence_passes(
                            line, weapons, families, self.attack, True):
                        continue
                    if phrase == "adds damage" and not re.search(r"\badds? [#\d()+. –-]+(?:to [#\d()+. –-]+)?\w* ?damage\b", line, re.I):
                        continue
                    tag = re.search(r"level of (?:all )?(Fire|Cold|Lightning|Chaos|Melee|Attack|Spell|Projectile) Skills", line, re.I)
                    if phrase == "level of skills" and tag and self.target and tag[1].title() not in self.target.get("types", ()):
                        continue
                    if match := self.quote(uid, line, blind.get((uid, line))):
                        found[uid, line] = match
        def rank(row):
            uid, quote = row["uid"], row["quote"]
            fits = not uid.startswith("support:") or support_fits_skill(self.entities[uid], self.target)
            numbers = re.findall(r"\d+(?:\.\d+)?", quote) if not resource else ()
            strength = max(map(float, numbers), default=0)
            translated = any(quote == line["text"] for line in self.entities[uid].get("lines", ()))
            return (not fits, uid in self.slots, -strength, not translated, len(quote), uid)

        ordered = sorted(found.values(), key=rank)
        distinct = {}
        for row in ordered:
            distinct.setdefault(self.entities[row["uid"]]["name"], row)
        chosen = list(distinct.values())[:2]
        if not self.scout.no_ladder and self.scout.database[1]:
            for row in chosen:
                row["usage_count"] = self.scout.usage(row["uid"])["builds"]
        return chosen

    def layer(self, key):
        if key == "enemy_hit_multiplier":
            if self.hit_type == "physical":
                return self.find(("break armour", "ignore armour"))
            if self.hit_type == "chaos":
                return self.find(("chaos resistance", "withered"))
            if self.hit_type:
                return self.find((f"{self.hit_type} exposure", "resistance inverted", "penetrates elemental resistance"))
        if key == "hits_per_second":
            return self.find(LAYERS[key] if self.attack else ("increased cast speed", "more cast speed", "additional repeat"))
        return self.find(LAYERS[key])


def dream(scout, build, skill, stat_set=None, swaps=(), weapon_set=None):
    power = scout.power
    with power.session(build, retain=False) as session:
        row, op = floor_row(power, session, skill, stat_set, swaps, weapon_set, record=True)
        names = {name: value if value is not None else row.get("max_rage")
                 for name, (value, _, _) in STATES.items()}
        names = {name: value for name, value in names.items()
                 if value and any(opt["name"] == name for opt in power.options)}
        op.update(skill=row["target_id"], index=row["group"], stat_set=row.get("stat_set"), record=False)

        def probe(keys):
            if not keys:
                return row["dps"]
            values = conditions(power.options, [dict(name=k, value=names[k]) for k in keys])
            after = session.ask(**(op | {"toggles": op["toggles"] | values,
                                     "external_parry": "parryActive" in keys}))
            same = all(after.get(key) == row.get(key) for key in ("skill", "delivery", "weapon_set", "stat_set"))
            return after["dps"] if after["legal"] and same else None

        floor, best, singles, pairs, scores = price_conditions(probe, names)
        leads = Leads(scout, row, session.info["inspection"]["ascendancy"])

    def settings(keys):
        return {key: names[key] for key in keys}

    def gap(keys):
        return dict(toggles=settings(keys), gain=round(scores[keys] - floor, 2))

    suppliers = {name: leads.current(*STATES[name][1:]) for name in sorted({k for keys in singles + pairs for k in keys})}
    gaps = [dict(gap(keys), supplier=suppliers[keys[0]]) for keys in singles]
    reference = json.loads(REFERENCE.read_text()) if REFERENCE.is_file() else {}
    cohort = reference.get("cohorts", {}).get(row.get("delivery"), {})
    layers, weak = {}, []
    for layer in LAYERS:
        value = (row.get("layers") or {}).get(layer)
        limits = cohort.get("ranges", {}).get(layer)
        peak = max(value) if isinstance(value, list) else value
        if isinstance(value, list):
            value = [round(v, 5) for v in value]
            if value[0] == value[1]:
                value = value[0]
        elif isinstance(value, float):
            value = round(value, 5)
        layers[layer] = {"value": value, "reference": limits}
        if value is None:
            layers[layer]["status"] = "not separable from PoB outputs"
        if peak is not None and limits and 0 <= peak < limits[0]:
            layers[layer]["weak"] = True
            weak.append((peak / limits[0], layer))

    checks = []
    for (name,) in singles[:3]:
        label = next(opt["label"] for opt in power.options if opt["name"] == name).rstrip(":?")
        checks.append(dict(toggle=name, watch=WATCH.get(STATES[name][1],
                           f"Verify this PoB condition on the boss hit — {label.lower()}.")))
    targets = [name for (name,) in singles[:2] if STATES[name][2]]
    targets += [layer for _, layer in sorted(weak)[:3 - len(targets)]]
    targets += [name for (name,) in singles if name not in targets and STATES[name][2]][:3 - len(targets)]
    hunt = {key: leads.find([STATES[key][2]], STATES[key][1]) if key in STATES else leads.layer(key)
            for key in targets}
    result = dict(label=LABEL, status="untested", skill=row["skill"], stat_set=row.get("stat_set"),
                  weapon_set=row["weapon_set"], dps_source=row["dps_source"], floor=round(floor, 2),
                  dream=dict(ceiling=round(scores[best], 2), toggles=settings(best)),
                  gaps=gaps, pairs=[gap(key) for key in pairs], layers=layers,
                  reference_n=cohort.get("n", 0), hunt=hunt, check_in_game=checks,
                  notes="Ceiling over tested states. Uptime is unpriced. Null supplier means no snapshot quote found. Hit layers can overlap. Enemy hit multiplier includes damage taken effects.")
    if pair_only := suppliers.keys() - {name for name, in singles}:
        result["pair_suppliers"] = {name: suppliers[name] for name in sorted(pair_only)}
    if any(row.get("unmet", {}).values()):
        result["unmet"] = row["unmet"]
    trim(result)
    return result


def trim(result):
    def size():
        return len(json.dumps(result, ensure_ascii=False, separators=(",", ":")).encode())
    if size() > MAX_BYTES:
        result["omitted"] = 0
    while size() > MAX_BYTES:
        if result["gaps"][3:]:
            result["gaps"].pop()
        else:
            candidates = max(result["hunt"].values(), key=len)
            candidates.pop()
        result["omitted"] += 1
