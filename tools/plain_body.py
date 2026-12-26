"""Write a neutral Path of Building 2 character using the installed PoB data."""
import argparse
import json
from pathlib import Path
import xml.etree.ElementTree as ET

from scout.power import cached_catalog, setting

# All chosen values. PoB supplies the base item stats, class stats and gem requirements.
BODY = {
    "tree": "1_0", "target": "0_1", "level_range": (1, 100),
    "endgame_level": 72, "quality": 0, "support_slots": (2, 5),
    "weapon": {
        "One Hand Sword": (("Shortsword", "Sabre"), (2, 4), (17, 29)),
        "Two Hand Sword": (("Corroded Longsword", "Lithe Blade"), (3, 5), (22, 38)),
    },
    "weapon_rolls": {"physical": (24, 122), "speed": (8, 18)},
    "rolls": {"life": (15, 90), "elemental": (8, 33), "chaos": (0, 21),
              "attribute": (7, 29), "all_ring": (3, 12), "all_amulet": (3, 19)},
    # Slot, starter base, endgame base, suffixes.
    "armour": (
        ("Helmet", "Rusted Greathelm", "Warrior Greathelm", ("Fire", "Chaos", "Intelligence")),
        ("Body Armour", "Rusted Cuirass", "Steel Plate", ("Cold", "Chaos", "Strength")),
        ("Gloves", "Stocky Mitts", "Detailed Mitts", ("Lightning", "Chaos", "Dexterity")),
        ("Boots", "Rough Greaves", "Reefsteel Greaves", ("Fire", "Cold", "Strength")),
        ("Amulet", "Crimson Amulet", "Bloodstone Amulet", ("Lightning", "all_amulet", "Dexterity")),
        ("Ring 1", "Iron Ring", "Prismatic Ring", ("Fire", "Cold", "all_ring")),
        ("Ring 2", "Iron Ring", "Prismatic Ring", ("Lightning", "Chaos", "all_ring")),
        ("Belt", "Rawhide Belt", "Rawhide Belt", ("Fire", "Cold", "Lightning")),
    ),
    "implicit": {
        "Crimson Amulet": ("+15 to maximum Life",),
        "Bloodstone Amulet": ("+35 to maximum Life",),
        "Prismatic Ring": ("+8% to all Elemental Resistances",),
        "Iron Ring": ("Adds 1 to 3 Physical Damage to Attacks",),
        "Rawhide Belt": ("Has 1 Charm Slot", "35% increased Life Recovery from Flasks"),
    },
    # Utility consumables have no rare tier. Use white flasks and a rarity charm.
    "utility": (
        ("Flask 1", "Lesser Life Flask", "Ultimate Life Flask"),
        ("Flask 2", "Lesser Mana Flask", "Ultimate Mana Flask"),
        ("Charm 1", None, "Golden Charm"),
    ),
}

ATTRIBUTES = {"Strength": "str", "Dexterity": "dex", "Intelligence": "int"}


def ascendancies():
    tree = Path(setting("POB_DIR")) / "src/TreeData" / BODY["tree"] / "tree.json"
    classes = json.loads(tree.read_text(encoding="utf-8"))["classes"]
    return {asc["name"]: (cls, asc) for cls in classes for asc in cls["ascendancies"]}


def socket_gem(catalog, name, support, level, attributes, weapon):
    matches = [(key, gem) for key, gem in catalog.items() if gem["support"] == support
               and name.casefold() in (key.casefold(), gem["name"].casefold())]
    if len(matches) != 1:
        raise ValueError(f"Expected one socketable gem for {name!r}. Use the PoB skill ID if ambiguous.")
    key, gem = matches[0]
    weapons = gem["weapons"].split(", ") if gem.get("weapons") else []
    if weapons and not (weapon in weapons or weapon == "One Hand Sword" and "Dual Swords" in weapons):
        raise ValueError(f"{name} requires {gem['weapons']}.")
    legal = [row["gem"] for row in gem["levels"] if row["character"] <= level
             and all(row[attr] <= amount for attr, amount in attributes.items())]
    if not legal:
        raise ValueError(f"{name} exceeds the body's level or attributes.")
    return gem, dict(skillId=key, nameSpec=gem["name"], level=str(max(legal)),
                     quality=str(BODY["quality"]), enabled="true", enableGlobal2="true")


