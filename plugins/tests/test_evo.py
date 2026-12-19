"""Tests for the EVO plugin, run outside the game.

The plugin runs in a real Lua 5.1 interpreter (lupa) with small stand-ins
for the game's API. TCPSocket is backed by a real socket, so /evod ping
is tested end to end against tools/listen.py.

Run:  pip install lupa pytest  &&  pytest plugins/tests
"""

from __future__ import annotations

import contextlib
import json
import os
import select
import socket
import sys
import threading
import time
from pathlib import Path
from typing import ClassVar

import pytest

lua51 = pytest.importorskip("lupa.lua51")

REPO = Path(__file__).resolve().parents[2]
PLUGIN = REPO / "plugins" / "EVO"
sys.path.insert(0, str(REPO / "tools"))
import listen

GAME_STUBS = r"""
chat = {}
function print(...)
  local parts = {}
  for i = 1, select("#", ...) do parts[#parts + 1] = tostring(select(i, ...)) end
  chat[#chat + 1] = table.concat(parts, " ")
end
function declare(name, value) _G[name] = value end

ini = {}
gkini = {
  ReadString = function(section, key, default)
    local v = ini[section .. "." .. key]
    if v == nil then return default end
    return v
  end,
  WriteString = function(section, key, value) ini[section .. "." .. key] = value end,
}

commands, events = {}, {}
function RegisterUserCommand(name, fn) commands[name] = fn end
function RegisterEvent(obj, name)
  events[name] = events[name] or {}
  table.insert(events[name], obj)
end
function fire(name, ...)
  for _, obj in ipairs(events[name] or {}) do obj:OnEvent(name, ...) end
end

notes = {}
notes_crlf = false
function SaveSystemNotes(text, id)
  if notes_crlf then text = text:gsub("\n", "\r\n") end
  notes[id] = text
end
function LoadSystemNotes(id) return notes[id] end

timers = {}
function Timer()
  local t = { active = false }
  function t:SetTimeout(ms, fn) self.fn = fn or self.fn; self.active = true; timers[#timers + 1] = self end
  function t:Kill() self.active = false end
  function t:IsActive() return self.active end
  return t
end
function fire_timers()
  local list = timers
  timers = {}
  for _, t in ipairs(list) do
    if t.active then t.active = false; t.fn() end
  end
end

iup = setmetatable({}, { __index = function() return function(t) return t end end })
Font = { H4 = 0 }
function ShowDialog() end
function HideDialog() end

-- Game data for /evod dump: docked at Deneb Meditation, Deneb K-5, with
-- the IDs and formats seen in game with plugin 0.2.0.
docked = true
function GetCurrentSystemid() return 4 end
function GetCurrentSectorid() return 843 end
SystemNames = { [4] = "Deneb", Deneb = 4, [5] = "Eo", Eo = 5 }
function SplitSectorID(id)
  local rest = id - 1
  return math.floor(rest / 256) + 1, rest % 16 + 1, math.floor((rest % 256) / 16) + 1
end
function GetSystemID(id) return SplitSectorID(id) end
local function label(id)
  local sys, h, v = SplitSectorID(id)
  return SystemNames[sys], string.char(64 + h) .. "-" .. v
end
function LocationStr(id) local n, l = label(id) return n .. " System, Sector " .. l end
function ShortLocationStr(id) local n, l = label(id) return n .. " " .. l end
function AbbrLocationStr(id) return "Den K5" end
function GetCurrentStationID() if docked then return 215809 end return nil end
-- Two stations exist: Deneb K-5 (215809) and Deneb O-3 (208641).
station_names = { [215809] = "Deneb Meditation", [208641] = "Ellias Stand" }
function GetStationName(id)
  local n = station_names[id]
  if not n then error("invalid station id") end
  return n
end
function GetSectorIDOfStation(id) return math.floor(id / 256) end
function GetStationFaction(id) return 1 end
function GetCurrentStationType() return 2 end
function GetStationLocation(id) return id end
function GetPlayerName() return "Tester" end
function GetMoney() return 12345 end
function GetActiveShipName() return "Centaur" end
function GetActiveShipCargoCount() return 10 end
function GetActiveShipMaxCargo() return 60 end
merch = {}
for i = 1, 12 do
  merch[i] = { itemid = 100 + i, itemtype = 9000 + i, name = "Item " .. i, price = 10 * i, volume = 1, mass = 0.5, type = "commodities", sortgroup = "ore" }
end
function GetNumStationMerch() return #merch end
function GetStationMerchInfo(i) return merch[i] end
sellable = { [501] = { name = "Ferric Ore", price = 30, itemtype = 9001, unitcost = 12 } }
function StationSellableInventoryPairs() return pairs(sellable) end
function GetStationSellableInventoryPriceByID(itemid, qty) return 30 * qty, 30 end
function GetInventoryItemQuantity(itemid) return 5 end
function GetInventoryItemLocation(itemid) return 777 end
function GetInventoryItemName(itemid) return "Ferric Ore" end
function GetInventoryItemUnitCost(itemid) return 12 end
function GetNumStationDesiredItems() return 2 end
function GetStationDesiredItem(i) return ({ "Water", "Food" })[i] end
function GetBestPriceInfoOfItem(itemid) return 42, 81501 end
"""


