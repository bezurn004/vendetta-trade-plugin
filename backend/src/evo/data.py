"""Loading data for answers: shared by the API and the in-game queries.

Both read the same tables through these functions, so the browser, /docs
and the /evo commands give the same numbers (docs/specs/web-ui.md).
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from sqlalchemy import and_, desc, or_, select
from sqlalchemy.ext.asyncio import AsyncConnection

from evo import ids
from evo.analysis import markets, routes
from evo.db.schema import (
    characters,
    commodities,
    inventory_items,
    inventory_snapshots,
    latest_prices,
    raw_events,
    sector_links,
    stations,
    system_links,
    systems,
    transactions,
)


class UnknownItem(LookupError):
    """An item name that matches no commodity with a known item type."""


class Names:
    """Station and item names, loaded once per request."""

    def __init__(self, conn: AsyncConnection):
        self.conn = conn
        self.stations: dict[int, routes.Station] = {}
        self.items: dict[int, routes.Item] = {}
        self.item_ids: dict[str, int] = {}
        self.system_names: dict[int, str] = {}
        self.item_class: dict[int, str | None] = {}
        # Goods a station sells as cargo. Ships, weapons and equipment only ever
        # appear in a station's sellable list, so their rows have no class
        # (not in the seed list) and no volume (never station merch).
        self.trade_goods: set[int] = set()

    async def load(self) -> Names:
        system_rows = (await self.conn.execute(select(systems))).all()
        sys_name = {r.system_id: r.name for r in system_rows}
        self.system_names = sys_name
        sys_space = {r.system_id: r.space for r in system_rows}
        for r in (await self.conn.execute(select(stations))).all():
            label = f"{sys_name.get(r.system_id, f'System {r.system_id}')} " + ids.grid_label(
                r.sector_id
            )
            self.stations[r.station_id] = routes.Station(
                r.station_id, r.name, r.sector_id, label, sys_space.get(r.system_id)
            )
        for r in (
            await self.conn.execute(
                select(commodities).where(commodities.c.item_type_id.is_not(None))
            )
        ).all():
            self.items[r.item_type_id] = routes.Item(r.item_type_id, r.item_name, r.volume_cu)
            self.item_ids[r.item_name.lower()] = r.item_type_id
            self.item_class[r.item_type_id] = r._mapping["class"]
            if r._mapping["class"] is not None or r.volume_cu is not None:
                self.trade_goods.add(r.item_type_id)
        return self

    def is_trade_good(self, item_type_id: int | None) -> bool:
        return item_type_id in self.trade_goods

    def command_type(self, item_type_id: int | None) -> str:
        """The in-game -t code: or (seed class Ores), sc (Ship and Station
        Components) or tg (everything else)."""
        cls = self.item_class.get(item_type_id)
        if cls == "Ores":
            return "or"
        if cls == "Ship and Station Components":
            return "sc"
        return "tg"

    def goods_type(self, item_type_id: int | None) -> str:
        """trade_goods, ores or gear (docs/specs/shared-filters.md, item_types).

        Ores: the seed class Ores. Trade goods: any other seed item or station
        merch. Gear: everything else (ships, weapons, equipment). The Phase 4
        item-class probe will replace this with the game's own classes.
        """
        if self.item_class.get(item_type_id) == "Ores":
            return "ores"
        return "trade_goods" if self.is_trade_good(item_type_id) else "gear"

    def space(self, station_id: int | None) -> str | None:
        s = self.stations.get(station_id) if station_id is not None else None
        return s.space if s else None

    def station(self, station_id: int | None) -> dict | None:
        if station_id is None:
            return None
        s = self.stations.get(station_id)
        if s is None:
            return {"station_id": station_id, "name": None, "location": None}
        return {"station_id": s.station_id, "name": s.name, "location": s.label}

    def sector_label(self, sector_id: int | None) -> str | None:
        if sector_id is None:
            return None
        system_id = ids.split_sector_id(sector_id)[0]
        name = self.system_names.get(system_id, f"System {system_id}")
        return f"{name} {ids.grid_label(sector_id)}"

    def item_name(self, item_type_id: int | None) -> str | None:
        item = self.items.get(item_type_id) if item_type_id is not None else None
        return item.name if item else None

    def item_id(self, item: str | None) -> int | None:
        """An item given as its type ID or its name."""
        if item is None:
            return None
        if item.strip().isdigit():
            return int(item)
        found = self.item_ids.get(item.strip().lower())
        if found is None:
            raise UnknownItem(f"no commodity called {item!r} with a known item type")
        return found


async def default_char(conn: AsyncConnection, char: str | None) -> str | None:
    if char:
        return char
    return (
        await conn.execute(
            select(characters.c.char).order_by(desc(characters.c.last_seen)).limit(1)
        )
    ).scalar()


async def load_quotes(
    conn: AsyncConnection, since: datetime
) -> tuple[list[routes.Quote], list[routes.Quote]]:
    """Fresh buy quotes (what stations charge) and sell quotes (what they pay)."""
    lp = latest_prices
    rows = (
        await conn.execute(
            select(lp).where(or_(lp.c.buy_observed_at >= since, lp.c.sell_observed_at >= since))
        )
    ).all()
    buys, sells = [], []
    for r in rows:
        if r.buy_price is not None and r.buy_observed_at >= since:
            buys.append(routes.Quote(r.station_id, r.item_type_id, r.buy_price, r.buy_observed_at))
        if r.sell_price is not None and r.sell_observed_at >= since:
            sells.append(
                routes.Quote(
                    r.station_id, r.item_type_id, r.sell_price, r.sell_observed_at, r.sell_source
                )
            )
    return buys, sells


async def load_links(conn: AsyncConnection) -> list[tuple[int, int]]:
    """Recorded jumps between sectors."""
    rows = await conn.execute(select(sector_links.c.from_sector_id, sector_links.c.to_sector_id))
    return [(a, b) for a, b in rows.all()]


async def load_system_links(conn: AsyncConnection) -> list[tuple[int, int]]:
    """Which systems border each other, from the seed list's universe map."""
    rows = await conn.execute(select(system_links.c.system_a_id, system_links.c.system_b_id))
    return [(a, b) for a, b in rows.all()]


