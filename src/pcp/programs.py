"""Grant-local immutable program registrations and chunk assembly for PCP 0.5."""

from __future__ import annotations

import base64
import re
import secrets
import sqlite3
from dataclasses import dataclass

from pcp.config import Settings
from pcp.identifiers import generate_nonce, is_valid_nonce, sha256_bytes
from pcp.nbl.compiler import compile_program
from pcp.nbl.types import Limits, Plan
from pcp.policy import extra_stage, required_by
from pcp.storage import (
    BatchExecutionOutcome,
    GrantRecord,
    Storage,
    WorkspaceRecord,
    _is_busy_error,
)

SHORT_RE = re.compile(r"[A-Za-z0-9_-]{12}")
MAX_CHUNKS = 256


@dataclass(frozen=True)
class ProgramRequest:
    action: str
    short: str = ""
    nonce: str = ""
    payload: str = ""
    part: int = 0


@dataclass(frozen=True)
class ProgramView:
    short: str
    status: str
    expires_at: float
    run_nonce: str
    chunks: int
    size: int
    plan: Plan | None
    guard: str | None
    workspace: WorkspaceRecord


class ProgramError(Exception):
    def __init__(self, status: int, code: str, slot: int | None = None):
        super().__init__(code)
        self.status = status
        self.code = code
        self.slot = slot


def parse_program_route(parts: list[str], seeded: bool) -> ProgramRequest | None:
    match parts:
        case ["p", "new", nonce] if not seeded and is_valid_nonce(nonce):
            return ProgramRequest("new", nonce=nonce)
        case ["p", "put", nonce, text] if not seeded and is_valid_nonce(nonce) and text:
            return ProgramRequest("put", nonce=nonce, payload=text)
        case ["p", short] if SHORT_RE.fullmatch(short):
            return ProgramRequest("preview", short)
        case ["p", short, "preview"] if SHORT_RE.fullmatch(short):
            return ProgramRequest("preview", short)
        case ["p", short, verb] if (
            not seeded and SHORT_RE.fullmatch(short) and verb in {"seal", "run", "revoke"}
        ):
            return ProgramRequest(verb, short)
        case ["p", short, "add", part, text] if not seeded and SHORT_RE.fullmatch(short) and text:
            if re.fullmatch(r"[1-9][0-9]{0,2}", part) and int(part) <= MAX_CHUNKS:
                return ProgramRequest("add", short, payload=text, part=int(part))
    return None


def _decode(text: str) -> bytes:
    if not re.fullmatch(r"[A-Za-z0-9_-]+", text) or len(text) % 4 == 1:
        raise ProgramError(400, "INVALID_ENCODING")
    raw = base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))
    if not raw.isascii() or base64.urlsafe_b64encode(raw).decode().rstrip("=") != text:
        raise ProgramError(400, "INVALID_ENCODING")
    return raw


def _compile(body: bytes, grant: GrantRecord, cfg: Settings) -> Plan:
    limits = Limits(cfg.max_batch_ops, cfg.max_text_bytes, cfg.max_registered_bytes)
    result = compile_program(body, grant.allowed_registry(), limits)
    if result.diagnostic:
        d = result.diagnostic
        raise ProgramError(d.http_status, d.code, d.slot)
    assert result.plan
    if (slot := extra_stage(result.plan)) is not None:
        raise ProgramError(422, "MULTIPLE_STAGES", slot)
    return result.plan


def _expire(conn: sqlite3.Connection, now: float) -> None:
    # Preserve the registration key for duplicate detection. Discard its content.
    conn.execute(
        "DELETE FROM program_chunks WHERE short IN (SELECT short FROM programs WHERE expires_at<=?)", (now,)
    )
    conn.execute(
        "UPDATE programs SET body=NULL, status='EXPIRED' WHERE expires_at<=? AND status IN ('DRAFT','SEALED','EXECUTED')",
        (now,),
    )


def _register(
    conn: sqlite3.Connection,
    grant: GrantRecord,
    req: ProgramRequest,
    cfg: Settings,
    now: float,
) -> str:
    body = _decode(req.payload) if req.action == "put" else None
    digest = sha256_bytes(body) if body is not None else "draft"
    key = (grant.workspace_id, grant.id)
    previous = conn.execute(
        "SELECT short,registration_digest FROM programs WHERE workspace_id=? AND grant_id=? AND registration_nonce=?",
        (*key, req.nonce),
    ).fetchone()
    if previous:
        if previous["registration_digest"] != digest:
            raise ProgramError(409, "NONCE_REUSE")
        return previous["short"]
    for _ in range(8):
        short = secrets.token_urlsafe(9)
        run_nonce = generate_nonce()
        if (
            run_nonce == req.nonce
            or conn.execute(
                "SELECT 1 FROM receipts WHERE workspace_id=? AND grant_id=? AND nonce=?", (*key, run_nonce)
            ).fetchone()
        ):
            continue
        row = conn.execute(
            """INSERT INTO programs
               (short,workspace_id,grant_id,registration_nonce,registration_digest,run_nonce,status,expires_at,body)
               VALUES (?,?,?,?,?,?,?,?,?) ON CONFLICT DO NOTHING""",
            (
                short,
                *key,
                req.nonce,
                digest,
                run_nonce,
                "SEALED" if body else "DRAFT",
                now + cfg.program_ttl_seconds,
                body,
            ),
        )
        if row.rowcount:
            return short
    raise ProgramError(503, "BUSY")


