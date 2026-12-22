"""Owner-only status and diagnostics for the node serving the selected database."""

from __future__ import annotations

import http.client
import json
import shutil
import sqlite3
import time
from contextlib import closing
from urllib.parse import urlsplit

from fastapi import FastAPI, HTTPException, Request

from pcp import NBL_VERSION, PCP_LEGACY_VERSION, PCP_VERSION, __version__
from pcp.config import Settings
from pcp.metrics import INTERVAL, Traffic, aggregate, read_report, report_path
from pcp.nbl.registry import STANDARD_REGISTRY
from pcp.policy import EXPECT_POLICIES
from pcp.storage import GrantScope, Storage


def _database(store: Storage) -> dict:
    try:
        # Opening a missing file here should never create another database.
        uri = store.db_path.resolve().as_uri() + "?mode=ro"
        with closing(sqlite3.connect(uri, uri=True, timeout=0.5)) as db:
            grants, spaces, receipts = db.execute(
                """SELECT (SELECT count(*) FROM grants WHERE revoked=0 AND
                          (expires_at IS NULL OR expires_at>?)),
                          (SELECT count(*) FROM workspaces), (SELECT count(*) FROM receipts)""",
                (store.clock(),),
            ).fetchone()
            for scope_json, count in db.execute(
                """SELECT scope_json, count(*) FROM grants WHERE revoked=0
                   AND (expires_at IS NULL OR expires_at>?) AND json_extract(scope_json, '$.app.id') IS NOT NULL
                   GROUP BY scope_json""",
                (store.clock(),),
            ):
                if store.applications.resolve(GrantScope.from_json(scope_json).app) is None:
                    grants -= count
            pages = db.execute("PRAGMA page_count").fetchone()[0]
            page_size = db.execute("PRAGMA page_size").fetchone()[0]
        return dict(
            ok=True,
            bytes=pages * page_size,
            free=shutil.disk_usage(store.db_path.parent).free,
            grants=grants,
            workspaces=spaces,
            receipts=receipts,
        )
    except (OSError, sqlite3.Error):
        return {"ok": False}


def public_endpoint(cfg: Settings) -> str | None:
    try:
        url = urlsplit(cfg.public_base_origin or "")
        if (
            url.scheme != "https"
            or not url.hostname
            or url.username is not None
            or url.path not in ("", "/")
            or url.query
            or url.fragment
        ):
            return None
        if url.port == 0:
            return None
        return f"https://{url.netloc}{cfg.normalized_prefix_v05}/healthz"
    except ValueError:
        return None


def check_https(cfg: Settings) -> dict:
    """Only probe this node's configured public health route. Never follow redirects."""
    target = public_endpoint(cfg)
    if not target:
        return {"status": "unconfigured"}
    url = urlsplit(target)
    start = time.monotonic()
    try:
        with closing(http.client.HTTPSConnection(url.hostname, port=url.port, timeout=4)) as conn:
            conn.request("GET", url.path, headers={"Accept": "application/json", "User-Agent": "PCP-Cockpit"})
            response = conn.getresponse()
            if response.status != 200:
                return {"status": "failed", "detail": f"HTTP {response.status}"}
            body = json.loads(response.read(4096))
            if not isinstance(body, dict) or body.get("status") != "ok" or body.get("pcp") != PCP_VERSION:
                return {"status": "failed", "detail": "Unexpected health response"}
            return {"status": "ok", "ms": round((time.monotonic() - start) * 1000)}
    except TimeoutError:
        return {"status": "failed", "detail": "Timed out"}
    except (ValueError, http.client.HTTPException):
        return {"status": "failed", "detail": "Invalid health response"}
    except OSError:
        return {"status": "failed", "detail": "Connection or TLS failed"}


