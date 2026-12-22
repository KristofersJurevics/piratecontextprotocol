"""Run destructive acceptance checks only on a fresh, isolated -probe deployment."""

from __future__ import annotations

import http.client
import json
import re
import secrets
import sqlite3
import subprocess
from pathlib import Path
from urllib.parse import urlsplit

PROJECT = Path.cwd().name
NODES = ["origin", "jetty", "inlet"]


def container(role):
    return f"{PROJECT}-{role}-1"


def check(path, address, expected=200):
    connection = http.client.HTTPConnection(address, 8765, timeout=10)
    try:
        connection.request(
            "GET", path, headers={"Accept": "text/markdown", "User-Agent": "PCP-Discovery-Check"}
        )
        reply = connection.getresponse()
        text = reply.read().decode()
        if reply.status != expected:
            raise RuntimeError(
                f"Expected {expected}, received {reply.status} on {address}, "
                + str(re.findall(r"CODE: ([A-Z_]+)", text))
            )
        return text
    finally:
        connection.close()


def program(op):
    return f"/n/{secrets.token_urlsafe(12)}/b/{op}"


def version(text):
    return int(re.search(r"^STATE: v(\d+)", text, re.M)[1])


def contacts(role):
    with sqlite3.connect(f"file:data/{role}/pcp.db?mode=ro", uri=True) as db:
        return json.loads(
            db.execute(
                "SELECT config_json FROM workspaces WHERE slug IN ('jetty','orchard','inlet')"
            ).fetchone()[0]
        )["lp"]["contacts"]


def remote(role, script, data=""):
    return subprocess.check_output(
        ["docker", "exec", "-i", container(role), "python", "-c", script], text=True, input=data
    ).strip()


def f01_to_f03(hosts):
    # Independent reference fixtures on two real listeners, outside the trading workspaces.
    setup = """
import os,sys,json
from pcp.storage import Storage
from pcp.lp import DISCOVERY,FEDERATION
from pcp.config import Settings
from pcp.nbl.registry import READER_V05_MODULES,ALL_BASIC_V05_MODULES
cfg=Settings.from_env()
db=Storage(cfg.db_path)
slug=sys.stdin.read()
lp={"directory":"urn:reference","workspace":slug,"node":slug+"-node","role":"primary","epoch":3}
ws=db.create_workspace(slug=slug,name=slug,config={"lp":lp})
db.set_next_id(ws.id,"note",17)
for modules in [ALL_BASIC_V05_MODULES, READER_V05_MODULES+(DISCOVERY,), READER_V05_MODULES+(DISCOVERY,FEDERATION)]:
 cap,_=db.create_grant(ws.id,modules=modules,protocol_version="0.5")
 print(cfg.normalized_prefix_v05+"/"+cap)
"""
    a, read, local = remote("origin", setup, "alpha").splitlines()
    b, export, _ = remote("jetty", setup, "beta").splitlines()
    for path, host, name in ((a, hosts["origin"], "alpha"), (b, hosts["jetty"], "beta")):
        assert "note.17" in check(path + program("note/add/" + name), host)
    metadata = check(read + "/s/" + secrets.token_urlsafe(12) + "/lp/node", hosts["origin"])
    assert (
        "lp.discovery" in metadata
        and "nbl.batch" not in metadata
        and "NONCES:" not in metadata
        and "/n/" not in metadata
    )
    assert "alpha" in check(read + "/read/note/17", hosts["origin"])
    print("F01 passed")
    link = dict(
        workspace="beta", node="beta-node", role="primary", epoch=3, entry="http://lp-jetty:8766" + export
    )
    configure = """
import sys,json
from pcp.storage import Storage
from pcp.config import Settings
db=Storage(Settings.from_env().db_path)
ws=db.get_workspace_by_slug("alpha")
db.set_workspace_config(ws.id,{"lp":ws.config["lp"]|{"contacts":json.load(sys.stdin)}})
"""
    remote("origin", configure, json.dumps([link]))
    for ref, expected in [("note.17", "alpha"), ("alpha:note.17", "alpha"), ("beta:note.17", "beta")]:
        result = check(local + "/lp/resolve/" + ref, hosts["origin"])
        assert f'"text":"{expected}"' in result and "REVISION: 1" in result and export not in result
    print("F02 passed")
    remote("origin", configure, json.dumps([link, link | {"node": "beta-other"}]))
    assert "AUTHORITY_CONFLICT" in check(local + "/lp/resolve/beta:note.17", hosts["origin"], 409)
    assert version(check(export, hosts["jetty"])) == 1 and version(check(read, hosts["origin"])) == 1
    print("F03 passed")


