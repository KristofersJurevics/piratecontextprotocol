# Reference server implementation

The [protocol specification](../specification/pcp-0.5-rev4.md) defines the profiles. These notes describe the Python implementation in this repository.

## Choosing an application

| Source | When PCP contacts it | What a reader gets |
| --- | --- | --- |
| [MCP server](mcp.md) | The owner discovers tools and approves a read. | Selected values from the capture, including any chosen columns. Reopening the link reads the same data. |
| [JSON endpoint](anything.md) | The node requests the endpoint on each application read. | The selected fields from the response. |
| [Local files](sharing.md) | The relay requests the reviewed text from the sharing process when the link is opened. | A fixed copy while the share remains active, for up to ten minutes. |

The MCP form is generated from the tool schema. The [Backlog field test](../field-studies/mcp-backlog-2026-12-22.md) shows how a reusable mapping produced two distinct snapshots using the same filter.

## Server internals

- **Dual-version HTTP layer**
  - Mounts `/pcp/0.5/{cap}` (PCP 0.5 Basic) and `/pcp/0.4/{cap}` (PCP 0.4 legacy compatibility) side-by-side without cross-version redirects.
  - Self-describing public root "Agent Quickstart" page (`/`, `/pcp`, `/pcp/0.5`, `/pcp/0.4`).
  - Protocol-bound grants (`0.4` vs `0.5`) sharing one SQLite workspace version counter and `BEGIN IMMEDIATE` writer lock.
  - Raw ASGI `scope["raw_path"]` dispatch (`501 RAW_PATH_REQUIRED` if absent), unknown query params ignored (platform tracking params tolerated without affecting semantics), zero request bodies (`400`) on agent routes, `GET`/`HEAD` only on those routes (`405` + `Allow: GET, HEAD`), 2,000 ASCII-byte full URL ceiling (`414`).
  - RFC 9110 `Accept` + User-Agent negotiation (`text/html` default/tie, `text/markdown` when strictly preferred, `406` before execution, `Vary: Accept, User-Agent`, `Cache-Control: private, no-store`).
  - No database access on `HEAD` requests to capability routes and a preview guard for recognized agents and purpose headers (`204`, `Cache-Control: private, no-store`).
- **Operator / Reader Views & Handover (`src/pcp/handover.py`, Rev. 4 §§78–80)**
  - **Operator view (`C`)** (interactive browsers & open-fetcher agents): full clickable `READ`/`PREVIEW` links, unlinked `WRITE` code spans, plus fresh copy-ready `/g/<token>/<base64url>` handover URLs.
  - **Reader view (`R`)** (non-interactive fetchers such as `GoogleAgent-URLContext`, `Google-Lens`, `Google`, `Googlebot*`): identical state & data omitting absolute URLs and active links from generated controls (while preserving literal user data inside notes), using opaque `op=<base64url>` tokens, plus a 30-second state-version-guarded in-memory response cache for reads and dry runs (committed writes bypass response caching and rely on durable receipt replay).
  - Stateless `GET /g/<token>/<base64url>` redirect endpoint (`302` strictly to `/pcp/*`, query params dropped, foreign targets `404`).
  - Structured per-request access logging (`ts`, `view`, `method`, masked `path`, `status`, `bytes`, `replay`, masked prefixes of minted and used `/g/` tokens, `ua`).
- **PCP 0.5 Basic Projection & Action Compiler (`src/pcp/v05/projection.py`, `render.py`)**
  - Response order: Outcome & metadata (`PCP`, `STATE`, `UTC`, `COVERAGE`, `SCOPE`), isolated Evidence block, `NEXT` (top-3 controls), `MODULES` & `LIMITS`, `COMMANDS` (on entry and help), `MORE`, optional handover copies and, where applicable, three distinct fresh `NONCES`.
  - Representation C: descriptive `<a href="ABS">LABEL</a> <span>ABS</span>` and Markdown `- LABEL <ABS>` for `READ` and `opt/dry_run` `PREVIEW` controls only; all `WRITE` controls are unlinked `<code>` / inline code spans.
  - Every generated batch candidate is validated through the NBL compiler against the grant's allowlist; semantic deduplication runs before token minting; optional short-URL budget omits oversized optional controls without truncation.
  - Scoped partial grants (`partial-notes`), exact `Decimal` quote derivation, saved Unicode searches, real `/before/{id}` pagination with `rel="next"`, and gated `RECEIPT` / `CANCEL` / `CONFIRM` actions.
- **Standalone NBL 0.1 Compiler (`src/pcp/nbl/`)**
  - Zero HTTP dependencies; passes 90/90 `P01–P90` parser vectors.
  - All 15 Standard Library operations across `std.note`, `std.task`, `std.memory`, `std.board`, and `std.ticket`.
- **SQLite Engine & Non-Destructive Migration (`src/pcp/storage.py`)**
  - Automatically migrates existing PCP 0.4 databases in place (`protocol_version`, `scope_json`, `config_json`).
  - Atomic rollback, per-slot `SAVEPOINT` lenient mode, `(workspace_id, grant_id, nonce)` SHA-256 replay vs `409 NONCE_REUSE`, strict `now < expires_at` deletion tickets, and Unicode full `str.casefold()` search.

## Workspace example

Run these commands in a new directory with the server installed and its virtual environment active. This creates a persistent synthetic Nordlicht workspace for testing. The first grant permits writes. The second can read only the selected note.

```sh
pcp workspace seed --slug nordlicht --variant v05
pcp grant create --workspace nordlicht --pcp-version 0.5 --profile rw --label full-05
pcp grant create --workspace nordlicht --pcp-version 0.5 --profile partial-notes --note-ids 1 --label partial-05
pcp serve --host 127.0.0.1
```

Keep the printed entry URLs private. See the [extension guide](pcp-extensions.md) for version guards and the [owner guide](../deployment/owner.md) for the link builder.
