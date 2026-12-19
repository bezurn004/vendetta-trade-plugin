"""Response shapes of the API.

They document the JSON in /docs and in the OpenAPI schema, from which the
web UI's TypeScript types are generated (web/src/api/schema.d.ts, checked
in CI). Prices follow the project naming: buy_price is what a station
charges you, sell_price is what it pays you.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class StationRef(BaseModel):
    station_id: int | None
    name: str | None
    location: str | None = Field(description='Sector label as in game, e.g. "Deneb K-5"')


class Health(BaseModel):
    status: str
    version: str
    database: str
    schema_revision: str | None = None
    raw_events: int | None = None


class StationSummary(BaseModel):
    station_id: int
    name: str | None
    location: str
    sector_id: int
    system_id: int
    system_name: str | None
    space: str | None
    station_type: str | None
    faction: str | None
    confirmed_at: str | None
    last_docked_at: str | None
    items_priced: int


class PriceRow(BaseModel):
    item_type_id: int
    item_name: str | None
    station: StationRef
    buy_price: int | None
    buy_observed_at: str | None
    sell_price: int | None
    sell_observed_at: str | None
    sell_source: str | None = Field(description="dock, price_update or best_price")


class StationDetail(StationRef):
    sector_id: int
    system_id: int
    space: str | None
    station_type: str | None
    faction: str | None
    confirmed_at: str | None
    last_docked_at: str | None
    market: list[PriceRow]


class Item(BaseModel):
    item_type_id: int
    item_name: str
    volume_cu: float | None
    priced_at: int = Field(description="Stations with a fresh price for it")


class HistoryPoint(BaseModel):
    observed_at: str
    station: StationRef
    buy_price: int | None
    sell_price: int | None
    source: str = Field(description="dock, price_update or best_price")


class RouteStation(BaseModel):
    station_id: int
    name: str | None
    location: str
    space: str | None
    price_age_hours: float
    price_source: str


class Route(BaseModel):
    item_type_id: int
    item_name: str
    volume_cu: float | None
    buy_at: RouteStation
    sell_at: RouteStation
    buy_price: int
    sell_price: int
    profit_per_unit: int
    profit_per_cu: float
    units: int
    profit_per_hold: int
    capital: int
    jumps: int | None
    systems: int | None = Field(None, description="System hops between the two stations")
    profit_per_jump: float | None


class RouteParamsOut(BaseModel):
    cargo_cu: float
    credits: int | None
    max_jumps: int | None
    max_systems: int | None = None
    max_age_days: float
    allow_grayspace: bool
    allow_serco: bool
    sort: str
    from_station: int | None = Field(None, description="Set by from_station or buy_here")
    types: str | None = None


class RouteGroup(BaseModel):
    item_type_id: int
    item_name: str
    best: Route
    routes: list[Route] = Field(description="All of this item's routes, best first (best included)")


class RoutesResponse(BaseModel):
    params: RouteParamsOut
    routes: list[Route] = Field(description="Best first. With group=item: each item's best route")
    items: list[RouteGroup] | None = Field(None, description="Only with group=item")
    skipped: dict[str, int]


class ProducerRow(BaseModel):
    item_type_id: int
    item_name: str | None
    station: StationRef
    buy_price: int | None
    sell_price: int | None
    class_: str = Field(alias="class", description="produces (cheap), sells, pays a premium, buys")

    model_config = {"populate_by_name": True}


class ShortageList(BaseModel):
    observed_at: str
    items: list[str]


class StockItem(BaseModel):
    inventory_id: int
    item_type_id: int | None
    item_name: str | None
    kind: str | None
    type: Literal["trade_goods", "ores", "gear"] = Field(
        description="trade_goods, ores or gear (ships, weapons, equipment)"
    )
    quantity: int | None
    location: StationRef
    unit_cost: int | None
    sell_price_here: int | None
    best_sell_price: int | None
    best_sell_at: StationRef | None


class StockpileResponse(BaseModel):
    char: str | None
    taken_at: str | None
    reason: str | None = None
    items: list[StockItem]
    totals: dict[str, int]


class LedgerTotals(BaseModel):
    spent_on_buys: int
    earned_from_sales: int
    other_credit_changes: int
    net_credits: int
    realized_profit: int
    sales_with_unknown_cost: int


class LedgerEntry(BaseModel):
    ts: str
    kind: str
    item_type_id: int | None
    item_name: str | None
    quantity: int | None
    unit_price: int | None
    unit_cost: int | None
    profit: int | None
    credits_change: int
    credits_after: int | None
    station: StationRef | None


class LedgerResponse(BaseModel):
    char: str | None
    from_: str | None = Field(alias="from")
    to: str | None
    totals: LedgerTotals
    transactions: list[LedgerEntry]

    model_config = {"populate_by_name": True}


class CargoItem(BaseModel):
    item_type_id: int | None
    item_name: str | None
    quantity: int | None
    unit_cost: int | None
    trade_good: bool = Field(
        description="Goods traded as cargo; false for the ship, weapons and equipment"
    )


class StateResponse(BaseModel):
    char: str | None
    docked: bool = Field(description="Docked at `station`, as far as the recorded events show")
    station: StationRef | None = Field(description="The station of the last docking")
    station_space: str | None = Field(
        description="That station's space: Itani, Serco, UIT or Grayspace"
    )
    docked_at: str | None
    sector_id: int | None = Field(description="Where you are: the station's sector, or the last")
    sector: str | None = Field(description='Sector label, e.g. "Deneb K-5"')
    sector_since: str | None
    credits: int | None
    credits_at: str | None
    ship: str | None
    cargo_max: int | None
    cargo_used: int | None
    cargo: list[CargoItem] = Field(description="Goods in your ship, from the newest inventory")
    inventory_at: str | None
