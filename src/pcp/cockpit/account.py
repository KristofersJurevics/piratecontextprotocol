"""The single node owner and revocable browser sessions, independent of PCP grants."""

from __future__ import annotations

import argparse
import getpass
import hashlib
import os
import re
import secrets
import sqlite3
import sys
import time
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path

from argon2 import PasswordHasher
from argon2.exceptions import VerificationError

from pcp.config import Settings

ADMIN_PATH = "/pcp/admin"
SESSION_TTL = 12 * 3600
REMEMBER_TTL = 30 * 86400
HASHER = PasswordHasher(time_cost=3, memory_cost=24576, parallelism=1)
SCHEMA = """
CREATE TABLE IF NOT EXISTS owner (
    id INTEGER PRIMARY KEY CHECK(id=1),
    username TEXT NOT NULL,
    password_hash TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS sessions (
    digest BLOB PRIMARY KEY,
    csrf TEXT NOT NULL,
    expires INTEGER NOT NULL
);
"""


@dataclass(frozen=True)
class Session:
    username: str
    csrf: str
    expires: int


def _digest(token: str) -> bytes:
    return hashlib.sha256(token.encode("ascii")).digest()


class Owner:
    def __init__(self, path: Path, clock=time.time):
        self.path = Path(str(path.resolve()) + ".admin.db")
        self.clock = clock

    def _open(self):
        return sqlite3.connect(self.path.as_uri() + "?mode=rw", uri=True, timeout=3)

    def set_password(self, password: str, *, username: str | None = None) -> str:
        """Supply a username for first setup. Reset always keeps the existing account."""
        if not 15 <= len(password) <= 1024 or not password.strip():
            raise ValueError("Choose a password with 15 to 1024 characters.")
        if username is not None:
            if not re.fullmatch(r"[a-zA-Z0-9._@-]{1,64}", username):
                raise ValueError("Use 1–64 letters, digits or . _ @ - for the username.")
            self.path.parent.mkdir(parents=True, exist_ok=True)
            fd = os.open(self.path, os.O_CREAT | os.O_WRONLY | os.O_EXCL, 0o600)
            os.close(fd)
        elif not self.path.is_file():
            raise ValueError("Run pcp admin setup first.")
        encoded = HASHER.hash(password)
        with closing(self._open()) as db, db:
            if username is not None:
                db.executescript(SCHEMA)
                db.execute("INSERT INTO owner VALUES(1,?,?)", (username, encoded))
            else:
                if not db.execute("UPDATE owner SET password_hash=? WHERE id=1", (encoded,)).rowcount:
                    raise ValueError("No account found.")
                username = db.execute("SELECT username FROM owner WHERE id=1").fetchone()[0]
            db.execute("DELETE FROM sessions")
        return username

    def login(self, username: str, password: str, remember: bool) -> str | None:
        with closing(self._open()) as db, db:
            user, encoded = db.execute("SELECT username,password_hash FROM owner WHERE id=1").fetchone()
            try:
                HASHER.verify(encoded, password)
            except VerificationError:
                return None
            if username != user:
                return None
            now = int(self.clock())
            token = secrets.token_urlsafe(32)
            until = now + (REMEMBER_TTL if remember else SESSION_TTL)
            db.execute("DELETE FROM sessions WHERE expires<=?", (now,))
            # A concurrent reset must invalidate in-flight logins with the old password too.
            created = db.execute(
                """INSERT INTO sessions SELECT ?,?,? FROM owner WHERE id=1 AND password_hash=?""",
                (_digest(token), secrets.token_urlsafe(32), until, encoded),
            )
            return token if created.rowcount else None

    def session(self, token: str) -> Session | None:
        if not re.fullmatch(r"[A-Za-z0-9_-]{43}", token):
            return None
        with closing(self._open()) as db:
            row = db.execute(
                """SELECT username,csrf,expires FROM sessions CROSS JOIN owner
                   WHERE digest=? AND expires>?""",
                (_digest(token), self.clock()),
            ).fetchone()
        return Session(*row) if row else None

    def logout(self, token: str) -> None:
        with closing(self._open()) as db, db:
            db.execute("DELETE FROM sessions WHERE digest=?", (_digest(token),))


def add_admin_commands(sub):
    admin = sub.add_parser("admin", help="Configure the human administrator")
    actions = admin.add_subparsers(dest="action", required=True)
    for name in ("setup", "reset-password"):
        command = actions.add_parser(name)
        if name == "setup":
            command.add_argument("--username", default="admin")
        command.add_argument(
            "--password-stdin", action="store_true", help="Read one password from a private pipe"
        )
        command.set_defaults(func=configure)


def configure(args: argparse.Namespace) -> int:
    cfg = Settings.from_env()
    owner = Owner(cfg.db_path)
    try:
        if args.password_stdin:
            password = sys.stdin.readline().rstrip("\r\n")
        else:
            password = getpass.getpass("New administrator password: ")
            if getpass.getpass("Repeat password: ") != password:
                raise ValueError("Passwords differ.")
        user = owner.set_password(password, username=getattr(args, "username", None))
    except FileExistsError:
        print("Administrator already configured. Use pcp admin reset-password.", file=sys.stderr)
        return 1
    except (ValueError, EOFError, OSError, sqlite3.Error) as exc:
        print(str(exc), file=sys.stderr)
        return 1
    print(f"Administrator {user} configured. Previous sessions cleared.")
    print((cfg.public_base_origin or f"http://127.0.0.1:{cfg.port}") + ADMIN_PATH)
    return 0
