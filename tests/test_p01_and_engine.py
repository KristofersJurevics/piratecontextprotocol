"""Tests for Reference Case P01, atomic/lenient execution, Unicode search S01–S10, and ticket timing."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from pcp.identifiers import generate_nonce
from pcp.nbl import STANDARD_REGISTRY, compile_program
from pcp.storage import Storage


def _setup_p01_store(tmp_path: Path, clock: Any):
    store = Storage(tmp_path / "p01.db", confirm_ttl_seconds=60, clock=clock)
    ws = store.create_workspace(slug="p01", name="P01 Fixture", initial_version=42)
    cap, grant = store.create_grant(ws.id, label="p01-rw")
    # Seed task 3 as OPEN, and set next free IDs: notes=12, tasks=7, dd=19 (§13)
    store.set_next_id(ws.id, "task", 3)
    p_seed = compile_program(b"task/add/Existing%20task%203", STANDARD_REGISTRY).plan
    store.execute_batch(
        cap=cap, nonce="SEED000000000001", program_bytes=b"task/add/Existing%20task%203", plan=p_seed
    )
    store.set_workspace_version(ws.id, 42)
    store.set_next_id(ws.id, "note", 12)
    store.set_next_id(ws.id, "task", 7)
    store.set_next_id(ws.id, "dd", 19)
    return store, ws, cap, grant


def test_reference_case_p01_and_replay_at_later_version(tmp_path: Path, clock):
    store, ws, cap, _ = _setup_p01_store(tmp_path, clock)
    prog = (
        b"opt/expect/v42/--/"
        b"note/add/A%2FB%20Test%20fertig/--/"
        b"task/add/Ergebnis%20auswerten/prio=high/ref=@1/--/"
        b"task/done/3/--/"
        b"dd/post/Batch%20durch/ref=@1"
    )
    plan = compile_program(prog, STANDARD_REGISTRY).plan
    nonce = "P01NONCE00000001"
    out1 = store.execute_batch(cap=cap, nonce=nonce, program_bytes=prog, plan=plan)
    assert out1.http_status == 200
    assert out1.result == "OK"
    assert out1.code == "BATCH_EXECUTED"
    assert out1.mode == "atomic"
    assert out1.ok_count == 4 and out1.total_count == 4
    assert out1.executed_state == 43 and out1.current_state == 43
    assert [s.target for s in out1.slots] == ["note.12", "task.7", "task.3", "dd.19"]
    assert [s.code for s in out1.slots] == ["NOTE_CREATED", "TASK_CREATED", "TASK_COMPLETED", "DD_POSTED"]
    assert out1.slots[1].meta["ref"] == "note.12"
    assert out1.slots[3].meta["ref"] == "note.12"

    # Advance workspace to v47 via other work
    store.set_workspace_version(ws.id, 47)

    # Replay exact same nonce + program -> ALREADY_APPLIED with ORIGINAL_CODE, EXECUTED_STATE=43, CURRENT_STATE=47
    out_replay = store.execute_batch(cap=cap, nonce=nonce, program_bytes=prog, plan=plan)
    assert out_replay.http_status == 200
    assert out_replay.code == "ALREADY_APPLIED"
    assert out_replay.original_code == "BATCH_EXECUTED"
    assert out_replay.executed_state == 43
    assert out_replay.current_state == 47
    assert [s.target for s in out_replay.slots] == ["note.12", "task.7", "task.3", "dd.19"]

    # New nonce with same expect/v42 at v47 -> VERSION_CONFLICT
    out_conflict = store.execute_batch(cap=cap, nonce="P01NONCE00000002", program_bytes=prog, plan=plan)
    assert out_conflict.http_status == 409
    assert out_conflict.code == "VERSION_CONFLICT"
    assert out_conflict.expected_version == 42
    assert out_conflict.current_state == 47


def test_atomic_rollback_suppresses_provisional_ids(tmp_path: Path, clock):
    store, ws, cap, _ = _setup_p01_store(tmp_path, clock)
    # Slot 3 references missing task 999 -> rolls back slots 1 & 2, slot 4 NOT_RUN!
    prog = (
        b"opt/expect/v42/--/"
        b"note/add/Provisional/--/"
        b"task/add/Dependent/ref=@1/--/"
        b"task/done/999/--/"
        b"dd/post/NeverRun/ref=@1"
    )
    plan = compile_program(prog, STANDARD_REGISTRY).plan
    out = store.execute_batch(cap=cap, nonce="ATOMFAIL00000001", program_bytes=prog, plan=plan)
    assert out.http_status == 404
    assert out.result == "ERROR"
    assert out.code == "NOT_FOUND"
    assert out.error_slot == 3
    assert out.current_state == 42
    assert [s.status for s in out.slots] == ["ROLLED_BACK", "ROLLED_BACK", "ERROR", "NOT_RUN"]
    assert out.slots[0].target == ""  # provisional ID suppressed!

    # Verify DB untouched and no receipt left behind
    _, snap = store.read_entry_snapshot(cap)
    assert snap.workspace.version == 42
    assert len(snap.notes) == 0
    _, _, rec = store.read_receipt(cap, "ATOMFAIL00000001")
    assert rec is None


def test_lenient_partial_dependency_skip_and_replay(tmp_path: Path, clock):
    store, ws, cap, _ = _setup_p01_store(tmp_path, clock)
    # Create and claim dd.19 first so dd/claim/19 conflicts!
    p1 = compile_program(b"dd/post/Check/--/dd/claim/@1", STANDARD_REGISTRY).plan
    store.execute_batch(
        cap=cap, nonce="PRECLAIM00000001", program_bytes=b"dd/post/Check/--/dd/claim/@1", plan=p1
    )
    store.set_workspace_version(ws.id, 42)

    # Exact §12.2 fixture
    prog = b"opt/lenient/--/dd/claim/19/--/task/add/Review/ref=@1/--/task/done/3/--/dd/reply/@1/OK"
    plan = compile_program(prog, STANDARD_REGISTRY).plan
    nonce = "LENIENT000000001"
    out = store.execute_batch(cap=cap, nonce=nonce, program_bytes=prog, plan=plan)
    assert out.http_status == 200
    assert out.result == "PARTIAL"
    assert out.code == "BATCH_PARTIAL"
    assert out.ok_count == 1 and out.total_count == 4
    assert out.executed_state == 43
    assert [(s.slot, s.status, s.code) for s in out.slots] == [
        (1, "ERROR", "CLAIM_CONFLICT"),
        (2, "SKIPPED_DEPENDENCY", ""),
        (3, "OK", "TASK_COMPLETED"),
        (4, "SKIPPED_DEPENDENCY", ""),
    ]
    assert out.slots[1].meta == {"source": "@1"}
    assert out.slots[3].meta == {"source": "@1"}

    # Replay at v47 preserves PARTIAL receipt
    store.set_workspace_version(ws.id, 47)
    rep = store.execute_batch(cap=cap, nonce=nonce, program_bytes=prog, plan=plan)
    assert rep.result == "PARTIAL"
    assert rep.code == "ALREADY_APPLIED"
    assert rep.original_code == "BATCH_PARTIAL"
    assert rep.executed_state == 43
    assert rep.current_state == 47


def test_ticket_exact_59_60_61_seconds_and_target_changed(tmp_path: Path, clock):
    store = Storage(tmp_path / "tickets.db", confirm_ttl_seconds=60, clock=clock)
    ws = store.create_workspace(slug="t", name="Tickets")
    cap, _ = store.create_grant(ws.id, label="rw")
    other_cap, _ = store.create_grant(ws.id, label="other-rw")

    # Create 3 notes + a task referencing note.1
    prog_init = b"note/add/Note1/--/note/add/Note2/--/note/add/Note3/--/task/add/T1/ref=@1"
    store.execute_batch(
        cap=cap,
        nonce="INIT000000000001",
        program_bytes=prog_init,
        plan=compile_program(prog_init, STANDARD_REGISTRY).plan,
    )
    assert store.read_entry_snapshot(cap)[1].workspace.version == 1

    # Stage delete on note.1 -> version stays v1!
    p_s1 = b"note/stage_delete/1"
    o_s1 = store.execute_batch(
        cap=cap,
        nonce="STAGE00000000001",
        program_bytes=p_s1,
        plan=compile_program(p_s1, STANDARD_REGISTRY).plan,
    )
    t1 = o_s1.slots[0].target
    assert store.read_entry_snapshot(cap)[1].workspace.version == 1

    # Other grant cannot confirm t1 -> 404
    p_c1 = f"ticket/confirm/{t1}".encode("ascii")
    o_other = store.execute_batch(
        cap=other_cap,
        nonce="OTHER00000000001",
        program_bytes=p_c1,
        plan=compile_program(p_c1, STANDARD_REGISTRY).plan,
    )
    assert o_other.http_status == 404 and o_other.code == "NOT_FOUND"

    # At +59.0s -> SUCCEEDS!
    clock.advance(59.0)
    o_c1 = store.execute_batch(
        cap=cap,
        nonce="CONF000000000001",
        program_bytes=p_c1,
        plan=compile_program(p_c1, STANDARD_REGISTRY).plan,
    )
    assert o_c1.http_status == 200 and o_c1.slots[0].code == "NOTE_DELETED"
    assert o_c1.executed_state == 2

    # Note 1 is logically deleted; task 1 reference shows ref_deleted=True without content
    _, _, note1 = store.read_object(cap, "note", 1)
    assert note1 is None
    _, _, task1 = store.read_object(cap, "task", 1)
    assert task1.ref_type == "note" and task1.ref_id == 1 and task1.ref_deleted is True

    # Replay original confirm nonce AFTER deadline (+120s) still returns ALREADY_APPLIED!
    clock.advance(120.0)
    o_rep = store.execute_batch(
        cap=cap,
        nonce="CONF000000000001",
        program_bytes=p_c1,
        plan=compile_program(p_c1, STANDARD_REGISTRY).plan,
    )
    assert o_rep.http_status == 200 and o_rep.code == "ALREADY_APPLIED"

    # New nonce on used ticket -> 409 TICKET_USED
    o_used = store.execute_batch(
        cap=cap,
        nonce="CONF000000000002",
        program_bytes=p_c1,
        plan=compile_program(p_c1, STANDARD_REGISTRY).plan,
    )
    assert o_used.http_status == 409 and o_used.code == "TICKET_USED"

    # Stage delete on note.2, advance EXACTLY 60.0s -> 410 TICKET_EXPIRED!
    p_s2 = b"note/stage_delete/2"
    o_s2 = store.execute_batch(
        cap=cap,
        nonce="STAGE00000000002",
        program_bytes=p_s2,
        plan=compile_program(p_s2, STANDARD_REGISTRY).plan,
    )
    t2 = o_s2.slots[0].target
    clock.advance(60.0)
    p_c2 = f"ticket/confirm/{t2}".encode("ascii")
    o_exp60 = store.execute_batch(
        cap=cap,
        nonce="CONF000000000003",
        program_bytes=p_c2,
        plan=compile_program(p_c2, STANDARD_REGISTRY).plan,
    )
    assert o_exp60.http_status == 410 and o_exp60.code == "TICKET_EXPIRED"

    # Stage delete on note.2 again, advance 61.0s -> 410 TICKET_EXPIRED
    o_s2b = store.execute_batch(
        cap=cap,
        nonce="STAGE0000000002B",
        program_bytes=p_s2,
        plan=compile_program(p_s2, STANDARD_REGISTRY).plan,
    )
    t2b = o_s2b.slots[0].target
    clock.advance(61.0)
    p_c2b = f"ticket/confirm/{t2b}".encode("ascii")
    o_exp61 = store.execute_batch(
        cap=cap,
        nonce="CONF00000000003B",
        program_bytes=p_c2b,
        plan=compile_program(p_c2b, STANDARD_REGISTRY).plan,
    )
    assert o_exp61.http_status == 410 and o_exp61.code == "TICKET_EXPIRED"

    # Stage delete on note.3, mutate note.3 revision -> 409 TARGET_CHANGED
    p_s3 = b"note/stage_delete/3"
    o_s3 = store.execute_batch(
        cap=cap,
        nonce="STAGE00000000003",
        program_bytes=p_s3,
        plan=compile_program(p_s3, STANDARD_REGISTRY).plan,
    )
    t3 = o_s3.slots[0].target
    store.update_note_direct(ws.id, 3, "Edited note 3")
    p_c3 = f"ticket/confirm/{t3}".encode("ascii")
    o_changed = store.execute_batch(
        cap=cap,
        nonce="CONF000000000004",
        program_bytes=p_c3,
        plan=compile_program(p_c3, STANDARD_REGISTRY).plan,
    )
    assert o_changed.http_status == 409 and o_changed.code == "TARGET_CHANGED"


def test_search_s01_to_s10_unicode_casefold_and_limits(tmp_path: Path, clock):
    store = Storage(tmp_path / "search.db", clock=clock)
    ws1 = store.create_workspace(slug="ws1", name="WS1")
    ws2 = store.create_workspace(slug="ws2", name="WS2")
    cap1, _ = store.create_grant(ws1.id, label="rw1")
    cap2, _ = store.create_grant(ws2.id, label="rw2")

    samples = [
        b"Kaffeebohnen%20100%25_pure",
        b"Stra%C3%9Fe%20der%20Forschung",
        b"Cafe%CC%81%20decomposed",  # e + U+0301
        b"Line1%0ALine2%20multiline",
        b"Match%201",
        b"Match%202",
        b"Match%203",
        b"Match%204",
        b"Match%205",
        b"Match%206",
    ]
    for idx, text in enumerate(samples, start=1):
        p = b"note/add/" + text
        store.execute_batch(
            cap=cap1,
            nonce=f"ADD0000000000{idx:03d}",
            program_bytes=p,
            plan=compile_program(p, STANDARD_REGISTRY).plan,
        )

    # Separate workspace isolation
    p_ws2 = b"note/add/Kaffeebohnen%20other%20ws"
    store.execute_batch(
        cap=cap2,
        nonce="WS20000000000001",
        program_bytes=p_ws2,
        plan=compile_program(p_ws2, STANDARD_REGISTRY).plan,
    )

    def _search(q: bytes):
        p = b"note/search/" + q
        return store.execute_batch(
            cap=cap1, nonce=generate_nonce(), program_bytes=p, plan=compile_program(p, STANDARD_REGISTRY).plan
        ).slots[0]

    # Casefold basic & German ß -> ss
    s1 = _search(b"kaffee")
    assert s1.target == "note.1" and s1.meta["more"] == "false"
    assert s1.data[0].content == "Kaffeebohnen 100%_pure"

    s2 = _search(b"STRASSE")
    assert s2.target == "note.2" and s2.data[0].content == "Straße der Forschung"

    # No Unicode normalization: U+00E9 (é) must NOT match U+0065 U+0301 (e + combining acute)
    s3 = _search(b"Caf%C3%A9")
    assert s3.target == "none"

    # Literal % and _ are NOT SQL wildcards!
    s4 = _search(b"100%25_pure")
    assert s4.target == "note.1"
    s5 = _search(b"%25")
    assert s5.target == "note.1"  # only note.1 literally contains '%'

    # Multiline match
    s6 = _search(b"Line1%0ALine2")
    assert s6.target == "note.4"

    # Max 5 descending IDs + more=true
    s7 = _search(b"match")
    assert s7.target == "note.10,note.9,note.8,note.7,note.6"
    assert s7.meta["more"] == "true"


def test_memory_revisions_append_even_if_identical(tmp_path: Path, clock):
    store = Storage(tmp_path / "mem.db", clock=clock)
    ws = store.create_workspace(slug="m", name="Mem")
    cap, _ = store.create_grant(ws.id, label="rw")

    p = b"mem/set/status/ready"
    o1 = store.execute_batch(
        cap=cap, nonce="MEM0000000000001", program_bytes=p, plan=compile_program(p, STANDARD_REGISTRY).plan
    )
    assert o1.slots[0].code == "MEMORY_APPENDED" and o1.slots[0].meta["rev"] == "1"

    # New nonce with identical text appends rev 2 (§14.2)
    o2 = store.execute_batch(
        cap=cap, nonce="MEM0000000000002", program_bytes=p, plan=compile_program(p, STANDARD_REGISTRY).plan
    )
    assert o2.slots[0].code == "MEMORY_APPENDED" and o2.slots[0].meta["rev"] == "2"

    pr = b"mem/read/status"
    o3 = store.execute_batch(
        cap=cap, nonce="MEM0000000000003", program_bytes=pr, plan=compile_program(pr, STANDARD_REGISTRY).plan
    )
    assert (
        o3.slots[0].code == "MEMORY_READ"
        and o3.slots[0].meta["rev"] == "2"
        and o3.slots[0].data.content == "ready"
    )
