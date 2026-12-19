"""Phase 2: ingest of the new message types, and the API over the result.

Uses the database from conftest.py. Both sample files are replayed through
ingest, then the API is called in process (httpx, no network).
"""

from __future__ import annotations

import sys

import httpx
import pytest
from conftest import REPO, SEED_DIR, needs_db
from sqlalchemy import func, select

from evo.api.app import create_app
from evo.db.schema import (
    best_price_observations,
    inventory_items,
    inventory_snapshots,
    transactions,
)
from evo.ingest.server import IngestServer

pytestmark = needs_db

sys.path.insert(0, str(REPO / "tools"))
import fake_client  # noqa: E402

SAMPLES = [
    str(REPO / "samples" / "deneb-session.ndjson"),
    str(REPO / "samples" / "deneb-trading.ndjson"),
]
# The samples are from December 2026; keep them "fresh" whenever tests run.
OLD = {"max_age_days": 100000}


@pytest.fixture
async def loaded(engine):
    server = IngestServer(engine, SEED_DIR)
    for line in fake_client.read_lines(SAMPLES):
        reply = await server.handle_line(line.encode())
        assert "ack" in reply, reply
    return engine


@pytest.fixture
async def api(loaded):
    app = create_app(loaded)
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        yield client


async def get(api, path, **params):
    r = await api.get(path, params=params)
    assert r.status_code == 200, r.text
    return r.json()


async def test_phase2_messages_are_stored(loaded):
    async with loaded.connect() as conn:
        snaps = (await conn.execute(select(inventory_snapshots))).all()
        assert [(s.char, s.reason) for s in snaps] == [("Sample", "dock")]
        items = {r.inventory_id: r for r in (await conn.execute(select(inventory_items))).all()}
        assert items[108].item_kind == "ship" and items[108].item_type_id is None
        assert items[159].location_station_id is None  # in the ship
        # Optics came without an item type: found by name.
        assert items[170].item_type_id == 2700000001
        assert items[170].location_station_id == 215809
        trades = (await conn.execute(select(transactions).order_by(transactions.c.ts))).all()
        assert [(t.kind, t.quantity, t.unit_price, t.credits_change) for t in trades] == [
            ("buy", 3, 466, -1398),
            ("sell", 10, 131, 1310),
        ]
        best = (
            await conn.execute(
                select(best_price_observations).order_by(best_price_observations.c.price)
            )
        ).all()
        assert [(b.station_id, b.item_type_id, b.price) for b in best] == [
            (215809, 2700000002, 340),
            # Named only; the type came from Ellias Stand's merch list.
            (243969, 2700000003, 520),
        ]


async def test_best_price_is_stored_per_unit(loaded):
    async with loaded.connect() as conn:
        rows = (
            await conn.execute(
                select(best_price_observations).order_by(best_price_observations.c.price)
            )
        ).all()
    # 680 for a stack of 2; 1560 for a stack of 3.
    assert [(r.price, r.quantity, r.total_price) for r in rows] == [(340, 2, 680), (520, 3, 1560)]


async def test_best_price_without_quantity_is_not_used(api, loaded):
    # Plugin 0.4.0 sent no quantity, so its price may be a stack total.
    server = IngestServer(loaded, SEED_DIR)
    line = (
        '{"v":1,"id":"old-1","type":"best_price","ts":1797220600,"char":"Sample",'
        '"payload":{"price":19557,"station_id":208641,"item_type_id":2700000003}}'
    )
    assert "ack" in await server.handle_line(line.encode())
    prices = await get(api, "/prices/latest", item="Consumer Electronics", **OLD)
    assert 19557 not in [p["sell_price"] for p in prices]
    hist = await get(api, "/prices/history", item="Consumer Electronics", **OLD)
    assert 19557 not in [h["sell_price"] for h in hist]


async def test_best_price_with_unknown_item_is_kept(engine):
    server = IngestServer(engine, SEED_DIR)
    line = (
        '{"v":1,"id":"b-1","type":"best_price","ts":1797220000,"char":"T",'
        '"payload":{"price":5,"station_id":215809,"item_name":"Not A Real Item"}}'
    )
    assert "ack" in await server.handle_line(line.encode())
    async with engine.connect() as conn:
        row = (await conn.execute(select(best_price_observations))).one()
        assert row.item_type_id is None and row.system_id == 4
        assert (
            await conn.execute(select(func.count()).select_from(best_price_observations))
        ).scalar() == 1


async def test_health(api):
    body = await get(api, "/health")
    assert body["status"] == "ok" and body["schema_revision"] == "0004"
    assert body["raw_events"] == 12


async def test_stations(api):
    body = await get(api, "/stations", confirmed="true")
    assert [s["name"] for s in body] == ["Ellias Stand", "Deneb Meditation"]
    assert body[1]["location"] == "Deneb K-5" and body[1]["space"] == "Itani"
    assert len(await get(api, "/stations")) == 111
    detail = await get(api, "/stations/215809")
    market = {m["item_name"]: m for m in detail["market"]}
    assert market["NanoFeed"]["buy_price"] == 125
    # The best-price message is newer than the dock, so it wins.
    assert market["Precious Metals"]["sell_price"] == 340
    assert market["Precious Metals"]["sell_source"] == "best_price"
    assert (await api.get("/stations/1")).status_code == 404


