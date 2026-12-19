--[[
  EVO - debug probes (from Phase 0).

  These commands show what the game's API really returns, so the results
  can be written into docs/api-findings.md:

    /evod dump              station, IDs, market, sellable and desired items
    /evod events on|off     print game events and their arguments to chat
    /evod events save       save the recent event log to a file

  The Phase 0 cache file test and station ID scan were removed in 0.3.0:
  the cache file is now the outbox (outbox.lua), and the scan could not
  find real stations (docs/api-findings.md, pattern 11).

  Function signatures come from the Vendetta Lua wiki (API_Index2 and
  Eventtype pages). Anything the wiki does not state is marked GUESS.
  Every game call goes through try(), so a missing function or a Lua
  error becomes a line of text instead of an error in the game.
]]

local EVO = EVO

local probe = {}

-- Reserved "system" IDs for files written with SaveSystemNotes. They are
-- far above the real system IDs (about 1-30), so they should never clash
-- with the player's own system notes.
-- Confirmed in game (0.2.0): SaveSystemNotes accepts these IDs.
-- 4770 is the outbox cache file (outbox.lua).
probe.LOG_NOTES_ID = 4771   -- copy of the last dump / event log

local function msg(text)
	print("[EVO] " .. tostring(text))
end

-- Calls f() in protected mode. Returns true and f's results, or false and
-- the error text. Use a closure so that a missing global is caught too.
local function try(f)
	local r = { pcall(f) }
	if r[1] then
		return true, unpack(r, 2, table.maxn(r))
	end
	return false, tostring(r[2])
end
probe.try = try

-- Seconds of CPU time, or 0 if os.clock is not available.
local function clock()
	local ok, t = pcall(function() return os.clock() end)
	return ok and t or 0
end

-- Short text form of any value, for chat.
local function show(v, limit)
	limit = limit or 120
	local s
	if type(v) == "table" then
		local ok, enc = pcall(EVO.json.encode, v)
		s = ok and enc or tostring(v)
	elseif type(v) == "string" then
		s = string.format("%q", v)
	else
		s = tostring(v)
	end
	if #s > limit then
		s = s:sub(1, limit) .. "...(" .. #s .. " chars)"
	end
	return s
end
probe.show = show

