"""The API service (Phase 2): read-only endpoints over the database.

Run with `evo-api` (uvicorn on API_HOST:API_PORT, 0.0.0.0:8000 in the
container, published as 127.0.0.1:8000). Interactive docs are at /docs.
The ingest service owns the schema: it runs the migrations, and this
service only reads.
"""

from __future__ import annotations

import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from typing import Annotated, Literal

from fastapi import Depends, FastAPI, HTTPException, Query, Request, WebSocket
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import desc, func, or_, select, text
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine, create_async_engine

from evo import __version__, config
from evo.analysis import markets, routes
from evo.api import models
from evo.api.live import LiveHub
from evo.data import (
    Names,
    UnknownItem,
    default_char,
    last_cargo_max,
    last_event,
    ledger_data,
    load_links,
    load_quotes,
    load_system_links,
    stockpile_data,
)
from evo.db.schema import (
    best_price_observations,
    desired_items,
    inventory_items,
    inventory_snapshots,
    latest_prices,
    price_observations,
    raw_events,
    stations,
    transactions,
)

DEFAULT_MAX_AGE_DAYS = 7.0
# rank_routes limit when grouping: every route, so each item keeps all of its own.
ALL_ROUTES = 100_000


def create_app(engine: AsyncEngine | None = None) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        own = engine is None
        app.state.engine = engine or create_async_engine(config.database_url(), pool_pre_ping=True)
        app.state.live = LiveHub(_url(app.state.engine))
        yield
        await app.state.live.close()
        if own:
            await app.state.engine.dispose()

    app = FastAPI(
        title="EVO API",
        version=__version__,
        description="Prices, trade routes, stockpile and ledger from your Vendetta Online "
        "play. buy_price is what a station charges you; sell_price is what it pays you.",
        lifespan=lifespan,
    )
    if engine is not None:
        app.state.engine = engine  # tests call the app without running lifespan
        app.state.live = LiveHub(_url(engine))

    @app.exception_handler(UnknownItem)
    async def unknown_item(_request: Request, exc: UnknownItem):
        return JSONResponse({"detail": str(exc)}, status_code=404)

    _add_routes(app)
    _add_web(app)
    return app


def _add_web(app: FastAPI) -> None:
    """Serve the web UI built into web/dist (the Docker image builds it).

    The app uses hash URLs (/#/routes?...), so its pages never clash with
    the API's own paths and only / and /assets are needed here.
    """
    web = config.web_dir()
    index = web / "index.html"

    @app.get("/", include_in_schema=False)
    async def home():
        if index.is_file():
            return FileResponse(index, headers={"Cache-Control": "no-cache"})
        return HTMLResponse(
            "<p>EVO API. The web UI is not built into this image; "
            'see <a href="/docs">/docs</a> for the API.</p>'
        )

    if (web / "assets").is_dir():
        app.mount("/assets", StaticFiles(directory=web / "assets"), name="assets")


def _url(engine: AsyncEngine) -> str:
    return engine.url.render_as_string(hide_password=False)


async def _whereabouts(conn: AsyncConnection, char: str | None):
    """Newest dock and sector change, whether you are docked, and your sector."""
    docked = await last_event(conn, char, "docked")
    moved = await last_event(conn, char, "sector_changed")
    dp = docked.message["payload"] if docked else {}
    mp = moved.message["payload"] if moved else {}
    is_docked = docked is not None and (
        moved is None or (moved.ts, moved.id) < (docked.ts, docked.id)
    )
    if is_docked or moved is None:
        sector_id, sector_since = dp.get("sector_id"), docked.ts if docked else None
    else:
        sector_id, sector_since = mp.get("to_sector_id"), moved.ts
    return docked, moved, is_docked, sector_id, sector_since


async def _conn(request: Request) -> AsyncIterator[AsyncConnection]:
    async with request.app.state.engine.connect() as conn:
        yield conn


Conn = Annotated[AsyncConnection, Depends(_conn)]
MaxAge = Annotated[float, Query(gt=0, description="Ignore prices older than this many days")]


def _now() -> datetime:
    return datetime.now(UTC)


def _iso(t: datetime | None) -> str | None:
    return t.isoformat() if t else None


