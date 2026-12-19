# Contributing

Thanks for your interest. This is a small hobby project, run by one person, and these notes keep it tidy. The reasons behind each rule, and how to use them day to day, are in [docs/conventions.md](docs/conventions.md).

## Before you start

1. Read [docs/DESIGN.md](docs/DESIGN.md) for the goals and architecture, and the spec in [docs/specs/](docs/specs/) for the area you are changing.
2. Find or open an **issue** for the change, using the bug or feature template. Ideas that fit no [epic](docs/epics/README.md) are discussed in the issue first.
3. The plugin only observes and records. It never buys, sells or flies for the player, except as described in the [assisted trading epic](docs/epics/assisted-trading/README.md).

## Making a change

1. Branch from `main` with a short name: `feat/group-routes`, `fix/greyspace-routes`, `docs/user-guide`.
2. Keep the change small and focused on one issue.
3. Commit messages and PR titles use [Conventional Commits](https://www.conventionalcommits.org/): `type(scope): summary`.
   - Types: `feat`, `fix`, `docs`, `test`, `refactor`, `perf`, `build`, `ci`, `chore`.
   - Scopes: `plugin`, `ingest`, `api`, `web`, `db`, `docs`, `ci`.
   - Example: `fix(api): include grey space when docked there`.
4. Add tests with every ingest or analysis change. Update the spec and add a [decision record](docs/decisions/README.md) when a design choice changes.
5. Add a line to [CHANGELOG.md](CHANGELOG.md) under **Unreleased**.

## Checks to run

```sh
ruff check . && ruff format --check .
pytest plugins/tests -p no:asyncio
cd backend && pytest            # needs EVO_TEST_DATABASE_URL, or: docker compose exec ingest pytest
cd web && npm run lint && npm run typecheck && npm test
```

CI runs the same checks on every pull request, plus a check of the PR title and a CodeQL security scan.

## Opening the pull request

- Fill in the template. Write `Fixes #12` so the issue closes when the PR merges.
- Pull requests are squash-merged, so the PR title becomes the commit on `main`.

## Project rules worth knowing

- Prices: `buy_price` is what a station charges the player; `sell_price` is what it pays.
- Database changes go through an Alembic migration; `raw_events` is append-only.
- Protocol changes bump `v` in the envelope and keep the server accepting the previous version.
- Lua: create globals only with `declare()`, wrap socket and capture code in `pcall`, and mark unconfirmed game API behaviour with `GUESS:`.
- Container ports are published on `127.0.0.1` only.

By contributing you agree that your work is released under the project's [GPL-3.0 license](LICENSE).
