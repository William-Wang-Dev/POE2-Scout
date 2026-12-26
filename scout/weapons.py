"""Standard attack weapons and weapon-specific snapshot evidence."""
import re
from collections import Counter
import xml.etree.ElementTree as ET

from scout.support import _ONE_HAND_WEAPONS, _TWO_HAND_WEAPON_TYPES, eval_skill_type_expr

CASTERS = {"Wand", "Sceptre"}
TYPES = sorted((_ONE_HAND_WEAPONS | _TWO_HAND_WEAPON_TYPES | {"Trap"}) - {"None"})
SLOTS = {f"Weapon {hand}{suffix}": i for hand in (1, 2)
         for i, suffix in enumerate(("", " Swap", " Set 3"), 1)}


def weapon_type(value):
    for name in TYPES:
        if name.casefold() == value.strip().casefold():
            return name
    raise ValueError("Expected a weapon type: " + ", ".join(TYPES))


def compatible(entity, weapon):
    kind = entity["kind"]
    if not kind.startswith(("skill:", "support:")):
        return True
    if entity.get("weapons") and weapon not in entity["weapons"]:
        return False
    if "ShieldSkill" in entity.get("types", ()) and weapon not in _ONE_HAND_WEAPONS:
        return False
    if kind.startswith("support:"):
        tokens = entity.get("requires", ())
        specific = {"Bow", "Spear", "CrossbowAmmoSkill", "CrossbowSkill", "ShieldSkill"}
        available = {weapon}
        if weapon == "Crossbow":
            available.update({"CrossbowAmmoSkill", "CrossbowSkill"})
        if weapon in _ONE_HAND_WEAPONS:
            available.add("ShieldSkill")
        if specific.intersection(tokens) and not eval_skill_type_expr(tokens, (set(tokens)-specific) | available):
            return False
        # Some supports encode the restriction only in their first sentence.
        if any(line.startswith("Supports Bow Attacks") for line in entity.get("text", ())):
            return weapon == "Bow"
    return True


def standard(catalog, value):
    candidates = []
    for base in catalog["bases"]:
        if base["base"].casefold() == value.strip().casefold():
            return base
        if (base["type"].casefold() == value.strip().casefold()
                and (base["req"] or {}).get("level", 0) >= 60 and "Cannot load" not in base["raw"]):
            candidates.append(base)
    if not candidates:
        raise ValueError(f"No standard PoB attack weapon for {value!r}. Use a type or base name.")
    return max(candidates, key=lambda b: (b["physical"], b["base"]))


def holdings(path, names):
    items = ET.parse(path).find("Items")
    if items is None:
        return None
    active = items.find("ItemSet[@id='%s']" % items.get("activeItemSet", "1"))
    if active is None:
        return None
    held = set()
    for slot in active.findall("Slot"):
        if slot.get("name") not in SLOTS or slot.get("itemId", "0") == "0":
            continue
        item = items.find("Item[@id='%s']" % slot.get("itemId"))
        if item is not None:
            lines = (item.text or "").strip().splitlines()
            kind = next((names[line.strip()] for line in lines[1:3][::-1] if line.strip() in names), None)
            if not kind and len(lines) > 1 and lines[0].endswith("MAGIC"):
                # Magic titles include the base between the prefix and suffix.
                title = " " + lines[1].strip() + " "
                base = max((n for n in names if f" {n} " in title), key=len, default=None)
                kind = names.get(base)
            held.add(kind or "Unknown")
    return held


def node_pattern(weapon):
    family = weapon.split()[-1]
    pattern = r"quartersta(?:ff|ves)" if family == "Staff" else family + "s?"
    hands = "one" if weapon in _ONE_HAND_WEAPONS else "two"
    if weapon not in CASTERS:
        pattern += r"|martial weapons?"
    pattern += rf"|{hands}[- ]handed weapons?"
    if weapon not in CASTERS | {"Bow", "Crossbow", "Trap"}:
        pattern += rf"|{hands}[- ]handed melee weapons?"
    return re.compile(rf"\b(?:{pattern})\b", re.I)


def allocated_weapon_passives(tree):
    nodes, allocated, _ = tree
    pattern = re.compile("|".join(node_pattern(t).pattern for t in TYPES) + r"|\bdual wield", re.I)
    result = []
    for i in sorted(allocated):
        node = nodes[i]
        quotes = [line for line in node.get("stats", ()) if pattern.search(line)]
        if quotes:
            result.append(dict(node=i, name=node["name"], weapon_set=node["mode"], quotes=quotes))
    return result


def overview(entities, catalog, asc, paths, caveat):
    cls = catalog["classes"][asc]
    held = Counter()
    read = 0
    for path in paths:
        if path is not None:
            try:
                types = holdings(path, catalog["names"])
            except (OSError, ET.ParseError):
                continue
            if types is not None:
                held.update(types)
                read += 1
    unique_names = {e["name"] for e in entities if e["kind"].startswith("unique:")}
    skills = [e for e in entities if e["kind"].startswith("skill:act_") and e["id"] in catalog["skills"]
              and catalog["skills"][e["id"]] not in unique_names]
    nodes = [e for e in entities if e["kind"] in ("asc:"+asc, "notable")]
    rows = []
    for weapon in TYPES:
        if weapon in CASTERS:
            base = max((b for b in catalog["casters"] if b["type"] == weapon),
                       key=lambda b: ((b["req"] or {}).get("level", 0), b["base"]))
        else:
            base = standard(catalog, weapon)
        req = base["req"]
        match = node_pattern(weapon)
        refs = {"ascendancy_nodes": [], "notables": []}
        for e in nodes:
            quotes = [line for line in e["text"] if match.search(line)]
            if quotes:
                refs["notables" if e["kind"] == "notable" else "ascendancy_nodes"].append(
                    dict(uid=e["uid"], quotes=quotes))
        usable = {e["id"] for e in skills if compatible(e, weapon)}
        row = dict(type=weapon, base=base["base"], standard_rare=weapon not in CASTERS, requirements=req,
                   above_start={a: max(0, req.get(a, 0)-cls[a]) for a in ("str", "dex", "int")},
                   active_skills=len(usable), weapon_restricted=sum(bool(catalog["skills"][i]) for i in usable),
                   **refs)
        if caveat:
            row["sampled_builds"] = held[weapon] if read else None
        rows.append(row)
    result = dict(ascendancy=asc, class_start=cls, weapons=rows,
                  scope="Distinct primary active gems including unrestricted skills. Assumes compatible off hand. "
                        "Text matches include martial and handedness bonuses.")
    if caveat:
        result.update(caveat=caveat, sampled=read, missing=len(paths)-read,
                      holdings=dict(sorted(held.items())) if read else None)
    return result