def add_status_routes(api: FastAPI, cfg: Settings, store: Storage, meter: Traffic, demo: bool):
    probe = {"status": "unchecked" if public_endpoint(cfg) else "unconfigured"}
    health_path = cfg.normalized_prefix_v05 + "/healthz"

    @api.get("/status")
    def status(request: Request):
        now = store.clock()
        snapshot = None if demo else read_report(report_path(store.db_path))
        source = "service" if snapshot else "embedded"
        if snapshot is None:
            snapshot = meter.snapshot()
        online = bool(snapshot["running"] and abs(now - snapshot["seen"]) <= 3 * INTERVAL)
        database = _database(store)
        return {
            "status": "offline" if not online else "degraded" if not database["ok"] else "online",
            "source": source,
            "demo": demo,
            "server": __version__,
            "pcp": PCP_VERSION,
            "versions": [PCP_LEGACY_VERSION, PCP_VERSION],
            "nbl": NBL_VERSION,
            "origin": cfg.public_base_origin or str(request.base_url).rstrip("/"),
            "uptime": max(0, int(now - snapshot["started"])) if online else None,
            "observed": now,
            "lastReport": snapshot["seen"],
            "traffic": aggregate(snapshot, now),
            "database": database,
            "localHealth": health_path,
            "publicHealth": public_endpoint(cfg),
            "probe": dict(probe),
        }

    @api.state.action("/check")
    def check():
        nonlocal probe
        probe = {**check_https(cfg), "at": store.clock()}
        return dict(probe)

    @api.state.action("/identify")
    def identify(digest: str):
        # The browser only sends the same digest SQLite stores, never a private URL.
        with closing(store._connect()) as db:
            row = db.execute(
                """SELECT g.id, g.label, g.revoked, g.revoked_at, g.expires_at, g.protocol_version,
                          g.modules_json, w.slug, w.version
                   FROM grants g JOIN workspaces w ON w.id=g.workspace_id WHERE g.cap_hash=?""",
                (digest,),
            ).fetchone()
        if row is None:
            return {"status": "Unknown"}
        status = (
            "Revoked"
            if row["revoked"]
            else "Expired"
            if row["expires_at"] is not None and row["expires_at"] <= store.clock()
            else "Active"
        )
        if status == "Active" and not store.grant_is_active(row["id"], now_ts=store.clock()):
            status = "Unavailable"
        return {
            "id": row["id"],
            "status": status,
            "label": row["label"],
            "revokedAt": row["revoked_at"],
            "expires": row["expires_at"],
            "pcp": row["protocol_version"],
            "slug": row["slug"],
            "version": row["version"],
            "modules": json.loads(row["modules_json"]),
        }

    @api.get("/configuration")
    def configuration():
        operations = STANDARD_REGISTRY.all_specs()
        for app in store.applications.catalog():
            if app["enabled"] and not app.get("builtin"):
                operations.extend(store.applications.get(app["id"]).registry.all_specs())
        return {
            "env": {
                "PCP_PUBLIC_ORIGIN": cfg.public_base_origin or "",
                "PCP_MOUNT_PREFIX": cfg.normalized_prefix,
                "PCP_MOUNT_PREFIX_V05": cfg.normalized_prefix_v05,
                "PCP_MAX_URL_BYTES": cfg.max_url_bytes,
                "PCP_MAX_BATCH_OPS": cfg.max_batch_ops,
                "PCP_MAX_TEXT_BYTES": cfg.max_text_bytes,
                "PCP_CONFIRM_TTL": cfg.confirm_ttl_seconds,
                "PCP_PROGRAM_TTL": cfg.program_ttl_seconds,
                "PCP_MAX_REGISTERED_BYTES": cfg.max_registered_bytes,
                "PCP_READER_REPLAY_TTL": cfg.reader_replay_ttl_seconds,
                "PCP_PREVIEW_GUARD": int(cfg.preview_guard),
                "PCP_HANDOVER_LINKS": int(cfg.handover_links),
            },
            "policies": EXPECT_POLICIES,
            "registry": [
                {"name": op.op, "signature": op.signature_v05, "module": op.module, "description": op.summary}
                for op in operations
            ],
        }

    @api.state.action("/policy")
    def policy(wid: int, value: str):
        if value not in EXPECT_POLICIES:
            raise HTTPException(422, "Unknown version policy.")
        if not any(w.id == wid for w in store.list_workspaces()):
            raise HTTPException(404, "Workspace not found.")
        store.set_workspace_config(wid, {"expect_policy": value}, merge=True)
        return {"policy": value}
