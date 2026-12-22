"""Turn bounded, local MCP schemas into form controls and validate owner test inputs."""

from __future__ import annotations

import math
import re
from datetime import datetime

from jsonschema import Draft202012Validator, FormatChecker
from jsonschema.exceptions import SchemaError

from .mcp_http import MCPError

MAX_INT = 2**53 - 1
formats = FormatChecker(formats=["date"])


@formats.checks("date-time", raises=(ValueError, TypeError))
def check_datetime(value):
    if not isinstance(value, str):
        return True
    return bool(
        re.fullmatch(r"\d{4}-\d\d-\d\d[Tt]\d\d:\d\d:\d\d(?:\.\d+)?(?:[Zz]|[+-]\d\d:\d\d)", value)
        and datetime.fromisoformat(value.upper()).tzinfo is not None
    )


def valid_json(value, depth=0):
    if depth > 12:
        return False
    if isinstance(value, dict):
        return len(value) <= 128 and all(
            isinstance(k, str) and valid_json(v, depth + 1) for k, v in value.items()
        )
    if isinstance(value, list):
        return len(value) <= 128 and all(valid_json(v, depth + 1) for v in value)
    if type(value) is int:
        return abs(value) <= MAX_INT
    if type(value) is float:
        return math.isfinite(value) and abs(value) <= MAX_INT
    return value is None or isinstance(value, (bool, str))


def checked_schema(schema, *, inputs=False):
    """Expand local definitions into one finite tree. No remote or recursive schemas."""
    allowed = {
        "type",
        "description",
        "title",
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
        "multipleOf",
        "uniqueItems",
        "minLength",
        "maxLength",
        "format",
        "readOnly",
        "writeOnly",
        "deprecated",
        "minProperties",
        "maxProperties",
        "oneOf",
        "anyOf",
        "allOf",
        "prefixItems",
    }
    remaining = 512

    def visit(spec, depth):
        nonlocal remaining
        remaining -= 1
        if remaining < 0 or depth > 12 or not isinstance(spec, dict):
            raise MCPError("Requires a more complex schema.")
        if "$ref" in spec:
            ref = spec["$ref"]
            if (
                not isinstance(ref, str)
                or not re.fullmatch(r"#/(?:\$defs|definitions)/[^/]+", ref)
                or set(spec) - {"$ref", "title", "description", "default"}
            ):
                raise MCPError("Only simple local schema references are supported.")
            _, group, key = ref.split("/")
            target = schema.get(group, {}).get(key.replace("~1", "/").replace("~0", "~"))
            return visit(target, depth + 1) | {k: v for k, v in spec.items() if k != "$ref"}
        out = dict(spec)
        if depth == 0:
            out.pop("$defs", None)
            out.pop("definitions", None)
        if set(out) - allowed:
            raise MCPError("Uses unsupported schema features.")
        if inputs and (spec.get("writeOnly") or spec.get("format") == "password"):
            raise MCPError("Secret input fields are unavailable.")
        if "properties" in spec:
            props = spec["properties"]
            if not isinstance(props, dict) or len(props) > 128:
                raise MCPError("Invalid properties.")
            out["properties"] = {name: visit(child, depth + 1) for name, child in props.items()}
        for key in ("anyOf", "oneOf", "allOf", "prefixItems"):
            if key in spec:
                if not isinstance(spec[key], list) or not 1 <= len(spec[key]) <= 32:
                    raise MCPError("Invalid number of schema alternatives.")
                out[key] = [visit(child, depth + 1) for child in spec[key]]
        for key in ("items", "additionalProperties"):
            if key in spec and not isinstance(spec[key], bool):
                out[key] = visit(spec[key], depth + 1)
        if "enum" in spec and (not isinstance(spec["enum"], list) or len(spec["enum"]) > 128):
            raise MCPError("Unsupported list of choices.")
        if "multipleOf" in spec and type(spec["multipleOf"]) not in (int, float):
            raise MCPError("Invalid multiple.")
        return out

    expanded = visit(schema, 0)
    try:
        Draft202012Validator.check_schema(expanded)
    except SchemaError:
        raise MCPError("Invalid tool schema.") from None
    return expanded


def validate(schema, values):
    if not valid_json(values):
        raise MCPError("Check number precision, nesting and collection sizes (up to 128 entries).")
    error = next(Draft202012Validator(schema, format_checker=formats).iter_errors(values), None)
    if error:
        path = ".".join(str(k) for k in error.absolute_path) or "inputs"
        raise MCPError(f"Check {path[:120]} against the tool's {error.validator} rule.")


def _control(spec):
    """The form is a convenience. The original constraints are checked before dispatch."""
    kind = spec.get("type")
    result = {"type": kind, "choices": []}
    union = next((k for k in ("oneOf", "anyOf") if k in spec), None)
    if "const" in spec:
        result = dict(type="constant", value=spec["const"])
    elif "enum" in spec and all(valid_json(v) and not isinstance(v, (dict, list)) for v in spec["enum"]):
        result = dict(type="enum", choices=spec["enum"])
    elif "allOf" in spec or "prefixItems" in spec:
        result = dict(type="json")
    elif union or isinstance(kind, list):
        variants = spec[union] if union else [{**spec, "type": k} for k in kind]
        alternatives = [_control(v) for v in variants]
        alternatives.sort(key=lambda v: v["type"] != "string")
        result = dict(type="choice", variants=alternatives)
    elif kind == "array":
        item = spec.get("items")
        if (
            isinstance(item, dict)
            and item.get("enum")
            and all(type(v) in (int, bool, str) for v in item["enum"])
        ):
            result.update(
                choices=item["enum"],
                minimum=spec.get("minItems", 0),
                maximum=spec.get("maxItems", len(item["enum"])),
            )
        elif isinstance(item, dict) and item:
            result = dict(
                type="list",
                item=_control(item),
                minimum=spec.get("minItems", 0),
                maximum=min(128, spec.get("maxItems", 128)),
            )
        else:
            result = dict(type="json")
    elif kind == "object" or "properties" in spec:
        props = spec.get("properties", {})
        if (
            not props
            or isinstance(spec.get("additionalProperties"), dict)
            or not set(spec.get("required", [])) <= props.keys()
        ):
            result = dict(type="json")
        else:
            result = dict(type="object", children=controls(spec))
    elif kind not in ("string", "number", "integer", "boolean", "null"):
        result = dict(type="json")
    for key in ("format", "minimum", "maximum", "minLength", "maxLength", "title", "description"):
        if key in spec:
            result[key] = spec[key][:300] if isinstance(spec[key], str) else spec[key]
    if (
        "default" in spec
        and valid_json(spec["default"])
        and Draft202012Validator(spec, format_checker=formats).is_valid(spec["default"])
    ):
        result["default"] = spec["default"]
    return result


def controls(schema):
    return [
        dict(**_control(spec), name=name, required=name in schema.get("required", []))
        for name, spec in schema.get("properties", {}).items()
    ]


def tool_inputs(tool):
    schema = checked_schema(tool.get("inputSchema"), inputs=True)
    if schema.get("type") != "object":
        raise MCPError("Expected an object input schema.")
    props = schema.get("properties", {})
    if (
        len(props) > 24
        or any(k in schema for k in ("oneOf", "anyOf", "allOf"))
        or (not props and schema.get("additionalProperties"))
        or not set(schema.get("required", [])) <= props.keys()
    ):
        return schema, [dict(name="arguments", type="json", whole=True, required=True)]
    return schema, controls(schema)
