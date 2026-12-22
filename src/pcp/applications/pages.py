"""Project local applications through the standard PCP action and rendering pipeline."""

from __future__ import annotations

import json

from pcp.applications.manifest import operation_program
from pcp.storage import epoch_to_iso
from pcp.v05.projection import (
    ActionCandidate,
    ProjectedPage,
    _collect_minted_tokens,
    _command_signatures,
    _format_limits_line,
    batch_rows,
    build_diagnostic_page,
    compile_and_bind_actions,
    error_rows,
    receipt_rows,
)


def _values(data: dict) -> list[str]:
    return [f"{key} | {json.dumps(value, ensure_ascii=False)}" for key, value in data.items()]


def build_entry_page(*, snap, **kwargs):
    result = snap.app_result
    rows = _values(result.data) if result.data is not None else [f"RESULT: ERROR | CODE: {result.code}"]
    return page(ws=snap.workspace, rows=rows, status=result.http_status, **kwargs)


def build_help_page(*, grant, snap, **kwargs):
    rows = [
        f"APPLICATION: {grant.application.name} {grant.application.version} | INTERFACE: 0.1",
        "GET: /n/{nonce}/b/{program} | Join operations with /--/ | Percent-encode each value once.",
        "Use a fresh 16-character base64url nonce for each new request.",
    ]
    if grant.is_writable:
        rows.extend(
            [
                "PREVIEW: opt/dry_run/--/{program} | Guard a write with opt/expect/{STATE}/--/{program}.",
                "GET: /receipt/{nonce} | Retry the same write URL to check its receipt.",
            ]
        )
        if snap.workspace.expect_policy != "off":
            rows.append(
                f"WRITES REQUIRE: opt/expect/v{snap.workspace.version}/--/{{program}} at the current STATE."
            )
    if "core.programs" in grant.module_set:
        rows.append("GET: /p/put/{nonce}/{base64url(program)} | /p/{short} | /p/{short}/run")
    for spec in grant.allowed_registry().all_specs():
        args = "".join(f"/{{{p.name}}}" for p in spec.positionals)
        rows.append(f"{spec.access.upper()} {spec.op}{args} | {spec.summary}")
    return page(ws=snap.workspace, grant=grant, rows=rows, suffix="Help", **kwargs)


def build_receipt_page(*, snap, rec, live_ticket, **kwargs):
    return page(ws=snap.workspace, rows=receipt_rows(rec, snap.workspace), suffix="Receipt", **kwargs)


def build_batch_page(*, outcome, **kwargs):
    if outcome.snapshot is None:
        return build_diagnostic_page(
            code=outcome.code,
            http_status=outcome.http_status,
            **{k: kwargs[k] for k in ("now_ts", "settings", "reader_mode")},
        )
    ws = outcome.snapshot.workspace
    if outcome.result == "ERROR":
        return page(
            ws=ws, rows=error_rows(outcome, ws.version), suffix="Error", status=outcome.http_status, **kwargs
        )
    rows = batch_rows(outcome, ws)
    for slot in outcome.slots:
        if slot.data is not None:
            rows.extend(f"@{slot.slot} {line}" for line in _values(slot.data))
    if outcome.dry_run_plan:
        for op in outcome.dry_run_plan.ops:
            rows.append(f"@{op.slot} PLAN | {op.op} | EFFECT: {op.access.upper()}")
        if outcome.expect_required_by:
            rows.append(f"EXPECT_REQUIRED_BY: {outcome.expect_required_by}")
    return page(
        ws=outcome.snapshot.workspace, rows=rows, suffix="Batch", receipt=outcome.receipt_nonce, **kwargs
    )


def page(
    *, ws, grant, rows, base_b, settings, now_ts, token_fn, reader_mode, suffix="", status=200, receipt=None
):
    manifest = grant.application.manifest
    actions = []
    if receipt:
        actions.append(
            ActionCandidate("RECEIPT", "Read receipt", "READ", route=f"/receipt/{receipt}", priority=1)
        )
    for index, a in enumerate(manifest.actions):
        program, op = operation_program(manifest.registry, a["operation"], a.get("inputs", {}))
        if op.access == "write" and ws.expect_policy != "off":
            program = f"opt/expect/v{ws.version}/--/{program}"
        actions.append(
            ActionCandidate(
                a["key"], a["caption"], op.access.upper(), program=program, priority=2, rule_order=index
            )
        )
    actions.extend(
        [
            ActionCandidate(
                "ENTRY" if suffix else "REFRESH", manifest.title, "READ", route="", required=True, priority=2
            ),
            ActionCandidate(
                "HELP", "Read command reference", "READ", route="/help", seeded=False, required=True
            ),
        ]
    )
    primary, more, nonces = compile_and_bind_actions(
        actions,
        base_b=base_b,
        grant=grant,
        settings=settings,
        token_fn=token_fn,
        reader_mode=reader_mode,
        include_nonces=True,
    )
    return ProjectedPage(
        title=manifest.title + (f" / {suffix}" if suffix else ""),
        http_status=status,
        version=ws.version,
        utc=epoch_to_iso(now_ts),
        coverage="COMPLETE",
        scope=manifest.name,
        modules=grant.modules,
        limits_line=_format_limits_line(settings, ws, grant),
        rows=tuple(rows),
        next_actions=primary,
        more_actions=more,
        command_signatures=_command_signatures(grant),
        show_commands=True,
        nonce_suggestions=nonces,
        minted_g_tokens=_collect_minted_tokens(primary, more),
    )
