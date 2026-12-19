--[[
  EVO - in-game query commands (Phase 3, protocol v2).

  /evot routes, here, best <item>, stock and ledger ask the back end over
  the existing connection and print the chat lines it sends back
  (docs/specs/in-game-commands.md). The back end parses the flags and does
  the analysis, so the answers match the web UI. The plugin only sends the
  words you typed and where you are, and pages long answers:

    -> {"v":2,"type":"query","id":"q-...","payload":{"name":"routes",
        "args":["-j","3"],"context":{...}}}
    <- {"reply":"q-...","lines":["...", "..."]}

  Queries are not kept in the outbox: without a connection the command
  says so at once. Nothing here may raise into the game.
]]

local EVO = EVO

local query = {
	PAGE = 10,           -- lines shown at once; the 10th says how many more
	TIMEOUT_MS = 10000,  -- no reply after this: say so
	pending = nil,       -- { id, name, timer }
	rest = {},           -- lines still to show with /evo more
}

local function say(text)
	print(tostring(text))
end

local function prefix(text)
	print("[EVO] " .. tostring(text))
end

-- Prints up to one page of lines; keeps the rest for /evo more.
local function show(lines)
	local n = #lines
	if n <= query.PAGE then
		for i = 1, n do say(lines[i]) end
		query.rest = {}
		return
	end
	for i = 1, query.PAGE - 1 do say(lines[i]) end
	query.rest = {}
	for i = query.PAGE, n do query.rest[#query.rest + 1] = lines[i] end
	say("... " .. #query.rest .. " more: /" .. EVO.command .. " more")
end

function query.More()
	if #query.rest == 0 then
		prefix("Nothing more to show.")
		return
	end
	show(query.rest)
end

local function finish()
	if query.pending and query.pending.timer then
		pcall(query.pending.timer.Kill, query.pending.timer)
	end
	query.pending = nil
end

-- name: routes | here | best | stock | ledger; args: the words after it.
function query.Ask(name, args)
	local client = EVO.net and EVO.net.client
	if not (client and client.state == "connected") then
		prefix("back end not connected; try /" .. EVO.command .. " connect")
		return false
	end
	if not (EVO.capture and EVO.capture.Envelope) then
		prefix("capture.lua did not load, so queries are not available.")
		return false
	end
	finish()
	local msg = EVO.capture.Envelope("query", {
		name = name,
		args = args or {},
		context = EVO.capture.QueryContext(),
	}, 2)
	-- A query ID of its own, so a reply is never mistaken for an ack.
	msg.id = "q-" .. msg.id
	local line = EVO.json.encode(msg)
	query.pending = { id = msg.id, name = name }
	local timer = Timer()
	query.pending.timer = timer
	local id = msg.id
	timer:SetTimeout(query.TIMEOUT_MS, function()
		if query.pending and query.pending.id == id then
			query.pending = nil
			prefix("No answer from the back end within " .. (query.TIMEOUT_MS / 1000) ..
				" s. Is it up to date? (docker compose up -d --build)")
		end
	end)
	client.SendLine(line)
	return true
end

-- A {"reply": ...} line from the back end.
function query.OnReply(line)
	local data = EVO.json.decode(line)
	if type(data) ~= "table" or type(data.reply) ~= "string" then return end
	if not (query.pending and query.pending.id == data.reply) then
		return -- an answer to an older query: a newer one replaced it
	end
	finish()
	local lines = {}
	if type(data.lines) == "table" then
		for _, l in ipairs(data.lines) do lines[#lines + 1] = tostring(l) end
	end
	if #lines == 0 then lines = { "(no answer)" } end
	show(lines)
end

-- A nack for a query: usually a back end older than this plugin (v1 only).
function query.OnNack(id, err)
	if not (query.pending and query.pending.id == id) then return end
	finish()
	prefix("The back end refused the query (" .. tostring(err) ..
		"). Update it: docker compose up -d --build")
end

EVO.query = query
