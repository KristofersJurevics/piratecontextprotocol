"""HTML and Markdown renderers for PCP 0.4 / NBL 0.1 (§5, §7.2, §8.2, §12, §13, H14, H23)."""

from __future__ import annotations

import html
import re
from typing import Any
from urllib.parse import urlsplit

from pcp import NBL_VERSION, PCP_LEGACY_VERSION
from pcp.config import Settings
from pcp.handover import READER_NOTICE, encode_handover_path, generate_handover_token
from pcp.identifiers import generate_nonce_suggestions, generate_seed
from pcp.nbl.registry import STANDARD_REGISTRY
from pcp.nbl.types import LiteralRef, SlotRef, SlotResult
from pcp.negotiate import MARKDOWN_MEDIA
from pcp.policy import ticket_guard
from pcp.storage import (
    BatchExecutionOutcome,
    BoardRecord,
    GrantRecord,
    MemoryRecord,
    NoteRecord,
    ReceiptRecord,
    TaskRecord,
    WorkspaceRecord,
    WorkspaceSnapshot,
    epoch_to_iso,
)

BACKTICK_RUN_RE = re.compile(r"`+")


def make_safe_markdown_fence(text: str) -> str:
    """Return a backtick fence strictly longer than any contiguous backtick run in `text` (§5.2, H14)."""
    longest = 0
    for match in BACKTICK_RUN_RE.finditer(text):
        n = len(match.group(0))
        if n > longest:
            longest = n
    return "`" * max(3, longest + 1)


def _seeded_url(base_b: str, subroute: str = "") -> str:
    seed = generate_seed()
    cleaned = subroute.lstrip("/")
    if cleaned:
        return f"{base_b}/s/{seed}/{cleaned}"
    return f"{base_b}/s/{seed}"


def _format_ref(ref_type: str | None, ref_id: int | None, ref_deleted: bool) -> str:
    if not ref_type or ref_id is None:
        return ""
    suffix = " (DELETED)" if ref_deleted else ""
    return f" ref={ref_type}.{ref_id}{suffix}"


def _format_slot_line(sr: SlotResult) -> str:
    parts = [f"@{sr.slot} {sr.status}", sr.op]
    if sr.target:
        parts.append(sr.target)
    if sr.code:
        parts.append(sr.code)
    for k, v in sr.meta.items():
        parts.append(f"{k}={v}")
    return " | ".join(parts)


def _format_header_lines(
    grant: GrantRecord,
    ws: WorkspaceRecord,
    settings: Settings,
    now_utc: str,
) -> list[str]:
    mods = grant.modules
    has_batch = "nbl.batch" in grant.module_set
    proto_line = (
        f"PCP: {PCP_LEGACY_VERSION} | NBL: {NBL_VERSION}" if has_batch else f"PCP: {PCP_LEGACY_VERSION}"
    )
    lines = [
        proto_line,
        f"MODULES: {' '.join(mods)}",
        (
            f"LIMITS: max_url_bytes={settings.max_url_bytes} "
            f"max_batch_ops={settings.max_batch_ops} "
            f"max_text_bytes={settings.max_text_bytes} "
            f"confirm_ttl={settings.confirm_ttl_seconds} expect_policy={ws.expect_policy}"
        ),
        f"STATE: v{ws.version} | UTC: {now_utc}",
    ]
    if ws.project:
        lines.append(f"PROJECT: {ws.project}")
    return lines


def _snapshot_data_text(snap: WorkspaceSnapshot) -> str:
    """Format snapshot records as isolated user data (never control lines, §5.2, H14)."""
    lines: list[str] = []
    if snap.notes:
        lines.append("NOTES:")
        for n in snap.notes:
            lines.append(f"[note.{n.id} rev={n.revision}] {n.content}")
    else:
        lines.append("NOTES: (none)")

    lines.append("")
    if snap.tasks:
        lines.append("TASKS:")
        for t in snap.tasks:
            due = f" due={t.due}" if t.due else ""
            ref = _format_ref(t.ref_type, t.ref_id, t.ref_deleted)
            lines.append(f"[task.{t.id} {t.status} prio={t.prio}{due}{ref}] {t.title}")
    else:
        lines.append("TASKS: (none)")

    lines.append("")
    if snap.board:
        lines.append("BOARD:")
        for b in snap.board:
            parent = f" parent=dd.{b.parent_id}" if b.parent_id else ""
            ref = _format_ref(b.ref_type, b.ref_id, b.ref_deleted)
            lines.append(f"[dd.{b.id} {b.status}{parent}{ref}] {b.content}")
    else:
        lines.append("BOARD: (none)")

    if snap.memory:
        lines.append("")
        lines.append("MEMORY:")
        for m in snap.memory:
            lines.append(f"[mem.{m.key} rev={m.revision}] {m.content}")

    return "\n".join(lines)


