-- Build the comparison items from this checkout's bases and spawn weights.
local function allowed(base, mod)
    for i, key in ipairs(mod.weightKey) do
        if base.tags[key] then return mod.weightVal[i] > 0 end
    end
    return false
end

local function package(base)
    local raw = {"Rarity: RARE", "Scout Standard", base.name, "Base Type Id: "..base.id,
                 "Item Level: 80", "Quality: 20"}
    local implicit = {}
    for line in (base.implicit or ""):gmatch("[^\n]+") do
        table.insert(implicit, itemLib.applyRange(line, 0.5))
    end
    table.insert(raw, "Implicits: "..#implicit)
    for _, line in ipairs(implicit) do table.insert(raw, line) end
    local ranged = base.type == "Bow" or base.type == "Crossbow"
    local mods = {}
    for _, id in ipairs({
        "LocalIncreasedPhysicalDamagePercent7",
        "LocalAddedPhysicalDamage9", "LocalAddedPhysicalDamageTwoHand9",
        base.tags.ranged and "LocalIncreasedAttackSpeed5" or "LocalIncreasedAttackSpeed8",
        "LocalIncreasedCriticalStrikeChance6", "GlobalTrapSkillGemLevelWeapon4",
        ranged and "GlobalProjectileSkillGemLevelWeapon4" or "GlobalMeleeSkillGemLevelWeapon4",
        ranged and "GlobalProjectileSkillGemLevelTwoHandWeapon4" or "GlobalMeleeSkillGemLevelTwoHandWeapon4"
    }) do
        local mod = assert(data.itemMods.Item[id], id)
        if mod.level <= 80 and allowed(base, mod) then
            table.insert(mods, id)
            table.insert(raw, itemLib.applyRange(mod[1], 0.5))
        end
    end
    return table.concat(raw, "\n"), mods
end

local catalog = {bases={}, classes={}, skills={}, names={}, casters={}}
for _, base in pairs(data.itemBases) do
    local w = base.weapon
    if base.tags.onehand or base.tags.twohand or base.type == "Shield" or base.type == "Focus" or base.type == "Quiver" then
        catalog.names[base.name] = base.type
    end
    if (base.type == "Wand" or base.type == "Sceptre") and not base.hidden and not base.tags.runeforged
        and not base.id:find("Unique") and (base.req.level or 0) <= 80 then
        table.insert(catalog.casters, {base=base.name, type=base.type, req=base.req})
    end
    if w and w.PhysicalMin and base.tags.weapon and not base.hidden and not base.tags.runeforged and not base.tags.not_for_sale
        and not base.id:find("Unique") and base.type ~= "Fishing Rod" and (base.req.level or 0) <= 80 then
        local raw, mods = package(base)
        table.insert(catalog.bases, {base=base.name, type=base.type, req=base.req, raw=raw, mods=mods,
            physical=(w.PhysicalMin+w.PhysicalMax)*w.AttackRateBase/2})
    end
end
for _, class in pairs(main.tree[latestTreeVersion].classes) do
    for _, asc in pairs(class.ascendancies or {}) do
        catalog.classes[asc.name] = {name=class.name, str=class.base_str, dex=class.base_dex, int=class.base_int}
    end
end
for _, gem in pairs(data.gems) do
    local e = gem.grantedEffect
    if e and not e.support then catalog.skills[e.id] = gem.weaponRequirements or "" end
end
return catalog
