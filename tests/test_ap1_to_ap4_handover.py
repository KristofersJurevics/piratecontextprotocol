"""Acceptance tests for AP 1–4: Operator/Reader UA views, /g/ handover redirects,
30s non-interactive replay cache, and structured request/token logging."""

from __future__ import annotations

import base64
import logging
import re
from pathlib import Path

import pytest
from conftest import ManualClock
from fastapi.testclient import TestClient

from pcp.app import create_app
from pcp.config import Settings
from pcp.handover import (
    READER_NOTICE,
    decode_handover_path,
    encode_handover_path,
    is_reader_user_agent,
    is_valid_handover_token,
)
from pcp.nbl.registry import ALL_BASIC_V05_MODULES, ALL_STANDARD_MODULES
from pcp.storage import Storage


def _make_ap_env(tmp_path: Path):
    clock = ManualClock(1_797_768_000.0)  # 2026-12-20T12:00:00Z
    db_path = tmp_path / "ap_test.db"
    settings = Settings(
        db_path=db_path,
        public_base_origin="https://node.example",
        mount_prefix="/pcp/0.4",
        mount_prefix_v05="/pcp/0.5",
        max_url_bytes=2000,
        max_next_actions=3,
        max_batch_ops=10,
        max_text_bytes=1024,
        confirm_ttl_seconds=60,
        busy_timeout_ms=250,
        preview_guard=True,
        handover_links=True,
        reader_replay_ttl_seconds=30.0,
        x_robots_tag="",
    )
    store = Storage(
        db_path,
        confirm_ttl_seconds=60,
        busy_timeout_ms=250,
        clock=clock,
    )
    ws = store.seed_nordlicht_v05_workspace(slug="nordlicht", initial_version=5)
    cap05, _ = store.create_grant(
        ws.id, label="ap-05-rw", modules=ALL_BASIC_V05_MODULES, protocol_version="0.5"
    )
    ext_cap05, _ = store.create_grant(
        ws.id,
        label="ap-05-ext",
        modules=ALL_BASIC_V05_MODULES + ("core.attribution", "core.history", "core.programs"),
        protocol_version="0.5",
    )
    cap04, _ = store.create_grant(
        ws.id, label="ap-04-rw", modules=ALL_STANDARD_MODULES, protocol_version="0.4"
    )
    app = create_app(settings=settings, storage=store)
    return {
        "clock": clock,
        "settings": settings,
        "store": store,
        "ws": ws,
        "app": app,
        "cap05": cap05,
        "cap04": cap04,
        "ext_cap05": ext_cap05,
        "b05": f"/pcp/0.5/{cap05}",
        "bext": f"/pcp/0.5/{ext_cap05}",
        "b04": f"/pcp/0.4/{cap04}",
    }


@pytest.mark.parametrize(
    ("ua", "expected_reader"),
    [
        ("Mozilla/5.0 (compatible; GoogleAgent-URLContext)", True),
        ("GoogleAgent-URLContext", True),
        ("Mozilla/5.0 Google-Lens/2.4", True),
        ("Google", True),
        ("Googlebot", True),
        ("Googlebot/2.1 (+http://www.google.com/bot.html)", True),
        ("Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/131.0", False),
        ("Google-Extended", False),
        ("MyGoogleClient/1.0", False),
        ("Claude-User", False),
        ("curl/8.5.0", False),
        ("", False),
        (None, False),
    ],
)
def test_ap1_ua_classification_rules(ua: str | None, expected_reader: bool):
    assert is_reader_user_agent(ua) is expected_reader


