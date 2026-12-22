"""Integration checks for opt-in PCP extensions using disposable workspaces."""

import base64
import logging
import re
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from pcp.app import create_app
from pcp.cli import main
from pcp.config import Settings
from pcp.nbl.registry import (
    ALL_BASIC_V05_MODULES,
    ALL_STANDARD_MODULES,
    PARTIAL_NOTES_V05_MODULES,
)
from pcp.storage import GrantScope, Storage


@pytest.fixture
def env(tmp_path: Path, clock):
    cfg = Settings(
        db_path=tmp_path / "extensions.db",
        public_base_origin="https://node.example",
        mount_prefix="/pcp/0.4",
        handover_links=False,
    )
    store = Storage(cfg.db_path, clock=clock)
    ws = store.seed_nordlicht_v05_workspace(slug="demo", initial_version=5)
    modules = ALL_BASIC_V05_MODULES + ("core.attribution", "core.history", "core.programs")
    cap, grant = store.create_grant(ws.id, modules=modules, protocol_version="0.5", label="Alice")
    other, _ = store.create_grant(ws.id, modules=modules, protocol_version="0.5", label="Bob")
    app = create_app(settings=cfg, storage=store)
    with TestClient(app, follow_redirects=False) as client:
        yield client, store, ws.id, f"/pcp/0.5/{cap}", f"/pcp/0.5/{other}", grant


def batch(base, program, n=1):
    return f"{base}/n/{n:016d}/b/{program}"


def receipt(base, n=1):
    return f"{base}/receipt/{n:016d}"


def test_mixed_ticket_and_recovery(env, clock):
    c, store, wid, b, _, _ = env
    path = batch(b, "note/read/1/--/note/add/Example/--/note/stage_delete/@2")
    first = c.get(path)
    assert first.status_code == 200 and store.get_workspace_version(wid) == 6
    assert "EUR 16 each" in first.text and "PREVIEW: Example" in first.text
    tid = re.search(r"TICKET: (t_[\w-]{22})", first.text)[1]
    assert first.text.index("@3 OK") < first.text.index("TICKET: ") < first.text.index("<h2>NEXT")
    assert "expires without deleting" in first.text
    clock.advance(12)
    replay = c.get(path)
    assert "ALREADY_APPLIED" in replay.text
    for response in [replay, c.get(receipt(b))]:
        assert tid in response.text and "REMAINING_SECONDS: 48" in response.text
        assert "CANCEL" in response.text and "CONFIRM" in response.text
        assert len(set(re.findall(r"/n/([\w-]{16})/b/ticket/", response.text))) == 2
    reader = c.get(receipt(b), headers={"User-Agent": "Google", "Accept": "text/markdown"})
    assert "op=" in reader.text and "https://" not in reader.text
    clock.advance(48)
    expired = c.get(receipt(b))
    assert "TICKET_STATUS: EXPIRED" in expired.text and "CONFIRM" not in expired.text
    assert "Example" in c.get(b + "/read/note/4").text


def test_stage_limit_and_lenient(env):
    c, store, wid, b, _, _ = env
    r = c.get(batch(b, "opt/lenient/--/note/stage_delete/1/--/note/stage_delete/2"))
    assert r.status_code == 422 and "MULTIPLE_STAGES" in r.text and "SLOT: 2" in r.text
    failed = c.get(batch(b, "note/stage_delete/3/--/task/done/999"))
    assert failed.status_code == 404 and "TICKET:" not in failed.text
    assert c.get(receipt(b)).status_code == 404
    with sqlite3.connect(store.db_path) as db:
        assert db.execute("SELECT COUNT(*) FROM tickets").fetchone()[0] == 0
    partial = c.get(batch(b, "opt/lenient/--/task/done/999/--/note/stage_delete/3"))
    assert all(t in partial.text for t in ("RESULT: PARTIAL", "@1 ERROR", "@2 OK", "CONFIRM", "TICKET:"))
    assert store.get_workspace_version(wid) == 5