def _split_url(url: str) -> tuple[str, str]:
    parsed = urlsplit(url)
    origin = f"{parsed.scheme}://{parsed.netloc}" if parsed.scheme and parsed.netloc else ""
    return origin, parsed.path


def _strip_origin(text: str) -> str:
    """Remove scheme://host prefix from template/route lines in Reader mode (AP 1: zero http in body)."""
    return re.sub(r"https?://[^/\s]+", "", text)


def _strip_route_origins(text: str) -> str:
    """AP 1 reader scope: only generated route lines (GET ...) lose their scheme://host.

    User data (H14: headings, URLs, HTML, line breaks) passes through unchanged.
    """
    return "\n".join(_strip_origin(line) if line.startswith("GET ") else line for line in text.splitlines())


def _render_document(
    *,
    media: str,
    title: str,
    control_lines: list[str],
    data_blocks: list[tuple[str, str]],
    nav_links: list[tuple[str, str]],
    templates: list[tuple[str, str]] | None = None,
    view_mode: str = "operator",
    handover_links: bool = False,
    minted_tokens: list[str] | None = None,
) -> str:
    """Render equivalent HTML or Markdown preserving strict data isolation (§5.2, H14, H23, AP 1–2)."""
    reader = view_mode == "reader"
    handover_entries: list[tuple[str, str]] = []

    if reader:
        # AP 1 scope: strip origins only on generated route lines (GET ...).
        # User data (H14: URLs inside notes) passes through unchanged.
        data_blocks = [(h, _strip_route_origins(txt)) for h, txt in data_blocks]
        if templates:
            templates = [(lbl, _strip_origin(tpl)) for lbl, tpl in templates]

    if media == MARKDOWN_MEDIA:
        sections: list[str] = [f"# {title}"]
        if control_lines:
            sections.append("\n".join(control_lines))
        if reader:
            sections.append(READER_NOTICE)
        for heading, text in data_blocks:
            fence = make_safe_markdown_fence(text)
            sections.append(f"## {heading}\n{fence}text\n{text}\n{fence}")
        if templates:
            tpl_body = "\n".join(f"{label}: {tpl}" for label, tpl in templates)
            fence = make_safe_markdown_fence(tpl_body)
            sections.append(f"## Action Templates\n{fence}text\n{tpl_body}\n{fence}")
        if nav_links:
            nav_lines = ["## Navigation"]
            for label, url in nav_links:
                origin, path = _split_url(url)
                op_tok = encode_handover_path(path)
                if reader:
                    nav_lines.append(f"- {label} \u2192 op={op_tok}")
                elif handover_links and path.startswith("/pcp/") and origin:
                    tok = generate_handover_token()
                    if minted_tokens is not None:
                        minted_tokens.append(tok)
                    handover_entries.append((label, f"{origin}/g/{tok}/{op_tok}"))
                else:
                    nav_lines.append(f"- {label}: {url}")
            sections.append("\n".join(nav_lines))
            if handover_entries:
                sections.append("## Handover")
                sections.append("Opening a WRITE handover URL executes the operation.")
                for h_label, h_url in handover_entries:
                    warn = " — executes on open (WRITE)" if "WRITE" in h_label else ""
                    sections.append(f"- {h_label} (copy for handover: `{h_url}`){warn}")
        return "\n\n".join(sections) + "\n"

    # Minimal semantic HTML (§5.2, H14, H23, AP 1–2)
    esc_title = html.escape(title, quote=True)
    parts: list[str] = [
        "<!doctype html>",
        f'<html lang="en"><head><meta charset="utf-8"><title>{esc_title}</title></head>',
        "<body><main><article>",
        f"<h1>{esc_title}</h1>",
    ]
    if control_lines:
        ctrl_html = "<br>\n".join(html.escape(line, quote=False) for line in control_lines)
        parts.append(f"<p>{ctrl_html}</p>")
    if reader:
        parts.append(f"<p>{html.escape(READER_NOTICE, quote=True)}</p>")

    for heading, text in data_blocks:
        parts.append(f"<h2>{html.escape(heading, quote=True)}</h2>")
        parts.append(f"<pre>{html.escape(text, quote=True)}</pre>")

    if templates:
        tpl_text = "\n".join(f"{label}: {tpl}" for label, tpl in templates)
        parts.append("<h2>Action Templates</h2>")
        parts.append(f"<pre>{html.escape(tpl_text, quote=True)}</pre>")

    if nav_links:
        parts.append("<h2>Navigation</h2>")
        parts.append("<ul>")
        for label, url in nav_links:
            esc_label = html.escape(label, quote=False)
            origin, path = _split_url(url)
            op_tok = encode_handover_path(path)
            if reader:
                parts.append(f"<li>{esc_label} \u2192 <code>op={html.escape(op_tok, quote=True)}</code></li>")
            else:
                esc_href = html.escape(url, quote=True)
                esc_url_text = html.escape(url, quote=False)
                if handover_links and path.startswith("/pcp/") and origin:
                    tok = generate_handover_token()
                    if minted_tokens is not None:
                        minted_tokens.append(tok)
                    handover_entries.append((label, f"{origin}/g/{tok}/{op_tok}"))
                parts.append(f'<li>{esc_label}: <a href="{esc_href}">{esc_url_text}</a></li>')
        parts.append("</ul>")

    if handover_entries:
        parts.append("<h2>Handover</h2>")
        parts.append("<p>Opening a WRITE handover URL executes the operation.</p>")
        parts.append("<ul>")
        for h_label, h_url in handover_entries:
            warn = " — executes on open (WRITE)" if "WRITE" in h_label else ""
            parts.append(
                f"<li>{html.escape(h_label, quote=False)} — copy for handover: "
                f"<code>{html.escape(h_url, quote=True)}</code>{html.escape(warn, quote=False)}</li>"
            )
        parts.append("</ul>")

    parts.append("</article></main></body></html>\n")
    return "\n".join(parts)


