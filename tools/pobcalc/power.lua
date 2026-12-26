-- Scout scenarios use the same CALCULATOR overrides as the search worker.
local power = {}

-- Use the same level, quality, cost divisors and stat descriptions as GemTooltip.
local function gemDetails(effect)
    local gem = data.gems[data.gemForSkill[effect]]
    local level = 20
    if not effect.levels[level] then
        -- Some granted skills exist at a single nonstandard level.
        level = 0
        for n in pairs(effect.levels) do
            if type(n) == "number" and n <= 20 then level = math.max(n, level) end
        end
    end
    local base = effect.levels[level]
    if not base then return end
    local req = {level=base.levelRequirement}
    if gem then
        req.weapons = gem.weaponRequirements
        for _, attr in ipairs({"Str","Dex","Int"}) do
            req[attr] = calcLib.getGemStatRequirement(req.level or 1, gem["req"..attr] or 0, effect.support)
        end
    end
    local cost = setmetatable({}, {__jsontype="object"})
    for _, res in ipairs(data.costs) do
        if base.cost and base.cost[res.Resource] then
            local key = res.Resource:gsub("PerMinute$", "PerSecond")
            cost[key] = round(base.cost[res.Resource] / res.Divisor, 2)
        end
    end
    local result = {level=level, requirements=req, cost=cost, cooldown_seconds=base.cooldown or 0,
        stored_uses=base.storedUses, spirit_reservation=base.spiritReservationFlat,
        spirit_reservation_percent=base.spiritReservationPercent, stat_sets={}}
    if base.manaMultiplier then result.cost_multiplier_percent = 100 + base.manaMultiplier end
    local qualityShown = {}
    for i, set in ipairs(effect.statSets) do
        local values = set.levels[level] or set.levels[1] or {}
        local record = {label=set.label, crit_percent=values.critChance or base.critChance,
            attack_multiplier=values.baseMultiplier or base.baseMultiplier}
        local attack = (set.baseFlags and set.baseFlags.attack) or (gem and gem.tags.attack)
        if attack then
            local time = values.attackTime or base.attackTime
            if time then record.use_seconds = time / 1000 end
            record.attack_speed_percent = 100 + (values.attackSpeedMultiplier or base.attackSpeedMultiplier or 0)
        elseif not effect.support then
            record.use_seconds = effect.castTime or 0
        end
        local baseLines = {}
        for _, quality in ipairs({0, 20}) do
            local stats = calcLib.buildSkillInstanceStats({level=level, quality=quality}, effect, set)
            local ok, lines = pcall(data.describeStats, stats, set.statDescriptionScope)
            if not ok then lines = data.describeStats(stats, "skill_stat_descriptions") end
            local extra = {}
            for _, line in ipairs(lines) do
                if quality == 0 then
                    baseLines[line] = true
                elseif not baseLines[line] and not qualityShown[line] then
                    qualityShown[line] = true
                    table.insert(extra, line)
                end
            end
            if stats.base_spell_cast_time_ms then record.use_seconds = stats.base_spell_cast_time_ms / 1000 end
            local duration = stats.base_skill_effect_duration or stats.base_totem_duration
            record["quality_"..quality] = {text=#extra > 0 and extra or nil,
                stats=stats, duration_seconds=duration and duration / 1000}
        end
        result.stat_sets[i] = record
    end
    return result
end

function power.gems()
    local results = {}
    for id, effect in pairs(data.skills) do
        -- A malformed or incompletely exported effect must not hide other gems.
        local ok, detail = pcall(gemDetails, effect)
        if ok and detail then results[id] = detail end
    end
    return results
end

