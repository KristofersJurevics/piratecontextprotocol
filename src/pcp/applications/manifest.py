"""Application Interface 0.1 declarations. No application Python is run by this parser."""

from __future__ import annotations

import keyword
import re
from dataclasses import dataclass
from urllib.parse import quote

import yaml

from pcp.nbl.compiler import EXTERNAL_RESERVED_GROUPS, NAME_RE, compile_program
from pcp.nbl.registry import STANDARD_REGISTRY
from pcp.nbl.schema import Registry, registry_from_manifest
from pcp.nbl.types import Limits, Operation

INTERFACE = "0.1"
RESERVED = {
    "opt",
    "workspace",
    *EXTERNAL_RESERVED_GROUPS,
    *(n.split("/")[0] for n in STANDARD_REGISTRY.op_names()),
}


class _Loader(yaml.SafeLoader):
    def construct_mapping(self, node, deep=False):
        result = super().construct_mapping(node, deep)
        if len(node.value) != len(result):
            raise ValueError("Duplicate manifest key")
        return result


def identifier(value: str) -> str:
    if not isinstance(value, str) or not NAME_RE.fullmatch(value) or value in RESERVED:
        raise ValueError(
            "Use a non-reserved application ID with 1–32 lowercase letters, digits or underscores, starting with a letter"
        )
    return value


def _check(obj, keys: str, where: str) -> None:
    if not isinstance(obj, dict) or set(obj).difference(keys.split()):
        raise ValueError(f"Expected a mapping with supported keys in {where} ({keys})")


def _line(value, field: str) -> str:
    if not isinstance(value, str) or not value.strip() or not value.isprintable():
        raise ValueError(f"Expected a single line of text for {field}")
    return value


def operation_program(
    registry: Registry,
    name: str,
    inputs: dict,
    limits: Limits | None = None,
    *,
    stored: bool = False,
) -> tuple[str, Operation]:
    spec = registry.get(name)
    if not spec or not isinstance(inputs, dict) or set(inputs) != {p.name for p in spec.positionals}:
        raise ValueError(f"Provide exactly the declared parameters for {name}")
    if not all(isinstance(s, str) for s in inputs.values()):
        raise ValueError("Parameter values must be strings")
    program = name + "".join("/" + quote(inputs[p.name], safe="") for p in spec.positionals)
    if stored:
        # Grant creation already checked the node's limits. Rehydrate even when
        # they were larger than the standalone compiler defaults.
        limits = Limits(max_program_bytes=len(program), max_text_bytes=len(program))
    compiled = compile_program(program.encode("ascii"), registry, limits)
    if compiled.diagnostic:
        raise ValueError(f"{name} · {compiled.diagnostic.code} · {compiled.diagnostic.message}")
    assert compiled.plan and len(compiled.plan.ops) == 1
    return program, compiled.plan.ops[0]


@dataclass(frozen=True)
class Link:
    id: str
    installation: str
    inputs: dict[str, str]
    fields: list[str]


@dataclass(frozen=True)
class Manifest:
    id: str
    name: str
    version: str
    registry: Registry
    handlers: dict[str, str]
    title: str
    operation: str
    inputs: dict[str, str]
    fields: list[str]
    actions: list[dict]

    def link(self, installation: str, inputs=None, fields=None, limits=None) -> Link:
        values = {**self.inputs, **(inputs or {})}
        operation_program(self.registry, self.operation, values, limits)
        if fields is None:
            fields = self.fields
        if (
            not isinstance(fields, list)
            or not fields
            or any(f not in self.fields for f in fields)
            or len(fields) != len(set(fields))
        ):
            raise ValueError("Choose one or more distinct landing fields")
        return Link(self.id, installation, values, fields)


