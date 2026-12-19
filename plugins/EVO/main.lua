--[[
  EVO (Erum's Virtual Organizer) - records Vendetta Online market and
  cargo data. Called VendettaTrade before 0.6.0 (decision 0017).

  It records each station's market when you dock, your jumps between
  sectors, your trades, your inventory and the best prices the game
  reports for your cargo, and sends them to the back end on this PC.
  Read-only query commands are answered by the back end: /evot routes,
  here, best and /evo stock, ledger. What the game's API returns is in
  docs/api-findings.md.

  Commands, split by domain (decision 0017):
    /evo    core: window, status, settings, connection, stock, ledger
    /evot   trade: routes, here, best
    /evom   mining (none yet)
    /evos   missions (none yet)
    /evod   debug: dump, ping, events
    /vtrade old name, kept for one release: runs the command and names
            the new one

  Files (loaded below with dofile):
    main.lua     settings, window, commands, events
    json.lua     minimal JSON encoder
    outbox.lua   messages waiting for the back end, saved to a cache file
    net.lua      back-end client, and the /evod ping test
    capture.lua  game events -> protocol messages
    probe.lua    debug probes (/evod dump, events)
    query.lua    /evot routes, here, best; /evo stock, ledger, more

  API notes (checked against the Vendetta Lua wiki and existing plugins):
    declare(name, value)            - creates a global the plugin sandbox allows
    RegisterUserCommand(name, fn)   - fn(unused, args) runs on /name
    RegisterEvent(obj, "EVENT")     - calls obj:OnEvent(event, ...) or obj(event, ...)
    gkini.ReadString/WriteString    - read/write config.ini (account-wide, per install)
    iup.dialog / ShowDialog / HideDialog - IUP based UI
  Items marked GUESS below were not confirmed in the official docs.
]]

declare("EVO", EVO or {})

local EVO = EVO
EVO.name = "EVO"
EVO.version = "0.6.0"
EVO.command = "evo"

-- Settings live in config.ini under this section. Settings saved before
-- the rename are under OLD_INI_SECTION and are copied once (decision 0017).
local INI_SECTION = "EVO"
local OLD_INI_SECTION = "VendettaTrade"
local COPIED_KEY = "copied_old_settings"

-- Every setting with its default. Values are stored as strings in config.ini.
EVO.defaults = {
	open_on_login = "NO",   -- open the window when entering the game
	cargo_alert_pct = "90", -- placeholder for a future mining "cargo nearly full" alert
	backend_host = "127.0.0.1", -- ingest service host; keep it local
	backend_port = "47700",     -- ingest service TCP port
	capture_enabled = "YES",    -- record and send market data
	debug = "NO",               -- YES prints a dump to chat on every dock
	max_price_age_days = "7",   -- queries ignore prices older than this
	allow_grayspace = "NO",     -- queries include Grayspace stations
	allow_serco = "NO",         -- queries include Serco stations
}

EVO.settings = {}

local function msg(text)
	-- print() goes to the chat/console log in VO.
	print("[EVO] " .. tostring(text))
end

-- Settings ------------------------------------------------------------------

-- Copies the settings saved under the old name, once. Keys already saved
-- under the new name win. Returns how many settings were copied.
function EVO.CopyOldSettings()
	if gkini.ReadString(INI_SECTION, COPIED_KEY, "NO") == "YES" then return 0 end
	local n = 0
	for key in pairs(EVO.defaults) do
		local old = gkini.ReadString(OLD_INI_SECTION, key, "")
		if old ~= "" and gkini.ReadString(INI_SECTION, key, "") == "" then
			gkini.WriteString(INI_SECTION, key, old)
			n = n + 1
		end
	end
	gkini.WriteString(INI_SECTION, COPIED_KEY, "YES")
	return n
end

function EVO.LoadSettings()
	pcall(EVO.CopyOldSettings)
	for key, default in pairs(EVO.defaults) do
		EVO.settings[key] = gkini.ReadString(INI_SECTION, key, default)
	end
end

function EVO.SaveSettings()
	for key, value in pairs(EVO.settings) do
		-- gkini does not escape newlines or "=", so strip them before writing.
		local clean = tostring(value):gsub("[\r\n=]", "")
		gkini.WriteString(INI_SECTION, key, clean)
	end
end

-- Checks a value before it is saved. Returns the cleaned value or nil.
local validators = {
	open_on_login = function(v)
		v = string.upper(tostring(v))
		if v == "YES" or v == "NO" then return v end
	end,
	cargo_alert_pct = function(v)
		local n = tonumber(v)
		if n and n >= 1 and n <= 100 then return tostring(math.floor(n)) end
	end,
	backend_host = function(v)
		v = tostring(v)
		-- A host name or IPv4 address: letters, digits, dots and dashes only.
		if v:match("^[%w%.%-]+$") and #v <= 253 then return v end
	end,
	backend_port = function(v)
		local n = tonumber(v)
		if n and n >= 1 and n <= 65535 and n == math.floor(n) then return tostring(n) end
	end,
	debug = function(v)
		v = string.upper(tostring(v))
		if v == "YES" or v == "NO" then return v end
	end,
	capture_enabled = function(v)
		v = string.upper(tostring(v))
		if v == "YES" or v == "NO" then return v end
	end,
	max_price_age_days = function(v)
		local n = tonumber(v)
		if n and n > 0 and n <= 3650 then return tostring(n) end
	end,
	allow_grayspace = function(v)
		v = string.upper(tostring(v))
		if v == "YES" or v == "NO" then return v end
	end,
	allow_serco = function(v)
		v = string.upper(tostring(v))
		if v == "YES" or v == "NO" then return v end
	end,
}

-- Returns true when the setting was saved.
function EVO.Set(key, value)
	if EVO.defaults[key] == nil then
		msg("Unknown setting: " .. tostring(key))
		return false
	end
	local clean = tostring(value)
	if validators[key] then
		clean = validators[key](value)
	end
	if clean == nil then
		msg("Invalid value for " .. key .. ": " .. tostring(value))
		return false
	end
	EVO.settings[key] = clean
	EVO.SaveSettings()
	return true
end

-- Window --------------------------------------------------------------------

function EVO.BuildDialog()
	local login_toggle = iup.stationtoggle {
		title = "Open this window when I enter the game",
		value = (EVO.settings.open_on_login == "YES") and "ON" or "OFF",
		action = function(self)
			EVO.Set("open_on_login", (self.value == "ON") and "YES" or "NO")
		end,
	}

	local cargo_text = iup.text {
		value = EVO.settings.cargo_alert_pct,
		size = "40x", -- GUESS: VO plugins usually size by %; tweak in-game
	}

	local save_button = iup.stationbutton {
		title = "Save",
		action = function()
			if EVO.Set("cargo_alert_pct", cargo_text.value) then
				msg("Settings saved.")
			else
				msg("Cargo alert must be a number from 1 to 100.")
				cargo_text.value = EVO.settings.cargo_alert_pct
			end
		end,
	}

	local close_button = iup.stationbutton {
		title = "Close",
		action = function()
			EVO.Close()
		end,
	}

	-- Layout copied from the pattern Neoloader uses: a full-screen, dimmed
	-- dialog with a centered frame.
	local dlg = iup.dialog {
		topmost = "YES",
		fullscreen = "YES",
		bgcolor = "0 0 0 150 *",
		defaultesc = close_button, -- GUESS: standard IUP attribute, not confirmed in VO docs
		iup.vbox {
			iup.fill {},
			iup.hbox {
				iup.fill {},
				iup.stationsubframe {
					expand = "NO",
					iup.vbox {
						margin = "10x10",
						gap = 8,
						iup.label { title = "Erum's Virtual Organizer (EVO) " .. EVO.version, font = Font.H4 },
						iup.label { title = "Trading and mining tools will appear here." },
						login_toggle,
						iup.hbox {
							alignment = "ACENTER",
							gap = 5,
							iup.label { title = "Cargo alert at" },
							cargo_text,
							iup.label { title = "% full (not active yet)" },
						},
						iup.hbox { iup.fill {}, save_button, close_button, gap = 5 },
					},
				},
				iup.fill {},
			},
			iup.fill {},
		},
	}
	dlg:map()
	return dlg
end

function EVO.Open()
	if not EVO.dialog then
		EVO.dialog = EVO.BuildDialog()
	end
	ShowDialog(EVO.dialog)
end

function EVO.Close()
	if EVO.dialog then
		HideDialog(EVO.dialog)
	end
end

-- Other files ---------------------------------------------------------------

-- dofile paths are relative to this plugin's folder (confirmed in game,
-- 0.2.0). Each file is loaded in protected mode, so a failure only
-- disables the commands that file provides.
EVO.loaded = {}

