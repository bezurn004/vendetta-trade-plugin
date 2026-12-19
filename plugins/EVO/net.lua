--[[
  EVO - networking: the back-end client (Phase 1) and the
  one-shot /evod ping test (Phase 0).

  TCPSocket facts from the Vendetta Lua wiki (page "TCPSocket"):
    sock = TCPSocket()
    ok, err = sock:Connect(host, port)  non-blocking; the write handler is
                                        called when the connect completes,
                                        whether it worked or not
    sock:SetWriteHandler(fn)            called when the connect completes or
                                        there is room to send; nil disables
    sock:SetReadHandler(fn)             called when data can be read
    n = sock:Send(str)                  may send only part of str
    data, errcode = sock:Recv()         all available data; nil on error
    err = sock:GetSocketError()         error flagged on the socket, mostly
                                        useful after the connect completes
  The wiki lists no method to close a socket. See CloseSocket below.

  Nothing here may raise an error into the game: every callback runs
  inside pcall, and failures end in one chat line.
]]

local EVO = EVO

local net = {}

-- Closes a socket. The wiki documents no close method; Disconnect() was
-- confirmed in game (round 2). The others are kept as fallbacks. If none
-- exists we drop the handlers and let the socket be garbage collected.
-- Returns the name of the method that worked, or nil.
local function CloseSocket(sock)
	if not sock then return nil end
	pcall(sock.SetReadHandler, sock, nil)
	pcall(sock.SetWriteHandler, sock, nil)
	for _, name in ipairs({ "Disconnect", "Close", "close" }) do
		local ok, fn = pcall(function() return sock[name] end)
		-- Any non-nil value is tried; pcall reports whether it was callable.
		if ok and fn ~= nil then
			if pcall(fn, sock) then return name end
		end
	end
	return nil
end
net.CloseSocket = CloseSocket

-- Builds the one-line test message. It is a protocol v1 "hello" message,
-- so the same line is valid for the Phase 1 ingest service.
function net.BuildHelloLine()
	local ok_t, now = pcall(function() return os.time() end)
	if not ok_t then now = 0 end
	local char = "unknown"
	pcall(function() char = GetPlayerName() or char end)
	local msg = {
		v = 1,
		id = "ping-" .. tostring(now) .. "-" .. tostring(math.random(100000, 999999)),
		type = "hello",
		ts = now,
		char = char,
		plugin = EVO.version,
		payload = {
			plugin_version = EVO.version,
			test = "ping",
		},
	}
	return EVO.json.encode(msg) .. "\n", msg.id
end

