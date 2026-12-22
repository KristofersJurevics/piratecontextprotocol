"""Owner UI integration, with no external server, network or browser dependency."""

from pathlib import Path
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from pcp.app import create_app
from pcp.cli import main
from pcp.cockpit import demo_app, make_cockpit
from pcp.config import Settings
from pcp.nbl.registry import ALL_BASIC_V05_MODULES
from pcp.storage import Storage


@pytest.fixture
def local(tmp_path: Path, clock):
    cfg = Settings(
        db_path=tmp_path / "test.db", public_base_origin="https://node.example", mount_prefix="/pcp/0.4"
    )
    store = Storage(cfg.db_path, clock=clock)
    with TestClient(make_cockpit(cfg, store)) as c:
        yield c, store, cfg


def test_cockpit_is_only_on_owner_listener(local):
    c, store, cfg = local
    with TestClient(create_app(cfg, storage=store)) as public:
        assert "QUICKSTART" in public.get("/").text
        assert public.get("/_cockpit/state").status_code == 404
        assert public.get("/_assets/cockpit.js").status_code == 404
        assert c.get("/pcp").content == public.get("/pcp").content
    page = c.get("/").text
    assert "Multi-Agent Workspace" in page and "Pirate Context Protocol" in page
    assert "Connect any AI agent to anything you control." in page and "All it takes is a link." in page
    assert 'id="demo-card"' in page and 'href="#anything"' in page
    for route in ("mcp", "share"):
        assert page.count(f'href="#{route}"') == 2  # Applications menu and server overview
    assert 'id="dev-toggle"' in page and 'href="#settings"' in page
    assert 'aria-controls="app-list">Applications' in page
    assert 'href="#demo-workspace"' in page and "Demo Workspace" in page
    for name in (
        "index.html",
        "cockpit.js",
        "server.js",
        "server.css",
        "icons.js",
        "playground.js",
        "links.js",
        "mcp.js",
        "share.js",
        "help.js",
        "cockpit.css",
        "PCP-Wordmark.svg",
        "Angel-light.webp",
        "Angel-dark.webp",
        "Inter_400Regular.woff",
    ):
        assert c.get("/_assets/" + name).status_code == 200
    assert c.get("/_cockpit/state").json()["workspaces"] == []
    assert (
        c.get(
            "/_cockpit/workspace", params={"name": "Test"}, headers={"Sec-Fetch-Site": "cross-site"}
        ).status_code
        == 403
    )
    assert store.list_workspaces() == []


def test_grant_lifecycle_and_playground(local):
    c, store, cfg = local
    wid = c.get("/_cockpit/workspace", params={"name": "Ocean Atlas"}).json()["id"]
    assert c.get("/_cockpit/workspace", params={"name": "Ocean Atlas"}).status_code == 409
    params = {"wid": wid, "label": "Ada", "profile": "rw", "history": True, "programs": True}
    g = c.get("/_cockpit/issue", params=params).json()
    base = f"{cfg.normalized_prefix_v05}/{g['cap']}"
    store.set_workspace_config(wid, {"expect_policy": "all"})
    program = "note/add/Ship/--/task/add/Check/ref=@1"
    plan = c.get("/_cockpit/plan", params={"wid": wid, "grant": g["id"], "program": program}).json()
    assert plan["guard"] == "note/add" and plan["steps"][1]["args"] == ["Check", "ref=@1"]
    assert store.get_workspace_version(wid) == 0
    assert c.get(base + "/n/" + "A" * 16 + "/b/opt/dry_run/--/" + program).status_code == 200
    assert store.get_workspace_version(wid) == 0
    assert c.get(base + "/n/" + "B" * 16 + "/b/opt/expect/v0/--/" + program).status_code == 200
    state = c.get("/_cockpit/state")
    assert g["cap"] not in state.text and "examples" not in state.json()
    assert state.json()["counts"]["tasks"] == state.json()["counts"]["notes"] == 1
    assert state.json()["events"]["items"][0]["agent"] == "Ada"
    assert c.get("/_cockpit/activity", params={"wid": wid, "op": "task/add"}).json()["items"]
    assert not c.get("/_cockpit/activity", params={"wid": wid, "op": "dd/claim"}).json()["items"]
    assert c.get("/_cockpit/revoke", params={"wid": wid + 1, "grant": g["id"]}).status_code == 404
    assert c.get("/_cockpit/revoke", params={"wid": wid, "grant": g["id"]}).status_code == 200
    assert c.get(base).status_code == 404
    assert c.get("/_cockpit/state").json()["grants"][0]["status"] == "Revoked"


