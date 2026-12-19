"""Load the reference data in db-batch/seed/ into the database.

Safe to run on every start: rows already in the database are kept, because
values seen in game win over the seed list (decision 0009). New seed rows
are added.

Station and sector IDs are recomputed from the database's system IDs and
each station's grid label, so a system ID corrected by the game's own list
carries through to its stations. The ID columns in stations.csv are there
for people to read.
"""

from __future__ import annotations

import asyncio
import csv
import logging
from pathlib import Path

from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncConnection, create_async_engine

from evo import config, ids
from evo.db.schema import commodities, stations, system_links, systems

log = logging.getLogger("evo.seed")


def read_csv(seed_dir: Path, name: str) -> list[dict[str, str]]:
    with open(seed_dir / name, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def _num(value: str, kind: type = float):
    value = (value or "").strip()
    return kind(value) if value else None


async def load_systems(conn: AsyncConnection, seed_dir: Path) -> int:
    rows = [
        {
            "system_id": int(r["system_id"]),
            "name": r["name"],
            "space": r["space"] or None,
            "map_x": _num(r.get("map_x", ""), int),
            "map_y": _num(r.get("map_y", ""), int),
        }
        for r in read_csv(seed_dir, "systems.csv")
    ]
    # No conflict target: skip a row whose ID or name is already present.
    result = await conn.execute(
        insert(systems).values(rows).on_conflict_do_nothing().returning(systems.c.system_id)
    )
    added = len(result.all())
    await load_map_positions(conn, seed_dir)
    return added


async def load_map_positions(conn: AsyncConnection, seed_dir: Path) -> None:
    """Give systems without a map position the seed list's, matched by name.

    Covers systems seeded before the map columns existed and systems the
    game's list added or renumbered. The game never sends a map position,
    so this overwrites nothing seen in game.
    """
    for r in read_csv(seed_dir, "systems.csv"):
        x, y = _num(r.get("map_x", ""), int), _num(r.get("map_y", ""), int)
        if x is None or y is None:
            continue
        await conn.execute(
            update(systems)
            .where(systems.c.name == r["name"], systems.c.map_x.is_(None))
            .values(map_x=x, map_y=y)
        )


async def load_system_links(conn: AsyncConnection, seed_dir: Path) -> int:
    """Add the seed list's system links, by system name, once per pair."""
    system_ids = dict((await conn.execute(select(systems.c.name, systems.c.system_id))).all())
    pairs = set()
    for r in read_csv(seed_dir, "system_links.csv"):
        a, b = system_ids.get(r["system_a"]), system_ids.get(r["system_b"])
        if a is None or b is None or a == b:
            log.warning(
                "seed system link %s - %s: unknown or same system", r["system_a"], r["system_b"]
            )
            continue
        pairs.add((min(a, b), max(a, b)))
    if not pairs:
        return 0
    result = await conn.execute(
        insert(system_links)
        .values([{"system_a_id": a, "system_b_id": b} for a, b in sorted(pairs)])
        .on_conflict_do_nothing()
        .returning(system_links.c.system_a_id)
    )
    return len(result.all())


async def load_stations(
    conn: AsyncConnection, seed_dir: Path, only_system_ids: set[int] | None = None
) -> int:
    """Add seed stations that are not in the database yet.

    A seed station is skipped when a station with its name (or seed name)
    already exists, or when its sector already has a docked station.
    """
    system_ids = dict((await conn.execute(select(systems.c.name, systems.c.system_id))).all())
    existing = (
        await conn.execute(
            select(
                stations.c.name, stations.c.seed_name, stations.c.sector_id, stations.c.confirmed_at
            )
        )
    ).all()
    known_names = {r.name for r in existing} | {r.seed_name for r in existing if r.seed_name}
    docked_sectors = {r.sector_id for r in existing if r.confirmed_at is not None}

    rows = []
    for r in read_csv(seed_dir, "stations.csv"):
        system_id = system_ids.get(r["system"])
        if system_id is None:
            log.warning("seed station %s: unknown system %s", r["name"], r["system"])
            continue
        if only_system_ids is not None and system_id not in only_system_ids:
            continue
        sector = ids.sector_id(system_id, *ids.parse_grid(r["sector"]))
        if r["name"] in known_names or sector in docked_sectors:
            continue
        rows.append(
            {
                "station_id": ids.station_id(sector, 1),
                "name": r["name"],
                "sector_id": sector,
                "system_id": system_id,
                "station_type": r["station_type"] or None,
                "faction": r["faction"] or None,
                "from_seed": True,
            }
        )
    if not rows:
        return 0
    result = await conn.execute(
        insert(stations).values(rows).on_conflict_do_nothing().returning(stations.c.station_id)
    )
    return len(result.all())


async def load_commodities(conn: AsyncConnection, seed_dir: Path) -> int:
    rows = [
        {
            "item_name": r["item_name"],
            "item_type_id": _num(r.get("item_type_id", ""), int),
            "class": r["class"] or None,
            "volume_cu": _num(r["volume_cu"]),
            "mass_kg": _num(r["mass_kg"]),
            "trade_xp": _num(r["trade_xp"], int),
            "from_seed": True,
        }
        for r in read_csv(seed_dir, "commodities.csv")
    ]
    result = await conn.execute(
        insert(commodities).values(rows).on_conflict_do_nothing().returning(commodities.c.item_name)
    )
    return len(result.all())


async def load_all(conn: AsyncConnection, seed_dir: Path | None = None) -> dict[str, int]:
    seed_dir = seed_dir or config.seed_dir()
    return {
        "systems": await load_systems(conn, seed_dir),
        "system_links": await load_system_links(conn, seed_dir),
        "stations": await load_stations(conn, seed_dir),
        "commodities": await load_commodities(conn, seed_dir),
    }


async def _main() -> None:
    engine = create_async_engine(config.database_url())
    async with engine.begin() as conn:
        added = await load_all(conn)
    await engine.dispose()
    log.info("seed rows added: %s", added)


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    asyncio.run(_main())


if __name__ == "__main__":
    main()
