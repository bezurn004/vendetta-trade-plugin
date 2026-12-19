"""Ingest against a real PostgreSQL database (see conftest.py)."""

from __future__ import annotations

import asyncio
import json
import sys

import pytest
from conftest import REPO, SEED_DIR, needs_db
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import create_async_engine

from evo import seed
from evo.db.schema import (
    commodities,
    desired_items,
    price_observations,
    raw_events,
    sector_links,
    stations,
    system_links,
    systems,
)
from evo.ingest.server import IngestServer

pytestmark = needs_db

sys.path.insert(0, str(REPO / "tools"))
import fake_client  # noqa: E402

SAMPLE = REPO / "samples" / "deneb-session.ndjson"


def sample_lines() -> list[str]:
    return fake_client.read_lines([str(SAMPLE)])


def msg(id_, type_, payload, ts=1797220000):
    return json.dumps(
        {
            "v": 1,
            "id": id_,
            "type": type_,
            "ts": ts,
            "char": "Tester",
            "plugin": "0.3.0",
            "payload": payload,
        }
    ).encode()


async def count(engine, table, *where):
    async with engine.connect() as conn:
        return (await conn.execute(select(func.count()).select_from(table).where(*where))).scalar()


async def send_all(server, lines):
    return [
        await server.handle_line(line.encode() if isinstance(line, str) else line) for line in lines
    ]


async def test_sample_session_fills_the_tables(engine):
    server = IngestServer(engine, SEED_DIR)
    replies = await send_all(server, sample_lines())
    assert all("ack" in r for r in replies)

    assert await count(engine, raw_events) == 7
    # Deneb Meditation: 3 merch + 1 extra sellable item type; Ellias Stand: 2.
    assert await count(engine, price_observations) == 6
    async with engine.connect() as conn:
        row = (
            await conn.execute(
                select(price_observations).where(
                    price_observations.c.station_id == 215809,
                    price_observations.c.item_type_id == 1119407124,
                )
            )
        ).one()
        assert (row.buy_price, row.sell_price, row.source) == (125, 118, "dock")
        nano = (
            await conn.execute(select(commodities).where(commodities.c.item_name == "NanoFeed"))
        ).one()
        assert nano.item_type_id == 1119407124 and nano.from_seed
        meditation = (
            await conn.execute(select(stations).where(stations.c.station_id == 215809))
        ).one()
        assert meditation.confirmed_at is not None and meditation.faction_id == 1
        assert meditation.station_type == "Research"
    # The desired list was the same at both stations: stored once.
    assert await count(engine, desired_items) == 3
    assert await count(engine, sector_links) == 2


async def test_duplicates_are_stored_once_and_acked(engine):
    server = IngestServer(engine, SEED_DIR)
    lines = sample_lines()
    first = await send_all(server, lines)
    again = await send_all(server, lines)
    assert first == again
    assert await count(engine, raw_events) == 7
    assert await count(engine, price_observations) == 6
    assert server.counts["duplicate"] == 7


async def test_invalid_lines_get_a_nack(engine):
    server = IngestServer(engine, SEED_DIR)
    assert (await server.handle_line(b"not json"))["nack"] is None
    reply = await server.handle_line(msg("bad-1", "docked", {"station_id": 1}))
    assert reply["nack"] == "bad-1" and "station_name" in reply["error"]
    reply = await server.handle_line(msg("bad-2", "transaction", {}))
    assert reply["nack"] == "bad-2"
    assert await count(engine, raw_events) == 0
    assert server.counts["nack"] == 3


async def test_raw_events_is_append_only(engine):
    server = IngestServer(engine, SEED_DIR)
    await send_all(server, sample_lines()[:1])
    async with engine.begin() as conn:
        with pytest.raises(Exception, match="append-only"):
            await conn.execute(text("DELETE FROM raw_events"))


async def test_station_with_another_id_corrects_the_seed_row(engine):
    server = IngestServer(engine, SEED_DIR)
    # Pretend Deneb Meditation is station 2 in its sector.
    reply = await server.handle_line(
        msg(
            "d-1",
            "docked",
            {
                "station_id": 215810,
                "station_name": "Deneb Meditation",
                "sector_id": 843,
                "system_id": 4,
            },
        )
    )
    assert "ack" in reply
    async with engine.connect() as conn:
        rows = (await conn.execute(select(stations).where(stations.c.sector_id == 843))).all()
    assert [(r.station_id, r.name, r.station_type) for r in rows] == [
        (215810, "Deneb Meditation", "Research")
    ]


async def test_station_with_another_name_keeps_the_seed_name(engine):
    server = IngestServer(engine, SEED_DIR)
    await server.handle_line(
        msg(
            "d-1",
            "docked",
            {
                "station_id": 215809,
                "station_name": "Deneb Retreat",
                "sector_id": 843,
                "system_id": 4,
            },
        )
    )
    async with engine.connect() as conn:
        row = (await conn.execute(select(stations).where(stations.c.station_id == 215809))).one()
    assert (row.name, row.seed_name) == ("Deneb Retreat", "Deneb Meditation")


