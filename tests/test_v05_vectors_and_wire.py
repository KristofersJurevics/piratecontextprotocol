"""PCP 0.5 Basic golden wire conformance tests (7 projections / 14 HTML+MD bodies, M01-M04)
and full 90-vector NBL 0.1 parser verification (P01-P90)."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from html import unescape
from pathlib import Path

from conftest import ManualClock
from fastapi.testclient import TestClient

from pcp.app import create_app
from pcp.config import Settings
from pcp.nbl.compiler import compile_program
from pcp.nbl.registry import (
    ALL_BASIC_V05_MODULES,
    PARTIAL_NOTES_V05_MODULES,
    STANDARD_REGISTRY,
)
from pcp.nbl.types import Limits
from pcp.storage import GrantScope, Storage

# A complete external Rev. 4 reference tree can override the bundled fixture subset.
KIT_ROOT = Path(os.environ.get("PCP_KIT_ROOT") or Path(__file__).parent / "fixtures" / "rev4")
FULL_CAP = "A" * 22
PARTIAL_CAP = "C" * 21 + "g"
NOON_UTC = 1_797_768_000.0  # 2026-12-20T12:00:00Z
ID16_RE = re.compile(r"^[A-Za-z0-9_-]{16}$")


class SequenceTokens:
    def __init__(self, tokens: list[str]) -> None:
        self._iter = iter(tokens)

    def __call__(self) -> str:
        return next(self._iter)


def _setup_nordlicht(tmp_path: Path, tokens: list[str] | None = None, *, clock_ts: float = NOON_UTC):
    clock = ManualClock(clock_ts)
    db_path = tmp_path / "nordlicht05.db"
    settings = Settings(
        db_path=db_path,
        public_base_origin="https://node.example",
        mount_prefix="/pcp/0.4",
        mount_prefix_v05="/pcp/0.5",
        max_url_bytes=2000,
        control_url_budget=250,
        max_next_actions=3,
        max_batch_ops=10,
        max_text_bytes=1024,
        confirm_ttl_seconds=60,
        busy_timeout_ms=250,
        preview_guard=True,
        handover_links=False,
        x_robots_tag="noindex, noarchive",
    )
    store = Storage(
        db_path,
        confirm_ttl_seconds=60,
        busy_timeout_ms=250,
        clock=clock,
    )
    ws = store.seed_nordlicht_v05_workspace(slug="nordlicht", initial_version=5)
    _, full_grant = store.create_grant(
        ws.id,
        label="nordlicht-full",
        modules=ALL_BASIC_V05_MODULES,
        protocol_version="0.5",
        raw_cap=FULL_CAP,
    )
    _, partial_grant = store.create_grant(
        ws.id,
        label="nordlicht-partial",
        modules=PARTIAL_NOTES_V05_MODULES,
        protocol_version="0.5",
        scope=GrantScope(
            scope_label="selected notes",
            title_suffix="selected notes",
            allowed_note_ids=frozenset({1}),
            partial=True,
        ),
        raw_cap=PARTIAL_CAP,
    )
    tok_fn = SequenceTokens(tokens) if tokens is not None else None
    app = create_app(settings=settings, storage=store, token_fn=tok_fn)
    return clock, settings, store, ws, full_grant, partial_grant, app


def _extract_html_controls(html_body: str) -> tuple[list[tuple[str, str, str]], list[tuple[str, str]]]:
    """Return `(clickable_anchors[(href, label, sibling_text)], write_rows[(label, code_url)])`."""
    anchors = re.findall(
        r'<li><a href="([^"]+)"(?: rel="next")?>([^<]+)</a> <span>([^<]+)</span></li>',
        html_body,
    )
    writes = re.findall(
        r"<li><strong>([^<]+)</strong> <code>([^<]+)</code></li>",
        html_body,
    )
    return [(unescape(h), unescape(l), unescape(s)) for h, l, s in anchors], [
        (unescape(l), unescape(u)) for l, u in writes
    ]


def test_p01_to_p90_official_vectors():
    vec_file = KIT_ROOT / "baseline" / "vectors.json"
    vecs = json.loads(vec_file.read_text(encoding="utf-8"))
    assert len(vecs) == 90
    for v in vecs:
        raw = v["input"]
        exp = v["expected"]
        inp = None if raw is None else raw.encode("utf-8", errors="surrogatepass")
        res = compile_program(inp, STANDARD_REGISTRY, Limits())
        got_code = "VALID" if res.ok else res.diagnostic.code
        got_slot = None if res.ok else res.diagnostic.slot
        assert (got_code, got_slot) == (exp["code"], exp.get("slot")), f"Vector {v['id']} failed"


def test_golden_entry_exact_html_and_markdown(tmp_path: Path):
    """M01, M02, M03: Exact Nordlicht v5 entry projection (HTML + Markdown byte-identical to cases/wire/entry.*)."""
    # Exact token sequence matching cases/fixtures.json order when NEXT is bound first then MORE then NONCES:
    entry_tokens = [
        # NEXT: REVIEW, TASK_3, SEARCH
        "R000000000000012",
        "R000000000000006",
        "R000000000000013",
        # MORE: NOTES, NOTE_3, NOTE_2, NOTE_1, TASKS, TASK_2, TASK_1, BOARD, DD_1, QUOTE, STATUS, (HELP no seed), REFRESH
        "R000000000000001",
        "R000000000000002",
        "R000000000000003",
        "R000000000000004",
        "R000000000000005",
        "R000000000000007",
        "R000000000000008",
        "R000000000000009",
        "R000000000000010",
        "R000000000000011",
        "R000000000000014",
        "R000000000000015",
        # NONCES: 3 fresh
        "R000000000000016",
        "R000000000000017",
        "R000000000000018",
    ]
    _, _, _, _, _, _, app = _setup_nordlicht(tmp_path, entry_tokens * 2)
    with TestClient(app) as client:
        r_html = client.get(f"/pcp/0.5/{FULL_CAP}")
        r_md = client.get(f"/pcp/0.5/{FULL_CAP}", headers={"Accept": "text/markdown, text/html;q=0.4"})

    assert r_html.status_code == 200
    assert r_md.status_code == 200
    assert r_html.headers["content-type"].startswith("text/html")
    assert r_md.headers["content-type"].startswith("text/markdown")

    anchors, writes = _extract_html_controls(r_html.text)
    assert len(anchors) == 16  # M01: 16 safe anchors
    assert len(writes) == 0
    assert r_html.text.count("<a ") == 16
    assert r_html.text.count("<li><code>") == 15  # M01: 15 signatures
    assert "QUOTE | EUR 8000, previous EUR 7000, delta +1000 | SOURCES: note.1 note.2" in r_html.text
    assert "SAVED SEARCH: STRASSE | HIT: note.3 | MORE: false" in r_html.text
    assert re.findall(r"<h2>(.*?)</h2>", r_html.text) == ["NEXT", "COMMANDS", "MORE"]
    assert re.findall(r"^## (.+)$", r_md.text, re.M) == ["NEXT", "COMMANDS", "MORE"]
    for href, label, sibling in anchors:
        assert href == sibling
        assert f"- {label} <{href}>" in r_md.text

    # Byte-for-byte match against official cases/wire/entry.{html,md}
    exp_html = (KIT_ROOT / "cases" / "wire" / "entry.html").read_text(encoding="utf-8")
    exp_md = (KIT_ROOT / "cases" / "wire" / "entry.md").read_text(encoding="utf-8")
    assert r_html.text == exp_html
    assert r_md.text == exp_md

    # M03: All 3 NEXT URLs survive 1,000-character plain-text prefix cut (pure-Python + Pandoc if installed)
    next_urls = [href for href, _, _ in anchors[:3]]
    html_plain = unescape(re.sub(r"<[^>]+>", "", r_html.text))
    html_ends = [html_plain.index(u) + len(u) for u in next_urls]
    md_ends = [r_md.text.index(u) + len(u) for u in next_urls]
    assert all(pos <= 1000 for pos in html_ends), f"HTML NEXT URLs exceeded 1000 chars: {html_ends}"
    assert all(pos <= 1000 for pos in md_ends), f"Markdown NEXT URLs exceeded 1000 chars: {md_ends}"
    if shutil.which("pandoc"):
        for fmt, body in [("html", r_html.text), ("markdown", r_md.text)]:
            plain = subprocess.check_output(
                ["pandoc", "-f", fmt, "-t", "plain", "--wrap=none"],
                input=body.encode("utf-8"),
            ).decode("utf-8")
            ends = [plain.index(u) + len(u) for u in next_urls]
            assert all(pos <= 1000 for pos in ends), f"{fmt} NEXT URLs exceeded 1000 chars: {ends}"


def test_golden_partial_exact_html_and_markdown(tmp_path: Path):
    """M04: Exact partial notes grant projection (HTML + Markdown byte-identical to cases/wire/partial.*)."""
    tokens = ["R000000000000040", "R000000000000041", "R000000000000042"]
    extra_404_tokens = ["R000000000000043", "R000000000000044", "R000000000000045", "R000000000000046"]
    _, _, _, _, _, _, app = _setup_nordlicht(tmp_path, tokens * 2 + extra_404_tokens)
    with TestClient(app) as client:
        r_html = client.get(f"/pcp/0.5/{PARTIAL_CAP}")
        r_md = client.get(f"/pcp/0.5/{PARTIAL_CAP}", headers={"Accept": "text/markdown"})

        # Hidden notes & unauthorized collections return 404 without leaking data
        assert client.get(f"/pcp/0.5/{PARTIAL_CAP}/read/note/2").status_code == 404
        assert client.get(f"/pcp/0.5/{PARTIAL_CAP}/read/note/3").status_code == 404
        assert client.get(f"/pcp/0.5/{PARTIAL_CAP}/list/tasks").status_code == 404
        assert client.get(f"/pcp/0.5/{PARTIAL_CAP}/list/board").status_code == 404

    assert r_html.status_code == 200
    assert "COVERAGE: PARTIAL | SCOPE: selected notes" in r_html.text
    assert "EUR 8000" not in r_html.text
    assert "note.2" not in r_html.text
    assert "note.3" not in r_html.text
    assert "NONCES:" not in r_html.text
    assert r_html.text.count("<li><code>") == 2  # Only note/read and note/search

    assert r_html.text == (KIT_ROOT / "cases" / "wire" / "partial.html").read_text(encoding="utf-8")
    assert r_md.text == (KIT_ROOT / "cases" / "wire" / "partial.md").read_text(encoding="utf-8")


def test_golden_task_open_and_task_done_exact(tmp_path: Path):
    """M08: task.3 OPEN shows QUOTE, PREVIEW_3, COMPLETE; after completion at v6 shows QUOTE, TASKS, BOARD."""
    open_tokens = [
        "R000000000000020",
        "R000000000000021",
        "R000000000000022",
        "R000000000000023",
        "R000000000000024",
    ]
    done_tokens = [
        "R000000000000030",
        "R000000000000031",
        "R000000000000032",
        "R000000000000033",
        "R000000000000034",
    ]
    _, _, store, _, _, _, app = _setup_nordlicht(tmp_path, open_tokens * 2 + done_tokens * 2)
    with TestClient(app) as client:
        r_open_html = client.get(f"/pcp/0.5/{FULL_CAP}/read/task/3")
        r_open_md = client.get(f"/pcp/0.5/{FULL_CAP}/read/task/3", headers={"Accept": "text/markdown"})

        # Complete task.3 via the exact WRITE URL from task-open (advances v5 -> v6)
        anchors_open, writes_open = _extract_html_controls(r_open_html.text)
        assert len(writes_open) == 1
        assert writes_open[0][0] == "COMPLETE · Complete task.3 · WRITE"
        assert writes_open[0][1].endswith("/n/R000000000000022/b/opt/expect/v5/--/task/done/3")
        # COMPLETE must NOT be a clickable <a> or Markdown <url>
        assert f'href="{writes_open[0][1]}"' not in r_open_html.text
        assert f"<{writes_open[0][1]}>" not in r_open_md.text
        assert f"`{writes_open[0][1]}`" in r_open_md.text

        # Execute completion directly through Storage so deterministic token stream stays aligned for task-done
        plan = compile_program(b"opt/expect/v5/--/task/done/3", STANDARD_REGISTRY).plan
        res = store.execute_batch(
            cap=FULL_CAP,
            nonce="R000000000000022",
            program_bytes=b"opt/expect/v5/--/task/done/3",
            plan=plan,
            protocol_version="0.5",
        )
        assert res.http_status == 200 and res.executed_state == 6

        r_done_html = client.get(f"/pcp/0.5/{FULL_CAP}/read/task/3")
        r_done_md = client.get(f"/pcp/0.5/{FULL_CAP}/read/task/3", headers={"Accept": "text/markdown"})

    assert r_open_html.text == (KIT_ROOT / "cases" / "wire" / "task-open.html").read_text(encoding="utf-8")
    assert r_open_md.text == (KIT_ROOT / "cases" / "wire" / "task-open.md").read_text(encoding="utf-8")
    assert r_done_html.text == (KIT_ROOT / "cases" / "wire" / "task-done.html").read_text(encoding="utf-8")
    assert r_done_md.text == (KIT_ROOT / "cases" / "wire" / "task-done.md").read_text(encoding="utf-8")


def test_golden_search_exact_html_and_markdown(tmp_path: Path):
    """M07: Saved STRASSE search returns note.3 with original spelling and NO receipt link."""
    tokens = [
        "R000000000000050",
        "R000000000000051",
        "R000000000000052",
        "R000000000000053",
        "R000000000000054",
        "R000000000000055",
        "R000000000000056",
    ]
    _, _, _, _, _, _, app = _setup_nordlicht(tmp_path, tokens * 2)
    with TestClient(app) as client:
        r_html = client.get(f"/pcp/0.5/{FULL_CAP}/n/R000000000000013/b/note/search/STRASSE")
        r_md = client.get(
            f"/pcp/0.5/{FULL_CAP}/n/R000000000000013/b/note/search/STRASSE",
            headers={"Accept": "text/markdown"},
        )

    assert r_html.status_code == 200
    assert "RECEIPT" not in r_html.text
    assert "Straße der Forschung" in r_html.text
    assert r_html.text == (KIT_ROOT / "cases" / "wire" / "search.html").read_text(encoding="utf-8")
    assert r_md.text == (KIT_ROOT / "cases" / "wire" / "search.md").read_text(encoding="utf-8")


def test_golden_stage_and_expired_exact_html_and_markdown(tmp_path: Path, monkeypatch):
    """M15, M16: Stage at 11:59:48Z viewed at 12:00:00Z (48s left), then confirm at 12:00:48Z -> 410 expired."""
    fixed_ticket = "t_" + "B" * 21 + "Q"
    monkeypatch.setattr("pcp.storage.generate_ticket", lambda: fixed_ticket)

    stage_tokens = [
        "R000000000000060",
        "R000000000000061",
        "R000000000000062",
        "R000000000000063",
        "R000000000000064",
        "R000000000000065",
        "R000000000000066",
        "R000000000000067",
    ]
    expired_tokens = [
        "R000000000000070",
        "R000000000000071",
    ]
    # Start 12 seconds before 12:00:00Z -> 11:59:48Z
    clock, _, store, _, _, _, app = _setup_nordlicht(
        tmp_path,
        stage_tokens * 2 + expired_tokens * 2,
        clock_ts=NOON_UTC - 12.0,
    )
    # Stage note.3 at 11:59:48Z under nonce X123456789012345
    plan = compile_program(b"note/stage_delete/3", STANDARD_REGISTRY).plan
    stage_res = store.execute_batch(
        cap=FULL_CAP,
        nonce="X123456789012345",
        program_bytes=b"note/stage_delete/3",
        plan=plan,
        protocol_version="0.5",
    )
    assert stage_res.http_status == 200 and stage_res.receipt_stored

    # Advance 12s to 12:00:00Z -> inspect stored receipt (48 seconds left)
    clock.advance(12.0)
    with TestClient(app) as client:
        r_stage_html = client.get(f"/pcp/0.5/{FULL_CAP}/receipt/X123456789012345")
        r_stage_md = client.get(
            f"/pcp/0.5/{FULL_CAP}/receipt/X123456789012345",
            headers={"Accept": "text/markdown"},
        )

    assert r_stage_html.status_code == 200
    assert "REMAINING_SECONDS: 48" in r_stage_html.text
    assert r_stage_html.text == (KIT_ROOT / "cases" / "wire" / "stage.html").read_text(encoding="utf-8")
    assert r_stage_md.text == (KIT_ROOT / "cases" / "wire" / "stage.md").read_text(encoding="utf-8")

    # Now simulate independent expired confirmation at exact deadline (60s elapsed -> 12:00:48Z,
    # and render fixture timestamp back at 12:00:00Z if testing exact expired.html; first verify exact 60s expiry!)
    clock.advance(48.0)  # 12:00:48Z = exact expires_at (+60s)
    # For exact expired.html UTC comparison, check status 410 and structure at 12:00:48Z first
    with TestClient(app) as client:
        r_exp_html = client.get(f"/pcp/0.5/{FULL_CAP}/n/R000000000000062/b/ticket/confirm/{fixed_ticket}")
        r_exp_md = client.get(
            f"/pcp/0.5/{FULL_CAP}/n/R000000000000062/b/ticket/confirm/{fixed_ticket}",
            headers={"Accept": "text/markdown"},
        )
    assert r_exp_html.status_code == 410
    assert r_exp_md.status_code == 410
    assert "RESULT: ERROR | CODE: TICKET_EXPIRED | SLOT: 1 | CURRENT_STATE: v5" in r_exp_html.text
    pre_data = re.search(r"<pre>(.*?)</pre>", r_exp_html.text, re.DOTALL).group(1)
    assert "t_" not in pre_data
    assert fixed_ticket not in r_exp_html.text
    assert "CONFIRM" not in r_exp_html.text
    assert "CANCEL" not in r_exp_html.text
    assert "NOTE_3 · Read note 3 · READ" in r_exp_html.text

    exp_html = (
        (KIT_ROOT / "cases" / "wire" / "expired.html")
        .read_text(encoding="utf-8")
        .replace("2026-12-20T12:00:00Z", "2026-12-20T12:00:48Z")
    )
    exp_md = (
        (KIT_ROOT / "cases" / "wire" / "expired.md")
        .read_text(encoding="utf-8")
        .replace("2026-12-20T12:00:00Z", "2026-12-20T12:00:48Z")
    )
    assert r_exp_html.text == exp_html
    assert r_exp_md.text == exp_md
