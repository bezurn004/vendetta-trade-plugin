"""Pydantic models for protocol v1 (docs/protocol.md).

Phase 1 types: hello, docked, station_snapshot, sector_changed.
Phase 2 types: transaction, inventory_snapshot, best_price.
Protocol v2 (Phase 3) adds query: a question from a /evo command,
answered on the connection and never stored. Events stay valid as v1.
Any other type gets a nack.
"""

from __future__ import annotations

from typing import Annotated, Any, Literal

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, TypeAdapter

SUPPORTED_VERSIONS = (1, 2)
QUERY_MIN_VERSION = 2


def _list_or_empty(value: Any) -> Any:
    # The plugin's Lua JSON encoder cannot tell an empty array from an empty
    # object, so an empty list arrives as {}.
    if isinstance(value, dict) and not value:
        return []
    return value


LuaList = BeforeValidator(_list_or_empty)


class _Model(BaseModel):
    # Extra fields are kept, so a newer plugin can add fields without a nack.
    model_config = ConfigDict(extra="allow")


class SystemName(_Model):
    system_id: int
    name: str


class HelloPayload(_Model):
    plugin_version: str
    game_version: str | None = None
    # The game's SystemNames table, used to check the seed list's system IDs.
    systems: Annotated[list[SystemName], LuaList] = Field(default_factory=list)


class DockedPayload(_Model):
    station_id: int
    station_name: str
    sector_id: int
    system_id: int
    faction: int | None = None
    station_type: int | str | None = None
    credits: int | None = None
    ship: str | None = None
    cargo_max: int | None = None
    cargo_used: int | None = None


class MerchItem(_Model):
    item_type_id: int
    name: str
    buy_price: int
    volume: float | None = None
    mass: float | None = None
    sortgroup: str | None = None


class SellableItem(_Model):
    inventory_id: int
    item_type_id: int
    name: str
    sell_price: int
    quantity: int | None = None
    location: int | None = None  # 0 = in the ship, else the station ID
    unit_cost: int | None = None


class StationSnapshotPayload(_Model):
    station_id: int
    reason: Literal["dock", "price_update"] = "dock"
    merch: Annotated[list[MerchItem], LuaList] = Field(default_factory=list)
    sellable: Annotated[list[SellableItem], LuaList] = Field(default_factory=list)
    desired: Annotated[list[str], LuaList] = Field(default_factory=list)


class SectorChangedPayload(_Model):
    from_sector_id: int | None = None
    to_sector_id: int
    system_id: int
    monitored_status: str | int | None = None


class TransactionPayload(_Model):
    # Built by the plugin from an INVENTORY_* event plus the change in
    # credits (api-findings pattern 8). Fields it could not work out are
    # left out, so only kind and credits_change are required.
    kind: Literal["buy", "sell", "other"]
    credits_change: int
    credits_after: int | None = None
    inventory_id: int | None = None
    item_type_id: int | None = None
    item_name: str | None = None
    quantity: int | None = None
    unit_price: int | None = None
    unit_cost: int | None = None  # what the player paid per unit, for sales
    station_id: int | None = None


class InventoryItem(_Model):
    inventory_id: int
    item_type_id: int | None = None
    name: str | None = None
    quantity: int | None = None
    location: int | None = None  # 0 = in the ship, else the station ID
    unit_cost: int | None = None
    type: str | None = None  # "commodities", "ship", ... when the game says


class InventorySnapshotPayload(_Model):
    reason: Literal["login", "dock", "sync"] = "sync"
    items: Annotated[list[InventoryItem], LuaList] = Field(default_factory=list)


class BestPricePayload(_Model):
    # SYSTEM_BEST_PRICE: the best price in the current system for an item
    # in the ship. location_id is the game's sectorid * 100 + n; the plugin
    # converts it to station_id (api-findings pattern 3).
    price: int  # GUESS (Phase 2): for the whole stack in the ship, not one unit
    station_id: int
    quantity: int | None = None  # the stack's size, from plugin 0.4.1
    location_id: int | None = None
    inventory_id: int | None = None
    item_type_id: int | None = None
    item_name: str | None = None
    system_id: int | None = None


class _Envelope(_Model):
    v: int
    id: Annotated[str, Field(min_length=1, max_length=100)]
    ts: int
    char: Annotated[str, Field(min_length=1, max_length=100)]
    plugin: str | None = None


class Hello(_Envelope):
    type: Literal["hello"]
    payload: HelloPayload


class Docked(_Envelope):
    type: Literal["docked"]
    payload: DockedPayload


class StationSnapshot(_Envelope):
    type: Literal["station_snapshot"]
    payload: StationSnapshotPayload


class SectorChanged(_Envelope):
    type: Literal["sector_changed"]
    payload: SectorChangedPayload


class Transaction(_Envelope):
    type: Literal["transaction"]
    payload: TransactionPayload


class InventorySnapshot(_Envelope):
    type: Literal["inventory_snapshot"]
    payload: InventorySnapshotPayload


class BestPrice(_Envelope):
    type: Literal["best_price"]
    payload: BestPricePayload


Message = Annotated[
    Hello | Docked | StationSnapshot | SectorChanged | Transaction | InventorySnapshot | BestPrice,
    Field(discriminator="type"),
]
message_adapter: TypeAdapter[Message] = TypeAdapter(Message)


class HeldItem(_Model):
    item_type_id: int | None = None
    name: str | None = None
    quantity: int | None = None
    unit_cost: int | None = None
    location: int | None = None  # 0 = in the ship, else the station ID


class QueryContext(_Model):
    """Where the player is and what they carry, as the plugin sees it now."""

    docked: bool = False
    station_id: int | None = None
    sector_id: int | None = None
    credits: int | None = None
    cargo_max: int | None = None
    cargo_used: int | None = None
    held: Annotated[list[HeldItem], LuaList] = Field(default_factory=list)
    max_price_age_days: float | None = None
    allow_grayspace: bool = False
    allow_serco: bool = False


class QueryPayload(_Model):
    name: Annotated[str, Field(min_length=1, max_length=40)]
    args: Annotated[list[str], LuaList] = Field(default_factory=list)
    context: QueryContext = Field(default_factory=QueryContext)


class Query(_Envelope):
    type: Literal["query"]
    payload: QueryPayload


query_adapter: TypeAdapter[Query] = TypeAdapter(Query)


class MessageError(ValueError):
    """A line that cannot be accepted. msg_id is set when the line had one."""

    def __init__(self, reason: str, msg_id: str | None = None):
        super().__init__(reason)
        self.reason = reason
        self.msg_id = msg_id


def parse_message(data: Any) -> Message | Query:
    """Validate one decoded JSON line. Raises MessageError."""
    if not isinstance(data, dict):
        raise MessageError("message is not a JSON object")
    msg_id = data.get("id") if isinstance(data.get("id"), str) else None
    if data.get("v") not in SUPPORTED_VERSIONS:
        raise MessageError(f"unsupported protocol version: {data.get('v')!r}", msg_id)
    try:
        if data.get("type") == "query":
            if data["v"] < QUERY_MIN_VERSION:
                raise MessageError("query needs protocol v2", msg_id)
            return query_adapter.validate_python(data)
        return message_adapter.validate_python(data)
    except ValueError as exc:
        first = exc.errors()[0] if hasattr(exc, "errors") else None
        if first:
            where = ".".join(str(p) for p in first["loc"])
            reason = f"{where}: {first['msg']}"
        else:
            reason = str(exc)
        raise MessageError(reason, msg_id) from exc
