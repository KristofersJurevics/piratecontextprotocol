"""PCP admission rules shared by direct and registered batches."""

from __future__ import annotations

import sqlite3
from typing import TYPE_CHECKING

from pcp.nbl.types import Operation, Plan

if TYPE_CHECKING:
    from pcp.storage import GrantRecord, WorkspaceRecord

EXPECT_POLICIES = ("off", "stateful", "all")
STATEFUL_OPS = frozenset({"task/done", "dd/claim", "dd/reply", "note/stage_delete", "ticket/confirm"})


def validate_policy(value: object) -> str:
    if value not in EXPECT_POLICIES:
        raise ValueError(f"Unknown expect_policy {value!r}")
    return str(value)


def required_by(
    conn: sqlite3.Connection,
    ws: WorkspaceRecord,
    grant: GrantRecord,
    plan: Plan,
) -> Operation | None:
    """Check the whole plan before slot 1, including lenient and preview plans."""
    policy = ws.expect_policy
    if policy == "off":
        return None
    written_keys: set[str] = set()
    for op in plan.ops:
        if op.access != "write":
            continue
        if policy == "all" or grant.scope.app or op.op in STATEFUL_OPS:
            return op
        if op.op == "mem/set":
            key = str(op.args[0])
            if not grant.can_see_memory(key):
                continue  # Do not disclose existence of a hidden key.
            if (
                key in written_keys
                or conn.execute(
                    "SELECT 1 FROM memory_revisions WHERE workspace_id=? AND key=? LIMIT 1",
                    (ws.id, key),
                ).fetchone()
            ):
                return op
            written_keys.add(key)
    return None


def extra_stage(plan: Plan) -> int | None:
    stages = (op.slot for op in plan.ops if op.op == "note/stage_delete")
    next(stages, None)
    return next(stages, None)


def ticket_guard(ws: WorkspaceRecord, action: str) -> str:
    if ws.expect_policy == "all" or (ws.expect_policy == "stateful" and action == "confirm"):
        return f"opt/expect/v{ws.version}/--/"
    return ""
