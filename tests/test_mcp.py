"""MCP discovery, consent, single reads, and isolated PCP projection."""

import json
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread

import pytest
from fastapi.testclient import TestClient

from pcp.app import create_app
from pcp.applications.mcp import SAMPLE, discover
from pcp.applications.mcp_http import LEGACY, MODERN, MCPError
from pcp.cockpit import make_cockpit
from pcp.config import Settings
from pcp.storage import Storage

API = "/_cockpit/"
ROUTE = API + "apps/mcp"
HEADERS = {"X-PCP-Cockpit": "1"}
READ = {"Accept": "text/markdown"}
AUTH = "test-key"
TOOL = {
    "name": "get_stock",
    "description": "Look up stock",
    "annotations": {"readOnlyHint": True},
    "inputSchema": {
        "type": "object",
        "properties": {
            "warehouse": {"type": "string", "enum": ["Oslo", "Hamburg"]},
            "limit": {"type": "integer", "minimum": 1},
            "reserved": {"type": "boolean"},
        },
        "required": ["warehouse"],
    },
    "outputSchema": {"type": "object", "properties": {"qty": {"type": "integer"}}, "required": ["qty"]},
}


@pytest.fixture
def upstream(monkeypatch):
    state = {"wire": [], "version": MODERN}

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            message = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            method = message["method"]
            state["wire"].append((method, message["params"], self.headers))
            issue = state.get("issue")

            def reply(code, value=None):
                b = json.dumps(value).encode() if value is not None else b""
                if code == 200 and state.get("sse"):
                    b = b": heartbeat\r\n\r\ndata: " + b + b"\r\n\r\n"
                self.send_response(code)
                if method == "initialize":
                    self.send_header("Mcp-Session-Id", "session-1")
                self.send_header(
                    "Content-Type",
                    "text/event-stream" if state.get("sse") and code == 200 else "application/json",
                )
                self.send_header("Content-Length", str(len(b)))
                self.end_headers()
                self.wfile.write(b)

            if method == "server/discover":
                if issue == "auth":
                    return reply(401)
                if issue == "redirect":
                    return reply(302)
                if issue == "unsupported":
                    return reply(400, dict(jsonrpc="2.0", error=dict(code=-32022, message="unknown version")))
                if state["version"] == LEGACY:
                    return reply(400)
                result = {"supportedVersions": [MODERN], "capabilities": {"tools": {}}}
            elif method == "initialize":
                result = dict(protocolVersion=LEGACY, capabilities={"tools": {}})
            elif method == "notifications/initialized":
                return reply(202)
            elif method == "tools/list":
                if "cursor" not in message["params"]:
                    result = dict(
                        tools=[
                            dict(
                                name="change",
                                inputSchema={"type": "object"},
                                annotations={"readOnlyHint": False},
                            )
                        ],
                        nextCursor="opaque",
                    )
                else:
                    tool = state.get("tool", TOOL).copy()
                    if issue == "changed":
                        tool["inputSchema"] = {"type": "object", "properties": {}}
                    if issue == "unsupported_input":
                        tool["inputSchema"] = {
                            "type": "object",
                            "properties": {"x": {"$ref": "https://invalid.example"}},
                        }
                    result = dict(tools=[tool])
                    if issue == "loop":
                        result["nextCursor"] = "opaque"
            elif method == "tools/call":
                if "output" in state:
                    result = {"content": [{"type": "text", "text": json.dumps(state["output"])}]}
                elif issue == "error":
                    result = {"isError": True, "content": [{"type": "text", "text": "private diagnostic"}]}
                else:
                    result = dict(
                        structuredContent={
                            "qty": 17 if issue != "shape" else "unexpected",
                            "internal": "private value",
                        }
                    )
            else:
                return reply(404)
            return reply(200, dict(jsonrpc="2.0", id=message["id"], result=result))

        def log_message(self, *args):
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.03}, daemon=True)
        thread.start()
        origin = f"http://127.0.0.1:{server.server_port}"
        monkeypatch.setenv("PCP_MCP_ORIGINS", origin)
        try:
            yield {"url": origin + "/mcp", "token": AUTH}, state
        finally:
            server.shutdown()
            thread.join(3)


