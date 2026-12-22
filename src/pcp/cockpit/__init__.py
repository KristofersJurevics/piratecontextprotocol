"""Owner UI shared by the private listener and authenticated web administration."""

from __future__ import annotations

import argparse
import sqlite3
import time
from contextlib import asynccontextmanager, closing
from pathlib import Path
from tempfile import TemporaryDirectory

import uvicorn
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles

from pcp.app import create_app
from pcp.applications.manifest import RESERVED, operation_program
from pcp.cockpit.account import ADMIN_PATH, Owner
from pcp.cockpit.applications import add_app_routes
from pcp.cockpit.links import add_link_routes
from pcp.cockpit.status import add_status_routes
from pcp.config import Settings
from pcp.identifiers import generate_nonce
from pcp.link import origin as link_origin
from pcp.nbl.compiler import compile_program, valid_actor_label
from pcp.nbl.registry import (
    ALL_BASIC_V05_MODULES,
    PARTIAL_NOTES_V05_MODULES,
    READER_V05_MODULES,
    STANDARD_REGISTRY,
)
from pcp.nbl.types import Limits, LiteralRef, SlotRef
from pcp.policy import extra_stage, required_by
from pcp.storage import GrantRecord, GrantScope, Storage

STATIC = Path(__file__).with_name("static")
PROFILES = {
    "rw": ALL_BASIC_V05_MODULES,
    "read-batch": tuple(m for m in ALL_BASIC_V05_MODULES if m not in ("core.write", "std.ticket")),
    "read": READER_V05_MODULES,
    "partial-notes": PARTIAL_NOTES_V05_MODULES,
}


def _grant_status(grant: GrantRecord, now: float) -> str:
    if grant.revoked:
        return "Revoked"
    if grant.expires_at is not None and grant.expires_at <= now:
        return "Expired"
    return "Active" if grant.application else "Unavailable"


def _grant_data(grant: GrantRecord, now: float) -> dict:
    return {
        "id": grant.id,
        "label": grant.label,
        "status": _grant_status(grant, now),
        "version": grant.protocol_version,
        "modules": grant.modules,
        "prefix": grant.cap_prefix,
        "write": grant.is_writable,
        "partial": grant.scope.is_restricted,
        "link": grant.scope.landing is not None,
        "last": grant.last_used_at,
        "expires": grant.expires_at,
        "created": grant.created_at,
        "revokedAt": grant.revoked_at,
        "ops": grant.allowed_registry().op_names(),
        "application": grant.scope.app.id if grant.scope.app else None,
        "example": operation_program(
            grant.allowed_registry(),
            grant.application.manifest.operation,
            grant.scope.app.inputs,
            stored=True,
        )[0]
        if grant.application and grant.scope.app
        else None,
    }


def _issue(store: Storage, wid: int, label: str, profile: str, history: bool, programs: bool, ids: str):
    if not valid_actor_label(label) or profile not in PROFILES:
        raise HTTPException(400, "Use a name of up to 64 bytes with letters, numbers, spaces or . _ @ -")
    modules = PROFILES[profile] + ("core.attribution",)
    if history:
        modules += ("core.history",)
    if programs and "nbl.batch" in modules:
        modules += ("core.programs",)
    scope = GrantScope()
    if profile == "partial-notes":
        parts = [s.strip() for s in ids.split(",")]
        if not all(s.isdecimal() and len(s) <= 18 and int(s) > 0 for s in parts):
            raise HTTPException(400, "Enter positive note IDs separated by commas.")
        scope = GrantScope(
            allowed_note_ids=frozenset(map(int, parts)), partial=True, scope_label="selected notes"
        )
    return store.create_grant(wid, protocol_version="0.5", label=label, modules=modules, scope=scope)


