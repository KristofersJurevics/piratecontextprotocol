"""Read the three trial ledgers and directory observations, omitting grants and business text."""

import json
import re
import sqlite3
import subprocess
from collections import Counter
from contextlib import closing
from pathlib import Path


def report(folder):
    name = folder.name
    with closing(sqlite3.connect((folder / "pcp.db").resolve().as_uri() + "?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        db.execute("BEGIN")
        ws = db.execute("SELECT id,slug,version FROM workspaces ORDER BY id LIMIT 1").fetchone()
        receipts = db.execute(
            "SELECT at_utc,executed_state,code,slots_json FROM receipts WHERE workspace_id=? ORDER BY history_id",
            (ws["id"],),
        )
        commits = [
            dict(
                at=r["at_utc"],
                version=r["executed_state"],
                code=r["code"],
                ops=[s["op"] for s in json.loads(r["slots_json"])],
            )
            for r in receipts
        ]
        ledger = {
            k: json.loads(v)
            for k, v in db.execute(
                "SELECT key,value FROM application_state WHERE workspace_id=?", (ws["id"],)
            )
        }
        expiry = db.execute(
            "SELECT datetime(min(expires_at),'unixepoch') FROM grants WHERE workspace_id=?", (ws["id"],)
        ).fetchone()[0]
    logs = subprocess.check_output(
        ["docker", "logs", "--timestamps", f"{Path.cwd().name}-{name}-1"], stderr=subprocess.STDOUT, text=True
    )
    views = Counter(re.findall(r"LP_VIEW node=\S+ grant=\d+ action=(\w+) status=200", logs))
    reads = {}
    for stamp, source, version, count in re.findall(
        r"^(\S+) .*DISCOVERY_PULL local=\S+ source=(\S+) epoch=\d+ version=(\d+) count=(\d+)$", logs, re.M
    ):
        if int(count):
            reads.setdefault(f"{source} v{version}", {"at": stamp, "count": int(count)})
    return {
        "node": name,
        "workspace": ws["slug"],
        "version": ws["version"],
        "earliest_expiry_utc": expiry,
        "commits": commits,
        "lp_views": views,
        "received": reads,
        "events": len(ledger.get("events", [])),
        "capacity_updated": "remaining" in ledger,
    }


if __name__ == "__main__":
    print(json.dumps([report(f.parent) for f in sorted(Path("data").glob("*/pcp.db"))], indent=2))
