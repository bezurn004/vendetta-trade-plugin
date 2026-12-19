# Spec: web UI

- **Roadmap:** Phase 3
- **Status:** Round 1 built (back end 0.5.0): the app, its build and CI, every view except the universe map, `/state` and `WS /live`. In-game commands next. Front end chosen in [decision 0012](../decisions/0012-react-front-end.md); in-game commands accepted in [decision 0013](../decisions/0013-in-game-query-commands.md).

## Goal

Run a play session with the browser open beside the game, and see at a glance where to go next. The same answers are available in game through `/evo` commands.

## Technology

- **App:** React + TypeScript single-page app in `web/`, built with Vite.
- **Data:** TanStack Query for API calls, caching and refresh. TypeScript types generated from the API's OpenAPI schema (`openapi-typescript`), checked in CI.
- **Charts:** ECharts (only the line and scatter charts are bundled). Tables: TanStack Table v8 (sorting, row expanding; v9 was brand new when this was built and has a new API). TypeScript stays on 5.x because `openapi-typescript` and `typescript-eslint` need it. Dependabot is told to skip major versions of both (`.github/dependabot.yml`); move them by hand.
- **Serving:** a Node stage in the Docker build compiles the app; the `api` container serves it at `http://127.0.0.1:8000/` (`index.html` at `/`, the bundle under `/assets`, from `EVO_WEB_DIR`). No Node install is needed on the Windows PC. During development, `npm run dev` in `web/` proxies API calls to port 8000.
- **Page addresses:** the app's pages are hash URLs, such as `/#/routes?cargo_cu=60&sort=unit`. The API already uses `/routes`, `/ledger` and `/stockpile` for JSON, so hash URLs keep the two apart without moving the API. Filters are written into the address with `replaceState`, so Back moves between pages, not between filter changes.
- **Tests:** Vitest and Testing Library for components; a Playwright smoke test (`web/e2e/`) against the API with the sample data, which also checks that a docking sent to ingest updates the dock panel without a reload. CI has a `web` job (lint, type check, unit tests, build, and a check that `src/api/schema.d.ts` matches the API's OpenAPI schema) and an `e2e` job.
- **Reads, and later plans:** in the core epic the UI only reads from the API and never writes to the database. In the [assisted-trading epic](../epics/assisted-trading/README.md) (Phase A3) it can send a chosen route or loop to the game as a plan: the API stores the plan and the plugin plots and trades it under the rules of [decision 0015](../decisions/0015-assisted-trading.md). The browser never acts in the game directly.

## Design considerations

- **Data age everywhere.** Every price shows how old it is, shaded by age, and docked prices are marked apart from best-price reports. Stale data must never look current.
- **Names, not IDs.** Show station and sector names (e.g. `Itan J-11`) as in game; keep IDs in tooltips and URLs ([decision 0006](../decisions/0006-game-ids-as-keys.md)).
- **Sits beside the game.** Works in a narrow window (about 600 px wide) and in dark mode, readable at a glance.
- **State in the URL.** Filters and selections live in the address, so a view can be bookmarked or reopened after a restart.
- **Live by default.** Views refresh when new data arrives over `WS /live`, without losing the user's place.
- **Honest empty states.** When there is no data yet, say what to do in game to get it (for example "dock at a station to record its prices").
- **Same numbers as the API.** The UI does no analysis of its own; route ranking and totals come from the API so the browser, `/docs` and in-game commands always agree.

## Views

1. **Live dock panel** (home page, `#/`): current station, what it pays for your cargo, and the best next stops. Updates on docking through `WS /live`. "Pays here" comes from the station's latest prices (`/stations/{id}`), the best price elsewhere from `/stockpile`, and the next stops from `/routes?from_station=` (the five best trades that buy here). Your ship, weapons and equipment are hidden from the cargo list until you tick "Show your ship and equipment" (`/state` marks each item with `trade_good`). When the station is in Grayspace or Serco space, the next stops include that space (you are already there), with a box to leave it out (`/state` gives `station_space`).
2. **Route planner** (`#/routes`): filters for cargo size, credits, maximum jumps, maximum systems, price age, risky space and sort order; the result table links each route to its price history. Profit per hold is the second column, so it stays visible in a narrow window. A second row of boxes works like the in-game flags: "This system only" (`-l`), "Buy at the station I'm docked at" (`-bl`), and Trade goods / Ores (`-t`). Since Phase 4 the routes are grouped by item: one row per item shows its best route, and opens to the item's other routes ([shared-filters.md](shared-filters.md#part-2-tree-layout)).
3. **Market board** (`#/market`): pick a system (default: the one you are docked in) to see the latest prices per station, shaded by age, as "charges you" and "pays you". Since Phase 4 each station is a section that starts collapsed, showing its number of prices and the age of the newest; Expand all and Collapse all sit above, and what is open is remembered.
4. **Price history** (`#/history`): a chart per item and station, buy (dashed) and sell (solid) prices as steps; best-price reports are separate triangles.
5. **Producer map** (`#/producers`): the API's classes (produces, sells, buys, pays a premium), filtered by item name and system. Since Phase 4 it is a tree: one row per item with the number of stations in each class, opening to the classes, and each class to its stations with their price ([shared-filters.md](shared-filters.md#part-2-tree-layout)). Before that it was a commodity × station grid, too wide for a window beside the game.
6. **Stockpile** (`#/stock`) **and ledger** (`#/ledger`): what is stored where and its value (since Phase 4 grouped by trade goods, ores and gear with totals, and a name search where words match in any order); trades and totals over the last day, 7 days, 30 days or everything.
7. Later: a **universe map** with routes drawn on it.

## Shared filters and tree layout (Phase 4)

One set of filters (range, item types, valid space, excluded systems) shared with the in-game commands, and collapsible trees for long lists: see [shared-filters.md](shared-filters.md) (decision 0016, Proposed).

## API additions

- `WS /live`: sends a short event (`{"type", "char", "id", "ts"}`) when ingest stores a docking, station snapshot, transaction, inventory snapshot, best price or sector change, so the UI knows what to refresh. Ingest sends `NOTIFY evo_live` in the same transaction as the data; one `LISTEN` connection per API process passes it on to every browser. On connecting, the browser gets `{"type": "hello"}`, then `{"type": "listening"}` once the API is listening (the page shows `live`). The page refreshes every query on each event; without the socket it falls back to a refresh every minute.
- `/state`: the current character, station, ship cargo and credits, for the live dock panel. "Docked" means the newest `docked` message is newer than the newest `sector_changed`; there is no undock message, so after undocking without a jump the panel still shows the station.
- `/items`: commodities with a known item type, and how many stations have a fresh price for each (the item picker).
- `/stations` gains `system_name`; `/routes` gains `max_systems`, `near_sector` and a `systems` count per route.
- Every endpoint has a typed response model, so the OpenAPI schema (and the generated TypeScript types) describe the JSON exactly.
- Anything else a view needs is added to [api-and-analysis.md](api-and-analysis.md) in the same pull request.

## In-game commands

Accepted in [decision 0013](../decisions/0013-in-game-query-commands.md), detailed in [in-game-commands.md](in-game-commands.md): the plugin sends a `query` over its existing connection (protocol v2) and ingest replies with chat lines ready to print. First commands: `/evot routes`, `/evot here`, `/evot best <item>`, `/evo stock`, `/evo ledger`. Some are informational, others have automation for navigation and commodities trading.

## Build order

1. `web/` scaffold, Docker build stage, serving from `api`, CI jobs. *(round 1)*
2. Route planner and market board (they use endpoints that exist). *(round 1)*
3. Price history, producer map, stockpile and ledger. *(round 1)*
4. `/state`, `WS /live` and the live dock panel. *(round 1)*
5. Protocol v2 and the in-game commands. *(round 2)*

## Acceptance checks

- A play session can be run with the browser open beside the game, and it shows where to go next.
- After docking, the live dock panel updates within a few seconds without a page reload.
- Each in-game command prints the same answer the matching web view shows.
- `docker compose up -d --build` is the only step needed on Windows; no Node install.