# ── View Renderers ──────────────────────────────────────────────────────


def render_entry(
    *,
    media: str,
    base_b: str,
    grant: GrantRecord,
    snap: WorkspaceSnapshot,
    settings: Settings,
    now_ts: float,
    view_mode: str = "operator",
    minted_tokens: list[str] | None = None,
) -> str:
    now_utc = epoch_to_iso(now_ts)
    ws = snap.workspace
    has_write = "core.write" in grant.module_set and "nbl.batch" in grant.module_set
    control = _format_header_lines(grant, ws, settings, now_utc)
    if has_write:
        nonces = generate_nonce_suggestions(3)
        control.append(f"NONCES: {' '.join(nonces)}")

    nav: list[tuple[str, str]] = [
        ("LIST_NOTES", _seeded_url(base_b, "list/notes")),
        ("LIST_TASKS", _seeded_url(base_b, "list/tasks")),
        ("LIST_BOARD", _seeded_url(base_b, "list/board")),
    ]
    for n in snap.notes[:2]:
        nav.append((f"READ_NOTE_{n.id}", _seeded_url(base_b, f"read/note/{n.id}")))
    for t in [t for t in snap.tasks if t.status == "OPEN"][:2]:
        nav.append((f"READ_TASK_{t.id}", _seeded_url(base_b, f"read/task/{t.id}")))
    for b in [b for b in snap.board if b.status == "OPEN"][:1]:
        nav.append((f"READ_DD_{b.id}", _seeded_url(base_b, f"read/dd/{b.id}")))
    nav.append(("REFRESH", _seeded_url(base_b)))
    nav.append(("HELP", f"{base_b}/help"))

    templates: list[tuple[str, str]] | None = None
    if "nbl.batch" in grant.module_set:
        templates = [
            ("BATCH", f"{base_b}/n/{{nonce}}/b/{{program}}"),
            ("BATCH_ALIAS", f"{base_b}/n/{{nonce}}/batch/{{program}}"),
            ("RECEIPT", f"{base_b}/receipt/{{nonce}}"),
        ]

    return _render_document(
        media=media,
        title=ws.name,
        control_lines=control,
        data_blocks=[("Workspace Snapshot", _snapshot_data_text(snap))],
        nav_links=nav,
        templates=templates,
        view_mode=view_mode,
        handover_links=settings.handover_links,
        minted_tokens=minted_tokens,
    )