@pytest.fixture
def owner(tmp_path):
    cfg = Settings(db_path=tmp_path / "test.db", mount_prefix="/pcp/0.4")
    db = Storage(cfg.db_path)
    ws = db.create_workspace(slug="test", name="Test")
    with TestClient(make_cockpit(cfg, db)) as ui:
        yield ui, db, ws, cfg


def post(ui, action, **draft):
    return ui.post(ROUTE, headers=HEADERS, data=dict(action=action, draft=json.dumps(draft)))


def reviewed(ui, source):
    response = post(ui, "discover", **source)
    assert response.status_code == 200 and AUTH not in response.text
    result = response.json()
    assert result["tools"][0]["blocked"] and result["tools"][1]["parameters"]
    return dict(
        **source,
        review=result["review"],
        name="get_stock",
        arguments={"warehouse": "Oslo", "limit": 4, "reserved": False},
        confirmed=True,
    )


@pytest.mark.parametrize("version,sse", [(MODERN, False), (MODERN, True), (LEGACY, True)])
def test_end_to_end_mcp(owner, upstream, version, sse):
    ui, db, ws, cfg = owner
    source, state = upstream
    state.update(version=version, sse=sse)
    run = reviewed(ui, source)
    assert all(m != "tools/call" for m, _, _ in state["wire"])
    result = post(ui, "capture", **run)
    assert result.status_code == 200 and result.json()["fields"][0]["value"] == 17
    assert post(ui, "capture", **run).status_code == 422
    assert [m for m, _, _ in state["wire"]].count("tools/call") == 1
    assert not db.list_grants(ws.id)
    for method, params, headers in state["wire"]:
        assert headers["Authorization"] == "Bearer " + AUTH
        if version == MODERN or method == "server/discover":
            assert headers["Mcp-Method"] == method
            assert (
                headers["Mcp-Protocol-Version"]
                == params["_meta"]["io.modelcontextprotocol/protocolVersion"]
                == MODERN
            )
            if method == "tools/call":
                assert headers["Mcp-Name"] == "get_stock"
        elif method != "initialize":
            assert headers["Mcp-Session-Id"] == "session-1" and headers["MCP-Protocol-Version"] == LEGACY
        if method == "tools/call":
            assert params["arguments"] == run["arguments"]
    before = len(state["wire"])
    mapping = dict(id="stock", name="Stock", capture=result.json()["capture"], fields={"bags": 0})
    assert post(ui, "install", **mapping).status_code == 200
    assert post(ui, "install", **dict(mapping, id="other")).status_code == 422
    path = db.applications.root / "stock"
    contents = "".join(p.read_text() for p in path.iterdir())
    assert all(
        k not in contents for k in ("internal", "private value", "get_stock", AUTH, source["url"], "Oslo")
    )
    req = {
        "wid": ws.id,
        "application": "stock",
        "draft": json.dumps({"label": "Agent", "inputs": {}, "fields": ["bags"]}),
    }
    assert "bags" in ui.get(API + "links/preview", params=req).text
    cap = ui.get(API + "links/compile", params=req).json()["cap"]
    with TestClient(create_app(cfg)) as agent:
        entry = "/pcp/0.5/" + cap
        assert agent.get(ROUTE).status_code == 404
        assert agent.get(entry + "/help", headers=READ).text.count("stock/read") >= 1
        for path in (entry, entry + "/n/READSTOCK0000001/b/stock/read"):
            page = agent.get(path, headers=READ)
            assert page.status_code == 200 and "bags | 17" in page.text and "Snapshot" in page.text
            assert all(k not in page.text for k in ("private value", "get_stock", "core.write", AUTH))
        db.applications.change("stock", "remove")
        assert agent.get(entry).status_code == 404
    assert len(state["wire"]) == before


