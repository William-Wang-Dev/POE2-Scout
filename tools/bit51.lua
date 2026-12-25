-- Bit operations for plain Lua 5.1, which the macOS package provides instead of LuaJIT.
local function each(a, b, keep)
    local out, place = 0, 1
    a, b = a % 2^32, b % 2^32
    while a > 0 or b > 0 do
        if keep(a % 2, b % 2) then out = out + place end
        a, b, place = math.floor(a / 2), math.floor(b / 2), place * 2
    end
    return out < 2^31 and out or out - 2^32
end
local function fold(keep)
    return function(first, ...)
        for _, value in ipairs({...}) do first = each(first, value, keep) end
        return first
    end
end
return {
    band = fold(function(x, y) return x + y == 2 end),
    bor = fold(function(x, y) return x + y > 0 end),
    bxor = fold(function(x, y) return x ~= y end),
    bnot = function(x) return -1 - x end,
}
