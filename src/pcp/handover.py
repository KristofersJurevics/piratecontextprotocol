"""AP 1–4 helpers: UA view classification, stateless /g/ handover codec, 30s replay cache, and log helpers."""

from __future__ import annotations

import base64
import binascii
import re
import secrets
import threading
from collections import OrderedDict
from dataclasses import dataclass

HANDOVER_TOKEN_RE = re.compile(r"^[A-Za-z0-9_-]{1,32}$")
B64URL_RE = re.compile(r"^[A-Za-z0-9_-]+={0,2}$")
CAP_SEGMENT_RE = re.compile(r"(/(?:pcp/)?0\.[45]/)([A-Za-z0-9_-]{22})(/|$)")
SEED_SEGMENT_RE = re.compile(r"(/s/)([A-Za-z0-9_-]{16})(/|$)")
BATCH_NONCE_RE = re.compile(r"(/n/)([A-Za-z0-9_-]{16})(/|$)")
OBJECT_ID_RE = re.compile(r"(/read/(?:note|task|dd)/)(\d+)(/|$)")
RECEIPT_NONCE_RE = re.compile(r"(/receipt/)([A-Za-z0-9_-]{16})")
PROGRAM_TAIL_RE = re.compile(r"/(b|batch)/.*$")

READER_NOTICE = "Action URLs are handed over by the operator on request."


# ── AP 1: User-Agent Classification ─────────────────────────────────────


def reader_ua_prefix(user_agent: str | None) -> str | None:
    """Return canonical non-interactive reader UA prefix, or None for interactive Operator clients.

    AP 1 rule:
    - contains 'GoogleAgent-URLContext' or 'Google-Lens'
    - OR equals 'Google'
    - OR starts with 'Googlebot'
    """
    if not user_agent:
        return None
    ua = user_agent.strip()
    if not ua:
        return None
    if "GoogleAgent-URLContext" in ua:
        return "GoogleAgent-URLContext"
    if "Google-Lens" in ua:
        return "Google-Lens"
    if ua == "Google":
        return "Google"
    if ua.startswith("Googlebot"):
        return "Googlebot"
    return None


def is_reader_user_agent(user_agent: str | None) -> bool:
    return reader_ua_prefix(user_agent) is not None


# ── AP 2: Stateless /g/<token>/<base64url-pfad> Codec ───────────────────


def generate_handover_token() -> str:
    """Generate a 12-char URL-safe random token (within AP 2's 8–16 char range)."""
    return base64.urlsafe_b64encode(secrets.token_bytes(9)).decode("ascii").rstrip("=")


def is_valid_handover_token(token: str) -> bool:
    """Accept 1–32 URL-safe chars: operator-minted tokens are 12 chars, but
    assistant- or human-constructed handover URLs may use any short token."""
    return bool(HANDOVER_TOKEN_RE.fullmatch(token))


def encode_handover_path(path: str) -> str:
    """Encode an absolute URL path (leading '/' preserved) as unpadded URL-safe Base64."""
    cleaned = path if path.startswith("/") else "/" + path
    return base64.urlsafe_b64encode(cleaned.encode("ascii")).decode("ascii").rstrip("=")


def decode_handover_path(encoded: str, *, max_url_bytes: int = 2000) -> str | None:
    """Decode a URL-safe Base64 path (tolerating missing/present padding) and validate target under /pcp/.

    Returns normalized '/pcp/...' Location target or None if invalid / out of scope (caller returns 404).
    """
    if not encoded or not B64URL_RE.fullmatch(encoded):
        return None
    stripped = encoded.rstrip("=")
    if not stripped:
        return None
    padded = stripped + ("=" * ((-len(stripped)) % 4))
    if encoded not in (stripped, padded):
        return None
    try:
        raw_bytes = base64.urlsafe_b64decode(padded.encode("ascii"))
    except binascii.Error:
        return None
    if not raw_bytes or len(raw_bytes) > max_url_bytes:
        return None
    try:
        decoded = raw_bytes.decode("ascii")
    except UnicodeDecodeError:
        return None

    # Reject raw control chars, whitespace, query delimiter, fragment, or protocol-relative '//'
    if any(ord(ch) <= 0x20 or ord(ch) == 0x7F or ch in "?#" for ch in decoded):
        return None
    if decoded.startswith("//") or "\\" in decoded:
        return None

    target = decoded if decoded.startswith("/") else "/" + decoded

    # Only targets under /pcp/ are valid (AP 2).
    if not target.startswith("/pcp/"):
        return None
    if len(target) > max_url_bytes:
        return None

    # Reject empty/dot/parent path traversal segments in non-batch or leading segments
    parts = target[1:].split("/")
    if any(re.sub(r"(?i)%2e", ".", seg) in ("", ".", "..") for seg in parts):
        return None

    return target