def render_help(
    *,
    media: str,
    base_b: str,
    grant: GrantRecord,
    snap: WorkspaceSnapshot,
    settings: Settings,
    now_ts: float,
    view_mode: str = "operator",
    minted_tokens: list[str] | None = None,
) -> str:
    now_utc = epoch_to_iso(now_ts)
    ws = snap.workspace
    has_write = "core.write" in grant.module_set and "nbl.batch" in grant.module_set
    control = _format_header_lines(grant, ws, settings, now_utc)
    if has_write:
        control.append(f"NONCES: {' '.join(generate_nonce_suggestions(3))}")

    route_lines = [
        f"GET {base_b}",
        f"GET {base_b}/s/{{seed}}",
        f"GET {base_b}/help",
        f"GET {base_b}/list/{{notes|tasks|board}}[/before/{{id}}]",
        f"GET {base_b}/read/{{note|task|dd}}/{{id}}",
        f"GET {base_b}/receipt/{{nonce}}",
    ]
    if "nbl.batch" in grant.module_set:
        route_lines.append(f"GET {base_b}/n/{{nonce}}/b/{{program}}")
        route_lines.append(f"GET {base_b}/n/{{nonce}}/batch/{{program}}")

    proto_lines = [
        "TRANSPORT: GET (GET/HEAD only, no request bodies)",
        "READ_ROUTE: {base}/s/{seed}/...",
        "BATCH_ROUTE: {base}/n/{nonce}/b/{program} (reads and writes; alias /batch/)",
        "BATCH_SEPARATOR: /--/",
        "EFFECT: the batch route alone does not determine the effect — the validated operations do.",
        "NONCE: 16-char [A-Za-z0-9_-], client-chosen or server-suggested, no time expiry",
        "REPLAY: same program + same nonce -> ALREADY_APPLIED; different program + used nonce -> 409 NONCE_REUSE",
        "TICKETS: confirm_ttl=60 applies to ticket/confirm and ticket/cancel only",
    ]

    reg = STANDARD_REGISTRY.filter_by_modules(grant.module_set)
    op_lines: list[str] = []
    if "nbl.batch" in grant.module_set and reg.all_specs():
        op_lines.append("DIRECTIVES (precede ops, separated by /--/):")
        op_lines.append("  opt/expect/v<N> | opt/dry_run | opt/lenient | opt/view/receipt")
        op_lines.append("")
        op_lines.append("OPERATIONS:")
        for spec in reg.all_specs():
            op_lines.append(
                f"  {spec.signature_text} -> {spec.returns} "
                f"(module={spec.module}, access={spec.access}, effect={spec.effect})"
            )
        op_lines.append("")
        op_lines.append(
            "ENCODING: Percent-encode spaces as %20, / as %2F, # as %23, ? as %3F, % as %25. Literal _ stays _."
        )
        op_lines.append(
            "TICKETS: ticket/confirm and ticket/cancel must be the sole op (no opt/lenient), literal ticket value."
        )
        op_lines.append(
            "NONCES: any 16-char [A-Za-z0-9_-] token is valid; the NONCES above are fresh suggestions. Nonces never expire by time: replaying the same program -> ALREADY_APPLIED; reusing a nonce for a different program -> 409 NONCE_REUSE. confirm_ttl=60 applies to tickets only."
        )
    else:
        op_lines.append("Read-only grant: no NBL batch operations enabled.")

    nav = [
        ("ENTRY", _seeded_url(base_b)),
        ("LIST_NOTES", _seeded_url(base_b, "list/notes")),
        ("LIST_TASKS", _seeded_url(base_b, "list/tasks")),
        ("LIST_BOARD", _seeded_url(base_b, "list/board")),
        ("REFRESH", _seeded_url(base_b, "help")),
    ]
    return _render_document(
        media=media,
        title=f"{ws.name} — Help",
        control_lines=control,
        data_blocks=[
            ("Protocol Header", "\n".join(proto_lines)),
            ("Enabled Routes", "\n".join(route_lines)),
            ("NBL 0.1 Operations & Contracts", "\n".join(op_lines)),
        ],
        nav_links=nav,
        view_mode=view_mode,
        handover_links=settings.handover_links,
        minted_tokens=minted_tokens,
    )