@pytest.mark.parametrize(
    "op", ["task/done/3", "dd/reply/1/Ok", "dd/claim/1", "note/stage_delete/2", "mem/set/status/updated"]
)
def test_stateful_guards_entire_batch(env, op):
    c, store, wid, b, _, _ = env
    store.set_workspace_config(wid, {"expect_policy": "stateful"}, merge=True)
    path = f"note/add/Example/--/{op}"
    for program in (path, "opt/lenient/--/" + path):
        denied = c.get(batch(b, program))
        assert denied.status_code == 409 and "CODE: EXPECT_REQUIRED" in denied.text
        assert "CURRENT_STATE: v5" in denied.text and "REQUIRED_BY: @2" in denied.text
    assert c.get(receipt(b)).status_code == 404 and c.get(b + "/read/note/4").status_code == 404
    dry = c.get(batch(b, "opt/dry_run/--/" + path))
    assert dry.status_code == 200 and "EXPECT_REQUIRED_BY: @2" in dry.text
    assert c.get(batch(b, "opt/expect/v5/--/" + path)).status_code == 200
    assert store.get_workspace_version(wid) == 6


def test_ticket_policy_and_changed_target(env):
    c, store, wid, b, _, _ = env
    store.set_workspace_config(wid, {"expect_policy": "all"})
    r = c.get(batch(b, "opt/expect/v5/--/note/add/Example/--/note/stage_delete/3"))
    assert "v6/--/ticket/confirm/" in r.text and "v6/--/ticket/cancel/" in r.text
    tid = re.search(r"TICKET: (t_[\w-]{22})", r.text)[1]
    for verb in ["confirm", "cancel"]:
        denied = c.get(batch(b, f"ticket/{verb}/{tid}", 2))
        assert denied.status_code == 409 and "EXPECT_REQUIRED" in denied.text
    store.update_note_direct(wid, 3, "Changed")
    version = store.get_workspace_version(wid)
    assert "TARGET_CHANGED" in c.get(batch(b, f"opt/expect/v{version}/--/ticket/cancel/{tid}", 2)).text


def test_policy_cache_replay_and_legacy(env):
    c, store, wid, b, _, _ = env
    head = {"User-Agent": "Google"}
    first = batch(b, "note/add/Original")
    assert c.get(first).status_code == 200
    assert "expect_policy=all" not in c.get(b, headers=head).text
    store.set_workspace_config(wid, {"expect_policy": "all"}, merge=True)
    assert "expect_policy=all" in c.get(b, headers=head).text
    assert "ALREADY_APPLIED" in c.get(first).text
    assert "NONCE_REUSE" in c.get(batch(b, "note/add/Changed")).text
    assert "EXPECT_REQUIRED" in c.get(batch(b, "note/add/Other", 2)).text
    assert c.get(batch(b, "note/read/1", 2)).status_code == 200
    cap, _ = store.create_grant(wid, modules=ALL_STANDARD_MODULES, protocol_version="0.4")
    legacy = f"/pcp/0.4/{cap}"
    assert "expect_policy=all" in c.get(legacy).text
    assert "EXPECT_REQUIRED" in c.get(batch(legacy, "note/add/Legacy")).text
    assert c.get(batch(legacy, "opt/expect/v6/--/note/add/Legacy")).status_code == 200
    with pytest.raises(ValueError):
        store.set_workspace_config(wid, {"expect_policy": "unknown"})


def test_memory_policy(env):
    c, store, wid, b, _, _ = env
    store.set_workspace_config(wid, {"expect_policy": "stateful"})
    assert c.get(batch(b, "mem/set/key/value")).status_code == 200
    assert c.get(batch(b, "mem/set/key/value", 2)).status_code == 409
    assert c.get(batch(b, "mem/set/new/one/--/mem/set/new/two", 2)).status_code == 409


