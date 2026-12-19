"""In-game query commands (protocol v2) against the sample data.

The samples are from 2026-12-14 around 03:53 UTC; queries run "two hours
later" so ages are predictable.
"""

from __future__ import annotations

import json
import re
from datetime import UTC, datetime

import pytest
from conftest import SEED_DIR, needs_db
from test_api import loaded  # noqa: F401 - fixture

from evo.ingest import queries
from evo.ingest.queries import Refusal, parse_args
from evo.ingest.server import IngestServer
from evo.models.messages import parse_message

pytestmark = needs_db

NOW = datetime.fromtimestamp(1797220420 + 2 * 3600, UTC)
ELLIAS, MEDITATION, AERON = 208641, 215809, 243969
NANOFEED, ELECTRONICS, METALS, OPTICS = 1119407124, 2700000003, 2700000002, 2700000001

DOCKED_ELLIAS = {
    "docked": True,
    "station_id": ELLIAS,
    "sector_id": 815,
    "credits": 152252,
    "cargo_max": 60,
    "cargo_used": 12,
    "max_price_age_days": 100000,
    "held": [
        {
            "item_type_id": NANOFEED,
            "name": "NanoFeed",
            "quantity": 10,
            "unit_cost": 110,
            "location": 0,
        },
        {
            "item_type_id": METALS,
            "name": "Precious Metals",
            "quantity": 2,
            "unit_cost": 63,
            "location": 0,
        },
        {
            "item_type_id": OPTICS,
            "name": "Optics",
            "quantity": 5,
            "unit_cost": 700,
            "location": MEDITATION,
        },
    ],
}


def query(name, *args, context=None, v=2):
    return {
        "v": v,
        "id": f"q-{name}",
        "type": "query",
        "ts": 1797220420,
        "char": "Sample",
        "payload": {"name": name, "args": list(args), "context": context or DOCKED_ELLIAS},
    }


async def ask(engine, name, *args, context=None):
    msg = parse_message(query(name, *args, context=context))
    async with engine.connect() as conn:
        return await queries.answer(conn, msg, NOW)


def test_flags():
    a = parse_args("routes", ["-j", "3", "--type", "tg,or", "-bl"])
    assert a.flags == {"jumps": 3, "types": ["tg", "or"], "buy_local": True}
    assert parse_args("stock", ["-sq"]).flags == {"sort_qty": "default"}
    assert parse_args("stock", ["--sort-name", "desc", "-l", "3"]).flags == {
        "sort_name": "desc",
        "limit": 3,
    }
    assert parse_args("best", ["premium", "carbonic", "-l"]).words == ["premium", "carbonic"]
    for bad in (["-x"], ["-j"], ["-j", "two"], ["-t", "xx"], ["-j", "-1"]):
        with pytest.raises(Refusal, match="Usage: /evot routes"):
            parse_args("routes", bad)
    with pytest.raises(Refusal, match="Phase 4"):
        parse_args("routes", ["-s"])
    with pytest.raises(Refusal, match="Phase 4"):
        parse_args("routes", ["-t", "tg,sc"])


async def test_routes(loaded):  # noqa: F811
    lines = await ask(loaded, "routes")
    print("\n".join(lines))
    assert lines == [
        "Routes in the whole known universe (trade goods), free 48 of 60 cu, 152,252 cr:",
        # 48 x (520 - 466); Aeron's price is a best-price report.
        "[1] Consumer Electronics: buy Ellias Stand 466 (2 h old) -> Aeron's Patience 520"
        " (2 h old), +2,592 (48 cu, 0 sys)",
        "[2] NanoFeed: buy Deneb Meditation 125 (2 h old) -> Ellias Stand 131 (2 h old),"
        " +288 (48 cu, 0 sys)",
        # Owned: 10 x (118 - 110 paid); not sold here, where the goods are.
        "[3] NanoFeed: own 10 in your hold -> Deneb Meditation (Deneb K-5) 118 (2 h old),"
        " +80 (10 cu, 0 sys)",
    ]
    ores = await ask(loaded, "routes", "-t", "or")
    assert ores[1] == (
        "[1] Precious Metals: own 2 in your hold -> Deneb Meditation (Deneb K-5) 340"
        " (2 h old), +554 (2 cu, 0 sys)"
    )
    broke = {**DOCKED_ELLIAS, "credits": 0}
    lines = await ask(loaded, "routes", context=broke)
    assert lines[1] == "Not enough credits to buy; showing goods you own"
    assert lines[2].startswith("[1] NanoFeed: own 10")
    full = {**DOCKED_ELLIAS, "cargo_used": 60, "held": []}
    assert await ask(loaded, "routes", context=full) == [
        "No routes in the whole known universe (trade goods). Dock at more stations, or check -t."
    ]
    # -j counts systems from here; no jumps are recorded, so only Deneb is in range.
    lines = await ask(loaded, "routes", "-j", "2")
    assert lines[0].startswith("Routes within 2 systems (trade goods)")
    assert len(lines) == 4


