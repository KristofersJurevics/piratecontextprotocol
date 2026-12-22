"""LP trial node. Only the operator's enrollment command sees destination credentials."""

import json
import logging
import os
import socket
import sys
import threading
from dataclasses import replace
from pathlib import Path

import uvicorn

from pcp.app import create_app
from pcp.config import Settings
from pcp.lp import DISCOVERY, FEDERATION
from pcp.storage import Storage

CFG = Settings.from_env()
ROOT = CFG.db_path.parent
BRIEF = Path(os.environ["FREIGHT_BRIEF"])
NODE = os.environ["NODE_ID"]
TTL = int(os.environ.get("TRIAL_TTL", "172800"))
DIRECTORY = os.environ["LP_DIRECTORY"]


def init():
    if CFG.db_path.exists() or BRIEF.exists():
        raise SystemExit("Use fresh data directories.")
    private = json.load(sys.stdin)
    BRIEF.write_text(json.dumps(private), encoding="utf-8")
    store = Storage(CFG.db_path)
    store.applications.install(Path(__file__).parent / "freight")
    buyer = private["role"] == "buyer"
    identity = dict(workspace=private["workspace"], node=NODE, epoch=1, role="primary")
    service = {"name": "procurement", "description": "Buyer requesting freight offers"}
    if not buyer:
        service = {
            "name": "freight",
            "description": "Single-load freight quotes and simulated reservations",
            "attributes": {
                "destination": private["destination"],
                "max_crates": max((s.get("capacity") or 0 for s in private["rates"].values()), default=0),
            },
        }
    profile = {**identity, "directory": DIRECTORY, "services": [service]}
    ws = store.create_workspace(
        slug=identity["workspace"], name="Freight · " + NODE, config={"expect_policy": "all", "lp": profile}
    )
    label = os.getenv("AGENT_LABEL")
    if label:
        ops = {"freight/outbox", "freight/inbox", "freight/brief"}
        ops.update(
            {"freight/request", "freight/accept", "freight/ack"}
            if buyer
            else {"freight/quote", "freight/book"}
        )
        modules, scope = store.app_access("freight", writable=True)
        cap, _ = store.create_grant(
            ws.id,
            protocol_version="0.5",
            label=label,
            ttl_seconds=TTL,
            modules=modules + ("core.attribution", DISCOVERY, FEDERATION),
            scope=replace(scope, allowed_ops=frozenset(ops)),
        )
        (ROOT / "owner.url").write_text(
            f"{CFG.public_base_origin}{CFG.normalized_prefix_v05}/{cap}\n", encoding="ascii"
        )
    print(json.dumps(identity))


def issue():
    members = json.load(sys.stdin)
    store = Storage(CFG.db_path)
    (ws,) = store.list_workspaces()
    modules, scope = store.app_access("freight")
    exports = {}
    for member in members:
        if member["workspace"] == ws.slug:
            continue
        capability, _ = store.create_grant(
            ws.id,
            protocol_version="0.5",
            label=member["workspace"],
            ttl_seconds=TTL,
            modules=modules + ("core.attribution", DISCOVERY),
            scope=replace(scope, allowed_ops=frozenset({"freight/outbox"})),
        )
        exports[member["workspace"]] = f"http://lp-{NODE}:8766{CFG.normalized_prefix_v05}/{capability}"
    # This output must only be piped to the enrollment process.
    print(json.dumps(exports))


def enroll():
    contacts = json.load(sys.stdin)
    store = Storage(CFG.db_path)
    (ws,) = store.list_workspaces()
    profile = {**ws.config["lp"], "contacts": contacts}
    store.set_workspace_config(ws.id, {"lp": profile}, merge=True)
    print(json.dumps({"node": NODE, "contacts": len(contacts)}))


def serve():
    logger = logging.getLogger("pcp.lp")
    logger.addHandler(logging.StreamHandler())
    logger.setLevel(logging.INFO)
    # Keep inbound read requests responsive during simultaneous application pulls.
    store = Storage(CFG.db_path)
    ip = socket.gethostbyname(f"lp-{NODE}")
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
    {"init": init, "issue": issue, "enroll": enroll, "serve": serve}[sys.argv[1]]()
