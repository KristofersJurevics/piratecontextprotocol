"""CLI tests for workspace and capability grant lifecycle."""

from __future__ import annotations

from pathlib import Path

from pcp.cli import main as cli_main


def test_cli_workspace_and_grant_lifecycle(tmp_path: Path, capsys, monkeypatch):
    db_path = tmp_path / "cli_pcp.db"
    monkeypatch.setenv("PCP_DB_PATH", str(db_path))
    monkeypatch.setenv("PCP_PUBLIC_ORIGIN", "https://node.example")
    monkeypatch.setenv("PCP_MOUNT_PREFIX", "/pcp/0.4")

    assert cli_main(["workspace", "seed", "--slug", "demo"]) == 0
    assert "slug=demo" in capsys.readouterr().out

    assert cli_main(["workspace", "list"]) == 0
    assert "Nordlicht" in capsys.readouterr().out

    assert cli_main(["grant", "create", "--workspace", "demo", "--label", "demo-rw", "--profile", "rw"]) == 0
    out_create = capsys.readouterr().out
    assert "Entry URL:     https://node.example/pcp/0.4/" in out_create
    assert "nbl.batch" in out_create

    assert (
        cli_main(
            [
                "grant",
                "create",
                "--workspace",
                "demo",
                "--label",
                "demo-ro",
                "--profile",
                "read",
                "--ttl",
                "3600",
            ]
        )
        == 0
    )
    out_ro = capsys.readouterr().out
    assert "Modules:       core.read" in out_ro

    assert cli_main(["grant", "list"]) == 0
    out_list = capsys.readouterr().out
    assert "demo-rw" in out_list and "demo-ro" in out_list

    assert cli_main(["grant", "rotate", "1"]) == 0
    assert "New Entry URL: https://node.example/pcp/0.4/" in capsys.readouterr().out

    assert cli_main(["grant", "revoke", "2"]) == 0
    assert "Revoked grant #2" in capsys.readouterr().out
