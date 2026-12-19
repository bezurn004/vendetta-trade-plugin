# Spec: trade data capture (plugin)

- **Epic:** trade data capture ([decision 0007](../decisions/0007-trading-first.md))
- **Component:** Lua plugin, `plugins/EVO`
- **Roadmap:** Phase 0 (prove the API), Phase 1 (send core messages), Phase 2 (ledger and inventory messages)
- **Status:** Phase 1 done (plugin 0.3.0, tested in game 2026-12-14). Phase 2 built in 0.4.0, tested in game 2026-12-15, corrected in 0.4.1

## Goal

Record market and cargo data automatically while the player plays. Docking at a station should be enough to record its market. The plugin observes and records only; it never buys, sells or flies for the player. (Plotting and player-started trades belong to the separate [assisted-trading epic](../epics/assisted-trading/README.md), [decision 0015](../decisions/0015-assisted-trading.md).)

## Starting point

The v0.1.0 skeleton has:

- the `/evo` command
- a settings window
- settings stored with `gkini` (in `config.ini`)
- `GUESS` markers for API behaviour the docs do not confirm

Keep these conventions.

## Constraints

- **Lua 5.1** sandbox. Globals must be created with `declare()`.
- **No built-in JSON library.** Bundle a small, GPL-compatible pure-Lua JSON encoder, or write a minimal one. Only *encoding* of tables of strings, numbers, booleans and arrays is needed.
- **`TCPSocket` is non-blocking.**
  - `Connect` returns immediately; success or failure arrives through the write handler.
  - `Send` may send only part of a string.
  - The plugin must keep its own send buffer and use `SetWriteHandler` and `SetReadHandler` callbacks.
  - The community's `tcpsock.lua` line-protocol wrapper is a useful reference.
- The game must never freeze or throw errors because the back end is down. All socket code must be wrapped in `pcall`, and connection failures must be quiet: one chat line, not a flood.

## Data to capture

| Data | Trigger | API (from the Vendetta Lua wiki) | Status |
|---|---|---|---|
| Station identity | `ENTERED_STATION` | `GetCurrentStationID`, `GetStationName`, `GetSectorIDOfStation`, `GetStationFaction`, `GetStationType`, `LocationStr`, `GetCurrentSystemid` | Verify |
| What the station sells and at what price (`buy_price`) | `ENTERED_STATION`, `STATION_UPDATE_PRICE` | `GetNumStationMerch`, `GetStationMerchInfo(i)`, which returns name, price, volume, mass, type and itemid | Verify that commodities are included and prices are per unit |
| What the station pays for owned items (`sell_price`) | `ENTERED_STATION`, `STATION_UPDATE_PRICE` | `StationSellableInventoryPairs`, `GetStationSellableInventoryPriceByID(itemid, qty)` | Verify whether stored items count, or only cargo |
| Shortage list ("reserves running low") | `ENTERED_STATION`, `STATION_UPDATE_DESIREDITEMS` | `GetNumStationDesiredItems`, `GetStationDesiredItem(i)` | Verify |
| Best sale price in the system for cargo (jettison-screen data) | `SYSTEM_BEST_PRICE` (args: itemid, price, station location ID, per the wiki) | `GetBestPriceInfoOfItem(item)` | Verify |
| Trades for the ledger | `TRANSACTION_COMPLETED`, `INVENTORY_ADD/UPDATE/REMOVE` | `GetInventoryItemInfo`, `GetInventoryItemUnitCost`, `GetMoney` | Verify that event payloads let us work out quantity and price |
| Full inventory at all stations (replaces manual reconciliation) | On login, on dock, and on `/evo sync` | `PlayerInventoryPairs`, `GetInventoryItemLocation`, `GetInventoryItemQuantity` | Verify |
| Credits | Dock and transactions | `GetMoney` | Likely fine |
| Ship and cargo capacity | Dock, `SHIP_CHANGED` | `GetActiveShipName`, `GetActiveShipMaxCargo`, `GetActiveShipCargoCount` | Likely fine |
| Sector map (which sectors connect, for jump counting) | `SECTOR_CHANGED` | `GetCurrentSectorid`, `SplitSectorID`, `GetSystemID` | Record each consecutive pair of sectors as an edge |
| Sector security | `SECTOR_CHANGED` | `GetSectorMonitoredStatus`, `GetSectorAlignment` | Verify |

