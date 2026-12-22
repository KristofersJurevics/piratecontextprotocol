"""Standalone NBL 0.1 compiler and execution plan data structures."""

from pcp.nbl.compiler import compile_program
from pcp.nbl.registry import (
    ALL_STANDARD_MODULES,
    READER_MODULES,
    STANDARD_REGISTRY,
    OperationSpec,
    ParamSpec,
    Registry,
)
from pcp.nbl.types import (
    CompileResult,
    Diagnostic,
    Limits,
    LiteralRef,
    Operation,
    Plan,
    PlanOptions,
    SlotRef,
    SlotResult,
)

__all__ = [
    "ALL_STANDARD_MODULES",
    "CompileResult",
    "Diagnostic",
    "Limits",
    "LiteralRef",
    "Operation",
    "OperationSpec",
    "ParamSpec",
    "Plan",
    "PlanOptions",
    "READER_MODULES",
    "Registry",
    "STANDARD_REGISTRY",
    "SlotRef",
    "SlotResult",
    "compile_program",
]
