-- Scout scenarios use the same CALCULATOR overrides as the search worker.
local power = {}

function power.options()
    local section, options = nil, {}
    for _, opt in ipairs(require("Modules.ConfigOptions")) do
        section = opt.section or section
        if opt.var and section ~= "Enemy Stats" and section ~= "Custom Modifiers"
            and (section ~= "General" or opt.var:match("^condition") or opt.var:match("^multiplier"))
            and (opt.type == "check" or opt.type == "count" or opt.type == "countAllowZero"
                 or opt.type == "integer" or opt.type == "float") then
            table.insert(options, {name=opt.var, label=StripEscapes(opt.label or opt.var),
                type=opt.type, section=section, requires=opt.ifOption})
        end
    end
    return options
end

function power.inventory(groups, isSupport)
    local list, slots = {}, {}
    for i, group in ipairs(groups) do
        if group.enabled then
            local record = {index=i, gems={}, source=group.source, noSupports=group.noSupports}
            for j, gem in ipairs(group.gemList) do
                if gem.enabled then
                    table.insert(record.gems, {index=j, id=gem.skillId, name=gem.nameSpec,
                        support=isSupport(gem) or false, level=gem.level})
                end
            end
            table.insert(list, record)
        end
    end
    for _, slot in ipairs(build.itemsTab.orderedSlots) do
        local item = build.itemsTab.items[slot.selItemId]
        if item then slots[slot.slotName] = item.title or item.name end
    end
    return list, slots
end

function power.matches(group, name)
    for _, gem in ipairs(group.gemList) do
        for _, effect in ipairs(gem.gemData and gem.gemData.grantedEffectList or {gem.grantedEffect}) do
            if effect.name:lower() == name:lower() or effect.id == name then return true end
        end
    end
end

local function configure(set, values)
    if not next(values) then return end
    local config = build.configTab
    local active = config.configSets[config.activeConfigSetId]
    for _, field in ipairs({"input", "placeholder"}) do
        local copy = copyTable(config[field])
        set(config, field, copy)
        set(active, field, copy)
    end
    for name, value in pairs(values) do config.input[name] = value end
    for _, field in ipairs({"modList","enemyModList","enemyLevel"}) do
        set(config, field, config[field])
    end
    config:BuildModList()
end

local function newGem(data, grants)
    local effect = assert(build.data.skills[data.id], "unknown gem "..data.id)
    local gem = assert(build.data.gems[build.data.gemForSkill[effect]], "no socketable gem for "..data.id)
    assert(gem.grantedEffect == effect, "secondary grant cannot be socketed independently: "..effect.name)
    local member = {gemId=gem.id, skillId=data.id, enabled=true, enableGlobal1=true, enableGlobal2=true,
        level=data.level or (effect.support and 1 or gem.naturalMaxLevel), quality=0,
        corruptLevel=0, statSet={index=1}, count=1}
    build.skillsTab:ProcessSocketGroup({gemList={member}})
    assert(member.gemData, "unusable gem "..effect.name)
    if effect.support then member.supportEffect = {grantedEffect=effect} end
    for _, extra in ipairs(gem.additionalGrantedEffects or {}) do
        if not extra.support then grants[extra.id] = extra.name end
    end
    return member
end

function power.run(op, chosen, measure, selectSkill, temporary, loop, isSupport)
    local groups = build.skillsTab.socketGroupList
    local grants, changed = {}, {}
    return temporary(function(set)
        configure(set, op.toggles)
        -- PoB may write back source levels and requirements during CALCULATOR.
        -- Isolate these writes even when a changed item grants the same skill.
        for _, group in ipairs(groups) do
            local gem = group.gemList[1]
            if gem and gem.fromItem then
                for _, key in ipairs({"level","reqLevel","reqStr","reqDex","reqInt"}) do
                    set(gem, key, gem[key])
                end
            end
        end
        -- Keep untouched instances (including level, quality and group settings).
        for _, patch in ipairs(op.groups) do
            local group = groups[patch.index]
            if not group then
                group = {enabled=true, gemList={}, label=""}
                set(groups, patch.index, group)
            end
            local list = {}
            for _, data in ipairs(patch.gems) do
                local gem = data.index and group.gemList[data.index] or newGem(data, grants)
                table.insert(list, gem)
            end
            set(group, "gemList", list)
            set(group, "enabled", #list > 0)
            if #list > 0 then changed[group] = true end
        end
        local function inspect(skill, env, row)
            local reason, missing = nil, {}
            local shield = env.player.itemList["Weapon 2"]
            local flags = skill.activeEffect.statSet.skillFlags
            if flags.disable or skill.disableReason or (flags.shieldAttack and (not shield or shield.type ~= "Shield")) then
                reason = skill.disableReason or "skill disabled by equipment"
            end
            local seen, applied = {}, {}
            for _, candidate in ipairs(env.player.activeSkillList) do
                seen[candidate.activeEffect.grantedEffect.id] = true
                if changed[candidate.socketGroup] then
                    for _, effect in ipairs(candidate.effectList or {}) do
                        if effect.srcInstance then applied[effect.srcInstance] = true end
                    end
                end
            end
            for group in pairs(changed) do
                for _, gem in ipairs(group.gemList) do
                    if isSupport(gem) and (group.noSupports or not applied[gem]) then reason = "unapplied support: "..gem.nameSpec end
                    if gem.reqLevel and gem.reqLevel > build.characterLevel then reason = "level: "..gem.nameSpec end
                end
            end
            for id, name in pairs(grants) do
                if not seen[id] then table.insert(missing, name) end
            end
            table.sort(missing)
            row.missing_grants = missing
            row.reason = reason
        end
        local function calculate(edit, removed)
            local row
            if op.skill then
                row = selectSkill(op.skill, edit, inspect, removed, op.index)
            else
                row = measure(chosen, removed, nil, inspect, edit)
            end
            if not row.skill then
                local target = op.skill or chosen.effect.name
                row.reason = "skill unavailable or grant not recreated: "..target
                for id, name in pairs(grants) do
                    if id == target or name:lower() == target:lower() then row.missing_grants = {name} end
                end
            end
            row.legal = not row.reason
            if not row.dps or row.dps <= 0 then
                row.dps = nil
                row.warning = "unresolved DPS; CALCULATOR may not recreate newly granted skills"
            end
            return row
        end
        local function equip(i)
            local swap = op.gear[i]
            if not swap then
                if #op.cut + #op.add > 0 then return loop(op, calculate) end
                return calculate({}, {})
            end
            swap.key = -i
            return loop(swap, function(item, defaults)
                for _, grant in ipairs(item and item.grantedSkills or {}) do
                    local effect = build.data.skills[grant.skillId]
                    grants[grant.skillId] = effect and effect.name or grant.skillId
                end
                for _, entries in pairs(defaults) do
                    for _, entry in ipairs(entries) do
                        if entry and entry.grantedEffectId then
                            grants[entry.grantedEffectId] = entry.name or entry.grantedEffectId
                        end
                    end
                end
                return equip(i+1)
            end)
        end
        return equip(1)
    end)
end

return power
