"""Isolated test node using the stock PCP application and a private read listener."""

import argparse
import json
import os
import socket
import sys
import threading
from contextlib import closing
from dataclasses import replace
from pathlib import Path

import uvicorn

from pcp.app import create_app
from pcp.config import Settings
from pcp.identifiers import is_valid_cap
from pcp.storage import Storage

NODE = os.environ["PAIR_NODE"]
LABEL = {"buyer": "ChatGPT", "dispatch": "Claude"}[NODE]
CFG = Settings.from_env()
DATA = CFG.db_path.parent
TTL = int(os.environ.get("PAIR_TTL", "172800"))


def init():
    if CFG.db_path.exists() or (DATA / "brief.json").exists():
        raise SystemExit("Use fresh volumes for each trial.")
    brief = json.load(sys.stdin)
    if brief["node"] != NODE:
        raise SystemExit("Wrong role brief")
    store = Storage(CFG.db_path)
    store.applications.install(Path(__file__).parent / "exchange")
    ws = store.create_workspace(slug=NODE, name=f"Freight · {NODE}", config={"expect_policy": "all"})
    (DATA / "brief.json").write_text(json.dumps(brief), encoding="utf-8")
    for role in ("owner", "export"):
        modules, scope = store.app_access("exchange", writable=role == "owner")
        if role == "owner":
            modules += ("core.attribution",)
        else:
            scope = replace(scope, allowed_ops=frozenset({"exchange/outbox"}))
        cap, g = store.create_grant(
            ws.id,
            label=LABEL if role == "owner" else "Partner outbox reader",
            modules=modules,
            protocol_version="0.5",
            scope=scope,
            ttl_seconds=TTL,
        )
        print(f"{NODE} {role} grant {g.id}, expires {g.expires_at:.0f}", file=sys.stderr)
        if role == "owner":
            (DATA / "owner.url").write_text(
                f"{CFG.public_base_origin}{CFG.normalized_prefix_v05}/{cap}\n", encoding="ascii"
            )
        else:
            print(cap)  # Pipe directly to the partner. Never log this line.


def pair():
    cap = sys.stdin.read().strip()
    if not is_valid_cap(cap):
        raise SystemExit("Invalid read grant")
    with (DATA / "peer.cap").open("x", encoding="ascii") as f:
        f.write(cap)


def report():
    store = Storage(CFG.db_path)
    ws = store.get_workspace_by_slug(NODE)
    with closing(store._connect()) as db:
        events = list(
            db.execute(
                "SELECT at_utc,grant_label,executed_state,code FROM receipts WHERE workspace_id=? ORDER BY history_id",
                (ws.id,),
            )
        )
        row = db.execute(
            "SELECT value FROM application_state WHERE workspace_id=? AND key='outbox'", (ws.id,)
        ).fetchone()
    print(
        json.dumps(
            {
                "node": NODE,
                "state": ws.version,
                "receipts": [dict(e) for e in events],
                "sequence": json.loads(row[0])["sequence"] if row else 0,
            }
        )
    )


def serve():
    # Keep inbound reads responsive even when both public request handlers are waiting
    # for the other node. Both listeners use only this node's database and grant checks.
    store = Storage(CFG.db_path)
    ip = socket.gethostbyname(f"pair-{NODE}-internal")
    private = uvicorn.Server(
        uvicorn.Config(
            create_app(CFG, storage=store), host=ip, port=8766, access_log=False, proxy_headers=False
        )
    )
    thread = threading.Thread(target=private.run, daemon=True)
    thread.start()
    try:
        uvicorn.run(
            create_app(CFG, storage=store), host="0.0.0.0", port=8765, access_log=False, proxy_headers=False
        )
    finally:
        private.should_exit = True
        thread.join(timeout=5)


if __name__ == "__main__":
    os.umask(0o077)
    commands = {"init": init, "pair": pair, "serve": serve, "report": report}
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=commands)
    commands[parser.parse_args().command]()