async def test_station_not_in_seed_list_is_added(engine):
    server = IngestServer(engine, SEED_DIR)
    await server.handle_line(
        msg(
            "d-1",
            "docked",
            {
                "station_id": 945921,
                "station_name": "UIT Verasi Crossroads",
                "sector_id": 3695,
                "system_id": 15,
            },
        )
    )
    async with engine.connect() as conn:
        row = (await conn.execute(select(stations).where(stations.c.station_id == 945921))).one()
    assert row.name == "UIT Verasi Crossroads" and not row.from_seed


async def test_hello_corrects_a_wrong_system_id(engine):
    server = IngestServer(engine, SEED_DIR)
    # Suppose the game numbers Itan 10 and Pherona 9 (the seed list has 9 and 10).
    game = [
        {"system_id": 4, "name": "Deneb"},
        {"system_id": 10, "name": "Itan"},
        {"system_id": 9, "name": "Pherona"},
    ]
    reply = await server.handle_line(
        msg("h-1", "hello", {"plugin_version": "0.3.0", "systems": game})
    )
    assert "ack" in reply
    async with engine.connect() as conn:
        names = dict((await conn.execute(select(systems.c.system_id, systems.c.name))).all())
        assert (names[9], names[10], names[4]) == ("Pherona", "Itan", "Deneb")
        assert len(names) == 30
        omata = (
            await conn.execute(select(stations).where(stations.c.name == "Omata Meditation"))
        ).one()
        # Itan N-5 placed again in system 10.
        assert omata.system_id == 10
        assert omata.station_id == ((10 - 1) * 256 + 4 * 16 + 14) * 256 + 1
        confirmed = (
            await conn.execute(select(func.count()).where(systems.c.confirmed_at.is_not(None)))
        ).scalar()
        assert confirmed == 3
        # Map positions and system links follow the corrected IDs.
        itan = (await conn.execute(select(systems).where(systems.c.name == "Itan"))).one()
        assert (itan.map_x, itan.map_y) == (48, 7)
        links = set((await conn.execute(select(system_links))).all())
        assert (8, 10) in links and (9, 10) in links and (9, 11) in links
        assert (8, 9) not in links  # Setalli Shinas - Itan, now ID 10
    assert await count(engine, stations) == 111
    assert await count(engine, system_links) == 34


async def test_seed_loads_universe_map(engine):
    async with engine.connect() as conn:
        rows = (await conn.execute(select(systems.c.name, systems.c.map_x))).all()
        assert all(x is not None for _, x in rows)
        # Running the loader again adds nothing.
        assert (await seed.load_all(conn, SEED_DIR))["system_links"] == 0
    assert await count(engine, system_links) == 34


async def test_restart_loses_nothing(engine):
    lines = sample_lines()
    server = IngestServer(engine, SEED_DIR)
    await send_all(server, lines[:4])
    # A new server process (same database) receives the rest, plus repeats
    # of messages the plugin never saw acked.
    server2 = IngestServer(engine, SEED_DIR)
    replies = await send_all(server2, lines[2:])
    assert all("ack" in r for r in replies)
    assert await count(engine, raw_events) == 7
    assert await count(engine, price_observations) == 6


async def test_tcp_round_trip_with_fake_client(engine):
    server = IngestServer(engine, SEED_DIR)
    tcp = await server.start("127.0.0.1", 0)
    port = tcp.sockets[0].getsockname()[1]
    try:
        results = await asyncio.to_thread(
            fake_client.replay, sample_lines(), "127.0.0.1", port, False
        )
        assert [r for _, r in results] == [{"ack": f"sample-deneb-{i:04d}"} for i in range(1, 8)]
        # Nacks come back on the same connection and it stays open.
        bad = await asyncio.to_thread(
            fake_client.replay, ["{}", sample_lines()[0]], "127.0.0.1", port, False
        )
        assert "nack" in bad[0][1] and "ack" in bad[1][1]
    finally:
        tcp.close()
        await tcp.wait_closed()
    assert await count(engine, raw_events) == 7


async def test_database_error_closes_without_a_reply(engine):
    # A database that cannot be reached: the message must not be acked, so
    # the plugin keeps it and sends it again later.
    down = create_async_engine("postgresql+psycopg://evo:x@127.0.0.1:1/none")
    server = IngestServer(down, SEED_DIR)
    tcp = await server.start("127.0.0.1", 0)
    port = tcp.sockets[0].getsockname()[1]
    try:
        results = await asyncio.to_thread(
            fake_client.replay, sample_lines()[:1], "127.0.0.1", port, False
        )
        assert results == [(1, None)]
        assert server.counts["db_error"] == 1
    finally:
        tcp.close()
        await tcp.wait_closed()
        await down.dispose()