def test_history_scope_attribution_and_cursor(env):
    c, store, wid, b, other, grant = env
    first = batch(b, "opt/by/Model%20B/--/note/add/SecretText")
    assert "GRANT_LABEL: Alice" in c.get(first).text
    with sqlite3.connect(store.db_path) as db:
        db.execute("UPDATE grants SET label='Renamed' WHERE id=?", (grant.id,))
    for r in [c.get(receipt(b)), c.get(first), c.get(other + "/history")]:
        assert "CLAIMED_BY: Model B (unverified)" in r.text
        assert "GRANT_LABEL: Alice" in r.text
    assert c.get(receipt(other)).status_code == 404
    for n in range(2, 8):
        assert c.get(batch(b, "task/done/1", n)).status_code == 200
    history = c.get(other + "/history")
    assert history.text.count("UNCHANGED") == 5 and 'rel="next"' in history.text
    link = re.search(r'href="([^"]+/history/before/\d+)"', history.text)[1]
    assert c.get(batch(b, "note/add/Later", 8)).status_code == 200
    older = c.get(link)
    assert older.text.count("UNCHANGED") == 1 and "NOTE_CREATED note.4" in older.text
    assert "SecretText" not in older.text and "note.5" not in older.text
    assert "0000000000000001" not in older.text
    partial, _ = store.create_grant(
        wid,
        protocol_version="0.5",
        modules=PARTIAL_NOTES_V05_MODULES + ("core.history",),
        scope=GrantScope(allowed_note_ids=frozenset({4}), partial=True),
    )
    limited = c.get(f"/pcp/0.5/{partial}/history", headers={"User-Agent": "Google"})
    assert "note.4" in limited.text and "task.1" not in limited.text and "note.5" not in limited.text
    assert "https://" not in limited.text and "op=" in limited.text
    plain, _ = store.create_grant(wid, modules=ALL_BASIC_V05_MODULES, protocol_version="0.5")
    assert c.get(f"/pcp/0.5/{plain}/history").status_code == 404
    for claim in ("opt/by/%0A", "opt/by/Agent/--/opt/by/X", "opt/by/" + "A" * 65):
        assert c.get(batch(b, claim + "/--/note/add/Invalid", 9)).status_code == 422


def test_workspace_cli(env, monkeypatch, capsys):
    c, store, wid, _, _, _ = env
    monkeypatch.setenv("PCP_DB_PATH", str(store.db_path))
    monkeypatch.setenv("PCP_MOUNT_PREFIX", "/pcp/0.4")
    assert main(["workspace", "policy", "--slug", "demo", "--expect-policy", "stateful"]) == 0
    assert "quote_config" in store.get_workspace_by_slug("demo").config
    assert main(["grant", "create", "--agent", "Writer", "--history", "--programs"]) == 0
    path = re.search(r"/pcp/0.5/[\w-]{22}", capsys.readouterr().out)[0]
    assert "GRANT_LABEL: Writer" in c.get(batch(path, "note/add/one")).text
    assert "NOTE_CREATED" in c.get(path + "/history").text


def encode(program: str) -> str:
    return base64.urlsafe_b64encode(program.encode("ascii")).decode("ascii").rstrip("=")


def put(b, program, n=1):
    return f"{b}/p/put/{n:016d}/{encode(program)}"


def test_program_put_preview_and_replay(env, clock, caplog):
    c, store, wid, b, other, _ = env
    caplog.set_level(logging.INFO, logger="pcp.access")
    program = "opt/by/Contributor/--/opt/expect/v5/--/note/add/Registry%20Marker"
    url = put(b, program)
    r = c.get(url + "?tracking=yes")
    assert r.status_code == 200 and "STATUS: SEALED" in r.text
    preview = r.headers["location"]
    assert re.fullmatch(b + r"/p/[\w-]{12}", preview)
    assert c.get(url).headers["location"] == preview
    assert c.get(put(b, "note/add/Different")).status_code == 409
    assert c.get(b + "/p/new/" + "0000000000000001").status_code == 409
    run_nonce = re.search(r"EXECUTION_NONCE: ([\w-]{16})", r.text)[1]
    assert run_nonce != "0000000000000001"
    assert c.get(b + "/receipt/" + run_nonce).status_code == 404
    assert c.get(b + "/n/" + run_nonce + "/b/" + program).status_code == 409
    for suffix in ("", "/preview"):
        body = c.get(preview + suffix).text
        assert "Registry Marker" in body and "PLAN @1" in body
        assert f"<code>https://node.example{preview}/run</code>" in body
        assert not re.search(r'href="[^"]+/run"', body)
    reader = c.get(preview, headers={"User-Agent": "Google", "Accept": "text/markdown"})
    assert "op=" in reader.text and "https://" not in reader.text
    for suffix in ("", "/run", "/revoke", "/seal"):
        assert c.get(preview.replace(b, other) + suffix).status_code == 404
    assert c.get(preview.replace(b, b + "/s/" + "A" * 16) + "/run").status_code == 404
    assert c.head(preview + "/run").status_code == 200
    assert c.get(preview + "/run", headers={"User-Agent": "Slackbot"}).status_code == 204
    assert store.get_workspace_version(wid) == 5
    first = c.get(preview + "/run")
    assert (
        first.status_code == 200 and "NOTE_CREATED" in first.text and "CLAIMED_BY: Contributor" in first.text
    )
    assert "STATUS: EXECUTED" in c.get(preview).text
    assert "ALREADY_APPLIED" in c.get(preview + "/run?source=test").text
    assert c.get(preview + "/revoke").status_code == 409
    assert store.get_workspace_version(wid) == 6
    clock.advance(3600)
    assert c.get(preview + "/run").status_code == 410
    assert c.get(b + "/receipt/" + run_nonce).status_code == 200
    log = " ".join(record.getMessage() for record in caplog.records if record.name == "pcp.access")
    assert encode(program) not in log and preview.rsplit("/", 1)[1] not in log and run_nonce not in log


