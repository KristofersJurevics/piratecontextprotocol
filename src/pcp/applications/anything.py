"""A declarative, read-only JSON endpoint for PCP applications."""

from __future__ import annotations

import http.client
import ipaddress
import json
import os
import re
import socket
import ssl
from time import monotonic
from urllib.parse import quote, urlsplit

from pydantic import BaseModel, ConfigDict, Field

from pcp.applications.manifest import identifier, parse_manifest
from pcp.applications.runtime import LocalApplication, Refused

PARAM = re.compile(r"\{([a-z][a-z0-9_]{0,31})\}")
MAX_BYTES = 256 * 1024


def _private_origins():
    return {s.strip() for s in os.getenv("PCP_ANYTHING_ORIGINS", "").split(",") if s.strip()}


def open_connection(parts, internal, deadline):
    """Pin one resolved IP for this request, preserving the original host for TLS."""
    port = parts.port or (443 if parts.scheme == "https" else 80)
    host = parts.hostname
    conn = http.client.HTTPConnection(host, port, timeout=4)
    try:
        # Keep the original host for TLS and Host. Never resolve a checked name a second time.
        addresses = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
        for *_, address in addresses:
            ip = ipaddress.ip_address(address[0])
            if not internal and (not ip.is_global or ip.is_multicast or getattr(ip, "ipv4_mapped", None)):
                continue
            try:
                remaining = deadline - monotonic()
                if remaining <= 0:
                    break
                conn.sock = socket.create_connection((str(ip), port), timeout=remaining)
                break
            except OSError:
                continue
        if conn.sock is None:
            raise ValueError("Host unavailable. Private destinations require an operator-approved origin.")
        if parts.scheme == "https":
            conn.sock = ssl.create_default_context().wrap_socket(conn.sock, server_hostname=host)
        remaining = deadline - monotonic()
        if remaining <= 0:
            raise TimeoutError
        conn.sock.settimeout(remaining)
        return conn
    except (OSError, http.client.HTTPException, UnicodeError):
        conn.close()
        raise ValueError("Could not connect to this endpoint.") from None


def _get(url: str):
    """Connect to a validated address without redirects, cookies or proxy environment variables."""
    parts = urlsplit(url)
    internal = f"{parts.scheme}://{parts.netloc}" in _private_origins()
    if parts.scheme != "https" and not internal:
        raise ValueError("This origin is not enabled on the server.")
    target = parts.path or "/"
    if parts.query:
        target += "?" + parts.query
    deadline = monotonic() + 4
    conn = open_connection(parts, internal, deadline)
    try:
        conn.request(
            "GET",
            target,
            headers={
                "Accept": "application/json",
                "User-Agent": "PCP-Anything/0.1",
                "Host": parts.netloc,
                "Connection": "close",
            },
        )
        reply = conn.getresponse()
        if reply.status != 200:
            raise ValueError(f"Expected HTTP 200. Received HTTP {reply.status}. Redirects are not followed.")
        media = reply.headers.get_content_type()
        if not (media == "application/json" or media.endswith("+json")):
            raise ValueError("The endpoint must respond with JSON.")
        if reply.length is not None and reply.length > MAX_BYTES:
            raise ValueError("The JSON response exceeds 256 KiB.")
        raw = bytearray()
        while True:
            if monotonic() >= deadline:
                raise TimeoutError
            chunk = reply.read1(min(16384, MAX_BYTES + 1 - len(raw)))
            if not chunk:
                break
            raw.extend(chunk)
            if len(raw) > MAX_BYTES:
                raise ValueError("The JSON response exceeds 256 KiB.")
        if reply.length:
            raise ValueError("The JSON response was incomplete.")
        data = json.loads(raw.decode("utf-8"))
        # Reject non-finite numbers and unmatched Unicode surrogates before rendering.
        json.dumps(data, ensure_ascii=False, allow_nan=False).encode("utf-8")
        return data
    except (OSError, http.client.HTTPException, UnicodeError, json.JSONDecodeError, RecursionError):
        raise ValueError("Could not read a valid JSON response from this endpoint.") from None
    finally:
        conn.close()


