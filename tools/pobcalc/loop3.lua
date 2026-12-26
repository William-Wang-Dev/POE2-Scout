-- Only loaded on demand. All interventions use the original winning skill.
return function(chosen, measure, temporary, extended, compareStatSets)
    local items, spec = build.itemsTab, build.spec
    local groups = build.skillsTab.socketGroupList
    local function reject(reason)
        return {legal=false, reason=reason}
    end

    local catalog, slots
    local function loadSlots()
        if slots then return end
        slots = {}
        for _, slot in ipairs(items.orderedSlots) do
            local name = slot.slotName
            if not slot.nodeId and not name:find("Jewel") and not name:find("Flask")
                and not name:find("Charm") then slots[name] = slot end
        end
    end

    local function loadItems()
        if catalog then return end
        loadSlots()
        catalog = {}
        temporary(function(set)
            set(main, "defaultItemAffixQuality", 0.5)
            for family, list in pairs(build.data.uniques) do
                for _, raw in ipairs(list) do
                    local item = new("Item"):Item(raw, "UNIQUE", true)
                    if item.base and item.title and item.type ~= "Jewel" and item.type ~= "Flask"
                        and family ~= "flask" and item.base.subType ~= "Charm" then
                        -- PoB honors explicit Selected Version/Variant, else the last
                        -- entry. In particular "Current" is not necessarily last.
                        for _, field in ipairs({{"versionList","selectedVersion"}, {"variantList","variant"}}) do
                            for index, label in ipairs(item[field[1]] or {}) do
                                if label == "Current" and item[field[2]] ~= index then
                                    item[field[2]] = index
                                    item:BuildAndParseRaw()
                                end
                            end
                        end
                        catalog[item.title] = {item=item, family=family}
                    end
                end
            end
        end)
    end

    local function valid(item, name, deferPair)
        return (item.requirements.level or 0) <= build.characterLevel
            and (not item.classRestriction or spec.curClassName == item.classRestriction)
            and ((deferPair and baseWeaponSlotName(name) == "Weapon 2") or items:IsItemValidForSlot(item, name))
    end

    local function uniques()
        loadItems()
        local result = {equipped={}, pool={}, types={}}
        for name, slot in pairs(slots) do
            local old = items.items[slot.selItemId]
            if old and (old.rarity == "UNIQUE" or old.rarity == "RELIC") then
                result.equipped[name] = old.title
                result.pool[name] = {}
                for title, entry in pairs(catalog) do
                    if valid(entry.item, name) then table.insert(result.pool[name], title) end
                end
                table.sort(result.pool[name])
            end
        end
        for title, entry in pairs(catalog) do result.types[title] = entry.family end
        return result
    end

    local function replace(op, calculate)
        loadSlots()
        if op.unique then loadItems() end
        local slot = slots[op.slot]
        if not slot then return reject("slot") end
        local entry = op.unique and catalog[op.unique]
        local item = entry and entry.item
        if op.rare then
            item = new("Item"):Item(op.rare, "RARE")
            if not item.base or item.baseName ~= op.base then return reject("rare base") end
        end
        if (op.unique or op.rare) and (not item or not valid(item, op.slot, calculate)) then
            return reject("item")
        end
        local old = items.items[slot.selItemId]
        return temporary(function(set)
            -- PoB otherwise silently discards an incompatible off hand.
            local key = op.key or -1
            if item then set(items.items, key, item) end
            set(slot, "selItemId", item and key or 0)
            set(items.activeItemSet[op.slot], "selItemId", slot.selItemId)
            if not calculate and item and op.slot:match("^Weapon 1") then
                local name = op.slot:gsub("^Weapon 1", "Weapon 2")
                local other = items.items[slots[name].selItemId]
                if other and not items:IsItemValidForSlot(other, name) then return reject("off hand") end
            end
            -- CALCULATOR doesn't rebuild generated groups like MAIN. Suppress
            -- stale grants, including defaults that depend on the pair of hands.
            local defaults = {}
            if op.slot:match("^Weapon [12]") then
                local first = op.slot:gsub("^Weapon 2", "Weapon 1")
                local second = op.slot:gsub("^Weapon 1", "Weapon 2")
                defaults[first], defaults[second] = itemLib.getDefaultSkills(
                    items.items[slots[first].selItemId], items.items[slots[second].selItemId])
            end
            for _, group in ipairs(groups) do
                local keep, gem = true, group.gemList[1]
                if group.source == "Default Attack" and defaults[group.slot] then
                    keep = false
                    for _, data in ipairs(defaults[group.slot]) do
                        -- PoB preserves missing default gems as false, even mid-list.
                        if data and data.grantedEffectId == gem.skillId then keep = true end
                    end
                elseif old and group.sourceItem == old and group.slot == op.slot then
                    keep = false
                    for _, grant in ipairs(item and item.grantedSkills or {}) do
                        if grant.skillId == gem.skillId then
                            set(gem, "level", grant.level or gem.level)
                            set(gem, "sourceLevel", grant.level)
                            set(group, "sourceItem", item)
                            keep = true
                            break
                        end
                    end
                end
                if not keep then
                    if not calculate and group == groups[chosen.index] and item then return reject("source") end
                    set(group, "enabled", false)
                    for _, member in ipairs(group.gemList) do set(member, "enabled", false) end
                end
            end
            local function original()
                local usable = false
                local row = measure(chosen, {}, nil, function(skill, env)
                    local shield = env.player.itemList["Weapon 2"]
                    usable = not skill.activeEffect.statSet.skillFlags.disable and not skill.disableReason
                        and (not skill.activeEffect.statSet.skillFlags.shieldAttack or (shield and shield.type == "Shield"))
                end, {repSlotName=op.slot, repItem=item})
                row.legal = usable and (row.dps or 0) > 0 or false
                if not row.legal then row.reason = "skill" end
                return row
            end
            local row = calculate and calculate(item, defaults) or original()
            if item then
                row.lines, row.unparsed = row.lines or {}, row.unparsed or {}
                for _, lines in ipairs({item.implicitModLines, item.explicitModLines}) do
                    for _, mod in ipairs(lines) do
                        if not mod.disabled and item:CheckModLineVariant(mod) then
                            local line = itemLib.applyRange(mod.line, mod.range or 0.5)
                            table.insert(row.lines, line)
                            if mod.extra then table.insert(row.unparsed, line) end
                        end
                    end
                end
                if op.raw then row.raw = item:BuildRaw() end
            end
            return row
        end)
    end

    local graph, allocated, roots, hidden
    -- PassiveSpec:BuildAllDependsAndPaths also starts at class nodes granted
    -- by allocated passives and socketed jewels. These roots aren't allocated.
    local function alternateStarts()
        local starts = {}
        local function grant(class)
            local id = spec.tree.classStartNodeNameMap[class]
            if id then starts[id] = true end
        end
        for id, node in pairs(spec.allocNodes) do
            for _, class in ipairs(node.modList:List(nil, "AlternateClassStart")) do grant(class) end
            local jewel = spec.jewels[id] and spec:GetJewel(spec.jewels[id])
            if jewel then grant(jewel.jewelData.alternateClassStart) end
        end
        return starts
    end

    local function tree()
        if graph then return {nodes=graph, allocated=allocated, roots=roots} end
        graph, allocated, roots = {}, {}, {}
        local alternate = alternateStarts()
        for id, n in pairs(spec.nodes) do
            local asc = extended and n.ascendancyName == spec.curAscendClassName
            if (not n.ascendancyName or asc) and not n.isQuestReward and not n.isFreeAllocate and n.type ~= "OnlyImage"
                and (n.type ~= "ClassStart" or n.alloc or alternate[id]) and (asc or n.type ~= "AscendClassStart")
                and (not n.variantRequirement or spec:IsNodeVariantVisible(n)) then
                local editable = (n.allocMode or 0) == 0 and not n.isOnlyWeaponSet
                    and not n.isMultipleChoiceOption and not n.isMultipleChoiceVariant
                    and not n.unlockConstraint and not n.variantRequirement
                    and (n.type == "Normal" or n.type == "Notable" or extended and n.type == "Keystone")
                graph[id] = {links={}, name=n.dn, kind=n.type, mode=n.allocMode or 0, ascendancy=n.ascendancyName,
                    attribute=n.isAttribute or false, edit=editable or false, stats=n.sd}
                if n.alloc then allocated[#allocated+1] = id end
                if asc and n.alloc and n.modList:HasMod("LIST", nil, "AllocateFromNodeRadius") then
                    graph[id].grants_radius = true
                end
                if n.type == "ClassStart" or n.type == "AscendClassStart" then roots[#roots+1] = id end
            end
        end
        for id, record in pairs(graph) do
            for _, n in ipairs(spec.nodes[id].linked) do
                if graph[n.id] and record.ascendancy == graph[n.id].ascendancy then table.insert(record.links, n.id) end
            end
            record.unparsed = {}
            local node = spec.nodes[id]
            for i, mod in ipairs(node.mods or {}) do
                if not mod.list or mod.extra then table.insert(record.unparsed, node.sd[i]) end
            end
            record.providers = {}
            for _, n in ipairs(spec.nodes[id].intuitiveLeapLikesAffecting or {}) do
                if graph[n.id] then table.insert(record.providers, n.id) end
            end
            table.sort(record.links)
        end
        table.sort(allocated)
        table.sort(roots)
        return {nodes=graph, allocated=allocated, roots=roots}
    end

    local function connected(nodes)
        local queue, seen = {}, {}
        for _, id in ipairs(roots) do queue[#queue+1], seen[id] = id, true end
        local i = 1
        while queue[i] do
            local n = graph[queue[i]]
            for _, id in ipairs(n.links) do
                if nodes[id] and not seen[id] and (n.mode == 0 or graph[id].mode == n.mode) then
                    queue[#queue+1], seen[id] = id, true
                end
            end
            i = i+1
        end
        local lostRadius = false
        for _, id in ipairs(allocated) do
            if graph[id].grants_radius and not nodes[id] then lostRadius = true end
        end
        for id in pairs(nodes) do
            if not seen[id] then
                local allowed = false
                for _, provider in ipairs(graph[id].providers) do
                    if seen[provider] and not (lostRadius and graph[provider].kind == "Keystone") then allowed = true end
                end
                if not allowed then return false end
            end
        end
        return true
    end

    local function change(op, calculate)
        tree()
        local remove, add = op.hide or op.cut or hidden or {}, op.add or {}
        if not calculate and #add > #remove then return reject("points") end
        local nodes, edit, removed = {}, {addNodes={}, removeNodes={}}, {}
        for _, id in ipairs(allocated) do nodes[id] = true end
        for _, id in ipairs(remove) do
            if not nodes[id] or not graph[id].edit then return reject("remove") end
            nodes[id] = nil
            edit.removeNodes[spec.nodes[id]] = true
        end
        return temporary(function(set)
            for _, id in ipairs(add) do
                if nodes[id] or not graph[id] or not graph[id].edit then return reject("add") end
                local n = spec.nodes[id]
                nodes[id] = true
                if n.isAttribute then
                    -- Standardize even a re-added expert travel node. SwitchAttributeNode
                    -- builds a new mod list in hashOverrides, used by BuildAllDependsAndPaths.
                    set(spec.hashOverrides, id, nil)
                    spec:SwitchAttributeNode(id, spec:GetAttributeIndexForNodeId(id, "Strength"))
                    local attr = assert(spec.hashOverrides[id])
                    for _, k in ipairs({"dn","sd","mods","modKey","modList"}) do set(n,k,attr[k]) end
                end
                if edit.removeNodes[n] then edit.removeNodes[n] = nil else edit.addNodes[n] = true end
            end
            if not connected(nodes) then return reject("disconnected") end
            for n in pairs(edit.removeNodes) do removed[#removed+1] = {node=n} end
            if calculate then return calculate(edit, removed) end
            local row = measure(chosen, removed, nil, nil, edit)
            row.legal = true
            if op.compare_stat_sets and row.skill then compareStatSets(row, chosen, removed, nil, edit) end
            if op.hide then hidden = op.hide end
            return row
        end)
    end

    return function(op, calculate)
        if op.uniques then return uniques() end
        if op.slot then return replace(op, calculate) end
        if op.tree then return tree() end
        return change(op, calculate)
    end
end
