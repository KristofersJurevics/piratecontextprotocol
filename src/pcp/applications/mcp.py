"""MCP tool discovery and single, owner-reviewed reads. Never called by an agent GET."""

from __future__ import annotations

import hashlib
import json
import re

from jsonschema import Draft202012Validator

from pcp.applications.mcp_http import Client, MCPError, parse_json

from .mcp_samples import EXAMPLES
from .mcp_samples import SAMPLE as SAMPLE
from .mcp_schema import checked_schema, tool_inputs, validate


def source(url, token):
    if url in EXAMPLES and not token:
        return EXAMPLES[url]()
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
    if "outputSchema" in tool:
        checked_schema(tool["outputSchema"])
    return tool_inputs(tool)[1]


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


def capture(url, token, name, arguments, reviewed_revision, baseline=None):
    client = source(url, token)
    tool = client.catalog().get(name)
    if not tool or revision(client, tool) != reviewed_revision:
        raise MCPError("The tool changed. Discover it again and review its inputs.")
    params = parameters(tool)
    if not any(p.get("whole") for p in params) and set(arguments) - {p["name"] for p in params}:
        raise MCPError("Unexpected parameter.")
    schema, _ = tool_inputs(tool)
    validate(schema, arguments)
    if baseline is not None:
        validate(schema, baseline)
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
        "structuredContent" not in result
        or not Draft202012Validator(checked_schema(tool["outputSchema"])).is_valid(data)
    ):
        raise MCPError("The result did not match the reviewed output schema.")
    return data
