"""Report inbox for the optional public host. Run with a separate, private data directory."""

from __future__ import annotations

import asyncio
import hashlib
import os
import re
import secrets
import sqlite3
import time
from contextlib import asynccontextmanager, suppress
from pathlib import Path
from urllib.parse import unquote

from starlette.applications import Starlette
from starlette.requests import Request
from starlette.routing import Route

from pcp.link import origin
from pcp.link.gateway import Window
from pcp.moderation import BLOCK, REF, REVIEW, authorized, internal, payload, result, secret

LIFETIME = 7 * 86400
PUBLIC = "/report/api"
KINDS = ("illegal", "personal", "threat", "copyright", "safety", "spam", "other")
# Private URLs and entire grants have no place in a report or public decision.
PRIVATE_PATH = re.compile(
    r"(?i)(?:/0\.[45]/|/g/|/play/|/receipt/|/link/files/|/(?:report|melden)#case-|/n/[\w-]{16}/b/|Bearer\s+|(?<![\w-])(?=[a-z0-9_-]*[0-9_-])[a-z0-9_-]{22}(?![\w-])|(?<![\w-])[\w-]{43}(?![\w-]))"
)


def clean(data, key, size):
    value = data.get(key, "")
    if (
        not isinstance(value, str)
        or len(value) > size
        or any(ord(c) < 32 and c not in "\r\n\t" for c in value)
    ):
        raise ValueError
    check = value
    for _ in range(3):
        if PRIVATE_PATH.search(check):
            raise ValueError("private")
        check = unquote(check)
    return value.strip()


def hash_key(value):
    return hashlib.sha256(value.encode()).hexdigest()


