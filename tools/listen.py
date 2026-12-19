"""Phase 0 test listener for /evod ping.

Listens on a TCP port, prints every line it receives, and answers each
line with {"ack": "<id>"} the way the real ingest service will.

Run on Windows (in the repo folder):
    python tools/listen.py
Run inside Docker, to test a port published from a container:
    docker run --rm -p 127.0.0.1:47700:47700 -v "%cd%\\tools:/tools" python:3.12-slim python /tools/listen.py --host 0.0.0.0

Stop it with Ctrl+C (it can take up to a second). Closing the window also stops it.
"""

from __future__ import annotations

import argparse
import json
import socket
import threading
import time


def stamp() -> str:
    """Local time of day, for the console log."""
    return time.strftime("%H:%M:%S")


def make_reply(line: str) -> str:
    """Return the reply line for one received line, without the newline."""
    try:
        msg = json.loads(line)
    except json.JSONDecodeError as exc:
        return json.dumps({"nack": None, "error": f"not JSON: {exc.msg}"})
    if not isinstance(msg, dict) or "id" not in msg:
        return json.dumps({"nack": None, "error": "no id"})
    return json.dumps({"ack": msg["id"]})


def handle(conn: socket.socket, addr: tuple) -> None:
    peer = f"{addr[0]}:{addr[1]}"
    print(f"{stamp()} connection from {peer}", flush=True)
    buf = b""
    with conn:
        while True:
            try:
                data = conn.recv(65536)
            except OSError as exc:
                print(f"  {peer} error: {exc}", flush=True)
                break
            if not data:
                break
            buf += data
            while b"\n" in buf:
                raw, buf = buf.split(b"\n", 1)
                line = raw.decode("utf-8", errors="replace").rstrip("\r")
                print(f"{stamp()} {peer} -> {line}", flush=True)
                reply = make_reply(line)
                conn.sendall(reply.encode("utf-8") + b"\n")
                print(f"{stamp()} {peer} <- {reply}", flush=True)
    print(f"{stamp()} {peer} closed", flush=True)


def serve(host: str, port: int, ready: threading.Event | None = None) -> None:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as srv:
        srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        srv.bind((host, port))
        srv.listen()
        print(f"Listening on {host}:{port}. Type /evod ping in the game.", flush=True)
        if ready:
            ready.set()
        # On Windows a blocking accept() ignores Ctrl+C until a connection
        # arrives. A short timeout lets Python notice Ctrl+C within a second.
        srv.settimeout(0.5)
        while True:
            try:
                conn, addr = srv.accept()
            except TimeoutError:
                continue
            conn.settimeout(None)
            threading.Thread(target=handle, args=(conn, addr), daemon=True).start()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--host", default="127.0.0.1", help="address to listen on (default 127.0.0.1)"
    )
    parser.add_argument("--port", type=int, default=47700, help="port to listen on (default 47700)")
    args = parser.parse_args()
    try:
        serve(args.host, args.port)
    except KeyboardInterrupt:
        print("Stopped.")


if __name__ == "__main__":
    main()
