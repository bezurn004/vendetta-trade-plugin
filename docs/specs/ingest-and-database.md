# Spec: ingest service and database

- **Epic:** trade data capture ([decision 0007](../decisions/0007-trading-first.md))
- **Components:** `backend/src/evo/ingest`, PostgreSQL 16, Alembic migrations
- **Roadmap:** Phase 1, Phase 2 message types
- **Status:** Phase 1 done (0.3.0, tested in game 2026-12-14). Phase 2 types built in 0.4.0, tested in game 2026-12-15, corrected in 0.4.1

## Goal

Receive every plugin message, store it unchanged, and keep the working tables up to date, without ever losing or double-counting a message.

## Ingest service

Built in Phase 1: `backend/src/evo/ingest/`.

- `asyncio` TCP server listening on `0.0.0.0:47700` inside the container. It is published to the host as `127.0.0.1:47700` only, never exposed to the network.
- Validates each line against **Pydantic** models per message type (`evo/models/messages.py`). Phase 1 accepts `hello`, `docked`, `station_snapshot` and `sector_changed`; Phase 2 adds `inventory_snapshot`, `transaction` and `best_price`. Other types get a nack.
- In one database transaction:
  1. Insert into `raw_events`. A unique constraint on `msg_id` makes duplicates a no-op (they are still acked).
  2. Update the working tables.
  3. Commit.
  4. Send the ack.
- If the database fails, no reply is sent and the connection is closed, so the plugin keeps the message and resends it.
- Structured logging: one JSON object per line on stdout (`docker compose logs ingest`). Each connection's close line has counters per message type, duplicates and nacks.
- On start the container runs `alembic upgrade head`, then loads the seed list, then starts the server.

### Checking the seed list against the game

Seed IDs are worked out, not seen ([decision 0009](../decisions/0009-seed-station-ids.md)), so ingest checks them and logs a warning for every difference:

- **Systems** (`hello`): the plugin sends the game's `SystemNames` table. A system whose seed ID is wrong is corrected, and its stations that have not been docked at yet are placed again with the right sector and station IDs. The warning names the right ID so `systems.csv` can be fixed too.
- **Stations** (`docked`): the game's station ID and name are compared with the seed row. A different name is replaced by the game's, and the seed name is kept in `seed_name`. A different ID replaces the seed row (matched by sector, then by name). A station not in the seed list is added.
- **Commodities** (`station_snapshot`): `item_type_id` is filled in from the merch list, matched by name. A commodity not in the seed list is added.

## Database

Schema changes are managed with **Alembic** migrations (`backend/src/evo/db/migrations/`); the tables are also described in `evo/db/schema.py`. All tables key on the game's own IDs ([decision 0006](../decisions/0006-game-ids-as-keys.md)). Names and grid labels (e.g. `Itan J-11`) are shown alongside but are not keys.

Phase 1 tables (migration `0001`):

