# Erum's Virtual Organizer (EVO) — Design Overview

**Status:** v0.3 (December 2026): roadmap split into epics
**Owner:** Blair (`bezurn004`)
**Repo:** https://github.com/bezurn004/erums-virtual-organizer

Start here. This page gives the goals, the architecture and the list of epics. Details live in smaller documents, listed below, so each can change without touching the rest. It is meant for both humans and Claude Code sessions working in this repo.

## Documentation map

| Document | What it holds |
|---|---|
| [`docs/user-guide.md`](user-guide.md) | For players: running and troubleshooting the back end, and the `/evo` commands |
| `docs/DESIGN.md` (this page) | Goals, architecture, repository layout, epic index |
| [`docs/epics/`](epics/) | One folder per epic: goal, rules, and one document per phase with its checklist and test steps |
| [`docs/decisions/`](decisions/) | One short record per decision: what, why, alternatives |
| [`docs/specs/`](specs/) | One spec per component, with acceptance checks |
| [`docs/protocol.md`](protocol.md) | Wire protocol between the plugin and the back end |
| [`docs/background.md`](background.md) | What the spreadsheet prototype taught about VO prices |
| [`docs/conventions.md`](conventions.md) | How work is tracked and merged: issues, labels, Conventional Commits, changelog, CI |
| [`docs/api-findings.md`](api-findings.md) | What each game API call really returns (written in Phase 0) |
| [`docs/community-plugins.md`](community-plugins.md) | How this project compares with other Vendetta Online trade and mining plugins, and ideas taken from them |

When something changes: update the spec it affects, add a decision record if a choice was made, and tick the checkbox in the phase document when an item is finished.

---

## 1. Purpose

Vendetta Online (VO) rewards trading: stations sell some goods cheaply and pay well for others. Finding the good trades means knowing prices at many stations, which today means flying around and writing prices down by hand.

EVO will:

1. **Capture** market and cargo data automatically while you play, using a Lua plugin in the game client.
2. **Store** every observation locally in a real database, with full history.
3. **Analyze and display** it in a browser: latest prices, profitable routes, price history, stockpiles and a trade ledger.

### Goals

- No manual price entry. Docking at a station should be enough to record its market.
- Keep every observation over time, so price trends and recovery after big sales can be measured.
- Route suggestions that respect cargo size, available credits, jump count and risk (Grayspace, hostile space).
- Everything runs locally on one Windows PC, using Docker Desktop.
- A codebase that is a good learning and portfolio project: tested, containerized, documented.

### Non-goals (for now)

- No cloud hosting. A proof of concept comes first, then a cloud move can be considered.
- No multi-user or community sharing yet. This is planned for later (see [specs/community-use.md](specs/community-use.md)).
- No automated trading in the core epic. The plugin **observes and records**; it does not buy, sell or fly for the player. Plotting a course and trades the player starts or confirms belong to the separate [assisted-trading epic](epics/assisted-trading/README.md) ([decision 0015](decisions/0015-assisted-trading.md)), behind a setting that is off by default; flying stays with the player always.
- No in-game route analysis. The plugin stays thin; analysis lives in the back end.

### Epics

The work is split into epics, each with one purpose and its own phases ([decision 0014](decisions/0014-epics-and-phase-documents.md)). Trading is the main focus ([decision 0007](decisions/0007-trading-first.md)); over time the project grows into a play aid as well as a data tool.

1. **[Core: market data and analysis](epics/core/README.md)** (current focus): capture, back end, API, web UI and in-game query commands. Observes only.
2. **[Assisted trading](epics/assisted-trading/README.md)** (planned): plotted courses and player-confirmed buys and sells.
3. **[Mining](epics/mining/README.md)** (later).

Ideas for later epics: missions, faction standings, capital ship building. See [epics/README.md](epics/README.md).

---

## 2. Architecture overview

