"""MCP tool discovery and single, owner-reviewed reads. Never called by an agent GET."""

from __future__ import annotations

import hashlib
import json
import re

from jsonschema import Draft202012Validator
from jsonschema.exceptions import SchemaError

from pcp.applications.mcp_http import Client, MCPError, parse_json

SAMPLE = "sample:inventory"
SAMPLE_TOOLS = {
    "get_stock": {
        "name": "get_stock",
        "description": "Look up available stock at a warehouse. Offline sample.",
        "annotations": {"readOnlyHint": True},
        "inputSchema": {
            "type": "object",
            "properties": {
                "warehouse": {"type": "string", "enum": ["Hamburg", "Oslo"], "default": "Hamburg"},
                "item": {"type": "string", "default": "Canvas bag", "maxLength": 60},
            },
            "required": ["warehouse", "item"],
        },
        "outputSchema": {
            "type": "object",
            "required": ["available"],
            "properties": {"available": {"type": "integer"}},
        },
    },
    "update_stock": {
        "name": "update_stock",
        "description": "Change the inventory count.",
        "inputSchema": {"type": "object"},
        "annotations": {"readOnlyHint": False},
    },
    "export_report": {
        "name": "export_report",
        "description": "Prepare a report.",
        "inputSchema": {"type": "object"},
    },
}


class Sample:
    version = "Offline sample"

    def catalog(self):
        return SAMPLE_TOOLS

    def call(self, name, arguments):
        if name != "get_stock":
            raise MCPError("Unknown sample tool.")
        return {
            "structuredContent": {
                **arguments,
                "available": 42 if arguments["warehouse"] == "Hamburg" else 18,
                "internal": {"shelf": "A-17", "cost_eur": 7.5},
            }
        }


def source(url, token):
    if url == SAMPLE and not token:
        return Sample()
    return Client(url, token)


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, allow_nan=False).encode()).hexdigest()


def revision(client, tool):
    return digest(
        [
            client.version,
            tool["name"],
            tool.get("inputSchema"),
            tool.get("outputSchema"),
            tool.get("annotations"),
            tool.get("execution"),
        ]
    )


def checked_schema(schema):
    # A bounded JSON Schema subset. In particular no network references or arbitrary regexes.
    def check(spec, depth):
        if depth > 10 or not isinstance(spec, dict):
            raise MCPError("Requires a more complex schema.")
        allowed = {
            "anyOf",
            "type",
            "title",
            "description",
            "default",
            "enum",
            "const",
            "examples",
            "$schema",
            "$id",
            "properties",
            "required",
            "additionalProperties",
            "items",
            "minItems",
            "maxItems",
            "minimum",
            "maximum",
            "exclusiveMinimum",
            "exclusiveMaximum",
            "minLength",
            "maxLength",
            "format",
            "readOnly",
            "writeOnly",
            "deprecated",
            "minProperties",
            "maxProperties",
        }
        if set(spec) - allowed:
            raise MCPError("Uses unsupported schema features.")
        props = spec.get("properties", {})
        if not isinstance(props, dict) or len(props) > 128:
            raise MCPError("Invalid properties.")
        for child in props.values():
            check(child, depth + 1)
        if "anyOf" in spec:
            variants = spec["anyOf"]
            if not isinstance(variants, list) or not 1 <= len(variants) <= 3:
                raise MCPError("Expected up to three input alternatives.")
            for child in variants:
                check(child, depth + 1)
        for key in ("items", "additionalProperties"):
            if key in spec and not isinstance(spec[key], bool):
                check(spec[key], depth + 1)

    check(schema, 0)
    try:
        Draft202012Validator.check_schema(schema)
    except SchemaError:
        raise MCPError("Invalid tool schema.") from None


def _scalar(value):
    return type(value) in (str, bool) or (type(value) is int and abs(value) <= 2**53 - 1)