def render_list(
    *,
    media: str,
    base_b: str,
    grant: GrantRecord,
    ws: WorkspaceRecord,
    collection: str,
    items: list[Any],
    next_before_id: int | None,
    settings: Settings,
    now_ts: float,
    view_mode: str = "operator",
    minted_tokens: list[str] | None = None,
) -> str:
    now_utc = epoch_to_iso(now_ts)
    control = [
        f"RESULT: OK | CODE: LIST_OK | COLLECTION: {collection} | COUNT: {len(items)} | MORE: {'true' if next_before_id else 'false'}",
        f"STATE: v{ws.version} | UTC: {now_utc}",
    ]
    data_lines: list[str] = []
    nav: list[tuple[str, str]] = []

    if collection == "notes":
        for n in items:
            assert isinstance(n, NoteRecord)
            data_lines.append(f"[note.{n.id} rev={n.revision} created={n.created_at}] {n.content}")
            nav.append((f"READ_NOTE_{n.id}", _seeded_url(base_b, f"read/note/{n.id}")))
    elif collection == "tasks":
        for t in items:
            assert isinstance(t, TaskRecord)
            due = f" due={t.due}" if t.due else ""
            ref = _format_ref(t.ref_type, t.ref_id, t.ref_deleted)
            data_lines.append(f"[task.{t.id} {t.status} prio={t.prio}{due}{ref}] {t.title}")
            nav.append((f"READ_TASK_{t.id}", _seeded_url(base_b, f"read/task/{t.id}")))
    elif collection == "board":
        for b in items:
            assert isinstance(b, BoardRecord)
            parent = f" parent=dd.{b.parent_id}" if b.parent_id else ""
            ref = _format_ref(b.ref_type, b.ref_id, b.ref_deleted)
            data_lines.append(f"[dd.{b.id} {b.status}{parent}{ref}] {b.content}")
            nav.append((f"READ_DD_{b.id}", _seeded_url(base_b, f"read/dd/{b.id}")))

    if not data_lines:
        data_lines.append("(empty)")

    if next_before_id is not None:
        nav.append(("NEXT_PAGE", _seeded_url(base_b, f"list/{collection}/before/{next_before_id}")))
    nav.append(("REFRESH", _seeded_url(base_b, f"list/{collection}")))
    nav.append(("ENTRY", _seeded_url(base_b)))
    nav.append(("HELP", f"{base_b}/help"))

    return _render_document(
        media=media,
        title=f"{ws.name} — {collection}",
        control_lines=control,
        data_blocks=[(f"Items ({collection})", "\n".join(data_lines))],
        nav_links=nav,
        view_mode=view_mode,
        handover_links=settings.handover_links,
        minted_tokens=minted_tokens,
    )