def select_field(data, path):
    """Select one exact scalar path. Arrays are indexed by integer, objects by literal key."""
    for key in path:
        if isinstance(data, dict) and isinstance(key, str):
            data = data[key]
        elif isinstance(data, list) and type(key) is int and key >= 0:
            data = data[key]
        else:
            raise ValueError("The selected JSON field is unavailable.")
    if isinstance(data, (list, dict)):
        raise ValueError("Select individual fields, not entire objects.")
    return data


def inspect_fields(data, *, limit=128):
    fields = []

    def visit(value, path):
        if len(fields) >= limit or len(path) > 12:
            return
        if isinstance(value, dict):
            for key, child in value.items():
                visit(child, [*path, key])
        elif isinstance(value, list):
            for index, child in enumerate(value):
                visit(child, [*path, index])
        else:
            fields.append(
                {"path": path, "sample": json.dumps(value, ensure_ascii=False, allow_nan=False)[:180]}
            )

    visit(data, [])
    if not fields:
        raise ValueError("No scalar fields were found in the response.")
    return fields


class Endpoint(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    id: str
    name: str = Field(min_length=1, max_length=80)
    summary: str = Field(min_length=1, max_length=180)
    url: str = Field(min_length=1, max_length=2048)
    inputs: dict[str, str] = Field(default_factory=dict, max_length=8)
    fields: dict[str, list[str | int]] = Field(default_factory=dict, max_length=32)

    def target(self, inputs):
        parts = urlsplit(self.url)
        if (
            not self.url.isascii()
            or any(ord(c) <= 32 or ord(c) >= 127 for c in self.url)
            or parts.scheme not in ("http", "https")
            or not parts.hostname
            or parts.port == 0
            or not re.fullmatch(r"[a-zA-Z0-9.-]+(?::[0-9]{1,5})?", parts.netloc)
            or "#" in self.url
            or "\\" in self.url
            or parts.path.startswith("//")
            or re.search(r"[{}]", PARAM.sub("", self.url))
        ):
            raise ValueError("Use an absolute HTTPS URL without credentials or fragments.")
        if parts.scheme == "http" and "http://" + parts.netloc not in _private_origins():
            raise ValueError("Use HTTPS or ask the operator to allow this exact HTTP origin.")
        if set(PARAM.findall(self.url)) != set(inputs):
            raise ValueError("Provide a default for each {parameter} in the URL.")
        for name in PARAM.findall(parts.path):
            if inputs[name] in (".", "..") or re.search(r"[/\\%?#\x00-\x1f]", inputs[name]):
                raise ValueError("Invalid path parameter.")
        rendered = PARAM.sub(lambda m: quote(inputs[m[1]], safe=""), self.url)
        if any(part in (".", "..") for part in urlsplit(rendered).path.split("/")):
            raise ValueError("Invalid path segment.")
        if len(rendered) > 4096:
            raise ValueError("Rendered URL too long.")
        return rendered

    def declaration(self):
        op = identifier(self.id) + "/read"
        if any(
            len(path) > 12 or any(isinstance(k, int) and k < 0 for k in path) for path in self.fields.values()
        ):
            raise ValueError("Use up to 12 levels and non-negative array indices.")
        self.target(self.inputs)
        data = {
            "id": self.id,
            "name": self.name,
            "version": "1.0",
            "pcp": "0.5",
            "operations": [
                {
                    "name": op,
                    "effect": "READ",
                    "summary": self.summary,
                    "handler": "read",
                    "parameters": dict.fromkeys(self.inputs, "TEXT"),
                }
            ],
            "landing_page": {
                "operation": op,
                "inputs": self.inputs,
                "fields": list(self.fields) or ["value"],
            },
        }
        return json.dumps(data, ensure_ascii=False)

    def inspect(self):
        parse_manifest(self.declaration())
        return inspect_fields(_get(self.target(self.inputs)))

    def read(self, inputs):
        try:
            data = _get(self.target(inputs))
            return {key: select_field(data, path) for key, path in self.fields.items()}
        except (ValueError, KeyError, IndexError):
            raise Refused("SOURCE_UNAVAILABLE") from None

    def application(self, installation):
        if not self.fields:
            raise ValueError("Select at least one result field.")
        manifest = parse_manifest(self.declaration())

        def read(**inputs):
            return self.read(inputs)

        return LocalApplication(manifest, installation, {"read": read})
