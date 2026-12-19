# Core epic: market data and analysis

- **Status:** Phases 0–2 complete (2026-12-15); Phase 3 next.
- **Focus decision:** [0007](../../decisions/0007-trading-first.md) (trading first)

## Goal

Record Vendetta Online market and cargo data automatically while you play, keep its full history, and show it where it helps: latest prices, profitable routes, price history, stockpiles and a trade ledger, in the browser and through `/evo` commands in game.

## Scope

- The plugin captures and sends; the back end stores and analyses; the web UI and in-game query commands display.
- **Observes only.** Nothing in this epic buys, sells or flies for the player. Plotting a course and trading on the player's confirmation belong to the [assisted-trading epic](../assisted-trading/README.md).
- Everything runs locally on one Windows PC with Docker Desktop.

## Phases

| Phase | Purpose | Status |
|---|---|---|
| [0](phase-0.md) | Prove the risky assumptions (plugin only) | Complete 2026-12-14 ([tests](phase-0-testing.md)) |
| [1](phase-1.md) | Ingest and database | Complete 2026-12-14 ([tests](phase-1-testing.md)) |
| [2](phase-2.md) | API and core analysis | Complete 2026-12-15 ([tests](phase-2-testing.md)) |
| [3](phase-3.md) | Web UI and in-game query commands | Next |
| [4](phase-4.md) | Deeper analysis: jumps, risk, loops, map, standings-aware routes | Planned |
| [5](phase-5.md) | Hardening, and preparing for other players | Later |

## Specs

[trade-data-capture.md](../../specs/trade-data-capture.md) (plugin), [ingest-and-database.md](../../specs/ingest-and-database.md), [api-and-analysis.md](../../specs/api-and-analysis.md), [web-ui.md](../../specs/web-ui.md), [in-game-commands.md](../../specs/in-game-commands.md), and the wire [protocol](../../protocol.md).
