# Guidance for Claude Code in this repo

Read `docs/DESIGN.md` before starting work. It holds the goals, architecture and the list of epics, and links to the rest:

- `docs/epics/`: one folder per epic (core, assisted trading, mining), each with a README and one document per phase holding its checklist and test steps.
- `docs/specs/`: one spec per component. Read the spec for the area you are changing.
- `docs/decisions/`: one record per decision. Read the relevant ones before changing a design choice; record new choices as new files (see `docs/decisions/README.md`).
- `docs/protocol.md`: the wire protocol.

Work on the current phase of the epic you were asked about (the core epic unless told otherwise), and tick its checkboxes in that phase document as items are finished. A feature that fits no epic's purpose is raised with Blair first. When a change alters a spec, update the spec in the same pull request.

## Project in one paragraph
EVO (Erum's Virtual Organizer) records Vendetta Online market and cargo data automatically. A Lua plugin in the game client sends newline-delimited JSON over TCP to `127.0.0.1:47700`. A Python ingest service in Docker stores it in PostgreSQL. A FastAPI service and a browser UI show prices, routes, stockpiles and a ledger. Everything runs locally on a Windows PC with Docker Desktop (WSL 2).

## Conventions
- **Price naming:** `buy_price` = what the station charges the player; `sell_price` = what the station pays the player. Use these names everywhere.
- **Plugin (Lua 5.1):** create globals only with `declare()`. Never let socket or capture code raise errors in the game: use `pcall` and quiet failure. Mark any API behaviour not confirmed by the wiki or in-game testing with a `GUESS:` comment, and record confirmed behaviour in `docs/api-findings.md`.
- **Protocol changes:** bump `v` in the envelope, update `docs/protocol.md`, and keep the server accepting the previous version.
- **Database changes:** always through an Alembic migration. `raw_events` is append-only.
- **Python:** 3.12+, `ruff` for linting and formatting, `pytest` for tests. Add tests with every ingest or analysis change.
- **Networking:** publish container ports on `127.0.0.1` only.
- **Scope:** the plugin observes and records; it must not buy, sell or fly for the player. The exception is the assisted-trading epic (decision 0015): plotting a course, and trades the player starts or confirms, behind the `assist_enabled` setting. Flying always stays with the player.
- **Git and GitHub:** see `docs/conventions.md`. PR titles use Conventional Commits (`feat(web): ...`, `fix(api): ...`); PRs are squash-merged. Link issues with `Fixes #N`, and add a line to `CHANGELOG.md` under Unreleased. New bugs and wishlist items from testing become GitHub Issues with labels (`bug`/`enhancement`, `epic:*`, `area:*`).
- **Docs:** user-facing text in plain language. Keep README install and usage steps, and `docs/user-guide.md` (running, troubleshooting, commands), current.

## Useful commands (once they exist)
- `docker compose up -d` starts db, ingest and api (API docs at http://127.0.0.1:8000/docs)
- `docker compose exec ingest pytest` runs the back-end tests in Docker; locally, `pytest` in `backend/` with `EVO_TEST_DATABASE_URL` set
- `pytest plugins/tests -p no:asyncio` runs the plugin tests (Lua 5.1 through lupa)
- `python tools/fake_client.py samples/*.ndjson` replays captured messages into ingest
- Web UI (`web/`): `npm ci`, then `npm run dev`, `npm run lint`, `npm run typecheck`, `npm test`, `npm run e2e`; `npm run gen:api` (API running) after any API change
- In game: `/lua ReloadInterface()` reloads the plugin; `/evo status` shows the connection state
