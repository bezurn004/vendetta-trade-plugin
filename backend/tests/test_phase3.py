"""Phase 3 API additions: /items, /state, WS /live and serving the web UI."""

from __future__ import annotations

import asyncio
import json

import httpx
import psycopg
import pytest
from conftest import SEED_DIR, TEST_DB, needs_db
from starlette.testclient import TestClient
from starlette.websockets import WebSocketDisconnect
from test_api import OLD, api, get, loaded  # noqa: F401 - fixtures

from evo import config
from evo.api.app import create_app
from evo.api.live import LiveHub, conninfo, local_origin
from evo.ingest.server import LIVE_CHANNEL, IngestServer

pytestmark = needs_db


async def test_items(api):  # noqa: F811
    items = await get(api, "/items", priced="true", **OLD)
    by_name = {i["item_name"]: i for i in items}
    assert by_name["NanoFeed"]["priced_at"] == 2
    assert all(i["priced_at"] > 0 for i in items)
    assert [i["item_name"].lower() for i in items] == sorted(i["item_name"].lower() for i in items)
    # Without priced, items with no fresh price are listed too, with 0.
    everything = await get(api, "/items", max_age_days=0.001)
    assert len(everything) == len(items) and {i["priced_at"] for i in everything} == {0}
    assert await get(api, "/items", priced="true", max_age_days=0.001) == []


async def test_stations_have_system_names(api):  # noqa: F811
    stations = await get(api, "/stations", confirmed="true")
    assert {s["system_name"] for s in stations} == {"Deneb"}


async def test_producer_map_keeps_class_key(api):  # noqa: F811
    rows = await get(api, "/producer-map", **OLD)
    assert "class" in rows[0] and "class_" not in rows[0]


async def test_state_after_samples(api):  # noqa: F811
    s = await get(api, "/state")
    assert s["char"] == "Sample"
    assert s["docked"] is True  # docked at Ellias Stand after the last jump
    assert s["station"]["name"] == "Ellias Stand"
    assert s["sector"] == "Deneb O-3"
    # The sale after docking is newer than the docking's credit count.
    assert s["credits"] == 152252
    assert s["ship"] == "Centaur" and s["cargo_max"] == 60
    names = {c["item_name"] for c in s["cargo"]}
    assert "NanoFeed" in names and "Centaur" not in names


async def test_state_in_space(loaded):  # noqa: F811
    server = IngestServer(loaded, SEED_DIR)
    line = (
        '{"v":1,"id":"jump-1","type":"sector_changed","ts":1797220900,"char":"Sample",'
        '"payload":{"from_sector_id":815,"to_sector_id":843,"system_id":4}}'
    )
    assert "ack" in await server.handle_line(line.encode())
    app = create_app(loaded)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        s = await get(client, "/state")
    assert s["docked"] is False
    assert s["sector"] == "Deneb K-5"
    assert s["station"]["name"] == "Ellias Stand"  # still the last docking


async def test_state_with_no_data(engine):
    app = create_app(engine)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        s = await get(client, "/state")
    assert s["char"] is None and s["docked"] is False and s["cargo"] == []


async def test_ingest_notifies_live_listeners(engine):
    async with await psycopg.AsyncConnection.connect(conninfo(TEST_DB), autocommit=True) as conn:
        await conn.execute(f"LISTEN {LIVE_CHANNEL}")
        server = IngestServer(engine, SEED_DIR)
        line = (
            '{"v":1,"id":"d-1","type":"docked","ts":1797220060,"char":"T","payload":'
            '{"station_id":215809,"station_name":"Deneb Meditation","sector_id":843,'
            '"system_id":4}}'
        )
        assert "ack" in await server.handle_line(line.encode())
        payloads = []
        async for note in conn.notifies(timeout=5):
            payloads.append(note.payload)
            break
        assert payloads, "no notification"
        assert json.loads(payloads[0]) == {
            "type": "docked",
            "char": "T",
            "id": "d-1",
            "ts": 1797220060,
        }


