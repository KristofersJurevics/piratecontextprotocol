"""Fictional freight app. Each node commits only its own events and inventory."""

import json
import logging
import os
import secrets
from pathlib import Path

from pcp.applications.runtime import Refused
from pcp.lp import LPError

CONFIG = json.loads(Path(os.environ["FREIGHT_BRIEF"]).read_text("utf-8"))
HERE = CONFIG["workspace"]
LOG = logging.getLogger("uvicorn.error")


def available(context):
    return context.get("remaining", {s: t.get("capacity") for s, t in CONFIG.get("rates", {}).items()})


def brief(context):
    return {**CONFIG, "remaining": available(context)}


def outbox(context):
    events = context.get("events", [])
    # The operator gives each reader its own recipient label and no federation rights.
    if context.federation is None:
        events = [e for e in events if e["to"] == context.agent]
    return {"workspace": HERE, "events": events}


def incoming(context, workspace):
    record, data = context.federation.export(workspace)
    if data.get("workspace") != workspace or not isinstance(data.get("events"), list):
        raise LPError()
    events = data["events"]
    if any(not isinstance(e, dict) or e.get("from") != workspace or e.get("to") != HERE for e in events):
        raise LPError()
    LOG.info(
        "DISCOVERY_PULL local=%s source=%s epoch=%d version=%d count=%d",
        HERE,
        workspace,
        record.epoch,
        record.state,
        len(events),
    )
    return {"workspace": workspace, "epoch": record.epoch, "state": record.state, "events": events}


def inbox(context):
    snapshots = []
    for name in context.federation.members():
        if name == HERE:
            continue
        try:
            snapshots.append(incoming(context, name))
        except LPError as exc:
            snapshots.append({"workspace": name, "error": exc.code})
    return {"snapshots": snapshots}


def local(context, kind, order):
    matches = [e for e in outbox(context)["events"] if e["order"] == order and e["kind"] == kind]
    if len(matches) != 1:
        raise Refused("MISSING_LOCAL_EVENT")
    return matches[0]


def remote(context, kind, order, workspace=None):
    if workspace is None:
        # Only the initial quote needs to find a caller. Later steps pin the other side.
        sources = inbox(context)["snapshots"]
    else:
        sources = [incoming(context, workspace)]
    matches = [
        e for s in sources for e in s.get("events", []) if e.get("order") == order and e.get("kind") == kind
    ]
    if len(matches) != 1:
        raise Refused("AMBIGUOUS_ORDER" if matches else "MISSING_PEER_EVENT")
    return matches[0]


def publish(context, kind, order, to, **data):
    events = context.get("events", [])
    if any(e["order"] == order and e["kind"] == kind for e in events):
        raise Refused("ALREADY_PUBLISHED")
    event = {"kind": kind, "order": order, "from": HERE, "to": to, **data}
    context.set("events", [*events, event])
    return {"published": event}


def request(provider_workspace, order, context):
    provider = context.federation.resolve(provider_workspace)
    eligible = any(
        s.name == "freight"
        and s.attributes.get("destination") == CONFIG["destination"]
        and type(s.attributes.get("max_crates")) is int
        and s.attributes["max_crates"] >= CONFIG["crates"]
        for s in provider.services
    )
    if provider.workspace == HERE or not eligible:
        raise Refused("PROVIDER_UNSUITABLE")
    return publish(
        context,
        "request",
        order,
        provider.workspace,
        crates=CONFIG["crates"],
        destination=CONFIG["destination"],
        deadline=CONFIG["deadline"],
    )


def offers(context, req):
    quantity = req["crates"]
    if type(quantity) is not int or quantity <= 0 or req["destination"] != CONFIG["destination"]:
        raise Refused("INVALID_ORDER")
    remaining = available(context)
    return {
        s: {"eur": t["flat"] + t["unit"] * quantity, "arrival": t["arrival"], "available": remaining[s]}
        for s, t in CONFIG["rates"].items()
    }


def quote(order, context):
    req = remote(context, "request", order)
    return publish(context, "quote", order, req["from"], crates=req["crates"], options=offers(context, req))


def check_capacity(option, quantity):
    if type(option.get("available")) is not int:
        raise Refused("CAPACITY_UNKNOWN")
    if option["available"] < quantity:
        raise Refused("INSUFFICIENT_CAPACITY")


def accept(order, service, context):
    req = local(context, "request", order)
    quoted = remote(context, "quote", order, req["to"])
    if quoted["crates"] != req["crates"] or service not in quoted["options"]:
        raise Refused("QUOTE_MISMATCH")
    option = quoted["options"][service]
    check_capacity(option, req["crates"])
    if option["arrival"] > req["deadline"] or option["eur"] > CONFIG["budget_eur"]:
        raise Refused("OUTSIDE_BRIEF")
    return publish(
        context,
        "accept",
        order,
        req["to"],
        service=service,
        crates=req["crates"],
        eur=option["eur"],
        arrival=option["arrival"],
    )


def book(order, context):
    quoted = local(context, "quote", order)
    req = remote(context, "request", order, quoted["to"])
    accepted = remote(context, "accept", order, quoted["to"])
    service = accepted["service"]
    current = offers(context, req).get(service)
    if (
        not current
        or current["eur"] != accepted["eur"]
        or current["arrival"] != accepted["arrival"]
        or accepted["crates"] != req["crates"]
        or current["arrival"] > req["deadline"]
    ):
        raise Refused("ACCEPTANCE_MISMATCH")
    check_capacity(current, req["crates"])
    left = available(context)
    left[service] -= req["crates"]
    context.set("remaining", left)
    # A later refusal rolls this update back with the slot.
    return publish(
        context,
        "book",
        order,
        req["from"],
        service=service,
        crates=req["crates"],
        eur=current["eur"],
        arrival=current["arrival"],
        booking="bk_" + secrets.token_hex(5),
    )


def ack(order, booking, context):
    chosen = local(context, "accept", order)
    confirmed = remote(context, "book", order, chosen["to"])
    if confirmed["booking"] != booking or any(
        chosen[k] != confirmed[k] for k in ("service", "crates", "arrival", "eur")
    ):
        raise Refused("BOOKING_MISMATCH")
    return publish(context, "ack", order, chosen["to"], booking=booking)
