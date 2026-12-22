"""Public root, read and batch routes, and tolerance of platform tracking parameters."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from pcp.app import create_app
from pcp.config import Settings
from pcp.nbl.registry import ALL_BASIC_V05_MODULES
from pcp.storage import Storage


def _client(tmp_path) -> TestClient:
    settings = Settings(
        db_path=tmp_path / "quickstart_test.db",
        public_base_origin="https://node.example",
        mount_prefix="/pcp/0.4",
        mount_prefix_v05="/pcp/0.5",
        x_robots_tag="",
    )
    store = Storage(settings.db_path)
    app = create_app(settings=settings, storage=store)
    return TestClient(app)


def _env_with_grant(tmp_path):
    settings = Settings(
        db_path=tmp_path / "query_test.db",
        public_base_origin="https://node.example",
        mount_prefix="/pcp/0.4",
        mount_prefix_v05="/pcp/0.5",
        x_robots_tag="",
    )
    store = Storage(settings.db_path, confirm_ttl_seconds=60, busy_timeout_ms=250)
    ws = store.seed_nordlicht_v05_workspace(slug="nordlicht", initial_version=5)
    cap, _ = store.create_grant(ws.id, label="q-05-rw", modules=ALL_BASIC_V05_MODULES, protocol_version="0.5")
    app = create_app(settings=settings, storage=store)
    return TestClient(app), f"/pcp/0.5/{cap}"


def test_root_operator_quickstart_has_routes_and_warning(tmp_path) -> None:
    c = _client(tmp_path)
    r = c.get("/pcp", headers={"User-Agent": "Mozilla/5.0 Firefox/128.0"})
    assert r.status_code == 200
    assert "QUICKSTART" in r.text
    assert "batches must not use /s/" in r.text
    assert "/n/{nonce}/b/{program}" in r.text
    assert "opt/expect/{state}" in r.text
    assert "the batch route alone does not determine whether an operation changes state" in r.text
    assert "https://node.example/pcp/0.5" in r.text
    assert "<pre>" in r.text


def test_root_reader_view_has_no_http_and_uses_origin_placeholder(tmp_path) -> None:
    c = _client(tmp_path)
    r = c.get("/pcp", headers={"User-Agent": "GoogleAgent-URLContext"})
    assert r.status_code == 200
    assert "QUICKSTART" in r.text
    assert "http" not in r.text.lower()
    assert "{origin}/pcp/0.5" in r.text


def test_root_markdown_variant(tmp_path) -> None:
    c = _client(tmp_path)
    r = c.get("/pcp", headers={"Accept": "text/markdown"})
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/markdown")
    assert "# Pirate Context Protocol" in r.text
    assert "QUICKSTART" in r.text


def test_root_versions_paths_also_serve_quickstart(tmp_path) -> None:
    c = _client(tmp_path)
    for path in ("/pcp", "/pcp/0.5", "/pcp/0.4"):
        r = c.get(path)
        assert r.status_code == 200 and "QUICKSTART" in r.text, path


def test_reader_view_preserves_user_data_urls(tmp_path) -> None:
    """AP 1 scope (ChatGPT review): the zero-http invariant applies to generated
    navigation only — user data (H14: URLs inside notes) passes through unchanged."""
    c, base = _env_with_grant(tmp_path)
    r_write = c.get(f"{base}/n/USERDATA00000001/b/note/add/Docs%3A%20https%3A%2F%2Fexample.com%2Fdoc")
    assert r_write.status_code == 200 and "NOTE_CREATED" in r_write.text
    r_reader = c.get(f"{base}/list/notes", headers={"User-Agent": "GoogleAgent-URLContext"})
    assert r_reader.status_code == 200
    assert "example.com/doc" in r_reader.text


def test_query_params_ignored_for_reads(tmp_path) -> None:
    c, base = _env_with_grant(tmp_path)
    r_plain = c.get(base)
    r_q = c.get(f"{base}?source=chatgpt&utm_source=x")
    assert r_plain.status_code == 200
    assert r_q.status_code == 200
    assert "SCOPE" in r_q.text or "copy for handover" in r_q.text


def test_query_params_ignored_for_writes(tmp_path) -> None:
    """A platform-appended ?source=chatgpt must not break a WRITE execution."""
    c, base = _env_with_grant(tmp_path)
    r_plain = c.get(f"{base}/n/QUERYNONCE000001/b/note/add/Plain")
    assert r_plain.status_code == 200 and "NOTE_CREATED" in r_plain.text
    r_q = c.get(f"{base}/n/QUERYNONCE000002/b/note/add/WithQuery?source=chatgpt&utm_medium=chat")
    assert r_q.status_code == 200 and "NOTE_CREATED" in r_q.text


def test_preview_guard_blocks_writes_for_link_preview_bots(tmp_path) -> None:
    """Link-preview bots get 204 and must not consume the nonce or mutate state (P0)."""
    c, base = _env_with_grant(tmp_path)
    url = f"{base}/n/PREVIEWNONCE0001/b/note/add/PreviewProbe"
    for ua in ("Mozilla/5.0 (compatible; msteams/2.0)", "Pinterest/0.2", "vkShare; +https://vk.com"):
        r_prev = c.get(url, headers={"User-Agent": ua})
        assert r_prev.status_code == 204, ua
    # nonce unconsumed: same URL now executes under a normal agent UA
    r_exec = c.get(url, headers={"User-Agent": "Mozilla/5.0 Firefox/128.0"})
    assert r_exec.status_code == 200 and "NOTE_CREATED" in r_exec.text
    assert "STATE: v6" in r_exec.text
    # replay of the same write with the same nonce -> idempotent ALREADY_APPLIED, still v6
    r_replay = c.get(url, headers={"User-Agent": "Mozilla/5.0 Firefox/128.0"})
    assert r_replay.status_code == 200 and "ALREADY_APPLIED" in r_replay.text


def test_help_contains_machine_readable_protocol_header(tmp_path) -> None:
    from pcp.nbl.registry import ALL_BASIC_V05_MODULES, ALL_STANDARD_MODULES

    settings = Settings(
        db_path=tmp_path / "help_test.db",
        public_base_origin="https://node.example",
        mount_prefix="/pcp/0.4",
        mount_prefix_v05="/pcp/0.5",
        x_robots_tag="",
    )
    store = Storage(settings.db_path, confirm_ttl_seconds=60, busy_timeout_ms=250)
    ws = store.seed_nordlicht_v05_workspace(slug="nordlicht", initial_version=5)
    cap05, _ = store.create_grant(ws.id, label="h-05", modules=ALL_BASIC_V05_MODULES, protocol_version="0.5")
    cap04, _ = store.create_grant(ws.id, label="h-04", modules=ALL_STANDARD_MODULES, protocol_version="0.4")
    app = create_app(settings=settings, storage=store)
    c = TestClient(app)

    # v0.5 help: nonce/replay/transport semantics as explicit rows
    r5 = c.get(f"/pcp/0.5/{cap05}/help", headers={"User-Agent": "Mozilla/5.0 Firefox/128.0"})
    assert r5.status_code == 200
    assert "Nonces never expire by time" in r5.text
    assert "WRITE_EFFECT: STATE_CHANGE" in r5.text
    assert "confirm_ttl=60 applies to tickets only" in r5.text
    assert "The batch route alone does not determine whether an operation changes state" in r5.text

    # v0.4 help: machine-readable Protocol Header block
    r4 = c.get(f"/pcp/0.4/{cap04}/help", headers={"User-Agent": "Mozilla/5.0 Firefox/128.0"})
    assert r4.status_code == 200
    assert "Protocol Header" in r4.text
    assert "BATCH_ROUTE" in r4.text
    assert "ALREADY_APPLIED" in r4.text
    assert "409 NONCE_REUSE" in r4.text
    assert "confirm_ttl=60 applies to tickets only" in r4.text


def test_m03_first_page_budget_both_views(tmp_path: Path) -> None:
    """M03 (ChatGPT finding): all three NEXT actions fully within the first
    1,000 visible characters — in BOTH the operator and the reader view,
    including the registry/history entry page extensions."""
    import re

    c, base = _env_with_grant(tmp_path)
    for ua in ("Mozilla/5.0 Firefox/128.0", "GoogleAgent-URLContext"):
        r = c.get(base, headers={"User-Agent": ua})
        assert r.status_code == 200, ua
        html = r.text
        sec = re.search(r"<section><h2>NEXT</h2><ul>(.*?)</ul></section>", html, re.S)
        assert sec, ua
        vis = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", html))
        addrs = re.findall(r'href="([^"]+)"', sec.group(1)) or re.findall(
            r"op=([A-Za-z0-9_-]+)", sec.group(1)
        )
        assert len(addrs) >= 3, (ua, addrs)
        third_end = vis.find(addrs[2]) + len(addrs[2])
        assert 0 < third_end <= 1000, (ua, third_end)


def test_handover_copies_live_in_dedicated_block(tmp_path) -> None:
    """M03 budget (ChatGPT finding): handover copies must not inflate the compact
    NEXT action area — they follow the MORE menu."""
    c, base = _env_with_grant(tmp_path)
    r = c.get(f"{base}/read/task/3", headers={"User-Agent": "Mozilla/5.0 Firefox/128.0"})
    assert r.status_code == 200
    assert "<section><h2>NEXT</h2>" in r.text
    next_section = r.text.split("<section><h2>NEXT</h2>", 1)[1].split("</ul></section>", 1)[0]
    assert "copy for handover" not in next_section
    assert r.text.count("<h2>Handover</h2>") == 1
    assert "executes on open (WRITE)" in r.text