class FakeTCPSocket:
    """TCPSocket stand-in backed by a real non-blocking socket.

    lupa drops the Lua 'self' argument of sock:Method(...) calls, so the
    methods take the game API's arguments only.
    """

    instances: ClassVar[list[FakeTCPSocket]] = []

    def __init__(self) -> None:
        self.sock: socket.socket | None = None
        self.read_handler = None
        self.write_handler = None
        self.connecting = False
        self.closed = False
        FakeTCPSocket.instances.append(self)

    def Connect(self, host, port):
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.sock.setblocking(False)
        err = self.sock.connect_ex((host, int(port)))
        if err not in (
            0,
            115,
            36,
            10035,
        ):  # 0, EINPROGRESS (Linux, macOS), WSAEWOULDBLOCK
            return None, os.strerror(err)
        self.connecting = True
        return 1, None

    def SetReadHandler(self, fn=None):
        self.read_handler = fn

    def SetWriteHandler(self, fn=None):
        self.write_handler = fn

    def Send(self, data):
        try:
            return self.sock.send(data.encode("latin-1") if isinstance(data, str) else data)
        except BlockingIOError:
            return 0

    def Recv(self):
        try:
            data = self.sock.recv(65536)
        except BlockingIOError:
            return "", None
        except OSError as exc:
            return None, exc.errno
        return data.decode("latin-1"), None

    def GetSocketError(self):
        err = self.sock.getsockopt(socket.SOL_SOCKET, socket.SO_ERROR)
        return os.strerror(err) if err else None

    def Disconnect(self):
        self.closed = True
        if self.sock:
            self.sock.close()

    def pump(self) -> bool:
        """Run ready handlers once. Returns False when nothing can happen."""
        if self.closed or self.sock is None:
            return False
        r, w, _ = select.select([self.sock], [self.sock] if self.write_handler else [], [], 0.05)
        if w and self.write_handler:
            self.connecting = False
            self.write_handler()
        if r and self.read_handler and not self.closed:
            self.read_handler()
        return True


def load_plugin(port: int, setup: str = ""):
    """Start the plugin in a fresh Lua state, with the back end on port."""
    FakeTCPSocket.instances = []
    lua = lua51.LuaRuntime(unpack_returned_tuples=True)
    lua.execute(GAME_STUBS)
    lua.globals().TCPSocket = FakeTCPSocket
    lua.execute(f'ini["EVO.backend_port"] = "{port}"')
    if setup:
        lua.execute(setup)
    lua.execute((PLUGIN / "main.lua").read_text())
    return lua


@pytest.fixture
def game(monkeypatch):
    monkeypatch.chdir(PLUGIN)  # dofile("json.lua") is relative to the plugin folder
    # Nothing listens on this port, so the plugin's own connection attempt
    # at load fails quietly.
    return load_plugin(free_port(), 'ini["EVO.capture_enabled"] = "NO"')


def run(lua, *words, command=None):
    """Type /<command> <words> and return the new chat lines.

    Without a command, the one the first word belongs to (/evo, /evot or
    /evod) is used, as a player following the help would type it.
    """
    before = len(lua.globals().chat)
    args = lua.table(*words) if words else None
    if command is None:
        command = (lua.globals().EVO.home[words[0]] if words else None) or "evo"
    lua.globals().commands[command](None, args)
    chat = lua.globals().chat
    return [chat[i] for i in range(before + 1, len(chat) + 1)]


def all_chat(lua):
    chat = lua.globals().chat
    return [chat[i] for i in range(1, len(chat) + 1)]


def test_all_files_load(game):
    lines = run(game, "status", "files")
    text = "\n".join(lines)
    assert "EVO 0.6.0" in text
    for name in ("json.lua", "outbox.lua", "net.lua", "capture.lua", "probe.lua", "query.lua"):
        assert f"{name}: loaded" in text


def test_status_is_short(game):
    lines = [line.removeprefix("[EVO] ") for line in run(game, "status")]
    assert lines[0] == "EVO 0.6.0"
    assert lines[1] == (
        "  Lua files loaded [6]: verbose check file status with '/evo status files'"
    )
    assert lines[2].startswith("  connection: off (127.0.0.1:")
    assert lines[3] == ("  acks: 0, last: never, refused: 0, unsent updates: 0 (0 KB)")
    assert lines[4] == (
        "  capture: off, debug (dump on dock): off, events display: off, event records 0"
    )
    assert lines[5] == "  captured this session: nothing yet"
    assert len(lines) == 6


def test_status_shows_a_failed_file(game):
    game.execute('EVO.loaded["extra.lua"] = "FAILED: boom"')
    text = "\n".join(run(game, "status"))
    assert "Lua files loaded [6], FAILED [1]" in text
    assert "extra.lua: FAILED: boom" in "\n".join(run(game, "status", "files"))


def test_json_encoder(game):
    enc = game.eval("EVO.json.encode")
    assert enc(game.table(1, 2, 3)) == "[1,2,3]"
    assert enc(game.table_from({"b": 1, "a": True})) == '{"a":true,"b":1}'
    assert enc('he said "hi"\n\\') == r'"he said \"hi\"\n\\"'
    assert enc(game.eval("{}")) == "{}"
    assert enc(1.5) == "1.5"
    assert enc(3228163295) == "3228163295"
    assert enc(-7) == "-7"
    assert enc(game.eval("0/0")) == "null"
    nested = game.eval('{v=1, payload={merch={{itemid=5, name="Ore"}}}}')
    assert json.loads(enc(nested)) == {
        "v": 1,
        "payload": {"merch": [{"itemid": 5, "name": "Ore"}]},
    }


