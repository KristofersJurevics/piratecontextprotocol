"""Application adapters for the shared compiler, transaction and entry projection."""

from __future__ import annotations

import inspect
import json
import re
import sqlite3
from dataclasses import dataclass
from typing import Any, Callable, Protocol

from pcp.applications.manifest import Manifest
from pcp.applications.workspace.adapter import WORKSPACE as WORKSPACE
from pcp.lp import FEDERATION, LPError, directory_for
from pcp.nbl.schema import Registry
from pcp.nbl.types import Operation, SlotResult


class Application(Protocol):
    id: str
    name: str
    version: str
    registry: Registry

    def execute(self, store, conn, *, ws_id, grant, op, slot_values, now_ts, now_iso): ...
    @property
    def pages(self): ...


class Refused(Exception):
    """A deliberate business refusal. Only the public code goes to the agent."""

    def __init__(self, code: str):
        if not re.fullmatch(r"[A-Z][A-Z_]{1,39}", code):
            raise ValueError("Invalid public refusal code")
        self.code = code
        super().__init__(code)


class Context:
    """JSON state scoped to this workspace and installation, in the current slot transaction."""

    def __init__(
        self,
        conn: sqlite3.Connection,
        workspace_id: int,
        installation: str,
        writable: bool,
        *,
        agent: str | None = None,
    ):
        self._conn = conn
        self._scope = (workspace_id, installation)
        self._writable = writable
        # Only the public grant label is available to an application. A private operator
        # label and a caller's unverified opt/by claim both stay out of this field.
        self.agent = agent
        self.federation = None
        self.changed = False

    def get(self, key: str, default: Any = None) -> Any:
        row = self._conn.execute(
            "SELECT value FROM application_state WHERE workspace_id=? AND installation=? AND key=?",
            (*self._scope, key),
        ).fetchone()
        return json.loads(row[0]) if row else default

    def set(self, key: str, value: Any) -> None:
        if not self._writable:
            raise ValueError("READ handlers cannot change state")
        encoded = json.dumps(value, sort_keys=True, allow_nan=False)
        updated = self._conn.execute(
            """INSERT INTO application_state(workspace_id,installation,key,value) VALUES(?,?,?,?)
               ON CONFLICT(workspace_id,installation,key) DO UPDATE SET value=excluded.value
               WHERE value != excluded.value""",
            (*self._scope, key, encoded),
        )
        self.changed |= bool(updated.rowcount)

    def delete(self, key: str) -> None:
        if not self._writable:
            raise ValueError("READ handlers cannot change state")
        deleted = self._conn.execute(
            "DELETE FROM application_state WHERE workspace_id=? AND installation=? AND key=?",
            (*self._scope, key),
        )
        self.changed |= bool(deleted.rowcount)


@dataclass(frozen=True)
class Handler:
    function: Callable
    names: tuple[str, ...]
    with_context: bool


class LocalApplication:
    def __init__(self, manifest: Manifest, installation: str, namespace: dict):
        self.id = manifest.id
        self.name = manifest.name
        self.version = manifest.version
        self.registry = manifest.registry
        self.manifest = manifest
        self.installation = installation
        self.handlers = {}
        for spec in self.registry.all_specs():
            name = manifest.handlers[spec.op]
            fn = namespace.get(name)
            if (
                not inspect.isfunction(fn)
                or inspect.iscoroutinefunction(fn)
                or inspect.isgeneratorfunction(fn)
                or inspect.isasyncgenfunction(fn)
            ):
                raise ValueError(f"Define a synchronous function {name} in handlers.py")
            params = tuple(p.name for p in spec.positionals)
            sig = inspect.signature(fn)
            with_context = "context" in sig.parameters
            try:
                sig.bind(**dict.fromkeys(params), **({"context": None} if with_context else {}))
            except TypeError as exc:
                raise ValueError(f"Check parameters for {name} · {exc}") from exc
            self.handlers[spec.op] = Handler(fn, params, with_context)

    def execute(self, store, conn, *, ws_id, grant, op: Operation, **kwargs):
        from pcp.storage import _DomainError

        spec = grant.allowed_registry().get(op.op)
        if not spec or spec.access != op.access:
            raise _DomainError("UNKNOWN_OP", 422)
        handler = self.handlers[op.op]
        context = Context(
            conn,
            ws_id,
            self.installation,
            spec.access == "write",
            agent=grant.label if "core.attribution" in grant.module_set else None,
        )
        if FEDERATION in grant.module_set:
            context.federation = directory_for(store._get_workspace_locked(conn, ws_id), grant, store.clock())
        args = dict(zip(handler.names, op.args, strict=True))
        if handler.with_context:
            args["context"] = context
        try:
            result = handler.function(**args)
            if not isinstance(result, dict) or not all(isinstance(k, str) for k in result):
                raise ValueError("Handler must return a JSON object")
            # Freeze the result in this slot, before a later slot can change it.
            data = json.loads(json.dumps(result, ensure_ascii=False, allow_nan=False).encode("utf-8"))
            if op.op == self.manifest.operation:
                data = {field: data[field] for field in grant.scope.app.fields}
        except (LPError, Refused) as exc:
            raise _DomainError(exc.code, 409) from None
        except sqlite3.OperationalError as exc:
            if getattr(exc, "sqlite_errorcode", None) in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
                raise
            raise _DomainError("APPLICATION_ERROR", 500) from None
        except Exception:
            # Handler exception strings may contain private inputs or credentials.
            raise _DomainError("APPLICATION_ERROR", 500) from None
        code = "READ" if spec.access == "read" else ("UPDATED" if context.changed else "UNCHANGED")
        return SlotResult(op.slot, "OK", op.op, code=code, data=data), None, context.changed

    @property
    def pages(self):
        from pcp.applications import pages

        return pages
