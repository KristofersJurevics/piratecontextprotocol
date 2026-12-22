"""PCP 0.5 Basic Variant C HTML and Markdown serializers with Operator & Reader views (§§10.1, 10.2, 17.1, AP 1–2).

Operator view (interactive clients):
- Full <a href="ABS">LABEL</a> <span>ABS</span> for READ / PREVIEW, unlinked <code>ABS</code> for WRITE.
- When `action.handover_url` is set, appends copy-ready `/g/<token>/<b64>` marked `copy for handover`.

Reader view (non-interactive fetchers, AP 1):
- Identical semantic content (STATE, UTC, COVERAGE, SCOPE, evidence, actions with clear names),
  no absolute control URLs or links. Literal data stays intact.
- NEXT/MORE entries rendered as opaque tokens: `ACTION · Caption · ROLE → op=<base64url>`.
- Includes fixed notice line: `Action URLs are handed over by the operator on request.`
"""

from __future__ import annotations

import re
from html import escape

from pcp import NBL_VERSION, PCP_VERSION
from pcp.handover import READER_NOTICE
from pcp.negotiate import MARKDOWN_MEDIA
from pcp.v05.projection import BoundAction, ProjectedPage

BACKTICK_RUN_RE = re.compile(r"`+")


def _safe_fence(data: str) -> str:
    """Return a backtick fence strictly longer than any backtick run in `data` (matches cases/verify.py)."""
    longest = max((len(m.group(0)) for m in BACKTICK_RUN_RE.finditer(data)), default=0)
    return "`" * (3 + longest)


def _action_label(a: BoundAction) -> str:
    return f"{a.key} \u00b7 {a.caption} \u00b7 {a.role}"


def render_v05_html(page: ProjectedPage, *, view_mode: str = "operator") -> str:
    """Serialize a ProjectedPage to PCP 0.5 Basic HTML (Operator Variant C or Reader view)."""
    reader = view_mode == "reader"

    # Anonymous / unauthenticated error page (never emit private headers, §10.2)
    if not page.modules and page.version is None:
        data = "\n".join(page.evidence_lines())
        return "\n".join(
            [
                "<!doctype html>",
                '<html lang="en"><head><meta charset="utf-8">',
                f"<title>{escape(page.title, quote=True)}</title></head><body><main><article>",
                f"<h1>{escape(page.title, quote=True)}</h1>",
                f"<pre>{escape(data, quote=True)}</pre>",
                "</article></main></body></html>",
                "",
            ]
        )

    proto_line = (
        f"PCP: {PCP_VERSION} | NBL: {NBL_VERSION}" if "nbl.batch" in page.modules else f"PCP: {PCP_VERSION}"
    )
    state_line = (
        f"STATE: v{page.version} | UTC: {page.utc}" if page.version is not None else f"UTC: {page.utc}"
    )
    cov_line = f"COVERAGE: {page.coverage} | SCOPE: {page.scope}"
    data = "\n".join(page.evidence_lines())

    out: list[str] = [
        "<!doctype html>",
        '<html lang="en"><head><meta charset="utf-8">',
        f"<title>{escape(page.title, quote=True)}</title></head><body><main><article>",
        f"<h1>{escape(page.title, quote=True)}</h1>",
        f"<p>{escape(proto_line, quote=True)}</p>",
        f"<p>{escape(state_line, quote=True)}</p>",
        f"<p>{escape(cov_line, quote=True)}</p>",
        f"<pre>{escape(data, quote=True)}</pre>",
    ]

    if page.next_actions:
        out.append("<section><h2>NEXT</h2><ul>")
        for action in page.next_actions:
            out.append(_render_html_action(action, reader=reader))
        out.append("</ul></section>")

    if page.modules:
        out.append(f"<p>MODULES: {escape(' '.join(page.modules), quote=True)}</p>")
    out.append(f"<p>LIMITS: {escape(page.limits_line, quote=True)}</p>")

    if page.show_commands:
        out.append("<section><h2>COMMANDS</h2><ul>")
        if page.command_signatures:
            for sig in page.command_signatures:
                out.append(f"<li><code>{escape(sig, quote=True)}</code></li>")
        else:
            out.append("<li><code>(none)</code></li>")
        out.append("</ul></section>")

    if page.more_actions:
        out.append("<section><h2>MORE</h2><ul>")
        for action in page.more_actions:
            out.append(_render_html_action(action, reader=reader))
        out.append("</ul></section>")

    handover_actions = (
        [] if reader else [a for a in (*page.next_actions, *page.more_actions) if a.handover_url]
    )
    if handover_actions:
        out.append("<section><h2>Handover</h2>")
        out.append("<p>Opening a WRITE handover URL executes the operation.</p>")
        out.append("<ul>")
        for action in handover_actions:
            label = escape(_action_label(action), quote=True)
            h_url = escape(action.handover_url, quote=True)
            warn = " — executes on open (WRITE)" if action.role == "WRITE" else ""
            out.append(f"<li>{label} — copy for handover: <code>{h_url}</code>{warn}</li>")
        out.append("</ul></section>")

    if page.nonce_suggestions:
        out.append(f"<p>NONCES: {escape(' '.join(page.nonce_suggestions), quote=True)}</p>")

    if reader:
        out.append(f"<p>{escape(READER_NOTICE, quote=True)}</p>")
    out.extend(["</article></main></body></html>", ""])
    return "\n".join(out)


