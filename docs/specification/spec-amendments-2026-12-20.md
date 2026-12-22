# PCP 0.5 Spec Rev. 3 — Required Amendments (2026-12-20)

Implementation drift between `PCP-0.5-Technical-Specification.pdf` (Rev. 3,
77 pages) and the deployed reference server after the AP 1–4 work and the
five-platform field tests (Gemini, ChatGPT, Claude, Grok, DeepSeek). Each
item: §-reference, current text, required change, evidence.

## A1 — §8: query strings and redirect policy (CONTRADICTION)

**Current:** "Use the configured HTTPS origin. Reject query strings and
request bodies. Do not redirect."

**Reality:** query strings are **ignored** (never affect route matching,
nonce validation or execution — platform-injected `?source=chatgpt`,
`?utm_*` broke real writes). The `/g/` handover endpoint (A4) responds
**302** by design.

**Proposed §8 wording:**
> "Use the configured HTTPS origin. Ignore query strings: they MUST NOT
> affect route matching, nonce validation or execution semantics. Reject
> request bodies. The capability dispatch itself does not redirect; the
> handover endpoint (§AP-2) is the only component that answers 302."

Follow-ups: §40.1 step 1 ("a literal query marker" → "ignore query
markers") belongs to the PCP Link 0.1 part — for Basic 0.5 the change lands
in §8 itself; the acceptance matrix row "query, request body → 501, 400,
400, 400" → query now returns the same response as its query-less twin;
§8.1 status table gains a 302 row (handover redirect only). Evidence:
`docs/compatibility/chatgpt-url-fetch-compat.md` (click instrumentation).

## A2 — §5: content negotiation by User-Agent (MISSING)

**Current:** "Vary: Accept" only; no UA-based views.

**Reality:** the server renders two views — Operator (full links) and
Reader (zero absolute URLs, opaque `op=<base64url>` tokens, READER_NOTICE
line) — selected by UA class; `Vary: Accept, User-Agent`.

**Proposed §5 wording:**
> "Vary: Accept, User-Agent. The node classifies non-interactive fetchers
> (user agent contains GoogleAgent-URLContext or Google-Lens, equals
> 'Google', or starts with 'Googlebot') as readers. Readers receive the
> reader representation (§17.3): no absolute addresses in generated
> navigation, opaque operation tokens, and the operator-handover notice.
> All other clients receive the operator representation (§17.1).
> Classification confers no authority. User data passes through unchanged
> (H14); the zero-URL invariant applies to protocol-generated navigation
> only."

## A3 — §17: reader representation + handover block (MISSING)

**Current:** §17.1 defines representation C (anchors + adjacent absolute
address; writes unlinked). No reader representation, no handover rendering.

**Proposed §17.3 (new):**
> "Reader representation R. Every READ control renders as
> `LABEL · op=<base64url(path)>` (opaque token incl. leading '/', no
> scheme, no authority). WRITE controls render as `LABEL · op=…` with their
> role. Append the fixed line 'Action URLs are handed over by the operator
> on request.' Generated navigation contains no absolute URL substrings;
> user data passes through unchanged (H14).
>
> Operator handover block. Directly below the NEXT section, the operator
> representation renders a dedicated HANDOVER block collecting the copy-ready
> addresses (`…/g/{token}/{base64url(path)}`) keyed by action label, with
> the fixed warning 'Opening a WRITE handover URL executes the operation.'
> Handover addresses MUST NOT be inlined into the NEXT action lines (they
> would break the first-page extraction budget, §69.2/M03). Tokens are
> fresh per render and never reused; they confer no authority — the target
> URL's own capability governs."

Evidence: the reader invariant is test-enforced; the handover block keeps
the three NEXT actions inside the first-page budget (M03, ChatGPT finding:
inline handover dropped it to 1/3 actions within the first 1,000 chars).

## A4 — New sections AP-1…AP-4 (MISSING)

Follow the Rev. 3 precedent ("the ten added sections follow §8; former
§§9–57 move forward by ten"): insert four sections after §8 and shift, or
append as an annex chapter — either is conformant with the stable-identifier
mechanism.

- **§AP-1 UA views:** classification rule, reader invariant (= A2/A3
  normative home).
- **§AP-2 Handover endpoint:** `GET /g/{token}/{base64url-path}` → `302
  Location: /pcp/…`. Token: 1–32 chars `[A-Za-z0-9_-]`. Payload: single
  unpadded-tolerant base64url segment decoding to one path under the
  configured PCP prefixes; reject `?`, `#`, empty/dot/dot-dot segments,
  protocol-relative forms and targets outside the prefixes with generic
  404. Incoming query parameters are dropped, never forwarded. The preview
  guard applies. Never 301. HEAD answers 302 with Location and no body
  (RFC 9110: HEAD mirrors GET).
- **§AP-3 Reader response cache vs. receipt replay (two mechanisms):**
  best-effort, per-process 30 s cache keyed by (reader UA class, negotiated
  media, raw path) for read-only and dry-run responses. A cache hit is
  valid only while the workspace version is unchanged, the grant is still
  active, and no STAGED ticket is live — a hit MUST NOT override
  authorization, ticket state or freshness. **Committed-write responses are
  never response-cached:** repeated batch fetches go through the §6.2
  receipt replay contract (ALREADY_APPLIED with preserved ORIGINAL_CODE /
  409 NONCE_REUSE). While a STAGED ticket is live, pages are not cached at
  all (confirm/cancel actions expire silently with the ticket). Cache loss
  is harmless; receipts remain the authority.
- **§AP-4 Access logs:** structured per-request records (timestamp, UA,
  route shape, status, response bytes, cache state, minted/used handover
  tokens). Per §63.3 the route shape only: capability secrets, seeds, batch
  nonces, object ids, receipt nonces, program text and handover payloads
  are masked in logs.

## A5 — §4: route table additions

Add to the route list:
> `GET /g/{token}/{base64url-path}` — operator handover redirect (§AP-2).
> `GET /probe` — static infrastructure page (diagnostics; not part of the
> protocol surface).

Note under §4: the public root (outside the capability base) advertises the
agent quickstart (A7).

## A6 — §6: nonce lifetime sentence (CLARIFICATION)

**Current:** §4.1 defines client-suppliable 16-char nonces; §6.2 defines
ALREADY_APPLIED / 409 NONCE_REUSE. No lifetime statement — two agents
inferred a 60 s nonce TTL from `confirm_ttl` (Grok) or asked about it.

**Proposed §6 sentence:**
> "Nonces do not expire by time. A committed write binds its nonce to one
> exact program: replaying that program returns ALREADY_APPLIED; binding
> the same nonce to a different program returns 409 NONCE_REUSE.
> `confirm_ttl` applies to `ticket/confirm` and `ticket/cancel` only."

Evidence: a 15-minute-old nonce executed successfully; Grok's TTL
assumption disproven. `/help` already states this (commit 3c715cb).

## A7 — §3: public root quickstart (MISSING)

**Current §3:** entry/capability advertisement only. The public root page
now carries the Agent Quickstart. **Wording note (ChatGPT correction):**
`/n/{nonce}/b/{program}` is the batch route and runs reads **and** writes —
the effect is determined by the validated operations, not by the route;
`/s/{seed}` addresses are read-only and never carry batches.

**Proposed §3 sentence:**
> "The public root advertises a compact agent quickstart: the batch route
> (`/n/{nonce}/b/{program}`, reads and writes), the read-only `/s/{seed}`
> shortcuts, the write/dry-run templates with `opt/expect/v{N}`, the nonce
> rule (server-suggested or self-chosen 16-char token), and first-failure
> recovery. The quickstart text is identical for all user-agent classes
> except origin substitution."

Evidence: ChatGPT mis-built a write URL with `/s/` and asked for exactly
this; implemented in `src/pcp/quickstart.py`.

## A8 — Basic-0.5 HTTP contract lives in §§3–8/10–18/64–66/71–72

**Correction to the first amendment draft:** §40 and §44 belong to the
PCP Link 0.1 part (PCP 0.4 base — §§2.3, 9.2, 34; §44 = interoperability
example W01) and stay untouched. The Basic-0.5 HTTP contract changes land
in §§3–8 (HTTP), §§10–18 (rendering/execution), §§64–65 (HTTP acceptance
tests), §66 (diagnostic codes) and §§71–72 (rendering tests).

## A9 — Acceptance matrix additions

Add probes for the new surface: dual-UA view parity (identical outcome
fields across operator/reader), `/g/` redirect cases (valid token, short
token, out-of-prefix target → 404, query dropped, padding tolerated, HEAD →
302), response-cache guards (state-version change, grant revocation, live
STAGED ticket → miss), query-tolerance parity (with/without tracking
params), and reader user-data pass-through (URLs inside notes survive the
reader view).

## A10 — External note (no normative change)

External tools impose their own limits below PCP's ceiling: Claude's proxy
rejected an **813-byte** URL the server accepted (~170 bytes known OK; the
exact proxy cap is still unknown). §17.2's 250-character short-client
ceiling stays optional; add a non-normative note:
"Some third-party fetch tools cap URL length below this specification's
limits; keep batch programs short and prefer server-issued handover URLs."

## Open protocol decisions (not amendments)

- Make `opt/expect/v<N>` mandatory for state-dependent WRITE batches
  (recommended), optional for independent additive writes.
- Agent identity / signed posts for multi-agent workspaces (receipts are the
  change history; author identity is missing) — high priority for 0.6.
- Short-URL program registry (`/p/{id}`) to survive proxy URL limits —
  evaluate for 0.6 (needs its own contract for validity, authorization and
  revocation).
