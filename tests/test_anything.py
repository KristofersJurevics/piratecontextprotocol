"""PCP → Anything, from the operator form through the public PCP listener."""

import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread
from urllib.parse import parse_qs, quote, urlsplit

import pytest
from fastapi.testclient import TestClient

from pcp.app import create_app
from pcp.applications.anything import MAX_BYTES, Endpoint
from pcp.applications.loader import Applications
from pcp.cockpit import make_cockpit
from pcp.config import Settings
from pcp.storage import Storage

API = "/_cockpit/"
LOCAL = {"X-PCP-Cockpit": "1"}
MD = {"Accept": "text/markdown", "User-Agent": "GoogleAgent-URLContext"}


@pytest.fixture
def source(monkeypatch):
    calls = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            calls.append((self.path, self.headers))
            target = urlsplit(self.path)
            key = parse_qs(target.query).get("q", ["none"])[0]
            record = {"payload": [{"value": key, "internal": "private value"}], "sequence": len(calls)}
            if key == "changed":
                record["payload"][0]["value"] = {"unapproved": True}
            body = {"/invalid": b"{", "/huge": b" " * (MAX_BYTES + 1)}.get(
                target.path, json.dumps(record).encode()
            )
            self.send_response(302 if target.path == "/moved" else 200)
            self.send_header("Location", "/other")
            self.send_header("Content-Type", "text/html" if target.path == "/html" else "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as upstream:
        thread = Thread(target=upstream.serve_forever, kwargs={"poll_interval": 0.03}, daemon=True)
        thread.start()
        origin = f"http://127.0.0.1:{upstream.server_port}"
        monkeypatch.setenv("PCP_ANYTHING_ORIGINS", origin)
        try:
            yield origin, calls
        finally:
            upstream.shutdown()
            thread.join(timeout=3)


def config(origin):
    return Endpoint(
        id="local_feed",
        name="Feed",
        summary="Look up a value",
        url=origin + "/data?q={query}",
        inputs={"query": "first"},
        fields={"answer": ["payload", 0, "value"], "sequence": ["sequence"]},
    )


def test_connect_to_entry_and_batch(tmp_path, source):
    origin, calls = source
    cfg = Settings(db_path=tmp_path / "pcp.db", mount_prefix="/pcp/0.4")
    db = Storage(cfg.db_path)
    ws = db.create_workspace(slug="live", name="Live")
    endpoint = config(origin)
    url = API + "apps/anything"
    with TestClient(make_cockpit(cfg, db)) as owner:
        data = {"action": "inspect", "draft": endpoint.model_dump_json()}
        assert owner.get(url).status_code == 405
        assert owner.post(url, data=data).status_code == 403
        assert not calls
        inspect = owner.post(url, headers=LOCAL, data=data)
        assert inspect.status_code == 200
        assert inspect.json()["fields"][0]["path"] == ["payload", 0, "value"]
        data["action"] = "install"
        assert owner.post(url, headers=LOCAL, data=data).status_code == 200
        assert owner.post(url, headers=LOCAL, data=data).status_code == 422
        assert len(calls) == 1 and not db.list_grants(ws.id)
        assert not (db.applications.root / endpoint.id / "handlers.py").exists()
        catalog = owner.get(API + "state").json()["applications"][-1]
        assert catalog["operations"][0]["effect"] == "READ" and origin not in str(catalog)
        req = {
            "wid": ws.id,
            "application": endpoint.id,
            "draft": json.dumps({"label": "Visitor", "inputs": {}, "fields": ["answer"]}),
        }
        assert "first" in owner.get(API + "links/preview", params=req).text
        cap = owner.get(API + "links/compile", params=req).json()["cap"]
    # Reopen the installation in a separate listener without using an owner session.
    with TestClient(create_app(cfg)) as agent:
        b = "/pcp/0.5/" + cap
        assert agent.post(url, headers=LOCAL, data=data).status_code == 405
        assert agent.get(url).status_code == 404
        before = len(calls)
        assert agent.get(b, headers={"Sec-Purpose": "prefetch"}).status_code == 204
        assert agent.head(b).status_code == 200
        assert "local_feed/read/{query}" in agent.get(b + "/help", headers=MD).text
        assert len(calls) == before
        for _ in range(2):
            body = agent.get(b, headers=MD | {"Authorization": "Bearer local-test"}).text
            assert 'answer | "first"' in body
            assert not any(s in body for s in ("private value", "internal", "sequence", origin, "core.write"))
        assert len(calls) == before + 2 and "Authorization" not in calls[-1][1]
        value = "São Paulo & q=other/one"
        result = agent.get(b + "/n/SOURCEREAD000001/b/local_feed/read/" + quote(value, safe=""), headers=MD)
        assert result.status_code == 200 and value in result.text
        assert calls[-1][0] == "/data?q=" + quote(value, safe="")
        assert db.get_workspace_version(ws.id) == 0
        count = len(calls)
        assert "DRY_RUN" in agent.get(b + "/n/SOURCEREAD000002/b/opt/dry_run/--/local_feed/read/x").text
        assert len(calls) == count
        failed = agent.get(b + "/n/SOURCEREAD000003/b/local_feed/read/changed")
        assert "SOURCE_UNAVAILABLE" in failed.text and "unapproved" not in failed.text
        db.applications.change(endpoint.id, "disable")
        assert agent.get(b).status_code == 404
        db.applications.change(endpoint.id, "enable")
        assert agent.get(b).status_code == 200
        db.applications.change(endpoint.id, "remove")
        assert agent.get(b).status_code == 404
        Applications(cfg.db_path).install_endpoint(endpoint)
        assert agent.get(b).status_code == 404


@pytest.mark.parametrize("path", ["/moved", "/html", "/invalid", "/huge"])
def test_failed_sources_are_rejected(source, path):
    origin, calls = source
    endpoint = config(origin)
    endpoint.url = origin + path + "?q={query}"
    with pytest.raises(ValueError):
        endpoint.inspect()
    assert len(calls) == 1


def test_private_origins_and_url_binding(source, monkeypatch):
    origin, calls = source
    endpoint = config(origin)
    endpoint.url = origin + "/entries/{query}"
    assert endpoint.target({"query": "Café"}) == origin + "/entries/Caf%C3%A9"
    for value in ("..", "/another", "a%2fb"):
        with pytest.raises(ValueError):
            endpoint.target({"query": value})
    monkeypatch.delenv("PCP_ANYTHING_ORIGINS")
    for url in (
        origin + "/?q={query}",
        "https://127.0.0.1/data?q={query}",
        "file:///tmp/{query}",
        "https://{query}.example.org/",
        "https://user:pass@example.org/{query}",
        "https://example.org/#{query}",
    ):
        endpoint.url = url
        with pytest.raises(ValueError):
            endpoint.inspect()
    assert not calls