def main():
    if not __debug__ or not re.fullmatch(r"[a-z0-9-]+-probe", PROJECT):
        raise SystemExit("Use only in a fresh -probe project with assertions on")
    hosts = {}
    bases = {}
    for role in NODES:
        meta = json.loads(subprocess.check_output(["docker", "inspect", container(role)]))[0]
        hosts[role] = meta["NetworkSettings"]["Networks"][PROJECT + "_members"]["IPAddress"]
        assert next(m["Source"] for m in meta["Mounts"] if m["Destination"] == "/data") == str(
            (Path("data") / role).resolve()
        )
        if role != "inlet":
            bases[role] = urlsplit((Path("data") / role / "owner.url").read_text().strip()).path
    assert len(set(hosts.values())) == 3
    states = {"origin": 0, "jetty": 0}

    def get(role, suffix="", code=200):
        return check(bases[role] + suffix, hosts[role], code)

    def send(role, op):
        path = program(f"opt/expect/v{states[role]}/--/freight/{op}")
        answer = get(role, path)
        states[role] += 1
        assert version(answer) == states[role] and "BATCH_EXECUTED" in answer
        assert "ALREADY_APPLIED" in get(role, path)
        assert f"EXECUTED_STATE: v{states[role]}" in get(role, "/receipt/" + path.split("/")[2])
        return answer

    def reject(role, op, reason):
        response = get(role, program(f"opt/expect/v{states[role]}/--/freight/{op}"), 409)
        assert reason in response and version(response) == states[role]

    for role in states:
        assert version(get(role)) == 0
        assert "LP_DIRECTORY" in get(role)
        assert "EXPECT_REQUIRED" in get(
            role, program("freight/" + ("request/jetty/probe" if role == "origin" else "quote/probe")), 409
        )
    directory = get("origin", "/lp/directory")
    assert directory.count('SERVICE: {"name":"freight"') == 2
    assert '"max_crates":20' in directory and '"max_crates":40' in directory
    assert "budget_eur" not in directory and '"rates"' not in directory
    assert "UNRESOLVED" in get("origin", "/lp/resolve/missing", 404)
    assert "RESOLVED" in get("origin", "/lp/resolve/jetty")
    for record in contacts("origin"):
        cap = urlsplit(record["entry"]).path
        assert cap not in directory
        for op in ("brief", "inbox", "quote/probe"):
            assert "UNKNOWN_OP" in check(cap + program("freight/" + op), hosts[record["node"]], 422)
    print("Directory and scoped partner grants passed")
    reject("origin", "request/inlet/probe", "PROVIDER_UNSUITABLE")
    send("origin", "request/jetty/probe")
    observer = next(c for c in contacts("inlet") if c["node"] == "origin")
    assert "events | []" in check(urlsplit(observer["entry"]).path, hosts["origin"])
    received = get("jetty", program("freight/inbox"))
    assert '"order": "probe"' in received and "budget_eur" not in received
    send("jetty", "quote/probe")
    assert '"eur": 493' in get("origin", program("freight/inbox"))
    reject("origin", "accept/probe/breeze", "INSUFFICIENT_CAPACITY")
    reject("origin", "accept/probe/lark", "OUTSIDE_BRIEF")
    send("origin", "accept/probe/gull")
    result = send("jetty", "book/probe")
    ref = re.search(r'"booking": "(bk_[a-z0-9]+)"', result)[1]
    assert ref in get("origin", program("freight/inbox"))
    reject("origin", "ack/probe/wrong", "BOOKING_MISMATCH")
    send("origin", "ack/probe/" + ref)
    assert '"kind": "ack"' in get("jetty", program("freight/inbox"))
    assert '"gull": 2' in get("jetty", program("freight/brief"))
    reject("jetty", "book/probe", "INSUFFICIENT_CAPACITY")
    assert states == {"origin": 3, "jetty": 2}
    print("Five commits and exact retries, recipient privacy, time, capacity, reference and readbacks passed")
    f01_to_f03(hosts)
    # A missing destination has to disappear from discovery immediately.
    subprocess.run(["docker", "stop", container("inlet")], check=True, stdout=subprocess.DEVNULL)
    try:
        partial = get("origin", "/lp/directory")
        assert "PARTIAL" in partial and "WORKSPACE: inlet | CODE: UNRESOLVED" in partial
        assert "RESOLVED" in get("origin", "/lp/resolve/jetty")
        assert "UNRESOLVED" in get("origin", "/lp/resolve/inlet", 404)
    finally:
        subprocess.run(["docker", "start", container("inlet")], check=True, stdout=subprocess.DEVNULL)
    remote(
        "jetty",
        """
from pcp.storage import Storage
from pcp.config import Settings
db=Storage(Settings.from_env().db_path)
g=next(g for g in db.list_grants() if g.label=="orchard")
assert db.revoke_grant(str(g.id))
""",
    )
    assert "UNRESOLVED" in get("origin", "/lp/resolve/jetty", 404)
    reject("origin", "request/jetty/again", "UNRESOLVED")
    assert version(get("origin")) == 3 and version(get("jetty")) == 2
    print("Unavailable and revoked peers fail closed, other members stay usable.")


if __name__ == "__main__":
    main()
