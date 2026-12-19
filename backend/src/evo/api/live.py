"""WS /live: tell browsers when new data is stored.

Ingest sends a PostgreSQL NOTIFY on the evo_live channel for each
docking, snapshot, transaction, inventory change, best price and sector
change it stores (evo.ingest.server). One listener connection per API
process passes each event on to every open WebSocket, so the web UI knows
what to refresh. Events are short: {"type", "char", "id", "ts"}.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
from urllib.parse import urlsplit

import psycopg
from fastapi import WebSocket, WebSocketDisconnect

from evo.ingest.server import LIVE_CHANNEL

log = logging.getLogger("evo.api.live")

RETRY_SECONDS = 5.0
QUEUE_SIZE = 100


LOCAL_HOSTS = {"127.0.0.1", "localhost", "::1"}


def local_origin(origin: str | None) -> bool:
    """True for no Origin (not a browser) or a page served from this PC."""
    if not origin:
        return True
    return urlsplit(origin).hostname in LOCAL_HOSTS


def conninfo(sqlalchemy_url: str) -> str:
    """A psycopg connection string from a SQLAlchemy URL."""
    return sqlalchemy_url.replace("postgresql+psycopg://", "postgresql://", 1)


class LiveHub:
    """Fans PostgreSQL notifications out to WebSocket clients."""

    def __init__(self, url: str):
        self.url = conninfo(url)
        self.clients: set[asyncio.Queue[str]] = set()
        self._task: asyncio.Task | None = None
        self.listening = asyncio.Event()

    def _ensure_listener(self) -> None:
        if self._task is None or self._task.done():
            self._task = asyncio.create_task(self._listen())

    async def _listen(self) -> None:
        while True:
            try:
                async with await psycopg.AsyncConnection.connect(self.url, autocommit=True) as conn:
                    await conn.execute(f"LISTEN {LIVE_CHANNEL}")
                    self.listening.set()
                    self.publish(json.dumps({"type": "listening"}))
                    async for note in conn.notifies():
                        self.publish(note.payload)
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001 - logged, then retried
                log.warning("live listener lost the database (%s); retrying", exc)
            self.listening.clear()
            await asyncio.sleep(RETRY_SECONDS)

    def publish(self, payload: str) -> None:
        for q in list(self.clients):
            with contextlib.suppress(asyncio.QueueFull):  # a stuck browser misses events
                q.put_nowait(payload)

    async def serve(self, ws: WebSocket) -> None:
        if not local_origin(ws.headers.get("origin")):
            # Browsers let any web site open a WebSocket to 127.0.0.1; only
            # pages served from this PC may listen.
            await ws.close(code=1008)
            return
        await ws.accept()
        self._ensure_listener()
        q: asyncio.Queue[str] = asyncio.Queue(QUEUE_SIZE)
        self.clients.add(q)
        try:
            await ws.send_text(json.dumps({"type": "hello"}))
            if self.listening.is_set():  # otherwise the listener says so when it starts
                await ws.send_text(json.dumps({"type": "listening"}))
            receiver = asyncio.create_task(_drain(ws))
            while not receiver.done():
                getter = asyncio.create_task(q.get())
                done, _ = await asyncio.wait({getter, receiver}, return_when="FIRST_COMPLETED")
                if getter in done:
                    await ws.send_text(getter.result())
                else:
                    getter.cancel()
        except (WebSocketDisconnect, RuntimeError):
            pass
        finally:
            self.clients.discard(q)

    async def close(self) -> None:
        if self._task is not None:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await self._task


async def _drain(ws: WebSocket) -> None:
    """Read (and ignore) what the browser sends, to notice when it leaves."""
    with contextlib.suppress(WebSocketDisconnect, RuntimeError):
        while True:
            await ws.receive_text()