def _events(store: Storage, wid: int, before: int, grant: int, limit: int, operation: str = "") -> dict:
    with closing(store._connect()) as db:
        rows = db.execute(
            """SELECT r.*, g.label AS owner_label FROM receipts r JOIN grants g ON g.id=r.grant_id
               WHERE r.workspace_id=? AND r.history_id<? AND (?=0 OR r.grant_id=?)
                 AND (?='' OR EXISTS (SELECT 1 FROM json_each(r.slots_json) s
                                       WHERE json_extract(s.value, '$.op')=?))
               ORDER BY r.history_id DESC LIMIT ?""",
            (wid, before or 2**63 - 1, grant, grant, operation, operation, limit + 1),
        ).fetchall()
    result = []
    for row in rows[:limit]:
        rec = store._row_to_receipt(row)
        result.append(
            {
                "id": rec.history_id,
                "at": rec.at_utc,
                "version": rec.executed_state,
                "agent": rec.grant_label or row["owner_label"],
                "claim": rec.claimed_by,
                "code": rec.code,
                "result": rec.result,
                "mode": rec.mode,
                "slots": [
                    {
                        "op": slot.op,
                        "status": slot.status,
                        "code": slot.code,
                        "target": slot.meta.get("target", "")
                        if slot.target.startswith("t_")
                        else slot.target,
                    }
                    for slot in rec.slots
                ],
            }
        )
    return {"items": result, "more": len(rows) > limit}


def _summary(store: Storage, wid: int) -> dict:
    with closing(store._connect()) as db:
        db.execute("BEGIN")
        counts = db.execute(
            """SELECT
               (SELECT count(*) FROM notes WHERE workspace_id=:w AND deleted=0) AS notes,
               (SELECT count(*) FROM tasks WHERE workspace_id=:w AND deleted=0) AS tasks,
               (SELECT count(*) FROM board_posts WHERE workspace_id=:w AND deleted=0) AS posts,
               (SELECT count(DISTINCT key) FROM memory_revisions WHERE workspace_id=:w) AS memories,
               (SELECT count(*) FROM receipts WHERE workspace_id=:w) AS receipts,
               (SELECT count(*) FROM programs WHERE workspace_id=:w AND expires_at>:now
                  AND status IN ('DRAFT','SEALED')) AS programs""",
            {"w": wid, "now": store.clock()},
        ).fetchone()
        tickets = db.execute(
            """SELECT t.id, t.grant_id AS grantId, g.label, t.expires_at AS expires, t.target_id AS target,
                      n.content FROM tickets t JOIN grants g ON t.grant_id=g.id
               JOIN notes n ON n.workspace_id=t.workspace_id AND n.id=t.target_id
               WHERE t.workspace_id=? AND t.status='STAGED' AND t.expires_at>?
               AND g.revoked=0 AND (g.expires_at IS NULL OR g.expires_at>?)
               AND n.deleted=0 AND n.revision=t.target_revision ORDER BY t.expires_at""",
            (wid, store.clock(), store.clock()),
        ).fetchall()
    return {"counts": dict(counts), "tickets": [dict(row) for row in tickets]}


def _display(value: object) -> str:
    if isinstance(value, SlotRef):
        return f"@{value.slot}"
    if isinstance(value, LiteralRef):
        return value.format()
    return str(value)