def test_dump_shows_ids_and_market(game):
    text = "\n".join(run(game, "dump"))
    assert "GetCurrentStationID(): 215809" in text
    assert "SplitSectorID(sectorid): systemid=4 h=11 v=5" in text
    assert "Computed label: Deneb K-5  (MATCHES ShortLocationStr)" in text
    assert "= 843  (MATCHES sectorid)" in text
    assert "sector 843 (Deneb K-5), n=1  (MATCHES this sector)" in text
    assert "GetNumStationMerch(): 12" in text
    assert "GetStationMerchInfo(0): nil; GetStationMerchInfo(n+1): nil" in text
    assert '[10] itemid=110 itemtype=9010 name="Item 10" price=100' in text
    assert "[11]" not in text
    assert "2 more (use /evod dump all)" in text
    assert 'itemid=501 itemtype=9001 name="Ferric Ore" qty=5' in text
    assert "unitcost=12 GetInventoryItemUnitCost=12" in text
    assert '[2] "Food"' in text
    assert "GetBestPriceInfoOfItem(501): 42, station 81501 = Deneb O-3 station 1" in text
    # A copy of the dump is saved to the log notes file.
    saved = game.eval("notes[4771]")
    assert "Deneb Meditation" in saved


def test_dump_all_and_undocked(game):
    assert any("[12] itemid=112" in line for line in run(game, "dump", "all"))
    game.execute("docked = false")
    text = "\n".join(run(game, "dump"))
    assert "Not docked" in text
    assert "GetNumStationMerch" not in text


def test_dump_survives_api_errors(game):
    game.execute("function GetNumStationMerch() error('boom') end; GetStationName = nil")
    text = "\n".join(run(game, "dump"))
    assert "GetNumStationMerch(): ERROR" in text
    assert "GetStationName(stationid): ERROR" in text
    assert "Desired items" in text  # the rest of the dump still ran


def test_dump_on_dock_only_in_debug(game):
    game.globals().fire("ENTERED_STATION")
    game.globals().fire_timers()
    assert not any("=== EVO dump" in line for line in all_chat(game))
    run(game, "set", "debug", "yes")
    game.globals().fire("ENTERED_STATION")
    game.globals().fire_timers()
    assert any("=== EVO dump" in line for line in all_chat(game))


def test_events_are_logged_and_saved(game):
    g = game.globals()
    run(game, "events", "on")
    g.fire("SYSTEM_BEST_PRICE", 501, 42, 81501)
    assert not any("event SYSTEM_BEST_PRICE" in line for line in all_chat(game))
    run(game, "events", "all")
    g.fire("SYSTEM_BEST_PRICE", 501, 42, 81501)
    assert any(
        'event SYSTEM_BEST_PRICE(501, 42, 81501) name="Ferric Ore" at Deneb O-3 station 1' in line
        for line in all_chat(game)
    )
    run(game, "events", "off")
    g.fire("TRANSACTION_COMPLETED", game.table_from({"x": 1}))
    assert not any("event TRANSACTION_COMPLETED" in line for line in all_chat(game))
    run(game, "events", "save")
    saved = game.eval("notes[4771]")
    assert "SYSTEM_BEST_PRICE(501, 42, 81501)" in saved
    assert 'TRANSACTION_COMPLETED({"x":1})' in saved


def test_events_trace_a_trade(game):
    g = game.globals()
    run(game, "events", "on")
    g.fire("ENTERED_STATION")
    game.execute("function GetMoney() return 12000 end")
    g.fire("INVENTORY_ADD", 501)
    g.fire("TRANSACTION_COMPLETED", 2)
    text = "\n".join(all_chat(game))
    assert "ENTERED_STATION() station=215809 merch=12" in text
    assert 'INVENTORY_ADD(501) name="Ferric Ore" qty=5 location=777 unitcost=12' in text
    assert "TRANSACTION_COMPLETED(2) credits=12000 change=-345" in text
    g.fire("SECTOR_CHANGED", 815)
    assert any("SECTOR_CHANGED(815) = Deneb O-3" in line for line in all_chat(game))


def test_commands_split_by_domain(game):
    """Decision 0017: /evo core, /evot trade, /evod debug; mining and missions reserved."""
    registered = set(game.globals().commands.keys())
    assert {"evo", "evot", "evom", "evos", "evod", "vtrade"} <= registered
    core = "\n".join(run(game, "help"))
    assert "/evo status [files]" in core and "/evo stock" in core and "/evo ledger" in core
    assert "/evot routes" not in core and "/evod dump" not in core
    trade = "\n".join(run(game, "help", command="evot"))
    assert "/evot routes" in trade and "/evot here" in trade and "/evot best" in trade
    debug = "\n".join(run(game, "help", command="evod"))
    assert "/evod dump" in debug and "/evod ping" in debug and "/evod events" in debug
    for name in ("evom", "evos"):
        assert "none yet" in "\n".join(run(game, command=name))


def test_word_under_the_wrong_command_names_the_right_one(game):
    assert run(game, "routes", "-l", command="evo") == [
        "[EVO] routes is under /evot: /evot routes -l"
    ]
    assert run(game, "dump", command="evot") == ["[EVO] dump is under /evod: /evod dump"]
    assert run(game, "status", command="evod") == ["[EVO] status is under /evo: /evo status"]


def test_old_command_still_works_and_names_the_new_one(game):
    lines = run(game, "status", command="vtrade")
    assert lines[0] == "[EVO] /vtrade status is now /evo status."
    assert lines[1] == "[EVO] EVO 0.6.0"
    lines = run(game, "events", "off", command="vtrade")
    assert lines[0] == "[EVO] /vtrade events is now /evod events."
    assert "Event display off" in lines[1]
    assert run(game, "frobnicate", command="vtrade")[0].startswith("[EVO] /vtrade is now /evo.")