@pytest.mark.parametrize("issue", ["loop", "unsupported", "auth", "redirect"])
def test_failed_discovery_never_calls(owner, upstream, issue):
    ui, *_ = owner
    source, state = upstream
    state["issue"] = issue
    assert post(ui, "discover", **source).status_code == 422
    assert all(m in ("server/discover", "tools/list") for m, _, _ in state["wire"])


@pytest.mark.parametrize("issue", ["changed", "shape", "error"])
def test_failed_call_never_retries_or_installs(owner, upstream, issue):
    ui, db, ws, _ = owner
    source, state = upstream
    run = reviewed(ui, source)
    state["issue"] = issue
    response = post(ui, "capture", **run)
    assert response.status_code == 422 and "private diagnostic" not in response.text
    assert post(ui, "capture", **run).status_code == 422
    assert sum(m == "tools/call" for m, _, _ in state["wire"]) == (issue != "changed")
    assert len(db.applications.catalog()) == 1 and not db.list_grants(ws.id)


def test_discovery_permissions_and_review(owner, upstream):
    ui, _, _, _ = owner
    source, state = upstream
    assert ui.get(ROUTE).status_code == 405
    assert ui.post(ROUTE).status_code == 403
    assert ui.post("/demo" + ROUTE, headers=HEADERS).status_code == 404
    assert not state["wire"]
    run = reviewed(ui, source)
    for changes in (
        dict(confirmed=False),
        dict(name="change"),
        dict(token="changed"),
        dict(url=source["url"] + "2"),
    ):
        assert post(ui, "capture", **(run | changes)).status_code == 422
    assert (
        post(ui, "capture", **(run | {"arguments": {"warehouse": "Oslo", "limit": False}})).status_code == 422
    )
    assert all(m != "tools/call" for m, _, _ in state["wire"])
    state["issue"] = "unsupported_input"
    assert post(ui, "discover", **source).json()["tools"][1]["blocked"]


def test_concurrent_replay(owner, upstream):
    ui, *_ = owner
    source, state = upstream
    run = reviewed(ui, source)
    with ThreadPoolExecutor() as pool:
        assert sorted(pool.map(lambda _: post(ui, "capture", **run).status_code, range(4))) == [
            200,
            422,
            422,
            422,
        ]
    assert sum(m == "tools/call" for m, _, _ in state["wire"]) == 1


def test_origin_and_sample(upstream, monkeypatch):
    source, state = upstream
    monkeypatch.delenv("PCP_MCP_ORIGINS")
    for url in (
        source["url"],
        "https://127.0.0.1/mcp",
        "file:///tmp/test",
        "https://user@localhost/mcp",
        "https://example.org/#",
        "https://a\\b/",
    ):
        with pytest.raises(MCPError):
            discover(url, "")
    catalog, revisions = discover(SAMPLE, "")
    assert len(catalog["tools"]) == 3 and list(revisions) == ["get_stock"]
    assert not state["wire"]


def issue_tool():
    return {
        "name": "lookup",
        "annotations": {"readOnlyHint": True},
        "inputSchema": {
            "type": "object",
            "properties": {
                "issue": {"anyOf": [{"type": "integer", "minimum": 1}, {"type": "string", "minLength": 1}]},
                "status": {"type": "array", "items": {"type": "string", "enum": ["todo", "review"]}},
            },
            "required": ["issue"],
        },
    }


