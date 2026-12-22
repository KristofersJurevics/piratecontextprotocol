"""Enroll the members of a fresh operator-controlled directory, then start the trial."""

import json
import os
import subprocess
from pathlib import Path


def main():
    os.umask(0o077)
    os.chdir(Path(__file__).resolve().parent)
    stack = ["docker", "compose", "-f", "compose.yaml"]
    if os.getenv("TRIAL_EDGE") == "1":
        stack += ["-f", "edge.yaml"]
    roles = subprocess.check_output([*stack, "config", "--services"], text=True).split()
    if any((Path("data") / role / "pcp.db").exists() for role in roles):
        raise SystemExit("Enrollment expects fresh volumes")

    def command(role, action, data):
        r = subprocess.run(
            [*stack, "run", "--rm", "--no-deps", "-T", role, "python", "/lab/node.py", action],
            text=True,
            input=json.dumps(data),
            stdout=subprocess.PIPE,
            check=True,
        )
        return json.loads(r.stdout)

    members = {}
    for role in roles:
        folder = Path("data") / role
        folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        os.chown(folder, 1000, 1000)
        members[role] = command(role, "init", json.loads(Path("profiles", role + ".json").read_text()))
    # Collect short-lived, recipient-scoped export grants without printing them or
    # sharing a database. Service descriptions only come from live /lp/node reads.
    issued = {role: command(role, "issue", list(members.values())) for role in roles}
    for role, local in members.items():
        contacts = [
            {**m, "entry": issued[other][local["workspace"]]} for other, m in members.items() if other != role
        ]
        print(command(role, "enroll", contacts))
    subprocess.run([*stack, "up", "-d", "--wait", "--wait-timeout", "90"], check=True)


if __name__ == "__main__":
    main()