def _add_routes(app: FastAPI) -> None:
    @app.get("/health", tags=["service"])
    async def health(request: Request) -> models.Health:
        """Whether the API is up and the database reachable."""
        try:
            async with request.app.state.engine.connect() as conn:
                revision = (
                    await conn.execute(text("SELECT version_num FROM alembic_version"))
                ).scalar()
                events = (await conn.execute(select(func.count()).select_from(raw_events))).scalar()
        except Exception as exc:  # noqa: BLE001 - reported, not raised
            return {"status": "degraded", "version": __version__, "database": f"error: {exc}"}
        return {
            "status": "ok",
            "version": __version__,
            "database": "ok",
            "schema_revision": revision,
            "raw_events": events,
        }

    @app.websocket("/live")
    async def live(ws: WebSocket) -> None:
        """Short events as ingest stores data, so the web UI knows what to refresh."""
        await ws.app.state.live.serve(ws)

    @app.get("/state", tags=["you"])
    async def state(conn: Conn, char: str | None = None) -> models.StateResponse:
        """Where you are, your credits and what your ship carries, from the newest events."""
        char = await default_char(conn, char)
        names = await Names(conn).load()
        docked, _, is_docked, sector_id, sector_since = await _whereabouts(conn, char)
        dp = docked.message["payload"] if docked else {}

        credits, credits_at = dp.get("credits"), docked.ts if docked else None
        trade = (
            await conn.execute(
                select(transactions.c.credits_after, transactions.c.ts)
                .where(transactions.c.char == char, transactions.c.credits_after.is_not(None))
                .order_by(desc(transactions.c.ts), desc(transactions.c.id))
                .limit(1)
            )
        ).first()
        if trade is not None and (credits_at is None or trade.ts >= credits_at):
            credits, credits_at = trade.credits_after, trade.ts

        snap = (
            await conn.execute(
                select(inventory_snapshots)
                .where(inventory_snapshots.c.char == char)
                .order_by(desc(inventory_snapshots.c.taken_at), desc(inventory_snapshots.c.id))
                .limit(1)
            )
        ).first()
        cargo = []
        if snap is not None:
            rows = (
                await conn.execute(
                    select(inventory_items).where(
                        inventory_items.c.snapshot_id == snap.id,
                        inventory_items.c.location_station_id.is_(None),
                        inventory_items.c.item_kind.is_distinct_from("ship"),
                    )
                )
            ).all()
            cargo = [
                {
                    "item_type_id": r.item_type_id,
                    "item_name": r.item_name or names.item_name(r.item_type_id),
                    "quantity": r.quantity,
                    "unit_cost": r.unit_cost,
                    "trade_good": names.is_trade_good(r.item_type_id),
                }
                for r in rows
            ]
            cargo.sort(key=lambda c: c["item_name"] or "")
        return {
            "char": char,
            "docked": is_docked,
            "station": names.station(dp.get("station_id")),
            "station_space": names.space(dp.get("station_id")),
            "docked_at": _iso(docked.ts) if docked else None,
            "sector_id": sector_id,
            "sector": names.sector_label(sector_id),
            "sector_since": _iso(sector_since),
            "credits": credits,
            "credits_at": _iso(credits_at),
            "ship": dp.get("ship"),
            "cargo_max": dp.get("cargo_max"),
            "cargo_used": dp.get("cargo_used"),
            "cargo": cargo,
            "inventory_at": _iso(snap.taken_at) if snap else None,
        }

    # Stations ------------------------------------------------------------

    @app.get("/stations", tags=["stations"])
    async def list_stations(
        conn: Conn, confirmed: bool | None = None
    ) -> list[models.StationSummary]:
        """Every known station. confirmed=true: only stations you have docked at."""
        names = await Names(conn).load()
        q = select(stations).order_by(stations.c.system_id, stations.c.sector_id)
        if confirmed is True:
            q = q.where(stations.c.confirmed_at.is_not(None))
        elif confirmed is False:
            q = q.where(stations.c.confirmed_at.is_(None))
        counts = dict(
            (
                await conn.execute(
                    select(latest_prices.c.station_id, func.count()).group_by(
                        latest_prices.c.station_id
                    )
                )
            ).all()
        )
        out = []
        for r in (await conn.execute(q)).all():
            s = names.stations[r.station_id]
            out.append(
                {
                    "station_id": r.station_id,
                    "name": r.name,
                    "location": s.label,
                    "sector_id": r.sector_id,
                    "system_id": r.system_id,
                    "system_name": names.system_names.get(r.system_id),
                    "space": s.space,
                    "station_type": r.station_type,
                    "faction": r.faction,
                    "confirmed_at": _iso(r.confirmed_at),
                    "last_docked_at": _iso(r.last_docked_at),
                    "items_priced": counts.get(r.station_id, 0),
                }
            )
        return out

    @app.get("/stations/{station_id}", tags=["stations"])
    async def station_detail(station_id: int, conn: Conn) -> models.StationDetail:
        """One station, with the latest price of every item seen there."""
        names = await Names(conn).load()
        row = (
            await conn.execute(select(stations).where(stations.c.station_id == station_id))
        ).first()
        if row is None:
            raise HTTPException(404, f"no station {station_id}")
        market = [
            _price_row(r, names)
            for r in (
                await conn.execute(
                    select(latest_prices).where(latest_prices.c.station_id == station_id)
                )
            ).all()
        ]
        market.sort(key=lambda m: m["item_name"] or "")
        return {
            **names.station(station_id),
            "sector_id": row.sector_id,
            "system_id": row.system_id,
            "space": names.stations[station_id].space,
            "station_type": row.station_type,
            "faction": row.faction,
            "confirmed_at": _iso(row.confirmed_at),
            "last_docked_at": _iso(row.last_docked_at),
            "market": market,
        }

    # Prices ----------------------------------------------------------------

    @app.get("/prices/latest", tags=["prices"])
    async def prices_latest(
        conn: Conn,
        station: int | None = None,
        item: Annotated[str | None, Query(description="Item type ID or name")] = None,
        max_age_days: MaxAge = DEFAULT_MAX_AGE_DAYS,
    ) -> list[models.PriceRow]:
        """The newest buy and sell price per station and item."""
        names = await Names(conn).load()
        since = _now() - timedelta(days=max_age_days)
        q = select(latest_prices).where(
            or_(latest_prices.c.buy_observed_at >= since, latest_prices.c.sell_observed_at >= since)
        )
        if station is not None:
            q = q.where(latest_prices.c.station_id == station)
        if item is not None:
            q = q.where(latest_prices.c.item_type_id == names.item_id(item))
        out = [_price_row(r, names, since) for r in (await conn.execute(q)).all()]
        out.sort(key=lambda m: (m["item_name"] or "", m["station"]["name"] or ""))
        return out

    @app.get("/items", tags=["prices"])
    async def list_items(
        conn: Conn,
        max_age_days: MaxAge = DEFAULT_MAX_AGE_DAYS,
        priced: Annotated[
            bool, Query(description="Only items with a fresh price somewhere")
        ] = False,
    ) -> list[models.Item]:
        """Commodities with a known item type, and how many stations have a price for each."""
        names = await Names(conn).load()
        since = _now() - timedelta(days=max_age_days)
        lp = latest_prices
        counts = dict(
            (
                await conn.execute(
                    select(lp.c.item_type_id, func.count())
                    .where(or_(lp.c.buy_observed_at >= since, lp.c.sell_observed_at >= since))
                    .group_by(lp.c.item_type_id)
                )
            ).all()
        )
        out = [
            {
                "item_type_id": i.item_type_id,
                "item_name": i.name,
                "volume_cu": i.volume_cu,
                "priced_at": counts.get(i.item_type_id, 0),
            }
            for i in names.items.values()
            if not priced or counts.get(i.item_type_id)
        ]
        out.sort(key=lambda r: r["item_name"].lower())
        return out

    @app.get("/prices/history", tags=["prices"])
    async def prices_history(
        conn: Conn,
        item: Annotated[str, Query(description="Item type ID or name")],
        station: int | None = None,
        max_age_days: Annotated[float, Query(gt=0)] = 90.0,
    ) -> list[models.HistoryPoint]:
        """Every price seen for an item, oldest first, for charts."""
        names = await Names(conn).load()
        item_type_id = names.item_id(item)
        since = _now() - timedelta(days=max_age_days)
        po = price_observations
        q = select(po).where(po.c.item_type_id == item_type_id, po.c.observed_at >= since)
        bp = best_price_observations
        qb = select(bp).where(
            bp.c.item_type_id == item_type_id,
            bp.c.observed_at >= since,
            bp.c.quantity.is_not(None),  # 0.4.0 rows may be stack totals
        )
        if station is not None:
            q = q.where(po.c.station_id == station)
            qb = qb.where(bp.c.station_id == station)
        out = [
            {
                "observed_at": _iso(r.observed_at),
                "station": names.station(r.station_id),
                "buy_price": r.buy_price,
                "sell_price": r.sell_price,
                "source": r.source,
            }
            for r in (await conn.execute(q)).all()
        ] + [
            {
                "observed_at": _iso(r.observed_at),
                "station": names.station(r.station_id),
                "buy_price": None,
                "sell_price": r.price,
                "source": "best_price",
            }
            for r in (await conn.execute(qb)).all()
        ]
        out.sort(key=lambda r: r["observed_at"])
        return out

    # Analysis --------------------------------------------------------------

    @app.get("/routes", tags=["analysis"])
    async def get_routes(
        conn: Conn,
        cargo_cu: Annotated[
            float | None,
            Query(gt=0, description="Cargo space in cu. Default: your ship at the last dock"),
        ] = None,
        credits: Annotated[
            int | None, Query(ge=0, description="Credits to spend. Default: no limit")
        ] = None,
        max_jumps: Annotated[
            int | None,
            Query(ge=0, description="Only routes with a recorded path of at most this many jumps"),
        ] = None,
        max_systems: Annotated[
            int | None,
            Query(
                ge=0,
                description="System hops (recorded jumps). With near_sector: both stations "
                "within this many systems of it; without: between the two stations",
            ),
        ] = None,
        near_sector: Annotated[
            int | None, Query(description="Where you are, for max_systems")
        ] = None,
        max_age_days: MaxAge = DEFAULT_MAX_AGE_DAYS,
        allow_grayspace: bool = False,
        allow_serco: bool = False,
        from_station: int | None = None,
        to_station: int | None = None,
        sort: Annotated[str, Query(pattern="^(hold|unit|cu|jump)$")] = "hold",
        limit: Annotated[
            int, Query(ge=1, le=500, description="Routes to return; with group=item, items")
        ] = 20,
        this_system: Annotated[
            bool,
            Query(description="Only stations in the system you are in (the in-game -l flag)"),
        ] = False,
        buy_here: Annotated[
            bool,
            Query(description="Only goods bought at the station you are docked at (-bl)"),
        ] = False,
        types: Annotated[
            str | None,
            Query(
                pattern="^(tg|or|sc)(,(tg|or|sc))*$",
                description="Item types, as the in-game -t flag: tg (trade goods), or (ores), "
                "sc (ship components). Default: every type",
            ),
        ] = None,
        group: Annotated[
            Literal["item"] | None,
            Query(
                description="item: one group per item, items ranked by their best route; "
                "within an item, by profit, then nearest buy station, then nearest sell station"
            ),
        ] = None,
        char: str | None = None,
    ) -> models.RoutesResponse:
        """Ranked trades: buy at one station, sell at another, best first."""
        if cargo_cu is None:
            cargo_cu = await last_cargo_max(conn, await default_char(conn, char))
            if not cargo_cu:
                raise HTTPException(
                    422, "cargo_cu is needed: no docking with a known cargo size is recorded yet"
                )
        names = await Names(conn).load()
        now = _now()
        since = now - timedelta(days=max_age_days)
        buys, sells = await load_quotes(conn, since)
        if types:
            kinds = set(types.split(","))
            buys = [q for q in buys if names.command_type(q.item_type_id) in kinds]
            sells = [q for q in sells if names.command_type(q.item_type_id) in kinds]
        if this_system or buy_here:
            docked, _, is_docked, here_sector, _ = await _whereabouts(
                conn, await default_char(conn, char)
            )
            if this_system:
                if here_sector is None:
                    raise HTTPException(422, "this_system needs your position: dock or jump once")
                near_sector, max_systems = here_sector, 0
            if buy_here:
                if not is_docked:
                    raise HTTPException(422, "buy_here needs you docked at a station")
                from_station = docked.message["payload"].get("station_id")
        links = await load_links(conn)
        sys_links = await load_system_links(conn)
        params = routes.RouteParams(
            cargo_cu=cargo_cu,
            credits=credits,
            max_jumps=max_jumps,
            max_systems=max_systems,
            near_sector=near_sector,
            allow_grayspace=allow_grayspace,
            allow_serco=allow_serco,
            from_station=from_station,
            to_station=to_station,
            sort=sort,
            limit=ALL_ROUTES if group else limit,
        )
        ranked, skipped = routes.rank_routes(
            buys, sells, names.items, names.stations, links, params, now, sys_links
        )
        groups = None
        if group == "item":
            here = near_sector
            if here is None:
                here = (await _whereabouts(conn, await default_char(conn, char)))[3]
            groups = routes.group_by_item(ranked, links, sort, here, sys_links)[:limit]
            ranked = [g.best for g in groups]
        return {
            "params": {
                "cargo_cu": cargo_cu,
                "credits": credits,
                "max_jumps": max_jumps,
                "max_systems": max_systems,
                "max_age_days": max_age_days,
                "allow_grayspace": allow_grayspace,
                "allow_serco": allow_serco,
                "sort": sort,
                "from_station": from_station,
                "types": types,
            },
            "routes": [r.as_dict() for r in ranked],
            "items": None
            if groups is None
            else [
                {
                    "item_type_id": g.item.item_type_id,
                    "item_name": g.item.name,
                    "best": g.best.as_dict(),
                    "routes": [r.as_dict() for r in g.routes],
                }
                for g in groups
            ],
            "skipped": skipped,
        }

    @app.get("/producer-map", tags=["analysis"])
    async def producer_map(
        conn: Conn,
        max_age_days: MaxAge = DEFAULT_MAX_AGE_DAYS,
        item: Annotated[str | None, Query(description="Item type ID or name")] = None,
    ) -> list[models.ProducerRow]:
        """Which stations make an item cheaply, and which pay well for it."""
        names = await Names(conn).load()
        since = _now() - timedelta(days=max_age_days)
        q = select(latest_prices)
        if item is not None:
            q = q.where(latest_prices.c.item_type_id == names.item_id(item))
        rows = []
        for r in (await conn.execute(q)).all():
            buy = r.buy_price if r.buy_observed_at and r.buy_observed_at >= since else None
            sell = r.sell_price if r.sell_observed_at and r.sell_observed_at >= since else None
            if buy or sell:
                rows.append(markets.MarketRow(r.station_id, r.item_type_id, buy, sell))
        out = [
            {
                "item_type_id": row.item_type_id,
                "item_name": names.item_name(row.item_type_id),
                "station": names.station(row.station_id),
                "buy_price": row.buy_price,
                "sell_price": row.sell_price,
                "class": cls,
            }
            for row, cls in markets.classify(rows)
        ]
        out.sort(key=lambda m: (m["item_name"] or "", m["station"]["name"] or ""))
        return out

    @app.get("/shortages", tags=["analysis"])
    async def shortages(
        conn: Conn, max_age_days: MaxAge = DEFAULT_MAX_AGE_DAYS
    ) -> list[models.ShortageList]:
        """The stations' "reserves running low" lists, newest first."""
        since = _now() - timedelta(days=max_age_days)
        rows = (
            await conn.execute(
                select(desired_items)
                .where(desired_items.c.observed_at >= since)
                .order_by(desc(desired_items.c.observed_at), desired_items.c.rank)
            )
        ).all()
        lists: dict[datetime, list[str]] = {}
        for r in rows:
            lists.setdefault(r.observed_at, []).append(r.item_name)
        return [{"observed_at": _iso(t), "items": items} for t, items in lists.items()]

    # Your goods and trades -------------------------------------------------

    @app.get("/stockpile", tags=["you"])
    async def stockpile(
        conn: Conn,
        char: str | None = None,
        max_age_days: MaxAge = DEFAULT_MAX_AGE_DAYS,
    ) -> models.StockpileResponse:
        """What you own and where, from the newest inventory snapshot, with its value."""
        char = await default_char(conn, char)
        return await stockpile_data(conn, char, max_age_days)

    @app.get("/ledger", tags=["you"])
    async def ledger(
        conn: Conn,
        char: str | None = None,
        from_: Annotated[datetime | None, Query(alias="from")] = None,
        to: datetime | None = None,
    ) -> models.LedgerResponse:
        """Your trades in a time range, with credits spent, earned and profit."""
        char = await default_char(conn, char)
        return await ledger_data(conn, char, from_, to)


def _price_row(r, names: Names, since: datetime | None = None) -> dict:
    def fresh(t: datetime | None) -> bool:
        return t is not None and (since is None or t >= since)

    buy_ok, sell_ok = fresh(r.buy_observed_at), fresh(r.sell_observed_at)
    return {
        "item_type_id": r.item_type_id,
        "item_name": names.item_name(r.item_type_id),
        "station": names.station(r.station_id),
        "buy_price": r.buy_price if buy_ok else None,
        "buy_observed_at": _iso(r.buy_observed_at) if buy_ok else None,
        "sell_price": r.sell_price if sell_ok else None,
        "sell_observed_at": _iso(r.sell_observed_at) if sell_ok else None,
        "sell_source": r.sell_source if sell_ok else None,
    }


app = create_app()


def main() -> None:
    import uvicorn

    uvicorn.run(
        "evo.api.app:app",
        host=os.environ.get("API_HOST", "0.0.0.0"),
        port=int(os.environ.get("API_PORT", "8000")),
        log_level="info",
    )