function power.socketable()
    local results = {gems={}, defaults={}}
    for _, gem in pairs(data.gems) do
        local effect = gem.grantedEffect
        if effect and effect.levels then
            local levels = {}
            for level, row in pairs(effect.levels) do
                if level <= (gem.naturalMaxLevel or 1) then
                    local required = {gem=level, character=row.levelRequirement or 1}
                    for _, attr in ipairs({"Str", "Dex", "Int"}) do
                        required[attr:lower()] = calcLib.getGemStatRequirement(required.character,
                            gem["req"..attr] or 0, effect.support)
                    end
                    table.insert(levels, required)
                end
            end
            results.gems[effect.id] = {name=gem.name, support=effect.support or false, levels=levels,
                weapons=gem.weaponRequirements, families=effect.gemFamily}
        end
    end
    for _, weapon in ipairs({"One Hand Sword", "Two Hand Sword"}) do
        local offHand = weapon == "One Hand Sword" and weapon or "Unarmed"
        local byOffHand = data.characterMeleeSkills[weapon]
        local groups = {}
        for hand, list in ipairs({byOffHand[offHand] or byOffHand.Any, data.characterMeleeSkills.Any[offHand]}) do
            for _, gem in ipairs(list or {}) do
                if gem then table.insert(groups, {slot="Weapon "..hand, id=gem.grantedEffectId}) end
            end
        end
        results.defaults[weapon] = groups
    end
    return results
end

function power.options()
    local section, options = nil, {}
    for _, opt in ipairs(require("Modules.ConfigOptions")) do
        section = opt.section or section
        if opt.var == "warcryMode" then
            table.insert(options, {name=opt.var, label=opt.label, type="list", choices={"AVERAGE", "MAX"}})
        elseif opt.var and section ~= "Enemy Stats" and section ~= "Custom Modifiers"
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
            local record = {index=i, gems={}, free_sockets=0, weapon_set=build.skillsTab:GetSocketGroupWeaponSet(group), source=group.source, noSupports=group.noSupports}
            for j, gem in ipairs(group.gemList) do
                if gem.enabled then
                    local effect = gem.gemData and gem.gemData.grantedEffect or gem.grantedEffect
                    table.insert(record.gems, {index=j, id=gem.skillId, name=gem.nameSpec,
                        support=isSupport(gem) or false, level=gem.level, quality=gem.quality,
                        meta=effect and effect.skillTypes and effect.skillTypes[SkillType.Meta]})
                elseif not gem.skillId and gem.nameSpec == "" then
                    record.free_sockets = record.free_sockets + 1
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