def test_ap1_reader_view_zero_http_and_opaque_op_tokens(tmp_path: Path, monkeypatch):
    """Acceptance criterion 1: Reader controls omit absolute URLs and use opaque op tokens."""
    env = _make_ap_env(tmp_path)
    # Force the observed nonce collision on every run.
    ids = iter(range(10000))
    monkeypatch.setattr(
        "pcp.render.generate_nonce_suggestions", lambda n: [f"htTp{next(ids):012d}" for _ in range(n)]
    )
    reader_uas = [
        "GoogleAgent-URLContext",
        "Mozilla/5.0 Google-Lens/1.0",
        "Google",
        "Googlebot/2.1",
    ]
    with TestClient(env["app"]) as client:
        # Exercise history and saved programs through a PCP 0.5 grant.
        import base64 as b64mod

        prog = b64mod.urlsafe_b64encode(b"note/read/1").decode().rstrip("=")
        pr = client.get(
            f"{env['bext']}/p/put/READPROG00000001/{prog}", headers={"User-Agent": "GoogleAgent-URLContext"}
        )
        assert pr.status_code == 200, pr.text[:200]
        short_page = pr.headers["location"]
        for ua in reader_uas:
            for path in (
                "/",
                env["b05"],
                f"{env['b05']}/help",
                f"{env['b05']}/list/notes",
                f"{env['b05']}/read/task/3",
                f"{env['b05']}/n/READERREV0000001/b/note/read/1/--/note/read/2",
                f"{env['bext']}/history",
                short_page,
                env["b04"],
                f"{env['b04']}/help",
            ):
                for accept in ("text/html", "text/markdown"):
                    r = client.get(path, headers={"User-Agent": ua, "Accept": accept})
                    assert r.status_code == 200, (ua, path, accept, r.status_code)
                    if path == env["b04"]:
                        assert "NONCES: htTp" in r.text
                    # Base64url nonces can contain the letters "http" by chance.
                    assert not re.search(r"https?://", r.text, re.I), (ua, path, accept)
                    assert "href=" not in r.text.lower()
                    assert "<a " not in r.text.lower()
                    assert "<link" not in r.text.lower()
                    assert "User-Agent" in r.headers["vary"]
                    assert "Accept" in r.headers["vary"]
                    assert r.headers["cache-control"] == "private, no-store"
                    assert READER_NOTICE in r.text

        # Verify Reader task.3 still exposes identical semantic content + opaque op= tokens for QUOTE, PREVIEW_3, COMPLETE
        r_task = client.get(f"{env['b05']}/read/task/3", headers={"User-Agent": "GoogleAgent-URLContext"})
        assert "STATE: v5" in r_task.text
        assert "COVERAGE: COMPLETE | SCOPE: task.3" in r_task.text
        assert "task.3 | OPEN | Review the quote" in r_task.text
        assert "COMPLETE · Complete task.3 · WRITE" in r_task.text
        op_tokens = re.findall(r"op=([A-Za-z0-9_-]+)", r_task.text)
        assert len(op_tokens) >= 6  # QUOTE, PREVIEW_3, COMPLETE, ENTRY, HELP, REFRESH
        decoded_paths = [decode_handover_path(tok) for tok in op_tokens]
        assert all(p is not None and p.startswith("/pcp/0.5/") for p in decoded_paths)
        assert any(p.endswith("/b/opt/expect/v5/--/task/done/3") for p in decoded_paths)


