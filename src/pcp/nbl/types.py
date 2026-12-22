"""Typed AST, diagnostics, and slot result types for NBL 0.1 (§9, §12, §56)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

MAX_INT64 = 9_223_372_036_854_775_807


@dataclass(frozen=True)
class Limits:
    max_batch_ops: int = 10
    max_text_bytes: int = 1024
    max_program_bytes: int = 2000


@dataclass(frozen=True)
class SlotRef:
    """Typed backward reference `@n` to a previous slot in the same batch."""

    slot: int


@dataclass(frozen=True)
class LiteralRef:
    """Literal object reference like `note.12`, `task.7`, or `dd.19`."""

    obj_type: str
    obj_id: int

    def format(self) -> str:
        return f"{self.obj_type}.{self.obj_id}"


@dataclass(frozen=True)
class PlanOptions:
    expect_version: int | None = None
    dry_run: bool = False
    lenient: bool = False
    view_receipt: bool = False
    claimed_by: str | None = None


@dataclass(frozen=True)
class Operation:
    slot: int
    op: str
    args: tuple[Any, ...]
    kwargs: dict[str, Any]
    returns: str
    module: str
    access: str  # "read" or "write"
    effect: str  # "none", "data", "ticket"


@dataclass(frozen=True)
class Plan:
    opts: PlanOptions
    ops: tuple[Operation, ...]

    @property
    def is_mutating(self) -> bool:
        """True if any registry entry declares write access (including ticket ops)."""
        return any(op.access == "write" for op in self.ops)

    @property
    def mode(self) -> str:
        return "lenient" if self.opts.lenient else "atomic"


@dataclass(frozen=True)
class Diagnostic:
    code: str
    http_status: int
    slot: int | None = None
    message: str = ""


@dataclass(frozen=True)
class CompileResult:
    plan: Plan | None = None
    diagnostic: Diagnostic | None = None

    @property
    def ok(self) -> bool:
        return self.plan is not None and self.diagnostic is None


@dataclass(frozen=True)
class SlotResult:
    slot: int
    status: str  # OK, ERROR, ROLLED_BACK, NOT_RUN, SKIPPED_DEPENDENCY
    op: str
    code: str = ""
    target: str = ""
    meta: dict[str, str] = field(default_factory=dict)
    data: Any = None
    http_status: int = 200

    def to_receipt_dict(self) -> dict[str, Any]:
        """Serialize receipt control metadata without storing private user text (§7.2)."""
        return {
            "slot": self.slot,
            "status": self.status,
            "op": self.op,
            "code": self.code,
            "target": self.target,
            "meta": dict(self.meta),
        }

    @classmethod
    def from_receipt_dict(cls, raw: dict[str, Any]) -> "SlotResult":
        return cls(
            slot=int(raw["slot"]),
            status=str(raw["status"]),
            op=str(raw["op"]),
            code=str(raw.get("code", "")),
            target=str(raw.get("target", "")),
            meta={str(k): str(v) for k, v in (raw.get("meta") or {}).items()},
        )