```mermaid
flowchart LR
    subgraph PC["Windows PC"]
        VO["Vendetta Online client<br/>EVO Lua plugin"]
        subgraph DC["Docker Desktop (WSL 2) · docker compose"]
            ING["ingest<br/>Python asyncio TCP listener"]
            DB[("PostgreSQL<br/>raw events + tables + views")]
            API["api<br/>Python FastAPI"]
            WEB["web<br/>browser dashboards"]
        end
        BR["Web browser"]
    end
    VO -- "NDJSON over TCP 127.0.0.1" --> ING
    ING -- "ack per message" --> VO
    ING --> DB
    API --> DB
    WEB --> API
    BR --> WEB
```

**Data flow:**

1. The plugin listens for game events (dock, price update, transaction, inventory change, sector change) and reads the relevant API data.
2. It sends one JSON message per line over a TCP connection to `127.0.0.1:47700`. This port is published from the `ingest` container.
3. `ingest` validates each message, stores it unchanged in `raw_events`, updates the working tables, and replies with an acknowledgement.
4. Unacknowledged messages stay in the plugin's outbox and are resent. Duplicates are ignored using the message ID.
5. `api` serves REST endpoints and a WebSocket over the database. `web` is the browser UI.

Why this design: [decision 0002](decisions/0002-local-tcp-architecture.md). Message format: [protocol.md](protocol.md).

| Component | Spec |
|---|---|
| Lua plugin | [specs/trade-data-capture.md](specs/trade-data-capture.md) |
| Ingest service and database | [specs/ingest-and-database.md](specs/ingest-and-database.md) |
| API and analysis | [specs/api-and-analysis.md](specs/api-and-analysis.md) |
| Web UI | [specs/web-ui.md](specs/web-ui.md) |

### Key conventions

- **Prices** are named from the player's side: `buy_price` is what the station charges, `sell_price` is what it pays ([decision 0003](decisions/0003-price-naming.md)).
- **IDs:** the database keys on the game's own IDs and shows human names such as `Itan J-11` ([decision 0006](decisions/0006-game-ids-as-keys.md)).
- **Ranking:** profit per cu and per full hold are the main metrics, since cargo space is the limiting resource.

---

## 3. Repository layout

```
erums-virtual-organizer/
├── README.md
├── CLAUDE.md                  # guidance for Claude Code sessions
├── LICENSE                    # GPLv3
├── docs/
│   ├── DESIGN.md              # this overview
│   ├── user-guide.md          # running, troubleshooting, /evo commands
│   ├── background.md          # lessons from the spreadsheet prototype
│   ├── protocol.md            # wire protocol
│   ├── api-findings.md        # Phase 0 results: what each VO API call really returns
│   ├── epics/                 # one folder per epic: README, phase documents, test steps
│   ├── decisions/             # decision records
│   └── specs/                 # one spec per component
├── plugins/
│   └── EVO/
│       ├── main.lua           # existing skeleton; entry point
│       ├── json.lua           # minimal JSON encoder
│       ├── outbox.lua         # unsent messages, saved to a cache file
│       ├── net.lua            # back-end client: buffering, acks, reconnect; /evod ping
│       ├── capture.lua        # event handlers → messages
│       ├── probe.lua          # debug probes: dump, events
│       └── query.lua          # in-game query commands (/evot routes, /evo stock, ...)
├── plugins/tests/             # pytest + lupa: runs the plugin in Lua 5.1 with stand-ins for the game API
├── backend/
│   ├── pyproject.toml
│   ├── Dockerfile
│   ├── alembic.ini
│   ├── src/evo/
│   │   ├── ingest/            # asyncio TCP server
│   │   ├── api/               # FastAPI app (read-only)
│   │   ├── models/            # Pydantic message models
│   │   ├── db/                # SQLAlchemy tables, Alembic migrations
│   │   ├── ids.py             # the game's ID formulas
│   │   ├── seed.py            # loads db-batch/seed/
│   │   └── analysis/          # route ranking, producer map, ledger totals
│   └── tests/
├── db-batch/
│   ├── add_ids.py             # writes the game's IDs into the seed CSVs
│   ├── init/                  # SQL run when the database volume is created
│   └── seed/                  # systems.csv, stations.csv, commodities.csv
├── samples/                   # recorded NDJSON for fake_client.py and tests
├── web/                       # front end (Phase 3)
├── tools/
│   ├── listen.py              # Phase 0 listener for /evod ping; replies with acks
│   └── fake_client.py         # replays sample NDJSON into ingest, for testing without the game
├── docker-compose.yml
├── .env.example               # copy to .env to change the database password or port
├── ruff.toml
└── .github/workflows/ci.yml
```