async def last_event(conn: AsyncConnection, char: str | None, type_: str):
    if char is None:
        return None
    return (
        await conn.execute(
            select(raw_events.c.id, raw_events.c.ts, raw_events.c.message)
            .where(raw_events.c.type == type_, raw_events.c.char == char)
            .order_by(desc(raw_events.c.ts), desc(raw_events.c.id))
            .limit(1)
        )
    ).first()


async def last_cargo_max(conn: AsyncConnection, char: str | None) -> float | None:
    """Cargo space of the ship at the last dock, from the docked messages."""
    if char is None:
        return None
    value = (
        await conn.execute(
            select(raw_events.c.message["payload"]["cargo_max"].astext)
            .where(
                raw_events.c.type == "docked",
                raw_events.c.char == char,
                raw_events.c.message["payload"].has_key("cargo_max"),
            )
            .order_by(desc(raw_events.c.ts), desc(raw_events.c.id))
            .limit(1)
        )
    ).scalar()
    return float(value) if value else None


def _now() -> datetime:
    return datetime.now(UTC)


def _iso(t: datetime | None) -> str | None:
    return t.isoformat() if t else None


async def stockpile_data(conn: AsyncConnection, char: str | None, max_age_days: float) -> dict:
    """What you own and where, from the newest inventory snapshot (the /stockpile JSON)."""
    snap = (
        await conn.execute(
            select(inventory_snapshots)
            .where(inventory_snapshots.c.char == char)
            .order_by(desc(inventory_snapshots.c.taken_at), desc(inventory_snapshots.c.id))
            .limit(1)
        )
    ).first()
    if snap is None:
        return {"char": char, "taken_at": None, "items": [], "totals": {}}
    names = await Names(conn).load()
    since = _now() - timedelta(days=max_age_days)
    items = (
        await conn.execute(select(inventory_items).where(inventory_items.c.snapshot_id == snap.id))
    ).all()
    type_ids = {i.item_type_id for i in items if i.item_type_id is not None}
    prices = (
        await conn.execute(
            select(latest_prices).where(
                latest_prices.c.item_type_id.in_(type_ids),
                latest_prices.c.sell_observed_at >= since,
            )
        )
    ).all()
    here = {(p.station_id, p.item_type_id): p.sell_price for p in prices}
    best: dict[int, tuple[int, int]] = {}
    for p in prices:
        if p.sell_price and p.sell_price > best.get(p.item_type_id, (0, 0))[0]:
            best[p.item_type_id] = (p.sell_price, p.station_id)

    out, total_cost, total_best = [], 0, 0
    for i in items:
        qty = i.quantity or 0
        best_price, best_station = best.get(i.item_type_id, (None, None))
        price_here = here.get((i.location_station_id, i.item_type_id))
        if i.unit_cost is not None:
            total_cost += i.unit_cost * qty
        if best_price:
            total_best += best_price * qty
        out.append(
            {
                "inventory_id": i.inventory_id,
                "item_type_id": i.item_type_id,
                "item_name": i.item_name or names.item_name(i.item_type_id),
                "kind": i.item_kind,
                "type": names.goods_type(i.item_type_id),
                "quantity": i.quantity,
                "location": (
                    names.station(i.location_station_id)
                    if i.location_station_id
                    else {"station_id": None, "name": "In your ship", "location": None}
                ),
                "unit_cost": i.unit_cost,
                "sell_price_here": price_here,
                "best_sell_price": best_price,
                "best_sell_at": names.station(best_station),
            }
        )
    out.sort(key=lambda r: ((r["location"]["name"] or ""), r["item_name"] or ""))
    return {
        "char": char,
        "taken_at": _iso(snap.taken_at),
        "reason": snap.reason,
        "items": out,
        "totals": {"cost": total_cost, "value_at_best_price": total_best},
    }


