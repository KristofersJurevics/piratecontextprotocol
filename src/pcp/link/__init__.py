"""PCP Link's read-only file profile. No remote file paths, commands or HTTP forwarding."""

from __future__ import annotations

import json
import os
import re
from datetime import datetime, timezone
from urllib.parse import urlsplit

PROTOCOL = "pcp-files.v1"
CONNECT = "/link/files/v1"
LIMIT = 32768
MAX_FILES = 12
MAX_TTL = 600
CAP = r"[A-Za-z0-9_-]{22}"
ENTRY = re.compile(rf"/0\.4/({CAP})(?:/s/[A-Za-z0-9_-]{{16}})?(/help)?")
SUFFIXES = (".txt", ".md", ".csv", ".tsv", ".json", ".rst", ".yaml", ".yml", ".toml", ".py", ".js", ".ts")
MODULES = ["core.read", "link.snapshot"]


def origin(value=None):
    value = (value or os.getenv("PCP_LINK_ORIGIN") or "https://pcp.cx").rstrip("/")
    url = urlsplit(value)
    if (
        not re.fullmatch(r"https?://[A-Za-z0-9.-]+(?::[0-9]{1,5})?", value)
        or not url.hostname
        or url.port == 0
    ):
        raise ValueError("PCP_LINK_ORIGIN must be an HTTPS origin without a path.")
    if url.scheme == "http" and url.hostname not in ("localhost", "127.0.0.1"):
        raise ValueError("HTTP is only available on loopback.")
    return value


def utc():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_time(value):
    if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", value):
        raise ValueError("Expected a UTC timestamp.")
    return datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc).timestamp()


def unpack(raw, limit):
    def unique(pairs):
        obj = dict(pairs)
        if len(obj) != len(pairs):
            raise ValueError("Duplicate key.")
        return obj

    if not isinstance(raw, str) or len(raw.encode()) > limit:
        raise ValueError("Invalid frame.")
    value = json.loads(raw, object_pairs_hook=unique)
    if not isinstance(value, dict):
        raise ValueError("Expected an object.")
    return value


def check_files(rows):
    if not isinstance(rows, list) or not 2 <= len(rows) <= MAX_FILES * 2 or len(rows) % 2:
        raise ValueError("Choose between 1 and 12 text files.")
    names = set()
    for i, row in enumerate(rows):
        if (
            not isinstance(row, dict)
            or set(row) != {"label", "text"}
            or row["label"] != ("FILE", "TEXT")[i % 2]
        ):
            raise ValueError("Expected file and text rows.")
        text = row["text"]
        if not isinstance(text, str) or any(ord(c) < 32 and c not in "\r\n\t" for c in text):
            raise ValueError("Choose UTF-8 text files only.")
        if i % 2 == 0:
            if (
                not text.isprintable()
                or text.startswith(".")
                or "/" in text
                or "\\" in text
                or not text.lower().endswith(SUFFIXES)
                or len(text.encode()) > 255
                or text in names
            ):
                raise ValueError("Choose supported files with distinct, visible names.")
            names.add(text)
    if len(json.dumps(rows, ensure_ascii=False, separators=(",", ":")).encode()) > LIMIT:
        raise ValueError("Select less text. The snapshot limit is 32 KiB including JSON formatting.")


def snapshot(rows, observed, number):
    return dict(
        t="response",
        id=number,
        generation=1,
        status=200,
        result="OK",
        code="SNAPSHOT",
        state="v1",
        at=utc(),
        observed=observed,
        freshness="FRESH",
        modules=MODULES,
        data=rows,
        links=[],
    )