# ── AP 3: 30s In-Memory Replay Cache for Non-Interactive Fetchers ───────


@dataclass(frozen=True)
class CachedReplayResponse:
    expires_at: float
    status_code: int
    headers: tuple[tuple[str, str], ...]
    body: bytes
    stamp: tuple


class ReaderReplayCache:
    """Small thread-safe bounded in-memory TTL replay cache keyed by (ua_prefix, media, raw_path_bytes)."""

    def __init__(self, *, ttl_seconds: float = 30.0, max_entries: int = 256) -> None:
        self.ttl_seconds = max(0.0, float(ttl_seconds))
        self.max_entries = max(16, int(max_entries))
        self._lock = threading.Lock()
        self._entries: OrderedDict[tuple[str, str, bytes], CachedReplayResponse] = OrderedDict()

    def get(
        self,
        key: tuple[str, str, bytes],
        *,
        now_ts: float,
    ) -> CachedReplayResponse | None:
        if self.ttl_seconds <= 0:
            return None
        with self._lock:
            entry = self._entries.get(key)
            if entry is None:
                return None
            if now_ts >= entry.expires_at:
                del self._entries[key]
                return None
            self._entries.move_to_end(key)
            return entry

    def put(
        self,
        key: tuple[str, str, bytes],
        *,
        now_ts: float,
        status_code: int,
        headers: list[tuple[str, str]],
        body: bytes,
        stamp: tuple,
    ) -> None:
        if self.ttl_seconds <= 0:
            return
        entry = CachedReplayResponse(
            expires_at=now_ts + self.ttl_seconds,
            status_code=status_code,
            headers=tuple(headers),
            body=body,
            stamp=stamp,
        )
        with self._lock:
            self._prune_locked(now_ts)
            self._entries[key] = entry
            self._entries.move_to_end(key)
            while len(self._entries) > self.max_entries:
                self._entries.popitem(last=False)

    def _prune_locked(self, now_ts: float) -> None:
        expired = [k for k, v in self._entries.items() if now_ts >= v.expires_at]
        for k in expired:
            del self._entries[k]


# ── AP 4: Safe Path Formatting for Structured Access Logs ───────────────


G_SEGMENT_RE = re.compile(r"^/g/([A-Za-z0-9_-]{1,32})/([A-Za-z0-9_-]{9,}=*)$")


def mask_path_for_log(path: str) -> str:
    """Keep only the route shape in logs (§63.3): no capabilities, seeds, batch
    nonces, object ids, receipt nonces, program text or /g/ payloads."""
    # The entire program route is sensitive, even when malformed or too long.
    if "/lp/resolve/" in path or "/lp/record/" in path:
        return "/{mount}/{cap}/lp/{action}/{reference}"
    if "/p/" in path or path.endswith("/p"):
        return "/{mount}/{cap}/p/{program}"
    if "/history" in path:
        return "/{mount}/{cap}/history" + ("/before/{cursor}" if "/before/" in path else "")
    masked = CAP_SEGMENT_RE.sub(lambda m: f"{m.group(1)}{{cap}}{m.group(3)}", path)
    masked = G_SEGMENT_RE.sub(lambda m: f"/g/{m.group(1)[:4]}\u2026/{m.group(2)[:8]}...", masked)
    masked = SEED_SEGMENT_RE.sub(r"\1{seed}\3", masked)
    masked = BATCH_NONCE_RE.sub(r"\1{nonce}\3", masked)
    masked = OBJECT_ID_RE.sub(r"\1{id}\3", masked)
    masked = RECEIPT_NONCE_RE.sub(r"\1{nonce}", masked)
    masked = PROGRAM_TAIL_RE.sub(r"/\1/{program}", masked)
    return masked


def mask_token_for_log(token: str | None) -> str:
    """§63.3: never log the actual handover token — keep a short correlatable prefix only."""
    if not token:
        return "-"
    return f"{token[:4]}\u2026"
