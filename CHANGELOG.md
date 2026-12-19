# Changelog

All notable changes to Erum's Virtual Organizer (EVO, called VendettaTrade before 0.6.0) are listed here, newest first. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions follow [Semantic Versioning](https://semver.org/). The plugin and the back end share one version number. How to update this file: [docs/conventions.md](docs/conventions.md#changelog-and-releases).

While the version starts with `0.`, any minor version may change the protocol or the database; migrations and the previous protocol version keep existing data working.

## [Unreleased]

### Changed
- **Renamed to Erum's Virtual Organizer (EVO), version 0.6.0** ([#46](https://github.com/bezurn004/erums-virtual-organizer/issues/46), [decision 0017](docs/decisions/0017-rebrand-to-evo.md)). Commands are split by domain: `/evo` (core: window, status, settings, connection, `stock`, `ledger`), `/evot` (trade: `routes`, `here`, `best`), `/evod` (debug: `dump`, `ping`, `events`), with `/evom` and `/evos` reserved for mining and missions. `/vtrade` still works for one release and names each command's new home. The plugin folder is `plugins/EVO`, the settings section `[EVO]` (old settings are copied once), the Python package `evo` with `evo-ingest`, `evo-seed` and `evo-api`, environment variables `EVO_*`, and the database, its user and the Docker volume are `evo`. The web UI copies its saved tree state to the new storage keys. Unsent updates and the wire protocol are unchanged. **Existing installs:** follow [Upgrade from VendettaTrade to EVO](docs/user-guide.md#7-upgrade-from-vendettatrade-to-evo) once to copy your data to the new volume.

## [0.5.1]

### Changed
- Roadmap: Phase 4 and Phase A1 gain items from a comparison with other community plugins ([#39](https://github.com/bezurn004/erums-virtual-organizer/issues/39) to [#44](https://github.com/bezurn004/erums-virtual-organizer/issues/44)), and decision 0017 plans the rebrand to Erum's Virtual Organizer (EVO) ([#46](https://github.com/bezurn004/erums-virtual-organizer/issues/46)). Comparison in `docs/community-plugins.md`. Decision 0017 accepted; the README describes the new name and commands ahead of the rename.
- Dependabot no longer proposes major versions of TypeScript or TanStack Table, which the web UI cannot take yet.
- Dependabot now raises one pull request a week covering Python, npm, Docker and GitHub Actions updates, instead of one per package.

### Added
- Route planner boxes that work like the in-game flags: "This system only" (`-l`), "Buy at the station I'm docked at" (`-bl`) and item types (`-t`); `/routes` gains `this_system`, `buy_here` and `types`. A test checks that page and command list the same routes ([#17](https://github.com/bezurn004/vendetta-trade-plugin/issues/17)).
- Market page: each station is a collapsible section showing its number of prices and the age of the newest, with Expand all / Collapse all ([#13](https://github.com/bezurn004/erums-virtual-organizer/issues/13)). Stock page: grouped by trade goods, ores and gear with totals, and a name search where words match in any order (`ore prem` finds "Premium Ferric Ore"); `/stockpile` items gain `type` ([#15](https://github.com/bezurn004/erums-virtual-organizer/issues/15)).
- Project conventions for contributors: issue and pull request templates, labels and milestones, Conventional Commits check on PR titles, Dependabot, CodeQL, CONTRIBUTING, SECURITY and this changelog. Guide in `docs/conventions.md`.
- Universe map seed data: `db-batch/seed/system_links.csv` (the 34 system-to-system links) and rough map positions (`map_x`, `map_y`) in `systems.csv`, loaded by `vtrade-seed` (migration `0004`). Route system counts and the in-game `-j` range now work in systems you have not flown to yet.
- Spec for shared filters (per character, used by every page and `/vtrade` command) and a tree layout for long lists: `docs/specs/shared-filters.md`, decision 0016 (proposed) ([#26](https://github.com/bezurn004/erums-virtual-organizer/pull/26)).
- Route planner and dock panel show one row per item (its best route), which opens to the item's other routes; groups start collapsed, with Expand all / Collapse all, and stay open after a reload. `/routes?group=item` returns the routes grouped and ordered by profit, then nearest buy station, then nearest sell station ([#12](https://github.com/bezurn004/erums-virtual-organizer/issues/12)).
- The Producers page is a tree instead of a wide grid: one row per item with how many stations produce, sell, pay a premium for or buy it; open the item, then a class, to see those stations, cheapest seller or best payer first ([#14](https://github.com/bezurn004/erums-virtual-organizer/issues/14)).

## [0.5.0] - 2026-12-17

Core Phase 3: web UI and in-game query commands ([#8](https://github.com/bezurn004/erums-virtual-organizer/pull/8)).

### Added
- Web UI at `http://127.0.0.1:8000/`: live dock panel, route planner, market board, price history, producer map, stockpile and ledger, refreshed over `WS /live`.
- `/state`, `/items` and `WS /live` in the API; `/routes` gains `max_systems` and `near_sector`.
- In-game `/vtrade routes`, `here`, `best`, `stock`, `ledger` and `more`, answered by the back end over protocol v2.

### Fixed
- The dock panel and `/vtrade here` no longer list your ship and equipment as cargo (`/vtrade here -a` shows them) ([#10](https://github.com/bezurn004/erums-virtual-organizer/issues/10)).
- Docked in Grayspace or Serco space, the dock panel's best trades include that space ([#11](https://github.com/bezurn004/erums-virtual-organizer/issues/11)).

## [0.4.1] - 2026-12-15

Core Phase 2: API and core analysis ([#6](https://github.com/bezurn004/erums-virtual-organizer/pull/6)).

### Added
- `api` container on `127.0.0.1:8000` with `/routes`, `/stockpile`, `/ledger`, `/prices/latest`, `/prices/history`, `/stations`, `/producer-map` and `/shortages`.
- Route ranking: cheapest sellers paired with best payers, limited by cargo space and credits, with jump counts; Grayspace and Serco left out unless allowed.
- Plugin sends `inventory_snapshot`, `transaction` and `best_price` messages; `/vtrade sync`.
- `docs/user-guide.md` for running, troubleshooting and commands.
- Roadmap split into epics (core, assisted trading, mining), decisions 0011 to 0015.

### Changed
- Shorter `/vtrade status`.
- Best prices are stored per unit (migration `0003`).

## [0.3.0] - 2026-12-14

Core Phase 1: ingest and database ([#5](https://github.com/bezurn004/erums-virtual-organizer/pull/5)).

### Added
- Docker back end: PostgreSQL 16 and an asyncio `ingest` service on `127.0.0.1:47700`.
- Protocol v1 (newline-delimited JSON) with acknowledgements; append-only `raw_events`.
- Plugin records a station's market on every dock and keeps unsent messages in an outbox file.
- Seed data for systems, stations and commodities, checked against the game's IDs.

## [0.2.1] - 2026-12-14

Core Phase 0: proving the risky assumptions ([#4](https://github.com/bezurn004/erums-virtual-organizer/pull/4)).

### Added
- `/vtrade dump`, `ping`, `events` and `idscan` probes; results recorded in `docs/api-findings.md`.

## [0.1.0] - 2026-12-12

### Added
- Plugin skeleton: `/vtrade` window and saved settings ([#1](https://github.com/bezurn004/erums-virtual-organizer/pull/1)).

[Unreleased]: https://github.com/bezurn004/erums-virtual-organizer/compare/v0.4.1...HEAD
[0.4.1]: https://github.com/bezurn004/erums-virtual-organizer/releases/tag/v0.4.1
[0.3.0]: https://github.com/bezurn004/erums-virtual-organizer/releases/tag/v0.3.0
[0.2.1]: https://github.com/bezurn004/erums-virtual-organizer/releases/tag/v0.2.1
[0.1.0]: https://github.com/bezurn004/erums-virtual-organizer/releases/tag/v0.1.0