def test_chunks_are_idempotent_ordered_and_atomic(env):
    c, store, wid, b, _, _ = env
    first = b + "/p/new/" + "A" * 16
    draft = c.get(first).headers["location"]
    assert c.get(first).headers["location"] == draft
    assert c.get(draft + "/run").status_code == 409
    assert c.get(draft + "/seal").status_code == 422
    program = "note/add/" + "x" * 1000 + "/--/note/add/" + "y" * 1000 + "/--/task/add/Check/ref=@1"
    assert len(program) > 2000
    assert c.get(put(b, program)).status_code == 414
    assert c.get(draft + "/add/2/" + encode("test")).status_code == 409
    for part, offset in enumerate(range(0, len(program), 60), 1):
        url = f"{draft}/add/{part}/" + encode(program[offset : offset + 60])
        assert len("https://node.example" + url) < 170
        result = c.get(url)
        assert f"CHUNKS: {part} " in result.text
        if part == 1:
            assert f"CHUNKS: {part} " in c.get(url).text
            assert c.get(draft + "/add/1/" + encode("different")).status_code == 409
    assert store.get_workspace_version(wid) == 5
    assert "STATUS: SEALED" in c.get(draft + "/seal").text
    assert c.get(draft + "/seal").status_code == 200
    assert c.get(draft + "/add/1/" + encode("other")).status_code == 409
    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(pool.map(lambda _: c.get(draft + "/run"), range(2)))
    assert all(r.status_code == 200 for r in responses)
    assert sum("ALREADY_APPLIED" in r.text for r in responses) == 1
    assert store.get_workspace_version(wid) == 6
    with sqlite3.connect(store.db_path) as db:
        assert db.execute("SELECT COUNT(*) FROM receipts").fetchone()[0] == 1
        assert db.execute("SELECT COUNT(*) FROM notes").fetchone()[0] == 5
        assert db.execute("SELECT ref_id FROM tasks WHERE id=4").fetchone()[0] == 4


def test_program_validation_revoke_and_expiry(env, clock):
    c, store, wid, b, _, _ = env
    assert c.get(b + "/p/put/" + "A" * 16 + "/!!!").status_code == 400
    assert c.get(put(b, "task/read/@2")).status_code == 422
    assert c.get(put(b, "note/stage_delete/1/--/note/stage_delete/2")).status_code == 422
    draft = c.get(b + "/p/new/" + "D" * 16).headers["location"]
    assert c.get(draft + "/add/1/" + encode("note/")).status_code == 200
    assert c.get(draft + "/seal").status_code == 400
    assert "STATUS: DRAFT" in c.get(draft).text
    assert c.get(draft + "/add/2/" + encode("add/OK")).status_code == 200
    assert c.get(draft + "/seal").status_code == 200
    assert c.get(draft + "/revoke").status_code == 200
    assert c.get(draft + "/revoke").status_code == 200
    assert c.get(draft + "/run").status_code == 410
    url = put(b, "note/add/new")
    short = c.get(url).headers["location"]
    clock.advance(3599)
    assert c.get(url).headers["location"] == short
    clock.advance(1)
    assert c.get(url).status_code == 410
    assert c.get(short + "/run").status_code == 410
    assert store.get_workspace_version(wid) == 5


