"""Store one validated message: raw_events first, then the working tables.

Everything for one message runs in one transaction, committed before the
ack is sent (docs/specs/ingest-and-database.md).
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import delete, func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncConnection

from evo import config, ids, seed
from evo.db.schema import (
    best_price_observations,
    characters,
    commodities,
    desired_items,
    inventory_items,
    inventory_snapshots,
    price_observations,
    raw_events,
    sector_links,
    sectors,
    stations,
    system_links,
    systems,
    transactions,
)
from evo.models.messages import (
    BestPrice,
    Docked,
    Hello,
    InventorySnapshot,
    Message,
    SectorChanged,
    StationSnapshot,
    Transaction,
)

log = logging.getLogger("evo.ingest")


def _time(ts: int) -> datetime:
    return datetime.fromtimestamp(ts, UTC)


async def store_message(conn: AsyncConnection, msg: Message, seed_dir: Path | None = None) -> bool:
    """Store msg. Returns False when it was already stored (a duplicate)."""
    result = await conn.execute(
        insert(raw_events)
        .values(
            msg_id=msg.id,
            type=msg.type,
            char=msg.char,
            protocol_v=msg.v,
            plugin_version=msg.plugin,
            ts=_time(msg.ts),
            message=msg.model_dump(mode="json"),
        )
        .on_conflict_do_nothing(index_elements=["msg_id"])
        .returning(raw_events.c.id)
    )
    if result.first() is None:
        return False

    at = _time(msg.ts)
    await conn.execute(
        insert(characters)
        .values(char=msg.char, first_seen=at, last_seen=at)
        .on_conflict_do_update(
            index_elements=["char"],
            set_={"last_seen": func.greatest(characters.c.last_seen, at)},
        )
    )
    match msg:
        case Hello():
            await _hello(conn, msg, seed_dir or config.seed_dir())
        case Docked():
            await _docked(conn, msg)
        case StationSnapshot():
            await _station_snapshot(conn, msg)
        case SectorChanged():
            await _sector_changed(conn, msg)
        case Transaction():
            await _transaction(conn, msg)
        case InventorySnapshot():
            await _inventory_snapshot(conn, msg)
        case BestPrice():
            await _best_price(conn, msg)
    return True


# hello ---------------------------------------------------------------------


async def _hello(conn: AsyncConnection, msg: Hello, seed_dir: Path) -> None:
    """Check the seed list's system IDs against the game's SystemNames table.

    A wrong system ID is corrected, and the stations not yet docked at in
    that system are placed again with the right sector and station IDs.
    """
    game = {s.system_id: s.name for s in msg.payload.systems}
    if not game:
        return
    rows = (await conn.execute(select(systems.c.system_id, systems.c.name, systems.c.space))).all()
    ours = {r.system_id: r.name for r in rows}
    space = {r.name: r.space for r in rows}
    by_name = {r.name: r.system_id for r in rows}
    now = _time(msg.ts)

    wrong = {sid: name for sid, name in game.items() if ours.get(sid) != name}
    if wrong:
        for sid, name in sorted(wrong.items()):
            if name in by_name:
                log.warning(
                    "seed list has system %s as ID %s, the game says %s; corrected. "
                    "Update db-batch/seed/systems.csv to match.",
                    name,
                    by_name[name],
                    sid,
                )
            else:
                log.warning("system %s (ID %s) is not in the seed list; added", name, sid)
        # Rows that clash with the game's list: same name or same ID.
        old_ids = {by_name[n] for n in wrong.values() if n in by_name} | (set(wrong) & set(ours))
        displaced = {sid: ours[sid] for sid in old_ids if ours[sid] not in game.values()}
        await conn.execute(
            delete(stations).where(
                stations.c.system_id.in_(old_ids), stations.c.confirmed_at.is_(None)
            )
        )
        await conn.execute(delete(systems).where(systems.c.system_id.in_(old_ids)))
        await conn.execute(
            insert(systems),
            [
                {"system_id": sid, "name": name, "space": space.get(name), "confirmed_at": now}
                for sid, name in wrong.items()
            ],
        )
        for sid, name in displaced.items():
            log.warning("system %s (seed ID %s) is not in the game's list", name, sid)
            await conn.execute(
                insert(systems)
                .values(system_id=sid, name=name, space=space.get(name))
                .on_conflict_do_nothing()
            )
        await seed.load_stations(conn, seed_dir, only_system_ids=set(wrong) | set(displaced))
        # The new rows have no map position, and the links point at old IDs:
        # fill both in again from the seed list, by name.
        await seed.load_map_positions(conn, seed_dir)
        await conn.execute(delete(system_links))
        await seed.load_system_links(conn, seed_dir)

    await conn.execute(
        update(systems)
        .where(systems.c.system_id.in_(list(game)), systems.c.confirmed_at.is_(None))
        .values(confirmed_at=now)
    )


# docked ------------------------------------------------------------------


async def _touch_sector(conn: AsyncConnection, sector_id: int, at: datetime, **extra) -> None:
    system_id, _, _ = ids.split_sector_id(sector_id)
    values = {
        "sector_id": sector_id,
        "system_id": system_id,
        "grid": ids.grid_label(sector_id),
        "first_seen": at,
        "last_seen": at,
        **extra,
    }
    set_ = {"last_seen": func.greatest(sectors.c.last_seen, at), **extra}
    await conn.execute(
        insert(sectors)
        .values(values)
        .on_conflict_do_update(index_elements=["sector_id"], set_=set_)
    )


async def _docked(conn: AsyncConnection, msg: Docked) -> None:
    """Confirm the station against the seed list (decision 0009)."""
    p = msg.payload
    at = _time(msg.ts)
    await _touch_sector(conn, p.sector_id, at)
    if ids.sector_of_station(p.station_id) != p.sector_id:
        log.warning(
            "station %s (%s) does not follow the ID formula for sector %s",
            p.station_name,
            p.station_id,
            p.sector_id,
        )

    row = (
        await conn.execute(select(stations).where(stations.c.station_id == p.station_id))
    ).first()
    if row is not None:
        values = {"faction_id": p.faction, "last_docked_at": at}
        if row.confirmed_at is None:
            values["confirmed_at"] = at
        if row.name != p.station_name:
            log.warning(
                "station %s: seed list says %r, the game says %r; using the game's name",
                p.station_id,
                row.name,
                p.station_name,
            )
            values["name"] = p.station_name
            values["seed_name"] = row.seed_name or row.name
        await conn.execute(
            update(stations).where(stations.c.station_id == p.station_id).values(values)
        )
        return

    # Not under this ID: look for the seed row by sector, then by name.
    seed_row = (
        await conn.execute(
            select(stations)
            .where(stations.c.confirmed_at.is_(None))
            .where((stations.c.sector_id == p.sector_id) | (stations.c.name == p.station_name))
            .order_by((stations.c.sector_id == p.sector_id).desc())
            .limit(1)
        )
    ).first()
    values = {
        "station_id": p.station_id,
        "name": p.station_name,
        "sector_id": p.sector_id,
        "system_id": p.system_id,
        "faction_id": p.faction,
        "confirmed_at": at,
        "last_docked_at": at,
    }
    if seed_row is None:
        log.warning(
            "station %s (%s) in %s is not in the seed list; added",
            p.station_name,
            p.station_id,
            p.sector_id,
        )
    else:
        log.warning(
            "seed list has %s as station ID %s, the game says %s (%s); corrected",
            seed_row.name,
            seed_row.station_id,
            p.station_id,
            p.station_name,
        )
        await conn.execute(delete(stations).where(stations.c.station_id == seed_row.station_id))
        values |= {
            "station_type": seed_row.station_type,
            "faction": seed_row.faction,
            "from_seed": True,
            "seed_name": seed_row.name if seed_row.name != p.station_name else None,
        }
    await conn.execute(insert(stations).values(values))


# station_snapshot ----------------------------------------------------------


async def _ensure_station(conn: AsyncConnection, station_id: int) -> None:
    """Snapshots follow a docked message, but never fail if one went missing."""
    sector = ids.sector_of_station(station_id)
    system_id, _, _ = ids.split_sector_id(sector)
    await conn.execute(
        insert(stations)
        .values(
            station_id=station_id,
            name=f"Station {station_id}",
            sector_id=sector,
            system_id=system_id,
        )
        .on_conflict_do_nothing(index_elements=["station_id"])
    )


async def _ensure_commodity(conn: AsyncConnection, item_type_id: int, name: str, extra: dict):
    """Link an item type ID to its commodity row, adding the row if needed."""
    existing = (
        await conn.execute(
            select(commodities.c.item_name, commodities.c.item_type_id).where(
                (commodities.c.item_type_id == item_type_id) | (commodities.c.item_name == name)
            )
        )
    ).all()
    by_id = next((r for r in existing if r.item_type_id == item_type_id), None)
    by_name = next((r for r in existing if r.item_name == name), None)
    if by_id is not None:
        if by_id.item_name != name:
            log.warning(
                "item type %s was called %r, the game now says %r",
                item_type_id,
                by_id.item_name,
                name,
            )
        return
    if by_name is not None:
        if by_name.item_type_id is not None:
            log.warning(
                "commodity %r had item type %s, the game says %s; using the game's",
                name,
                by_name.item_type_id,
                item_type_id,
            )
        await conn.execute(
            update(commodities)
            .where(commodities.c.item_name == name)
            .values(item_type_id=item_type_id)
        )
        return
    log.warning("commodity %r (item type %s) is not in the seed list; added", name, item_type_id)
    await conn.execute(
        insert(commodities).values(item_name=name, item_type_id=item_type_id, **extra)
    )


async def _station_snapshot(conn: AsyncConnection, msg: StationSnapshot) -> None:
    p = msg.payload
    at = _time(msg.ts)
    await _ensure_station(conn, p.station_id)

    prices: dict[int, dict] = {}
    for item in p.merch:
        await _ensure_commodity(
            conn, item.item_type_id, item.name, {"volume_cu": item.volume, "mass_kg": item.mass}
        )
        prices.setdefault(item.item_type_id, {})["buy_price"] = item.buy_price
    for item in p.sellable:
        await _ensure_commodity(conn, item.item_type_id, item.name, {})
        prices.setdefault(item.item_type_id, {})["sell_price"] = item.sell_price

    if prices:
        await conn.execute(
            insert(price_observations),
            [
                {
                    "station_id": p.station_id,
                    "item_type_id": item_type_id,
                    "observed_at": at,
                    "buy_price": v.get("buy_price"),
                    "sell_price": v.get("sell_price"),
                    "source": p.reason,
                    "char": msg.char,
                    "msg_id": msg.id,
                }
                for item_type_id, v in prices.items()
            ],
        )

    await _desired(conn, msg, p.desired, at)


async def _desired(conn: AsyncConnection, msg: Message, names: list[str], at: datetime) -> None:
    """Store the shortage list only when it differs from the last one stored."""
    if not names:
        return
    last_at = (await conn.execute(select(func.max(desired_items.c.observed_at)))).scalar()
    if last_at is not None:
        last = (
            await conn.execute(
                select(desired_items.c.item_name)
                .where(desired_items.c.observed_at == last_at)
                .order_by(desired_items.c.rank)
            )
        ).scalars()
        if list(last) == names or last_at > at:
            return
    await conn.execute(
        insert(desired_items),
        [
            {"observed_at": at, "rank": i, "item_name": name, "msg_id": msg.id}
            for i, name in enumerate(names, start=1)
        ],
    )


# sector_changed ------------------------------------------------------------


async def _sector_changed(conn: AsyncConnection, msg: SectorChanged) -> None:
    p = msg.payload
    at = _time(msg.ts)
    extra = {}
    if p.monitored_status is not None:
        extra["monitored_status"] = str(p.monitored_status)
    await _touch_sector(conn, p.to_sector_id, at, **extra)
    if p.from_sector_id is None or p.from_sector_id == p.to_sector_id:
        return
    await _touch_sector(conn, p.from_sector_id, at)
    await conn.execute(
        insert(sector_links)
        .values(
            from_sector_id=p.from_sector_id,
            to_sector_id=p.to_sector_id,
            first_seen=at,
            last_seen=at,
        )
        .on_conflict_do_update(
            index_elements=["from_sector_id", "to_sector_id"],
            set_={
                "last_seen": func.greatest(sector_links.c.last_seen, at),
                "times_seen": sector_links.c.times_seen + 1,
            },
        )
    )


# Phase 2: transaction, inventory_snapshot, best_price -----------------------


async def _item_type_by_name(conn: AsyncConnection, name: str | None) -> int | None:
    """The plugin may not know an inventory item's type; the name usually does."""
    if not name:
        return None
    return (
        await conn.execute(
            select(commodities.c.item_type_id).where(commodities.c.item_name == name)
        )
    ).scalar()