def create(ascendancy, weapon, level, skill, supports=()):
    classes = ascendancies()
    names = {name.casefold(): name for name in classes}
    asc_name = names.get(ascendancy.casefold())
    if not asc_name:
        raise ValueError(f"Unknown ascendancy {ascendancy!r}.")
    if weapon not in BODY["weapon"]:
        raise ValueError("Choose One Hand Sword or Two Hand Sword.")
    low, high = BODY["level_range"]
    if not low <= level <= high:
        raise ValueError(f"Level must be between {low} and {high}.")
    tier = int(level >= BODY["endgame_level"])
    capacity = BODY["support_slots"][tier]
    if len(supports) > capacity:
        raise ValueError(f"This body has {capacity} support sockets.")
    cls, asc = classes[asc_name]

    root = ET.Element("PathOfBuilding2")
    ET.SubElement(root, "Build", targetVersion=BODY["target"], level=str(level), className=cls["name"],
                  ascendClassName=asc_name, mainSocketGroup="1", characterLevelAutoMode="false")
    tree = ET.SubElement(root, "Tree", activeSpec="1")
    ET.SubElement(tree, "Spec", treeVersion=BODY["tree"], classInternalId=str(cls["integerId"]),
                  ascendancyInternalId=asc["internalId"], nodes="", masteryEffects="")
    items = ET.SubElement(root, "Items", activeItemSet="1", weaponSet="1")
    item_set = ET.SubElement(items, "ItemSet", id="1", weaponSet="1")

    def equip(slot, base, lines=(), rarity="RARE"):
        item_id = str(len(items.findall("Item")) + 1)
        implicit = BODY["implicit"].get(base, ())
        raw = [f"Rarity: {rarity}"]
        if rarity == "RARE":
            raw.append("Plain " + slot)
        raw.extend([base, f"Item Level: {level}", f"Quality: {BODY['quality']}",
                    f"Implicits: {len(implicit)}", *implicit, *lines])
        ET.SubElement(items, "Item", id=item_id).text = "\n".join(raw)
        ET.SubElement(item_set, "Slot", name=slot, itemId=item_id, active="false")

    bases, starter_flat, endgame_flat = BODY["weapon"][weapon]
    minimum, maximum = (starter_flat, endgame_flat)[tier]
    physical = BODY["weapon_rolls"]["physical"][tier]
    speed = BODY["weapon_rolls"]["speed"][tier]
    weapon_mods = (f"Adds {minimum} to {maximum} Physical Damage",
                   f"{physical}% increased Physical Damage", f"{speed}% increased Attack Speed")
    equip("Weapon 1", bases[tier], weapon_mods)
    # Ordinary one-hand swords grant Parry as an implicit. Leave it out of the
    # calculator item, and use two matching swords for skills that need both hands.
    if weapon == "One Hand Sword":
        equip("Weapon 2", bases[tier], weapon_mods)

    attributes = {key: cls[f"base_{key}"] for key in ATTRIBUTES.values()}
    rolls = {key: value[tier] for key, value in BODY["rolls"].items()}
    for slot, starter, endgame, suffixes in BODY["armour"]:
        mods = [f"+{rolls['life']} to maximum Life"]
        for suffix in suffixes:
            if suffix in ATTRIBUTES:
                amount = rolls["attribute"]
                attributes[ATTRIBUTES[suffix]] += amount
                mods.append(f"+{amount} to {suffix}")
            elif suffix.startswith("all_"):
                amount = rolls[suffix]
                attributes = {key: value + amount for key, value in attributes.items()}
                mods.append(f"+{amount} to all Attributes")
            elif amount := rolls["chaos" if suffix == "Chaos" else "elemental"]:
                mods.append(f"+{amount}% to {suffix} Resistance")
        equip(slot, (starter, endgame)[tier], mods)
    for slot, starter, endgame in BODY["utility"]:
        if base := (starter, endgame)[tier]:
            equip(slot, base, rarity="NORMAL")

    skills = ET.SubElement(root, "Skills", activeSkillSet="1")
    skill_set = ET.SubElement(skills, "SkillSet", id="1")
    group = ET.SubElement(skill_set, "Skill", enabled="true", mainActiveSkill="1",
                          set1="true", set2="false")
    socket_data = cached_catalog("socketable")
    catalog = socket_data["gems"]
    _, gem = socket_gem(catalog, skill, False, level, attributes, weapon)
    ET.SubElement(group, "Gem", gem)
    families = set()
    for name in supports:
        data, gem = socket_gem(catalog, name, True, level, attributes, weapon)
        keys = set(data.get("families") or ()) | {gem["skillId"]}
        if families & keys:
            raise ValueError(f"Duplicate support family for {name}.")
        families.update(keys)
        ET.SubElement(group, "Gem", gem)
    for _ in range(capacity - len(supports)):
        ET.SubElement(group, "Gem", enabled="false", nameSpec="", level="1", quality="0")
    # Keep PoB's automatic weapon skills disabled so the chosen gem is the
    # baseline for unnamed calculations and cannot borrow their conditions.
    for default in socket_data["defaults"][weapon]:
        disabled = ET.SubElement(skill_set, "Skill", enabled="false", slot=default["slot"],
                                 source="Default Attack", set1="true", set2="false")
        ET.SubElement(disabled, "Gem", skillId=default["id"], level="1", quality="0", enabled="true")

    ET.indent(root)
    return ET.ElementTree(root)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("ascendancy")
    parser.add_argument("weapon", choices=BODY["weapon"])
    parser.add_argument("level", type=int)
    parser.add_argument("skill")
    parser.add_argument("output", type=Path)
    parser.add_argument("--support", action="append", default=[], help="Repeat for each optional support.")
    args = parser.parse_args()
    try:
        tree = create(args.ascendancy, args.weapon, args.level, args.skill, args.support)
        tree.write(args.output, encoding="utf-8", xml_declaration=True)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