def test_program_permissions_and_current_policy(env):
    c, store, wid, b, _, grant = env
    plain, _ = store.create_grant(wid, modules=ALL_BASIC_V05_MODULES, protocol_version="0.5")
    assert c.get(put(f"/pcp/0.5/{plain}", "note/add/one")).status_code == 404
    assert "PROGRAMS:" in c.get(b + "/help").text
    url = c.get(put(b, "note/add/one")).headers["location"]
    store.set_workspace_config(wid, {"expect_policy": "all"})
    assert "EXPECT_REQUIRED" in c.get(url + "/run").text
    assert "BLOCKED: EXPECT_REQUIRED" in c.get(url).text
    stale = c.get(put(b, "opt/expect/v5/--/note/add/stale", 2)).headers["location"]
    assert c.get(batch(b, "opt/expect/v5/--/note/add/other")).status_code == 200
    assert "VERSION_CONFLICT" in c.get(stale + "/run").text
    store.revoke_grant(str(grant.id))
    assert c.get(url).status_code == c.get(stale + "/run").status_code == 404
    assert store.get_workspace_version(wid) == 6


def test_read_only_registration_and_rollback(env):
    c, store, wid, b, _, _ = env
    limited, _ = store.create_grant(
        wid,
        protocol_version="0.5",
        modules=PARTIAL_NOTES_V05_MODULES + ("core.programs",),
        scope=GrantScope(allowed_note_ids=frozenset({1}), partial=True),
    )
    limited_b = f"/pcp/0.5/{limited}"
    assert c.get(put(limited_b, "note/add/one")).status_code == 422
    url = c.get(put(limited_b, "note/read/2")).headers["location"]
    assert c.get(url + "/run").status_code == 404
    good = c.get(put(limited_b, "note/read/1", 2)).headers["location"]
    assert "NOTE_READ" in c.get(good + "/run").text
    dry = c.get(put(b, "opt/dry_run/--/note/add/test")).headers["location"]
    assert "DRY_RUN" in c.get(dry + "/run").text
    fail = c.get(put(b, "note/add/Example/--/task/done/999", 2)).headers["location"]
    assert c.get(fail + "/run").status_code == 404
    assert "STATUS: SEALED" in c.get(fail).text
    with sqlite3.connect(store.db_path) as db:
        assert db.execute("SELECT COUNT(*) FROM receipts").fetchone()[0] == 0
    assert store.get_workspace_version(wid) == 5


def test_legacy_receipt_backfill_and_restart(env, clock):
    c, store, wid, b, _, _ = env
    first = batch(b, "note/add/Legacy")
    assert c.get(first).status_code == 200
    # Recreate the receipt columns from the previous release, retaining actual slot bytes.
    with sqlite3.connect(store.db_path) as db:
        db.executescript("""
            CREATE TABLE old_receipts AS SELECT workspace_id, grant_id, nonce, program_sha256,
                result, code, mode, ok_count, total_count, executed_state, at_utc, slots_json
                FROM receipts;
            DROP TABLE receipts;
            ALTER TABLE old_receipts RENAME TO receipts;
            CREATE UNIQUE INDEX receipt_key ON receipts(workspace_id,grant_id,nonce);
        """)
    cfg = Settings(db_path=store.db_path, mount_prefix="/pcp/0.4", public_base_origin="https://node.example")
    with TestClient(create_app(settings=cfg, storage=Storage(store.db_path, clock=clock))) as client:
        history = client.get(b + "/history")
        assert "NOTE_CREATED note.4" in history.text and "Alice" not in history.text
        assert "ALREADY_APPLIED" in client.get(first).text
        url = client.get(put(b, "note/add/Second")).headers["location"]
        assert "NOTE_CREATED" in client.get(url + "/run").text
    with TestClient(create_app(settings=cfg, storage=Storage(store.db_path, clock=clock))) as client:
        assert "ALREADY_APPLIED" in client.get(url + "/run").text
        hist = client.get(b + "/history").text
        assert hist.index("note.5") < hist.index("note.4")
        assert store.get_workspace_version(wid) == 7


