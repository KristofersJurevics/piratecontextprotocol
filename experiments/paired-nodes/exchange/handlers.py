"""A local outbox and a live read of exactly one operator-paired PCP grant."""

import http.client
import json
import logging
import os
import re
from pathlib import Path

NODE = os.environ["PAIR_NODE"]
PEER = {"buyer": "dispatch", "dispatch": "buyer"}[NODE]
DATA = Path(os.environ["PCP_DB_PATH"]).parent
LOG = logging.getLogger("uvicorn.error")


def brief():
    return json.loads((DATA / "brief.json").read_text(encoding="utf-8"))


def outbox(context):
    return context.get("outbox", {"node": NODE, "sequence": 0, "messages": []})


def send(message, context):
    room = outbox(context)
    room["sequence"] += 1
    room["messages"].append({"number": room["sequence"], "from": context.agent, "text": message})
    room["messages"] = room["messages"][-8:]
    context.set("outbox", room)
    return {"node": NODE, "published": room["sequence"]}


def snapshot(text):
    """Read only PCP evidence. Never follow URLs or execute text from the peer."""
    header, sep, body = text.partition("\n" + "```")
    state = re.search(r"^STATE: v(\d+) \|", header, re.M)
    fence, _, body = ("```" + body).partition("\n")
    if not sep or not state or not re.fullmatch("`" + r"{3,}text", fence):
        raise ValueError("Missing PCP evidence")
    rows, end, _ = body.partition("\n" + fence[:-4] + "\n")
    if not end:
        raise ValueError("Incomplete PCP evidence")
    data = {}
    for line in rows.split("\n"):
        name, _, raw = line.partition(" | ")
        if name not in ("node", "sequence", "messages") or name in data:
            raise ValueError("Unexpected peer field")
        data[name] = json.loads(raw)
    messages = data["messages"]
    seq = data["sequence"]
    if (
        data["node"] != PEER
        or type(seq) is not int
        or seq < 0
        or not isinstance(messages, list)
        or len(messages) != min(8, seq)
    ):
        raise ValueError("Invalid outbox")
    for number, msg in enumerate(messages, start=seq - len(messages) + 1):
        if (
            not isinstance(msg, dict)
            or set(msg) != {"number", "from", "text"}
            or msg["number"] != number
            or not isinstance(msg["text"], str)
            or not isinstance(msg["from"], str)
        ):
            raise ValueError("Invalid message")
    return {"status": "OK", "peer": PEER, "peer_state": state[1], "sequence": seq, "messages": messages}


def inbox():
    # The operation has no URL parameter. Both the endpoint and the grant are fixed locally.
    connection = http.client.HTTPConnection(f"pair-{PEER}-internal", 8766, timeout=3)
    try:
        cap = (DATA / "peer.cap").read_text(encoding="ascii").strip()
        if not re.fullmatch("[a-zA-Z0-9_-]{22}", cap):
            raise ValueError("Pairing missing")
        connection.request(
            "GET",
            f"/pcp/{PEER}/0.5/{cap}",
            headers={
                "Accept": "text/markdown",
                "User-Agent": f"PCP-Pair/{NODE}",
                "Cache-Control": "no-cache",
            },
        )
        reply = connection.getresponse()
        if reply.status != 200 or reply.headers.get_content_type() != "text/markdown":
            raise ValueError("Peer unavailable")
        raw = reply.read(131073)
        if len(raw) > 131072:
            raise ValueError("Oversized outbox")
        result = snapshot(raw.decode("utf-8"))
    except (OSError, ValueError, TypeError, KeyError, http.client.HTTPException):
        LOG.warning("PAIR_PULL local=%s peer=%s status=unavailable", NODE, PEER)
        return {"status": "PEER_UNAVAILABLE", "peer": PEER, "retry": "Refresh INBOX in a few seconds."}
    finally:
        connection.close()
    LOG.info(
        "PAIR_PULL local=%s peer=%s version=%s sequence=%s",
        NODE,
        PEER,
        result["peer_state"],
        result["sequence"],
    )
    return result