local function load_file(name)
	local ok, err = pcall(dofile, name)
	EVO.loaded[name] = ok and "loaded" or ("FAILED: " .. tostring(err))
	return ok
end

load_file("json.lua")
load_file("outbox.lua")
load_file("net.lua")
load_file("capture.lua")
load_file("probe.lua")
load_file("query.lua")

local function need(module, file)
	if EVO[module] then return true end
	msg(file .. " did not load, so this command is not available. See /" .. EVO.command .. " status")
	return false
end

-- Slash command -------------------------------------------------------------

-- Each command word belongs to one slash command (decision 0017). The
-- help lines are shown in this order by /<command> help.
EVO.commands = {
	evo = {
		{ "", "open the window" },
		{ "status [files]", "connection, unsent updates, settings; 'files' lists the Lua files" },
		{ "stock [-l N] [-sn|-sq [asc|desc]]", "what you own and where" },
		{ "ledger [-d N] [-t]", "credits in and out over N days" },
		{ "more", "the rest of the last answer" },
		{ "sync", "send your full inventory to the back end now" },
		{ "connect | disconnect", "connect to the back end now, or stop" },
		{ "settings", "list saved settings" },
		{ "set <key> <value>", "change a setting" },
		{ "help", "this help; /evot, /evom, /evos and /evod help list theirs" },
	},
	evot = {
		{ "routes [-j N] [-l] [-bl] [-t tg,or]", "best trades from here" },
		{ "here [-j N] [-l]", "what this station pays for your cargo" },
		{ "best <item> [-j N] [-l]", "cheapest sellers and best payers" },
	},
	evom = {},
	evos = {},
	evod = {
		{ "dump [all]", "print station, IDs and market data to chat" },
		{ "ping", "send one test line to the back end" },
		{ "events on|all|off|save", "show game events in chat (all = with best prices), or save them to a file" },
	},
}
EVO.command_titles = {
	evo = "core", evot = "trade", evom = "mining", evos = "missions", evod = "debug, for testing",
}
-- The old command, kept for one release (decision 0017).
EVO.old_command = "vtrade"

