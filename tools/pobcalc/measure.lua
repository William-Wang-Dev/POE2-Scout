-- Run in PoB's src/. The first line loads the build. Worker mode then accepts one intervention per line.
local json = require("dkjson")
local request = assert(json.decode(io.read("*l")))
local open = io.open
io.open = function(path, mode)
    if mode and mode:find("[wa+]") then return nil, "read-only" end
    return open(path, mode)
end
dofile("HeadlessWrapper.lua")
local dir = arg[0]:match("^(.*[/])") or ""
local power = dofile(dir.."power.lua")
if request.weapons then
    print("POBCALC "..json.encode(dofile(dir.."weapons.lua")))
    return
end
if request.gems then
    print("POBCALC "..json.encode(power.gems()))
    return
end
if request.socketable then
    print("POBCALC "..json.encode(power.socketable()))
    return
end
if request.options then
    print("POBCALC "..json.encode(power.options()))
    return
end
loadBuildFromXML(request.xml, request.id)
runCallback("OnFrame")
local tab, spec, config = build.calcsTab, build.spec, build.configTab
local calcs = tab.calcs

local campaign = {tree_version=spec.treeVersion, rewards={}}
local function configure()
    local input, placeholder = config.input, config.placeholder
    local keep = {
        DisableEHPGainOnBlock=true, EHPUnluckyWorstOf=true, armourCalculationMode=true,
        ailmentMode=true, cooldownMode=true, physMode=true, lifeRegenMode=true,
        resourceGainMode=true, warcryMode=true, repeatMode=true, ruthlessSupportMode=true,
        ChanceToIgnoreEnemyPhysicalDamageReductionMode=true,
    }
    if request.mode == "strict" then
        for key in pairs(input) do
            if not keep[key] then input[key] = nil end
        end
        for key in pairs(placeholder) do placeholder[key] = nil end
        config.configSets[config.activeConfigSetId].customModsList = {}
    end
    local section
    for _, opt in ipairs(require("Modules.ConfigOptions")) do
        section = opt.section or section
        local key = opt.var
        if key and (section == "Enemy Stats" or key == "enemySizePreset" or key == "enemyRadius") then
            input[key] = opt.defaultIndex and opt.list[opt.defaultIndex].val or opt.defaultState
            placeholder[key] = opt.defaultPlaceholderState
        end
    end
    input.enemyIsBoss, input.enemyLevel = "Pinnacle", 82
    if request.mode == "strict" then
        placeholder.enemyDistance = 20
        input.multiplierCurrentManaPercentage, input.multiplierCurrentLifePercentage = 100, 100
        placeholder.multiplierCurrentEnergyShield = 100
        if request.dream_reference then input.warcryMode = "AVERAGE" end
    end
    input.resistancePenalty = -60
    config:UpdateControls()
    config:BuildModList()

    -- Detached campaign rewards. Logbook boons are separate endgame rewards.
    local variant = { [7855]=2, [30762]=2, [61559]=2, [22820]=1,
                      [52660]=3, [61963]=1, [64768]=2 }
    for _, id in ipairs({9654,14354,17386,34570,46213,48343,49123,49308,55625,
                         7855,30762,61559,22820,52660,61963,64768}) do
        local node = spec.nodes[id]
        if node and node.isQuestReward then
            if variant[id] then
                assert(spec:SwitchVariantNode(id, spec.tree.nodes[id].options[variant[id]].effectId))
            end
            if not node.alloc then spec:AllocNode(node) end
            assert(node.alloc, "quest allocation failed at "..id)
            table.insert(campaign.rewards, {id=id, option=variant[id]})
        end
    end
    build.buildFlag = true
    runCallback("OnFrame")
end

if not request.original then configure() end
local groups = build.skillsTab.socketGroupList