async def test_routes_buy_local_and_errors(loaded):  # noqa: F811
    lines = await ask(loaded, "routes", "-bl")
    assert lines[0].startswith("Routes from Ellias Stand in the whole known universe")
    assert all(": own " not in ln for ln in lines)
    in_space = {**DOCKED_ELLIAS, "docked": False}
    assert await ask(loaded, "routes", "-bl", context=in_space) == [
        "Dock first: -bl uses this station's market."
    ]
    assert (await ask(loaded, "routes", "-x"))[0].startswith("Usage:")
    # -l: Deneb has several stations, so this system only.
    assert (await ask(loaded, "routes", "-l"))[0].startswith("Routes in this system")


async def test_here(loaded):  # noqa: F811
    assert await ask(loaded, "here") == [
        "Ellias Stand pays for your cargo (12 cu):",
        "[1] NanoFeed x10: here 131 = 1,310 | best here",
        "[2] Precious Metals x2: here: not bought | Deneb Meditation (Deneb K-5) 340"
        " (+680, 0 sys, 2 h old)",
    ]
    in_space = {**DOCKED_ELLIAS, "docked": False}
    assert await ask(loaded, "here", context=in_space) == [
        "Dock first: /evot here shows what this station pays."
    ]
    ship = {"item_type_id": 4000000001, "name": "Centaur", "quantity": 1, "location": 0}
    with_ship = {**DOCKED_ELLIAS, "held": [*DOCKED_ELLIAS["held"], ship]}
    lines = await ask(loaded, "here", context=with_ship)
    assert len(lines) == 4 and "Centaur" not in " ".join(lines[:3])
    assert lines[3] == "Left out: 1 ship and equipment item (/evot here -a shows them)."
    lines = await ask(loaded, "here", "-a", context=with_ship)
    assert (
        lines[3]
        == "[3] Centaur x1: here: not bought | no other buyer known in the whole known universe"
    )
    assert len(lines) == 4
    empty = {**DOCKED_ELLIAS, "held": [DOCKED_ELLIAS["held"][2]]}
    assert await ask(loaded, "here", context=empty) == [
        "Your ship carries no cargo. /evot routes suggests what to buy."
    ]


async def test_best(loaded):  # noqa: F811
    assert await ask(loaded, "best", "NanoFeed") == [
        "NanoFeed, in the whole known universe:",
        "Cheapest: [1] Deneb Meditation 125 (2 h old)",
        "Best pay: [2] Ellias Stand 131 (2 h old)  [3] Deneb Meditation 118 (2 h old)",
        "Best trade: [4] buy Deneb Meditation, sell Ellias Stand, +6 per unit (0 sys)",
    ]
    assert (await ask(loaded, "best", "consumer", "elec"))[0].startswith("Consumer Electronics")
    assert await ask(loaded, "best", "nanofed") == [
        'No item called "nanofed". Check the spelling, or dock where it is sold so its name'
        " is recorded."
    ]
    lines = await ask(loaded, "best", "c")
    assert lines[0].startswith("Did you mean: [1] Carbonic Ore [2] Consumer Electronics")


