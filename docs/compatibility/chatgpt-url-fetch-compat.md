# ChatGPT URL-Fetch Compatibility — Findings (2026-12-20)

Observational findings from driving the PCP 0.5 reference server
(`node.example`) through ChatGPT's web tool (documented fetcher:
`ChatGPT-User`, user-triggered). In this session, unlike Gemini's provenance
gate, ChatGPT followed offered links and opened a self-constructed write URL;
reliability varied across earlier and later runs (see also **PCP 0.5 Technical
Specification Rev. 4, §§87–88**).

## What worked

- **Autonomous read navigation:** Followed all 6 `NEXT` links on the task page
  (6/6 succeeded), including the atomic read batch `QUOTE` (2 operations in one
  request).
- **Self-constructed `WRITE` execution:** Built a `note/add` batch URL from
  `/help`, initially confused `READ_ROUTE` (`/s/{seed}/...`) with `BATCH_ROUTE`
  (`/n/{nonce}/b/...`), self-corrected, and executed the write directly:
  `note.4 | NOTE_CREATED`, `STATE v6 → v7`, verified by reading back `note.4`.
- **Port and host-case normalization:** `:443` and uppercase `NODE.EXAMPLE`
  fetched normally (normalized silently by the tool).
- **Human-Click Executor batch (§79.2, §82.2):** Drafted a three-note atomic
  batch URL using a fresh server nonce; the human opened it in a browser →
  `BATCH_EXECUTED | OPS 3/3` → `note.6–8`, `STATE v9 → v10`.

## Platform quirks

- **Web-tool caching:** Served a stale `STATE` (`v6`) even after `v7` existed.
  Freshly seeded `REFRESH` and `NEXT` URLs in each response act as cache
  busters — always follow newly issued read links rather than re-fetching old
  ones.
- **Platform-appended query parameters:** Clicks can append tracking parameters
  such as `?source=chatgpt`. Per **PCP 0.5 Rev. 4 §8**, query strings are
  ignored before PCP processing and MUST NOT affect route matching, nonce
  validation, digest calculation, caching, or execution.
- **`/g/` token length:** Short assistant-constructed handover tokens
  (`48291`) previously hit an 8–16 character minimum and returned `404`
  (surfaced as "Internal Error" in the client). The handover contract (§79.1)
  now accepts 1–32 URL-safe characters (`[A-Za-z0-9_-]{1,32}`); in-app
  redirect-following for `/g/` remains to be verified.
- **Operator representation `C`:** Because ChatGPT's web tool is not classified
  as a non-interactive Reader `R`, it receives full Operator `C` links, which
  matches its ability to navigate real controls directly.
- **Run-to-run variability:** Earlier trials on the same host retrieved the
  entry once while follow-up reads failed; later sessions navigated reliably.
  Single-session outcomes should not be treated as provider-wide guarantees.

## Adopted improvements (in Rev. 4 & reference server)

- **Public "Agent Quickstart" root (§81, `src/pcp/quickstart.py`):**
  Explains `READ_ROUTE` (`/s/{seed}/...`) vs. `BATCH_ROUTE`
  (`/n/{nonce}/b/...` — emphasizing that the validated operations and
  directives, not the route prefix alone, determine `READ`, `PREVIEW`, or
  `WRITE`), dry-run and write templates, batch syntax, and error recovery.
- **Machine-readable protocol header on `/help`:** Publishes `TRANSPORT`,
  `READ_ROUTE`, `BATCH_ROUTE`, `BATCH_SEPARATOR`, nonce lifetime, and
  `confirm_ttl=60` scope cleanly.
- **Query-string tolerance (§8):** Unknown query parameters (including bare
  `?`) are ignored prior to PCP dispatch while encoded `%3F` inside path
  segments stays literal data.

## Open ideas (not yet implemented)

- Dynamic example links with live nonces on scoped `/help` (public root has no
  capability context).
- Standard security caveats remain unchanged (documented in Rev. 4 §3.3):
  GET-based mutations vs. unrecognized prefetchers, capability URLs acting as
  bearer secrets in histories/logs, URL length ceilings, and reading receipts
  before retrying uncertain requests.

## Positioning notes

- Distinguish **Permissionless Integration** (no vendor registration or client
  plugin required — PCP goal) from **Permissionless Execution** (unreviewed
  mutation without authorization — explicitly rejected by PCP's capability,
  `opt/expect`, and two-phase ticket model).
- Graceful degradation across client capabilities: autonomous web fetch →
  read-only web fetch + executable write URLs → offline program generation
  executed by a human operator.