def test_old_settings_are_copied_once(monkeypatch):
    monkeypatch.chdir(PLUGIN)
    lua = load_plugin(
        free_port(),
        'ini["VendettaTrade.capture_enabled"] = "NO"; '
        'ini["VendettaTrade.max_price_age_days"] = "3"; '
        'ini["EVO.capture_enabled"] = nil',
    )
    assert lua.eval("EVO.settings.max_price_age_days") == "3"
    assert lua.eval("EVO.settings.capture_enabled") == "NO"
    assert lua.eval('ini["EVO.max_price_age_days"]') == "3"
    assert lua.eval('ini["EVO.copied_old_settings"]') == "YES"
    # A later change under the old name (an old copy of the plugin) is not copied again.
    lua.execute('ini["VendettaTrade.max_price_age_days"] = "9"')
    lua.execute("EVO.LoadSettings()")
    assert lua.eval("EVO.settings.max_price_age_days") == "3"


def test_new_settings_win_over_old_ones(monkeypatch):
    monkeypatch.chdir(PLUGIN)
    lua = load_plugin(
        free_port(),
        'ini["EVO.capture_enabled"] = "NO"; '
        'ini["VendettaTrade.allow_serco"] = "YES"; ini["EVO.allow_serco"] = "NO"',
    )
    assert lua.eval("EVO.settings.allow_serco") == "NO"


def test_set_validates_backend_settings(game):
    assert "[EVO] backend_port = 47701" in run(game, "set", "backend_port", "47701")
    assert any("Invalid value" in line for line in run(game, "set", "backend_port", "70000"))
    assert any("Invalid value" in line for line in run(game, "set", "backend_host", "bad host;"))


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def pump_until_done(lua, timeout=5.0):
    deadline = time.time() + timeout
    while time.time() < deadline and lua.eval("EVO.ping_running"):
        busy = [s.pump() for s in FakeTCPSocket.instances]
        if not any(busy):
            lua.globals().fire_timers()  # nothing left to do: let the timeout fire
            time.sleep(0.01)


def test_ping_reaches_listener_and_gets_ack(game):
    port = free_port()
    ready = threading.Event()
    threading.Thread(target=listen.serve, args=("127.0.0.1", port, ready), daemon=True).start()
    assert ready.wait(5)
    run(game, "set", "backend_port", str(port))
    run(game, "ping")
    pump_until_done(game)
    text = "\n".join(all_chat(game))
    assert f"Connected to 127.0.0.1:{port}" in text
    assert 'listener replied: {"ack": "ping-' in text
    assert "Socket closed with: Disconnect" in text


def test_ping_reports_refused_connection(game):
    port = free_port()  # nothing listens here
    run(game, "set", "backend_port", str(port))
    run(game, "ping")
    pump_until_done(game)
    text = "\n".join(all_chat(game))
    assert "Ping FAILED at connect" in text


def test_listener_reply():
    assert json.loads(listen.make_reply('{"id": "a-1", "v": 1}')) == {"ack": "a-1"}
    assert "nack" in json.loads(listen.make_reply("not json"))


# Phase 1: capture, outbox and the back-end client ---------------------------

try:
    sys.path.insert(0, str(REPO / "backend" / "src"))
    from evo.models.messages import parse_message
except ImportError:  # the back end's dependencies are not installed
    parse_message = None


class FakeIngest:
    """A back end that records every line and replies like ingest.

    mode: "ack" (default), "nack", "silent" (no replies).
    """

    def __init__(self, mode: str = "ack") -> None:
        self.mode = mode
        self.answers: dict[str, list[str]] = {}
        self.lines: list[dict] = []
        self.connections = 0
        self.srv = socket.socket()
        self.srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.srv.bind(("127.0.0.1", 0))
        self.srv.listen()
        self.port = self.srv.getsockname()[1]
        self.conns: list[socket.socket] = []
        threading.Thread(target=self._accept, daemon=True).start()

    def _accept(self) -> None:
        while True:
            try:
                conn, _ = self.srv.accept()
            except OSError:
                return
            self.connections += 1
            self.conns.append(conn)
            threading.Thread(target=self._handle, args=(conn,), daemon=True).start()

    def _handle(self, conn: socket.socket) -> None:
        buf = b""
        with conn:
            while True:
                try:
                    data = conn.recv(65536)
                except OSError:
                    return
                if not data:
                    return
                buf += data
                while b"\n" in buf:
                    raw, buf = buf.split(b"\n", 1)
                    msg = json.loads(raw)
                    self.lines.append(msg)
                    if msg.get("type") == "query" and self.mode != "silent":
                        lines = self.answers.get(msg["payload"]["name"], ["ok"])
                        if self.mode == "nack":
                            reply = {"nack": msg["id"], "error": "unsupported protocol version: 2"}
                        else:
                            reply = {"reply": msg["id"], "lines": lines}
                    elif self.mode == "ack":
                        reply = {"ack": msg["id"]}
                    elif self.mode == "nack":
                        reply = {"nack": msg["id"], "error": "payload.x: bad"}
                    else:
                        continue
                    conn.sendall(json.dumps(reply).encode() + b"\n")

    def drop_connections(self) -> None:
        for c in self.conns:
            with contextlib.suppress(OSError):
                c.shutdown(socket.SHUT_RDWR)
        self.conns = []

    def close(self) -> None:
        self.drop_connections()
        self.srv.close()

    def types(self) -> list[str]:
        return [m["type"] for m in self.lines]


