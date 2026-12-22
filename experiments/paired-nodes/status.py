"""Summarize node-local receipts and first peer snapshots without URLs, nonces or message text."""

import argparse
import json
import re
import sqlite3
import subprocess
from contextlib import closing
from pathlib import Path


def report(role, project):
    db = (Path("data") / role / "pcp.db").resolve()
    with closing(sqlite3.connect(db.as_uri() + "?mode=ro", uri=True)) as conn:
        conn.row_factory = sqlite3.Row
        conn.execute("BEGIN")
        ws = conn.execute("SELECT id,version FROM workspaces WHERE slug=?", (role,)).fetchone()
        receipts = conn.execute(
            """SELECT executed_state AS version, at_utc AS at, grant_label AS author, code
               FROM receipts WHERE workspace_id=? ORDER BY history_id""",
            (ws["id"],),
        ).fetchall()
        row = conn.execute(
            "SELECT value FROM application_state WHERE workspace_id=? AND key='outbox'", (ws["id"],)
        ).fetchone()
        seq = json.loads(row[0])["sequence"] if row else 0
    logs = subprocess.run(
        ["docker", "logs", "--timestamps", f"{project}-{role}-1"],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        check=True,
    ).stdout
    first_seen = {}
    pattern = rf"^(\S+) .*PAIR_PULL local={role} peer=(buyer|dispatch) version=(\d+) sequence=(\d+)$"
    for stamp, peer, state, sequence in re.findall(pattern, logs, flags=re.MULTILINE):
        first_seen.setdefault(f"{peer} v{state}", {"at": stamp, "sequence": int(sequence)})
    return {
        "node": role,
        "state": ws["version"],
        "outbox_sequence": seq,
        "receipts": [dict(r) for r in receipts],
        "first_peer_snapshot": first_seen,
        "unavailable": logs.count("status=unavailable"),
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project", nargs="?", default=Path.cwd().name)
    args = parser.parse_args()
    print(json.dumps([report(r, args.project) for r in ("buyer", "dispatch")], indent=2))