-- Sorted list of the keys of a table, as one string.
local function keys_of(t)
	if type(t) ~= "table" then return "(not a table: " .. type(t) .. ")" end
	local keys = {}
	for k in pairs(t) do keys[#keys + 1] = tostring(k) end
	table.sort(keys)
	return table.concat(keys, ", ")
end

-- Writes text to settings/<character>/system<id>notes.txt.
-- Returns true, or false and the error.
local function save_notes(text, id)
	return try(function() return SaveSystemNotes(text, id) end)
end

local function load_notes(id)
	return try(function() return LoadSystemNotes(id) end)
end

-- Grid label from SplitSectorID's h and v. Confirmed in game (0.2.0):
-- h is the column (1 = A ... 16 = P) and v is the row (1 ... 16).
function probe.GridLabel(h, v)
	if type(h) ~= "number" or type(v) ~= "number" then return nil end
	if h < 1 or h > 26 then return nil end
	return string.char(64 + h) .. "-" .. tostring(v)
end

-- Sector ID from system and grid position. Confirmed in game (0.2.0) in
-- Eo and Deneb: a 16x16 grid per system, numbered row by row from 1.
function probe.SectorIDFormula(systemid, h, v)
	if type(systemid) ~= "number" or type(h) ~= "number" or type(v) ~= "number" then
		return nil
	end
	return (systemid - 1) * 256 + (v - 1) * 16 + h
end

-- Station IDs seen in game: sectorid * 256 + n (Esta Outpost 277505 =
-- 1084 * 256 + 1). Returns sectorid, n.
function probe.DecodeStationID(id)
	if type(id) ~= "number" then return nil end
	return math.floor(id / 256), id % 256
end

-- The station argument of SYSTEM_BEST_PRICE and GetBestPriceInfoOfItem is a
-- different number: sectorid * 100 + n (84301 = Deneb K-5, station 1).
-- Confirmed in game for 84301, 81501 and 369501. Returns sectorid, n.
function probe.DecodeLocationID(id)
	if type(id) ~= "number" then return nil end
	return math.floor(id / 100), id % 100
end

-- Short sector name such as "Deneb K-5", or "sector <id>".
function probe.SectorName(sectorid)
	local ok, name = try(function() return ShortLocationStr(sectorid) end)
	if ok and type(name) == "string" then return name end
	return "sector " .. tostring(sectorid)
end

-- Dump ----------------------------------------------------------------------

--[[
  Collects everything /evod dump shows. Returns a list of lines.
  max_items limits the merch and sellable lists (nil = 10).
]]
function probe.CollectDump(max_items)
	max_items = max_items or 10
	local out = {}
	local function add(s) out[#out + 1] = s end

	add("=== EVO dump, plugin " .. EVO.version .. " ===")
	local okt, now = try(function() return os.time() end)
	add("os.time(): " .. (okt and tostring(now) or ("ERROR " .. now)))

	-- Location and IDs
	local _, sysid = try(function() return GetCurrentSystemid() end)
	local _, secid = try(function() return GetCurrentSectorid() end)
	add("GetCurrentSystemid(): " .. show(sysid))
	add("GetCurrentSectorid(): " .. show(secid))

	local sname_ok, sname = try(function() return SystemNames[sysid] end)
	add("SystemNames[systemid]: " .. (sname_ok and show(sname) or ("ERROR " .. sname)))

	local loc_ok, loc = try(function() return LocationStr(secid) end)
	add("LocationStr(sectorid): " .. (loc_ok and show(loc) or ("ERROR " .. loc)))
	local sloc_ok, sloc = try(function() return ShortLocationStr(secid) end)
	add("ShortLocationStr(sectorid): " .. (sloc_ok and show(sloc) or ("ERROR " .. sloc)))
	local aloc_ok, aloc = try(function() return AbbrLocationStr(secid) end)
	add("AbbrLocationStr(sectorid): " .. (aloc_ok and show(aloc) or ("ERROR " .. aloc)))

	local split_ok, s_sys, s_h, s_v = try(function() return SplitSectorID(secid) end)
	if split_ok then
		add("SplitSectorID(sectorid): systemid=" .. show(s_sys) .. " h=" .. show(s_h) .. " v=" .. show(s_v))
		local label = probe.GridLabel(s_h, s_v)
		local name = (sname_ok and type(sname) == "string") and sname or ("system " .. tostring(s_sys))
		if label then
			local computed = name .. " " .. label
			local verdict = "compare with the grid label on your nav map"
			if sloc_ok and type(sloc) == "string" then
				verdict = (sloc == computed) and "MATCHES ShortLocationStr" or "DIFFERS from ShortLocationStr"
			end
			add("Computed label: " .. computed .. "  (" .. verdict .. ")")
		end
		local formula = probe.SectorIDFormula(s_sys, s_h, s_v)
		if formula then
			add("Formula (sys-1)*256+(v-1)*16+h = " .. formula .. "  (" ..
				(formula == secid and "MATCHES sectorid" or "does not match sectorid") .. ")")
		end
	else
		add("SplitSectorID(sectorid): ERROR " .. tostring(s_sys))
	end
	local gs_ok, gs = try(function() return GetSystemID(secid) end)
	add("GetSystemID(sectorid): " .. (gs_ok and show(gs) or ("ERROR " .. gs)))

	-- Station identity
	local st_ok, stid = try(function() return GetCurrentStationID() end)
	add("GetCurrentStationID(): " .. (st_ok and show(stid) or ("ERROR " .. stid)))
	if st_ok and stid then
		local function station_line(label, f)
			local ok, a, b = try(f)
			add(label .. ": " .. (ok and (show(a) .. (b ~= nil and (", " .. show(b)) or "")) or ("ERROR " .. a)))
		end
		station_line("GetStationName(stationid)", function() return GetStationName(stid) end)
		station_line("GetSectorIDOfStation(stationid)", function() return GetSectorIDOfStation(stid) end)
		station_line("GetStationFaction(stationid)", function() return GetStationFaction(stid) end)
		station_line("GetCurrentStationType()", function() return GetCurrentStationType() end)
		station_line("GetStationLocation(stationid)", function() return GetStationLocation(stid) end)
		local dsec, dn = probe.DecodeStationID(stid)
		if dsec then
			add("Station ID as sectorid*256+n: sector " .. dsec .. " (" .. probe.SectorName(dsec) .. "), n=" .. dn ..
				((dsec == secid) and "  (MATCHES this sector)" or "  (does not match this sector)"))
		end
	else
		add("(Not docked: station and market lines skipped.)")
	end

	-- Player and ship
	local function simple(label, f)
		local ok, a = try(f)
		add(label .. ": " .. (ok and show(a) or ("ERROR " .. a)))
	end
	simple("GetPlayerName()", function() return GetPlayerName() end)
	simple("GetMoney()", function() return GetMoney() end)
	simple("GetActiveShipName()", function() return GetActiveShipName() end)
	simple("GetActiveShipCargoCount()", function() return GetActiveShipCargoCount() end)
	simple("GetActiveShipMaxCargo()", function() return GetActiveShipMaxCargo() end)

	if not (st_ok and stid) then
		return out
	end

	-- What the station sells (buy_price for the player)
	local n_ok, n = try(function() return GetNumStationMerch() end)
	add("--- Merch (what the station sells; price = buy_price) ---")
	add("GetNumStationMerch(): " .. (n_ok and show(n) or ("ERROR " .. n)))
	if n_ok and type(n) == "number" then
		-- Round 2 check: is there an item at index 0 or n+1? 0.2.0 showed
		-- 1..n holds all n items.
		local z_ok, zero = try(function() return GetStationMerchInfo(0) end)
		local x_ok, extra = try(function() return GetStationMerchInfo(n + 1) end)
		add("GetStationMerchInfo(0): " .. (z_ok and show(type(zero) == "table" and zero.name or zero) or ("ERROR " .. zero)) ..
			"; GetStationMerchInfo(n+1): " .. (x_ok and show(type(extra) == "table" and extra.name or extra) or ("ERROR " .. extra)))
		for i = 1, math.min(n, max_items) do
			local ok, info = try(function() return GetStationMerchInfo(i) end)
			if not ok then
				add("  [" .. i .. "] ERROR " .. info)
			elseif type(info) ~= "table" then
				add("  [" .. i .. "] " .. show(info))
			else
				if i == 1 then
					add("  fields of item 1: " .. keys_of(info))
				end
				add(string.format("  [%d] itemid=%s itemtype=%s name=%s price=%s price2=%s vol=%s mass=%s type=%s group=%s local=%s",
					i, show(info.itemid), show(info.itemtype), show(info.name), show(info.price), show(info.price2),
					show(info.volume), show(info.mass), show(info.type), show(info.sortgroup), show(info.locallyproduced)))
			end
		end
		if n > max_items then
			add("  ... " .. (n - max_items) .. " more (use /evod dump all)")
		end
	end

	-- What the station pays for items the player has (sell_price)
	add("--- Sellable (what the station pays you; sell_price) ---")
	local count = 0
	local s_ok, s_err = try(function()
		for itemid, info in StationSellableInventoryPairs() do
			count = count + 1
			if count <= max_items then
				if count == 1 then
					add("  fields of sellable 1: " .. keys_of(info))
				end
				local _, value, unit = try(function() return GetStationSellableInventoryPriceByID(itemid, 1) end)
				local _, qty = try(function() return GetInventoryItemQuantity(itemid) end)
				local _, where = try(function() return GetInventoryItemLocation(itemid) end)
				local _, iname = try(function() return GetInventoryItemName(itemid) end)
				local _, cost = try(function() return GetInventoryItemUnitCost(itemid) end)
				local t = (type(info) == "table") and info or {}
				add(string.format("  itemid=%s itemtype=%s name=%s qty=%s location=%s price(1)=%s,%s info.price=%s price2=%s unitcost=%s GetInventoryItemUnitCost=%s",
					show(itemid), show(t.itemtype), show(iname or t.name), show(qty), show(where),
					show(value), show(unit), show(t.price), show(t.price2), show(t.unitcost), show(cost)))
			end
		end
	end)
	if not s_ok then
		add("StationSellableInventoryPairs(): ERROR " .. s_err)
	else
		add("  sellable items: " .. count .. (count > max_items and " (first " .. max_items .. " shown)" or ""))
	end

	-- Desired items (shortages)
	add("--- Desired items ---")
	local d_ok, dn = try(function() return GetNumStationDesiredItems() end)
	add("GetNumStationDesiredItems(): " .. (d_ok and show(dn) or ("ERROR " .. dn)))
	if d_ok and type(dn) == "number" then
		for i = 1, dn do
			local ok, item = try(function() return GetStationDesiredItem(i) end)
			add("  [" .. i .. "] " .. (ok and show(item) or ("ERROR " .. item)))
		end
	end

	-- Best price in this system for cargo items (jettison screen data)
	add("--- Best sell price in system for cargo (first 3 sellable) ---")
	local b = 0
	try(function()
		for itemid in StationSellableInventoryPairs() do
			b = b + 1
			if b > 3 then break end
			local ok, price, station = try(function() return GetBestPriceInfoOfItem(itemid) end)
			local where = ""
			if ok and type(station) == "number" then
				local lsec, ln = probe.DecodeLocationID(station)
				where = " = " .. probe.SectorName(lsec) .. " station " .. ln
			end
			add("  GetBestPriceInfoOfItem(" .. tostring(itemid) .. "): " ..
				(ok and (show(price) .. ", station " .. show(station) .. where) or ("ERROR " .. price)))
		end
	end)
	if b == 0 then add("  (no cargo to check)") end

	-- Phase 2: the whole inventory, for inventory_snapshot. Checks what
	-- PlayerInventoryPairs gives and whether its itemtype matches the
	-- sellable list's (GUESS in capture.lua).
	add("--- Inventory (PlayerInventoryPairs) ---")
	local sell_types = {}
	try(function()
		for itemid, info in StationSellableInventoryPairs() do
			if type(info) == "table" then sell_types[itemid] = info.itemtype end
		end
	end)
	local n = 0
	local i_ok, i_err = try(function()
		for itemid, info in PlayerInventoryPairs() do
			n = n + 1
			if n == 1 then add("  second value of item 1: " .. show(info)) end
			if n <= max_items then
				local t = (type(info) == "table") and info or {}
				local _, gtype = try(function() return GetInventoryItemType(itemid) end)
				local _, iname = try(function() return GetInventoryItemName(itemid) end)
				local _, qty = try(function() return GetInventoryItemQuantity(itemid) end)
				local _, where = try(function() return GetInventoryItemLocation(itemid) end)
				local check = ""
				if sell_types[itemid] ~= nil then
					check = (sell_types[itemid] == gtype) and "  (MATCHES sellable itemtype)"
						or ("  (sellable itemtype " .. show(sell_types[itemid]) .. ")")
				end
				local _, bprice, bloc = try(function() return GetBestPriceInfoOfItem(itemid) end)
				local best = ""
				if type(bprice) == "number" then
					best = " bestprice=" .. show(bprice) .. " at " .. show(bloc)
					if type(qty) == "number" and qty > 1 then
						best = best .. " (" .. string.format("%.1f", bprice / qty) .. " per unit if it is for the stack)"
					end
				end
				add(string.format("  itemid=%s GetInventoryItemType=%s name=%s qty=%s location=%s%s%s",
					show(itemid), show(gtype), show(iname or t.name),
					show(qty), show(where), best, check))
			end
		end
	end)
	if not i_ok then
		add("PlayerInventoryPairs(): ERROR " .. i_err)
	else
		add("  inventory items: " .. n .. (n > max_items and " (first " .. max_items .. " shown)" or ""))
	end

	return out
end

function probe.Dump(all)
	local ok, lines = pcall(probe.CollectDump, all and 1000 or 10)
	if not ok then
		msg("Dump failed: " .. tostring(lines))
		return
	end
	for _, line in ipairs(lines) do msg(line) end
	local text = table.concat(lines, "\n")
	local saved, err = save_notes(text, probe.LOG_NOTES_ID)
	if saved then
		msg("A copy is saved in settings/<character>/system" .. probe.LOG_NOTES_ID .. "notes.txt")
	else
		msg("Could not save a copy: " .. tostring(err))
	end
end

-- Event log -----------------------------------------------------------------

-- Events from the capture spec, plus a few neighbours worth seeing.
-- Names from the wiki's Eventtype page.
probe.EVENTS = {
	"ENTERING_STATION", "ENTERED_STATION", "LEAVING_STATION",
	"STATION_UPDATED", "STATION_UPDATE_PRICE", "STATION_UPDATE_DESIREDITEMS",
	"SYSTEM_BEST_PRICE",
	"TRANSACTION_COMPLETED", "TRANSACTION_FAILED",
	"INVENTORY_ADD", "INVENTORY_UPDATE", "INVENTORY_REMOVE", "INVENTORY_RECEIVED",
	"SECTOR_CHANGED", "SHIP_CHANGED",
	"PLAYER_ENTERED_GAME",
}

probe.events_on = false
probe.events_all = false -- also show SYSTEM_BEST_PRICE in chat
probe.event_log = {}
local EVENT_LOG_MAX = 1000

probe.listener = probe.listener or {}

-- Names of inventory items seen, so INVENTORY_REMOVE can still name an
-- item the game has already forgotten.
local item_names = {}
local last_money

-- Extra facts worth logging beside an event's own arguments. Round 2
-- checks whether a trade can be worked out from INVENTORY_* events plus the
-- change in credits, since TRANSACTION_COMPLETED only carries a counter.
local function event_context(event, a, b, c)
	if event == "TRANSACTION_COMPLETED" or event == "TRANSACTION_FAILED" then
		local ok, money = try(function() return GetMoney() end)
		if not ok then return "" end
		local delta = (type(last_money) == "number" and type(money) == "number") and (money - last_money) or nil
		last_money = money
		return " credits=" .. show(money) .. (delta and (" change=" .. (delta >= 0 and "+" or "") .. delta) or "")
	elseif event == "INVENTORY_ADD" or event == "INVENTORY_UPDATE" or event == "INVENTORY_REMOVE" then
		local _, name = try(function() return GetInventoryItemName(a) end)
		local _, qty = try(function() return GetInventoryItemQuantity(a) end)
		local _, where = try(function() return GetInventoryItemLocation(a) end)
		local _, cost = try(function() return GetInventoryItemUnitCost(a) end)
		if type(name) == "string" then item_names[a] = name end
		return " name=" .. show(name or item_names[a]) .. " qty=" .. show(qty) ..
			" location=" .. show(where) .. " unitcost=" .. show(cost)
	elseif event == "SYSTEM_BEST_PRICE" then
		local _, name = try(function() return GetInventoryItemName(a) end)
		local lsec, ln = probe.DecodeLocationID(c)
		return " name=" .. show(name) .. (lsec and (" at " .. probe.SectorName(lsec) .. " station " .. ln) or "")
	elseif event == "SECTOR_CHANGED" then
		return " = " .. probe.SectorName(a)
	elseif event == "ENTERED_STATION" then
		local _, money = try(function() return GetMoney() end)
		last_money = money
		local _, stid = try(function() return GetCurrentStationID() end)
		local _, n = try(function() return GetNumStationMerch() end)
		return " station=" .. show(stid) .. " merch=" .. show(n)
	end
	return ""
end
probe.event_context = event_context

function probe.listener:OnEvent(event, ...)
	local ok, err = pcall(function(...)
		local n = select("#", ...)
		local parts = {}
		for i = 1, n do
			parts[#parts + 1] = show(select(i, ...), 200)
		end
		local line = event .. "(" .. table.concat(parts, ", ") .. ")" .. event_context(event, ...)
		local okt, stamp = pcall(function() return os.time() end)
		if not okt then stamp = 0 end
		table.insert(probe.event_log, stamp .. " " .. line)
		if #probe.event_log > EVENT_LOG_MAX then
			table.remove(probe.event_log, 1)
		end
		-- SYSTEM_BEST_PRICE arrives in bursts, one line per cargo item about
		-- once a minute, so chat shows it only with /evod events all.
		if probe.events_on and (event ~= "SYSTEM_BEST_PRICE" or probe.events_all) then
			msg("event " .. line)
		end
	end, ...)
	if not ok and probe.events_on then
		msg("event " .. tostring(event) .. ": could not show arguments (" .. tostring(err) .. ")")
	end
end

function probe.RegisterEvents()
	local failed = {}
	for _, name in ipairs(probe.EVENTS) do
		if not pcall(RegisterEvent, probe.listener, name) then
			failed[#failed + 1] = name
		end
	end
	return failed
end

function probe.SaveEventLog()
	if #probe.event_log == 0 then
		msg("No events recorded yet.")
		return
	end
	local ok, err = save_notes(table.concat(probe.event_log, "\n"), probe.LOG_NOTES_ID)
	if ok then
		msg("Saved the last " .. #probe.event_log .. " events to settings/<character>/system" .. probe.LOG_NOTES_ID .. "notes.txt")
	else
		msg("Could not save the event log: " .. tostring(err))
	end
end

EVO.probe = probe
