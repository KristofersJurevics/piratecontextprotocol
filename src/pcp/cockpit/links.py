"""Build a normal 0.5 grant with a per-link entry, or preview it without issuing one."""

from __future__ import annotations

from contextlib import closing
from dataclasses import asdict
from datetime import datetime
from typing import Literal

from fastapi import FastAPI, HTTPException, Request
from pydantic import BaseModel, ValidationError

from pcp.config import Settings
from pcp.landing import Landing
from pcp.nbl.compiler import valid_actor_label
from pcp.nbl.registry import ALL_BASIC_V05_MODULES
from pcp.nbl.types import Limits
from pcp.storage import GrantRecord, GrantScope, Storage, epoch_to_iso
from pcp.v05.projection import build_entry_page
from pcp.v05.render import render_v05_html, render_v05_markdown

MODULES = {"notes": "std.note", "tasks": "std.task", "board": "std.board", "memory": "std.memory"}


class LinkDraft(BaseModel):
    label: str
    access: Literal["read", "write", "selected"] = "read"
    history: bool = False
    programs: bool = False
    ttl: Literal[0, 3600, 86400, 604800, 2592000] = 0
    layout: Landing


class AppDraft(BaseModel, extra="forbid"):
    label: str
    access: Literal["read", "write"] = "read"
    programs: bool = False
    ttl: Literal[0, 3600, 86400, 604800, 2592000] = 0
    inputs: dict[str, str]
    fields: list[str]


def _records(store: Storage, wid: int) -> dict:
    """The owner can pick older items too. Only identifiers are saved in the layout."""
    with closing(store._connect()) as db:
        db.execute("BEGIN")
        sources = {
            "notes": "SELECT id,content FROM notes WHERE workspace_id=? AND deleted=0 ORDER BY id DESC",
            "tasks": "SELECT id,status || ' · ' || title FROM tasks WHERE workspace_id=? AND deleted=0 ORDER BY id DESC",
            "board": "SELECT id,status || ' · ' || content FROM board_posts WHERE workspace_id=? AND deleted=0 ORDER BY id DESC",
            "memory": """SELECT m.key,m.content FROM memory_revisions m WHERE m.workspace_id=?
                         AND m.revision=(SELECT MAX(x.revision) FROM memory_revisions x
                                         WHERE x.workspace_id=m.workspace_id AND x.key=m.key)
                         ORDER BY m.key""",
        }
        return {
            name: [{"id": str(row[0]), "text": row[1][:160]} for row in db.execute(sql, (wid,))]
            for name, sql in sources.items()
        }


def _draft(raw: str) -> LinkDraft:
    try:
        draft = LinkDraft.model_validate_json(raw)
    except ValidationError as exc:
        raise HTTPException(422, exc.errors()[0]["msg"].removeprefix("Value error, ")) from None
    if not valid_actor_label(draft.label):
        raise HTTPException(422, "Enter an agent name with up to 64 bytes.")
    if any(c in draft.layout.title for c in "<>[]`*_\\"):
        raise HTTPException(422, "Use a plain text page title without Markdown or HTML.")
    if draft.access == "selected":
        if not draft.layout.sections or any(s.mode != "pick" for s in draft.layout.sections):
            raise HTTPException(422, "Choose specific records for this read-only link.")
        if draft.history or draft.programs or draft.layout.searches:
            raise HTTPException(
                422, "Selected-record links do not include history, saved programs or saved searches."
            )
    return draft


def _permissions(draft: LinkDraft) -> tuple[tuple[str, ...], GrantScope]:
    if draft.access == "selected":
        choices = {s.name: s.ids for s in draft.layout.sections}
        modules = ("core.read", "nbl.batch", "core.next", *(MODULES[key] for key in choices))
        scope = GrantScope(
            landing=draft.layout,
            scope_label="selected records",
            partial=True,
            allowed_note_ids=frozenset(map(int, choices.get("notes", ()))),
            allowed_task_ids=frozenset(map(int, choices.get("tasks", ()))),
            allowed_dd_ids=frozenset(map(int, choices.get("board", ()))),
            allowed_memory_keys=frozenset(choices.get("memory", ())),
        )
    else:
        scope = GrantScope(landing=draft.layout)
        modules = ALL_BASIC_V05_MODULES
        if draft.access == "read":
            modules = tuple(m for m in modules if m not in ("core.write", "std.ticket"))
        if draft.history:
            modules += ("core.history",)
        if draft.programs:
            modules += ("core.programs",)
    return modules + ("core.attribution",), scope