function power.inspect()
    local items, o = build.itemsTab, build.calcsTab.mainOutput
    local active = items.activeItemSet.weaponSet
    local used, ascPoints, _, _, set1, set2, set3 = build.spec:CountAllocNodes()
    local shared = set1 + set2 + set3 - math.max(set1, set2, set3)
    local questPoints = 0
    for _, act in ipairs(build.acts) do
        if act.level <= build.characterLevel then questPoints = act.questPoints end
    end
    local unspent = build.characterLevel - 1 + questPoints + (o.ExtraPoints or 0) - used + shared
    local result = {active_weapon_set=active, stats_weapon_set=build.calcsTab.mainEnv.weaponSet,
        ascendancy=build.spec.curAscendClassName, ascendancy_points=ascPoints,
        unspent_passive_points=unspent,
        level=build.characterLevel, items={}, flasks={}, notables={}, keystones={},
        resistances={fire=o.FireResist, cold=o.ColdResist, lightning=o.LightningResist, chaos=o.ChaosResist},
        attributes={Str=o.Str, Dex=o.Dex, Int=o.Int}, unreserved_spirit=o.SpiritUnreserved,
        charges_max={power=o.PowerChargesMax, frenzy=o.FrenzyChargesMax, endurance=o.EnduranceChargesMax}}
    for _, slot in ipairs(items.orderedSlots) do
        local item = items.items[slot.selItemId]
        if item then
            local record = {slot=slot.slotName, name=item.name or item.title, base=item.baseName,
                type=item.type, rarity=item.rarity, weapon_set=slot.weaponSet, active=not slot.weaponSet or slot.weaponSet == active,
                armour=item.armourData and item.armourData.Armour}
            if item.flaskData then
                record.charges_max = math.floor(item.flaskData.chargesMax)
                record.charges_used = item.flaskData.chargesUsed
                table.insert(result.flasks, record)
            else
                table.insert(result.items, record)
            end
        end
    end
    for id, n in pairs(build.spec.allocNodes) do
        if n.type == "Notable" or n.type == "Keystone" then
            local list = n.type == "Notable" and result.notables or result.keystones
            table.insert(list, {node=id, name=n.dn, ascendancy=n.ascendancyName,
                weapon_set=n.allocMode or 0, leaf=#n.depends == 1})
        end
    end
    for _, list in ipairs({result.notables, result.keystones}) do
        table.sort(list, function(a,b) return a.node < b.node end)
    end
    return result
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

local function parryOption()
    for _, opt in ipairs(require("Modules.ConfigOptions")) do
        if opt.var == "parryActive" then return opt.apply ~= nil end
    end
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

function power.damageLayers(actor)
    local skill = actor.mainSkill
    local o = actor.output
    local layers = {gem_level=skill.activeEffect.gemData and skill.activeEffect.level}
    if not o.TotalDPS or o.TotalDPS <= 0 or not skill.activeEffect.statSet.skillFlags.hit
        or skill.skillData.fakeHit or skill.activeEffect.statSet.skillFlags.fakeHit then return layers end
    layers.hits_per_second = o.AverageHit and o.AverageHit > 0 and o.TotalDPS / o.AverageHit or nil
    layers.repeats = o.Repeats and o.Repeats - 1
    local byType = {}
    local function add(key, val)
        if val then
            local range = layers[key]
            layers[key] = range and {math.min(range[1], val), math.max(range[2], val)} or {val, val}
        end
    end
    local function readHand(out, breakdown)
        if not out or not out.TotalDPS or out.TotalDPS <= 0 then return end
        local flat, summed, before, after = 0, 0, 0, 0
        for _, name in ipairs({"Physical", "Fire", "Cold", "Lightning", "Chaos"}) do
            flat = flat + ((out[name.."MinBase"] or 0) + (out[name.."MaxBase"] or 0)) / 2
            summed = summed + ((out[name.."SummedMinBase"] or 0) + (out[name.."SummedMaxBase"] or 0)) / 2
            before = before + (out[name.."StoredHitAvg"] or 0)
            after = after + (out[name.."HitAverage"] or 0)
            byType[name] = (byType[name] or 0) + (out[name.."StoredCombinedAvg"] or 0)
            local parts = breakdown and breakdown[name] and breakdown[name].damageTypes
            if parts then
                for _, part in ipairs(parts) do
                    if part.base then
                        add("increased", part.inc and tonumber(part.inc:sub(3)) or 1)
                        add("more", part.more and tonumber(part.more:sub(3)) or 1)
                    end
                end
            end
        end
        add("flat_base", flat > 0 and flat or nil)
        -- PoB conserves total base through conversion. Its summed base also includes gain as extra.
        add("gain_as_extra", flat > 0 and summed / flat or nil)
        add("crit", out.CritEffect)
        add("enemy_hit_multiplier", before > 0 and after / before or nil)
        if not o.AverageHit or o.AverageHit <= 0 then
            add("hits_per_second", out.AverageHit and out.AverageHit > 0 and out.TotalDPS / out.AverageHit or nil)
        end
    end
    local breakdown = actor.breakdown
    if o.MainHand then
        readHand(o.MainHand, breakdown and breakdown.MainHand)
        readHand(o.OffHand, breakdown and breakdown.OffHand)
    else
        readHand(o, breakdown)
    end
    local dominant, high = nil, 0
    for _, name in ipairs({"Physical", "Fire", "Cold", "Lightning", "Chaos"}) do
        if (byType[name] or 0) > high then dominant, high = name, byType[name] end
    end
    return layers, dominant
end

function power.run(op, chosen, measure, selectSkill, temporary, loop, isSupport, compareStatSets)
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
            if patch.weapon_set then
                for i = 1, 3 do set(group, "set"..i, i == patch.weapon_set) end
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
            local main = env.player.itemList["Weapon 1"]
            local skillFlags = skill.activeEffect.statSet.skillFlags
            local gem = skill.activeEffect.gemData
            local needs = gem and gem.weaponRequirements or ""
            if skillFlags.disable or skill.disableReason or (skillFlags.shieldAttack and (not shield or shield.type ~= "Shield")) then
                reason = skill.disableReason or "skill disabled by equipment"
            elseif needs:find("^Dual Swords") and not (main and main.type == "Two Hand Sword"
                    and needs:find("Two Hand Sword")) and not (shield and shield.base.tags.sword) then
                reason = "requires "..needs
            elseif needs == "Dagger & Parrying Shield, Dual Daggers" and not (shield and
                    (shield.type == "Dagger" or shield.type == "Shield" and
                     (shield.base.implicit or ""):find("Grants Skill: Parry"))) then
                reason = "requires "..needs
            elseif (needs == "Armoured Shield" or needs == "Any Shield") and (not shield
                    or shield.type ~= "Shield" or needs == "Armoured Shield" and (shield.armourData.Armour or 0) <= 0) then
                reason = "requires "..needs
            end
            if op.weapon_set and skill.socketGroup["set"..op.weapon_set] == false then
                reason = "skill unavailable in requested weapon set"
            end
            if op.weapon_set or op.price then
                local o = env.player.output
                local castRate = o.CastRate or o.Speed or 0
                local data = skill.skillData
                local cry = skillFlags.warcry and skill.activeEffect.grantedEffect.name:gsub(" Cry", ""):gsub("'s", ""):gsub(" ", "")
                row.action = {seconds=o.WarcryCastTime or (castRate > 0 and 1/castRate or o.Time),
                    damage_rate=o.Speed, cooldown=o.Cooldown or 0, cost={}, per_second={}, pools={},
                    empowers=cry and env.modDB:Sum("BASE", nil, "Num"..cry.."Empowers") or nil,
                    warcry_power=cry and o.WarcryPower or nil,
                    extra_empowers=cry and env.modDB:Sum("BASE", nil, "ExtraEmpoweredAttacks") or nil,
                    warcry_speed=cry and skill.skillModList:Sum("INC", skill.skillCfg, "WarcrySpeed") or nil,
                    burst_hits=data.averageBurstHits, previous_hit_more=data.damagePerFlicker,
                    followup_speed=data.flickersMoreSpeed and 1 + data.flickersMoreSpeed / 100 or nil,
                    hands={main=main and main.title, off=shield and shield.title}}
                for _, key in ipairs({"Mana", "Life", "EnergyShield", "Rage", "Ward", "Soul"}) do
                    local costKey = key == "EnergyShield" and "ES" or key
                    local name = key:lower()
                    row.action.cost[name] = (o[costKey.."Cost"] or 0)
                        + (o[costKey.."PercentCost"] or 0) * (o[key] or 0) / 100
                    row.action.per_second[name] = (o[costKey.."PerSecondCost"] or 0)
                        + (o[costKey.."PercentPerSecondCost"] or 0) * (o[key] or 0) / 100
                    if o[key] then
                        row.action.pools[name] = {cap=o[key.."Unreserved"] or o[key],
                            rate=math.max(0, o[key.."RegenRecovery"] or o[key.."Regen"] or 0),
                            leech=o[key.."LeechAmountPerHit"] or 0,
                            leech_rate=o[key.."LeechRateTotal"] or 0,
                            leech_seconds=o[key.."LeechDuration"] or 0,
                            on_hit=o[key.."OnHitRate"] or 0}
                    end
                end
            end
            -- Check final pairs, even for inactive slots and simultaneous hand/keystone edits.
            local flags, sets = {}, {[env.weaponSet]=true}
            for _, key in ipairs({"GiantsBlood","InstrumentsOfPower","LordOfTheWilds","ArcaneArchery"}) do
                flags[key:sub(1,1):lower()..key:sub(2)] = env.modDB:Flag(nil, key)
            end
            local items = build.itemsTab
            for _, swap in ipairs(op.gear) do
                local slot = items.slots[swap.slot]
                if slot.weaponSet then sets[slot.weaponSet] = true end
            end
            for _, patch in ipairs(op.groups) do
                if patch.weapon_set then sets[patch.weapon_set] = true end
            end
            -- A refunded hand exception can strand gear on an untouched set.
            if #op.cut > 0 then
                for index = 1, items:GetWeaponSetCount(env.modDB) do sets[index] = true end
            end
            for index = 1, 3 do
                local name = weaponSetSlotName("Weapon 2", index)
                local item = sets[index] and items.items[items.slots[name].selItemId]
                if sets[index] and index == 3 and not env.modDB:Flag(nil, "AdditionalWeaponSet") then
                    reason = "third weapon set requires AdditionalWeaponSet"
                elseif sets[index] and item and not items:IsItemValidForSlot(item, name, nil, flags) then
                    reason = "incompatible off hand in "..name
                end
            end
            if op.pool then
                row.pool, row.families = {}, {}
                for _, id in ipairs(op.pool) do
                    local e = build.data.skills[id]
                    if e and e.support and build.data.gemForSkill[e] and not skill.socketGroup.noSupports
                        and calcLib.canGrantedEffectSupportActiveSkill(e, skill) then
                        row.pool[#row.pool+1] = id
                        row.families[id] = e.gemFamily or {}
                    end
                end
            end
            if op.record or op.pool or op.identify then
                row.weapon_type = main and main.type
                row.target_id = skill.activeEffect.grantedEffect.id
            end
            if op.dream_details then
                row.max_rage = env.player.output.MaximumRage
            end
            if op.record then
                local record = {nodes={}, uniques={}, links={}}
                row.recorded = record
                if op.dream_details then
                    record.item_slots, record.other_skills, record.other_items = {}, {}, {}
                    for _, slot in ipairs(items.orderedSlots) do
                        local item = items.items[slot.selItemId]
                        if slot.weaponSet and slot.weaponSet ~= env.weaponSet and item and item.rarity == "UNIQUE" then
                            record.other_items[item.title] = slot.slotName
                        end
                    end
                    local inventory = power.inventory(groups, isSupport)
                    for _, group in ipairs(inventory) do
                        if group.weapon_set and group.weapon_set ~= env.weaponSet then
                            for _, gem in ipairs(group.gems) do
                                if gem.id then
                                    record.other_skills[gem.id] = group.weapon_set
                                end
                            end
                        end
                    end
                end
                for _, node in pairs(env.allocNodes) do table.insert(record.nodes, node.id) end
                for slot, item in pairs(env.player.itemList) do
                    if item.title and item.rarity == "UNIQUE" then table.insert(record.uniques, item.title) end
                    if record.item_slots and item.rarity == "UNIQUE" then record.item_slots[slot] = item.title end
                end
                for _, candidate in ipairs(env.player.activeSkillList) do
                    if not candidate.disableReason and not candidate.activeEffect.statSet.skillFlags.disable
                        and (candidate == skill or candidate.activeEffect.grantedEffect.id ~= row.target_id) then
                        local id = candidate.activeEffect.grantedEffect.id
                        local links = {id}
                        for _, effect in ipairs(candidate.effectList or {}) do
                            if effect.grantedEffect.support then table.insert(links, effect.grantedEffect.id) end
                        end
                        table.insert(record.links, links)
                    end
                end
            end
            local seen, applied, linked = {}, {}, {}
            for _, candidate in ipairs(env.player.activeSkillList) do
                seen[candidate.activeEffect.grantedEffect.id] = true
                if changed[candidate.socketGroup] then
                    for _, effect in ipairs(candidate.effectList or {}) do
                        if effect.srcInstance then applied[effect.srcInstance] = true end
                        if effect.grantedEffect.support and effect.srcInstance == candidate.socketGroup.gemList[1] then
                            linked[candidate.activeEffect.srcInstance] = true
                        end
                    end
                end
            end
            for group in pairs(changed) do
                for j, gem in ipairs(group.gemList) do
                    if j > 1 and not isSupport(gem) and not linked[gem] then
                        reason = "meta gem does not support "..gem.nameSpec
                    end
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
            edit.dream = op.dream
            edit.dreamDetails = op.dream_details
            edit.weaponSet = op.weapon_set
            edit.externalParry = op.external_parry and op.toggles.parryActive == true and parryOption()
            local row, target
            if op.skill then
                row, target = selectSkill(op.skill, edit, inspect, removed, op.index, op.stat_set)
            else
                target = chosen
                row = measure(chosen, removed, nil, inspect, edit)
            end
            if op.compare_stat_sets and target and row.skill and not row.reason then
                local probe = copyTable(edit, true)
                probe.dreamDetails = false
                compareStatSets(row, target, removed, inspect, probe)
            end
            if not row.skill then
                local target = op.skill or chosen.effect.name
                row.reason = op.stat_set and ("unavailable stat set "..op.stat_set.." for "..target)
                    or "skill unavailable or grant not recreated: "..target
                for id, name in pairs(grants) do
                    if id == target or name:lower() == target:lower() then row.missing_grants = {name} end
                end
            end
            row.legal = not row.reason
            if row.reason and row.reason:match("^meta gem") then row.dps = nil end
            if not row.dps or row.dps <= 0 and not op.dream then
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
