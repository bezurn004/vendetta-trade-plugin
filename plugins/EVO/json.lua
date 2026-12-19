--[[
  EVO - minimal JSON encoder and decoder (Lua 5.1).

  The plugin sends JSON. Acks are matched as plain text; the answers to
  /evo queries (protocol v2) carry chat lines and are decoded with
  json.decode.

  Supports nil, booleans, numbers, strings, arrays and string-keyed
  tables. Object keys are sorted so output is stable and testable.
  An empty table encodes as {}.
]]

local EVO = EVO

local json = {}

local escapes = {
	['"'] = '\\"',
	["\\"] = "\\\\",
	["\b"] = "\\b",
	["\f"] = "\\f",
	["\n"] = "\\n",
	["\r"] = "\\r",
	["\t"] = "\\t",
}

local function escape_string(s)
	s = s:gsub('[%c"\\]', function(c)
		return escapes[c] or string.format("\\u%04x", string.byte(c))
	end)
	return '"' .. s .. '"'
end

local function encode_number(n)
	-- NaN and infinity are not valid JSON.
	if n ~= n or n == math.huge or n == -math.huge then
		return "null"
	end
	if n == math.floor(n) and n >= -2^53 and n <= 2^53 then
		-- Not "%d": Lua 5.1 casts it to a C long, which is 32 bits on
		-- Windows, and item type IDs go above 2^31 (3228163295).
		return string.format("%.0f", n)
	end
	return string.format("%.14g", n)
end

-- Returns the array length when t is a plain array (keys 1..n), else nil.
local function array_length(t)
	local n = 0
	for k in pairs(t) do
		if type(k) ~= "number" or k < 1 or k ~= math.floor(k) then
			return nil
		end
		if k > n then n = k end
	end
	if n == 0 then return nil end
	for i = 1, n do
		if t[i] == nil then return nil end
	end
	return n
end

local encode

local function encode_table(t, seen)
	if seen[t] then
		error("json: cannot encode a table that contains itself")
	end
	seen[t] = true
	local parts = {}
	local n = array_length(t)
	local out
	if n then
		for i = 1, n do
			parts[i] = encode(t[i], seen)
		end
		out = "[" .. table.concat(parts, ",") .. "]"
	else
		local keys = {}
		for k in pairs(t) do
			keys[#keys + 1] = tostring(k)
		end
		table.sort(keys)
		for i, k in ipairs(keys) do
			local v = t[k]
			if v == nil then v = t[tonumber(k)] end
			parts[i] = escape_string(k) .. ":" .. encode(v, seen)
		end
		out = "{" .. table.concat(parts, ",") .. "}"
	end
	seen[t] = nil
	return out
end

encode = function(v, seen)
	local tv = type(v)
	if v == nil then
		return "null"
	elseif tv == "boolean" then
		return v and "true" or "false"
	elseif tv == "number" then
		return encode_number(v)
	elseif tv == "string" then
		return escape_string(v)
	elseif tv == "table" then
		return encode_table(v, seen or {})
	end
	-- Functions, userdata and threads have no JSON form.
	return "null"
end

function json.encode(v)
	return encode(v, {})
end

-- Decoder -------------------------------------------------------------------

local unescapes = { ['"'] = '"', ["\\"] = "\\", ["/"] = "/", b = "\b", f = "\f", n = "\n", r = "\r", t = "\t" }

-- A code point as UTF-8 (the game's chat shows UTF-8).
local function utf8_char(cp)
	if cp < 0x80 then return string.char(cp) end
	if cp < 0x800 then
		return string.char(0xC0 + math.floor(cp / 0x40), 0x80 + cp % 0x40)
	end
	return string.char(0xE0 + math.floor(cp / 0x1000), 0x80 + math.floor(cp / 0x40) % 0x40, 0x80 + cp % 0x40)
end

local decode_value

local function skip(s, i)
	local _, e = s:find("^[ \t\r\n]*", i)
	return e + 1
end

local function decode_string(s, i)
	-- s:sub(i, i) is the opening quote.
	local out = {}
	i = i + 1
	while true do
		local c = s:sub(i, i)
		if c == "" then error("json: unterminated string") end
		if c == '"' then return table.concat(out), i + 1 end
		if c == "\\" then
			local e = s:sub(i + 1, i + 1)
			if e == "u" then
				local hex = s:sub(i + 2, i + 5)
				if not hex:match("^%x%x%x%x$") then error("json: bad \\u escape") end
				out[#out + 1] = utf8_char(tonumber(hex, 16))
				i = i + 6
			elseif unescapes[e] then
				out[#out + 1] = unescapes[e]
				i = i + 2
			else
				error("json: bad escape")
			end
		else
			local j = s:find('["\\]', i)
			if not j then error("json: unterminated string") end
			out[#out + 1] = s:sub(i, j - 1)
			i = j
		end
	end
end

decode_value = function(s, i)
	i = skip(s, i)
	local c = s:sub(i, i)
	if c == "{" then
		local obj = {}
		i = skip(s, i + 1)
		if s:sub(i, i) == "}" then return obj, i + 1 end
		while true do
			i = skip(s, i)
			if s:sub(i, i) ~= '"' then error("json: expected a key") end
			local key
			key, i = decode_string(s, i)
			i = skip(s, i)
			if s:sub(i, i) ~= ":" then error("json: expected ':'") end
			obj[key], i = decode_value(s, i + 1)
			i = skip(s, i)
			local d = s:sub(i, i)
			if d == "}" then return obj, i + 1 end
			if d ~= "," then error("json: expected ',' or '}'") end
			i = i + 1
		end
	elseif c == "[" then
		local arr = {}
		i = skip(s, i + 1)
		if s:sub(i, i) == "]" then return arr, i + 1 end
		while true do
			arr[#arr + 1], i = decode_value(s, i)
			i = skip(s, i)
			local d = s:sub(i, i)
			if d == "]" then return arr, i + 1 end
			if d ~= "," then error("json: expected ',' or ']'") end
			i = i + 1
		end
	elseif c == '"' then
		return decode_string(s, i)
	elseif s:sub(i, i + 3) == "true" then
		return true, i + 4
	elseif s:sub(i, i + 4) == "false" then
		return false, i + 5
	elseif s:sub(i, i + 3) == "null" then
		return nil, i + 4
	end
	local num = s:match("^-?%d+%.?%d*[eE]?[-+]?%d*", i)
	if num and num ~= "" and tonumber(num) then
		return tonumber(num), i + #num
	end
	error("json: unexpected character at " .. i)
end

-- Returns the value, or nil and an error message. Never raises.
function json.decode(s)
	if type(s) ~= "string" then return nil, "json: not a string" end
	local ok, v = pcall(decode_value, s, 1)
	if not ok then return nil, tostring(v) end
	return v
end

EVO.json = json