def render_object(
    *,
    media: str,
    base_b: str,
    grant: GrantRecord,
    ws: WorkspaceRecord,
    obj_type: str,
    obj: Any,
    settings: Settings,
    now_ts: float,
    view_mode: str = "operator",
    minted_tokens: list[str] | None = None,
) -> str:
    now_utc = epoch_to_iso(now_ts)
    nav: list[tuple[str, str]] = []
    templates: list[tuple[str, str]] | None = None
    has_write = "core.write" in grant.module_set and "nbl.batch" in grant.module_set

    if obj_type == "note":
        assert isinstance(obj, NoteRecord)
        control = [
            f"RESULT: OK | CODE: NOTE_READ | TARGET: note.{obj.id} | REV: {obj.revision}",
            f"STATE: v{ws.version} | UTC: {now_utc}",
        ]
        data_text = f"ID: note.{obj.id}\nREVISION: {obj.revision}\nCREATED: {obj.created_at}\n\n{obj.content}"
        nav.append(("LIST_NOTES", _seeded_url(base_b, "list/notes")))
        if has_write and "std.note" in grant.module_set:
            templates = [("STAGE_DELETE", f"{base_b}/n/{{nonce}}/b/note/stage_delete/{obj.id}")]
    elif obj_type == "task":
        assert isinstance(obj, TaskRecord)
        control = [
            f"RESULT: OK | CODE: TASK_READ | TARGET: task.{obj.id} | STATUS: {obj.status}",
            f"STATE: v{ws.version} | UTC: {now_utc}",
        ]
        ref_line = _format_ref(obj.ref_type, obj.ref_id, obj.ref_deleted).strip() or "none"
        data_text = (
            f"ID: task.{obj.id}\nSTATUS: {obj.status}\nPRIO: {obj.prio}\n"
            f"DUE: {obj.due or 'none'}\nREF: {ref_line}\nCREATED: {obj.created_at}\n"
            + (f"COMPLETED: {obj.completed_at}\n" if obj.completed_at else "")
            + f"\n{obj.title}"
        )
        if obj.ref_type and obj.ref_id is not None and not obj.ref_deleted:
            nav.append(
                (
                    f"READ_REF_{obj.ref_type.upper()}_{obj.ref_id}",
                    _seeded_url(base_b, f"read/{obj.ref_type}/{obj.ref_id}"),
                )
            )
        nav.append(("LIST_TASKS", _seeded_url(base_b, "list/tasks")))
        if has_write and "std.task" in grant.module_set and obj.status == "OPEN":
            templates = [("COMPLETE_TASK", f"{base_b}/n/{{nonce}}/b/task/done/{obj.id}")]
    else:
        assert isinstance(obj, BoardRecord)
        control = [
            f"RESULT: OK | CODE: DD_READ | TARGET: dd.{obj.id} | STATUS: {obj.status}",
            f"STATE: v{ws.version} | UTC: {now_utc}",
        ]
        ref_line = _format_ref(obj.ref_type, obj.ref_id, obj.ref_deleted).strip() or "none"
        data_text = (
            f"ID: dd.{obj.id}\nSTATUS: {obj.status}\n"
            f"PARENT: {f'dd.{obj.parent_id}' if obj.parent_id else 'none'}\n"
            f"REF: {ref_line}\nCREATED: {obj.created_at}\n"
            + (f"CLAIMED: {obj.claimed_at}\n" if obj.claimed_at else "")
            + f"\n{obj.content}"
        )
        if obj.parent_id is not None:
            nav.append((f"READ_PARENT_DD_{obj.parent_id}", _seeded_url(base_b, f"read/dd/{obj.parent_id}")))
        if obj.ref_type and obj.ref_id is not None and not obj.ref_deleted:
            nav.append(
                (
                    f"READ_REF_{obj.ref_type.upper()}_{obj.ref_id}",
                    _seeded_url(base_b, f"read/{obj.ref_type}/{obj.ref_id}"),
                )
            )
        nav.append(("LIST_BOARD", _seeded_url(base_b, "list/board")))
        if has_write and "std.board" in grant.module_set:
            templates = []
            if obj.status == "OPEN":
                templates.append(("CLAIM_POST", f"{base_b}/n/{{nonce}}/b/dd/claim/{obj.id}"))
            templates.append(("REPLY_POST", f"{base_b}/n/{{nonce}}/b/dd/reply/{obj.id}/{{text}}"))

    nav.append(("REFRESH", _seeded_url(base_b, f"read/{obj_type}/{obj.id}")))
    nav.append(("ENTRY", _seeded_url(base_b)))
    return _render_document(
        media=media,
        title=f"{obj_type}.{obj.id}",
        control_lines=control,
        data_blocks=[(f"Object Data ({obj_type}.{obj.id})", data_text)],
        nav_links=nav,
        templates=templates,
        view_mode=view_mode,
        handover_links=settings.handover_links,
        minted_tokens=minted_tokens,
    )