def test_stateful_terminal_actions_and_history_privacy(env):
    c, store, wid, b, other, _ = env
    store.set_workspace_config(wid, {"expect_policy": "stateful"})
    path = batch(b, "opt/expect/v5/--/note/stage_delete/1")
    ticket = c.get(path)
    tid = re.search(r"TICKET: (t_[\w-]{22})", ticket.text)[1]
    assert "opt/expect/v5/--/ticket/confirm/" in ticket.text
    assert "opt/expect/v5/--/ticket/cancel/" not in ticket.text
    assert "EXPECT_REQUIRED" in c.get(batch(b, f"ticket/confirm/{tid}", 2)).text
    assert "TICKET_CANCELLED" in c.get(batch(b, f"ticket/cancel/{tid}", 2)).text
    history = c.get(other + "/history").text
    assert tid not in history and "TICKET_CANCELLED note.1" in history
    assert "DELETE_STAGED note.1" in history
    assert "CONFIRM" not in c.get(path).text
    assert store.get_workspace_version(wid) == 5


def test_deleted_result_replay_has_no_stale_read(env):
    c, _, _, b, _, _ = env
    write = batch(b, "note/add/Temporary")
    assert "NOTE_4" in c.get(write).text
    stage = c.get(batch(b, "note/stage_delete/4", 2))
    tid = re.search(r"TICKET: (t_[\w-]{22})", stage.text)[1]
    assert "NOTE_DELETED" in c.get(batch(b, "ticket/confirm/" + tid, 3)).text
    replay = c.get(write)
    assert "ALREADY_APPLIED" in replay.text and "NOTE_CREATED" in replay.text
    assert "NOTE_4" not in replay.text and "Temporary" not in replay.text


def test_registry_size_and_lifetime_are_configurable(env, clock):
    _, store, _, b, _, _ = env
    cfg = Settings(
        db_path=store.db_path,
        mount_prefix="/pcp/0.4",
        public_base_origin="https://node.example",
        max_registered_bytes=10,
        program_ttl_seconds=2,
    )
    with TestClient(create_app(settings=cfg, storage=store)) as c:
        assert "program_ttl=2 max_registered_bytes=10" in c.get(b).text
        assert c.get(put(b, "note/add/AB")).status_code == 414
        url = c.get(b + "/p/new/" + "N" * 16).headers["location"]
        assert c.get(url + "/add/1/" + encode("note/add/")).status_code == 200
        assert c.get(url + "/add/2/" + encode("AB")).status_code == 414
        assert c.get(url + "/add/2/" + encode("A")).status_code == 200
        assert c.get(url + "/seal").status_code == 200
        clock.advance(2)
        assert c.get(url + "/run").status_code == 410
        with sqlite3.connect(store.db_path) as db:
            assert db.execute("SELECT status,body FROM programs").fetchall() == [("EXPIRED", None)]


def test_program_actions_and_handover_boundaries(env):
    c, _, _, b, _, _ = env
    template = b + "/p/new/" + "R" * 16
    assert c.head(template).status_code == 200
    assert c.get(template, headers={"Accept": "application/json"}).status_code == 406
    assert c.request("GET", template, content=b"forbidden").status_code == 400
    assert c.get("/g/token/" + encode("/pcp/0.9/" + "A" * 22)).status_code == 404
    assert c.get("/g/token/" + encode(b + "/p/put/" + "a" * 1500)).status_code == 414
    assert c.get("/g/token/" + encode(b + "/%2E%2e/other")).status_code == 404
    url = c.get(put(b, "opt/by/First/--/note/add/Example")).headers["location"]
    assert c.get(url + "/preview").status_code == 200
    assert c.get(url + "/run/").status_code == 404
    registered = c.get(url)
    assert f"https://node.example{url}</a>" not in registered.text
    assert f'href="https://node.example{url}"' in registered.text
    assert f'href="https://node.example{url}/run"' not in registered.text