async def ledger_data(
    conn: AsyncConnection, char: str | None, from_: datetime | None, to: datetime | None
) -> dict:
    """Your trades in a time range, with totals (the /ledger JSON)."""
    names = await Names(conn).load()
    q = select(transactions).where(transactions.c.char == char)
    conds = []
    if from_ is not None:
        conds.append(transactions.c.ts >= from_)
    if to is not None:
        conds.append(transactions.c.ts <= to)
    if conds:
        q = q.where(and_(*conds))
    rows = (await conn.execute(q.order_by(transactions.c.ts, transactions.c.id))).all()
    trades = [
        markets.Trade(r.kind, r.quantity, r.unit_price, r.unit_cost, r.credits_change) for r in rows
    ]
    return {
        "char": char,
        "from": _iso(from_),
        "to": _iso(to),
        "totals": markets.ledger_totals(trades),
        "transactions": [
            {
                "ts": _iso(r.ts),
                "kind": r.kind,
                "item_type_id": r.item_type_id,
                "item_name": r.item_name or names.item_name(r.item_type_id),
                "quantity": r.quantity,
                "unit_price": r.unit_price,
                "unit_cost": r.unit_cost,
                "profit": (
                    (r.unit_price - r.unit_cost) * r.quantity
                    if r.kind == "sell"
                    and r.unit_cost is not None
                    and r.unit_price is not None
                    and r.quantity
                    else None
                ),
                "credits_change": r.credits_change,
                "credits_after": r.credits_after,
                "station": names.station(r.station_id),
            }
            for r in rows
        ],
    }
