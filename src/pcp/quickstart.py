"""Self-describing public root page ("Agent Quickstart") for first-contact agents.

The quickstart carries everything an agent needs to go from "opened one URL"
to "operating the workspace": the read (/s/) and batch (/n/) routes, the
batch syntax, dry-run, response fields, and error recovery.

Placeholders use curly braces. The reader view passes ``origin=None`` so the
text contains no ``http`` substrings (keeping the reader-view invariant).
"""

from __future__ import annotations


def build_quickstart_text(
    *,
    origin: str | None,
    prefix_v05: str,
    prefix_v04: str,
    pcp_version: str,
    legacy_version: str,
    nbl_version: str,
) -> str:
    base = (origin or "{origin}").rstrip("/")
    v5 = f"{base}{prefix_v05}"
    v4 = f"{base}{prefix_v04}"
    lines = [
        f"PCP {pcp_version} Basic (with {legacy_version} compatibility) + NBL {nbl_version}.",
        "PCP is a stateful, URL-based protocol for humans and AI agents.",
        "Read and write through ordinary GET requests — no SDK, no MCP, no POST, no JavaScript.",
        "",
        f"Supply your active capability URL ({v5}/<22-char-cap>) to access a workspace.",
        f"Legacy v{legacy_version} capabilities also work ({v4}/<22-char-cap>).",
        "",
        "QUICKSTART",
        "1. Open your capability URL; read STATE, SCOPE, COVERAGE and the NEXT links.",
        "2. Follow links under NEXT. Read shortcuts use /s/{seed}/... — batches must not use /s/.",
        "3. Batch programs run via /n/{nonce}/b/{program}. A WRITE needs a nonce — server-suggested "
        "or any self-chosen 16-char [A-Za-z0-9_-] token. Check expect_policy in LIMITS or HELP "
        "before writing. Use opt/expect/{state} to bind execution to the observed STATE (for example v5).",
        f"     {v5}/{{cap}}/n/{{nonce}}/b/opt/expect/{{state}}/--/note/add/Hello%20World",
        f"     {v5}/{{cap}}/n/{{nonce}}/b/opt/dry_run/--/note/add/Hello%20World   (dry run: no state change)",
        "   Batch steps are joined by /--/ (max 10 ops, full URL max 2000 bytes).",
        "   For long programs, use chunked registration if HELP advertises core.programs.",
        "4. Opening a WRITE URL executes it (STATE_CHANGE). Only open write URLs the user authorised.",
        "5. Inspect RESULT, CODE, STATE and the fresh NONCES in every response.",
        "",
        "ROUTES (relative to the capability base)",
        f"  READ_ROUTE   {v5}/{{cap}}/s/{{seed}}/...      HELP {v5}/{{cap}}/help",
        f"  BATCH_ROUTE  {v5}/{{cap}}/n/{{nonce}}/b/{{program}}   (reads and writes; alias /batch/)",
        "  The effect of a batch is determined by its validated operations and directives —",
        "  the batch route alone does not determine whether an operation changes state.",
        "",
        "IF SOMETHING FAILS",
        "  NOT_FOUND         -> check the route syntax (reads use /s/, programs use /n/)",
        "  EXPECT_REQUIRED / VERSION_CONFLICT -> inspect the current data before deciding on a new plan",
        "  unclear outcome -> check /receipt/{nonce}. An absent receipt leaves the result UNKNOWN.",
        "  Preserve the exact program and original nonce for a retry. Only a new intent gets a new nonce.",
        "",
        "Unknown query parameters (e.g. ?source=...) are ignored and never affect semantics.",
    ]
    return "\n".join(lines)
