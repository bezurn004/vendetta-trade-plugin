"""Database tables (SQLAlchemy Core).

The Alembic migrations in migrations/versions create these tables; keep the
two in step. Every table keys on the game's own IDs (decision 0006).
"""

from __future__ import annotations

from sqlalchemy import (
    BigInteger,
    Boolean,
    Column,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    MetaData,
    PrimaryKeyConstraint,
    Table,
    Text,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB

metadata = MetaData()

# Every message as it arrived. Append-only: never updated or deleted.
raw_events = Table(
    "raw_events",
    metadata,
    Column("id", BigInteger, primary_key=True, autoincrement=True),
    Column("msg_id", Text, nullable=False, unique=True),
    Column("type", Text, nullable=False),
    Column("char", Text, nullable=False),
    Column("protocol_v", Integer, nullable=False),
    Column("plugin_version", Text),
    Column("ts", DateTime(timezone=True), nullable=False),
    Column("received_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
    Column("message", JSONB, nullable=False),
)

characters = Table(
    "characters",
    metadata,
    Column("char", Text, primary_key=True),
    Column("first_seen", DateTime(timezone=True), nullable=False),
    Column("last_seen", DateTime(timezone=True), nullable=False),
)

systems = Table(
    "systems",
    metadata,
    Column("system_id", Integer, primary_key=True, autoincrement=False),
    Column("name", Text, nullable=False, unique=True),
    Column("space", Text),  # Itani, UIT, Serco, Grayspace
    Column("confirmed_at", DateTime(timezone=True)),  # set when the game's list agrees
    # Place on a rough universe map (migration 0004): 0-78 across, 0-47 down,
    # origin top left. From the seed list; for drawing a map, not distances.
    Column("map_x", Integer),
    Column("map_y", Integer),
)

# Which systems border each other (migration 0004), from the seed list.
# Stored once per pair with system_a_id < system_b_id; a jump goes both ways.
system_links = Table(
    "system_links",
    metadata,
    Column("system_a_id", Integer, nullable=False),
    Column("system_b_id", Integer, nullable=False),
    PrimaryKeyConstraint("system_a_id", "system_b_id"),
)

sectors = Table(
    "sectors",
    metadata,
    Column("sector_id", Integer, primary_key=True, autoincrement=False),
    Column("system_id", Integer, nullable=False),
    Column("grid", Text, nullable=False),  # e.g. "K-5"
    Column("monitored_status", Text),
    Column("first_seen", DateTime(timezone=True), nullable=False),
    Column("last_seen", DateTime(timezone=True), nullable=False),
)

sector_links = Table(
    "sector_links",
    metadata,
    Column("from_sector_id", Integer, nullable=False),
    Column("to_sector_id", Integer, nullable=False),
    Column("first_seen", DateTime(timezone=True), nullable=False),
    Column("last_seen", DateTime(timezone=True), nullable=False),
    Column("times_seen", Integer, nullable=False, server_default="1"),
    PrimaryKeyConstraint("from_sector_id", "to_sector_id"),
)

stations = Table(
    "stations",
    metadata,
    Column("station_id", Integer, primary_key=True, autoincrement=False),
    Column("name", Text, nullable=False),
    Column("sector_id", Integer, nullable=False),
    Column("system_id", Integer, nullable=False),
    Column("station_type", Text),  # from the seed list, e.g. "Mining"
    Column("faction", Text),  # from the seed list, e.g. "Itani"
    Column("faction_id", Integer),  # from the game (GetStationFaction)
    Column("from_seed", Boolean, nullable=False, server_default="false"),
    Column("seed_name", Text),  # the seed list's name, kept if the game's differs
    Column("confirmed_at", DateTime(timezone=True)),  # first dock
    Column("last_docked_at", DateTime(timezone=True)),
)

commodities = Table(
    "commodities",
    metadata,
    Column("item_name", Text, primary_key=True),
    Column("item_type_id", BigInteger, unique=True),  # merch itemid; filled in by the plugin
    Column("class", Text),
    Column("volume_cu", Float),
    Column("mass_kg", Float),
    Column("trade_xp", Integer),
    Column("from_seed", Boolean, nullable=False, server_default="false"),
)

# The core time series: one row per item per station snapshot.
price_observations = Table(
    "price_observations",
    metadata,
    Column("id", BigInteger, primary_key=True, autoincrement=True),
    Column("station_id", Integer, ForeignKey("stations.station_id"), nullable=False),
    Column("item_type_id", BigInteger, ForeignKey("commodities.item_type_id"), nullable=False),
    Column("observed_at", DateTime(timezone=True), nullable=False),
    Column("buy_price", Integer),  # what the station charges the player
    Column("sell_price", Integer),  # what the station pays the player
    Column("source", Text, nullable=False),  # dock | price_update
    Column("char", Text, nullable=False),
    Column("msg_id", Text, ForeignKey("raw_events.msg_id"), nullable=False),
    Index("ix_price_obs_station_item_time", "station_id", "item_type_id", "observed_at"),
    Index("ix_price_obs_item_time", "item_type_id", "observed_at"),
)

# The shortage list is the same at every station (api-findings pattern 10),
# so it is stored once per change, not per station.
desired_items = Table(
    "desired_items",
    metadata,
    Column("id", BigInteger, primary_key=True, autoincrement=True),
    Column("observed_at", DateTime(timezone=True), nullable=False),
    Column("rank", Integer, nullable=False),
    Column("item_name", Text, nullable=False),
    Column("msg_id", Text, ForeignKey("raw_events.msg_id"), nullable=False),
    Index("ix_desired_items_time", "observed_at"),
)

# Phase 2 (migration 0002) ---------------------------------------------------

# SYSTEM_BEST_PRICE: other stations' sell prices, seen without docking
# there. item_type_id is null when neither the plugin nor the commodity
# list could name the item type.
best_price_observations = Table(
    "best_price_observations",
    metadata,
    Column("id", BigInteger, primary_key=True, autoincrement=True),
    Column("observed_at", DateTime(timezone=True), nullable=False),
    Column("system_id", Integer),
    Column("station_id", Integer, nullable=False),
    Column("item_type_id", BigInteger),
    Column("item_name", Text),
    Column("price", Integer, nullable=False),  # per unit: what that station pays (a sell_price)
    Column("quantity", Integer),  # stack size the game priced; null before plugin 0.4.1
    Column("total_price", Integer),  # the game's number, for the whole stack
    Column("char", Text, nullable=False),
    Column("msg_id", Text, ForeignKey("raw_events.msg_id"), nullable=False),
    Index("ix_best_price_station_item_time", "station_id", "item_type_id", "observed_at"),
)

# The ledger: one row per trade the plugin worked out.
transactions = Table(
    "transactions",
    metadata,
    Column("id", BigInteger, primary_key=True, autoincrement=True),
    Column("char", Text, nullable=False),
    Column("ts", DateTime(timezone=True), nullable=False),
    Column("kind", Text, nullable=False),  # buy | sell | other
    Column("station_id", Integer),
    Column("inventory_id", BigInteger),
    Column("item_type_id", BigInteger),
    Column("item_name", Text),
    Column("quantity", Integer),
    Column("unit_price", Integer),
    Column("unit_cost", Integer),  # price paid per unit, known for sales
    Column("credits_change", BigInteger, nullable=False),
    Column("credits_after", BigInteger),
    Column("msg_id", Text, ForeignKey("raw_events.msg_id"), nullable=False),
    Index("ix_transactions_char_ts", "char", "ts"),
)

# One row per inventory_snapshot message; its items are below. The newest
# snapshot per character is the current stockpile.
inventory_snapshots = Table(
    "inventory_snapshots",
    metadata,
    Column("id", BigInteger, primary_key=True, autoincrement=True),
    Column("char", Text, nullable=False),
    Column("taken_at", DateTime(timezone=True), nullable=False),
    Column("reason", Text, nullable=False),  # login | dock | sync
    Column("msg_id", Text, ForeignKey("raw_events.msg_id"), nullable=False),
    Index("ix_inventory_snapshots_char_time", "char", "taken_at"),
)

inventory_items = Table(
    "inventory_items",
    metadata,
    Column("id", BigInteger, primary_key=True, autoincrement=True),
    Column(
        "snapshot_id",
        BigInteger,
        ForeignKey("inventory_snapshots.id", ondelete="CASCADE"),
        nullable=False,
    ),
    Column("inventory_id", BigInteger, nullable=False),
    Column("item_type_id", BigInteger),
    Column("item_name", Text),
    Column("item_kind", Text),  # the game's type, e.g. "commodities"
    Column("quantity", Integer),
    Column("location_station_id", Integer),  # null = in the ship
    Column("unit_cost", Integer),
    Index("ix_inventory_items_snapshot", "snapshot_id"),
)

# Views. Kept in their own MetaData so Alembic does not try to create them
# as tables; migration 0002 creates them.
views = MetaData()

latest_prices = Table(
    "latest_prices",
    views,
    Column("station_id", Integer),
    Column("item_type_id", BigInteger),
    Column("buy_price", Integer),
    Column("buy_observed_at", DateTime(timezone=True)),
    Column("sell_price", Integer),
    Column("sell_observed_at", DateTime(timezone=True)),
    Column("sell_source", Text),  # dock | price_update | best_price
)
