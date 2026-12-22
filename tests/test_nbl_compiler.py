"""Standalone NBL 0.1 compiler and static type/grammar tests (§§9–11, P01–P90 equivalents)."""

from __future__ import annotations

import pytest

from pcp.identifiers import generate_ticket
from pcp.nbl import STANDARD_REGISTRY, Limits, LiteralRef, SlotRef, compile_program


def test_p01_reference_program_compiles_cleanly():
    prog = (
        b"opt/expect/v42/--/"
        b"note/add/A%2FB%20Test%20fertig/--/"
        b"task/add/Ergebnis%20auswerten/prio=high/ref=@1/--/"
        b"task/done/3/--/"
        b"dd/post/Batch%20durch/ref=@1"
    )
    assert len(prog) == 145
    res = compile_program(prog, STANDARD_REGISTRY)
    assert res.ok and res.plan is not None
    assert res.plan.opts.expect_version == 42
    assert len(res.plan.ops) == 4
    assert res.plan.ops[0].args == ("A/B Test fertig",)
    assert res.plan.ops[1].args == ("Ergebnis auswerten",)
    assert res.plan.ops[1].kwargs == {"prio": "high", "ref": SlotRef(1)}
    assert res.plan.ops[2].args == (3,)
    assert res.plan.ops[3].args == ("Batch durch",)
    assert res.plan.ops[3].kwargs == {"ref": SlotRef(1)}


def test_encoding_colons_newlines_tabs_and_single_decode():
    r1 = compile_program(b"task/add/Call%2014:00", STANDARD_REGISTRY)
    assert r1.ok and r1.plan.ops[0].args == ("Call 14:00",)

    r2 = compile_program(b"note/add/A%2F--%2FB", STANDARD_REGISTRY)
    assert r2.ok and r2.plan.ops[0].args == ("A/--/B",)

    r3 = compile_program(b"note/add/%252F", STANDARD_REGISTRY)
    assert r3.ok and r3.plan.ops[0].args == ("%2F",)

    r4 = compile_program(b"note/add/A%0A%09B", STANDARD_REGISTRY)
    assert r4.ok and r4.plan.ops[0].args == ("A\n\tB",)

    r5 = compile_program(b"note/add/snake_case_literal", STANDARD_REGISTRY)
    assert r5.ok and r5.plan.ops[0].args == ("snake_case_literal",)

    # Positional values take precedence over option syntax and @refs
    r6 = compile_program(b"task/add/prio=high", STANDARD_REGISTRY)
    assert r6.ok and r6.plan.ops[0].args == ("prio=high",) and r6.plan.ops[0].kwargs == {}

    r7 = compile_program(b"note/add/@1", STANDARD_REGISTRY)
    assert r7.ok and r7.plan.ops[0].args == ("@1",)

    r8 = compile_program(b"task/add/Ship/due=2026-12-31/ref=note.12", STANDARD_REGISTRY)
    assert r8.ok and r8.plan.ops[0].kwargs == {"due": "2026-12-31", "ref": LiteralRef("note", 12)}


