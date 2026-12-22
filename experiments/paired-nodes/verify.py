"""Destructive test fixture for a disposable -probe stack only. Run on its Docker host."""

from __future__ import annotations

import argparse
import http.client
import json
import re
import secrets
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import quote, urlsplit

ROLES = ("buyer", "dispatch")


def call(address, path, status=200):
    client = http.client.HTTPConnection(address, 8765, timeout=8)
    try:
        client.request("GET", path, headers={"Accept": "text/markdown", "User-Agent": "PCP-Node-Probe"})
        response = client.getresponse()
        text = response.read().decode()
        if response.status != status:
            raise RuntimeError(f"Expected HTTP {status}, received HTTP {response.status}")
        return text
    finally:
        client.close()


def program(op):
    return f"/n/{secrets.token_urlsafe(12)}/b/{op}"


def version(text):
    return int(re.search(r"^STATE: v(\d+)", text, re.M)[1])


def main(project):
    if not re.fullmatch(r"[a-z0-9-]+-probe", project) or not __debug__:
        raise SystemExit("Run only against a fresh disposable -probe pair, with assertions enabled.")
    bases = {}
    hosts = {}
    for role in ROLES:
        info = json.loads(subprocess.check_output(["docker", "inspect", f"{project}-{role}-1"]))[0]
        hosts[role] = info["NetworkSettings"]["Networks"][project + "_pair"]["IPAddress"]
        mount = next(m for m in info["Mounts"] if m["Destination"] == "/data")
        assert Path(mount["Source"]).resolve() == Path("data", role).resolve()
        bases[role] = urlsplit(Path("data", role, "owner.url").read_text().strip()).path
    assert len(set(hosts.values())) == 2

    def request(role, tail="", status=200):
        return call(hosts[role], bases[role] + tail, status)

    def inbox(role):
        return request(role, program("exchange/inbox"))

    for role, peer in (ROLES, ROLES[::-1]):
        entry = request(role)
        assert version(entry) == 0 and "BRIEF" in entry and "INBOX" in entry
        own = request(role, program("exchange/brief"))
        assert ("private_budget_eur" in own) == (role == "buyer")
        assert ("tariffs" in own) == (role == "dispatch")
        assert "EXPECT_REQUIRED" in request(role, program("exchange/send/unguarded"), 409)
        imported = Path("data", role, "peer.cap").read_text().strip()
        export = f"/pcp/{peer}/0.5/{imported}"
        shared = call(hosts[peer], export)
        assert "exchange/outbox" in shared and "INBOX" not in shared and "BRIEF" not in shared
        assert "private_budget_eur" not in shared and "tariffs" not in shared
        for op in ("exchange/inbox", "exchange/brief", "exchange/send/oops"):
            assert "UNKNOWN_OP" in call(hosts[peer], export + program(op), 422)
        assert imported not in inbox(role)
        wrong = bases[role].replace("/" + role + "/", "/" + peer + "/")
        call(hosts[peer], wrong, 404)
    print("Roles, read grants, independent authorities and version guards verified.")
    states = dict.fromkeys(ROLES, 0)
    for i, role in enumerate(("buyer", "dispatch", "buyer", "dispatch", "buyer"), 1):
        peer = ROLES[1 - ROLES.index(role)]
        label = "ChatGPT" if role == "buyer" else "Claude"
        message = f"M{i} café / 船 ```"
        send = program(f"opt/expect/v{states[role]}/--/exchange/send/{quote(message, safe='')}")
        result = request(role, send)
        states[role] += 1
        assert version(result) == states[role] and "BATCH_EXECUTED" in result
        assert "ALREADY_APPLIED" in request(role, send)
        receipt = request(role, "/receipt/" + send.split("/")[2])
        assert f"GRANT_LABEL: {label}" in receipt
        assert version(request(peer)) == states[peer] and message not in request(peer)
        with ThreadPoolExecutor(max_workers=2) as pool:
            reads = dict(zip(ROLES, pool.map(inbox, ROLES)))
        assert all('status | "OK"' in t for t in reads.values())
        assert message in reads[peer] and f'peer_state | "{states[role]}"' in reads[peer]
        assert "private_budget_eur" not in reads[peer] and "tariffs" not in reads[peer]
        assert version(reads[peer]) == states[peer]
    assert states == {"buyer": 3, "dispatch": 2}
    assert "VERSION_CONFLICT" in request("buyer", program("opt/expect/v2/--/exchange/send/stale"), 409)
    print("Five sends, five replay checks, receipts, simultaneous inbox reads and stale writes verified.")
    subprocess.run(
        ["docker", "exec", f"{project}-dispatch-1", "pcp", "grant", "revoke", "2"],
        check=True,
        stdout=subprocess.DEVNULL,
    )
    assert 'status | "PEER_UNAVAILABLE"' in inbox("buyer")
    assert 'status | "OK"' in inbox("dispatch")
    assert all(version(request(node)) == n for node, n in states.items())
    print("Revocation is directional. Both local states are intact.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project")
    main(parser.parse_args().project)