def _add(
    conn: sqlite3.Connection,
    req: ProgramRequest,
    count: int,
    size: int,
    cfg: Settings,
) -> int:
    chunk = _decode(req.payload)
    if req.part <= count:
        old = conn.execute(
            "SELECT payload FROM program_chunks WHERE short=? AND part=?",
            (req.short, req.part),
        ).fetchone()
        if old is None or old["payload"] != chunk:
            raise ProgramError(409, "CHUNK_CONFLICT")
        return 0
    if req.part != count + 1:
        raise ProgramError(409, "CHUNK_ORDER")
    if size + len(chunk) > cfg.max_registered_bytes:
        raise ProgramError(414, "PROGRAM_TOO_LONG")
    conn.execute("INSERT INTO program_chunks(short,part,payload) VALUES(?,?,?)", (req.short, req.part, chunk))
    return len(chunk)


def dispatch_program(
    store: Storage,
    cap: str,
    req: ProgramRequest,
    cfg: Settings,
) -> tuple[GrantRecord, ProgramView | BatchExecutionOutcome]:
    """The writer lock covers expiry, validation, execution, receipt and status."""
    conn = store._connect()
    try:
        conn.execute("BEGIN" if req.action == "preview" else "BEGIN IMMEDIATE")
        now = store.clock()
        grant = store._lookup_active_grant(conn, cap, now_ts=now, protocol_version="0.5")
        if grant is None or not {"core.programs", "nbl.batch"} <= grant.module_set:
            raise ProgramError(404, "NOT_FOUND")
        ws = store._get_workspace_locked(conn, grant.workspace_id)
        if req.action != "preview":
            _expire(conn, now)
        short = req.short or _register(conn, grant, req, cfg, now)
        row = conn.execute(
            "SELECT * FROM programs WHERE short=? AND workspace_id=? AND grant_id=?",
            (short, ws.id, grant.id),
        ).fetchone()
        if row is None:
            raise ProgramError(404, "NOT_FOUND")
        status, body = row["status"], row["body"]
        if status == "REVOKED":
            if req.action != "revoke":
                raise ProgramError(410, "PROGRAM_REVOKED")
        elif status == "EXPIRED" or now >= row["expires_at"]:
            conn.commit()
            raise ProgramError(410, "PROGRAM_EXPIRED")
        if req.action == "revoke":
            if status == "EXECUTED":
                raise ProgramError(409, "ALREADY_EXECUTED")
            status, body = "REVOKED", None
            conn.execute("UPDATE programs SET status=?,body=NULL WHERE short=?", (status, short))
            conn.execute("DELETE FROM program_chunks WHERE short=?", (short,))
        count, size = conn.execute(
            "SELECT COUNT(*), COALESCE(SUM(length(payload)),0) FROM program_chunks WHERE short=?", (short,)
        ).fetchone()
        if req.action == "add":
            if status != "DRAFT":
                raise ProgramError(409, "PROGRAM_SEALED")
            added = _add(conn, req, count, size, cfg)
            if added:
                count += 1
                size += added
        if req.action == "seal" and status == "DRAFT":
            if not count:
                raise ProgramError(422, "EMPTY_BATCH")
            body = b"".join(
                r["payload"]
                for r in conn.execute(
                    "SELECT payload FROM program_chunks WHERE short=? ORDER BY part", (short,)
                )
            )
            status = "SEALED"
            conn.execute("UPDATE programs SET status=?,body=? WHERE short=?", (status, body, short))
            conn.execute("DELETE FROM program_chunks WHERE short=?", (short,))
            count = 0
        # A failed compile rolls back creation or seal, preserving any existing draft.
        plan = _compile(body, grant, cfg) if body is not None else None
        if req.action == "run":
            if plan is None:
                raise ProgramError(409, "PROGRAM_NOT_SEALED")
            outcome = store._execute_transaction(
                conn,
                cap=cap,
                nonce=row["run_nonce"],
                program_bytes=body,
                plan=plan,
                protocol_version="0.5",
                short=short,
            )
            return grant, outcome
        op = required_by(conn, ws, grant, plan) if plan is not None else None
        view = ProgramView(
            short,
            status,
            row["expires_at"],
            row["run_nonce"],
            count,
            len(body) if body else size,
            plan,
            f"@{op.slot} {op.op}" if op else None,
            ws,
        )
        conn.commit()
        return grant, view
    except sqlite3.OperationalError as exc:
        if _is_busy_error(exc):
            raise ProgramError(503, "BUSY") from exc
        raise
    finally:
        conn.close()