@pytest.mark.parametrize(
    ("raw_prog", "expected_code", "expected_status"),
    [
        (b"", "BAD_GRAMMAR", 400),
        (b"opt/dry_run", "EMPTY_BATCH", 400),
        (b"/note/add/hi", "BAD_GRAMMAR", 400),
        (b"note/add/hi/", "BAD_GRAMMAR", 400),
        (b"note//add/hi", "BAD_GRAMMAR", 400),
        (b"--/note/add/hi", "BAD_GRAMMAR", 400),
        (b"note/add/hi/--", "BAD_GRAMMAR", 400),
        (b"note/add/hi/--/--/task/read/1", "BAD_GRAMMAR", 400),
        (b"note", "BAD_GRAMMAR", 400),
        (b"Note/add/hi", "BAD_GRAMMAR", 400),
        (b"note/add/hello+world", "INVALID_ENCODING", 400),
        (b"note/add/hello world", "INVALID_ENCODING", 400),
        (b"note/add/hello\tworld", "INVALID_ENCODING", 400),
        (b"note/add/A%0D%0AB", "INVALID_ENCODING", 400),
        (b"note/add/A%00B", "INVALID_ENCODING", 400),
        (b"note/add/A%7FB", "INVALID_ENCODING", 400),
        (b"note/add/%2", "INVALID_ENCODING", 400),
        (b"note/add/%ZZ", "INVALID_ENCODING", 400),
        (b"note/add/%FF%FE", "INVALID_ENCODING", 400),
        (b"note/read/1%0A", "INVALID_ENCODING", 400),
        (b"note/add/.", "RESERVED_VALUE", 400),
        (b"note/add/..", "RESERVED_VALUE", 400),
        (b"note/add/%2D%2D", "RESERVED_VALUE", 400),
        (b"note/add/%2E", "RESERVED_VALUE", 400),
        (b"opt/expect/42/--/note/add/x", "INVALID_OPTION", 422),
        (b"opt/expect/v01/--/note/add/x", "INVALID_OPTION", 422),
        (b"opt/dry_run/--/opt/dry_run/--/note/add/x", "INVALID_OPTION", 422),
        (b"opt/view/full/--/note/add/x", "INVALID_OPTION", 422),
        (b"opt/bogus/--/note/add/x", "INVALID_OPTION", 422),
        (b"note/add/x/--/opt/dry_run", "INVALID_OPTION", 422),
        (b"mcp/demo/echo/hi", "EXTERNAL_UNSUPPORTED", 422),
        (b"exit/hook/run", "EXTERNAL_UNSUPPORTED", 422),
        (b"note/bogus/1", "UNKNOWN_OP", 422),
        (b"note/add", "MISSING_ARG", 422),
        (b"mem/set/status", "MISSING_ARG", 422),
        (b"task/add/hello/extra", "INVALID_PARAM", 422),
        (b"task/add/hello/prio=", "INVALID_PARAM", 422),
        (b"task/add/hello/foo=bar", "INVALID_PARAM", 422),
        (b"task/add/hello/prio=low/prio=high", "INVALID_PARAM", 422),
        (b"task/add/hello/prio=urgent", "INVALID_TYPE", 422),
        (b"task/add/hello/due=2026-02-30", "INVALID_TYPE", 422),
        (b"note/read/0", "INVALID_TYPE", 422),
        (b"note/read/9223372036854775808", "INVALID_TYPE", 422),
        (b"mem/set/BadKey/hello", "INVALID_TYPE", 422),
        (b"task/add/hello/ref=mem.1", "INVALID_TYPE", 422),
        (b"ticket/confirm/not_a_ticket", "INVALID_TYPE", 422),
        (b"task/done/@0", "BAD_REF", 422),
        (b"task/done/@1", "BAD_REF", 422),
        (b"note/add/a/--/task/done/@2", "BAD_REF", 422),
        (b"note/add/a/--/task/done/@1", "REF_TYPE", 422),
        (b"note/search/a/--/task/add/b/ref=@1", "REF_TYPE", 422),
        (b"mem/set/k/v/--/task/add/b/ref=@1", "REF_TYPE", 422),
        (b"note/stage_delete/1/--/task/add/b/ref=@1", "REF_TYPE", 422),
        (b"ticket/confirm/@1", "INVALID_TYPE", 422),
        (b"note/stage_delete/1/--/ticket/confirm/@1", "INVALID_TYPE", 422),
    ],
)
def test_static_diagnostics_matrix(raw_prog: bytes, expected_code: str, expected_status: int):
    res = compile_program(raw_prog, STANDARD_REGISTRY)
    assert not res.ok
    assert res.diagnostic is not None
    assert res.diagnostic.code == expected_code
    assert res.diagnostic.http_status == expected_status


def test_text_limit_too_many_ops_and_ticket_isolation():
    big = b"note/add/" + (b"a" * 1025)
    r_big = compile_program(big, STANDARD_REGISTRY, Limits(max_text_bytes=1024))
    assert not r_big.ok and r_big.diagnostic.code == "TEXT_LIMIT" and r_big.diagnostic.http_status == 422

    # Multi-byte UTF-8 boundary within 2,000 ASCII bytes: 1020 ASCII + 3 * %C3%BC = 1026 UTF-8 bytes > 1024
    utf8_big = b"note/add/" + (b"a" * 1020) + (b"%C3%BC" * 3)
    r_u = compile_program(utf8_big, STANDARD_REGISTRY, Limits(max_text_bytes=1024))
    assert not r_u.ok and r_u.diagnostic.code == "TEXT_LIMIT"

    # Over 2,000 ASCII bytes -> URI_TOO_LONG (P48)
    uri_big = b"note/add/" + (b"%C3%BC" * 513)
    r_uri = compile_program(uri_big, STANDARD_REGISTRY, Limits(max_text_bytes=1024))
    assert not r_uri.ok and r_uri.diagnostic.code == "URI_TOO_LONG" and r_uri.diagnostic.http_status == 414

    # 11 ops > max_batch_ops=10
    eleven = b"/--/".join([b"note/add/x"] * 11)
    r_many = compile_program(eleven, STANDARD_REGISTRY, Limits(max_batch_ops=10))
    assert not r_many.ok and r_many.diagnostic.code == "TOO_MANY_OPS"

    # Ticket isolation with lenient or second op
    tid = generate_ticket().encode("ascii")
    r_len = compile_program(b"opt/lenient/--/ticket/confirm/" + tid, STANDARD_REGISTRY)
    assert not r_len.ok and r_len.diagnostic.code == "TICKET_ISOLATION"

    r_two = compile_program(b"note/add/x/--/ticket/cancel/" + tid, STANDARD_REGISTRY)
    assert not r_two.ok and r_two.diagnostic.code == "TICKET_ISOLATION"

    # Valid standalone ticket confirm with opt/expect
    r_ok = compile_program(b"opt/expect/v5/--/ticket/confirm/" + tid, STANDARD_REGISTRY)
    assert r_ok.ok and r_ok.plan.opts.expect_version == 5
