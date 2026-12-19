# Wire protocol (plugin ↔ ingest)

This is the contract between the plugin and the `ingest` service. Any change must bump `v`, be recorded here, and the server must keep accepting the previous version for at least one release. Background: [decision 0002](decisions/0002-local-tcp-architecture.md).

v1 was settled in Phase 1 (plugin 0.3.0), the first release where the plugin and the server exchange more than a test line. Phase 2 (plugin 0.4.0, corrected in 0.4.1) added three types to v1 without a version bump: no server had accepted them before, and a 0.3.0 plugin never sends them.

- **Transport:** TCP, newline-delimited JSON (NDJSON). One message per line, UTF-8.
- **Direction:** the plugin sends events and queries; the server sends acknowledgements and answers.
- **Envelope** (every plugin message):

```json
{
  "v": 1,
  "id": "3f9a1c0b7d2e-17",
  "type": "station_snapshot",
  "ts": 1797220060,
  "char": "CharacterName",
  "plugin": "0.4.0",
  "payload": { }
}
```

| Field | Meaning |
|---|---|
| `v` | Protocol version. The server rejects versions it does not know. |
| `id` | Unique message ID: `<session>-<sequence>`. The session part is new every time the plugin loads (from `SHA1()` of the character name and time, or the time and a random number if `SHA1` is missing). Used for deduplication. |
| `type` | One of the types below |
| `ts` | Unix time in seconds, from the client (`os.time()`, confirmed in Phase 0) |
| `char` | Character name (`GetPlayerName()`), so several characters can share one database |
| `plugin` | Plugin version |
| `payload` | Type-specific data |

The server keeps unknown extra fields, so the plugin can add a field without a version bump. Lua cannot tell an empty array from an empty object, so the server accepts `{}` wherever a list is expected.

## Phase 1 types

| `type` | When | Payload |
|---|---|---|
| `hello` | First line on every connection. Not kept in the outbox. | `plugin_version`; `systems`: the game's `SystemNames` as `[{system_id, name}]`, used to check the seed list's system IDs |
| `docked` | `ENTERED_STATION` | `station_id`, `station_name`, `sector_id`, `system_id`, `faction` (number from `GetStationFaction`), `station_type` (from `GetCurrentStationType`), `credits`, `ship`, `cargo_max`, `cargo_used`. Only the first five are required. |
| `station_snapshot` | `ENTERED_STATION` (`reason` `dock`) and `STATION_UPDATE_PRICE` (`reason` `price_update`) | `station_id`, `reason`; `merch`: `[{item_type_id, name, buy_price, volume, mass, sortgroup}]`, commodities only; `sellable`: `[{inventory_id, item_type_id, name, sell_price, quantity, location, unit_cost}]`, commodities only, cargo and station storage; `desired`: the shortage list, item names in order |
| `sector_changed` | `SECTOR_CHANGED` | `from_sector_id` (absent for the first sector after login), `to_sector_id`, `system_id`, `monitored_status` (optional) |

