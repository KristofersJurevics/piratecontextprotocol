"""Small internal interface for the hosted test services. Off on ordinary nodes."""

from __future__ import annotations

import http.client
import json
import os
import re
import secrets
from pathlib import Path

from starlette.responses import JSONResponse

REF = re.compile(r"[WF]-[A-F0-9]{24}")
REVIEW = "/_review"
BLOCK = "/_block"
PRIVATE = {
    "Cache-Control": "private, no-store",
    "X-Robots-Tag": "noindex, nofollow, noarchive",
    "Referrer-Policy": "no-referrer",
    "X-Content-Type-Options": "nosniff",
}


def reference(kind):
    return kind + "-" + secrets.token_hex(12).upper()


def secret(name):
    path = os.getenv(name)
    if not path:
        return None
    key = Path(path).read_text("ascii").strip()
    if not re.fullmatch(r"[a-zA-Z0-9_-]{43,128}", key):
        raise ValueError("Invalid internal service key.")
    return key


def authorized(request, key):
    given = request.headers.get("x-pcp-internal", "")
    return bool(key and given.isascii() and secrets.compare_digest(given, key))


def internal(host, port, path, key, payload):
    if not key:
        raise OSError("Service disabled")
    connection = http.client.HTTPConnection(host, port, timeout=5)
    try:
        connection.request(
            "POST",
            path,
            body=json.dumps(payload, ensure_ascii=False).encode(),
            headers={"X-PCP-Internal": key, "Content-Type": "application/json"},
        )
        response = connection.getresponse()
        data = json.loads(response.read(1024 * 1024))
        if not isinstance(data, dict):
            raise ValueError
        return response.status, data
    except (ValueError, http.client.HTTPException):
        raise OSError("Invalid service response") from None
    finally:
        connection.close()


async def payload(request, limit=16384):
    if (
        request.scope["query_string"]
        or request.headers.get("content-type", "").split(";")[0] != "application/json"
    ):
        raise ValueError
    body = bytearray()
    async for part in request.stream():
        if len(body) + len(part) > limit:
            raise ValueError
        body.extend(part)
    obj = json.loads(body.decode("utf-8"))
    if not isinstance(obj, dict):
        raise ValueError
    json.dumps(obj, ensure_ascii=False, allow_nan=False).encode()
    return obj


def result(data, code=200):
    return JSONResponse(data, status_code=code, headers=PRIVATE)


def footer(host, ref, html):
    url = f"{host}/report#{ref}"
    if html:
        return (
            f'<footer><p><a href="{url}" referrerpolicy="no-referrer">Report abuse / Missbrauch melden</a>'
            f' · ID <code>{ref}</code> · <a href="{host}/terms">Terms</a> · '
            f'<a href="{host}/privacy">Privacy</a> · <a href="{host}/impressum">Impressum</a></p></footer>'
        )
    return f"\n\nReport abuse / Missbrauch melden · ID {ref} · <{url}> · <{host}/terms>\n"


def reporting_send(send, host, ref):
    """PCP serves a single buffered HTML or Markdown document. Keep batch semantics intact."""
    start = None

    async def output(message):
        nonlocal start
        if message["type"] == "http.response.start":
            start = message
            return
        headers = dict(start["headers"])
        body = message.get("body", b"")
        media = headers.get(b"content-type", b"").split(b";")[0]
        if body and media in (b"text/html", b"text/markdown"):
            addition = footer(host, ref, media == b"text/html").encode()
            if media == b"text/html" and b"</body>" in body:
                before, after = body.rsplit(b"</body>", 1)
                body = before + addition + b"</body>" + after
            else:
                body += addition
            headers[b"content-length"] = str(len(body)).encode()
            headers[b"x-pcp-report-id"] = ref.encode()
        await send(dict(start, headers=list(headers.items())))
        await send(dict(message, body=body))

    return output


async def block_request(request, key, remove):
    if request.method != "POST" or not authorized(request, key):
        return result({}, 404)
    try:
        body = await payload(request, 4096)
        ref = body["reference"]
        reason = body["reason"]
        if (
            not isinstance(ref, str)
            or not REF.fullmatch(ref)
            or not isinstance(reason, str)
            or not 1 <= len(reason) <= 600
        ):
            raise ValueError
    except (KeyError, ValueError, RecursionError):
        return result({}, 400)
    return result({"blocked": await remove(ref, reason)})
