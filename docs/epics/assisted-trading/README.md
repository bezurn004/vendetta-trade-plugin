# Assisted trading epic

- **Status:** Planned. Starts after core Phase 3. [Decision 0015](../../decisions/0015-assisted-trading.md) accepted 2026-12-15.

## Goal

Remove the tedious clicks between choosing a trade and making it. The player picks a route (in game or in the web UI); the plugin plots the course and, at each station, offers the planned buy or sell for the player to confirm. The player always flies the ship.

## Rules

From [decision 0015](../../decisions/0015-assisted-trading.md):

- **The player starts every trade.** Either by confirming a prompt while docked, or in advance with `/evot choose N -ap/-as/-aa`, which runs the trade when the player docks at that station. The player always flies and docks, so nothing trades while they are away.
- **Check before trading.** Re-read the live station price and stop if it moved past the plan's limit, if credits or cargo space are short, or if another transaction is in progress. Each plan has a spending cap and only sells what it bought.
- **Never fly.** Plotting a course in the PDA is fine; steering, jumping and docking stay with the player.
- **Off by default.** Every assisted command is disabled until the player turns on `assist_enabled`.

## Phases

| Phase | Purpose |
|---|---|
| [A1](phase-a1.md) | Plot routes: `-n N` on the query commands sets the PDA course |
| [A2](phase-a2.md) | Player-confirmed buy and sell at a station |
| [A3](phase-a3.md) | Trade plans from the web UI, carried out stop by stop with confirmation |

Commands, consignment stages and edge cases: [specs/in-game-commands.md](../../specs/in-game-commands.md#consignments-evot-choose-assisted-trading-epic). Feasibility notes for each piece: [decision 0013, review section](../../decisions/0013-in-game-query-commands.md#review-feasibility-and-implementation-claude-2026-12-15).
