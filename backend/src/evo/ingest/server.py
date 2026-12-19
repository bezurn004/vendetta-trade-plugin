"""Ingest service: an asyncio TCP server for the plugin's NDJSON messages.

For each line: validate it, store it in one transaction, then reply with
{"ack": id}. An invalid line gets {"nack": id, "error": reason}; the plugin
drops nacked messages. If the database fails, no reply is sent and the
connection is closed, so the plugin keeps the message and sends it again.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import signal
import sys
import time
from collections import Counter
from pathlib import Path

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from evo import __version__, config
from evo.ingest import queries
from evo.ingest.store import store_message
from evo.models.messages import MessageError, Query, parse_message

log = logging.getLogger("evo.ingest")

MAX_LINE = 4 * 1024 * 1024  # a station snapshot is a few kB

# PostgreSQL NOTIFY channel for the web UI's live updates (docs/specs/web-ui.md).
LIVE_CHANNEL = "evo_live"
LIVE_TYPES = {
    "docked",
    "station_snapshot",
    "transaction",
    "inventory_snapshot",
    "best_price",
    "sector_changed",
}


class JsonFormatter(logging.Formatter):
    """One JSON object per log line."""

    def format(self, record: logging.LogRecord) -> str:
        out = {
            "time": time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(record.created)) + "Z",
            "level": record.levelname.lower(),
            "logger": record.name,
            "msg": record.getMessage(),
        }
        out.update(getattr(record, "fields", {}))
        if record.exc_info:
            out["exc"] = self.formatException(record.exc_info)
        return json.dumps(out)


class IngestServer:
    def __init__(self, engine: AsyncEngine, seed_dir: Path | None = None):
        self.engine = engine
        self.seed_dir = seed_dir
        self.counts: Counter[str] = Counter()
        self._server: asyncio.base_events.Server | None = None

    async def handle_line(self, line: bytes) -> dict:
        """Process one line and return the reply. Raises on database errors."""
        try:
            data = json.loads(line)
        except (json.JSONDecodeError, UnicodeDecodeError) as exc:
            self.counts["nack"] += 1
            log.warning("nack: not JSON", extra={"fields": {"error": str(exc)}})
            return {"nack": None, "error": f"not JSON: {exc}"}
        try:
            msg = parse_message(data)
        except MessageError as exc:
            self.counts["nack"] += 1
            log.warning(
                "nack: invalid message",
                extra={"fields": {"id": exc.msg_id, "type": data.get("type"), "error": exc.reason}},
            )
            return {"nack": exc.msg_id, "error": exc.reason}

        if isinstance(msg, Query):
            # Answered on this connection, never stored (protocol v2).
            try:
                async with self.engine.connect() as conn:
                    lines = await queries.answer(conn, msg)
            except Exception:
                log.exception("query failed", extra={"fields": {"id": msg.id}})
                lines = ["EVO: the back end could not answer; see its log."]
            self.counts["query"] += 1
            log.info("query", extra={"fields": {"id": msg.id, "name": msg.payload.name}})
            return {"reply": msg.id, "lines": lines}

        async with self.engine.begin() as conn:
            stored = await store_message(conn, msg, self.seed_dir)
            if stored and msg.type in LIVE_TYPES:
                # Delivered to listeners (the API's WS /live) when this commits.
                event = {"type": msg.type, "char": msg.char, "id": msg.id, "ts": msg.ts}
                await conn.execute(
                    text("SELECT pg_notify(:channel, :payload)"),
                    {"channel": LIVE_CHANNEL, "payload": json.dumps(event)},
                )
        self.counts[msg.type if stored else "duplicate"] += 1
        log.info(
            "stored" if stored else "duplicate",
            extra={"fields": {"id": msg.id, "type": msg.type, "char": msg.char}},
        )
        return {"ack": msg.id}

    async def handle_client(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter):
        peer = writer.get_extra_info("peername")
        log.info("connected", extra={"fields": {"peer": str(peer)}})
        try:
            while True:
                try:
                    line = await reader.readuntil(b"\n")
                except asyncio.IncompleteReadError:
                    break
                except asyncio.LimitOverrunError:
                    log.warning("line too long; closing", extra={"fields": {"peer": str(peer)}})
                    break
                if not line.strip():
                    continue
                try:
                    reply = await self.handle_line(line)
                except Exception:
                    # No reply: the plugin keeps the message and resends it.
                    log.exception("database error; closing the connection")
                    self.counts["db_error"] += 1
                    break
                writer.write(json.dumps(reply).encode() + b"\n")
                await writer.drain()
        except (ConnectionError, asyncio.CancelledError):
            pass
        finally:
            writer.close()
            with contextlib.suppress(ConnectionError, asyncio.CancelledError):
                await writer.wait_closed()
            log.info("closed", extra={"fields": {"peer": str(peer), "counts": dict(self.counts)}})

    async def start(self, host: str, port: int) -> asyncio.base_events.Server:
        self._server = await asyncio.start_server(self.handle_client, host, port, limit=MAX_LINE)
        return self._server


async def serve(host: str = config.INGEST_HOST, port: int = config.INGEST_PORT) -> None:
    engine = create_async_engine(config.database_url(), pool_pre_ping=True)
    server = await IngestServer(engine).start(host, port)
    log.info("listening", extra={"fields": {"host": host, "port": port, "version": __version__}})
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        with contextlib.suppress(NotImplementedError):  # Windows without WSL
            loop.add_signal_handler(sig, stop.set)
    async with server:
        await stop.wait()
    await engine.dispose()
    log.info("stopped")


def main() -> None:
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter())
    logging.basicConfig(level=logging.INFO, handlers=[handler])
    asyncio.run(serve())


if __name__ == "__main__":
    main()
