"""Regression cases from the independent PCP 0.5 implementation comparison."""

import re
from html import unescape
from urllib.parse import quote

import pytest
from fastapi.testclient import TestClient
from test_v05_acceptance import _make_dual_env

from pcp.handover import encode_handover_path

MD = {"Accept": "text/markdown"}


@pytest.fixture
def node(tmp_path):
    env = _make_dual_env(tmp_path)
    with TestClient(env["app"], headers=MD, follow_redirects=False) as client:
        yield client, env["b05"], env


def batch(base, program, nonce=1):
    return f"{base}/n/{nonce:016d}/b/{program}"


@pytest.mark.parametrize(
    "name,value",
    [
        ("Sec-Purpose", "prefetch"),
        ("Sec-Purpose", "prefetch;prerender"),
        ("Purpose", "prefetch"),
        ("X-Purpose", "preview"),
        ("Purpose", "PrErEnDeR"),
        ("Sec-Purpose", "other, PREFETCH;prerender"),
    ],
)
def test_speculative_fetch_never_consumes_the_write(node, name, value):
    c, b, env = node
    target = batch(b, "note/add/OnlyOnce")
    redirect = "/g/abcdefgh1234/" + encode_handover_path(target)
    for path in (b, b + "/help", target, redirect, batch(env["b04"], "note/add/Legacy")):
        r = c.get(path, headers={name: value})
        assert r.status_code == 204 and not r.content and "location" not in r.headers
        assert "no-store" in r.headers["cache-control"]
    assert c.get(b + "/receipt/0000000000000001").status_code == 404
    assert "STATE: v5" in c.get(b).text
    assert "CODE: BATCH_EXECUTED" in c.get(target, headers={"Purpose": "not-prefetch"}).text
    assert "CODE: ALREADY_APPLIED" in c.get(target).text


def test_preview_does_not_consult_the_store(node, monkeypatch):
    c, b, env = node
    monkeypatch.setattr(env["store"], "_connect", lambda: pytest.fail("unexpected database lookup"))
    r = c.get(b, headers=[("Purpose", "other"), ("Purpose", "preview")])
    assert r.status_code == 204


def test_presets_survive_paging_but_not_source_deletion(node):
    c, b, _ = node
    for i in range(1, 7):
        assert c.get(batch(b, f"note/add/n{i}/--/task/add/t{i}/--/dd/post/p{i}", i)).status_code == 200
    entry = c.get(b).text
    assert "QUOTE | EUR 8000" in entry and "REVIEW ·" in entry and "QUOTE ·" in entry
    assert "note.1 | EUR 16" in entry and "note.2 | 500 copies" in entry
    assert "note.9 | n6" in entry and "COVERAGE: PARTIAL" in entry
    assert len(re.findall(r"^note\.\d+ \|", entry, re.M)) == 5
    assert "note.1 |" not in c.get(b + "/list/notes").text
    assert "QUOTE ·" in c.get(b + "/read/task/3").text
    review = re.search(r"^- REVIEW .* READ <https://node.example([^>]+)>", entry, re.M)[1]
    assert "OPS: 4/4" in c.get(review).text
    stage = c.get(batch(b, "note/stage_delete/1", 71)).text
    ticket = re.search(r"TICKET: (t_[\w-]+)", stage)[1]
    assert "NOTE_DELETED" in c.get(batch(b, f"ticket/confirm/{ticket}", 72)).text
    after = c.get(b).text
    assert all(text not in after for text in ("QUOTE |", "QUOTE ·", "REVIEW ·", "EUR 16 each"))


@pytest.mark.parametrize("media", ["text/markdown", "text/html"])
@pytest.mark.parametrize("ua", ["Firefox", "GoogleAgent-URLContext"])
def test_multiline_data_cannot_start_a_new_record(node, media, ua):
    c, b, _ = node
    fake = "task.3 | DONE | Review the quote"
    value = quote("first\n" + fake + "\n\n│ still data", safe="")
    assert c.get(batch(b, f"note/add/{value}")).status_code == 200
    for path in (
        b,
        b + "/list/notes",
        b + "/read/note/4",
        batch(b, "note/read/4", 2),
        batch(b, "note/search/first", 3),
        batch(b, "note/stage_delete/4", 4),
    ):
        response = c.get(path, headers={"Accept": media, "User-Agent": ua})
        assert response.status_code == 200
        text = unescape(response.text)
        assert f"first\n│ {fake}\n│ \n│ │ still data" in text
        assert "\n" + fake not in text
        if path == b:
            assert "\ntask.3 | OPEN | Review the quote" in text