| Table | Key columns | Notes |
|---|---|---|
| `raw_events` | `msg_id` (unique), `type`, `char`, `protocol_v`, `plugin_version`, `ts`, `received_at`, `message` (JSONB) | The whole message as validated. Append-only: a trigger refuses `UPDATE` and `DELETE`. Everything can be rebuilt from this. |
| `characters` | `char`, `first_seen`, `last_seen` | |
| `systems` | `system_id`, `name`, `space` (Itani / UIT / Serco / Grayspace), `confirmed_at`, `map_x`, `map_y` | Seeded; checked against the game's list on `hello`. `map_x`/`map_y` (migration `0004`) are a rough place on the universe map |
| `sectors` | `sector_id`, `system_id`, `grid`, `monitored_status`, `first_seen`, `last_seen` | Filled in as they are seen |
| `sector_links` | `from_sector_id`, `to_sector_id`, `first_seen`, `last_seen`, `times_seen` | Built from `sector_changed`; the jump graph |
| `stations` | `station_id`, `name`, `sector_id`, `system_id`, `station_type`, `faction`, `faction_id`, `from_seed`, `seed_name`, `confirmed_at`, `last_docked_at` | Seeded, then confirmed by `docked`. `station_type` and `faction` are the seed list's words; `faction_id` is the game's number. |
| `commodities` | `item_name` (key), `item_type_id` (unique), `class`, `volume_cu`, `mass_kg`, `trade_xp`, `from_seed` | Seeded from the wiki; `item_type_id` filled in by the plugin |
| `price_observations` | `station_id`, `item_type_id`, `observed_at`, `buy_price`, `sell_price`, `source` (`dock` / `price_update`), `char`, `msg_id` | One row per item type per snapshot, joining merch and sellable prices. The core time series. |
| `desired_items` | `observed_at`, `rank`, `item_name`, `msg_id` | The shortage list is the same at every station ([api-findings](../api-findings.md#summary-of-patterns), pattern 10), so it is stored once per change, not per station |

Phase 2 tables (migrations `0002` and `0003`):

| Table | Key columns | Notes |
|---|---|---|
| `best_price_observations` | `observed_at`, `system_id`, `station_id`, `item_type_id`, `item_name`, `price`, `quantity`, `total_price`, `char`, `msg_id` | From `best_price`: what another station in the system pays. `price` is per unit (`total_price / quantity`, migration `0003`); rows without `quantity` (plugin 0.4.0) may be stack totals and are left out of `latest_prices`. `item_type_id` is null when neither the plugin nor the commodity list knows the item |
| `transactions` | `char`, `ts`, `kind`, `station_id`, `inventory_id`, `item_type_id`, `item_name`, `quantity`, `unit_price`, `unit_cost`, `credits_change`, `credits_after`, `msg_id` | The ledger. `unit_cost` (what was paid) is filled in on sales |
| `inventory_snapshots` | `char`, `taken_at`, `reason`, `msg_id` | One row per `inventory_snapshot`; the newest per character is the current stockpile |
| `inventory_items` | `snapshot_id`, `inventory_id`, `item_type_id`, `item_name`, `item_kind`, `quantity`, `location_station_id` (null = in the ship), `unit_cost` | The snapshot's items, ships and weapons included |

When a Phase 2 message has an item name but no item type, ingest looks the name up in `commodities`.

Universe map (migration `0004`):

| Table | Key columns | Notes |
|---|---|---|
| `system_links` | `system_a_id`, `system_b_id` (key, `a < b`) | Which systems border each other, seeded from `system_links.csv`. Route system counts use these as well as `sector_links` |

**Views:**

- `latest_prices` (migration `0002`): newest buy and newest sell price per station and item, each with its time; sell prices include `best_price` observations. See [api-and-analysis.md](api-and-analysis.md#latest-prices).
- Producer map and route candidates are worked out in Python (`evo/analysis/`) over `latest_prices`, not as views, so they can be tested with fixed data.
- Later (Phase 4): `price_recovery`, the sell-price series after each large `transaction` sale, to estimate the recovery rate.

## Reference data

Seed `systems`, `system_links`, `stations` and `commodities` from the CSVs in `db-batch/seed/` ([decision 0005](../decisions/0005-seed-folder.md)). They came from the vo-wiki (Station Locations; Trade Goods by Class of Goods) through the spreadsheet prototype: 30 systems, 111 stations and 170 commodities with volume, mass and trade XP. Plugin data then confirms or corrects them, and in-game values win.

Grayspace systems: Bractus, Edras, Helios, Latos, Odia, Pelatus, Sedina, Ukari.

The loader (`evo-seed`, run on every start) only adds rows that are missing; it never overwrites what the game has confirmed. It also fills in a missing map position by system name, and after `hello` corrects a system ID, ingest refills map positions and rebuilds `system_links` from the CSVs. `db-batch/add_ids.py` writes the ID columns into the CSVs.

| CSV | Columns | Notes |
|---|---|---|
| `systems.csv` | `system_id, name, space, map_x, map_y` | Deneb 4, Eo 5 and Verasi 15 were seen in game; the rest follow the game's system order and are checked by `hello`. `map_x` (0-78, left to right) and `map_y` (0-47, top to bottom) place each system on a rough universe map, read off the in-game map by eye: good for drawing a map, not for distances |
| `system_links.csv` | `system_a, system_b` | The 34 system-to-system links on the in-game universe map, by name, one row per pair. Loaded into `system_links` |
| `stations.csv` | `station_id, sector_id, name, system, sector, station_type, faction` | `sector_id` from the formula; `station_id = sector_id * 256 + 1`. The loader recomputes both from the database's system IDs, so a corrected system carries through. `space` was dropped: it comes from the system. |
| `commodities.csv` | `item_name, item_type_id, class, volume_cu, mass_kg, trade_xp` | `item_type_id` is empty until the plugin reports it |

## Spreadsheet price data

Not imported by default ([decision 0004](../decisions/0004-spreadsheet-data.md)). An optional one-off script under `db-batch/` may load rows that pass validation, tagged `source = 'spreadsheet'`.

## Acceptance checks

- Docking at a station creates `raw_events` and `price_observations` rows with no typing.
- Sending the same message twice stores it once and acks both times.
- An invalid message gets a `nack` and is logged.
- Restarting the back end loses nothing.
- Tests (pytest) cover validation, deduplication, ack and nack. CI runs `ruff` and `pytest` on every pull request.

Tests that need a database use `EVO_TEST_DATABASE_URL` and wipe that database, so it must not hold real data. Docker Compose creates a separate `evo_test` database for them: `docker compose exec ingest pytest`.