def test_choices_and_repeated_reads(owner, upstream):
    ui, *_ = owner
    source, state = upstream
    state.update(tool=issue_tool(), output=[])
    result = post(ui, "discover", **source).json()
    issue, status = result["tools"][1]["parameters"]
    assert [v["type"] for v in issue["variants"]] == ["string", "integer"]
    assert status["choices"] == ["todo", "review"]
    first = {"issue": "BL-42", "status": ["todo", "review"]}
    draft = dict(**source, name="lookup", arguments=first, review=result["review"], confirmed=True)
    empty = post(ui, "capture", **draft).json()
    assert empty["fields"] == [] and empty["capture"] is None
    assert post(ui, "capture", **draft).status_code == 422
    state["output"] = [{"key": "BL-42"}]
    draft.update(review=empty["review"], arguments={"issue": 42})
    assert post(ui, "capture", **draft).json()["fields"] == [{"path": [0, "key"], "value": "BL-42"}]
    assert [params["arguments"] for m, params, _ in state["wire"] if m == "tools/call"] == [
        first,
        {"issue": 42},
    ]


@pytest.mark.parametrize(
    "arguments",
    [
        {"issue": 0},
        {"issue": True},
        {"issue": ""},
        {"issue": {"name": "test"}},
        {"issue": 1, "status": ["unknown"]},
        {"issue": 1, "status": "todo"},
        {"issue": 1, "status": [["todo"]]},
        {"issue": 1, "status": [True]},
    ],
)
def test_filter_values_are_checked_before_the_call(owner, upstream, arguments):
    ui, *_ = owner
    source, state = upstream
    state.update(tool=issue_tool(), output=[])
    review = post(ui, "discover", **source).json()["review"]
    assert (
        post(
            ui, "capture", **source, name="lookup", arguments=arguments, review=review, confirmed=True
        ).status_code
        == 422
    )
    assert not any(m == "tools/call" for m, _, _ in state["wire"])


def test_unsupported_schema_inside_choice_stays_blocked(owner, upstream):
    ui, *_ = owner
    source, state = upstream
    tool = issue_tool()
    tool["inputSchema"]["properties"]["issue"]["anyOf"][1] = {"$ref": "https://invalid.example"}
    state["tool"] = tool
    assert post(ui, "discover", **source).json()["tools"][1]["blocked"]


def test_bulk_snapshot_across_pages_uses_only_selected_fields(owner, upstream):
    ui, db, ws, cfg = owner
    source, state = upstream
    state.update(tool=issue_tool(), output={"items": [{"n": i} for i in range(160)], "private": "omit"})
    review = post(ui, "discover", **source).json()["review"]
    reply = post(
        ui, "capture", **source, name="lookup", arguments={"issue": 42}, review=review, confirmed=True
    ).json()
    assert len(reply["fields"]) == 161 and not reply["truncated"]
    mapping = {f"field_{i}": i for i in range(160)}
    assert (
        post(ui, "install", id="report", name="Report", capture=reply["capture"], fields=mapping).status_code
        == 200
    )
    assert "private" not in db.applications.get("report").manifest.fields
    req = dict(
        wid=ws.id,
        application="report",
        draft=json.dumps(dict(label="Agent", inputs={}, fields=list(mapping))),
    )
    cap = ui.get(API + "links/compile", params=req).json()["cap"]
    with TestClient(create_app(cfg)) as agent:
        page = agent.get("/pcp/0.5/" + cap, headers=READ)
        assert page.status_code == 200 and "field_159 | 159" in page.text and "omit" not in page.text
    assert sum(m == "tools/call" for m, _, _ in state["wire"]) == 1


def test_oversized_snapshot_can_be_narrowed_without_a_new_call(owner, upstream):
    ui, *_ = owner
    source, state = upstream
    state.update(tool=issue_tool(), output={"small": 1, "large": "b" * 32768, "many": list(range(2100))})
    review = post(ui, "discover", **source).json()["review"]
    reply = post(
        ui, "capture", **source, name="lookup", arguments={"issue": 42}, review=review, confirmed=True
    ).json()
    assert reply["truncated"] and len(reply["fields"]) == 2048
    cfg = dict(id="small", name="Small", capture=reply["capture"])
    assert post(ui, "install", **cfg, fields={"large": 1}).status_code == 422
    assert post(ui, "install", **cfg, fields={"small": 0}).status_code == 200
    assert sum(m == "tools/call" for m, _, _ in state["wire"]) == 1