def parse_manifest(source: str) -> Manifest:
    try:
        data = yaml.load(source, Loader=_Loader)
    except yaml.YAMLError as exc:
        raise ValueError(f"Invalid manifest.yaml · {exc}") from exc
    _check(data, "id interface pcp version name operations landing_page next", "manifest")
    if str(data.get("interface", INTERFACE)) != INTERFACE or str(data.get("pcp")) != "0.5":
        raise ValueError("Expected Application Interface 0.1 and PCP 0.5")
    name = _line(data.get("name"), "name")
    version = data.get("version")
    if type(version) not in (int, float, str):
        raise ValueError("Specify the application version")
    ops = data.get("operations")
    if not isinstance(ops, list) or not ops:
        raise ValueError("Declare a list of operations")
    handlers = {}
    first_read = None
    for op in ops:
        _check(op, "name effect handler parameters summary", "operation")
        key = _line(op.get("name"), "operation name")
        parts = key.split("/")
        if (
            len(parts) != 2
            or not all(NAME_RE.fullmatch(p) for p in parts)
            or parts[0] in RESERVED
            or key in handlers
        ):
            raise ValueError(f"Invalid, reserved or duplicate operation {key}")
        if op.get("effect") not in ("READ", "WRITE"):
            raise ValueError(f"Declare READ or WRITE for {key}")
        if op["effect"] == "READ" and not first_read:
            first_read = key
        handler = _line(op.get("handler"), "handler")
        if not handler.isidentifier() or keyword.iskeyword(handler) or handler.startswith("_"):
            raise ValueError(f"Invalid handler for {key}")
        handlers[key] = handler
        _line(op.get("summary", key), "summary")
        params = op.get("parameters", {})
        if not isinstance(params, dict):
            raise ValueError(f"Expected named parameters for {key}")
        for param, kind in params.items():
            if (
                not isinstance(param, str)
                or not NAME_RE.fullmatch(param)
                or param == "context"
                or keyword.iskeyword(param)
                or kind not in ("TEXT", "KEY", "DATE", "PRIO")
            ):
                raise ValueError(f"Invalid parameter {param} or type for {key}")
    app_id = identifier(data.get("id", ops[0]["name"].split("/")[0]))
    registry = registry_from_manifest(ops, app_id)
    landing = data.get("landing_page")
    _check(landing, "title operation inputs fields", "landing_page")
    title = _line(landing.get("title", name), "title")
    operation = _line(landing.get("operation", first_read), "landing READ operation")
    spec = registry.get(operation)
    if not spec or spec.access != "read":
        raise ValueError("Landing pages require a READ operation")
    inputs = landing.get("inputs", {})
    if (
        not isinstance(inputs, dict)
        or set(inputs) - {p.name for p in spec.positionals}
        or not all(isinstance(v, str) for v in inputs.values())
    ):
        raise ValueError("Landing inputs must match declared parameter names and have string values")
    if len(inputs) == len(spec.positionals):
        operation_program(registry, operation, inputs)
    fields = landing.get("fields")
    if (
        not isinstance(fields, list)
        or not fields
        or not all(isinstance(f, str) and NAME_RE.fullmatch(f) for f in fields)
        or len(set(fields)) != len(fields)
    ):
        raise ValueError("List distinct landing field names")
    actions = data.get("next", [])
    if not isinstance(actions, list):
        raise ValueError("Expected a list of NEXT actions")
    used = {"ENTRY", "HELP", "RECEIPT", "REFRESH"}
    for action in actions:
        _check(action, "key caption operation inputs", "next")
        key = _line(action.get("key"), "action key")
        if key in used or not re.fullmatch("[A-Z][A-Z0-9_]{0,47}", key):
            raise ValueError("Use unique uppercase action keys")
        used.add(key)
        _line(action.get("caption"), "caption")
        operation_program(registry, _line(action.get("operation"), "operation"), action.get("inputs", {}))
    return Manifest(
        app_id,
        name,
        _line(str(version), "version"),
        registry,
        handlers,
        title,
        operation,
        inputs,
        fields,
        actions,
    )