async def test_prices_latest_and_history(api):
    nano = await get(api, "/prices/latest", item="nanofeed", **OLD)
    assert {(p["station"]["name"], p["buy_price"], p["sell_price"]) for p in nano} == {
        ("Deneb Meditation", 125, 118),
        ("Ellias Stand", None, 131),
    }
    assert await get(api, "/prices/latest", item="NanoFeed", max_age_days=0.001) == []
    assert (await api.get("/prices/latest", params={"item": "Unobtainium"})).status_code == 404
    hist = await get(api, "/prices/history", item="2700000002", **OLD)
    assert [(h["sell_price"], h["source"]) for h in hist] == [(322, "dock"), (340, "best_price")]


async def test_routes_from_captured_data(api):
    body = await get(api, "/routes", **OLD)
    # Cargo space defaults to the ship at the last dock: 60 cu.
    assert body["params"]["cargo_cu"] == 60
    got = [
        (r["item_name"], r["buy_at"]["name"], r["sell_at"]["name"], r["profit_per_hold"])
        for r in body["routes"]
    ]
    # By hand: Consumer Electronics 466 at Ellias Stand, 520 at Aeron's
    # Patience: 60 x 54 = 3,240. NanoFeed 125 at Deneb Meditation, 131 at
    # Ellias Stand: 60 x 6 = 360.
    assert got == [
        ("Consumer Electronics", "Ellias Stand", "Aeron's Patience", 3240),
        ("NanoFeed", "Deneb Meditation", "Ellias Stand", 360),
    ]
    # Deneb Meditation (K-5) to Ellias Stand (O-3): recorded K-5 -> O-3.
    assert body["routes"][1]["jumps"] == 1
    limited = await get(api, "/routes", cargo_cu=10, credits=1000, **OLD)
    assert [(r["item_name"], r["units"]) for r in limited["routes"]] == [
        ("Consumer Electronics", 2),
        ("NanoFeed", 8),
    ]
    assert (await api.get("/routes", params={"sort": "bogus"})).status_code == 422


async def test_routes_grouped_by_item(api):
    body = await get(api, "/routes", group="item", **OLD)
    items = body["items"]
    assert [(g["item_name"], len(g["routes"])) for g in items] == [
        ("Consumer Electronics", 1),
        ("NanoFeed", 1),
    ]
    assert items[0]["best"] == items[0]["routes"][0] == body["routes"][0]
    # limit counts items when grouping.
    one = await get(api, "/routes", group="item", limit=1, **OLD)
    assert [g["item_name"] for g in one["items"]] == ["Consumer Electronics"]
    assert (await get(api, "/routes", **OLD))["items"] is None
    assert (await api.get("/routes", params={"group": "station"})).status_code == 422


async def test_routes_command_filters(api):
    # Docked at Ellias Stand (Deneb O-3) in the samples.
    here = await get(api, "/routes", buy_here="true", **OLD)
    assert here["params"]["from_station"] == 208641
    assert {r["buy_at"]["name"] for r in here["routes"]} == {"Ellias Stand"}
    local = await get(api, "/routes", this_system="true", **OLD)
    assert local["params"]["max_systems"] == 0 and local["routes"]
    assert (await get(api, "/routes", types="or", **OLD))["routes"] == []
    assert (await api.get("/routes", params={"types": "xx"})).status_code == 422


async def test_routes_need_cargo_size_without_docking(engine):
    app = create_app(engine)
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        r = await client.get("/routes")
        assert r.status_code == 422 and "cargo_cu" in r.text
        r = await client.get("/routes", params={"cargo_cu": 50})
        assert r.status_code == 200 and r.json()["routes"] == []


async def test_producer_map(api):
    rows = await get(api, "/producer-map", item="NanoFeed", **OLD)
    got = {r["station"]["name"]: r["class"] for r in rows}
    assert got == {"Deneb Meditation": "produces (cheap)", "Ellias Stand": "buys"}


async def test_shortages(api):
    body = await get(api, "/shortages", **OLD)
    assert body == [
        {
            "observed_at": body[0]["observed_at"],
            "items": ["Water", "Food Rations", "Consumer Electronics"],
        }
    ]


async def test_stockpile(api):
    body = await get(api, "/stockpile", **OLD)
    assert body["char"] == "Sample" and body["reason"] == "dock"
    items = {i["item_name"]: i for i in body["items"]}
    assert items["Optics"]["location"]["name"] == "Deneb Meditation"
    assert items["NanoFeed"]["location"]["name"] == "In your ship"
    assert items["NanoFeed"]["best_sell_price"] == 131
    assert items["NanoFeed"]["best_sell_at"]["name"] == "Ellias Stand"
    assert items["Precious Metals"]["best_sell_price"] == 340
    # Precious Metals is in the seed class Ores; the ship is gear.
    assert {n: i["type"] for n, i in items.items()} == {
        "Centaur": "gear",
        "NanoFeed": "trade_goods",
        "Optics": "trade_goods",
        "Precious Metals": "ores",
    }
    # Cost: 10 x 110 + 2 x 63 + 5 x 700 = 4,726. Value: 10 x 131 + 2 x 340 = 1,990
    # (no station is known to buy Optics).
    assert body["totals"] == {"cost": 4726, "value_at_best_price": 1990}
    assert (await get(api, "/stockpile", char="Nobody"))["items"] == []


async def test_ledger(api):
    body = await get(api, "/ledger")
    assert body["totals"]["spent_on_buys"] == 1398
    assert body["totals"]["earned_from_sales"] == 1310
    assert body["totals"]["realized_profit"] == 210  # 10 x (131 - 110)
    assert [t["profit"] for t in body["transactions"]] == [None, 210]
    assert body["transactions"][0]["station"]["name"] == "Ellias Stand"
    later = await get(api, "/ledger", **{"from": "2026-12-14T03:53:30+00:00"})
    assert [t["kind"] for t in later["transactions"]] == ["sell"]