-- word -> the slash command it belongs to, e.g. routes -> evot.
EVO.home = { open = "evo", disconnect = "evo" }
for name, list in pairs(EVO.commands) do
	for _, entry in ipairs(list) do
		local word = entry[1]:match("^(%a+)")
		if word then EVO.home[word] = name end
	end
end

-- "/evod events" for the word "events": the full command to type.
function EVO.Cmd(word)
	return "/" .. (EVO.home[word] or EVO.command) .. " " .. word
end

local function usage(name)
	local list = EVO.commands[name] or {}
	msg("/" .. name .. " (" .. EVO.command_titles[name] .. ") commands:")
	if #list == 0 then
		msg("  none yet")
	end
	for _, entry in ipairs(list) do
		local left = "/" .. name
		if entry[1] ~= "" then left = left .. " " .. entry[1] end
		msg("  " .. left .. "   " .. entry[2])
	end
	if name ~= EVO.command then
		msg("  /" .. EVO.command .. " help lists the core commands")
	end
end

local function sorted_keys(t)
	local keys = {}
	for k in pairs(t) do keys[#keys + 1] = k end
	table.sort(keys)
	return keys
end

local function on_off(v) return v and "on" or "off" end

-- /evo status: a few lines. /evo status files lists each Lua file.
function EVO.Status(detail)
	if detail == "files" then
		msg("EVO " .. EVO.version .. " Lua files:")
		for _, name in ipairs(sorted_keys(EVO.loaded)) do
			msg("  " .. name .. ": " .. EVO.loaded[name])
		end
		return
	end

	msg("EVO " .. EVO.version)
	local n, failed = 0, 0
	for _, state in pairs(EVO.loaded) do
		if state == "loaded" then n = n + 1 else failed = failed + 1 end
	end
	local files = "  Lua files loaded [" .. n .. "]"
	if failed > 0 then files = files .. ", FAILED [" .. failed .. "]" end
	msg(files .. ": verbose check file status with '" .. EVO.Cmd("status") .. " files'")

	local unsent = "unsent updates: ?"
	if EVO.outbox then
		unsent = "unsent updates: " .. EVO.outbox.Count() ..
			" (" .. math.floor(EVO.outbox.Bytes() / 1024) .. " KB)"
	end
	if EVO.net and EVO.net.client then
		local info = EVO.net.client.Info()
		local line = "  connection: " .. info.state .. " (" .. info.address .. ")"
		if info.last_error then line = line .. ", last error: " .. info.last_error end
		msg(line)
		local last = info.last_ack_age and (info.last_ack_age .. " secs ago") or "never"
		msg("  acks: " .. info.acks .. ", last: " .. last .. ", refused: " .. info.nacks .. ", " .. unsent)
		if info.last_nack then msg("  last refused: " .. info.last_nack) end
	else
		msg("  " .. unsent)
	end
	if EVO.outbox then
		if EVO.outbox.Dropped() > 0 then
			msg("  dropped because the outbox was full: " .. EVO.outbox.Dropped())
		end
		if EVO.outbox.save_error then
			msg("  cache file error: " .. EVO.outbox.save_error)
		end
	end

	local flags = "  capture: " .. on_off(EVO.settings.capture_enabled == "YES") ..
		", debug (dump on dock): " .. on_off(EVO.settings.debug == "YES")
	if EVO.probe then
		flags = flags .. ", events display: " .. on_off(EVO.probe.events_on) ..
			", event records " .. #EVO.probe.event_log
	end
	msg(flags)

	if EVO.capture then
		local parts = {}
		for _, k in ipairs(sorted_keys(EVO.capture.sent)) do
			parts[#parts + 1] = k .. " " .. EVO.capture.sent[k]
		end
		msg("  captured this session: " .. (#parts > 0 and table.concat(parts, ", ") or "nothing yet"))
	end
	if EVO.last_ping then
		msg("  last ping: " .. EVO.last_ping)
	end
end

function EVO.Ping()
	if not (need("json", "json.lua") and need("net", "net.lua")) then return end
	if EVO.ping_running then
		msg("A ping is already running.")
		return
	end
	local host = EVO.settings.backend_host
	local port = tonumber(EVO.settings.backend_port)
	local okb, line = pcall(EVO.net.BuildHelloLine)
	if not okb then
		msg("Ping could not build its test message: " .. tostring(line))
		return
	end
	EVO.ping_running = true
	msg("Ping: connecting to " .. host .. ":" .. port .. " ...")
	EVO.net.Ping(host, port, line, 5000, msg, function(r)
		EVO.ping_running = false
		local text
		if r.ok and r.reply then
			text = "OK, the line arrived and the listener replied: " .. r.reply
		elseif r.ok then
			text = "OK, the line was sent (" .. r.detail .. ")"
		else
			text = "FAILED at " .. r.stage .. ": " .. r.detail
		end
		EVO.last_ping = text
		msg("Ping " .. text)
		msg("Socket closed with: " .. tostring(r.closed_with or "no close method found"))
	end)
end

-- Runs one command word, whichever slash command it came from. args is a
-- table of space-separated words (args[1] is the word).
function EVO.Run(args)
	local sub = args and args[1] and string.lower(args[1]) or nil
	local arg2 = args and args[2] and string.lower(args[2]) or nil
	if sub == nil or sub == "open" then
		EVO.Open()
	elseif sub == "status" then
		EVO.Status(arg2)
	elseif sub == "sync" then
		if not need("capture", "capture.lua") then return end
		if EVO.settings.capture_enabled ~= "YES" then
			msg("Capture is off. /" .. EVO.command .. " set capture_enabled yes to turn it on.")
			return
		end
		if EVO.capture.Inventory("sync") then
			msg("Inventory queued for the back end: " .. EVO.capture.InventoryCount .. " items.")
		else
			msg("The game gave no inventory list, so nothing was sent.")
		end
	elseif sub == "routes" or sub == "here" or sub == "best" or sub == "stock" or sub == "ledger" then
		if not need("query", "query.lua") then return end
		local rest = {}
		for i = 2, #(args or {}) do rest[#rest + 1] = args[i] end
		EVO.query.Ask(sub, rest)
	elseif sub == "more" then
		if need("query", "query.lua") then EVO.query.More() end
	elseif sub == "settings" then
		for _, key in ipairs(sorted_keys(EVO.defaults)) do
			msg(key .. " = " .. tostring(EVO.settings[key]))
		end
	elseif sub == "set" then
		if not (args[2] and args[3]) then
			msg("Usage: /" .. EVO.command .. " set <key> <value>")
			return
		end
		if EVO.Set(args[2], args[3]) then
			msg(args[2] .. " = " .. EVO.settings[args[2]])
			if args[2] == "capture_enabled" or args[2] == "backend_host" or args[2] == "backend_port" then
				EVO.StartCapture()
			end
		end
	elseif sub == "dump" then
		if need("probe", "probe.lua") then EVO.probe.Dump(arg2 == "all") end
	elseif sub == "ping" then
		EVO.Ping()
	elseif sub == "events" then
		if not need("probe", "probe.lua") then return end
		if arg2 == "on" or arg2 == "all" then
			EVO.probe.events_on = true
			EVO.probe.events_all = (arg2 == "all")
			msg("Game events will be shown in chat" ..
				(arg2 == "all" and ", including SYSTEM_BEST_PRICE" or " (SYSTEM_BEST_PRICE is logged but not shown; use 'events all')") ..
				". " .. EVO.Cmd("events") .. " off to stop.")
		elseif arg2 == "off" then
			EVO.probe.events_on = false
			msg("Event display off. Events are still recorded; " .. EVO.Cmd("events") .. " save writes them to a file.")
		elseif arg2 == "save" then
			EVO.probe.SaveEventLog()
		else
			msg("Usage: " .. EVO.Cmd("events") .. " on|all|off|save")
		end
	elseif sub == "connect" then
		if not need("net", "net.lua") then return end
		if EVO.settings.capture_enabled ~= "YES" then
			msg("Capture is off. /" .. EVO.command .. " set capture_enabled yes to turn it on.")
			return
		end
		EVO.net.client.warned_down = false
		EVO.net.client.Disconnect()
		EVO.net.client.Connect()
		msg("Connecting to " .. EVO.settings.backend_host .. ":" .. EVO.settings.backend_port .. " ...")
	elseif sub == "disconnect" then
		if not need("net", "net.lua") then return end
		EVO.net.client.Disconnect()
		msg("Disconnected. Updates are kept until /" .. EVO.command .. " connect.")
	end
end

-- /<name> [word ...]: name is evo, evot, evom, evos or evod. args is a
-- table of space-separated words, or nil when none were given.
function EVO.Command(name, args)
	local sub = args and args[1] and string.lower(args[1]) or nil
	if sub == nil and name == EVO.command then
		EVO.Open()
		return
	end
	local home = sub and EVO.home[sub]
	if sub == nil or sub == "help" or home == nil then
		usage(name)
	elseif home ~= name then
		msg(sub .. " is under /" .. home .. ": " .. EVO.Cmd(sub) ..
			(args[2] and (" " .. table.concat(args, " ", 2)) or ""))
	else
		EVO.Run(args)
	end
end

-- /vtrade [word ...]: the old command. Runs the word and names its new
-- command, so muscle memory still works for one release.
function EVO.OldCommand(args)
	local sub = args and args[1] and string.lower(args[1]) or nil
	if sub == nil then
		msg("/" .. EVO.old_command .. " is now /" .. EVO.command .. " (Erum's Virtual Organizer).")
		EVO.Open()
		return
	end
	local home = EVO.home[sub]
	if home == nil or sub == "help" then
		msg("/" .. EVO.old_command .. " is now /" .. EVO.command .. ". Commands are split: /evo core, /evot trade, /evod debug.")
		usage(EVO.command)
		return
	end
	msg("/" .. EVO.old_command .. " " .. sub .. " is now " .. EVO.Cmd(sub) .. ".")
	EVO.Run(args)
end

-- Capture -------------------------------------------------------------------

-- Loads unsent updates from the cache file and connects to the back end.
-- Runs when the player enters the game, after a settings change, and at
-- load when the plugin is reloaded in game.
function EVO.StartCapture()
	if not (EVO.outbox and EVO.net and EVO.capture) then return end
	local char = EVO.capture.CharName()
	if not char then return end -- not in game yet
	local n = EVO.outbox.Load(char)
	if n > 0 then
		msg(n .. " unsent updates from last time will be sent to the back end.")
	end
	EVO.capture.Start()
	if EVO.settings.capture_enabled == "YES" then
		EVO.net.client.Connect()
	else
		EVO.net.client.Disconnect()
	end
end

-- Events --------------------------------------------------------------------

function EVO:OnEvent(event, ...)
	-- GUESS: PLAYER_ENTERED_GAME is used by other plugins (TargetTools) for
	-- "logged in"; exact timing is not documented on the wiki.
	if event == "PLAYER_ENTERED_GAME" then
		EVO.LoadSettings()
		if EVO.settings.open_on_login == "YES" then
			EVO.Open()
		end
		pcall(EVO.StartCapture)
	elseif event == "PLAYER_LOGGED_OUT" or event == "UNLOAD_INTERFACE" then
		-- GUESS: both events are listed on the wiki's Eventtype page; not
		-- yet seen in game. Saving here is a backstop: the outbox is also
		-- saved a few seconds after every change.
		if EVO.outbox then pcall(EVO.outbox.Save) end
		if event == "PLAYER_LOGGED_OUT" and EVO.net then pcall(EVO.net.client.Disconnect) end
	elseif event == "ENTERED_STATION" then
		if EVO.settings.debug == "YES" and EVO.probe then
			-- A one-second wait worked in 0.2.0. Whether the market is ready
			-- the instant the event fires is checked by the event log
			-- (ENTERED_STATION ... merch=N).
			pcall(function()
				EVO.dock_timer = EVO.dock_timer or Timer()
				EVO.dock_timer:SetTimeout(1000, function()
					pcall(EVO.probe.Dump, false)
				end)
			end)
		end
	end
end

-- Startup -------------------------------------------------------------------

EVO.LoadSettings()
-- The command runs in protected mode so a bug shows one chat line
-- instead of a Lua error in the game.
for _, name in ipairs({ "evo", "evot", "evom", "evos", "evod" }) do
	RegisterUserCommand(name, function(_, args)
		local ok, err = pcall(EVO.Command, name, args)
		if not ok then
			msg("Command failed: " .. tostring(err))
		end
	end)
end
RegisterUserCommand(EVO.old_command, function(_, args)
	local ok, err = pcall(EVO.OldCommand, args)
	if not ok then
		msg("Command failed: " .. tostring(err))
	end
end)
RegisterEvent(EVO, "PLAYER_ENTERED_GAME")
RegisterEvent(EVO, "PLAYER_LOGGED_OUT")
RegisterEvent(EVO, "UNLOAD_INTERFACE")
RegisterEvent(EVO, "ENTERED_STATION")
if EVO.capture then
	EVO.capture.RegisterEvents()
end
if EVO.probe then
	EVO.probe.RegisterEvents()
end
-- After /lua ReloadInterface() the player is already in game.
pcall(EVO.StartCapture)
