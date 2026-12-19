# Erum's Virtual Organizer

[![CI](https://github.com/bezurn004/erums-virtual-organizer/actions/workflows/ci.yml/badge.svg)](https://github.com/bezurn004/erums-virtual-organizer/actions/workflows/ci.yml) [![CodeQL](https://github.com/bezurn004/erums-virtual-organizer/actions/workflows/codeql.yml/badge.svg)](https://github.com/bezurn004/erums-virtual-organizer/actions/workflows/codeql.yml) [![License: GPL v3](https://img.shields.io/badge/license-GPLv3-blue.svg)](LICENSE)

**EVO** is a [Vendetta Online](https://www.vendetta-online.com/) plugin that records market and cargo data while you play, so you can find good trades. See [docs/DESIGN.md](docs/DESIGN.md) for the plan and [docs/epics/](docs/epics/README.md) for the roadmap.

**Status:** v0.6.0; core Phase 3 (web UI and in-game commands) is complete and Phase 4 (deeper analysis) is in progress. When you dock, the plugin records the station's prices and your inventory and sends them to a small database on your own PC. It also records your trades, your jumps between sectors, and the best prices the game shows for your cargo. A web page at http://127.0.0.1:8000/ shows where you are, the best trades, prices and their history, what you own and what you made, and updates by itself as you play. The same answers are available in game through the `/evo` commands (see [In-game usage](#in-game-usage)).

> **Upgrading from VendettaTrade?** Version 0.6.0 renamed the project (plugin folder `plugins/EVO`, commands `/evo`, `/evot` and `/evod`, a new database volume). Follow [Upgrade from VendettaTrade to EVO](docs/user-guide.md#7-upgrade-from-vendettatrade-to-evo) once, so your recorded data comes with you. `/vtrade` still works for one release and tells you each command's new name.

Day-to-day running, checks and troubleshooting are in the [user guide](docs/user-guide.md).

It has two parts: the **plugin** in the game, and the **back end**, which runs in Docker on the same PC and stores what the plugin sends. The plugin only watches and records. It never buys, sells or flies for you.

## How it works

```mermaid
flowchart LR
    VO["Vendetta Online<br/>Lua plugin"] -- "JSON lines over TCP<br/>127.0.0.1:47700" --> ING["ingest<br/>Python asyncio"]
    ING --> DB[("PostgreSQL")]
    API["api<br/>FastAPI + React web UI"] --> DB
    BR["Browser"] --> API
    VO -- "/evo queries" --> ING
```

Everything runs on your own PC in Docker. More detail: [architecture](docs/DESIGN.md#2-architecture-overview) and the [decision records](docs/decisions/README.md) explaining each choice.

## Install the back end

You need [Docker Desktop](https://www.docker.com/products/docker-desktop/) (on Windows it uses WSL 2) and a copy of this repository.

1. Start Docker Desktop.
2. Optional: copy `.env.example` to `.env` and set your own database password. The defaults work.
3. In the repository folder, run:
   ```
   docker compose up -d --build
   ```
4. `docker compose ps` should show `db`, `ingest` and `api` running. The back end starts again by itself when Docker Desktop starts.

The plugin sends to `127.0.0.1:47700` and the API answers on `127.0.0.1:8000`; only programs on your own PC can reach them. Your data is kept in a Docker volume, so `docker compose down` and `up` keep it. Useful commands:

| Command | What it does |
| --- | --- |
| `docker compose logs ingest` | What the back end received, and any warnings about the station list |
| `docker compose logs api` | Requests to the API, and any errors |
| `docker compose exec db psql -U evo -d evo` | Open the database to run SQL queries |
| `docker compose exec ingest pytest` | Run the back-end tests (they use a separate test database) |
| `docker compose down` | Stop the back end (data is kept) |

## Install the plugin

1. Turn plugins on in the game, if they are off. In config.ini, the `[Vendetta]` section must not have `plugins=0`.
2. Find your plugins folder. Create it if it does not exist.
   - **Windows:** `plugins` inside the game's install folder, usually `C:\Program Files\Vendetta Online\plugins`
   - **Linux:** `~/.vendetta/plugins`
   - **macOS:** right-click the Vendetta app, choose **Show Package Contents**, and create a `plugins` folder there.
3. Copy the `plugins/EVO` folder from this repository into that plugins folder, so you end up with `.../plugins/EVO/main.lua` and the other `.lua` files beside it.
4. Start the game, or type `/lua ReloadInterface()` if it is already running.

## In-game usage

The plugin sends what it records to the back end, and the commands below ask the back end questions and print the answers in chat.

Commands are grouped by area: `/evo` for the plugin itself and what you own, `/evot` for trading, `/evom` for mining and `/evos` for missions. `/evod` holds debug commands for testing and troubleshooting. Any of them can be put on a key with the game's own `/bind` command.

### Core commands (`/evo`)

| Command | What it does |
| --- | --- |
| `/evo` | Open the EVO window |
| `/evo help` | Show the command list |
| `/evo status` | A short summary: version, the back-end connection, unsent updates, settings and what was recorded this session |
| `/evo status files` | List the plugin's Lua files and whether each loaded |
| `/evo stock` | What you own and where (`-l 5` the five largest, `-sn` by name) |
| `/evo ledger` | Credits in and out over the last day (`-d 7` for a week, `-t` the total only) |
| `/evo more` | The rest of a long answer (answers show 10 lines at a time) |
| `/evo sync` | Send your full inventory to the back end now (it is also sent when you enter the game and when you dock) |
| `/evo connect` / `disconnect` | Connect to the back end now, or stop. While disconnected, updates wait and are sent later. |
| `/evo settings` | List the saved settings in chat |
| `/evo set <key> <value>` | Change a setting (see [Settings](#settings)) |

### Debug commands (`/evod`)

`/evod dump` and `/evod events save` also write their text to `settings/<character>/system4771notes.txt` in the game folder, which is easier to copy than chat.

| Command | What it does |
| --- | --- |
| `/evod dump` | Print the station, its IDs, its market and your inventory to chat (`/evod dump all` for every item) |
| `/evod ping` | Send one test line to the back end and show the reply |
| `/evod events on` / `all` / `off` / `save` | Show game events in chat (`all` adds the frequent best-price events), stop showing them, or save the last 1,000 to a file |

### Trade commands (`/evot`)

These show the best stations and goods for your trade routes.

| Command | What it does |
| --- | --- |
| `/evot best <item>` | The cheapest sellers and best payers for one item (`/evot best silk`) |
| `/evot here` | Docked: what this station pays for your cargo, and where to sell each item instead |
| `/evot routes` | The best trades from where you are: `-j 3` within 3 systems, `-l` this system, `-bl` only goods bought here, `-t or` ores |

The query commands (`/evot routes`, `here` and `best`, and `/evo stock` and `ledger`) are answered by the back end, so they give the same numbers as the web page; they need the back end connected. Details and every flag: [user guide](docs/user-guide.md#5-in-game-commands).

If the back end is not running, the plugin keeps what it recorded and sends it when the back end is back, even after you restart the game. You see one chat line when the back end cannot be reached and one when it is back. The waiting updates are saved in `settings/<character>/system4770notes.txt`; if more than 5,000 pile up, the oldest are dropped and you are told once.

### Mining commands (`/evom`)

None yet; they arrive with the [mining epic](docs/epics/mining/README.md).

### Mission commands (`/evos`)

None yet; reserved for a future missions epic.

### Settings

Settings are saved in the game's `config.ini` under the `[EVO]` section, so they stay between sessions and are shared by every character on that computer. Settings saved under the old `[VendettaTrade]` section are copied the first time EVO starts.

| Key | Default | Meaning |
| --- | --- | --- |
| `open_on_login` | `NO` | `YES` opens the window when you enter the game |
| `cargo_alert_pct` | `90` | Placeholder for a future "cargo nearly full" mining alert (1 to 100) |
| `backend_host` | `127.0.0.1` | Where the back end runs. Keep it on your own PC. |
| `backend_port` | `47700` | The back end's TCP port |
| `capture_enabled` | `YES` | `NO` stops recording and disconnects from the back end |
| `debug` | `NO` | `YES` prints a dump to chat every time you dock, and shows updates the back end refused |
| `max_price_age_days` | `7` | The query commands ignore prices older than this |
| `allow_grayspace` | `NO` | `YES` lets the query commands include Grayspace |

## Web Interface

Open **http://127.0.0.1:8000/** in your browser. It works in a narrow window beside the game, and refreshes by itself when you dock or trade (the dot at the top right says `live`). Its pages:

| Page | What it shows |
| --- | --- |
| Dock | Where you are, your credits and cargo, what this station pays for your cargo and the best price elsewhere, and the best trades from here |
| Routes | The best trades for your hold, with filters for cargo space, credits, jumps, systems, price age, risky space and sort order |
| Market | The latest prices at every station in a system, one collapsible section per station |
| History | A chart of one item's prices over time |
| Producers | Which stations sell an item cheaply, and which pay a premium: one row per item, opening to the stations |
| Stock | What you own and where, and what it is worth, by type (trade goods, ores, gear), with a name search |
| Ledger | Your trades, credits spent and earned, and profit, over a day, a week, a month or everything |

Every price shows its age (green is under an hour, red is days old). `≈` with a dashed border marks a best-price report: a price the game showed you for another station, not one seen while docked there. Filters are kept in the address, so a page can be bookmarked.

The same data is available as JSON from the API. Open http://127.0.0.1:8000/docs for the full list, with a **Try it out** button on each. The main ones:

| Address | What it shows |
| --- | --- |
| http://127.0.0.1:8000/routes | The best trades for your hold: buy here, sell there, profit per hold and per unit, and jumps. Add `?cargo_cu=60&credits=50000` to set your cargo space and budget; Grayspace and Serco are left out unless you add `allow_grayspace=true` or `allow_serco=true`. |
| http://127.0.0.1:8000/stockpile | What you own and where, with the best known price for it |
| http://127.0.0.1:8000/ledger | Your trades, credits spent and earned, and profit |
| http://127.0.0.1:8000/prices/latest?item=Optics | The latest prices for one item at every station |
| http://127.0.0.1:8000/stations?confirmed=true | Stations you have docked at |

`buy_price` is what a station charges you; `sell_price` is what it pays you. Prices older than 7 days are left out unless you add `max_age_days`.

## Development

- The plugin's entry point is `plugins/EVO/main.lua`. It loads `json.lua`, `outbox.lua`, `net.lua`, `capture.lua` and `probe.lua` with `dofile`.
- After editing, reload it in game with `/lua ReloadInterface()`.
- The web UI is React + TypeScript in `web/`, built with Vite. The Docker build compiles it and the `api` container serves it, so Node is only needed to work on it: `npm ci`, then `npm run dev` in `web/` (a dev server on http://127.0.0.1:5173 that sends API calls to port 8000). `npm run lint`, `npm run typecheck`, `npm test` (Vitest) and `npm run e2e` (Playwright, against a running API with the sample data). After changing the API, run `npm run gen:api` with the API running to update the TypeScript types; CI checks they match.
- The back end is Python 3.12 in `backend/`: an asyncio ingest service, PostgreSQL through SQLAlchemy and Alembic, Pydantic models of the [wire protocol](docs/protocol.md), and a read-only FastAPI service (`evo-api`) with the analysis in `evo/analysis/`. Install it locally with `pip install -e "backend[dev]"`.
- Tests: `pytest plugins/tests -p no:asyncio` runs the plugin outside the game, in Lua 5.1 (lupa) with stand-ins for the game's API. `pytest` in `backend/` runs the back-end tests; the database tests need an empty PostgreSQL database named by `EVO_TEST_DATABASE_URL`, which they wipe. CI runs both, plus `ruff check .` and `ruff format --check .`, and the web UI's checks.
- `python tools/fake_client.py samples/*.ndjson` replays recorded messages into ingest, for testing without the game. Use it against a test back end, not your real data.
- `python tools/listen.py` starts a simple test listener on `127.0.0.1:47700` for `/evod ping`.
- API reference: the [Vendetta Lua wiki](https://www.vo-wiki.com/racecar2/index.php/API_Index) and its [plug-in tutorial](https://www.vo-wiki.com/racecar2/index.php/Plug-in_scripting_tutorial).
- Lines marked `GUESS` in the code use behaviour that the official docs do not confirm. Check them in game.

## Contributing

Bugs and ideas go in [GitHub Issues](https://github.com/bezurn004/erums-virtual-organizer/issues). See [CONTRIBUTING.md](CONTRIBUTING.md) for how changes are made, [CHANGELOG.md](CHANGELOG.md) for what changed in each version, and [docs/conventions.md](docs/conventions.md) for the project's working practices.

## License

GPLv3. See [LICENSE](LICENSE).