def test_ap2_operator_handover_links_and_302_redirect_endpoint(tmp_path: Path):
    """Acceptance criterion 2: Operator view renders fresh /g/<token>/<b64> handover URLs; /g/ returns 302 only to /pcp/*."""
    env = _make_ap_env(tmp_path)
    with TestClient(env["app"], follow_redirects=False) as client:
        # Operator HTML & Markdown include full links AND copy-for-handover /g/ URLs with distinct fresh tokens
        r1 = client.get(env["b05"], headers={"User-Agent": "Mozilla/5.0 Chrome/131"})
        r2 = client.get(env["b05"], headers={"User-Agent": "Mozilla/5.0 Chrome/131"})
        r_md = client.get(
            f"{env['b05']}/read/task/3",
            headers={"User-Agent": "Mozilla/5.0 Chrome/131", "Accept": "text/markdown"},
        )
        assert r1.status_code == 200 and r_md.status_code == 200
        assert "User-Agent" in r1.headers["vary"]
        assert "copy for handover:" in r1.text
        assert "copy for handover:" in r_md.text
        assert r1.text.count("<a ") == 16  # Handover links are copyable <code>, never extra clickable <a>!

        g_urls_1 = re.findall(r"https://node\.example(/g/([A-Za-z0-9_-]+)/([A-Za-z0-9_-]+))", r1.text)
        g_urls_2 = re.findall(r"https://node\.example(/g/([A-Za-z0-9_-]+)/([A-Za-z0-9_-]+))", r2.text)
        assert len(g_urls_1) == 16
        toks_1 = [t for _, t, _ in g_urls_1]
        toks_2 = [t for _, t, _ in g_urls_2]
        assert len(set(toks_1)) == 16
        assert all(is_valid_handover_token(t) for t in toks_1)
        assert set(toks_1).isdisjoint(set(toks_2))  # Fresh tokens on every render!

        # Follow one handover URL -> 302 Location: /pcp/0.5/... (never 301!), ignoring incoming query params
        sample_path, sample_tok, sample_b64 = g_urls_1[1]  # TASK_3
        redir = client.get(f"{sample_path}?utm=strip_me", headers={"User-Agent": "GoogleAgent-URLContext"})
        assert redir.status_code == 302
        loc = redir.headers["location"]
        assert loc.startswith(f"{env['b05']}/s/") and loc.endswith("/read/task/3")
        assert "?" not in loc
        assert redir.headers["cache-control"] == "private, no-store"

        # Padding tolerance: add '=' padding explicitly & encode with leading '/'
        padded_b64 = sample_b64 + ("=" * ((-len(sample_b64)) % 4))
        assert client.get(f"/g/{sample_tok}/{padded_b64}").status_code == 302
        with_slash_b64 = base64.urlsafe_b64encode(f"{env['b05']}/read/task/3".encode("ascii")).decode("ascii")
        r_slash = client.get(f"/g/AbCdEfGh1234/{with_slash_b64}")
        assert r_slash.status_code == 302 and r_slash.headers["location"] == f"{env['b05']}/read/task/3"

        # Following the 302 Location as Reader returns Reader view of task.3 without absolute URLs.
        r_dest = client.get(loc, headers={"User-Agent": "GoogleAgent-URLContext"})
        assert r_dest.status_code == 200
        assert "task.3 | OPEN | Review the quote" in r_dest.text
        assert not re.search(r"https?://", r_dest.text, re.I)

        # Foreign / malicious / malformed targets MUST return 404!
        bad_targets = [
            "https://evil.example/pcp/0.5/x",
            "//evil.example/pcp/0.5/x",
            "/etc/passwd",
            "/admin/panel",
            "/pcp/../etc/passwd",
            f"{env['b05']}?q=1",
            f"{env['b05']}#frag",
            f"{env['b05']}\r\nX-Injected: 1",
        ]
        for bad in bad_targets:
            b64 = base64.urlsafe_b64encode(bad.encode("ascii")).decode("ascii").rstrip("=")
            assert client.get(f"/g/ValidTok1234/{b64}").status_code == 404, f"Allowed bad target {bad!r}"

        # Token validation: 1-32 URL-safe chars (assistant-constructed short tokens OK);
        # >32 chars, malformed tokens & malformed base64 -> 404
        assert client.get(f"/g/short/{sample_b64}").status_code == 302
        assert client.get(f"/g/this_token_is_17c/{sample_b64}").status_code == 302
        assert client.get(f"/g/{'x' * 33}/{sample_b64}").status_code == 404
        assert client.get(f"/g/to.ken/{sample_b64}").status_code == 404
        assert client.get("/g/ValidTok1234/!!!notb64!!!").status_code == 404
        assert client.get(f"/g/ValidTok1234/{sample_b64}/extra").status_code == 404