This monorepo holds the whole system. It was called `vendetta-trade-plugin` until the rename to EVO ([decision 0017](decisions/0017-rebrand-to-evo.md)); GitHub redirects the old URLs.

**Plugin file split:** if VO only loads `main.lua`, use `dofile` or `loadfile` with the plugin's own path to load the other files (to verify in game). If that is awkward, keep a single file until it grows.

---

## 4. Roadmap

The roadmap lives in the epics, one document per phase: see [epics/README.md](epics/README.md).

| Epic | Phases | Now |
|---|---|---|
| [Core](epics/core/README.md) | [0](epics/core/phase-0.md), [1](epics/core/phase-1.md), [2](epics/core/phase-2.md), [3](epics/core/phase-3.md), [4](epics/core/phase-4.md), [5](epics/core/phase-5.md) | Phases 0–2 complete; Phase 3 (web UI) next |
| [Assisted trading](epics/assisted-trading/README.md) | [A1](epics/assisted-trading/phase-a1.md), [A2](epics/assisted-trading/phase-a2.md), [A3](epics/assisted-trading/phase-a3.md) | Planned; starts after core Phase 3 |
| [Mining](epics/mining/README.md) | written when work starts | Later |

---

## 5. Local development environment

- **Host:** Windows, with the Vendetta Online client installed natively.
- **Containers:** Docker Desktop with the WSL 2 back end, run with `docker compose up`.
- **Networking:** containers publish ports on `127.0.0.1` only. The game client on Windows connects to `127.0.0.1:47700`, which Docker Desktop forwards to the `ingest` container. The browser uses the API and web ports the same way.
- **Python:** 3.12+. Dependencies are managed in `backend/pyproject.toml`; `uv` or `pip` both work. Tooling: `ruff` (lint and format), `pytest`, optionally `mypy`.
- **Plugin development:** copy or symlink `plugins/EVO` into the game's `plugins` folder (see README), then reload with `/lua ReloadInterface()`.
- **Secrets:** none needed for local use. The database password goes in a git-ignored `.env` file.

---

## 6. Open questions

Questions about the game's API are listed in [specs/trade-data-capture.md](specs/trade-data-capture.md#open-questions) and answered in Phase 0. Project-level questions:

1. ~~Front end: React + TypeScript, or Python server-rendered pages first?~~ React + TypeScript ([decision 0012](decisions/0012-react-front-end.md)).
2. Rename the repo to reflect the whole system? *(any time)*

---

## 7. References

- Vendetta Lua API index: https://vo-wiki.com/racecar2/index.php/API_Index2
- `TCPSocket` class: https://vo-wiki.com/racecar2/index.php/TCPSocket
- Event types: https://vo-wiki.com/racecar2/index.php/Eventtype
- Plug-in scripting tutorial: https://www.vo-wiki.com/racecar2/index.php/Plug-in_scripting_tutorial
- Station locations (reference data): https://www.vo-wiki.com/wiki/Station_Locations
- Trade goods with volume, mass and XP (reference data): https://www.vo-wiki.com/wiki/Trade_Goods_by_Class_of_Goods
- In-game trading basics: https://www.vendetta-online.com/manual/gam_trading.html
