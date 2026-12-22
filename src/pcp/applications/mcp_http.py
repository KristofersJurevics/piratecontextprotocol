"""Short-lived, owner-initiated MCP Streamable HTTP exchanges."""

from __future__ import annotations

import http.client
import json
import os
import re
import secrets
from time import monotonic
from urllib.parse import urlsplit

from pcp import __version__
from pcp.applications.anything import open_connection

MODERN = "2026-07-28"
LEGACY = "2025-11-25"
INFO = {"name": "pcp-cockpit", "version": __version__}
MAX_CATALOG = 2 * 1024 * 1024
MAX_RESULT = 256 * 1024


class MCPError(ValueError):
    """Only locally generated diagnostics may reach the dashboard."""


def parse_json(raw):
    def unique(pairs):
        data = dict(pairs)
        if len(data) != len(pairs):
            raise MCPError("Duplicate key in JSON.")
        return data

    try:
        value = json.loads(raw.decode("utf-8"), object_pairs_hook=unique)
        json.dumps(value, ensure_ascii=False, allow_nan=False).encode()
        return value
    except (ValueError, RecursionError):
        raise MCPError("Invalid MCP JSON.") from None


def read_reply(reply, deadline, limit):
    """Consume one JSON object or one SSE response. Stop before a stream's keepalive."""
    media = reply.headers.get_content_type()
    if media not in ("application/json", "text/event-stream"):
        raise MCPError("This address did not return an MCP response.")
    if reply.length is not None and reply.length > limit:
        raise MCPError("The MCP response is too large. For a list, try a smaller limit or a narrower filter.")
    size = 0
    data = bytearray()
    while monotonic() < deadline:
        remaining = limit + 1 - size
        chunk = (
            reply.readline(remaining) if media == "text/event-stream" else reply.read1(min(16384, remaining))
        )
        size += len(chunk)
        if size > limit:
            raise MCPError(
                "The MCP response is too large. For a list, try a smaller limit or a narrower filter."
            )
        if not chunk:
            if reply.length:
                raise MCPError("Incomplete MCP response.")
            return bytes(data), size
        if media == "application/json":
            data.extend(chunk)
        elif not chunk.strip(b"\r\n"):
            if data:
                message = parse_json(data)
                if isinstance(message, dict) and "method" in message and "id" not in message:
                    data.clear()
                    continue
                return bytes(data), size
        elif chunk.startswith(b"data:"):
            data.extend(chunk[5:].lstrip(b" ").rstrip(b"\r\n") + b"\n")
    raise MCPError("The MCP request timed out.")