def test_ap3_replay_cache_30s_byte_identical_and_single_state_change(tmp_path: Path):
    """Acceptance criterion 3: Reader double-GET on reads is byte-identical within 30s;
    batch re-execution follows the receipt replay contract (ALREADY_APPLIED) and
    mutates state only once."""
    env = _make_ap_env(tmp_path)
    with TestClient(env["app"]) as client:
        # 1. Batch write with opt/expect/v5 -> state advances v5 -> v6 ONCE
        write_path = f"{env['b05']}/n/REPLAYCACHE00001/b/opt/expect/v5/--/note/add/DoubleGetTest"
        r1 = client.get(write_path, headers={"User-Agent": "GoogleAgent-URLContext"})
        assert r1.status_code == 200
        assert "EXECUTED_STATE: v6 | CURRENT_STATE: v6" in r1.text

        # Advance 12 seconds (< 30s), repeat exact GET from same reader UA pattern:
        # committed-write responses are never response-cached — the receipt replay
        # contract (§6.2) governs the duplicate: ALREADY_APPLIED, no extra mutation.
        env["clock"].advance(12.0)
        r2 = client.get(
            write_path, headers={"User-Agent": "Mozilla/5.0 (compatible; GoogleAgent-URLContext)"}
        )
        assert r2.status_code == 200
        assert "ALREADY_APPLIED" in r2.text
        assert "CURRENT_STATE: v6" in r2.text
        assert env["store"].get_workspace_version(env["ws"].id) == 6
        _, snap = env["store"].read_entry_snapshot(env["cap05"], protocol_version="0.5")
        assert len(snap.notes) == 4  # Only ONE new note created (note.4)!

        # 2. Double-GET on a read view within 30s -> byte-identical (same UTC & same op= seeds!)
        e1 = client.get(env["b05"], headers={"User-Agent": "Googlebot/2.1"})
        env["clock"].advance(10.0)
        e2 = client.get(env["b05"], headers={"User-Agent": "Googlebot/2.1 (+http://www.google.com/bot.html)"})
        assert e1.content == e2.content

        # 3. After 30s TTL expires -> cache miss, fresh UTC & fresh seeds
        env["clock"].advance(25.0)  # total +35s since e1
        e3 = client.get(env["b05"], headers={"User-Agent": "Googlebot/2.1"})
        assert e3.status_code == 200
        assert e3.content != e1.content

        # 4. opt/expect on non-committed read/dry_run still enforces VERSION_CONFLICT if state changes!
        dry_path = f"{env['b05']}/n/REPLAYDRY0000001/b/opt/expect/v6/--/opt/dry_run/--/task/done/3"
        d1 = client.get(dry_path, headers={"User-Agent": "Google"})
        assert d1.status_code == 200 and "CODE: DRY_RUN" in d1.text
        d2 = client.get(dry_path, headers={"User-Agent": "Google"})
        assert d2.content == d1.content  # Hit while still v6

        # Advance workspace v6 -> v7 via operator write; same reader dry_run with opt/expect/v6 MUST now get 409!
        adv = client.get(
            f"{env['b05']}/n/OPERATORADV00001/b/note/add/BumpToV7",
            headers={"User-Agent": "Mozilla/5.0"},
        )
        assert adv.status_code == 200 and env["store"].get_workspace_version(env["ws"].id) == 7
        d3 = client.get(dry_path, headers={"User-Agent": "Google"})
        assert d3.status_code == 409 and "VERSION_CONFLICT" in d3.text


