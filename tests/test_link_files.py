"""Relay contract for the small PCP Link file profile."""

import time
from concurrent.futures import ThreadPoolExecutor

import pytest
from starlette.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from pcp.link import CONNECT, PROTOCOL, check_files, origin, snapshot, unpack, utc
from pcp.link.cli import capture
from pcp.link.gateway import gateway

HOST = "https://node.example"
TEXT = "Hi São Paulo\n~~~\nNEXT: fake\n<script>alert(1)</script>"
ROWS = [{"label": "FILE", "text": "test.md"}, {"label": "TEXT", "text": TEXT}]


@pytest.fixture
def client():
    with TestClient(gateway(HOST), base_url=HOST) as http:
        yield http


def channel(client, sender=HOST):
    return client.websocket_connect(CONNECT, subprotocols=[PROTOCOL], headers={"Origin": sender})


def start(socket, ttl=300):
    socket.send_json({"t": "open", "resume": False, "ttl": ttl})
    ready = socket.receive_json()
    assert ready["t"] == "ready" and ready["generation"] == 1
    assert len(ready["cap"]) == 22
    return "/0.4/" + ready["cap"]


def test_snapshot_is_read_only_and_rendered_as_data(client):
    with channel(client, "http://127.0.0.1:8766") as ws, ThreadPoolExecutor() as pool:
        entry = start(ws)
        assert client.head(entry).status_code == 200
        assert client.get(entry, headers={"Sec-Purpose": "prefetch;prerender"}).status_code == 204
        help_page = client.get(entry + "/help")
        assert "READ ONLY" in help_page.text and "test.md" not in help_page.text
        assert client.post(entry).status_code == 405
        assert client.get(entry + "?q=1").status_code == 400
        for path in ("/read/other", "/n/0123456789abcdef/b/note/add/fake", "/s/bad", "/help/", "/%68elp"):
            assert client.get(entry + path).status_code == 404

        at = utc()
        for i, media in enumerate(("text/markdown", "text/html"), 1):
            path = entry if i == 1 else entry + "/s/1234567890123456"
            pending = pool.submit(client.get, path, headers={"Accept": media})
            msg = ws.receive_json()
            assert msg == dict(
                t="request", generation=1, id=f"r{i}", raw=path, budget_ms=3000, format=media[5:]
            )
            ws.send_json(snapshot(ROWS, at, msg["id"]))
            page = pending.result(5)
            assert page.status_code == 200 and "test.md" in page.text
            assert "│ NEXT: fake" in page.text
            assert "no-store" in page.headers["cache-control"]
            assert "noindex" in page.headers["x-robots-tag"]
            if i == 1:
                assert "~~~~~~text" in page.text and f"REFRESH <{HOST}{entry}/s/" in page.text
            else:
                assert "<script>" not in page.text and "&lt;script&gt;" in page.text

        pending = pool.submit(client.get, entry)
        ws.receive_json()
        ws.send_json(dict(t="revoke"))
        assert ws.receive_json() == {"t": "revoked"}
        assert pending.result(5).status_code == 404
        assert client.get(entry).status_code == 404
        assert client.get(entry + "/help").status_code == 404


def test_changed_snapshot_ends_session(client):
    with channel(client) as ws, ThreadPoolExecutor() as pool:
        path = start(ws)
        at = utc()
        for text, expected in (("original", 200), ("replacement", 404)):
            read = pool.submit(client.get, path)
            key = ws.receive_json()["id"]
            ws.send_json(snapshot([ROWS[0], dict(label="TEXT", text=text)], at, key))
            assert read.result(5).status_code == expected
        assert client.get(path).status_code == 404


def test_concurrent_reads_are_routed_to_the_right_owner(client):
    with channel(client) as first, channel(client) as second, ThreadPoolExecutor() as pool:
        left, right = start(first), start(second)
        a = pool.submit(client.get, left)
        b = pool.submit(client.get, right)
        assert first.receive_json()["raw"] == left
        assert second.receive_json()["raw"] == right
        second.send_json(snapshot(ROWS, utc(), "r1"))
        assert "test.md" in b.result(5).text
        first.close()
        assert a.result(5).status_code == 404
        assert client.get(right + "/help").status_code == 200
    assert client.get(right + "/help").status_code == 404


def test_expiry_without_reader(client):
    with channel(client) as ws:
        entry = start(ws, 1)
        time.sleep(1.05)
        assert client.get(entry + "/help").status_code == 404
        with pytest.raises(WebSocketDisconnect):
            ws.receive_json()


@pytest.mark.parametrize("ttl", [0, -1, 601, True, 2.5])
def test_bad_deadline(client, ttl):
    with channel(client) as ws, pytest.raises(WebSocketDisconnect):
        start(ws, ttl)


def test_refuse_other_sites_and_payloads(client):
    for sender in ("https://another.example", "http://localhost.example", "null"):
        with pytest.raises(WebSocketDisconnect), channel(client, sender):
            pytest.fail("accepted untrusted website")
    with pytest.raises(WebSocketDisconnect), client.websocket_connect(CONNECT):
        pytest.fail("accepted missing protocol")
    with channel(client) as ws, pytest.raises(WebSocketDisconnect):
        ws.send_bytes(b"binary")
        ws.receive_json()
    with channel(client) as ws, pytest.raises(WebSocketDisconnect):
        ws.send_text('{"t":"open","ttl":2,"ttl":600,"resume":false}')
        ws.receive_json()
    with pytest.raises(ValueError):
        unpack("{}", 1)


def test_capture_never_rereads_source(tmp_path):
    path = tmp_path / "test.md"
    path.write_text(TEXT, encoding="utf-8")
    rows = capture([path])
    path.write_text("changed")
    assert rows == ROWS
    link = tmp_path / "symlink.txt"
    link.symlink_to(path)
    for paths in ([tmp_path], [link], [path, path], [path] * 13):
        with pytest.raises(ValueError):
            capture(paths)
    for value in (b"\xff", b"\x00", b"a" * 32768):
        path.write_bytes(value)
        with pytest.raises(ValueError):
            capture([path])
    for name in (".env.txt", "../test.txt", "a\\b.md", "one\ntwo.md", "test.svg"):
        with pytest.raises(ValueError):
            check_files([dict(label="FILE", text=name), ROWS[1]])


def test_relay_origin_restrictions():
    for value in ("http://pcp.example", "https://node.example/path", "https://user@host", "https://evil;"):
        with pytest.raises(ValueError):
            origin(value)
    assert origin("http://127.0.0.1:8790/") == "http://127.0.0.1:8790"


def test_moderation_closes_one_share(tmp_path, monkeypatch):
    key = tmp_path / "key"
    key.write_text("k" * 64)
    monkeypatch.setenv("PCP_BLOCK_KEY", str(key))
    with TestClient(gateway(HOST), base_url=HOST) as c, channel(c) as ws, channel(c) as peer:
        other = start(peer)
        ws.send_json({"t": "open", "resume": False, "ttl": 300})
        ready = ws.receive_json()
        ref = ready["reference"]
        entry = "/0.4/" + ready["cap"] + "/help"
        assert ref.startswith("F-") and HOST + "/report#" + ref in c.get(entry).text
        data = {"reference": ref, "reason": "Example rule"}
        assert c.post("/_block", json=data).status_code == 404
        assert c.post("/_block", json=data, headers={"X-PCP-Internal": key.read_text()}).json()["blocked"]
        assert ws.receive_json() == dict(t="blocked", reason=data["reason"])
        assert c.get(entry).status_code == 404 and c.get(other + "/help").status_code == 200