def test_live_websocket_passes_notifications_on(engine):
    app = create_app(engine)
    with TestClient(app) as client, client.websocket_connect("/live") as ws:
        assert json.loads(ws.receive_text()) == {"type": "hello"}
        assert json.loads(ws.receive_text()) == {"type": "listening"}
        with psycopg.connect(conninfo(TEST_DB), autocommit=True) as conn:
            conn.execute("SELECT pg_notify(%s, %s)", (LIVE_CHANNEL, '{"type":"transaction"}'))
        assert json.loads(ws.receive_text()) == {"type": "transaction"}
        # A second browser joins after the listener started: told at once.
        with client.websocket_connect("/live") as ws2:
            assert json.loads(ws2.receive_text()) == {"type": "hello"}
            assert json.loads(ws2.receive_text()) == {"type": "listening"}


async def test_live_hub_drops_events_for_stuck_clients():
    hub = LiveHub("postgresql+psycopg://x@127.0.0.1/none")
    q: asyncio.Queue[str] = asyncio.Queue(1)
    hub.clients.add(q)
    hub.publish("a")
    hub.publish("b")  # full: dropped, no error
    assert q.get_nowait() == "a"


@pytest.mark.parametrize("built", [True, False])
async def test_web_ui_is_served_at_root(engine, tmp_path, monkeypatch, built):
    if built:
        (tmp_path / "assets").mkdir()
        (tmp_path / "index.html").write_text("<div id=root></div>")
        (tmp_path / "assets" / "app.js").write_text("console.log(1)")
    monkeypatch.setattr(config, "web_dir", lambda: tmp_path)
    app = create_app(engine)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        home = await client.get("/")
        assert home.status_code == 200
        if built:
            assert home.text == "<div id=root></div>"
            assert (await client.get("/assets/app.js")).text == "console.log(1)"
        else:
            assert "/docs" in home.text
        # The API's own paths still answer JSON.
        assert (await client.get("/health")).json()["status"] == "ok"


def test_live_refuses_other_web_sites(engine):
    assert local_origin(None) and local_origin("http://127.0.0.1:8000")
    assert local_origin("http://localhost:5173") and local_origin("http://[::1]:8000")
    assert not local_origin("https://example.com")
    app = create_app(engine)
    with TestClient(app) as client:
        foreign = {"origin": "https://example.com"}
        with pytest.raises(WebSocketDisconnect), client.websocket_connect("/live", headers=foreign):
            pass
        with client.websocket_connect("/live", headers={"origin": "http://127.0.0.1:8000"}) as ws:
            assert json.loads(ws.receive_text()) == {"type": "hello"}


async def test_state_tells_gear_from_trade_goods(loaded):  # noqa: F811
    """The ship, weapons and equipment are cargo the game lists, but not trade goods."""
    server = IngestServer(loaded, SEED_DIR)
    scanner = 859300209  # sold at a station, so it gets a commodity row with no class
    lines = [
        '{"v":1,"id":"g-1","type":"station_snapshot","ts":1797220900,"char":"Sample",'
        '"payload":{"station_id":208641,"merch":[],"sellable":[{"inventory_id":300,'
        f'"item_type_id":{scanner},"name":"Mineral Scanner","sell_price":124}}]}}}}',
        '{"v":1,"id":"g-2","type":"inventory_snapshot","ts":1797220901,"char":"Sample",'
        '"payload":{"reason":"dock","items":['
        '{"inventory_id":108,"name":"Centaur","quantity":1,"location":0},'
        f'{{"inventory_id":300,"item_type_id":{scanner},"name":"Mineral Scanner",'
        '"quantity":1,"location":0},'
        '{"inventory_id":159,"item_type_id":1119407124,"name":"NanoFeed","quantity":10,'
        '"location":0,"unit_cost":110}]}}',
    ]
    for line in lines:
        assert "ack" in await server.handle_line(line.encode())
    app = create_app(loaded)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        s = await get(client, "/state")
    goods = {c["item_name"]: c["trade_good"] for c in s["cargo"]}
    assert goods == {"Centaur": False, "Mineral Scanner": False, "NanoFeed": True}
    assert s["station_space"] == "Itani"