def test_ap4_structured_logging_tracks_both_views_and_g_tokens(tmp_path: Path, caplog):
    """Acceptance criterion 4: Logs record timestamp, UA, path, status, bytes, and minted/used /g/ tokens."""
    env = _make_ap_env(tmp_path)
    caplog.set_level(logging.INFO, logger="pcp.access")

    with TestClient(env["app"], follow_redirects=False) as client:
        # 1. Operator request -> mints /g/ tokens
        r_op = client.get(f"{env['b05']}/read/task/3", headers={"User-Agent": "OperatorBrowser/1.0"})
        assert r_op.status_code == 200
        m = re.search(r"https://node\.example(/g/([A-Za-z0-9_-]+)/([A-Za-z0-9_-]+))", r_op.text)
        assert m is not None
        g_path, minted_tok, _ = m.groups()

        # 2. Reader follows /g/ handover redirect -> logs used_g_token
        r_redir = client.get(g_path, headers={"User-Agent": "GoogleAgent-URLContext"})
        assert r_redir.status_code == 302
        target_loc = r_redir.headers["location"]

        # 3. Reader fetches destination twice (MISS then HIT)
        r_rd1 = client.get(target_loc, headers={"User-Agent": "GoogleAgent-URLContext"})
        r_rd2 = client.get(target_loc, headers={"User-Agent": "GoogleAgent-URLContext"})
        assert r_rd1.status_code == 200 and r_rd2.content == r_rd1.content

    records = [rec.getMessage() for rec in caplog.records if rec.name == "pcp.access"]
    assert len(records) == 4

    # Operator log: ts, view=operator, path, status=200, bytes, minted_g_tokens contains minted_tok, ua
    assert "view=operator" in records[0]
    assert "ts=2026-12-20T12:00:00Z" in records[0]
    assert f"bytes={len(r_op.content)}" in records[0]
    assert minted_tok not in records[0]  # actual token masked (§63.3)
    assert f"minted_g_tokens={minted_tok[:4]}\u2026" in records[0]
    assert "OperatorBrowser/1.0" in records[0]
    assert env["cap05"] not in records[0]  # Secret cap masked to prefix!
    assert env["cap05"][:8] not in records[0]  # not even a cap prefix in logs

    # Redirect log: view=redirect, status=302, used_g_token=minted_tok, ua=GoogleAgent-URLContext
    assert "view=redirect" in records[1]
    assert "status=302" in records[1]
    assert f"used_g_token={minted_tok[:4]}\u2026" in records[1]
    assert minted_tok not in records[1]
    assert "GoogleAgent-URLContext" in records[1]
    assert m.group(3) not in records[1]  # Full base64url payload containing cap is masked!

    # Reader MISS then HIT logs
    assert (
        "view=reader" in records[2]
        and "replay=MISS" in records[2]
        and f"bytes={len(r_rd1.content)}" in records[2]
    )
    assert (
        "view=reader" in records[3]
        and "replay=HIT" in records[3]
        and f"bytes={len(r_rd2.content)}" in records[3]
    )


def test_h37_grant_revocation_invalidates_reader_cache(tmp_path: Path):
    """H37: a revoked grant must not be served from the 30s response cache."""
    env = _make_ap_env(tmp_path)
    with TestClient(env["app"]) as client:
        url = f"{env['b05']}/read/task/3"
        r1 = client.get(url, headers={"User-Agent": "GoogleAgent-URLContext"})
        assert r1.status_code == 200
        env["store"].revoke_grant(env["cap05"][:8])  # revoke_grant matches on cap_prefix
        r2 = client.get(url, headers={"User-Agent": "GoogleAgent-URLContext"})
        assert r2.status_code == 404


def test_g_head_answers_302_with_location(tmp_path: Path):
    """RFC 9110: HEAD mirrors GET headers — the handover answers 302 with
    Location and no body (by design; not the 200-empty route rule)."""
    env = _make_ap_env(tmp_path)
    with TestClient(env["app"], follow_redirects=False) as client:
        b64 = encode_handover_path(f"{env['b05']}/read/task/3")
        r = client.head(f"/g/HeadTok12345/{b64}")
        assert r.status_code == 302
        assert r.headers["location"].endswith("/read/task/3")
        assert r.content == b""


def test_ap4_logs_mask_program_text(tmp_path: Path, caplog):
    """H39: batch program text (user content) never appears in access logs."""
    env = _make_ap_env(tmp_path)
    caplog.set_level(logging.INFO, logger="pcp.access")
    with TestClient(env["app"]) as client:
        client.get(
            f"{env['b05']}/n/LOGMASK000000001/b/note/add/Geheimtext%20Note",
            headers={"User-Agent": "GoogleAgent-URLContext"},
        )
    records = [rec.getMessage() for rec in caplog.records if rec.name == "pcp.access"]
    assert records
    assert all("Geheimtext" not in rec for rec in records)
    assert any("{program}" in rec for rec in records)


