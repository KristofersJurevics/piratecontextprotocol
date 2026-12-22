"""Terminal client and optional self-hosted relay for a fixed text snapshot."""

from __future__ import annotations

import asyncio
import json
import os
import re
import ssl
import stat
import sys
import time
from pathlib import Path

from websockets.asyncio.client import connect
from websockets.exceptions import WebSocketException

from . import (
    CAP,
    CONNECT,
    ENTRY,
    LIMIT,
    MAX_FILES,
    MAX_TTL,
    PROTOCOL,
    check_files,
    origin,
    parse_time,
    snapshot,
    unpack,
    utc,
)


def capture(paths):
    if not 1 <= len(paths) <= MAX_FILES:
        raise ValueError(f"Select 1–{MAX_FILES} individual text files.")
    rows = []
    for path in paths:
        if path.is_symlink() or not path.is_file():
            raise ValueError("Select regular text files. Use the cockpit to choose files from a folder.")
        flags = (
            os.O_RDONLY
            | getattr(os, "O_NOFOLLOW", 0)
            | getattr(os, "O_NONBLOCK", 0)
            | getattr(os, "O_BINARY", 0)
        )
        with os.fdopen(os.open(path, flags), "rb") as f:
            if not stat.S_ISREG(os.fstat(f.fileno()).st_mode):
                raise ValueError("Only regular files can be shared.")
            raw = f.read(LIMIT + 1)
        if len(raw) > LIMIT:
            raise ValueError("A file exceeds 32 KiB.")
        rows.extend([dict(label="FILE", text=path.name), dict(label="TEXT", text=raw.decode("utf-8-sig"))])
    check_files(rows)
    return rows


async def publish(host, rows, observed, ttl, ready):
    check_files(rows)
    if not 1 <= ttl <= MAX_TTL:
        raise ValueError("Use a lifetime of 1–600 seconds.")
    host = origin(host)
    tls = None
    if host.startswith("https:"):
        tls = ssl.create_default_context()
        tls.minimum_version = ssl.TLSVersion.TLSv1_3
    async with connect(
        "ws" + host[4:] + CONNECT,
        subprotocols=[PROTOCOL],
        ssl=tls,
        max_size=4096,
        compression=None,
        proxy=None,
        ping_timeout=10,
        open_timeout=5,
        close_timeout=2,
    ) as socket:
        if socket.subprotocol != PROTOCOL:
            raise ValueError("Unsupported relay protocol.")
        deadline = time.monotonic() + ttl
        await socket.send(json.dumps(dict(t="open", resume=False, ttl=ttl)))
        info = unpack(await asyncio.wait_for(socket.recv(), 5), 4096)
        if (
            set(info) != {"t", "cap", "generation", "expires"}
            or info["t"] != "ready"
            or type(info["generation"]) is not int
            or info["generation"] != 1
            or not isinstance(info["cap"], str)
            or not re.fullmatch(CAP, info["cap"])
        ):
            raise ValueError("The relay refused this share.")
        expires = parse_time(info["expires"])
        deadline = min(deadline, time.monotonic() + expires - time.time())
        if deadline <= time.monotonic():
            raise ValueError("The relay deadline has passed. Check your clock.")
        ready(f"{host}/0.4/{info['cap']}", info["expires"])
        last = 0
        try:
            while time.monotonic() < deadline:
                try:
                    msg = unpack(await asyncio.wait_for(socket.recv(), deadline - time.monotonic()), 4096)
                except asyncio.TimeoutError:
                    break
                match = ENTRY.fullmatch(msg["raw"]) if isinstance(msg.get("raw"), str) else None
                if (
                    set(msg) != {"t", "id", "generation", "raw", "format", "budget_ms"}
                    or not match
                    or match[1] != info["cap"]
                    or match[2]
                    or msg["t"] != "request"
                    or msg["format"] not in ("html", "markdown")
                    or type(msg["generation"]) is not int
                    or msg["generation"] != 1
                    or type(msg["budget_ms"]) is not int
                    or not 1 <= msg["budget_ms"] <= 3000
                    or not isinstance(msg["id"], str)
                    or not re.fullmatch(r"r[1-9][0-9]{0,14}", msg["id"])
                    or int(msg["id"][1:]) <= last
                ):
                    raise ValueError("Unexpected relay request.")
                if time.monotonic() >= deadline:
                    break
                last = int(msg["id"][1:])
                await socket.send(
                    json.dumps(snapshot(rows, observed, msg["id"]), ensure_ascii=False, separators=(",", ":"))
                )
        finally:
            try:
                await socket.send('{"t":"revoke"}')
                await asyncio.wait_for(socket.recv(), 1)
            except (TimeoutError, WebSocketException):
                pass


def share(args):
    def ready(url, expires):
        print(f"Read-only until {expires}. Keep this process open. Ctrl+C stops sharing.\n{url}", flush=True)

    try:
        host = origin(args.relay)
        rows = capture(args.files)
        observed = utc()
        # One preview, the exact same bytes on every read. No paths from the relay.
        print("Read-only snapshot ·", host)
        for name, value in zip(rows[::2], rows[1::2]):
            print(name["text"], json.dumps(value["text"], ensure_ascii=True))
        print("Anyone with the URL can read this snapshot. The relay sees these data when requested.")
        if input(f"Share for {args.ttl} seconds? [y/N] ").strip().lower() not in ("y", "yes"):
            return 0
        asyncio.run(publish(host, rows, observed, args.ttl, ready))
    except (KeyboardInterrupt, EOFError):
        return 0
    except (OSError, ValueError, WebSocketException):
        print("Could not share. Check the relay and selected UTF-8 files (32 KiB total).", file=sys.stderr)
        return 1
    return 0


def serve(args):
    import uvicorn

    from .gateway import gateway

    uvicorn.run(
        gateway(args.origin),
        host=args.host,
        port=args.port,
        access_log=False,
        log_level="warning",
        ws="websockets",
        ws_max_size=65536,
        ws_max_queue=2,
        ws_ping_interval=20,
        ws_ping_timeout=10,
        ws_per_message_deflate=False,
        server_header=False,
    )
    return 0


def add_link_commands(sub):
    link = sub.add_parser("link", help="Share selected text files or run a relay")
    commands = link.add_subparsers(dest="link_command", required=True)
    client = commands.add_parser("share", help="Preview and share selected UTF-8 files")
    client.add_argument("files", type=Path, nargs="+")
    client.add_argument("--ttl", type=int, default=300, help="Seconds before expiry (1–600)")
    client.add_argument("--relay", help="Relay HTTPS origin (default https://pcp.cx)")
    client.set_defaults(func=share)
    server = commands.add_parser("relay", help="Run the optional file relay behind a TLS proxy")
    server.add_argument("--origin", required=True)
    server.add_argument("--host", default="127.0.0.1")
    server.add_argument("--port", default=8790, type=int)
    server.set_defaults(func=serve)