def add_link_routes(api: FastAPI, store: Storage, cfg: Settings, workspace):
    def prepare(application: str, draft: str):
        if not application:
            parsed = _draft(draft)
            return parsed, *_permissions(parsed)
        try:
            parsed = AppDraft.model_validate_json(draft)
            if not valid_actor_label(parsed.label):
                raise ValueError("Enter an agent name with up to 64 bytes.")
            modules, scope = store.app_access(
                application,
                writable=parsed.access == "write",
                inputs=parsed.inputs,
                fields=parsed.fields,
                limits=Limits(cfg.max_batch_ops, cfg.max_text_bytes, cfg.max_url_bytes),
            )
            if parsed.programs:
                modules += ("core.programs",)
            return parsed, modules + ("core.attribution",), scope
        except (ValueError, OSError) as exc:
            raise HTTPException(422, str(exc)) from None

    @api.get("/links/catalog")
    def catalog(wid: int, source: int = 0):
        ws = workspace(wid)
        result = {
            "records": _records(store, wid),
            "quote": bool(ws.config.get("quote_config")),
            "searches": ws.config.get("saved_searches") or [],
        }
        if source:
            grant = next((g for g in store.list_grants(wid) if g.id == source and g.scope.landing), None)
            if grant is None:
                raise HTTPException(404, "Link settings not found.")
            result["draft"] = {
                "label": grant.label,
                "layout": asdict(grant.scope.landing),
                "access": "selected"
                if grant.scope.is_restricted
                else "write"
                if grant.is_writable
                else "read",
                "history": "core.history" in grant.module_set,
                "programs": "core.programs" in grant.module_set,
                "ttl": int(grant.expires_at - datetime.fromisoformat(grant.created_at).timestamp())
                if grant.expires_at
                else 0,
            }
        return result

    def project(request: Request, grant: GrantRecord, reader: bool):
        with closing(store._connect()) as db:
            db.execute("BEGIN")
            snap = store._build_snapshot(db, grant.workspace_id, grant=grant, entry=True)
        origin = cfg.public_base_origin or str(request.base_url).rstrip("/")
        base = f"{origin}{cfg.normalized_prefix_v05}/" + "~" * 22
        return build_entry_page(
            base_b=base, grant=grant, snap=snap, settings=cfg, now_ts=store.clock(), reader_mode=reader
        )

    @api.get("/links/targets")
    def targets(request: Request, wid: int, grant: int):
        active = next(
            (
                g
                for g in store.list_grants(wid)
                if g.id == grant
                and g.protocol_version == "0.5"
                and g.application is not None
                and not g.revoked
                and (g.expires_at is None or store.clock() < g.expires_at)
            ),
            None,
        )
        if active is None:
            raise HTTPException(404, "Link is no longer active.")
        page = project(request, active, False)
        return [
            {"key": a.key, "caption": a.caption, "path": a.path}
            for a in (*page.next_actions, *page.more_actions)
            if a.role == "READ" and a.key != "REFRESH"
        ]

    @api.state.action("/links/preview")
    def preview(request: Request, wid: int, draft: str, reader: bool = False, application: str = ""):
        workspace(wid)
        parsed, modules, scope = prepare(application, draft)
        now = store.clock()
        # Invalid alphabet and negative ID make this address inert. No grant is stored.
        grant = GrantRecord(
            id=-1,
            workspace_id=wid,
            cap_prefix="",
            label=parsed.label,
            modules=modules,
            revoked=False,
            expires_at=None,
            created_at=epoch_to_iso(now),
            revoked_at=None,
            last_used_at=None,
            protocol_version="0.5",
            scope=scope,
            application=store.applications.resolve(scope.app),
        )
        if grant.application is None:
            raise HTTPException(409, "Application unavailable.")
        page = project(request, grant, reader)
        if page.http_status != 200:
            raise HTTPException(422, "The landing handler failed. Check its return fields.")
        mode = "reader" if reader else "operator"
        markdown = render_v05_markdown(page, view_mode=mode)
        html = render_v05_html(page, view_mode=mode)
        return {
            "title": page.title,
            "scope": page.scope,
            "coverage": page.coverage,
            "version": page.version,
            "rows": page.evidence_lines(),
            "markdown": markdown,
            "html": html,
            "bytes": len(html.encode()),
            "controls": [
                {"key": a.key, "role": a.role, "caption": a.caption}
                for a in (*page.next_actions, *page.more_actions)
            ],
            "next": [a.key for a in page.next_actions],
            "commands": page.command_signatures,
        }

    @api.state.action("/links/compile")
    def issue_link(wid: int, draft: str, application: str = ""):
        workspace(wid)
        parsed, modules, scope = prepare(application, draft)
        picks = [s for s in parsed.layout.sections if s.mode == "pick"] if not application else []
        if picks:
            records = _records(store, wid)
            for section in picks:
                existing = {r["id"] for r in records[section.name]}
                if not set(section.ids) <= existing:
                    raise HTTPException(
                        409, "A selected record is no longer available. Reload the record list."
                    )
        cap, record = store.create_grant(
            wid,
            label=parsed.label,
            modules=modules,
            protocol_version="0.5",
            scope=scope,
            ttl_seconds=parsed.ttl or None,
        )
        return {
            "id": record.id,
            "cap": cap,
            "application": application or None,
            "expires": record.expires_at,
            "label": record.label,
            "partial": record.scope.is_restricted,
            "write": record.is_writable,
        }