--[[
  Connects to host:port, sends one line, waits for one reply line, then
  closes. Reports progress through report(text). Calls done(result) once,
  where result is a table:
    { ok = bool, stage = "connect" | "send" | "reply" | "timeout",
      detail = string, reply = string or nil, closed_with = string or nil }
]]
function net.Ping(host, port, line, timeout_ms, report, done)
	report = report or function() end
	local finished = false
	local sock
	local timer
	local outbuf = line
	local inbuf = ""
	local connected = false

	local function finish(result)
		if finished then return end
		finished = true
		if timer then pcall(timer.Kill, timer) end
		result.closed_with = CloseSocket(sock)
		if done then pcall(done, result) end
	end

	local function on_write()
		if finished then return end
		if not connected then
			-- First write callback means the connect attempt finished.
			-- GetSocketError returns nothing flagged when it worked (confirmed
			-- in game, 0.2.0: ping to a listener succeeded).
			local err = sock:GetSocketError()
			if err and err ~= "" then
				finish({ ok = false, stage = "connect", detail = tostring(err) })
				return
			end
			connected = true
			report("Connected to " .. host .. ":" .. tostring(port) .. ".")
		end
		if #outbuf > 0 then
			local n = sock:Send(outbuf)
			if n == nil or n < 0 then
				finish({ ok = false, stage = "send", detail = "Send failed: " .. tostring(sock:GetSocketError()) })
				return
			end
			outbuf = outbuf:sub(n + 1)
		end
		if #outbuf == 0 then
			sock:SetWriteHandler(nil)
			report("Sent " .. #line .. " bytes. Waiting for a reply...")
		end
	end

	local function on_read()
		if finished then return end
		local data, errcode = sock:Recv()
		if data == nil or data == "" then
			-- GUESS: empty or nil data means the other end closed the connection.
			if not connected then
				finish({ ok = false, stage = "connect", detail = "error " .. tostring(errcode) })
			else
				finish({ ok = (#outbuf == 0), stage = "reply", detail = "listener closed the connection without replying (error " .. tostring(errcode) .. ")" })
			end
			return
		end
		inbuf = inbuf .. data
		local nl = inbuf:find("\n", 1, true)
		if nl then
			local reply = inbuf:sub(1, nl - 1):gsub("\r$", "")
			finish({ ok = true, stage = "reply", detail = "reply received", reply = reply })
		end
	end

	local ok, err = pcall(function()
		sock = TCPSocket()
		sock:SetWriteHandler(function()
			local cok, cerr = pcall(on_write)
			if not cok then finish({ ok = false, stage = "send", detail = "internal error: " .. tostring(cerr) }) end
		end)
		sock:SetReadHandler(function()
			local cok, cerr = pcall(on_read)
			if not cok then finish({ ok = false, stage = "reply", detail = "internal error: " .. tostring(cerr) }) end
		end)
		local cok, cerr = sock:Connect(host, port)
		if not cok then
			finish({ ok = false, stage = "connect", detail = tostring(cerr) })
			return
		end
		timer = Timer()
		timer:SetTimeout(timeout_ms, function()
			if connected and #outbuf == 0 then
				finish({ ok = true, stage = "timeout", detail = "line sent, but no reply within " .. (timeout_ms / 1000) .. " s" })
			elseif connected then
				finish({ ok = false, stage = "timeout", detail = "connected, but the line was not fully sent" })
			else
				finish({ ok = false, stage = "timeout", detail = "no connection within " .. (timeout_ms / 1000) .. " s" })
			end
		end)
	end)
	if not ok then
		finish({ ok = false, stage = "connect", detail = "internal error: " .. tostring(err) })
	end
end

--[[
  The back-end client (Phase 1).

  Keeps one connection to the ingest service open while capture is on.
  Messages wait in EVO.outbox (outbox.lua) until the server acknowledges
  them, so nothing is lost when the back end is down or restarts: on every
  connect, a hello line and then the whole outbox are sent again in order,
  and the server ignores messages it already has.

  Replies are one JSON line each: {"ack": "<id>"} or
  {"nack": "<id>", "error": "..."}, and {"reply": "q-...", "lines": [...]}
  for queries (query.lua). Both remove the message from the outbox
  (a nacked message would be refused again). They are matched as plain text,
  because the plugin has no JSON decoder.

  Chat stays quiet: one line when the back end cannot be reached, one when
  the connection comes back. /evo status shows the details.
]]

local CONNECT_TIMEOUT_MS = 5000 -- confirmed in Phase 0: no listener = no callback at all
local RETRY_MIN_MS = 5000
local RETRY_MAX_MS = 120000

local client = {
	state = "off", -- off | connecting | connected | waiting
	sock = nil,
	outbuf = "",
	inbuf = "",
	retry_ms = RETRY_MIN_MS,
	acks = 0,
	nacks = 0,
	last_ack_time = nil,
	last_error = nil,
	warned_down = false,
	sent_ids = {}, -- ids written to the socket on this connection
}
net.client = client

local function say(text)
	print("[EVO] " .. tostring(text))
end

local function now()
	local ok, t = pcall(os.time)
	return ok and t or 0
end

local function kill_timer(t)
	if t then pcall(t.Kill, t) end
end

local function address()
	return tostring(EVO.settings.backend_host) .. ":" .. tostring(EVO.settings.backend_port)
end

local function schedule_retry()
	client.state = "waiting"
	client.retry_timer = client.retry_timer or Timer()
	local delay = client.retry_ms
	client.retry_ms = math.min(client.retry_ms * 2, RETRY_MAX_MS)
	client.retry_timer:SetTimeout(delay, function()
		if client.state == "waiting" then
			pcall(client.Connect)
		end
	end)
end

-- Ends the current connection. retry: try again later.
local function drop(reason, retry)
	kill_timer(client.connect_timer)
	CloseSocket(client.sock)
	client.sock = nil
	client.outbuf = ""
	client.inbuf = ""
	client.sent_ids = {}
	client.last_error = reason
	if retry then
		if not client.warned_down then
			client.warned_down = true
			local n = EVO.outbox and EVO.outbox.Count() or 0
			say("Back end not reachable at " .. address() .. " (" .. tostring(reason) ..
				"). Updates are kept and sent when it is back; " .. n .. " waiting.")
		end
		schedule_retry()
	else
		client.state = "off"
	end
end

local function want_write()
	if client.sock and #client.outbuf > 0 then
		pcall(function() client.sock:SetWriteHandler(client.on_write) end)
	end
end

-- Queues one encoded line (with its newline) for sending.
local function push_line(line)
	client.outbuf = client.outbuf .. line
	want_write()
end

local function send_outbox()
	if not EVO.outbox then return end
	for _, entry in ipairs(EVO.outbox.Entries()) do
		if not client.sent_ids[entry.id] then
			client.sent_ids[entry.id] = true
			push_line(entry.line .. "\n")
		end
	end
end

local function on_connected()
	kill_timer(client.connect_timer)
	client.state = "connected"
	client.retry_ms = RETRY_MIN_MS
	client.last_error = nil
	if client.warned_down then
		client.warned_down = false
		local n = EVO.outbox and EVO.outbox.Count() or 0
		say("Back end connected at " .. address() .. "; sending " .. n .. " waiting updates.")
	end
	if EVO.capture and EVO.capture.BuildHello then
		local ok, line = pcall(EVO.capture.BuildHello)
		if ok and line then push_line(line .. "\n") end
	end
	send_outbox()
end

local function handle_reply(line)
	-- Answers to /evo queries (protocol v2) are decoded by query.lua.
	if line:find('"reply"%s*:') then
		if EVO.query then EVO.query.OnReply(line) end
		return
	end
	local qid = line:match('"nack"%s*:%s*"(q%-[^"]*)"')
	if qid then
		if EVO.query then
			EVO.query.OnNack(qid, line:match('"error"%s*:%s*"(.-)"%s*[,}]') or line)
		end
		return
	end
	local id = line:match('"ack"%s*:%s*"([^"]*)"')
	if id then
		client.acks = client.acks + 1
		client.last_ack_time = now()
		client.sent_ids[id] = nil
		if EVO.outbox then EVO.outbox.Remove(id) end
		return
	end
	id = line:match('"nack"%s*:%s*"([^"]*)"')
	client.nacks = client.nacks + 1
	local err = line:match('"error"%s*:%s*"(.-)"%s*[,}]') or line
	client.last_nack = tostring(id) .. ": " .. err
	if id then
		client.sent_ids[id] = nil
		if EVO.outbox then EVO.outbox.Remove(id) end
	end
	if EVO.settings.debug == "YES" then
		say("The back end refused update " .. tostring(id) .. ": " .. err)
	end
end

function client.on_write()
	local ok, err = pcall(function()
		if client.state == "connecting" then
			local serr = client.sock:GetSocketError()
			if serr and serr ~= "" then
				drop(serr, true)
				return
			end
			on_connected()
		end
		if client.state ~= "connected" then return end
		if #client.outbuf > 0 then
			local n = client.sock:Send(client.outbuf)
			if n == nil or n < 0 then
				drop("send failed: " .. tostring(client.sock:GetSocketError()), true)
				return
			end
			client.outbuf = client.outbuf:sub(n + 1)
		end
		if #client.outbuf == 0 and client.sock then
			client.sock:SetWriteHandler(nil)
		end
	end)
	if not ok then drop("internal error: " .. tostring(err), true) end
end

function client.on_read()
	local ok, err = pcall(function()
		if not client.sock then return end
		local data, errcode = client.sock:Recv()
		if data == nil then
			drop("connection closed (" .. tostring(errcode) .. ")", true)
			return
		end
		if data == "" then
			-- GUESS: an empty read without an error code means the server
			-- closed the connection, as in Phase 0's ping test.
			if errcode == nil and client.state == "connected" then
				drop("connection closed by the back end", true)
			end
			return
		end
		client.inbuf = client.inbuf .. data
		while true do
			local nl = client.inbuf:find("\n", 1, true)
			if not nl then break end
			local line = client.inbuf:sub(1, nl - 1)
			client.inbuf = client.inbuf:sub(nl + 1)
			handle_reply(line)
		end
	end)
	if not ok then drop("internal error: " .. tostring(err), true) end
end

-- Starts connecting, unless already connected or connecting.
function client.Connect()
	if client.state == "connected" or client.state == "connecting" then return end
	kill_timer(client.retry_timer)
	local host = EVO.settings.backend_host
	local port = tonumber(EVO.settings.backend_port)
	local ok, err = pcall(function()
		client.state = "connecting"
		client.sent_ids = {}
		client.outbuf = ""
		client.inbuf = ""
		client.sock = TCPSocket()
		client.sock:SetReadHandler(client.on_read)
		client.sock:SetWriteHandler(client.on_write)
		local cok, cerr = client.sock:Connect(host, port)
		if not cok then
			drop(tostring(cerr), true)
			return
		end
		client.connect_timer = client.connect_timer or Timer()
		client.connect_timer:SetTimeout(CONNECT_TIMEOUT_MS, function()
			if client.state == "connecting" then
				drop("no answer within " .. (CONNECT_TIMEOUT_MS / 1000) .. " s", true)
			end
		end)
	end)
	if not ok then drop("internal error: " .. tostring(err), true) end
end

-- Closes the connection and stops retrying.
function client.Disconnect()
	kill_timer(client.retry_timer)
	drop("disconnected by the player", false)
	client.warned_down = false
	client.retry_ms = RETRY_MIN_MS
end

-- Sends one line now (a query): not kept in the outbox. Returns false
-- when not connected.
function client.SendLine(line)
	if client.state ~= "connected" then return false end
	push_line(line .. "\n")
	return true
end

-- Called by the outbox when a new message is added.
function client.Notify()
	if client.state == "connected" then
		send_outbox()
	end
end

-- Connection details for /evo status.
function client.Info()
	local state = client.state
	if state == "waiting" then state = "waiting to retry" end
	return {
		state = state,
		address = address(),
		last_error = client.last_error,
		acks = client.acks,
		last_ack_age = client.last_ack_time and (now() - client.last_ack_time) or nil,
		nacks = client.nacks,
		last_nack = client.last_nack,
	}
end

EVO.net = net