`item_type_id` is the merch `itemid`, the same at every station. `inventory_id` is the player's own stack ID, which changes when goods are bought again; the sellable item's `itemtype` links it to the item type ([api-findings.md](api-findings.md#summary-of-patterns), pattern 4).

## Phase 2 types

Added in plugin 0.4.0. Only the fields in **bold** are required; the plugin leaves out what it could not work out, and ingest fills in an item type from the commodity list by name when it is missing.

| `type` | When | Payload |
|---|---|---|
| `inventory_snapshot` | Entering the game (`reason` `login`), `ENTERED_STATION` (`dock`), `/evo sync` (`sync`) | **`reason`**; **`items`**: `[{`**`inventory_id`**`, item_type_id, name, quantity, location, unit_cost}]`, everything you own, in the ship (`location` 0) and at every station (`location` = station ID). `item_type_id` comes from `GetInventoryItemType` (0.4.1). The game gives no item kind, so ships and weapons are included; an optional `type` is still accepted |
| `transaction` | `TRANSACTION_COMPLETED`, when credits changed | **`kind`** (`buy`, `sell` or `other`), **`credits_change`**, `credits_after`, `station_id`, `inventory_id`, `item_type_id`, `item_name`, `quantity`, `unit_price`, `unit_cost` (what was paid per unit, on sales) |
| `best_price` | `SYSTEM_BEST_PRICE`, when an item's price or station changed since the last one sent | **`price`** (the game's number, which is the price for the whole stack: [api-findings](api-findings.md#summary-of-patterns), pattern 13), `quantity` (the stack's size, from 0.4.1), **`station_id`** (converted from `location_id`), `location_id` (the game's `sectorid * 100 + n`), `inventory_id`, `item_type_id`, `item_name`, `system_id`. Ingest stores `price / quantity`; without `quantity` the price is not used for routes |

How a `transaction` is worked out ([api-findings.md](api-findings.md#summary-of-patterns), pattern 8): the plugin keeps each stack's last quantity. `INVENTORY_ADD`, `INVENTORY_UPDATE` and `INVENTORY_REMOVE` note how a stack changed; the next `TRANSACTION_COMPLETED` compares credits with the last known amount. More goods and fewer credits is a `buy`; fewer goods and more credits is a `sell`; `quantity` is the change in the stack and `unit_price` the change in credits divided by it. A change in credits with no stack change, or with several, is sent as `other`.

Price changes while docked are sent as `station_snapshot` with `reason` `price_update`, not as a separate type ([decision 0011](decisions/0011-price-updates-as-snapshots.md)). An `undocked` type was sketched but is not sent: nothing needs it yet.

## Protocol v2: queries (Phase 3)

v2 adds one type, `query`, for the `/evot routes`, `here`, `best` and `/evo stock`, `ledger` commands ([decision 0013](decisions/0013-in-game-query-commands.md), [in-game-commands.md](specs/in-game-commands.md)). Only queries are sent as `"v": 2`; every event above is still sent as v1, so a plugin of this version does not lose data if it talks to an older back end. The server accepts both versions; a `query` with `"v": 1` is nacked.

| `type` | When | Payload |
|---|---|---|
| `query` | A query command is typed. Sent only while connected; never kept in the outbox, never stored | **`name`** (`routes`, `here`, `best`, `stock`, `ledger`); `args`: the words typed after the command, as a list (`["-j", "3"]`); `context`: `docked`, `station_id` (when docked), `sector_id`, `credits`, `cargo_max`, `cargo_used`, `held` (`[{item_type_id, name, quantity, unit_cost, location}]`: goods in the ship, location 0, and stored at this station), and the settings `max_price_age_days`, `allow_grayspace`, `allow_serco` |

The query's `id` starts with `q-`. The server parses the flags itself, so a flag can change without a plugin update, and answers with `{"reply": "<id>", "lines": ["...", "..."]}`: chat lines ready to print, at most 60. The plugin shows 10 at a time (`/evo more` for the rest). A bad flag is answered with a usage line, not a nack. If the database fails, the reply is one line saying so, and the connection stays open.

## Server reply

One line per message, in order: `{"ack": "<id>"}`, or `{"nack": "<id>", "error": "<reason>"}` for an invalid message, or `{"reply": "<id>", "lines": [...]}` for a query. A nacked message is dropped by the plugin, not retried; ingest logs it. If the server cannot store a message (for example the database is down), it sends no reply and closes the connection, so the plugin keeps the message and sends it again later.

## Changes

Changes to the protocol must bump `v` and be documented here, with the server accepting the old version for at least one release.

| Version | Date | Change |
|---|---|---|
| 1 | 2026-12-14 | Phase 1: first full version. Payloads settled from the Phase 0 findings: item type and inventory IDs named apart, `hello` carries `systems`, `station_snapshot` carries `reason`. |
| 1 | 2026-12-14 | Phase 2: `inventory_snapshot`, `transaction` and `best_price` added. No bump: no server accepted them before. `price_update` and `undocked` dropped from the sketch. |
| 1 | 2026-12-15 | Plugin 0.4.1: `best_price` gains the optional `quantity`. No bump: an added optional field, which every v1 server already accepts. |
| 2 | 2026-12-15 | Plugin and back end 0.5.0: `query` and its `reply`. Events stay v1; the server accepts v1 and v2. |