def make_cockpit(
    cfg: Settings, store: Storage, *, demo_keys: dict[int, str] | None = None, protected: bool = False
) -> FastAPI:
    # The optional example starts on first use and never seeds the owner's database.
    example = None
    directory = None

    async def cleanup():
        nonlocal directory, example
        if directory is not None:
            directory.cleanup()
            directory = example = None

    @asynccontextmanager
    async def lifespan(app):
        try:
            yield
        finally:
            await cleanup()

    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
    app.state.cleanup = cleanup
    if demo_keys is None:

        async def sample(scope, receive, send):
            nonlocal directory, example
            if example is None:
                directory = TemporaryDirectory(prefix="pcp-demo-")
                example = demo_app(
                    Settings(
                        db_path=Path(directory.name) / "sample.db",
                        mount_prefix=(ADMIN_PATH if protected else "") + "/demo/pcp/0.4",
                    ),
                    protected=protected,
                )
            await example(scope, receive, send)

        app.mount("/demo", sample)

    app.mount("/_assets", StaticFiles(directory=STATIC), name="assets")
    api = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    # Retain the original loopback-only API for local scripts and the disposable demo.
    api.state.action = api.post if protected else api.get
    app.mount("/_cockpit", api)

    @app.get("/")
    def index():
        return FileResponse(STATIC / "index.html", headers={"Cache-Control": "no-store"})

    @api.middleware("http")
    async def owner_controls(request: Request, call_next):
        # Local UI requests only. No header or other change on any PCP route.
        if request.headers.get("sec-fetch-site") in {"cross-site", "same-site"}:
            return Response(status_code=403)
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        return response

    def workspace(wid: int):
        ws = next((w for w in store.list_workspaces() if w.id == wid), None)
        if ws is None:
            raise HTTPException(404, "Workspace not found.")
        return ws

    add_link_routes(api, store, cfg, workspace)
    add_app_routes(api, store, demo=demo_keys is not None)

    @api.get("/state")
    def state(wid: int = 0):
        workspaces = store.list_workspaces()
        current = workspace(wid) if wid else next(iter(workspaces), None)
        apps = store.applications.catalog()
        data = {
            "applications": apps,
            "reservedAppIds": sorted(RESERVED),
            "workspaces": [{"id": w.id, "name": w.name, "slug": w.slug} for w in workspaces],
            "operations": list(STANDARD_REGISTRY.op_names())
            + [op["name"] for app in apps if app["enabled"] for op in app.get("operations", [])],
            "demo": demo_keys is not None,
            "origin": cfg.public_base_origin,
            "linkOrigin": link_origin(),
            "prefix": cfg.normalized_prefix_v05,
            "limit": cfg.max_url_bytes,
            "maxOps": cfg.max_batch_ops,
            "now": store.clock(),
        }
        if current:
            grants = store.list_grants(current.id)
            data.update(
                workspace={
                    "id": current.id,
                    "name": current.name,
                    "slug": current.slug,
                    "version": current.version,
                    "policy": current.expect_policy,
                },
                grants=[_grant_data(g, store.clock()) for g in grants],
                events=_events(store, current.id, 0, 0, 5),
                **_summary(store, current.id),
            )
            if demo_keys is not None:
                data["examples"] = {
                    g.id: demo_keys[g.id] for g in grants if g.id in demo_keys and not g.revoked
                }
        return data

    @api.get("/activity")
    def activity(wid: int, before: int = 0, grant: int = 0, op: str = ""):
        return _events(store, workspace(wid).id, before, grant, 20, op)

    @api.state.action("/workspace")
    def create_workspace(name: str):
        name = name.strip()
        if not name or len(name) > 80:
            raise HTTPException(400, "Enter a workspace name of up to 80 characters.")
        slug = "-".join("".join(c if c.isalnum() else " " for c in name.lower()).split())
        if not slug:
            raise HTTPException(400, "Include a letter or number in the name.")
        try:
            ws = store.create_workspace(slug=slug, name=name, project=name)
        except sqlite3.IntegrityError:
            raise HTTPException(409, "That workspace name is already in use.") from None
        return {"id": ws.id}

    @api.state.action("/issue")
    def issue(
        wid: int, label: str, profile: str, history: bool = False, programs: bool = False, ids: str = ""
    ):
        cap, record = _issue(store, workspace(wid).id, label.strip(), profile, history, programs, ids)
        return {"cap": cap, "id": record.id}

    @api.state.action("/revoke")
    def revoke(wid: int, grant: int):
        if not any(g.id == grant for g in store.list_grants(wid)):
            raise HTTPException(404, "Grant not found.")
        store.revoke_grant(str(grant))
        return {"id": grant}

    @api.state.action("/plan")
    def plan(wid: int, grant: int, program: str):
        ws = workspace(wid)
        active = next(
            (
                g
                for g in store.list_grants(wid)
                if g.id == grant
                and g.protocol_version == "0.5"
                and _grant_status(g, store.clock()) == "Active"
            ),
            None,
        )
        if active is None:
            raise HTTPException(404, "Select an active PCP 0.5 grant.")
        try:
            raw = program.encode("ascii")
        except UnicodeEncodeError:
            raise HTTPException(400, "Percent-encode Unicode values before sending.") from None
        compiled = compile_program(
            raw,
            active.allowed_registry(),
            Limits(cfg.max_batch_ops, cfg.max_text_bytes, cfg.max_registered_bytes),
        )
        if compiled.diagnostic:
            d = compiled.diagnostic
            raise HTTPException(d.http_status, f"{d.code} · {d.message}")
        plan = compiled.plan
        assert plan is not None
        if extra_stage(plan):
            raise HTTPException(422, "Only one deletion can be staged in a batch.")
        with closing(store._connect()) as db:
            required = required_by(db, ws, active, plan)
        return {
            "mode": plan.mode,
            "effect": "PREVIEW" if plan.opts.dry_run else "WRITE" if plan.is_mutating else "READ",
            "expected": plan.opts.expect_version,
            "guard": required.op if required else None,
            "steps": [
                {
                    "name": o.op,
                    "caption": active.allowed_registry().get(o.op).summary,
                    "effect": o.access.upper(),
                    "args": [_display(a) for a in o.args]
                    + [f"{k}={_display(v)}" for k, v in o.kwargs.items()],
                }
                for o in plan.ops
            ],
        }

    # Let the browser use the real local dispatch, even without a second process.
    listener = create_app(cfg, storage=store)
    add_status_routes(api, cfg, store, listener.traffic, demo_keys is not None)
    app.mount("/", listener)
    return app


