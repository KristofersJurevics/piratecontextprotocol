"""Cryptographic identifier generation and syntax validation for PCP 0.4 (§4.1, §11.1)."""

from __future__ import annotations

import base64
import hashlib
import re
import secrets

CAP_RE = re.compile(r"^[A-Za-z0-9_-]{22}$")
NONCE_RE = re.compile(r"^[A-Za-z0-9_-]{16}$")
SEED_RE = NONCE_RE
TICKET_RE = re.compile(r"^t_[A-Za-z0-9_-]{22}$")

PREVIEW_UA_SUBSTRINGS = (
    "slackbot",
    "whatsapp",
    "discordbot",
    "twitterbot",
    "facebookexternalhit",
    "facebot",
    "telegrambot",
    "linkedinbot",
    "skypeuripreview",
    "embedly",
    "mattermost",
    "bingpreview",
    "msteams",
    "pinterest",
    "vkshare",
    "quora link preview",
    "outbrain",
)


def _b64url_nopad(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def generate_cap() -> str:
    """16 random bytes encoded as 22 unpadded Base64url characters (128-bit entropy)."""
    return _b64url_nopad(secrets.token_bytes(16))


def generate_nonce() -> str:
    """12 random bytes encoded as 16 unpadded Base64url characters (96-bit nonce/seed)."""
    return _b64url_nopad(secrets.token_bytes(12))


def generate_seed() -> str:
    """12 random bytes encoded as 16 unpadded Base64url characters."""
    return _b64url_nopad(secrets.token_bytes(12))


def generate_nonce_suggestions(count: int = 3) -> list[str]:
    """Return `count` distinct 16-char nonce suggestions without reserving anything."""
    out: list[str] = []
    seen: set[str] = set()
    while len(out) < count:
        cand = generate_nonce()
        if cand not in seen:
            seen.add(cand)
            out.append(cand)
    return out


def generate_ticket() -> str:
    """Literal `t_` followed by 22 unpadded Base64url characters (16 random bytes)."""
    return f"t_{_b64url_nopad(secrets.token_bytes(16))}"


def hash_cap(cap: str) -> str:
    return hashlib.sha256(cap.encode("ascii")).hexdigest()


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def is_valid_cap(value: str) -> bool:
    return bool(CAP_RE.fullmatch(value))


def is_valid_nonce(value: str) -> bool:
    return bool(NONCE_RE.fullmatch(value))


def is_valid_seed(value: str) -> bool:
    return bool(SEED_RE.fullmatch(value))


def is_valid_ticket(value: str) -> bool:
    return bool(TICKET_RE.fullmatch(value))


def is_preview_user_agent(user_agent: str | None) -> bool:
    if not user_agent:
        return False
    low = user_agent.lower()
    return any(marker in low for marker in PREVIEW_UA_SUBSTRINGS)
