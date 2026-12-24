-- Run in PoB's src/. One JSON request on stdin, one marked JSON result.
local json = require("dkjson")
local request = assert(json.decode(io.read("*a")))
local open = io.open
io.open = function(path, mode)
    if mode and mode:find("[wa+]") then return nil, "read-only" end
    return open(path, mode)
end
dofile("HeadlessWrapper.lua")
loadBuildFromXML(request.xml, request.id)
runCallback("OnFrame")
local tab, spec, config = build.calcsTab, build.spec, build.configTab
local calcs = tab.calcs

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
        assert(node and node.isQuestReward, "unsupported campaign tree at node "..id)
        if variant[id] then
            assert(spec:SwitchVariantNode(id, spec.tree.nodes[id].options[variant[id]].effectId))
        end
        if not node.alloc then spec:AllocNode(node) end
        assert(node.alloc, "quest allocation failed at "..id)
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

-- Identify the skill by gem instance and granted effect. Removing another gem
-- can renumber the active skills in a group. Never accept PoB's unarmed fallback.
local function measure(target, piece)
    return temporary(function(set)
        local gem, effect = target.gem, target.effect
        local override = {}
        if piece then
            if piece.gem then set(piece.gem, "enabled", false) end
            if piece.node then override.removeNodes = {[piece.node]=true} end
            if piece.slot then override.repSlotName = piece.slot.slotName end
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
        local function calculate()
            local env = environment(target.index, override)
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
        -- Removing an extra minion skill can shift a later skill's index.
        if target.minion and skill and env.minion and piece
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
        if not skill then
            assert(piece, "missing active skill "..effect.name)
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
                assert(piece, "missing minion skill")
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
        if not enabled or count <= 0 then row.dps = 0 end
        return row
    end)
end

local function selectSkill()
    local best, chosen, candidates = nil, nil, {}
    local function consider(target)
        local row = measure(target)
        local minions = row.minions
        row.minions = nil
        if request.original then candidates[#candidates+1] = row end
        if row.dps > 0 and row.dps < math.huge and (not best or row.dps > best.dps) then
            best, chosen = row, target
        end
        return minions
    end
    for i, group in ipairs(groups) do
        if group.enabled then
            local env = environment(i, {})
            for _, skill in ipairs(env.player.activeSkillList) do
                local a = skill.activeEffect
                if skill.socketGroup == group and a.srcInstance and a.srcInstance.enabled then
                    local effect = a.grantedEffect
                    -- Alternate stat sets can assume optional infusions. Keep
                    -- the selected variant, also checking separate DoT outputs.
                    for stat, data in ipairs(effect.statSets) do
                        if stat == a.statSet.index or data.label == "Damage over Time" then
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
    return best or defence(tab.mainOutput), chosen, candidates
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

local baseline, chosen, candidates = selectSkill()
local result = {base=baseline, candidates=candidates}
if request.inspect then
    result.input, result.placeholder = config.input, config.placeholder
end
if request.by and chosen then
    result.changes = {}
    local start = os.clock()
    for _, piece in ipairs(pieces(request.by, chosen)) do
        local uid = piece.uid
        if (request.skip[uid] or 0) > 0 then
            request.skip[uid] = request.skip[uid] - 1
        else
            local ok, row = pcall(measure, chosen, piece)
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