async def _transaction(conn: AsyncConnection, msg: Transaction) -> None:
    p = msg.payload
    item_type_id = p.item_type_id or await _item_type_by_name(conn, p.item_name)
    if p.station_id is not None:
        await _ensure_station(conn, p.station_id)
    await conn.execute(
        insert(transactions).values(
            char=msg.char,
            ts=_time(msg.ts),
            kind=p.kind,
            station_id=p.station_id,
            inventory_id=p.inventory_id,
            item_type_id=item_type_id,
            item_name=p.item_name,
            quantity=p.quantity,
            unit_price=p.unit_price,
            unit_cost=p.unit_cost,
            credits_change=p.credits_change,
            credits_after=p.credits_after,
            msg_id=msg.id,
        )
    )


async def _inventory_snapshot(conn: AsyncConnection, msg: InventorySnapshot) -> None:
    p = msg.payload
    snapshot_id = (
        await conn.execute(
            insert(inventory_snapshots)
            .values(char=msg.char, taken_at=_time(msg.ts), reason=p.reason, msg_id=msg.id)
            .returning(inventory_snapshots.c.id)
        )
    ).scalar_one()
    if not p.items:
        return
    names = {i.name for i in p.items if i.item_type_id is None and i.name}
    by_name: dict[str, int] = {}
    if names:
        rows = await conn.execute(
            select(commodities.c.item_name, commodities.c.item_type_id).where(
                commodities.c.item_name.in_(names), commodities.c.item_type_id.is_not(None)
            )
        )
        by_name = {r.item_name: r.item_type_id for r in rows}
    await conn.execute(
        insert(inventory_items),
        [
            {
                "snapshot_id": snapshot_id,
                "inventory_id": i.inventory_id,
                "item_type_id": i.item_type_id or by_name.get(i.name or ""),
                "item_name": i.name,
                "item_kind": i.type,
                "quantity": i.quantity,
                "location_station_id": i.location or None,  # 0 = in the ship
                "unit_cost": i.unit_cost,
            }
            for i in p.items
        ],
    )


async def _best_price(conn: AsyncConnection, msg: BestPrice) -> None:
    p = msg.payload
    if p.location_id is not None and ids.station_of_location(p.location_id) != p.station_id:
        log.warning("best price location %s does not match station %s", p.location_id, p.station_id)
    await _ensure_station(conn, p.station_id)
    item_type_id = p.item_type_id or await _item_type_by_name(conn, p.item_name)
    system_id = p.system_id or ids.split_sector_id(ids.sector_of_station(p.station_id))[0]
    # The game's price covers the whole stack (Phase 2 finding), so store the
    # price per unit. Without a quantity (plugin 0.4.0) it stays as sent,
    # and latest_prices leaves the row out.
    price = round(p.price / p.quantity) if p.quantity and p.quantity > 0 else p.price
    await conn.execute(
        insert(best_price_observations).values(
            observed_at=_time(msg.ts),
            system_id=system_id,
            station_id=p.station_id,
            item_type_id=item_type_id,
            item_name=p.item_name,
            price=price,
            quantity=p.quantity,
            total_price=p.price,
            char=msg.char,
            msg_id=msg.id,
        )
    )