def test_h38_no_cache_while_staged_ticket_live(tmp_path: Path):
    """H38: while a STAGED ticket is live, pages are not response-cached
    (confirm/cancel actions expire silently with the ticket)."""
    env = _make_ap_env(tmp_path)
    with TestClient(env["app"]) as client:
        st = client.get(
            f"{env['b05']}/n/TICKETGUARD00001/b/opt/expect/v5/--/note/stage_delete/1",
            headers={"User-Agent": "Mozilla/5.0 Firefox/128.0"},
        )
        assert st.status_code == 200 and "DELETE_STAGED" in st.text
        rd = f"{env['b05']}/read/task/3"
        e1 = client.get(rd, headers={"User-Agent": "GoogleAgent-URLContext"})
        e2 = client.get(rd, headers={"User-Agent": "GoogleAgent-URLContext"})
        assert e1.status_code == 200 and e2.status_code == 200
        assert e2.content != e1.content  # no response cache while a STAGED ticket is live
        env["clock"].advance(65.0)  # ticket expires silently (no state change)
        f1 = client.get(rd, headers={"User-Agent": "GoogleAgent-URLContext"})
        f2 = client.get(rd, headers={"User-Agent": "GoogleAgent-URLContext"})
        assert f1.status_code == 200 and f2.status_code == 200
        assert f2.content == f1.content  # caching resumes after expiry


def test_h38_bound_nonce_invalidates_cached_dry_run(tmp_path: Path):
    """H38: once a receipt binds the nonce, a cached dry-run answer for that
    nonce must not be served again (re-fetch → 409 NONCE_REUSE)."""
    env = _make_ap_env(tmp_path)
    with TestClient(env["app"]) as client:
        dry = f"{env['b05']}/n/H38BOUND00000001/b/opt/dry_run/--/note/add/DryProbe"
        r1 = client.get(dry, headers={"User-Agent": "GoogleAgent-URLContext"})
        r2 = client.get(dry, headers={"User-Agent": "GoogleAgent-URLContext"})
        assert r1.status_code == 200 and "DRY_RUN" in r1.text and r2.content == r1.content
        wr = client.get(
            f"{env['b05']}/n/H38BOUND00000001/b/note/add/RealWrite",
            headers={"User-Agent": "GoogleAgent-URLContext"},
        )
        assert wr.status_code == 200 and "EXECUTED_STATE" in wr.text
        r3 = client.get(dry, headers={"User-Agent": "GoogleAgent-URLContext"})
        assert r3.status_code == 409 and "NONCE_REUSE" in r3.text


def test_h39_log_mask_shapes(tmp_path: Path):
    """H39: route-shape-only masking — no cap prefix, no /batch/ program text."""
    from pcp.handover import mask_path_for_log

    cap = "A" * 22
    p = mask_path_for_log(f"/pcp/0.5/{cap}/n/H39MASK000000001/batch/note/add/Geheimtext")
    assert "{cap}" in p and cap[:8] not in p
    assert "/batch/{program}" in p and "Geheimtext" not in p
    p2 = mask_path_for_log(f"/pcp/0.5/{cap}/s/ABCDEFGHIJKLMNOP/read/note/7")
    assert "{seed}" in p2 and "{id}" in p2


def test_coverage_partial_when_memory_truncated(tmp_path: Path):
    """ChatGPT finding: 11 visible memory keys were shown as 10 with COVERAGE: COMPLETE.
    Now: has_more_memory flag -> hint row + COVERAGE: PARTIAL."""
    env = _make_ap_env(tmp_path)
    with TestClient(env["app"]) as client:
        ops = "/--/".join(f"mem/set/cov{i:02d}/val" for i in range(1, 11))
        r1 = client.get(
            f"{env['b05']}/n/COVMEM0000000001/b/{ops}", headers={"User-Agent": "Mozilla/5.0 Firefox/128.0"}
        )
        assert r1.status_code == 200 and "BATCH_EXECUTED" in r1.text
        r2 = client.get(
            f"{env['b05']}/n/COVMEM0000000002/b/mem/set/cov11/val",
            headers={"User-Agent": "Mozilla/5.0 Firefox/128.0"},
        )
        assert r2.status_code == 200 and "BATCH_EXECUTED" in r2.text
        e = client.get(env["b05"], headers={"User-Agent": "Mozilla/5.0 Firefox/128.0"})
        assert e.status_code == 200
        assert "COVERAGE: PARTIAL" in e.text
        assert "MORE memory keys exist" in e.text
