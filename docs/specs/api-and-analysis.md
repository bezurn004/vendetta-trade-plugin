# Spec: API and analysis

- **Epic:** trade data capture ([decision 0007](../decisions/0007-trading-first.md))
- **Components:** `backend/src/evo/api`, `backend/src/evo/analysis`
- **Roadmap:** Phase 2, with deeper analysis in Phase 4
- **Status:** Phase 2 built (back end 0.4.1); tested in game 2026-12-15 ([phase-2-testing.md](../epics/core/phase-2-testing.md)). Phase 3 round 1 (0.5.0) adds `/items`, `/state`, `WS /live`, system hops on `/routes`, typed responses and serving the web UI at `/`.

## Goal

Turn stored observations into answers: where to buy, where to sell, what is stored where, and how much was made.

## Service

**FastAPI** in its own container, `api`, from the same image as `ingest` (`evo-api`, uvicorn). It is published on `127.0.0.1:8000` only (`API_PORT` in `.env` changes the host port). Interactive docs are at `http://127.0.0.1:8000/docs`.

The API only reads. `ingest` owns the schema: it runs the Alembic migrations when it starts, and `api` starts after it. For a few seconds after a first start, before the migrations finish, `/health` may report the database as not ready.

Every price filter uses `max_age_days` (default 7): older prices are left out.

| Endpoint | Purpose |
|---|---|
| `GET /` | The web UI ([web-ui.md](web-ui.md)); `/assets/...` holds its files |
| `GET /health` | Liveness, whether the database is reachable, schema revision, message count |
| `GET /stations?confirmed=` | Station list with location label (`Deneb K-5`), system name, space, and how many items have prices. `confirmed=true`: only stations docked at |
| `GET /stations/{id}` | One station with the latest price of every item seen there |
| `GET /prices/latest?station=&item=&max_age_days=` | Latest buy and sell price per station and item. `item` is an item type ID or a commodity name |
| `GET /prices/history?item=&station=&max_age_days=` | Every price seen for an item, oldest first (default 90 days) |
| `GET /items?priced=&max_age_days=` | Commodities with a known item type, and at how many stations each has a fresh price. `priced=true`: only those with one |
| `GET /routes?cargo_cu=&credits=&max_jumps=&max_systems=&near_sector=&max_age_days=&allow_grayspace=&allow_serco=&from_station=&to_station=&this_system=&buy_here=&types=&sort=&limit=&group=` | Ranked trade routes (below); `group=item` groups them by item. `this_system`, `buy_here` and `types=tg,or,sc` work like the in-game `-l`, `-bl` and `-t` flags, using where the character was last seen |
| `GET /producer-map?item=&max_age_days=` | Station × commodity classification (below) |
| `GET /shortages?max_age_days=` | The "reserves running low" lists, newest first |
| `GET /stockpile?char=` | Your goods by location from the newest inventory snapshot, with the sell price there and the best known sell price anywhere. Each item has a `type`: `trade_goods`, `ores` or `gear` (rule in [shared-filters.md](shared-filters.md#what-can-be-filtered)) |
| `GET /ledger?char=&from=&to=` | Your trades and totals: credits spent and earned, and realized profit on sales whose cost is known |
| `GET /state?char=` | Where you are (docked at a station, or the last sector), credits, ship, cargo size and the goods in your ship, from the newest events |
| `WS /live` | A short event each time ingest stores a docking, snapshot, trade, inventory, best price or jump (details in [web-ui.md](web-ui.md#api-additions)) |

`char` defaults to the character seen most recently.

## Latest prices

The `latest_prices` view (migration `0002`) holds, per station and item, the newest `buy_price` and the newest `sell_price`, each with its time. They are found separately, because a dock only gives a sell price for goods you own. Sell prices also come from `best_price` messages (other stations' prices, seen without docking), per unit and only from plugin 0.4.1 on (migration `0003`); at the same time a docked price wins. `sell_source` says which (`dock`, `price_update` or `best_price`).

## Route ranking (v1)

`evo/analysis/routes.py`, pure functions tested with fixed data in `tests/test_routes.py`.

- Inputs: the fresh latest buy and sell prices, commodity volumes, stations with their space, and the recorded jumps.
- For each item, pair the 5 cheapest stations selling it with the 5 best-paying stations buying it. Keep pairs where the sell price beats the buy price at a different station.
- Units per hold = `min(floor(cargo_cu / volume), floor(credits / buy_price))`. Without `credits`, there is no credit limit. Without `cargo_cu`, the cargo size from your last `docked` message is used.
- Profit per unit, per cu, per hold; capital needed = units × buy price; the age of each price in hours.
- Jumps = fewest recorded jumps between the two sectors (breadth-first search over `sector_links`, both directions); 0 in the same sector; `null` when no recorded path joins them. `max_jumps` keeps only routes with a known path that short.
- Systems = fewest system changes between the two stations, over the same recorded jumps (a jump between sectors of different systems joins the two systems); 0 in the same system. `max_systems` keeps routes whose stations are at most that many systems apart; with `near_sector` (where you are), both stations must instead be within that many systems of it, which is what the in-game `-j` flag means. The universe map's system links (`system_links`, seeded from `db-batch/seed/system_links.csv`) are added to the recorded jumps, so system counts are known even for space you have not flown. Stations in systems that neither reaches count as too far. Jumps (sector to sector) are still only the ones you have made, so the jump count grows as you fly.
- Sort by profit per hold (`sort=hold`, default), per unit (`unit`), per cu (`cu`) or per jump (`jump`, with unknown jump counts last).
- Grayspace and Serco stations are left out unless `allow_grayspace` or `allow_serco` is set.
- The answer lists what was left out and why (`skipped`: no volume known, risky space, too far, unaffordable).

**Grouped by item** (`group=item`, Phase 4, [shared-filters.md](shared-filters.md#pages)): the answer gains `items: [{item_type_id, item_name, best, routes}]`, and `routes` holds each item's best route. Items are ranked by their best route (by `sort`). Within an item, routes go by profit, then by how close the buy station is to you (systems, then jumps, from `near_sector` or else where you were last seen), then by how close the sell station is to the buy station (systems, then jumps); an unknown distance counts as farthest. `limit` then counts items, and each item keeps all its routes (up to 5 × 5 station pairs).

Profit per minute needs travel times, which are not recorded; it comes with jump-aware routes in Phase 4. Later: multi-stop loops (A → B → C → A) and a penalty for price drops from selling large quantities.

## Producer map

`evo/analysis/markets.py`. From the fresh latest prices, each station and item gets one class:

- **produces (cheap):** the station sells it at or below 90% of the median price stations sell it for, or is the only station seen selling it
- **sells:** it sells the item at an ordinary price
- **pays a premium:** it does not sell the item and pays at least 110% of the median price stations pay for it
- **buys:** it pays an ordinary price

The merch list's `locallyproduced` field may be a better signal; it is not captured yet.

## Acceptance checks

- `/routes` returns sensible ranked trades from real captured data, matching what you would work out by hand. `tests/test_api.py` does this for the sample data; [phase-2-testing.md](../epics/core/phase-2-testing.md) does it in game.
- Route ranking has tests with fixed data (`tests/test_routes.py`).