def pump(lua, until, timeout=5.0, timers=False):
    """Run socket handlers (and, if asked, timers) until until() is true."""
    deadline = time.time() + timeout
    while time.time() < deadline:
        if until():
            return True
        busy = [s.pump() for s in FakeTCPSocket.instances]
        if timers or not any(busy):
            lua.globals().fire_timers()
        time.sleep(0.005)
    return until()


def outbox_count(lua) -> int:
    return lua.eval("EVO.outbox.Count()")


@pytest.fixture
def ingest():
    srv = FakeIngest()
    yield srv
    srv.close()


@pytest.fixture
def live(monkeypatch, ingest):
    """The plugin in game, capture on, connected to FakeIngest."""
    monkeypatch.chdir(PLUGIN)
    lua = load_plugin(ingest.port)
    assert pump(lua, lambda: lua.eval("EVO.net.client.state") == "connected")
    assert pump(lua, lambda: ingest.types() == ["hello"])
    return lua


def test_hello_on_connect_lists_systems(live, ingest):
    hello = ingest.lines[0]
    assert hello["payload"]["plugin_version"] == "0.6.0"
    assert hello["payload"]["systems"] == [
        {"system_id": 4, "name": "Deneb"},
        {"system_id": 5, "name": "Eo"},
    ]
    assert hello["char"] == "Tester" and hello["v"] == 1


def test_docking_sends_docked_and_snapshot(live, ingest):
    live.globals().fire("ENTERED_STATION")
    assert pump(live, lambda: len(ingest.lines) == 3 and outbox_count(live) == 0)
    docked, snap = ingest.lines[1], ingest.lines[2]
    assert docked["type"] == "docked"
    assert docked["payload"] == {
        "station_id": 215809,
        "station_name": "Deneb Meditation",
        "sector_id": 843,
        "system_id": 4,
        "faction": 1,
        "station_type": 2,
        "credits": 12345,
        "ship": "Centaur",
        "cargo_max": 60,
        "cargo_used": 10,
    }
    assert snap["type"] == "station_snapshot"
    p = snap["payload"]
    assert p["station_id"] == 215809 and p["reason"] == "dock"
    assert len(p["merch"]) == 12
    assert p["merch"][0] == {
        "item_type_id": 101,
        "name": "Item 1",
        "buy_price": 10,
        "volume": 1,
        "mass": 0.5,
        "sortgroup": "ore",
    }
    assert p["sellable"] == [
        {
            "inventory_id": 501,
            "item_type_id": 9001,
            "name": "Ferric Ore",
            "sell_price": 30,
            "quantity": 5,
            "location": 777,
            "unit_cost": 12,
        }
    ]
    assert p["desired"] == ["Water", "Food"]
    # IDs are <session>-<sequence> and unique.
    ids = [m["id"] for m in ingest.lines]
    assert len(set(ids)) == 3
    assert ids[2].rsplit("-", 1)[1] == str(int(ids[1].rsplit("-", 1)[1]) + 1)


def test_only_commodities_are_captured(live, ingest):
    live.execute('merch[3].type = "ship"; sellable[501].type = "lightweapon"')
    live.globals().fire("ENTERED_STATION")
    assert pump(live, lambda: len(ingest.lines) == 3)
    p = ingest.lines[2]["payload"]
    assert len(p["merch"]) == 11 and "Item 3" not in [m["name"] for m in p["merch"]]
    assert p["sellable"] == {} or p["sellable"] == []


def test_price_update_and_sector_change(live, ingest):
    g = live.globals()
    g.fire("STATION_UPDATE_PRICE")
    g.fire("SECTOR_CHANGED", 815)
    g.fire("SECTOR_CHANGED", 815)  # no change: nothing sent
    assert pump(live, lambda: len(ingest.lines) == 3 and outbox_count(live) == 0)
    assert ingest.lines[1]["payload"]["reason"] == "price_update"
    sc = ingest.lines[2]
    assert sc["type"] == "sector_changed"
    assert sc["payload"] == {"from_sector_id": 843, "to_sector_id": 815, "system_id": 4}


@pytest.mark.skipif(parse_message is None, reason="back-end packages not installed")
def test_messages_pass_ingest_validation(live, ingest):
    g = live.globals()
    g.fire("ENTERED_STATION")
    g.fire("SECTOR_CHANGED", 815)
    live.execute("sellable = {}")  # an empty list is encoded as {}
    g.fire("STATION_UPDATE_PRICE")
    assert pump(live, lambda: len(ingest.lines) == 5)
    for m in ingest.lines:
        parse_message(m)


def test_capture_off_sends_nothing(live, ingest):
    run(live, "set", "capture_enabled", "no")
    live.globals().fire("ENTERED_STATION")
    pump(live, lambda: False, timeout=0.2)
    assert ingest.types() == ["hello"]
    assert outbox_count(live) == 0
    assert live.eval("EVO.net.client.state") == "off"


def test_nack_removes_the_message(monkeypatch):
    monkeypatch.chdir(PLUGIN)
    srv = FakeIngest("nack")
    try:
        lua = load_plugin(srv.port)
        lua.globals().fire("ENTERED_STATION")
        assert pump(lua, lambda: len(srv.lines) == 3 and outbox_count(lua) == 0)
        text = "\n".join(run(lua, "status"))
        assert "refused: 3" in text
        assert "payload.x: bad" in text
    finally:
        srv.close()