def demo_app(cfg: Settings, *, protected: bool = False) -> FastAPI:
    """Populate only the disposable database supplied by the demo command."""
    start = time.time()
    store = Storage(cfg.db_path, clock=lambda: start - 3600)
    ws = store.seed_nordlicht_v05_workspace()
    keys = {}
    agents = {}
    for label, profile in [("ChatGPT", "rw"), ("Claude", "rw"), ("Gemini", "read-batch"), ("Grok", "rw")]:
        cap, record = _issue(store, ws.id, label, profile, True, True, "")
        keys[record.id] = cap
        agents[label] = cap
    for minutes, agent, raw in [
        (52, "Claude", "task/add/Check%20print%20deadline"),
        (39, "ChatGPT", "note/add/Print%20deadline%20is%20Friday"),
        (26, "Grok", "mem/set/brief/Final%20proof%20pending"),
        (18, "Claude", "dd/post/Review%20the%20print%20estimate"),
        (9, "ChatGPT", "task/done/3"),
        (2, "Claude", "note/add/Updated%20quote%20for%20500%20copies"),
    ]:
        store.clock = lambda m=minutes: start - m * 60
        program = raw.encode()
        compiled = compile_program(program, STANDARD_REGISTRY)
        assert compiled.plan
        store.execute_batch(
            cap=agents[agent],
            nonce=generate_nonce(),
            program_bytes=program,
            plan=compiled.plan,
            protocol_version="0.5",
        )
    store.clock = time.time
    return make_cockpit(cfg, store, demo_keys=keys, protected=protected)


def owner_listener(cfg: Settings, store: Storage, *, require_admin: bool = False):
    """Existing loopback installations use the same sign-in once an owner is set."""
    if not require_admin and not Owner(cfg.db_path).path.is_file():
        return make_cockpit(cfg, store)
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)

    @app.get("/")
    def index():
        return RedirectResponse(ADMIN_PATH + "/", status_code=303)

    app.mount("/", create_app(cfg, storage=store))
    return app


def serve(args: argparse.Namespace) -> int:
    def launch(app: FastAPI):
        uvicorn.run(app, host="127.0.0.1", port=args.port, access_log=False)

    if args.demo:
        with TemporaryDirectory(prefix="pcp-demo-") as temp:
            launch(demo_app(Settings(db_path=Path(temp) / "cockpit.db", mount_prefix="/pcp/0.4")))
    else:
        cfg = Settings.from_env()
        store = Storage(
            cfg.db_path, confirm_ttl_seconds=cfg.confirm_ttl_seconds, busy_timeout_ms=cfg.busy_timeout_ms
        )
        launch(owner_listener(cfg, store))
    return 0