def _control(spec):
    """Translate a reviewed input into a typed form control. Never run schema-provided code."""
    kind = spec.get("type")
    if spec.get("writeOnly") or spec.get("format") == "password":
        raise MCPError("Secret input fields are unavailable.")
    if "anyOf" in spec:
        if kind or "enum" in spec:
            raise MCPError("Requires a more complex choice of inputs.")
        variants = [_control(child) for child in spec["anyOf"]]
        kinds = {v["type"] for v in variants}
        if kinds - {"string", "integer", "boolean"} or len(kinds) != len(variants):
            raise MCPError("Choose distinct text, integer or yes/no alternatives.")
        variants.sort(key=lambda v: v["type"] != "string")
        return dict(type="choice", variants=variants)
    if kind == "array":
        item = spec.get("items")
        if not isinstance(item, dict) or not item.get("enum"):
            raise MCPError("Lists need a fixed set of choices.")
        control = _control(item)
        if control["type"] not in ("string", "integer", "boolean"):
            raise MCPError("Nested lists are unavailable.")
        return dict(
            type="array",
            choices=control["choices"],
            minimum=spec.get("minItems", 0),
            maximum=spec.get("maxItems", len(control["choices"])),
        )
    if kind not in ("string", "integer", "boolean"):
        raise MCPError("Only ordinary text, integer and yes/no fields are supported.")
    choices = spec.get("enum", [])
    if len(choices) > 128 or any(
        not _scalar(v) or not Draft202012Validator(spec).is_valid(v) for v in choices
    ):
        raise MCPError("Unsupported list of choices.")
    result = dict(type=kind, choices=choices)
    for key in ("minimum", "maximum", "minLength", "maxLength"):
        if key in spec:
            result[key] = spec[key]
    return result


def _argument(value):
    return _scalar(value) or (
        isinstance(value, list) and len(value) <= 128 and all(_scalar(item) for item in value)
    )


def parameters(tool):
    name = tool["name"]
    if not re.fullmatch(r"[a-zA-Z0-9._-]{1,128}", name):
        raise MCPError("Unsupported tool name.")
    hints = tool.get("annotations")
    if not isinstance(hints, dict) or hints.get("readOnlyHint") is not True:
        raise MCPError("A declared read-only tool is required.")
    if hints.get("destructiveHint", False) is not False:
        raise MCPError("The server flagged this tool as destructive.")
    if (tool.get("execution") or {}).get("taskSupport") == "required":
        raise MCPError("Requires a background task.")
    schema = tool.get("inputSchema")
    if (
        not isinstance(schema, dict)
        or schema.get("type") != "object"
        or len(schema.get("properties", {})) > 24
    ):
        raise MCPError("Needs a flat input with at most 24 fields.")
    checked_schema(schema)
    if "outputSchema" in tool:
        checked_schema(tool["outputSchema"])
    props = schema.get("properties", {})
    required = schema.get("required", [])
    if not set(required).issubset(props):
        raise MCPError("Missing required field definition.")
    params = []
    for key, spec in props.items():
        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_.-]{0,63}", key):
            raise MCPError("Unsupported parameter name.")
        param = dict(
            name=key,
            required=key in required,
            description=spec.get("description", "")[:300],
            **_control(spec),
        )
        if _argument(spec.get("default")) and Draft202012Validator(spec).is_valid(spec["default"]):
            param["default"] = spec["default"]
        params.append(param)
    return params


def discover(url, token):
    client = source(url, token)
    tools = client.catalog()
    cards = []
    revisions = {}
    for name, tool in tools.items():
        description = tool.get("description")
        card = {"name": name, "description": description[:600] if isinstance(description, str) else ""}
        try:
            card["parameters"] = parameters(tool)
            revisions[name] = revision(client, tool)
        except (MCPError, TypeError, AttributeError) as exc:
            card["blocked"] = str(exc) if isinstance(exc, MCPError) else "Invalid tool description."
        cards.append(card)
    return {"version": client.version, "tools": cards}, revisions


def capture(url, token, name, arguments, reviewed_revision):
    client = source(url, token)
    tool = client.catalog().get(name)
    if not tool or revision(client, tool) != reviewed_revision:
        raise MCPError("The tool changed. Discover it again and review its inputs.")
    params = parameters(tool)
    if (
        set(arguments) - {p["name"] for p in params}
        or not Draft202012Validator(tool["inputSchema"]).is_valid(arguments)
        or not all(_argument(v) for v in arguments.values())
    ):
        raise MCPError("Check the required arguments, types and allowed values.")
    result = client.call(name, arguments)
    if "structuredContent" in result:
        data = result["structuredContent"]
    else:
        items = result.get("content")
        if (
            not isinstance(items, list)
            or not items
            or any(
                not isinstance(item, dict)
                or item.get("type") != "text"
                or not isinstance(item.get("text"), str)
                for item in items
            )
        ):
            raise MCPError("Expected text or a structured result.")
        data = "\n".join(item["text"] for item in items)
        if data.lstrip().startswith(("{", "[")):
            data = parse_json(data.encode())
    if "outputSchema" in tool and (
        "structuredContent" not in result or not Draft202012Validator(tool["outputSchema"]).is_valid(data)
    ):
        raise MCPError("The result did not match the reviewed output schema.")
    return data