Every row marked **Verify** must be confirmed in game during Phase 0. Record the findings in `docs/api-findings.md`.

### What Phase 0 found

Round 1 and round 2 results are in [api-findings.md](../api-findings.md#summary-of-patterns). The points that shape capture:

- **Station IDs** are `sectorid * 256 + n`; every station seen has `n` = 1. The game names every possible station ID, so real stations come from the seed list ([decision 0009](../decisions/0009-seed-station-ids.md)). **Sector IDs** are `(systemid - 1) * 256 + (row - 1) * 16 + column`. Names come from `ShortLocationStr` (`Deneb K-5`) and `SystemNames`.
- **Best-price locations** (`SYSTEM_BEST_PRICE`, `GetBestPriceInfoOfItem`) are `sectorid * 100 + n`. The plugin converts them to station IDs before sending `best_price`.
- **Item IDs:** merch `itemid` is an item type ID, the same at every station. Inventory IDs (sellable items, `INVENTORY_*` events, `SYSTEM_BEST_PRICE`) are per stack and change when goods are bought again. Prices are keyed on the item type. A sellable item's `itemtype` is its merch item type ID (confirmed in round 2), and `unitcost` is what the player paid per unit.
- **Capture only commodities** from merch (`type == "commodities"`). Ships and weapons are in the same list.
- **Sellable items** include goods stored at the station (`location` = station ID) as well as cargo (`location` 0), so one dock gives sell prices for all of them.
- **Trades:** `TRANSACTION_COMPLETED` carries only a counter. A `transaction` message is built from the inventory event just before it plus the change in `GetMoney()`: `INVENTORY_ADD` for a new stack, `INVENTORY_UPDATE` when a stack's quantity changes, `INVENTORY_REMOVE` when the last unit is sold. The plugin keeps each item's last quantity to work out how many changed hands. `TRANSACTION_COMPLETED` also fires when nothing was traded, so only a change in credits counts as a trade. Confirmed in round 2: credits changed by exactly quantity × price.
- **Best prices** arrive as a burst for every cargo item about once a minute. Send a `best_price` message only when a price or location changes. Round 2 confirmed the prices match the other station's own prices; equal prices at two stations can switch the reported location.
- **Desired items** are names only and are the same at every station, Itani and UIT alike. Send them once per change, not per station; match them to commodities by name.
- **Docking:** the market is ready when `ENTERED_STATION` fires; no delay is needed.
- **Connecting:** with no back end running, `Connect` reports nothing; the client needs its own timeout (5 s works). Close sockets with `Disconnect()`.
- `STATION_UPDATE_PRICE` has no arguments; re-read the market when it fires.

### IDs and names

Data is keyed on the game's own IDs and shown with human names ([decision 0006](../decisions/0006-game-ids-as-keys.md)). Phase 0 confirmed:

- `GetCurrentSystemid`, `GetCurrentSectorid`, `GetCurrentStationID` and `GetSectorIDOfStation` return stable numeric IDs
- `SplitSectorID(sector_id)` returns the system ID and grid column and row, so the grid label (e.g. `J-11`) is calculated, and it matches `ShortLocationStr`
- merch item IDs are item type IDs; inventory item IDs are per stack and link to the type through `itemtype`
- seed station IDs are computed as `sectorid * 256 + 1` and confirmed on docking ([decision 0009](../decisions/0009-seed-station-ids.md))

Messages use the format in [docs/protocol.md](../protocol.md).

## Phase 1 build (0.3.0)

Files: `outbox.lua` (outbox and cache file), `net.lua` (back-end client), `capture.lua` (events to messages). What it sends is in [protocol.md](../protocol.md#phase-1-types).

| Event | Messages |
|---|---|
| Connect (on entering the game, after a reload in game, after `/evo connect`, and on every reconnect) | `hello`, then everything in the outbox |
| `ENTERED_STATION` | `docked`, `station_snapshot` (`reason` `dock`) |
| `STATION_UPDATE_PRICE` | `station_snapshot` (`reason` `price_update`) |
| `SECTOR_CHANGED` | `sector_changed`, with the previous sector the plugin remembered |

Still marked `GUESS:` in the code. The Phase 1 test did not check these directly; check them when Phase 2 work touches them:

- sellable items' `type` is `"commodities"` for trade goods, as in merch (items with no `type` are kept)
- `SHA1()` exists and returns a hex string (there is a fallback)
- `GetSectorMonitoredStatus(sectorid)` exists (the field is left out if not)
- `PLAYER_LOGGED_OUT` and `UNLOAD_INTERFACE` fire (the outbox is saved 3 s after each change anyway)
- `GetPlayerName()` returns nothing before login, so the plugin waits for `PLAYER_ENTERED_GAME`

## Phase 2 build (0.4.0)

What it sends is in [protocol.md](../protocol.md#phase-2-types).

| Event | Messages |
|---|---|
| Entering the game (and a reload in game) | `inventory_snapshot` (`reason` `login`) |
| `ENTERED_STATION` | `docked`, `station_snapshot`, `inventory_snapshot` (`reason` `dock`) |
| `/evo sync` | `inventory_snapshot` (`reason` `sync`) |
| `INVENTORY_ADD`, `INVENTORY_UPDATE`, `INVENTORY_REMOVE` | nothing yet: the plugin notes how the stack's quantity changed |
| `TRANSACTION_COMPLETED` with a change in credits | `transaction`, built from the noted change and the change in credits |
| `SYSTEM_BEST_PRICE` | `best_price`, only when that item's price or station differs from the last one sent |
| `STATION_UPDATE_PRICE` | `station_snapshot` (`reason` `price_update`), unchanged from Phase 1 ([decision 0011](../decisions/0011-price-updates-as-snapshots.md)) |

The plugin remembers, per inventory ID, the item type (from the sellable list's `itemtype`, confirmed in round 2), the last quantity, the price paid and the name. A sale's `unit_cost` is the price paid before the sale. The credits baseline is read on docking and after every trade, so credits that change while undocked (a mission reward) are not counted as a trade.

What the Phase 2 test found (2026-12-15, [api-findings](../api-findings.md#summary-of-patterns) patterns 12 and 13), and how 0.4.1 changed:

- `PlayerInventoryPairs()` yields `itemid, <number>`, not an info table. Every field is read with `GetInventoryItem*` calls, and `GetInventoryItemType(itemid)` gives the item type ID (confirmed). No item kind is available, so ships and weapons are sent too.
- `SYSTEM_BEST_PRICE`'s price is the price for the whole stack (confirmed in the 0.4.1 recheck with 10 XiRite Alloy). `best_price` carries the stack's `quantity`, and ingest stores the price per unit.

## Outbox and offline behaviour

- Every captured event becomes a message with a unique `id` and is added to an in-memory **outbox**.
- When connected, messages are sent in order. A message is removed only when the server acknowledges its `id`.
- If the back end is unreachable:
  - Retry with a growing delay (5 s, doubling up to 2 minutes), using the `Timer` class. A connect attempt that gets no answer in 5 s counts as failed (Phase 0: with no listener the game reports nothing).
  - Keep queueing, up to 5,000 messages or 4 MB. Above either, drop the oldest and report the count once ([decision 0010](../decisions/0010-outbox-limits.md)).
  - Chat gets one line when the back end cannot be reached and one when it is back, never one per retry.
- **Saving the outbox when the game closes** follows [decision 0008](../decisions/0008-outbox-persistence.md): a dedicated cache file, `SaveSystemNotes` with reserved ID 4770 (`settings/<character>/system4770notes.txt`). It is written 3 s after each change and read back when the player enters the game ([decision 0010](../decisions/0010-outbox-limits.md)). If a write fails, the player gets one chat line saying how many updates would be lost if the game closed.
- A nacked message is dropped (the server would refuse it again) and counted in `/evo status`.

## Commands and settings

New commands (extending the existing `/evo`):

| Command | Purpose |
|---|---|
| `/evo status` | A short summary (0.4.0): version and how many Lua files loaded; the connection; acks, last ack, refusals and unsent updates; capture, debug and event-display settings; what was captured this session |
| `/evo status files` | Each Lua file and whether it loaded (0.4.0) |
| `/evo connect` / `disconnect` | Manual control (0.3.0). `disconnect` keeps capturing into the outbox. |
| `/evo sync` | Send a full inventory snapshot now (0.4.0) |
| `/evod dump [all]` | Phase 0 debug: print what would be captured at this station to chat (built in 0.2.0) |
| `/evod ping` | Phase 0: connect to the back end, send one `hello` line, show the reply (built in 0.2.0) |
| `/evod events on\|all\|off\|save` | Phase 0: show game events and their arguments in chat (`all` includes `SYSTEM_BEST_PRICE`), or save the last 1,000 to a file (built in 0.2.0, extended in 0.2.1) |
| `/vtrade idscan`, `/vtrade cachetest` | Phase 0 only; removed in 0.3.0, before the rename to EVO. The scan could not find real stations, and the cache file is now the outbox. |

Since 0.4.0, `/evo status` is five or six lines (`/vtrade status` before 0.6.0):

```
EVO 0.6.0
  Lua files loaded [5]: verbose check file status with '/evo status files'
  connection: connected (127.0.0.1:47700)
  acks: 12, last: 3 secs ago, refused: 0, unsent updates: 0 (0 KB)
  capture: on, debug (dump on dock): off, events display: off, event records 40
  captured this session: docked 1, inventory_snapshot 2, station_snapshot 1
```

A file that failed to load is counted on the second line, and the last connection error is added to the connection line. The last refused update, dropped updates, a cache file error and the last ping each add a line only when there is one.

New settings (in `config.ini` under `[EVO]`):

| Key | Default | Meaning |
|---|---|---|
| `backend_host` | `127.0.0.1` | Ingest host. Keep local. |
| `backend_port` | `47700` | Ingest TCP port. Any free port; must match `docker-compose.yml`. |
| `capture_enabled` | `YES` | Turn capture on or off |
| `debug` | `NO` | Extra chat output. In 0.2.0, `YES` prints a dump on every dock. |

The `cargo_alert_pct` placeholder can stay for a later mining feature.

`backend_host`, `backend_port` and `debug` exist from 0.2.0; `capture_enabled` from 0.3.0. Changing `capture_enabled`, `backend_host` or `backend_port` reconnects at once.

---

New settings need validators in `main.lua`, because `/evo set` only accepts keys it knows.

## Phase 0 debug: `/evod dump`

On docking, or when typed, print to chat:

- station ID and name
- system ID, sector ID, and the result of `SplitSectorID(sector_id)`, checked against the grid label the player can see (e.g. `Itan J-11`)
- the first 10 merch items with prices and item IDs
- sellable items with prices
- the desired-items list
- the best price in the system for up to three cargo items
- the player's name, credits, ship and cargo space

A copy is saved with `SaveSystemNotes` under the reserved ID `4771`, so it can be copied from `settings/<character>/system4771notes.txt`. The outbox uses reserved ID `4770`. Both are far above the real system IDs.

How to run the Phase 0 tests in game: [phase-0-testing.md](../epics/core/phase-0-testing.md). Results go in [api-findings.md](../api-findings.md).

## Acceptance checks

- **Phase 0:** docking prints real market data and IDs, and one line reaches a listener on the host. Results are written in `docs/api-findings.md`.
- **Phase 1:** docking at a station creates `raw_events` and `price_observations` rows with no typing, and restarting the back end loses nothing.
- At no point does a back-end failure freeze the game or flood chat.

## Open questions

Answered in round 1: merch includes commodities with per-unit prices; sellable items include station storage; `TRANSACTION_COMPLETED` carries only a counter; `SYSTEM_BEST_PRICE` is the best-price event; the cache file holds at least 4 MB; `dofile` works.

Answered in round 2: `itemtype` links inventory items to merch item types and `unitcost` is the price paid; credits change by quantity × price, and a partial sale fires `INVENTORY_UPDATE`; the desired-items list is universe-wide; best prices for other stations are accurate; sockets close with `Disconnect()`; the cache file holds at least 8 MB; `GetStationName` names every ID, so it cannot list stations.

Still open (for Phase 1, no new in-game round needed):

1. Does any trading station have `n` other than 1? The plugin reports each station ID on docking, and ingest flags any that differ from the seed list.