class Client:
    def __init__(self, url, token=""):
        self.parts = parts = urlsplit(url)
        if (
            not url.isascii()
            or not url.isprintable()
            or " " in url
            or len(url) > 2048
            or parts.scheme not in ("https", "http")
            or not parts.hostname
            or parts.port == 0
            or not re.fullmatch(r"[a-zA-Z0-9.-]+(?::[0-9]{1,5})?", parts.netloc)
            or any(c in url for c in ("#", "\\", "{", "}"))
            or parts.path.startswith("//")
            or any(segment in (".", "..") for segment in parts.path.split("/"))
        ):
            raise MCPError("Enter an absolute MCP endpoint URL without credentials or fragments.")
        self.internal = f"{parts.scheme}://{parts.netloc}" in {
            s.strip() for s in os.getenv("PCP_MCP_ORIGINS", "").split(",")
        }
        if parts.scheme != "https" and not (self.internal and parts.hostname in ("127.0.0.1", "localhost")):
            raise MCPError("Use HTTPS. Local HTTP needs an approved loopback origin in PCP_MCP_ORIGINS.")
        if token and not re.fullmatch(r"[A-Za-z0-9._~+/\-]+=*", token):
            raise MCPError("Enter just the bearer token.")
        self.token = token
        self.version = MODERN
        self.session = None
        self.remaining = MAX_CATALOG
        self.deadline = monotonic() + 15

    def _post(self, method, params, *, notification=False):
        key = secrets.token_hex(12)
        payload = dict(jsonrpc="2.0", method=method, params=params)
        if not notification:
            payload["id"] = key
        headers = {
            "Host": self.parts.netloc,
            "Accept": "application/json, text/event-stream",
            "Content-Type": "application/json",
            "User-Agent": "PCP-MCP/" + __version__,
            "Connection": "close",
        }
        if self.token:
            headers["Authorization"] = "Bearer " + self.token
        if self.version == MODERN:
            params["_meta"] = {
                "io.modelcontextprotocol/protocolVersion": MODERN,
                "io.modelcontextprotocol/clientInfo": INFO,
                "io.modelcontextprotocol/clientCapabilities": {},
            }
            headers["Mcp-Method"] = method
            if method == "tools/call":
                headers["Mcp-Name"] = params["name"]
        if method != "initialize":
            headers["MCP-Protocol-Version"] = self.version
        if self.session:
            headers["Mcp-Session-Id"] = self.session
        target = (self.parts.path or "/") + ("?" + self.parts.query if self.parts.query else "")
        if monotonic() >= self.deadline:
            raise MCPError("MCP deadline exceeded.")
        try:
            conn = open_connection(self.parts, self.internal, self.deadline)
        except ValueError:
            raise MCPError("Cannot reach the MCP endpoint. Private hosts require PCP_MCP_ORIGINS.") from None
        try:
            conn.request("POST", target, body=json.dumps(payload, allow_nan=False).encode(), headers=headers)
            reply = conn.getresponse()
            if reply.status in (401, 403):
                raise MCPError("Access denied. Check the MCP endpoint and its token.")
            if notification:
                if reply.status != 202:
                    raise MCPError("The server did not acknowledge initialization.")
                return None
            probe = method == "server/discover" and reply.status == 400
            if reply.status != 200 and not probe:
                raise MCPError(f"MCP returned HTTP {reply.status}. No redirect or retry was attempted.")
            if probe and reply.headers.get_content_type() not in ("application/json", "text/event-stream"):
                return None
            raw, size = read_reply(reply, self.deadline, self.remaining)
            self.remaining -= size
            if probe and not raw.strip():
                return None
            try:
                body = parse_json(raw)
            except MCPError:
                if probe:
                    return None
                raise
            if not isinstance(body, dict) or body.get("jsonrpc") != "2.0":
                if probe:
                    return None
                raise MCPError("Invalid JSON-RPC response.")
            if "error" in body:
                err = body["error"]
                if probe and isinstance(err, dict) and err.get("code") not in range(-32099, -32019):
                    return None
                raise MCPError("The MCP server rejected this request. Check the protocol and permissions.")
            result = body.get("result")
            if probe or body.get("id") != key or not isinstance(result, dict):
                raise MCPError("The MCP response did not match the request.")
            if result.get("resultType", "complete") != "complete":
                raise MCPError("This tool needs an interactive client.")
            if method == "initialize":
                self.session = reply.getheader("Mcp-Session-Id")
                if self.session is not None and not re.fullmatch(r"[!-~]{1,1024}", self.session):
                    raise MCPError("Invalid MCP session.")
            return result
        except (OSError, http.client.HTTPException, UnicodeError):
            raise MCPError("The MCP exchange failed or timed out. No retry was attempted.") from None
        finally:
            conn.close()

    def catalog(self):
        info = self._post("server/discover", {})
        if info is None:
            self.version = LEGACY
            info = self._post("initialize", dict(protocolVersion=LEGACY, clientInfo=INFO, capabilities={}))
            if info.get("protocolVersion") != LEGACY:
                raise MCPError("Unsupported MCP session version.")
            self._post("notifications/initialized", {}, notification=True)
        elif not isinstance(info.get("supportedVersions"), list) or MODERN not in info["supportedVersions"]:
            raise MCPError("Unsupported MCP version.")
        caps = info.get("capabilities")
        if not isinstance(caps, dict) or not isinstance(caps.get("tools"), dict):
            raise MCPError("This server does not advertise any tools.")
        tools = {}
        seen = set()
        page = {}
        for _ in range(32):
            result = self._post("tools/list", page)
            entries = result.get("tools")
            if not isinstance(entries, list) or len(tools) + len(entries) > 512:
                raise MCPError("Invalid or oversized tool catalog.")
            for tool in entries:
                name = tool.get("name") if isinstance(tool, dict) else None
                if not isinstance(name, str) or not name or name in tools:
                    raise MCPError("Invalid or duplicate MCP tool name.")
                tools[name] = tool
            if "nextCursor" not in result:
                return tools
            cursor = result["nextCursor"]
            if not isinstance(cursor, str) or cursor in seen:
                raise MCPError("Invalid or repeated catalog cursor.")
            seen.add(cursor)
            page = {"cursor": cursor}
        raise MCPError("Too many catalog pages.")

    def call(self, name, arguments):
        self.remaining = MAX_RESULT
        result = self._post("tools/call", dict(name=name, arguments=arguments))
        if result.get("isError", False) is not False:
            raise MCPError("The tool reported an error. Nothing was published.")
        return result