def test_outbox_waits_while_back_end_is_down(monkeypatch):
    monkeypatch.chdir(PLUGIN)
    port = free_port()
    lua = load_plugin(port)
    g = lua.globals()
    g.fire("ENTERED_STATION")
    g.fire("SECTOR_CHANGED", 815)
    assert pump(lua, lambda: lua.eval("EVO.net.client.state") == "waiting")
    assert outbox_count(lua) == 3
    warnings = [line for line in all_chat(lua) if "Back end not reachable" in line]
    assert len(warnings) == 1 and "3 waiting" in warnings[0]
    # More failed retries do not add chat lines.
    for _ in range(3):
        g.fire_timers()
        pump(lua, lambda: lua.eval("EVO.net.client.state") == "waiting")
    assert len([line for line in all_chat(lua) if "Back end not reachable" in line]) == 1

    # The back end comes up on that port: everything is sent, in order.
    srv = FakeIngest.__new__(FakeIngest)
    srv.mode, srv.lines, srv.connections, srv.conns = "ack", [], 0, []
    srv.srv = socket.socket()
    srv.srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.srv.bind(("127.0.0.1", port))
    srv.srv.listen()
    srv.port = port
    threading.Thread(target=srv._accept, daemon=True).start()
    try:
        assert pump(lua, lambda: outbox_count(lua) == 0, timers=True)
        assert srv.types() == ["hello", "docked", "station_snapshot", "sector_changed"]
        assert any("Back end connected" in line and "sending 3" in line for line in all_chat(lua))
    finally:
        srv.close()


def test_unacked_messages_are_resent_after_reconnect(monkeypatch):
    monkeypatch.chdir(PLUGIN)
    srv = FakeIngest("silent")
    try:
        lua = load_plugin(srv.port)
        lua.globals().fire("ENTERED_STATION")
        assert pump(lua, lambda: len(srv.lines) == 3)
        assert outbox_count(lua) == 2
        # The back end restarts: the connection drops, and this time it acks.
        srv.mode = "ack"
        srv.drop_connections()
        assert pump(lua, lambda: outbox_count(lua) == 0, timers=True)
        assert srv.connections == 2
        assert srv.types()[3:] == ["hello", "docked", "station_snapshot"]
        assert srv.lines[1]["id"] == srv.lines[4]["id"]
    finally:
        srv.close()


def test_outbox_survives_a_restart(monkeypatch):
    monkeypatch.chdir(PLUGIN)
    port = free_port()
    lua = load_plugin(port)
    lua.globals().fire("ENTERED_STATION")
    lua.globals().fire_timers()  # the delayed save
    saved = lua.eval("notes[4770]")
    assert saved.startswith("VendettaTrade outbox 1\n")
    assert saved.count("\n") == 3

    # A new game session with the same cache file (Windows line endings).
    notes = saved.replace("\n", "\r\n")
    srv = FakeIngest()
    try:
        lua2 = load_plugin(srv.port, f"notes[4770] = {json.dumps(notes)}")
        assert any("2 unsent updates from last time" in line for line in all_chat(lua2))
        assert pump(lua2, lambda: outbox_count(lua2) == 0)
        assert srv.types() == ["hello", "docked", "station_snapshot"]
        lua2.globals().fire_timers()
        assert lua2.eval("notes[4770]") == "VendettaTrade outbox 1\n"
    finally:
        srv.close()


def test_outbox_ignores_other_files_and_caps_its_size(game):
    game.execute('notes[4770] = "something else\\n{\\"id\\":\\"x-1\\"}"')
    assert game.eval("EVO.outbox.Load('Other')") == 0
    ob = game.eval("EVO.outbox")
    for i in range(5001):
        ob.Add(f'{{"char":"T","id":"t-{i}"}}')
    assert outbox_count(game) == 5000
    assert game.eval("EVO.outbox.Entries()[1].id") == "t-1"
    warnings = [line for line in all_chat(game) if "were dropped" in line]
    assert len(warnings) == 1
    assert "dropped because the outbox was full: 1" in "\n".join(run(game, "status"))


def test_connect_and_disconnect_commands(live, ingest):
    assert "Disconnected." in "\n".join(run(live, "disconnect"))
    assert live.eval("EVO.net.client.state") == "off"
    live.globals().fire("ENTERED_STATION")
    live.globals().fire_timers()
    assert outbox_count(live) == 2  # kept, not sent
    run(live, "connect")
    assert pump(live, lambda: outbox_count(live) == 0)
    assert ingest.connections == 2


# Phase 2: inventory, trades and best prices ---------------------------------

# Round 2's trade at Ellias Stand (api-findings pattern 8): buy 3 Consumer
# Electronics at 466, sell 2 at 442, then the last one.
TRADE_STUBS = """
money = 100000
function GetMoney() return money end
qty = { [501] = 5 }
function GetInventoryItemQuantity(id) return qty[id] end
names = { [501] = "Ferric Ore", [188] = "Consumer Electronics", [108] = "Centaur" }
function GetInventoryItemName(id) return names[id] end
costs = { [501] = 12 }
function GetInventoryItemUnitCost(id) return costs[id] end
item_types = { [501] = 9001, [188] = 2700000003, [108] = 7000 }
function GetInventoryItemType(id) return item_types[id] end
"""

# As seen in game (0.4.0): the iterator gives (itemid, number), and
# GetInventoryItemType gives the item type ID.
INVENTORY_STUB = """
function PlayerInventoryPairs()
  return pairs({ [501] = 1, [108] = 1 })
end
item_types = { [501] = 9001, [108] = 7000 }
function GetInventoryItemType(id) return item_types[id] end
"""


