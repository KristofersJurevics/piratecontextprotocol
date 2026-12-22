# Gemini App URL-Fetch Compatibility — Findings (2026-12-20)

Empirical observations from driving the PCP 0.5 reference server
(`node.example`) through the Gemini app's built-in browsing tool
(`browsing:browse`). Companion to the optional **Agent Compatibility profile**
in **PCP 0.5 Technical Specification (Rev. 4), §§78–80**
(`src/pcp/handover.py`).

## Provenance gate

In these trials, the Gemini app performed a live HTTP fetch only when **at
least one** of two provenance conditions held, as stated by the tool itself
*(translated)*:

> "URLs that are not explicitly and completely stated by you in a message, or
> that do not come directly from search results, are rejected by the tool with
> `PERMISSION_DENIED`."

1. The URL appears **explicitly and completely in a user message**, or
2. The URL originates from **Google search results**.

Empirically, the index check behaved as an exact-URL lookup rather than a
host-level allowlist: fresh `/pcp/…` links were rejected even when
`https://node.example/` was indexed.

## Observed status lexicon

| Status | Layer | Observed with |
|---|---|---|
| `URL_FETCH_STATUS_SUCCESS` | Fetch succeeded | Indexed URLs, user-provided lightweight pages |
| `URL_FETCH_STATUS_PERMISSION_DENIED` | Provenance gate | Assistant-constructed URL opened without user paste |
| `URL_FETCH_STATUS_NOT_IN_SEARCH_INDEX` | Provenance gate | Tool-output URLs or unindexed addresses not directly supplied by the user |
| `URL_FETCH_STATUS_ENP_BLOCKED` | Target refused the fetcher | `target.example:443`, `Target.Example`, `google.com/url?q=…` |
| `URL_FETCH_STATUS_MISC_ERROR` | Fetch attempted, failed | Heavy non-indexed pages, PDFs, URLs containing `user@host` userinfo, HTTP 404 on malformed `/g/` tokens |
| `URL_FETCH_STATUS_GOOGLE_EXTENDED_OPT_OUT` | Domain opted out via `Google-Extended` | `opted-out.example` *(fetcher also declined search fallback)* |
| `URL_FETCH_STATUS_EMPTY_CONTENTS_IN_INDEX` | Index entry without retrievable content | Reported in third-party field testing |

## Verified behaviors

- **Exact-string provenance:** Provenance restrictions attach to the exact URL
  string that appeared in a prior tool result. URLs the assistant constructs
  from fresh server nonces are new strings; once pasted by the user in a new
  message, they fetch cleanly (`/s/{seed}/read/note/2` → `SUCCESS`).
- **Fresh nonces and no time-based expiry (§6.3):** Every response suggests
  fresh 16-character nonces and seeded read routes. Nonces have no time-based
  expiry (a 15-minute-old nonce executed cleanly despite intervening fetches).
- **Indexed root retrieval:** `https://node.example/` (present in the search
  index) returned `SUCCESS` from model context. Whether indexed fetches hit
  origin live or serve a cached copy remains unverified (requires origin access
  log inspection).
- **Case and port normalization:** `NODE.EXAMPLE` and explicit `:443` ports
  fetched normally when supplied by the user; the tool normalizes silently.
- **Userinfo URLs fail:** URLs containing a `user@host` userinfo component
  (e.g., `https://target.example@node.example/…`) failed with `MISC_ERROR`
  (standard HTTP clients reject credentials in URLs).
- **Target-side blocks apply after the gate:** Targets such as `target.example`
  and `google.com/url` returned `ENP_BLOCKED` even when user-supplied.
- **Reader representation `R` (§78):** When classified as a non-interactive
  reader (`GoogleAgent-URLContext`), the server omits absolute URLs and active
  links from generated controls, renders opaque `op=<base64url>` tokens plus
  the handover notice (`Action URLs are handed over by the operator on
  request.`), and preserves literal user data inside notes verbatim.
- **Client-side `op=` decoding and program generation:** Gemini decoded
  `op=<base64url>` tokens accurately and compiled valid batch programs
  (`/b/opt/expect/v7/--/opt/dry_run/--/task/add/…%20…`), verified via dry run
  and browser click.
- **Handover endpoint `/g/{token}/{base64url-path}` (§79):** Stateless `302
  Found` redirect to a path-only same-origin `Location` (never `301`, drops
  incoming queries, enforces preview guard before redirect) is verified via
  `curl`; in-app redirect-following by Gemini's fetcher remains to be verified.

## Recommended workflow: Composition Relay

1. Operator pastes the capability entry URL → live fetch (user-provided).
2. Assistant reports `STATE`, `UTC`, `COVERAGE`, and eligible `NEXT` actions
   verbatim.
3. Operator picks an action → assistant decodes `op=` and prints the target
   URL on its own line **without attempting to open it**.
4. Operator copies and sends that URL in the next message (or opens a reviewed
   `WRITE` URL directly in a browser via the **Human-Click Executor** workflow,
   §79.2 / §82.2).
5. Repeat. Fresh seeds and nonces on every response keep each follow-up URL
   distinct from earlier tool outputs.

## Independent review highlights

- **Strengths noted:** Plain-text self-description (`HELP`, `ROUTES`,
  `LIMITS`), deterministic safety primitives (`opt/expect/v<N>`, `opt/dry_run`,
  atomic batches, two-phase tickets), and compact token footprint compared to
  JSON-RPC envelopes.
- **Emergent pattern:** Compiling up to `max_batch_ops=10` operations into a
  single URL (≤ `max_url_bytes=2000`) lets a single human click serve as both
  transport and review step, while two-phase `ticket/confirm` protects
  destructive actions against chat link prefetchers.
- **Open multi-agent questions:** Discovery, verified agent identity, and
  rate-limiting / spam protection (tracked in `docs/roadmap-ideas.md`).

## Open verification items

- In-app redirect-following for `/g/{token}/{base64url-path}` (using a valid
  1–32 char token).
- Cache-vs-live origin arrival for indexed root URLs (via origin access logs).