async def test_stock(loaded):  # noqa: F811
    lines = await ask(loaded, "stock")
    assert lines[0].startswith("Your stock (4 items), as of 2 h ago; /evo sync to update")
    assert lines[1].startswith("NanoFeed x10 in your ship, worth 1,310")
    lines = await ask(loaded, "stock", "-sn", "-l", "2")
    assert lines[0].startswith("Your stock (2 of 4)")
    assert lines[1].startswith("Centaur x1")
    assert await ask(loaded, "stock", "-sn", "-sq") == ["Choose one sort"]


async def test_ledger(loaded):  # noqa: F811
    lines = await ask(loaded, "ledger")
    assert lines[0] == "Last day: -88 cr"
    assert lines[1] == "Trade: -88 (1 sale, 1 buy; best NanoFeed +210)"
    assert await ask(loaded, "ledger", "-t") == ["Last day: -88 cr"]
    nothing = {**DOCKED_ELLIAS}
    msg = parse_message(
        {
            **query("ledger"),
            "char": "Nobody",
            "payload": {"name": "ledger", "args": ["-d", "2"], "context": nothing},
        }
    )
    async with loaded.connect() as conn:
        assert await queries.answer(conn, msg, NOW) == ["Nothing recorded in the last 2 days."]


async def test_query_over_the_connection(loaded):  # noqa: F811
    server = IngestServer(loaded, SEED_DIR)
    reply = await server.handle_line(json.dumps(query("ledger", "-d", "100000", "-t")).encode())
    assert reply == {"reply": "q-ledger", "lines": ["Last 100000 days: -88 cr"]}
    # A query is not stored, and needs v2.
    reply = await server.handle_line(json.dumps(query("ledger", v=1)).encode())
    assert reply == {"nack": "q-ledger", "error": "query needs protocol v2"}
    reply = await server.handle_line(json.dumps(query("fly")).encode())
    assert reply["lines"] == ["Unknown query: fly. Try /evo help."]


# The Routes page with the same filters lists the same routes (issue #17) ---------


async def page_routes(engine, **params):
    import httpx

    from evo.api.app import create_app

    transport = httpx.ASGITransport(app=create_app(engine))
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        r = await client.get("/routes", params={"max_age_days": 100000, **params})
    assert r.status_code == 200, r.text
    return r.json()


def station(text):
    """'Aeron's Patience (Deneb I-12) 520 (2 h old)' -> "Aeron's Patience"."""
    text = re.sub(r" [\d,]+( \(.*\))?$", "", text)
    return re.sub(r" \([^)]*\)$", "", text)


def command_routes(lines):
    """(item, buy station, sell station, profit) of the buy-and-sell lines."""
    out = []
    for ln in lines[1:]:
        if not ln.startswith("[") or ": buy " not in ln:
            continue
        item, rest = ln.split("] ", 1)[1].split(": buy ", 1)
        buy, rest = rest.split(" -> ", 1)
        sell = rest.split(", +", 1)[0]
        profit = int(rest.split(", +", 1)[1].split(" ", 1)[0].replace(",", ""))
        out.append((item, station(buy), station(sell), profit))
    return out


@pytest.mark.parametrize(
    ("flags", "params"),
    [
        ((), {}),
        (("-l",), {"this_system": True}),
        (("-bl",), {"buy_here": True}),
        (("-t", "tg,or"), {"types": "tg,or"}),
        (("-l", "-bl", "-t", "or"), {"this_system": True, "buy_here": True, "types": "or"}),
    ],
)
async def test_routes_page_matches_command(loaded, flags, params):  # noqa: F811
    # The command uses the free hold and credits from the game; the page gets them
    # as boxes. The command's default type is trade goods.
    lines = await ask(loaded, "routes", *flags)
    params = {"types": "tg", **params}
    page = await page_routes(loaded, cargo_cu=48, credits=152252, limit=30, **params)
    got = [
        (r["item_name"], r["buy_at"]["name"], r["sell_at"]["name"], r["profit_per_hold"])
        for r in page["routes"]
    ]
    assert got == command_routes(lines)