def payloads(srv, type_):
    return [m["payload"] for m in srv.lines if m["type"] == type_]


def test_trades_become_transactions(live, ingest):
    live.execute(TRADE_STUBS)
    g = live.globals()
    g.fire("ENTERED_STATION")  # credits baseline: 100000
    # Docking without trading: TRANSACTION_COMPLETED but no credit change.
    g.fire("TRANSACTION_COMPLETED", 1)
    # Buy 3: a new stack.
    live.execute("qty[188] = 3; costs[188] = 466; money = money - 1398")
    live.execute(
        'sellable[188] = { name = "Consumer Electronics", price = 442, itemtype = 2700000003, unitcost = 466 }'
    )
    g.fire("INVENTORY_ADD", 188)
    g.fire("TRANSACTION_COMPLETED", 2)
    # Sell 2: the stack shrinks.
    live.execute("qty[188] = 1; money = money + 884")
    g.fire("INVENTORY_UPDATE", 188)
    g.fire("INVENTORY_UPDATE", 108)  # the ship: no quantity change, ignored
    g.fire("TRANSACTION_COMPLETED", 3)
    # Sell the last one: the stack is removed.
    live.execute("qty[188] = nil; names[188] = nil; money = money + 442")
    g.fire("INVENTORY_REMOVE", 188)
    g.fire("TRANSACTION_COMPLETED", 4)
    # Credits change with no item (a mission reward, say).
    live.execute("money = money + 1000")
    g.fire("TRANSACTION_COMPLETED", 5)
    assert pump(live, lambda: len(payloads(ingest, "transaction")) == 4)
    base = {
        "station_id": 215809,
        "inventory_id": 188,
        "item_type_id": 2700000003,
        "item_name": "Consumer Electronics",
    }
    t = payloads(ingest, "transaction")
    assert t[0] == base | {
        "kind": "buy",
        "quantity": 3,
        "unit_price": 466,
        "credits_change": -1398,
        "credits_after": 98602,
    }
    assert t[1] == base | {
        "kind": "sell",
        "quantity": 2,
        "unit_price": 442,
        "unit_cost": 466,
        "credits_change": 884,
        "credits_after": 99486,
    }
    assert t[2] == base | {
        "kind": "sell",
        "quantity": 1,
        "unit_price": 442,
        "unit_cost": 466,
        "credits_change": 442,
        "credits_after": 99928,
    }
    assert t[3] == {
        "kind": "other",
        "station_id": 215809,
        "credits_change": 1000,
        "credits_after": 100928,
    }


def test_best_price_sent_only_on_change(live, ingest):
    g = live.globals()
    g.fire("ENTERED_STATION")  # learns that inventory item 501 is item type 9001
    g.fire("SYSTEM_BEST_PRICE", 501, 42, 81501)
    g.fire("SYSTEM_BEST_PRICE", 501, 42, 81501)  # the next burst, same price
    g.fire("SYSTEM_BEST_PRICE", 501, 45, 81501)
    g.fire("SYSTEM_BEST_PRICE", 501, "bad", None)  # ignored
    assert pump(live, lambda: len(payloads(ingest, "best_price")) == 2)
    pump(live, lambda: False, timeout=0.1)
    first, second = payloads(ingest, "best_price")
    assert first == {
        "price": 42,
        "quantity": 5,
        "station_id": 208641,  # Deneb O-3 station 1 = Ellias Stand
        "location_id": 81501,
        "inventory_id": 501,
        "item_type_id": 9001,
        "item_name": "Ferric Ore",
        "system_id": 4,
    }
    assert second["price"] == 45
    assert len(payloads(ingest, "best_price")) == 2


def test_inventory_snapshot_on_dock_and_sync(live, ingest):
    live.execute(TRADE_STUBS + INVENTORY_STUB)
    live.execute(
        "function GetInventoryItemLocation(id) if id == 501 then return 215809 end return 0 end"
    )
    g = live.globals()
    g.fire("ENTERED_STATION")
    text = "\n".join(run(live, "sync"))
    assert "Inventory queued for the back end: 2 items." in text
    assert pump(live, lambda: len(payloads(ingest, "inventory_snapshot")) == 2)
    dock, sync = payloads(ingest, "inventory_snapshot")
    assert dock["reason"] == "dock" and sync["reason"] == "sync"
    items = sorted(sync["items"], key=lambda i: i["inventory_id"])
    assert items == [
        {"inventory_id": 108, "item_type_id": 7000, "name": "Centaur", "location": 0},
        {
            "inventory_id": 501,
            "item_type_id": 9001,
            "name": "Ferric Ore",
            "quantity": 5,
            "location": 215809,
            "unit_cost": 12,
        },
    ]


def test_sync_without_inventory_api(live, ingest):
    assert "The game gave no inventory list" in "\n".join(run(live, "sync"))
    run(live, "set", "capture_enabled", "no")
    assert "Capture is off" in "\n".join(run(live, "sync"))


def test_dump_checks_the_inventory_api(game):
    game.execute(INVENTORY_STUB)
    text = "\n".join(run(game, "dump"))
    assert "--- Inventory (PlayerInventoryPairs) ---" in text
    assert "second value of item 1: 1" in text
    assert "itemid=501 GetInventoryItemType=9001" in text
    # Five Ferric Ore, best price 42: 8.4 each if 42 is for the stack.
    assert "bestprice=42 at 81501 (8.4 per unit if it is for the stack)" in text
    assert "(MATCHES sellable itemtype)" in text
    assert "inventory items: 2" in text