def render_receipt_view(
    *,
    media: str,
    base_b: str,
    grant: GrantRecord,
    snap: WorkspaceSnapshot,
    rec: ReceiptRecord,
    settings: Settings,
    view_mode: str = "operator",
    minted_tokens: list[str] | None = None,
) -> str:
    ws = snap.workspace
    has_write = "core.write" in grant.module_set and "nbl.batch" in grant.module_set
    control = [
        f"RESULT: {rec.result} | CODE: {rec.code} | MODE: {rec.mode} | OPS: {rec.ok_count}/{rec.total_count}",
        f"EXECUTED_STATE: v{rec.executed_state} | CURRENT_STATE: v{ws.version} | AT: {rec.at_utc}",
    ]
    for sr in rec.slots:
        control.append(_format_slot_line(sr))
    if has_write:
        control.append(f"NONCES: {' '.join(generate_nonce_suggestions(3))}")

    nav = [
        ("REFRESH_RECEIPT", _seeded_url(base_b, f"receipt/{rec.nonce}")),
        ("ENTRY", _seeded_url(base_b)),
        ("HELP", f"{base_b}/help"),
    ]
    return _render_document(
        media=media,
        title=f"Receipt {rec.nonce}",
        control_lines=control,
        data_blocks=[("Workspace Snapshot", _snapshot_data_text(snap))],
        nav_links=nav,
        view_mode=view_mode,
        handover_links=settings.handover_links,
        minted_tokens=minted_tokens,
    )


