--[[
  EVO - the outbox: captured messages waiting for the back end.

  Each entry is { id = "<message id>", line = "<encoded JSON>" }. An entry
  stays until the back end acknowledges its id (net.lua).

  Saved to a dedicated cache file so unsent updates survive a game restart
  (decision 0008): SaveSystemNotes with reserved ID 4770, which is
  settings/<character>/system4770notes.txt. Phase 0 showed that file holds
  at least 8 MB and is read back intact after a restart.

  Limits: at most MAX_ENTRIES messages and MAX_BYTES of text. Above either,
  the oldest messages are dropped and the player is told once, with the
  count. The file is written a few seconds after the outbox changes, not on
  every change.
]]

local EVO = EVO

local outbox = {}

local CACHE_ID = 4770 -- also used by the Phase 0 cachetest command
-- The header keeps the old name: the cache format is unchanged by the
-- rename to EVO (decision 0017), so unsent updates from 0.5 still load.
local HEADER = "VendettaTrade outbox 1"
local MAX_ENTRIES = 5000
local MAX_BYTES = 4 * 1024 * 1024
local SAVE_DELAY_MS = 3000

outbox.CACHE_ID = CACHE_ID
outbox.MAX_ENTRIES = MAX_ENTRIES
outbox.MAX_BYTES = MAX_BYTES

local entries = {}
local bytes = 0
local dirty = false
local dropped = 0
local warned_drop = false
local loaded_for = nil

local function say(text)
	print("[EVO] " .. tostring(text))
end

-- The message id is the first "id" key in the line. The encoder sorts keys,
-- so the envelope's id comes before the payload.
local function id_of(line)
	return line:match('"id":"([^"]+)"')
end

function outbox.Count() return #entries end
function outbox.Bytes() return bytes end
function outbox.Dropped() return dropped end
function outbox.Entries() return entries end

local function trim()
	local n = 0
	while #entries > MAX_ENTRIES or (bytes > MAX_BYTES and #entries > 1) do
		local e = table.remove(entries, 1)
		bytes = bytes - #e.line - 1
		n = n + 1
	end
	if n > 0 then
		dropped = dropped + n
		if not warned_drop then
			warned_drop = true
			say("The back end has been unreachable for a while, so the oldest " .. n ..
				" unsent updates were dropped to save space. /" .. EVO.command .. " status shows the total.")
		end
	end
end

local save_timer

local function schedule_save()
	dirty = true
	local ok = pcall(function()
		save_timer = save_timer or Timer()
		if not save_timer:IsActive() then
			save_timer:SetTimeout(SAVE_DELAY_MS, function() outbox.Save() end)
		end
	end)
	if not ok then outbox.Save() end
end

-- Adds an encoded message. Returns its id.
function outbox.Add(line)
	local id = id_of(line)
	if not id then return nil end
	entries[#entries + 1] = { id = id, line = line }
	bytes = bytes + #line + 1
	trim()
	schedule_save()
	if EVO.net and EVO.net.client then pcall(EVO.net.client.Notify) end
	return id
end

function outbox.Remove(id)
	for i, e in ipairs(entries) do
		if e.id == id then
			table.remove(entries, i)
			bytes = bytes - #e.line - 1
			schedule_save()
			return true
		end
	end
	return false
end

function outbox.Clear()
	entries = {}
	bytes = 0
	schedule_save()
end

-- Writes the outbox to the cache file if it changed. Returns true on success.
function outbox.Save()
	if not dirty then return true end
	local parts = { HEADER }
	for i, e in ipairs(entries) do parts[i + 1] = e.line end
	local ok, err = pcall(SaveSystemNotes, table.concat(parts, "\n") .. "\n", CACHE_ID)
	if ok then
		dirty = false
		outbox.save_error = nil
		return true
	end
	if not outbox.save_error then
		say("Could not save " .. #entries .. " unsent updates to the cache file (" ..
			tostring(err) .. "). They are lost if the game closes before the back end is reachable.")
	end
	outbox.save_error = tostring(err)
	return false
end

-- Reads the cache file once per character and puts its messages in front
-- of anything captured since. Returns the number of messages loaded.
function outbox.Load(char)
	char = char or "?"
	if loaded_for == char then return 0 end
	loaded_for = char
	local ok, text = pcall(LoadSystemNotes, CACHE_ID)
	if not ok or type(text) ~= "string" or text == "" then return 0 end
	-- Windows may store \r\n; Phase 0's cache test saw both.
	text = text:gsub("\r\n", "\n")
	local first = text:match("^([^\n]*)")
	if first ~= HEADER then
		-- Something else is in the file, e.g. /evod cachetest data.
		return 0
	end
	local have = {}
	for _, e in ipairs(entries) do have[e.id] = true end
	local loaded = {}
	local n = 0
	for line in text:gmatch("[^\n]+") do
		local id = id_of(line)
		if id and line ~= HEADER and not have[id] then
			have[id] = true
			loaded[#loaded + 1] = { id = id, line = line }
			bytes = bytes + #line + 1
			n = n + 1
		end
	end
	for _, e in ipairs(entries) do loaded[#loaded + 1] = e end
	entries = loaded
	trim()
	if n > 0 then
		dirty = true
		if EVO.net and EVO.net.client then pcall(EVO.net.client.Notify) end
	end
	return n
end

EVO.outbox = outbox