def test_restricted_grants_and_ticket_expiry(local, clock):
    c, store, cfg = local
    ws = store.seed_nordlicht_v05_workspace()
    cap, _ = store.create_grant(ws.id, modules=ALL_BASIC_V05_MODULES, protocol_version="0.5")
    args = {"wid": ws.id, "label": "Lookout", "profile": "partial-notes", "ids": "1"}
    g = c.get("/_cockpit/issue", params=args).json()
    grant_path = cfg.normalized_prefix_v05 + "/" + g["cap"]
    assert c.get(grant_path + "/read/note/1").status_code == 200
    assert c.get(grant_path + "/read/note/2").status_code == 404
    assert (
        c.get("/_cockpit/plan", params={"wid": ws.id, "grant": g["id"], "program": "note/add/No"}).status_code
        == 422
    )
    assert (
        c.get(cfg.normalized_prefix_v05 + "/" + cap + "/n/" + "A" * 16 + "/b/note/stage_delete/1").status_code
        == 200
    )
    info = c.get("/_cockpit/state").json()
    assert info["tickets"][0]["target"] == 1
    assert cap not in str(info)
    clock.advance(60)
    assert c.get("/_cockpit/state").json()["tickets"] == []


def test_demo_is_real_and_isolated(tmp_path, monkeypatch):
    cfg = Settings(db_path=tmp_path / "synthetic.db", mount_prefix="/pcp/0.4")
    with TestClient(demo_app(cfg)) as c:
        state = c.get("/_cockpit/state").json()
        assert state["demo"] and state["workspace"]["name"] == "Nordlicht"
        assert len(state["examples"]) == len(state["grants"]) == 4
        assert len(state["events"]["items"]) == 5
        assert c.get("/_cockpit/activity?wid=1&grant=2").json()["items"][0]["agent"] == "Claude"
        assert c.get("/pcp/0.5/" + state["examples"]["1"]).status_code == 200
    live = tmp_path / "untouched.db"
    monkeypatch.setenv("PCP_DB_PATH", str(live))
    with patch("pcp.cockpit.uvicorn.run") as launch:
        assert main(["cockpit", "--demo", "--port", "9988"]) == 0
        assert launch.call_args.kwargs["host"] == "127.0.0.1"
        assert launch.call_args.kwargs["port"] == 9988
    assert not live.exists()


def test_applications_demo_does_not_change_owner_data(local):
    c, store, cfg = local
    workspace = store.create_workspace(slug="design", name="Design")
    assert c.get("/demo/").status_code == 200
    demo = c.get("/demo/_cockpit/state").json()
    assert demo["demo"] and demo["workspace"]["name"] == "Nordlicht"
    assert demo["origin"] is None and demo["prefix"] == "/demo/pcp/0.5"
    base = demo["prefix"] + "/" + demo["examples"]["1"]
    assert c.get(base).status_code == 200
    assert c.get(base + "/n/" + "D" * 16 + "/b/note/add/Example").status_code == 200
    after = c.get("/demo/_cockpit/state").json()
    assert after["counts"]["notes"] == demo["counts"]["notes"] + 1
    assert after["counts"]["receipts"] == demo["counts"]["receipts"] + 1
    assert c.get("/demo/_cockpit/links/catalog?wid=1").json()["records"]["notes"][0]["text"] == "Example"
    owner = c.get("/_cockpit/state").json()
    assert owner["workspace"]["name"] == "Design" and not owner["demo"]
    assert owner["counts"]["notes"] == owner["counts"]["receipts"] == 0
    assert owner["grants"] == [] and store.get_workspace_version(workspace.id) == 0
    with TestClient(create_app(cfg, storage=store)) as public:
        assert public.get("/demo/").status_code == 404
        assert public.get("/demo/_cockpit/state").status_code == 404
        assert public.get(base).status_code == 404