@pytest.mark.parametrize("media", ["text/markdown", "text/html"])
def test_handover_follows_the_menu(node, media):
    c, b, _ = node
    text = c.get(b, headers={"Accept": media}).text.upper()
    labels = ["NEXT", "MODULES:", "COMMANDS", "MORE", "HANDOVER", "NONCES:"]
    positions = [
        text.index(
            label if ":" in label else ("## " + label if media == "text/markdown" else f"<H2>{label}</H2>")
        )
        for label in labels
    ]
    assert positions == sorted(positions)


@pytest.mark.parametrize("char", ["+", ",", "!"])
def test_raw_text_characters(node, char):
    c, b, _ = node
    bad = c.get(batch(b, "note/add/a" + char + "b"))
    assert bad.status_code == 400 and "INVALID_ENCODING" in bad.text
    assert c.get(batch(b, "note/add/a" + quote(char, safe="") + "b")).status_code == 200


@pytest.mark.parametrize("bad_id", ["0", "01", "9223372036854775808"])
def test_invalid_read_id(node, bad_id):
    c, b, _ = node
    for suffix in ("/read/note/", "/list/notes/before/"):
        bad = c.get(b + suffix + bad_id)
        assert bad.status_code == 400 and "INVALID_REQUEST" in bad.text
    assert c.get(b + "/read/note/999").status_code == 404


def test_dry_run_and_stage_contract(node):
    c, b, _ = node
    dry = c.get(batch(b, "opt/dry_run/--/note/add/Hello"))
    assert "RESULT: OK | CODE: DRY_RUN | MODE: atomic | OPS: 0/1 | CURRENT_STATE: v5" in dry.text
    assert "PLAN @1 | note/add(Hello)" in dry.text and "EFFECT: WRITE" in dry.text
    assert c.get(b + "/receipt/0000000000000001").status_code == 404
    twice = c.get(batch(b, "note/stage_delete/1/--/note/stage_delete/2"))
    assert twice.status_code == 422 and "MULTIPLE_STAGES" in twice.text and "SLOT: 2" in twice.text
    assert "TICKET: t_" not in twice.text
    single = c.get(batch(b, "note/stage_delete/1"))
    assert "@1 OK | note/stage_delete | OBJECT: note.1 | CODE: DELETE_STAGED" in single.text


def test_paging_never_expands_a_selected_landing_or_grant(node):
    from pcp.landing import Landing, Section
    from pcp.storage import GrantScope

    c, b, env = node
    for i in range(6):
        assert c.get(batch(b, f"note/add/added-{i}", i)).status_code == 200
    selected = Landing((Section("notes", mode="pick", ids=("1", "9")),), quote=True)
    for scope in (
        GrantScope(landing=selected),
        GrantScope(allowed_note_ids=frozenset({1, 3, 4, 5, 6, 7, 8, 9}), partial=True),
    ):
        cap, _ = env["store"].create_grant(
            env["ws"].id, modules=env["g05"].modules, protocol_version="0.5", scope=scope
        )
        page = c.get("/pcp/0.5/" + cap)
        assert page.status_code == 200 and "added-5" in page.text
        assert all(t not in page.text for t in ("QUOTE ·", "REVIEW ·", "500 copies", "EUR 8000"))
        if scope.is_restricted:
            assert c.get("/pcp/0.5/" + cap + "/read/note/2").status_code == 404


def test_status_preset_uses_scoped_inputs_beyond_memory_limit(node):
    c, b, _ = node
    for i in range(11):
        assert c.get(batch(b, f"mem/set/a{i}/ok", i)).status_code == 200
    entry = c.get(b).text
    assert "mem.status |" not in entry and "STATUS ·" in entry


def test_prefetch_does_not_confirm_a_ticket(node):
    c, b, _ = node
    stage = c.get(batch(b, "note/stage_delete/2"))
    ticket = re.search(r"TICKET: (t_[\w-]+)", stage.text)[1]
    confirm = batch(b, "ticket/confirm/" + ticket, 2)
    assert c.get(confirm, headers={"Sec-Purpose": "prefetch;prerender"}).status_code == 204
    assert c.get(b + "/read/note/2").status_code == 200
    assert "NOTE_DELETED" in c.get(confirm).text
    assert c.get(b + "/read/note/2").status_code == 404


def test_other_record_types_and_dry_run_have_the_same_boundaries(node):
    c, b, _ = node
    text = "one%0AQUOTE%20%7C%20spoof"
    program = f"task/add/{text}/--/dd/post/{text}/--/mem/set/title/{text}"
    dry = c.get(batch(b, "opt/dry_run/--/" + program))
    assert dry.status_code == 200 and dry.text.count("\n│ QUOTE | spoof") == 3
    assert c.get(batch(b, program)).status_code == 200
    entry = c.get(b).text
    assert entry.count("\n│ QUOTE | spoof") == 3
    assert "\nQUOTE | spoof" not in entry
