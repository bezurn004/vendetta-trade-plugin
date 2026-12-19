--[[
  EVO - capture: turns game events into protocol v1 messages
  (docs/protocol.md) and adds them to the outbox.

  Phase 1 messages:
    hello             on every connect (built here, sent by net.lua)
    docked            ENTERED_STATION
    station_snapshot  ENTERED_STATION, and again on STATION_UPDATE_PRICE
                      (reason "price_update"; decision 0011)
    sector_changed    SECTOR_CHANGED

  Phase 2 messages (0.4.0, fixed in 0.4.1):
    inventory_snapshot  entering the game, ENTERED_STATION, /evo sync
    transaction         TRANSACTION_COMPLETED with a change in credits,
                        described by the INVENTORY_* event before it
    best_price          SYSTEM_BEST_PRICE, only when a price or station changes

  What the game's calls return is in docs/api-findings.md. Nothing here may
  raise an error into the game: every read is wrapped in pcall, and a failed
  read leaves the field out.
]]

local EVO = EVO

local capture = {
	seq = 0,
	session = nil,
	last_sector = nil,
	sent = {}, -- count per message type, for /evo status
	-- What the plugin knows about the player's own items, by inventory ID.
	-- Inventory IDs belong to one stack of goods (api-findings pattern 4).
	item_type = {}, -- inventory ID -> item type ID (the merch itemid)
	quantity = {},  -- inventory ID -> last quantity seen
	unit_cost = {}, -- inventory ID -> price paid per unit
	item_name = {}, -- inventory ID -> name, kept after the item is gone
	money = nil,    -- credits after the last trade or dock
	pending = {},   -- quantity changes since the last TRANSACTION_COMPLETED
	best = {},      -- inventory ID -> "price@station" last sent
}

-- Calls fn(...) and returns its first result, or nil if it fails.
local function get(fn, ...)
	if type(fn) ~= "function" then return nil end
	local ok, v = pcall(fn, ...)
	if ok then return v end
	return nil
end

local function now()
	return get(os.time) or 0
end

local function char_name()
	local name = get(GetPlayerName)
	if type(name) == "string" and name ~= "" then return name end
	return nil
end
capture.CharName = char_name

-- Message IDs are <session>-<sequence>. The session part is new every time
-- the plugin loads, so IDs never repeat across reloads.
local function session_id()
	if capture.session then return capture.session end
	local seed = tostring(char_name() or "?") .. ":" .. tostring(now()) .. ":" ..
		tostring(get(os.clock) or 0) .. ":" .. tostring(math.random(1, 1000000000))
	-- GUESS: SHA1(str) returns a hex string (Vendetta Lua wiki); fall back
	-- to time and a random number when it is missing.
	local h = get(SHA1, seed)
	if type(h) == "string" and #h >= 12 then
		capture.session = h:sub(1, 12):lower():gsub("[^%w]", "x")
	else
		capture.session = string.format("%x%06x", now(), math.random(0, 0xffffff))
	end
	return capture.session
end

local function envelope(msg_type, payload, version)
	capture.seq = capture.seq + 1
	return {
		v = version or 1,
		id = session_id() .. "-" .. capture.seq,
		type = msg_type,
		ts = now(),
		char = char_name() or "unknown",
		plugin = EVO.version,
		payload = payload,
	}
end

-- Encodes a message and adds it to the outbox. Returns the line.
local function emit(msg_type, payload)
	if EVO.settings.capture_enabled ~= "YES" then return nil end
	local line = EVO.json.encode(envelope(msg_type, payload))
	EVO.outbox.Add(line)
	capture.sent[msg_type] = (capture.sent[msg_type] or 0) + 1
	return line
end
capture.Emit = emit
capture.Envelope = envelope

-- hello -------------------------------------------------------------------

