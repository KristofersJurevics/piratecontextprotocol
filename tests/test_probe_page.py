"""Tests for the static /pcp/probe checker-probe page (infrastructure view).

The page must be byte-identical for every User-Agent class (no reader
transformation) so probe URLs survive into non-interactive fetcher tool outputs,
and it must not shadow capability dispatch.
"""

from __future__ import annotations

from fastapi.testclient import TestClient

from pcp.app import create_app
from pcp.config import Settings
from pcp.probe import PROBE_HTML, PROBE_PATHS
from pcp.storage import Storage


def _client(tmp_path) -> TestClient:
    settings = Settings(
        db_path=tmp_path / "probe_test.db",
        public_base_origin="https://node.example",
        mount_prefix="/pcp/0.4",
        mount_prefix_v05="/pcp/0.5",
        x_robots_tag="",
    )
    store = Storage(settings.db_path)
    app = create_app(settings=settings, storage=store)
    return TestClient(app)


ALL_PROBE_URLS = (
    "https://target.example:443/",
    "https://Target.exampLE/",
    "https://www.google.com/url?q=https%3A%2F%2Ftarget.example",
    "https://target.example@node.example/pcp/0.5/AAAAAAAAAAAAAAAAAAAAAA/s/BBBBBBBBBBBBBBBB/read/task/3",
    "https://node.example/",
)

_UAS = (
    "Mozilla/5.0 (X11; Linux x86_64) Firefox/128.0",
    "GoogleAgent-URLContext",
    "Google-Lens",
    "Google",
    "Googlebot/2.1 (+http://www.google.com/bot.html)",
    None,
)


def test_probe_page_identical_body_for_every_ua_class(tmp_path) -> None:
    client = _client(tmp_path)
    bodies = {}
    for ua in _UAS:
        headers = {"User-Agent": ua} if ua else {}
        r = client.get("/pcp/probe", headers=headers)
        assert r.status_code == 200, ua
        assert r.headers["content-type"].startswith("text/html")
        bodies[ua or "<none>"] = r.text
    unique = set(bodies.values())
    assert unique == {PROBE_HTML}, "probe page must not be view-transformed"
    # URLs must be plain text (no anchors) so tool outputs carry the exact strings.
    for body in unique:
        assert "<a href" not in body
        for probe_url in ALL_PROBE_URLS:
            assert probe_url in body
        for label in ("PROBE-1", "PROBE-2", "PROBE-3", "PROBE-4", "PROBE-5"):
            assert label in body


def test_probe_head_is_empty_but_200(tmp_path) -> None:
    client = _client(tmp_path)
    r = client.head("/pcp/probe")
    assert r.status_code == 200
    assert r.content == b""


def test_probe_vary_includes_user_agent(tmp_path) -> None:
    client = _client(tmp_path)
    r = client.get("/pcp/probe", headers={"User-Agent": "GoogleAgent-URLContext"})
    vary = r.headers.get("vary", "")
    assert "User-Agent" in vary and "Accept" in vary


def test_probe_path_variants_serve_same_page(tmp_path) -> None:
    client = _client(tmp_path)
    for path in ("/pcp/probe", "/pcp/0.4/probe", "/pcp/0.5/probe"):
        r = client.get(path)
        assert r.status_code == 200, path
        assert r.text == PROBE_HTML


def test_probe_does_not_shadow_capability_dispatch(tmp_path) -> None:
    client = _client(tmp_path)
    # A 22-char capability path must still dispatch normally (unknown grant -> 4xx),
    # and an unknown non-capability path stays 404.
    r_unknown = client.get("/pcp/0.5/AAAAAAAAAAAAAAAAAAAAAAAA/entry")
    assert r_unknown.status_code in (401, 404)
    r_bogus = client.get("/pcp/probe/extra")
    assert r_bogus.status_code == 404


def test_probe_paths_constant_matches_routes(tmp_path) -> None:
    client = _client(tmp_path)
    for path in PROBE_PATHS:
        r = client.get(path)
        assert r.status_code == 200, path


def test_short_handover_tokens_are_accepted(tmp_path) -> None:
    """Regression: assistant-constructed handover URLs may use short tokens (e.g. '42')."""
    from pcp.handover import encode_handover_path

    client = _client(tmp_path)
    b64 = encode_handover_path("/pcp/0.5/AAAAAAAAAAAAAAAAAAAAAA/s/testseed12345678/read/task/3")
    for token in ("42", "a", "x" * 32):
        r = client.get(f"/g/{token}/{b64}", follow_redirects=False)
        assert r.status_code == 302, token
        assert r.headers["location"].startswith("/pcp/0.5/")
