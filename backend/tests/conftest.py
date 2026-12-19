"""Test fixtures.

Database tests need an empty PostgreSQL database that they may wipe, named
by EVO_TEST_DATABASE_URL, for example
postgresql+psycopg://evo:evo@127.0.0.1:5432/evo_test
Without it they are skipped. In Docker: docker compose run --rm ingest pytest
(compose sets it to a separate evo_test database).
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, text
from sqlalchemy.ext.asyncio import create_async_engine

from evo import seed

BACKEND = Path(__file__).resolve().parents[1]
REPO = BACKEND.parent
SEED_DIR = REPO / "db-batch" / "seed"
TEST_DB = os.environ.get("EVO_TEST_DATABASE_URL")

needs_db = pytest.mark.skipif(not TEST_DB, reason="EVO_TEST_DATABASE_URL is not set")


def reset_database() -> None:
    engine = create_engine(TEST_DB)
    with engine.begin() as conn:
        conn.execute(text("DROP SCHEMA public CASCADE; CREATE SCHEMA public"))
    engine.dispose()
    cfg = Config(str(BACKEND / "alembic.ini"))
    cfg.attributes["database_url"] = TEST_DB
    command.upgrade(cfg, "head")


@pytest.fixture
async def engine():
    """A freshly migrated and seeded database for each test."""
    reset_database()
    eng = create_async_engine(TEST_DB)
    async with eng.begin() as conn:
        await seed.load_all(conn, SEED_DIR)
    yield eng
    await eng.dispose()