class Inbox:
    def __init__(self, path, clock):
        self.clock = clock
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.executescript("""
            PRAGMA journal_mode=MEMORY;
            PRAGMA secure_delete=ON;
            PRAGMA temp_store=MEMORY;
            CREATE TABLE IF NOT EXISTS reports(
            id TEXT PRIMARY KEY, token_hash TEXT UNIQUE NOT NULL,
            created INTEGER NOT NULL, expires INTEGER NOT NULL,
            reference TEXT NOT NULL, location TEXT NOT NULL,
            kind TEXT NOT NULL, details TEXT NOT NULL, name TEXT NOT NULL,
            email TEXT NOT NULL, good_faith INTEGER NOT NULL,
            decision TEXT NOT NULL DEFAULT 'open', reason TEXT NOT NULL DEFAULT '',
            decided INTEGER);
            CREATE INDEX IF NOT EXISTS expiry ON reports(expires);
        """)

    def expire(self):
        with self.db:
            self.db.execute("DELETE FROM reports WHERE expires<=?", (self.clock(),))

    def submit(self, data):
        kind = clean(data, "kind", 20)
        ref = clean(data, "reference", 32).upper()
        location = clean(data, "location", 150)
        name = clean(data, "name", 100)
        email = clean(data, "email", 254)
        details = clean(data, "details", 2500)
        if ref and not REF.fullmatch(ref):
            raise ValueError("reference")
        if (
            kind not in KINDS
            or not details
            or (email and not re.fullmatch(r"[^@\s<>,;:?&]+@[^@\s<>,;:?&]+\.[^@\s<>,;:?&]+", email))
        ):
            raise ValueError
        if self.db.execute("SELECT COUNT(*) FROM reports").fetchone()[0] >= 3000:
            return result({"error": "full"}, 503)
        key = secrets.token_urlsafe(32)
        case = "R-" + secrets.token_hex(8).upper()
        now = int(self.clock())
        with self.db:
            self.db.execute(
                """INSERT INTO reports
                (id,token_hash,created,expires,reference,location,kind,details,name,email,good_faith)
                VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    case,
                    hash_key(key),
                    now,
                    now + LIFETIME,
                    ref,
                    location,
                    kind,
                    details,
                    name,
                    email,
                    data.get("goodFaith") is True,
                ),
            )
        return result(dict(id=case, key=key, expires=now + LIFETIME), 201)

    def status(self, data):
        key = data.get("key")
        if not isinstance(key, str) or not re.fullmatch(r"[a-zA-Z0-9_-]{43}", key):
            return result({}, 404)
        row = self.db.execute(
            "SELECT id,created,expires,decision,reason,decided FROM reports WHERE token_hash=?",
            (hash_key(key),),
        ).fetchone()
        return result(dict(row)) if row else result({}, 404)

    def list(self, data):
        page = data.get("page", 0)
        if type(page) is not int or not 0 <= page <= 300:
            raise ValueError
        rows = self.db.execute(
            """SELECT id,created,expires,reference,location,kind,details,name,email,
                             good_faith,decision,reason,decided FROM reports
                             ORDER BY (decision='open') DESC, created DESC, id LIMIT 16 OFFSET ?""",
            (15 * page,),
        ).fetchall()
        return result(dict(items=[dict(r) for r in rows[:15]], more=len(rows) > 15, open=self.pending()))

    def pending(self):
        return self.db.execute("SELECT COUNT(*) FROM reports WHERE decision='open'").fetchone()[0]

    async def decide(self, data, block):
        case = clean(data, "id", 24)
        choice = data.get("decision")
        reason = clean(data, "reason", 600)
        if choice not in ("block", "keep") or len(reason) < 8:
            raise ValueError
        row = self.db.execute("SELECT reference,decision FROM reports WHERE id=?", (case,)).fetchone()
        if not row:
            return result({}, 404)
        if row["decision"] != "open":
            return result({"error": "already_decided"}, 409)
        ref = row["reference"]
        decision = "kept"
        if choice == "block":
            if not REF.fullmatch(ref) or data.get("reference") != ref:
                raise ValueError
            # The target is bound to the report. There is no lookup or read by reference.
            try:
                blocked = await asyncio.to_thread(block, ref, reason)
            except OSError:
                return result({"error": "unavailable"}, 503)
            decision = "blocked" if blocked else "gone"
        with self.db:
            self.db.execute(
                "UPDATE reports SET decision=?,reason=?,decided=? WHERE id=?",
                (decision, reason, int(self.clock()), case),
            )
        return result(dict(id=case, decision=decision))


def app(base, path, admin_key, block_key, clock=time.time, block=None):
    base = origin(base)
    submissions = Window(5, 600)
    checks = Window(80, 60)
    global_limit = Window(100, 60)
    lock = asyncio.Lock()
    box = Inbox(path, clock)

    def remove(ref, reason):
        service, port = ("pcp-spaces", 8791) if ref.startswith("W-") else ("pcp-link", 8790)
        status, value = internal(service, port, BLOCK, block_key, dict(reference=ref, reason=reason))
        if status != 200 or type(value.get("blocked")) is not bool:
            raise OSError
        return value["blocked"]

    async def reap():
        while True:
            await asyncio.sleep(30)
            box.expire()
            for window in (checks, submissions, global_limit):
                window.prune()

    @asynccontextmanager
    async def lifespan(_):
        box.expire()
        task = asyncio.create_task(reap())
        try:
            yield
        finally:
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task
            box.db.close()

    async def dispatch(req: Request):
        admin = req.scope["path"] == REVIEW
        if admin:
            if not authorized(req, admin_key):
                return result({}, 404)
        elif (
            req.headers.get("origin") != base
            or req.headers.get("sec-fetch-site", "same-origin") != "same-origin"
            or req.headers.get("x-pcp-report") != "1"
        ):
            return result({}, 403)
        try:
            box.expire()
            data = await payload(req)
            action = data.get("action")
            if admin:
                if action == "list":
                    return box.list(data)
                if action == "count":
                    return result(dict(open=box.pending()))
                if action == "decide":
                    async with lock:
                        return await box.decide(data, block or remove)
            else:
                ip = req.client.host if req.client else "unknown"
                if action == "submit":
                    if not submissions.admit(ip) or not global_limit.admit("*"):
                        return result({"error": "limit"}, 429)
                    return box.submit(data)
                if action == "status":
                    if not checks.admit(ip):
                        return result({}, 429)
                    return box.status(data)
            raise ValueError
        except (ValueError, TypeError, RecursionError) as exc:
            code = str(exc) if str(exc) in ("private", "reference") else "invalid"
            return result({"error": code}, 400)
        except sqlite3.Error:
            return result({"error": "unavailable"}, 503)

    async def health(_):
        return result({"status": "ok"})

    routes = [Route(url, dispatch, methods=["POST"]) for url in (PUBLIC, REVIEW)]
    routes.append(Route("/healthz", health, methods=["GET"]))
    server = Starlette(routes=routes, lifespan=lifespan)
    server.router.redirect_slashes = False
    return server


if __name__ == "__main__":
    import uvicorn

    os.umask(0o077)
    uvicorn.run(
        app(
            os.environ["SPACE_ORIGIN"],
            Path("/reports/inbox.db"),
            secret("PCP_REVIEW_KEY"),
            secret("PCP_BLOCK_KEY"),
        ),
        host="0.0.0.0",
        port=8792,
        workers=1,
        ws="none",
        access_log=False,
        log_level="warning",
        limit_concurrency=64,
        server_header=False,
    )