-- The game's SystemNames table maps IDs to names and names to IDs; send
-- the ID-to-name half so ingest can check the seed list's system IDs.
local function system_list()
	local list = {}
	if type(SystemNames) ~= "table" then return list end
	for k, v in pairs(SystemNames) do
		if type(k) == "number" and type(v) == "string" then
			list[#list + 1] = { system_id = k, name = v }
		end
	end
	table.sort(list, function(a, b) return a.system_id < b.system_id end)
	return list
end

-- Built fresh on each connect and not kept in the outbox.
function capture.BuildHello()
	return EVO.json.encode(envelope("hello", {
		plugin_version = EVO.version,
		systems = system_list(),
	}))
end

-- docked and station_snapshot ---------------------------------------------

function capture.Docked()
	local station = get(GetCurrentStationID)
	if not station then return nil end
	local sector = get(GetSectorIDOfStation, station) or get(GetCurrentSectorid)
	return emit("docked", {
		station_id = station,
		station_name = get(GetStationName, station) or ("Station " .. station),
		sector_id = sector,
		system_id = get(GetSystemID, sector) or get(GetCurrentSystemid),
		faction = get(GetStationFaction, station),
		station_type = get(GetCurrentStationType),
		credits = get(GetMoney),
		ship = get(GetActiveShipName),
		cargo_max = get(GetActiveShipMaxCargo),
		cargo_used = get(GetActiveShipCargoCount),
	})
end

local function merch_list()
	local list = {}
	local n = get(GetNumStationMerch) or 0
	for i = 1, n do
		local info = get(GetStationMerchInfo, i)
		-- Only commodities: ships and weapons are in the same list.
		if type(info) == "table" and info.type == "commodities" and info.itemid and info.price then
			list[#list + 1] = {
				item_type_id = info.itemid,
				name = info.name,
				buy_price = info.price,
				volume = info.volume,
				mass = info.mass,
				sortgroup = info.sortgroup,
			}
		end
	end
	return list
end

local function sellable_list()
	local list = {}
	local ok = pcall(function()
		for id, info in StationSellableInventoryPairs() do
			-- GUESS: sellable info.type uses the same names as merch
			-- ("commodities"). Items without a type are kept.
			if type(info) == "table" and info.itemtype then
				-- Remember the link from inventory ID to item type, for
				-- transaction and best_price messages.
				capture.item_type[id] = info.itemtype
				if info.name then capture.item_name[id] = info.name end
				if info.unitcost then capture.unit_cost[id] = info.unitcost end
				capture.quantity[id] = get(GetInventoryItemQuantity, id) or capture.quantity[id]
			end
			if type(info) == "table" and info.itemtype and info.price
				and (info.type == nil or info.type == "commodities") then
				list[#list + 1] = {
					inventory_id = id,
					item_type_id = info.itemtype,
					name = info.name or get(GetInventoryItemName, id),
					sell_price = info.price,
					quantity = get(GetInventoryItemQuantity, id),
					location = get(GetInventoryItemLocation, id),
					unit_cost = info.unitcost,
				}
			end
		end
	end)
	if not ok then return {} end
	return list
end

local function desired_list()
	local list = {}
	local n = get(GetNumStationDesiredItems) or 0
	for i = 1, n do
		local name = get(GetStationDesiredItem, i)
		if type(name) == "string" then list[#list + 1] = name end
	end
	return list
end

function capture.Snapshot(reason)
	local station = get(GetCurrentStationID)
	if not station then return nil end
	return emit("station_snapshot", {
		station_id = station,
		reason = reason or "dock",
		merch = merch_list(),
		sellable = sellable_list(),
		desired = desired_list(),
	})
end

-- sector_changed ----------------------------------------------------------

function capture.SectorChanged(sector)
	sector = sector or get(GetCurrentSectorid)
	if not sector then return nil end
	local from = capture.last_sector
	capture.last_sector = sector
	if from == sector then return nil end
	return emit("sector_changed", {
		from_sector_id = from,
		to_sector_id = sector,
		system_id = get(GetSystemID, sector) or get(GetCurrentSystemid),
		-- GUESS: GetSectorMonitoredStatus(sectorid) per the wiki; not yet
		-- checked in game. Left out if it fails.
		monitored_status = get(GetSectorMonitoredStatus, sector),
	})
end

-- inventory_snapshot ------------------------------------------------------

-- Reads one item with the calls confirmed in Phase 0, and remembers it.
local function read_item(id)
	local name = get(GetInventoryItemName, id)
	local qty = get(GetInventoryItemQuantity, id)
	local cost = get(GetInventoryItemUnitCost, id)
	-- Confirmed in Phase 2 (0.4.0 dump): GetInventoryItemType(id) is the
	-- item type ID, the same as the merch itemid and the sellable itemtype.
	local item_type = get(GetInventoryItemType, id) or capture.item_type[id]
	if name then capture.item_name[id] = name end
	if item_type then capture.item_type[id] = item_type end
	capture.quantity[id] = qty
	capture.unit_cost[id] = cost
	return {
		inventory_id = id,
		item_type_id = item_type,
		name = name,
		quantity = qty,
		location = get(GetInventoryItemLocation, id),
		unit_cost = cost,
	}
end

-- Every item the player owns, in the ship and at every station.
-- Returns the line, or nil when the game gave no inventory.
function capture.Inventory(reason)
	if type(PlayerInventoryPairs) ~= "function" then return nil end
	local items = {}
	local ok = pcall(function()
		-- Confirmed in Phase 2: PlayerInventoryPairs() iterates
		-- (itemid, number), not (itemid, iteminfo) as the wiki says, so
		-- every field is read with the GetInventoryItem* calls.
		for id in PlayerInventoryPairs() do
			if type(id) == "number" then
				items[#items + 1] = read_item(id)
			end
		end
	end)
	if not ok then return nil end
	capture.InventoryCount = #items
	return emit("inventory_snapshot", { reason = reason or "sync", items = items })
end

-- transaction ---------------------------------------------------------------

-- The item type of one of the player's items: learned from the sellable
-- list (confirmed in round 2) or from GetInventoryItemType (Phase 2).
local function type_of(id)
	if capture.item_type[id] then return capture.item_type[id] end
	local t = get(GetInventoryItemType, id)
	if t then capture.item_type[id] = t end
	return t
end

-- INVENTORY_ADD / UPDATE / REMOVE: note how the quantity changed. The trade
-- itself is only known when TRANSACTION_COMPLETED shows the credits moved
-- (api-findings pattern 8).
function capture.InventoryChanged(event, id)
	if type(id) ~= "number" then return end
	local before = capture.quantity[id]
	local after
	if event == "INVENTORY_ADD" then
		before = 0
		after = get(GetInventoryItemQuantity, id)
	elseif event == "INVENTORY_REMOVE" then
		after = 0
	else
		after = get(GetInventoryItemQuantity, id)
	end
	if after == nil or before == after then return end -- e.g. the ship (no quantity change)
	local name = get(GetInventoryItemName, id) or capture.item_name[id]
	if name then capture.item_name[id] = name end
	capture.pending[#capture.pending + 1] = {
		id = id,
		before = before,
		after = after,
		unit_cost = capture.unit_cost[id], -- what was paid, before a sale
	}
	if event == "INVENTORY_REMOVE" then
		capture.quantity[id] = nil
	else
		capture.quantity[id] = after
		capture.unit_cost[id] = get(GetInventoryItemUnitCost, id) or capture.unit_cost[id]
	end
end

-- TRANSACTION_COMPLETED: if credits changed, send one transaction message.
-- It also fires when nothing was traded, with no change in credits.
function capture.TransactionCompleted()
	local money = get(GetMoney)
	local last = capture.money
	local pending = capture.pending
	capture.pending = {}
	if type(money) ~= "number" then return nil end
	capture.money = money
	if type(last) ~= "number" or money == last then return nil end
	local change = money - last
	local payload = {
		kind = "other",
		credits_change = change,
		credits_after = money,
		station_id = get(GetCurrentStationID),
	}
	-- One stack changed: that is the trade. Anything else stays "other".
	if #pending == 1 then
		local p = pending[1]
		payload.inventory_id = p.id
		payload.item_type_id = type_of(p.id)
		payload.item_name = capture.item_name[p.id]
		if p.before then
			local moved = p.after - p.before
			if moved > 0 and change < 0 then
				payload.kind = "buy"
			elseif moved < 0 and change > 0 then
				payload.kind = "sell"
				payload.unit_cost = p.unit_cost
			end
			if payload.kind ~= "other" then
				payload.quantity = math.abs(moved)
				payload.unit_price = math.floor(math.abs(change) / payload.quantity + 0.5)
			end
		end
	end
	return emit("transaction", payload)
end

-- best_price ----------------------------------------------------------------

-- SYSTEM_BEST_PRICE(inventory id, price, location): the best price in this
-- system for an item in the ship. location is sectorid * 100 + n
-- (api-findings pattern 3); station IDs are sectorid * 256 + n.
-- price is for the whole stack, not one unit (confirmed in the 0.4.1
-- recheck: 10 XiRite Alloy reported 1070, 107 each). The stack's quantity
-- is sent too, and ingest works out the price per unit.
function capture.BestPrice(id, price, location)
	if type(id) ~= "number" or type(price) ~= "number" or type(location) ~= "number" then
		return nil
	end
	local station = math.floor(location / 100) * 256 + location % 100
	local key = price .. "@" .. station
	if capture.best[id] == key then return nil end -- the same as last time
	capture.best[id] = key
	local name = get(GetInventoryItemName, id) or capture.item_name[id]
	if name then capture.item_name[id] = name end
	return emit("best_price", {
		price = price,
		quantity = get(GetInventoryItemQuantity, id),
		station_id = station,
		location_id = location,
		inventory_id = id,
		item_type_id = type_of(id),
		item_name = name,
		system_id = get(GetCurrentSystemid),
	})
end

-- Events ------------------------------------------------------------------

capture.listener = {}

function capture.listener:OnEvent(event, a, b, c)
	local ok, err = pcall(function()
		if event == "ENTERED_STATION" then
			-- Confirmed in Phase 0: the market is ready when this fires.
			capture.money = get(GetMoney)
			capture.pending = {}
			capture.Docked()
			capture.Snapshot("dock")
			capture.Inventory("dock")
		elseif event == "STATION_UPDATE_PRICE" then
			capture.Snapshot("price_update")
		elseif event == "SECTOR_CHANGED" then
			capture.SectorChanged(tonumber(a))
		elseif event == "INVENTORY_ADD" or event == "INVENTORY_UPDATE" or event == "INVENTORY_REMOVE" then
			capture.InventoryChanged(event, tonumber(a))
		elseif event == "TRANSACTION_COMPLETED" then
			capture.TransactionCompleted()
		elseif event == "SYSTEM_BEST_PRICE" then
			capture.BestPrice(tonumber(a), tonumber(b), tonumber(c))
		end
	end)
	if not ok and EVO.settings.debug == "YES" then
		print("[EVO] capture error in " .. tostring(event) .. ": " .. tostring(err))
	end
end

function capture.RegisterEvents()
	for _, name in ipairs({
		"ENTERED_STATION", "STATION_UPDATE_PRICE", "SECTOR_CHANGED",
		"INVENTORY_ADD", "INVENTORY_UPDATE", "INVENTORY_REMOVE",
		"TRANSACTION_COMPLETED", "SYSTEM_BEST_PRICE",
	}) do
		RegisterEvent(capture.listener, name)
	end
end

-- Called when the player enters the game (or the plugin reloads in game).
function capture.Start()
	capture.last_sector = get(GetCurrentSectorid)
	capture.money = get(GetMoney)
	capture.pending = {}
	capture.Inventory("login")
end

-- query context (protocol v2) -----------------------------------------------

-- Where the player is and what they carry, for /evo queries. Goods are
-- those in the ship (location 0) and, when docked, stored at this station.
function capture.QueryContext()
	local station = get(GetCurrentStationID)
	-- GUESS: PlayerInStation() is true while docked (wiki API index); when
	-- it is missing, a station ID means docked, as in /evod dump.
	local docked = get(PlayerInStation)
	if docked == nil then docked = station ~= nil and station ~= 0 end
	if not docked then station = nil end
	local held = {}
	if type(PlayerInventoryPairs) == "function" then
		pcall(function()
			for id in PlayerInventoryPairs() do
				if type(id) == "number" then
					local loc = get(GetInventoryItemLocation, id)
					if loc == 0 or (station and loc == station) then
						held[#held + 1] = {
							item_type_id = get(GetInventoryItemType, id) or capture.item_type[id],
							name = get(GetInventoryItemName, id),
							quantity = get(GetInventoryItemQuantity, id),
							unit_cost = get(GetInventoryItemUnitCost, id),
							location = loc,
						}
					end
				end
			end
		end)
	end
	return {
		docked = docked and true or false,
		station_id = station,
		sector_id = get(GetCurrentSectorid),
		credits = get(GetMoney),
		cargo_max = get(GetActiveShipMaxCargo),
		cargo_used = get(GetActiveShipCargoCount),
		held = held,
		max_price_age_days = tonumber(EVO.settings.max_price_age_days),
		allow_grayspace = EVO.settings.allow_grayspace == "YES",
		allow_serco = EVO.settings.allow_serco == "YES",
	}
end

EVO.capture = capture
