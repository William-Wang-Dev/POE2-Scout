-- Load just the calculator's gem stat resolver and stat describer.
return function(root, here)
    local open = io.open
    io.open = function(path, ...)
        return open(root .. "/src/" .. path, ...)
    end
    local function loadModule(name)
        return assert(loadfile(root .. "/src/" .. name .. ".lua"))()
    end
    function copyTable(tbl, shallow)
        local out = {}
        for k, v in pairs(tbl) do
            out[k] = not shallow and type(v) == "table" and copyTable(v) or v
        end
        return out
    end
    function round(value, places)
        local scale = 10 ^ (places or 0)
        return math.floor(value * scale + 0.5) / scale
    end
    function floor(value, places)
        local scale = 10 ^ (places or 0)
        return math.floor(value * scale + (places and 0.0001 or 0)) / scale
    end
    local found, library = pcall(require, "bit")
    bit = found and library or dofile(here .. "bit51.lua")
    loadModule("Data/Global")
    calcLib = {}
    loadModule("Modules/CalcTools")
    data = {
        gameConstants = loadModule("Data/Misc").gameConstants,
        statLookups = loadModule("Data/StatLookups"),
    }
    local function modifier() return {} end
    local sharedMap = loadModule("Data/SkillStatMap")(modifier, modifier, modifier)
    local effects = {}
    for _, file in ipairs({"act_str", "act_dex", "act_int", "other", "sup_str", "sup_dex", "sup_int"}) do
        loadModule("Data/Skills/" .. file)(effects, modifier, modifier, modifier)
    end

    function ConPrintf(message, key) error(message:format(key)) end
    -- The pinned describer omits this conversion. Resolve it through its lookup path.
    local rotation = "degrees_per_second_to_degrees_2dp_if_required"
    data.statLookups[rotation] = setmetatable({}, {
        __index = function(_, speed) return tostring(round(360 / speed, 2)) end,
    })
    function LoadModule(name)
        local file = io.open(name .. ".lua", "rb")
        if not file and name ~= "Data/StatDescriptions/skill_stat_descriptions" then
            return {parent="skill_stat_descriptions"}
        end
        if file then file:close() end
        local scope = loadModule(name)
        -- Preserve grouped descriptions and retain every stat the line describes.
        for _, group in ipairs(scope) do
            for _, variant in ipairs(group[1] or {}) do
                -- PoB recognizes {0:+d}, while two Decay descriptions use {0:+}.
                variant.text = variant.text:gsub("{(%d):%+}", "{%1:+d}")
                variant.text = variant.text:gsub("\\n", "\n") .. "\t" .. table.concat(group.stats, "\t")
            end
        end
        return scope
    end
    local describe = loadModule("Modules/StatDescriber")

    local result = {}
    for id, effect in pairs(effects) do
        local level
        for n in pairs(effect.levels) do
            if not level or (n <= 20 and (level > 20 or n > level)) or (n > 20 and n < level) then
                level = n
            end
        end
        local lines = {}
        for _, set in ipairs(effect.statSets or {}) do
            local stats = calcLib.buildSkillInstanceStats({level=level, quality=0}, effect, set)
            for _, tagged in ipairs(describe(stats, set.statDescriptionScope or "skill_stat_descriptions")) do
                local line, keys = tagged:match("^(.-)\t(.+)$")
                local unmodelled, condition = false, nil
                for stat in keys:gmatch("[^\t]+") do
                    if stats[stat] and stats[stat] ~= 0 and not
                        ((set.statMap or {})[stat] or (effect.statMap or {})[stat] or sharedMap[stat]) then
                        unmodelled = true
                    end
                    if stat == "skill_grant_X_frenzy_charges_against_normal_and_magic_monsters" then
                        condition = "on kill"
                    end
                end
                table.insert(lines, {text=line, unmodelled=unmodelled or nil, condition=condition})
            end
        end
        result[id] = lines
    end
    io.open = open
    local json = assert(loadfile(root .. "/runtime/lua/dkjson.lua"))()
    return json.encode(result)
end