@pytest.mark.skipif(parse_message is None, reason="back-end packages not installed")
def test_phase2_messages_pass_ingest_validation(live, ingest):
    live.execute(TRADE_STUBS + INVENTORY_STUB)
    g = live.globals()
    g.fire("ENTERED_STATION")
    live.execute("qty[501] = 2; money = money + 90")
    g.fire("INVENTORY_UPDATE", 501)
    g.fire("TRANSACTION_COMPLETED", 1)
    g.fire("SYSTEM_BEST_PRICE", 501, 42, 81501)
    assert pump(live, lambda: len(ingest.lines) == 6)
    assert ingest.types()[1:] == [
        "docked",
        "station_snapshot",
        "inventory_snapshot",
        "transaction",
        "best_price",
    ]
    for m in ingest.lines:
        parse_message(m)


# Phase 3: query commands (protocol v2) -------------------------------------


def test_json_decoder(game):
    decode = game.eval("EVO.json.decode")
    v = decode('{"reply":"q-1","lines":["a \\"b\\" \\u00e9","+2,592"],"n":-1.5e2,"ok":true}')
    assert v["reply"] == "q-1" and v["lines"][1] == 'a "b" \u00e9' and v["lines"][2] == "+2,592"
    assert v["n"] == -150 and v["ok"] is True
    value, err = decode("{bad")
    assert value is None and "json" in err


def test_query_without_connection(game):
    text = "\n".join(run(game, "routes"))
    assert "back end not connected; try /evo connect" in text


def test_query_sends_context_and_prints_reply(live, ingest):
    live.execute(TRADE_STUBS + INVENTORY_STUB)
    live.execute(
        "function GetInventoryItemLocation(id) if id == 501 then return 215809 end return 0 end"
    )
    ingest.answers["routes"] = ["Routes in this system (trade goods), hold 60 cu:", "[1] x"]
    run(live, "routes", "-j", "3", "-t", "or")
    assert pump(live, lambda: "[1] x" in all_chat(live))
    q = ingest.lines[-1]
    assert q["v"] == 2 and q["type"] == "query" and q["id"].startswith("q-")
    assert q["payload"]["name"] == "routes"
    assert q["payload"]["args"] == ["-j", "3", "-t", "or"]
    ctx = q["payload"]["context"]
    assert ctx["docked"] is True and ctx["station_id"] == 215809 and ctx["sector_id"] == 843
    assert ctx["credits"] == live.eval("money") and ctx["cargo_max"] == 60
    assert ctx["max_price_age_days"] == 7 and ctx["allow_grayspace"] is False
    # Goods in the ship and stored at this station.
    assert sorted(h["location"] for h in ctx["held"]) == [0, 215809]
    # Not kept in the outbox, and the next outbox message still goes out.
    assert outbox_count(live) == 0


def test_long_answers_are_paged(live, ingest):
    ingest.answers["stock"] = [f"line {i}" for i in range(1, 24)]
    before = len(all_chat(live))
    run(live, "stock")
    assert pump(live, lambda: any("more: /evo more" in x for x in all_chat(live)))
    shown = all_chat(live)[before:]
    assert shown[:9] == [f"line {i}" for i in range(1, 10)]
    assert shown[9] == "... 14 more: /evo more"
    assert run(live, "more") == [f"line {i}" for i in range(10, 19)] + ["... 5 more: /evo more"]
    assert run(live, "more") == [f"line {i}" for i in range(19, 24)]
    assert "Nothing more to show." in "\n".join(run(live, "more"))


def test_query_refused_by_an_old_back_end(monkeypatch):
    srv = FakeIngest(mode="nack")
    try:
        monkeypatch.chdir(PLUGIN)
        lua = load_plugin(srv.port)
        assert pump(lua, lambda: lua.eval("EVO.net.client.state") == "connected")
        run(lua, "ledger")
        assert pump(lua, lambda: any("refused the query" in x for x in all_chat(lua)))
        assert lua.eval("EVO.net.client.state") == "connected"
    finally:
        srv.close()


def test_query_timeout(monkeypatch):
    srv = FakeIngest(mode="silent")
    try:
        monkeypatch.chdir(PLUGIN)
        lua = load_plugin(srv.port)
        assert pump(lua, lambda: lua.eval("EVO.net.client.state") == "connected")
        run(lua, "here")
        assert pump(lua, lambda: srv.types()[-1:] == ["query"])
        lua.globals().fire_timers()
        assert any("No answer from the back end" in x for x in all_chat(lua))
    finally:
        srv.close()


def test_query_settings(game):
    assert "max_price_age_days = 30" in "\n".join(run(game, "set", "max_price_age_days", "30"))
    assert "Invalid value" in "\n".join(run(game, "set", "max_price_age_days", "-1"))
    assert "allow_serco = YES" in "\n".join(run(game, "set", "allow_serco", "yes"))


@pytest.mark.skipif(parse_message is None, reason="back-end packages not installed")
def test_query_passes_ingest_validation(live, ingest):
    live.execute(TRADE_STUBS + INVENTORY_STUB)
    run(live, "best", "silk", "-l")
    assert pump(live, lambda: ingest.types()[-1:] == ["query"])
    msg = parse_message(ingest.lines[-1])
    assert msg.payload.name == "best" and msg.payload.args == ["best", "silk", "-l"][1:]