def _render_html_action(action: BoundAction, *, reader: bool = False) -> str:
    label = escape(_action_label(action), quote=True)
    if reader:
        op_tok = escape(action.op_token, quote=True)
        if action.role == "WRITE":
            return f"<li><strong>{label}</strong> \u2192 <code>op={op_tok}</code></li>"
        return f"<li>{label} \u2192 <code>op={op_tok}</code></li>"

    url = escape(action.url, quote=True)

    if action.role == "WRITE":
        return f"<li><strong>{label}</strong> <code>{url}</code></li>"
    rel_attr = ' rel="next"' if action.is_pagination else ""
    return f'<li><a href="{url}"{rel_attr}>{label}</a> <span>{url}</span></li>'


def render_v05_markdown(page: ProjectedPage, *, view_mode: str = "operator") -> str:
    """Serialize a ProjectedPage to PCP 0.5 Basic Markdown (Operator Variant C or Reader view)."""
    reader = view_mode == "reader"

    if not page.modules and page.version is None:
        data = "\n".join(page.evidence_lines())
        fence = _safe_fence(data)
        return "\n".join(
            [
                f"# {page.title}",
                "",
                f"{fence}text",
                data,
                fence,
                "",
            ]
        )

    proto_line = (
        f"PCP: {PCP_VERSION} | NBL: {NBL_VERSION}" if "nbl.batch" in page.modules else f"PCP: {PCP_VERSION}"
    )
    state_line = (
        f"STATE: v{page.version} | UTC: {page.utc}" if page.version is not None else f"UTC: {page.utc}"
    )
    cov_line = f"COVERAGE: {page.coverage} | SCOPE: {page.scope}"
    data = "\n".join(page.evidence_lines())
    fence = _safe_fence(data)

    md: list[str] = [
        f"# {page.title}",
        "",
        proto_line,
        "",
        state_line,
        "",
        cov_line,
        "",
        f"{fence}text",
        data,
        fence,
        "",
    ]

    if page.next_actions:
        md.extend(["## NEXT", ""])
        for action in page.next_actions:
            md.append(_render_md_action(action, reader=reader))
        md.append("")

    if page.modules:
        md.extend([f"MODULES: {' '.join(page.modules)}", ""])
    md.extend([f"LIMITS: {page.limits_line}", ""])

    if page.show_commands:
        md.extend(["## COMMANDS", ""])
        if page.command_signatures:
            for sig in page.command_signatures:
                md.append(f"- `{sig}`")
        else:
            md.append("- `(none)`")
        md.append("")

    if page.more_actions:
        md.extend(["## MORE", ""])
        for action in page.more_actions:
            md.append(_render_md_action(action, reader=reader))
        md.append("")

    handover_actions = (
        [] if reader else [a for a in (*page.next_actions, *page.more_actions) if a.handover_url]
    )
    if handover_actions:
        md.extend(["## HANDOVER", "Opening a WRITE handover URL executes the operation.", ""])
        for action in handover_actions:
            label = _action_label(action)
            warn = " — executes on open (WRITE)" if action.role == "WRITE" else ""
            md.append(f"- {label} (copy for handover: `{action.handover_url}`){warn}")
        md.append("")

    if page.nonce_suggestions:
        md.extend([f"NONCES: {' '.join(page.nonce_suggestions)}", ""])

    if reader:
        md.extend([READER_NOTICE, ""])
    return "\n".join(md)


def _render_md_action(action: BoundAction, *, reader: bool = False) -> str:
    label = _action_label(action)
    if reader:
        return f"- {label} \u2192 op={action.op_token}"
    if action.role == "WRITE":
        return f"- {label} `{action.url}`"
    return f"- {label} <{action.url}>"


def render_v05_document(page: ProjectedPage, *, media: str, view_mode: str = "operator") -> str:
    if media == MARKDOWN_MEDIA:
        return render_v05_markdown(page, view_mode=view_mode)
    return render_v05_html(page, view_mode=view_mode)