def render_batch_outcome(
    *,
    media: str,
    base_b: str,
    grant: GrantRecord,
    nonce: str,
    outcome: BatchExecutionOutcome,
    settings: Settings,
    view_mode: str = "operator",
    minted_tokens: list[str] | None = None,
) -> str:
    has_write = "core.write" in grant.module_set and "nbl.batch" in grant.module_set

    if outcome.result == "ERROR" and outcome.mode is None:
        return render_diagnostic(
            media=media,
            code=outcome.code,
            slot=outcome.error_slot,
            current_state=outcome.current_state,
            expected_version=outcome.expected_version,
            message=(
                f"EXPECT_POLICY: {outcome.snapshot.workspace.expect_policy} | REQUIRED_BY: {outcome.expect_required_by}"
                if outcome.expect_required_by and outcome.snapshot
                else ""
            ),
            base_b=base_b,
            view_mode=view_mode,
            handover_links=settings.handover_links,
            minted_tokens=minted_tokens,
        )

    header_parts = [f"RESULT: {outcome.result}", f"CODE: {outcome.code}"]
    if outcome.original_code:
        header_parts.append(f"ORIGINAL_CODE: {outcome.original_code}")
    if outcome.mode:
        header_parts.append(f"MODE: {outcome.mode}")
    if outcome.total_count:
        header_parts.append(f"OPS: {outcome.ok_count}/{outcome.total_count}")
    if outcome.error_slot is not None:
        header_parts.append(f"SLOT: {outcome.error_slot}")

    state_parts: list[str] = []
    if outcome.executed_state is not None:
        state_parts.append(f"EXECUTED_STATE: v{outcome.executed_state}")
    if outcome.current_state is not None:
        state_parts.append(f"CURRENT_STATE: v{outcome.current_state}")
    if outcome.at_utc:
        state_parts.append(f"AT: {outcome.at_utc}")

    control = [" | ".join(header_parts)]
    if state_parts:
        control.append(" | ".join(state_parts))

    for sr in outcome.slots:
        control.append(_format_slot_line(sr))

    if has_write and outcome.result in ("OK", "PARTIAL"):
        control.append(f"NONCES: {' '.join(generate_nonce_suggestions(3))}")

    data_blocks: list[tuple[str, str]] = []
    templates: list[tuple[str, str]] = []

    # Dry-run plan preview
    if outcome.dry_run_plan is not None:
        plan_lines = []
        if outcome.expect_required_by:
            plan_lines.append(f"EXPECT_REQUIRED_BY: {outcome.expect_required_by}")
        for op in outcome.dry_run_plan.ops:
            args_repr = ", ".join(f"@{a.slot}" if isinstance(a, SlotRef) else repr(a) for a in op.args)
            kw_repr = ", ".join(
                f"{k}={f'@{v.slot}' if isinstance(v, SlotRef) else (v.format() if isinstance(v, LiteralRef) else repr(v))}"
                for k, v in op.kwargs.items()
            )
            joined = ", ".join(p for p in (args_repr, kw_repr) if p)
            plan_lines.append(f"@{op.slot} {op.op}({joined}) -> {op.returns} [access={op.access}]")
        data_blocks.append(("Dry Run Plan", "\n".join(plan_lines)))

    # Isolated user-data blocks for first-run reads, searches, and staged delete previews
    for sr in outcome.slots:
        if sr.data is None:
            continue
        if sr.op == "note/read" and isinstance(sr.data, NoteRecord):
            data_blocks.append((f"Slot @{sr.slot} ({sr.target})", sr.data.content))
        elif sr.op == "task/read" and isinstance(sr.data, TaskRecord):
            ref = _format_ref(sr.data.ref_type, sr.data.ref_id, sr.data.ref_deleted)
            data_blocks.append(
                (
                    f"Slot @{sr.slot} ({sr.target})",
                    f"[{sr.data.status} prio={sr.data.prio}{ref}] {sr.data.title}",
                )
            )
        elif sr.op == "mem/read" and isinstance(sr.data, MemoryRecord):
            data_blocks.append((f"Slot @{sr.slot} ({sr.target} rev={sr.data.revision})", sr.data.content))
        elif sr.op == "dd/read" and isinstance(sr.data, BoardRecord):
            data_blocks.append((f"Slot @{sr.slot} ({sr.target} {sr.data.status})", sr.data.content))
        elif sr.op == "note/search" and isinstance(sr.data, list):
            if sr.data:
                lines = [f"[note.{n.id}] {n.content}" for n in sr.data]
            else:
                lines = ["(no matches)"]
            data_blocks.append((f"Slot @{sr.slot} Search Results", "\n".join(lines)))
        elif sr.op == "note/stage_delete" and isinstance(sr.data, dict):
            note: NoteRecord = sr.data["note"]
            tid = sr.data["ticket"]
            exp = sr.data["expires"]
            data_blocks.append(
                (
                    f"Slot @{sr.slot} Staged Delete Preview (note.{note.id})",
                    f"TICKET: {tid}\nTARGET: note.{note.id} (rev={note.revision})\nEXPIRES: {exp}\n\n{note.content}",
                )
            )
            if outcome.snapshot:
                for verb in ("confirm", "cancel"):
                    prefix = ticket_guard(outcome.snapshot.workspace, verb)
                    templates.append(
                        (f"{verb.upper()}_DELETE", f"{base_b}/n/{{nonce}}/b/{prefix}ticket/{verb}/{tid}")
                    )

    if outcome.snapshot is not None and not outcome.suppress_snapshot:
        data_blocks.append(("Workspace Snapshot", _snapshot_data_text(outcome.snapshot)))

    # REFRESH after a batch MUST point to a newly seeded read of the workspace or receipt — NEVER replay the mutation (§4.2)!
    # §16: Show RECEIPT link ONLY when a receipt row was actually persisted (NEVER for pure reads or dry_run!).
    nav: list[tuple[str, str]] = []
    if outcome.receipt_stored and outcome.receipt_nonce:
        nav.append(("RECEIPT", _seeded_url(base_b, f"receipt/{outcome.receipt_nonce}")))
    nav.append(("REFRESH", _seeded_url(base_b)))
    nav.append(("HELP", f"{base_b}/help"))

    return _render_document(
        media=media,
        title=f"Batch {outcome.code}",
        control_lines=control,
        data_blocks=data_blocks,
        nav_links=nav,
        templates=templates or None,
        view_mode=view_mode,
        handover_links=settings.handover_links,
        minted_tokens=minted_tokens,
    )


def render_diagnostic(
    *,
    media: str,
    code: str,
    slot: int | None = None,
    current_state: int | None = None,
    expected_version: int | None = None,
    message: str = "",
    base_b: str | None = None,
    view_mode: str = "operator",
    handover_links: bool = False,
    minted_tokens: list[str] | None = None,
) -> str:
    """Render compact PCP 0.4 §8.2 diagnostic record."""
    parts = ["RESULT: ERROR", f"CODE: {code}"]
    if slot is not None:
        parts.append(f"SLOT: {slot}")
    if expected_version is not None:
        parts.append(f"EXPECTED: v{expected_version}")
    if current_state is not None:
        parts.append(f"CURRENT_STATE: v{current_state}")
    control = [" | ".join(parts)]

    data_blocks = [("Diagnostic Detail", message)] if message else []
    nav: list[tuple[str, str]] = []
    if base_b:
        nav.append(("REFRESH", _seeded_url(base_b)))
        nav.append(("HELP", f"{base_b}/help"))

    return _render_document(
        media=media,
        title=f"Error {code}",
        control_lines=control,
        data_blocks=data_blocks,
        nav_links=nav,
        view_mode=view_mode,
        handover_links=handover_links,
        minted_tokens=minted_tokens,
    )