-- Revert every temporary change even if PoB throws during a calculation.
local function temporary(fn)
    local changes = {}
    local function set(t, key, value)
        changes[#changes+1] = {t, key, t[key]}
        t[key] = value
    end
    local ok, result = pcall(fn, set)
    for i = #changes, 1, -1 do
        local change = changes[i]
        change[1][change[2]] = change[3]
    end
    if not ok then error(result) end
    return result
end

local function damage(actor, count)
    local o = actor.output
    local value, source = o.CombinedDPS, "CombinedDPS"
    -- CalcOffence uses average *hit* in CombinedDPS and omits DoT in this mode.
    if actor.mainSkill.skillData.showAverage or not value or value == 0 then
        local hit, dot = o.TotalDPS or 0, o.TotalDotDPS or 0
        -- A minion death has no repeat rate in the model.
        if actor.mainSkill.skillData.selfFireExplosionLifeMultiplier then hit = 0 end
        value = hit + dot
        source = hit == 0 and "TotalDotDPS" or dot == 0 and "TotalDPS" or "TotalDPS+TotalDotDPS"
    end
    if count then
        source = "Minion."..source
        if count ~= 1 then
            value, source = value * count, source.."*count"
        end
    end
    return value, source
end

-- Match CalcOffence's components before cull and the global DoT cap.
local function breakdown(actor, count)
    local o = actor.output
    local hit = actor.mainSkill.skillData.selfFireExplosionLifeMultiplier and 0 or o.TotalDPS or 0
    -- For attacks PoB combines AverageDamage after accuracy across both hands.
    local avg = o.AverageHit or (o.HitChance and o.HitChance > 0 and o.AverageDamage and o.AverageDamage*100/o.HitChance) or 0
    local other = (o.TotalDot or 0) + (o.CausticGroundDPS or 0) + (o.BurningGroundDPS or 0) + (o.DecayDPS or 0)
    return {hit_dps=hit*count, bleed_dps=(o.TotalBleedDPS or o.BleedDPS or 0)*count,
        ignite_dps=(o.TotalIgniteDPS or o.IgniteDPS or 0)*count,
        poison_dps=(o.TotalPoisonDPS or o.PoisonDPS or 0)*count, other_dot_dps=other*count,
        average_hit=avg, hits_per_second=avg > 0 and hit*count/avg or 0,
        crit_percent=o.CritChance or 0, duration_seconds=o.Duration, mana_cost=o.ManaCost}
end

local function limitations(skill, env)
    local notes = {}
    local name = skill.activeEffect.grantedEffect.name
    local known = {
        ["Shield Wall"]="Multiple wall segments and time spent shattering the wall",
        ["Shockwave Totem"]="Separate quake damage may be unresolved",
        ["Perforate"]="Ready Stance skips and actual drill contact time",
        ["Spark"]="Projectile overlap and repeated contact with a moving target",
        ["Moment of Vulnerability"]="Temporal Visage damage sharing",
        ["Align Fate"]="Spell matching and replay timing",
        ["Summon Squire"]="Squire AI and cross-actor timing",
    }
    if known[name] then table.insert(notes, known[name]) end
    for _, effect in ipairs(skill.effectList or {}) do
        if effect.grantedEffect.name == "Impale" then table.insert(notes, "Impale chance and extraction (PoB forces zero chance)") end
    end
    for _, node in pairs(env.allocNodes) do
        if node.dn == "Converging Paths" then table.insert(notes, known["Moment of Vulnerability"]) end
        if node.dn == "Fateful Vision" then table.insert(notes, known["Align Fate"]) end
    end
    if skill.activeEffect.statSet.skillFlags.totem then
        table.insert(notes, "Additional totems, charge supply and totem uptime")
    end
    table.sort(notes)
    return notes
end

local function defence(o)
    local f, c, l = o.FireMaximumHitTaken, o.ColdMaximumHitTaken, o.LightningMaximumHitTaken
    return {ehp=o.TotalEHP, phys_hit=o.PhysicalMaximumHitTaken,
            ele_hit=f and c and l and math.min(f,c,l), chaos_hit=o.ChaosMaximumHitTaken,
            life=o.Life, es=o.EnergyShield, fire_res=o.FireResist,
            cold_res=o.ColdResist, light_res=o.LightningResist, spirit=o.Spirit}
end

local function environment(index, override)
    wipeGlobalCache()
    override.mainSocketGroup = index
    return calcs.initEnv(build, "CALCULATOR", override)
end

local function externalParry(env)
    -- Use PoB's own Parry debuff, without borrowing the player's skill or magnitude.
    for _, entry in ipairs(build.data.skillStatMap.base_skill_applies_parry or {}) do
        for _, native in ipairs(entry.name and {entry} or entry) do
            for _, tag in ipairs(native) do
                if tag.type == "GlobalEffect" and tag.effectType == "Debuff" and tag.effectCond == "ParryActive" then
                    local mod = copyTable(native)
                    mod.value = entry.value
                    mod.source = tag.effectName
                    env.enemyDB:AddMod(mod)
                end
            end
        end
    end
end

-- Identify the skill by gem instance and granted effect. Removing another gem
-- can renumber the active skills in a group. Never accept PoB's unarmed fallback.
local function isSupport(gem)
    local effect = gem.gemData and gem.gemData.grantedEffect or gem.grantedEffect
    return effect and effect.support
end

local function replacement(id)
    local data = build.data
    local effect = assert(data.skills[id], id)
    local gem = assert(data.gems[data.gemForSkill[effect]], id)
    assert(effect.support, id)
    -- CALCULATOR reads supportEffect (normally populated only by MAIN)
    -- for attribute requirements and colour counts.
    return {gemId=gem.id, skillId=id, nameSpec=gem.name, gemData=gem,
            grantedEffect=effect, supportEffect={grantedEffect=effect},
            enabled=true, enableGlobal1=true, enableGlobal2=true, count=1,
            level=1, quality=0, corruptLevel=0, statSet={index=1}}
end

local function measure(target, removals, supports, inspectSkill, edit)
    return temporary(function(set)
        local gem, effect = target.gem, target.effect
        local override = edit or {}
        if override.weaponSet then
            -- Groups enabled in several sets follow the active item set.
            -- Keep auxiliary skills and the selected skill in the same context.
            local activeSet = build.itemsTab.activeItemSet
            if activeSet.weaponSet ~= override.weaponSet then
                set(activeSet, "weaponSet", override.weaponSet)
            end
        end
        local inserted = {}
        if supports then
            local group, list = groups[target.index], {}
            for _, member in ipairs(group.gemList) do
                if not isSupport(member) then list[#list+1] = member end
            end
            for _, id in ipairs(supports) do
                local member = replacement(id)
                list[#list+1] = member
                inserted[member] = true
            end
            set(group, "gemList", list)
        end
        for _, piece in ipairs(removals or {}) do
            if piece.gem then
                set(piece.gem, "enabled", false)
                if request.worker then set(piece.gem, "supportEffect", nil) end
            end
            if piece.node then
                override.removeNodes = override.removeNodes or {}
                override.removeNodes[piece.node] = true
            end
            if piece.slot then
                if request.worker then
                    set(piece.slot, "selItemId", 0)
                else
                    override.repSlotName = piece.slot.slotName
                end
            end
            -- CALCULATOR leaves generated groups in place when their source goes.
            for _, group in ipairs(groups) do
                if (piece.node and group.sourceNode == piece.node)
                    or (piece.slot and group.sourceItem == piece.item and group.slot == piece.slot.slotName) then
                    set(group, "enabled", false)
                    for _, member in ipairs(group.gemList) do set(member, "enabled", false) end
                end
            end
        end
        set(gem, "skillPart", target.part)
        local sets = copyTable(gem.statSet or {}, true)
        sets[effect.id] = target.stat
        set(gem, "statSet", sets)
        if target.minion then
            set(gem, "skillMinionSkill", target.minion)
        end
        local function calculate(useExternalParry)
            local env = environment(target.index, override)
            if override.dreamDetails then env.buildBreakdown = true end
            if useExternalParry then externalParry(env) end
            local skill
            for _, candidate in ipairs(env.player.activeSkillList) do
                local a = candidate.activeEffect
                if a.srcInstance == gem and a.grantedEffect.id == effect.id then
                    skill = candidate
                    env.player.mainSkill = skill
                    break
                end
            end
            calcs.perform(env)
            return env, skill
        end
        local env, skill = calculate()
        if override.externalParry and skill and not env.debuffs["Parry Debuff"] then
            env, skill = calculate(true)
        end
        -- Removing an extra minion skill can shift a later skill's index.
        if target.minion and skill and env.minion and (removals or supports)
            and env.minion.mainSkill.activeEffect.grantedEffect.id ~= target.minionId then
            for index, sub in ipairs(env.minion.activeSkillList) do
                if sub.activeEffect.grantedEffect.id == target.minionId then
                    set(gem, "skillMinionSkill", index)
                    env, skill = calculate()
                    break
                end
            end
        end
        local row = defence(env.player.output)
        row.speed = (target.minion and env.minion or env.player).output.Speed
        if request.worker then
            local o = env.player.output
            row.unmet = {Spirit=math.max(0, -o.SpiritUnreserved)}
            for _, attr in ipairs({"Str","Dex","Int"}) do
                row.unmet[attr] = math.max(0, (o["Req"..attr] or 0) - o[attr])
            end
            if skill and inspectSkill then inspectSkill(skill, env, row) end
            if supports then
                for _, e in ipairs(skill and skill.effectList or {}) do
                    if e.srcInstance then inserted[e.srcInstance] = nil end
                end
                row.accepted = next(inserted) == nil
            end
        end
        if not skill then
            assert(removals or supports, "missing active skill "..effect.name)
            row.dps = 0
            return row
        end
        local count, enabled = calcs.getActiveSkillCount(skill)
        local flags = skill.activeEffect.statSet.skillFlags
        row.skill = effect.name
        row.delivery = flags.totem and "totem" or flags.trap and "trap" or flags.mine and "mine"
            or skill.triggeredBy and "trigger" or flags.attack and "attack" or flags.spell and "spell" or "other"
        if target.minion then
            local m = env.minion
            if not m or m.mainSkill.activeEffect.grantedEffect.id ~= target.minionId then
                assert(removals or supports, "missing minion skill")
                row.dps = 0
                return row
            end
            row.delivery = "minion"
            row.skill = effect.name.." / "..m.mainSkill.activeEffect.grantedEffect.name
            row.dps, row.dps_source = damage(m, count)
        else
            row.dps, row.dps_source = damage(env.player)
            row.minions = env.minion and env.minion.activeSkillList
        end
        local actor = target.minion and env.minion or env.player
        if request.worker or request.original then
            local out = actor.output
            local main, off = out.MainHand or out, out.OffHand or {}
            row.hit_types = {}
            local actorFlags = actor.mainSkill.activeEffect.statSet.skillFlags
            local hit = actorFlags.hit and not actorFlags.fakeHit and not actor.mainSkill.skillData.fakeHit
            local function average(hand, name)
                local crit = (hand.CritChance or 0) / 100
                return (hand[name.."HitAverage"] or 0) * (1 - crit)
                    + (hand[name.."CritAverage"] or 0) * crit
            end
            for _, name in ipairs({"Physical", "Fire", "Cold", "Lightning", "Chaos"}) do
                row.hit_types[name:lower()] = hit and (average(main, name) + average(off, name)) or 0
            end
        end
        if request.worker or override.dreamDetails then
            row.weapon_set = env.weaponSet
            if override.dream then row.group = target.index end
            row.extra_passive_points = env.modDB:Sum("BASE", nil, "ExtraPoints")
            row.stat_set = effect.statSets[target.stat].label
            row.damage = breakdown(target.minion and env.minion or env.player, target.minion and count or 1)
            if override.dreamDetails then
                row.layers, row.hit_type = power.damageLayers(target.minion and env.minion or env.player)
            end
            row.not_modelled = limitations(skill, env)
        end
        if not enabled or count <= 0 then row.dps = 0 end
        return row
    end)
end

local function selectSkill(name, edit, inspect, removed, index, statSet)
    local best, chosen, candidates = nil, nil, {}
    local function consider(target)
        local row = measure(target, removed, nil, inspect, edit)
        local minions = row.minions
        row.minions = nil
        if request.original then
            candidates[#candidates+1] = row
        elseif request.worker and not edit and row.skill then
            candidates[#candidates+1] = {skill=row.skill, skill_id=target.effect.id, group=target.index,
                weapon_set=row.weapon_set, stat_set=row.stat_set, hit_types=row.hit_types}
        end
        if (name or row.dps > 0 or request.allow_zero) and row.dps < math.huge and (not best or row.dps > best.dps) then
            best, chosen = row, target
        end
        return minions
    end
    for i, group in ipairs(groups) do
        if group.enabled and (not index or index == i) and (not name or power.matches(group, name)) then
            local env = environment(i, edit or {})
            for _, skill in ipairs(env.player.activeSkillList) do
                local a = skill.activeEffect
                if skill.socketGroup == group and a.srcInstance and a.srcInstance.enabled
                    and (not name or a.grantedEffect.name:lower() == name:lower() or a.grantedEffect.id == name) then
                    local effect = a.grantedEffect
                    -- Alternate stat sets can assume optional infusions. Keep
                    -- the selected variant, also checking separate DoT outputs.
                    for stat, data in ipairs(effect.statSets) do
                        if statSet and data.label:lower() == statSet:lower() or not statSet and (stat == a.statSet.index or data.label == "Damage over Time") then
                            local target = {index=i, gem=a.srcInstance, effect=effect,
                                            stat=stat, part=a.srcInstance.skillPart}
                            for j, sub in ipairs(consider(target) or {}) do
                                consider({index=i, gem=a.srcInstance, effect=effect, stat=stat,
                                          part=target.part, minion=j,
                                          minionId=sub.activeEffect.grantedEffect.id})
                            end
                        end
                    end
                end
            end
        end
    end
    return best or (name and {} or defence(tab.mainOutput)), chosen, candidates
end

local function pieces(by, chosen)
    local list = {}
    local function add(uid, data)
        if uid then
            data.uid = uid
            list[#list+1] = data
        end
    end
    local function gems(group)
        if group.enabled then
            for _, gem in ipairs(group.gemList) do
                if gem.enabled then
                    add(by.skill[gem.skillId] or by.gem[gem.nameSpec], {gem=gem})
                end
            end
        end
    end
    -- Stable order for multiple instances of a support, main group first.
    gems(groups[chosen.index])
    for i, group in ipairs(groups) do if i ~= chosen.index then gems(group) end end
    for _, slot in ipairs(build.itemsTab.orderedSlots) do
        local item = build.itemsTab.items[slot.selItemId]
        if item and item.rarity == "UNIQUE" then
            add(by.unique[item.title], {slot=slot, item=item})
        end
    end
    local nodes = {}
    for id, node in pairs(spec.allocNodes) do
        if node.type == "Notable" then nodes[#nodes+1] = id end
    end
    table.sort(nodes)
    for _, id in ipairs(nodes) do add(by.node[tostring(id)], {node=spec.allocNodes[id]}) end
    return list
end

-- Preserve PoB's configured main group before ranking sustained damage across groups.
local mainCombinedDPS = tab.mainOutput.CombinedDPS
local baseline, chosen, candidates = selectSkill()
local result = {base=baseline, candidates=candidates, main_combined_dps=mainCombinedDPS}
if not request.original then result.campaign = campaign end
if request.inspect then
    result.input, result.placeholder = config.input, config.placeholder
end
local function reply(row)
    row.minions = nil
    io.write("POBCALC ", json.encode(row), "\n")
    io.flush()
end

if request.dream_reference then
    if build.characterLevel < 90 then
        reply({})
    elseif not chosen then
        reply({error="PoB could not resolve a baseline damage skill"})
    else
        reply(measure(chosen, nil, nil, nil, {dreamDetails=true}))
    end
    return
end

if request.worker then
    if not chosen then
        reply({error="PoB could not resolve a baseline damage skill for "..request.id})
        return
    end
    local group = groups[chosen.index]
    local list = pieces(request.by, chosen)
    result.pieces, result.expert, result.pool, result.families = {}, {}, {}, {}
    result.socketed = not group.source and chosen.gem.gemData ~= nil and not isSupport(chosen.gem)
    result.gem = chosen.gem.skillId
    for i, p in ipairs(list) do
        result.pieces[i] = {uid=p.uid, main=p.gem == chosen.gem
            or (p.node and p.node == group.sourceNode)
            or (p.slot and p.item == group.sourceItem and p.slot.slotName == group.slot) or false}
    end
    for _, member in ipairs(group.gemList) do
        if member.enabled and isSupport(member) then
            result.expert[#result.expert+1] = member.skillId
        end
    end
    if request.catalog and result.socketed then
        -- Query PoB against the bare skill, without type changes from hidden gems.
        measure(chosen, nil, {}, function(skill)
            for _, id in ipairs(request.catalog) do
                local e = build.data.skills[id]
                if e and e.support and build.data.gemForSkill[e] then
                    result.families[id] = e.gemFamily or {}
                    if not group.noSupports and calcLib.canGrantedEffectSupportActiveSkill(e, skill) then
                        result.pool[#result.pool+1] = id
                    end
                end
            end
        end)
    end
    result.inspection = power.inspect()
    result.groups, result.slots = power.inventory(groups, isSupport)
    result.index, result.options, result.groupCount = chosen.index, power.options(), #groups
    reply(result)
    local loop, scenarioLoop
    local function respond(line)
        local op = assert(json.decode(line))
        if op.supports then return measure(chosen, nil, op.supports) end
        if op.remove then
            local removals = {}
            for i, index in ipairs(op.remove) do
                removals[i] = assert(list[index], "unknown piece")
            end
            return measure(chosen, removals)
        end
        if op.scenario or op.uniques or op.slot or op.tree or op.add or op.cut or op.hide then
            if op.scenario or op.scenario_tree then
                scenarioLoop = scenarioLoop or dofile(dir.."loop3.lua")(chosen, measure, temporary, true)
                if op.tree then return scenarioLoop(op) end
                return power.run(op, chosen, measure, selectSkill, temporary, scenarioLoop, isSupport)
            end
            if not loop then
                loop = dofile(dir.."loop3.lua")(chosen, measure, temporary)
            end
            return loop(op)
        end
        assert(op.recheck, "unknown request")
        return measure(chosen)
    end
    for line in io.lines() do
        local ok, row = pcall(respond, line)
        reply(ok and row or {error=tostring(row)})
    end
    return
end

if request.by and chosen then
    result.changes = {}
    local start = os.clock()
    for _, piece in ipairs(pieces(request.by, chosen)) do
        local uid = piece.uid
        if (request.skip[uid] or 0) > 0 then
            request.skip[uid] = request.skip[uid] - 1
        else
            local ok, row = pcall(measure, chosen, {piece})
            if not ok then row = {error=tostring(row)} end
            row.uid = uid
            result.changes[#result.changes+1] = row
        end
    end
    result.seconds = os.clock() - start
    result.recheck = measure(chosen)
    result.recheck.minions = nil
end
print("POBCALC "..json.encode(result))
