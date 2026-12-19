"""Settings from environment variables."""

from __future__ import annotations

import os
from pathlib import Path


def database_url() -> str:
    """SQLAlchemy URL for PostgreSQL, using the psycopg 3 driver."""
    url = os.environ.get("DATABASE_URL")
    if url:
        return url
    user = os.environ.get("POSTGRES_USER", "evo")
    password = os.environ.get("POSTGRES_PASSWORD", "evo")
    host = os.environ.get("POSTGRES_HOST", "db")
    port = os.environ.get("POSTGRES_PORT", "5432")
    name = os.environ.get("POSTGRES_DB", "evo")
    return f"postgresql+psycopg://{user}:{password}@{host}:{port}/{name}"


def seed_dir() -> Path:
    default = Path(__file__).resolve().parents[3] / "db-batch" / "seed"
    return Path(os.environ.get("EVO_SEED_DIR", default))


INGEST_HOST = os.environ.get("INGEST_HOST", "0.0.0.0")
INGEST_PORT = int(os.environ.get("INGEST_PORT", "47700"))


def web_dir() -> Path:
    """The built web UI (web/dist), served by the API at /."""
    default = Path(__file__).resolve().parents[3] / "web" / "dist"
    return Path(os.environ.get("EVO_WEB_DIR", default))
