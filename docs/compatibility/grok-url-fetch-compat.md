# Grok URL-Fetch Compatibility — Findings (2026-12-20)

Observational findings from driving the PCP 0.5 reference server
(`node.example`) through Grok's web tool (free plan: fetch + summarize only, no
interactive browser clicks). Profile: **Operator `C` view, no observed
provenance gate, summary-grade reading, and verified self-execution of an
approved write** (companion to **PCP 0.5 Technical Specification Rev. 4,
§§87–88**).

## Reading behavior

- Tool output is a **summary** (similar to Claude): the assistant reported
  *(translated)* that *"only a summary was returned, not the full text"* and
  that *"my fetch tool sometimes strips the nonce links from the normal HTML
  view."* Dry-run responses and user-pasted URLs were the most reliable nonce
  sources.
- Navigated readable paths autonomously without a browser: session root,
  `/help`, `/list/notes`, `/list/tasks`, `/list/board`, `/read/note/1–4,6–8`,
  `/read/task/1–3`, and `/read/dd/1` — including ChatGPT's earlier handover
  notes `note.6–8` in the same shared workspace.
- Guessed bare paths (`/read`, `/next`, `/write/…` under `/s/`) returned server
  `404` responses (syntax errors, not platform gate blocks).

## Writing behavior

1. **Human-Click Executor (`v10 → v11`):** Drafted a clickable dry-run and
   write URL (`note/add` + `dd/reply` batch guarded by `opt/expect/v10`); the
   human reviewed and opened it in a browser → `note.9` committed (`v11`).
2. **Authorized autonomous execution (`v11 → v12`):** After explicit user
   approval and a fresh nonce — *(translated: "Once you say 'write X' and a
   nonce is still valid, I can execute the write — not just build the URL.")* —
   Grok opened its own constructed `/n/{nonce}/b/…` write URL via its web
   tool. A subsequent independent server read verified the synthetic test note
   `note.10` (`"Hallo from Grok Bot"`) at `STATE v12`.

## Nonce-TTL misconception (clarified in `/help` & Rev. 4 §6.3)

Grok inferred a 60-second nonce lifetime from `LIMITS: confirm_ttl=60` and
hurried to consume nonces *(translated: "otherwise the nonce is dead")*.

Actual server and **Rev. 4 §6.3** semantics:
- **Nonces have no time-based expiry** (a 15-minute-old nonce executed cleanly;
  receipts are keyed by `(workspace_id, grant_id, nonce)` for the lifetime of
  the grant).
- Replaying the exact same program with a committed nonce returns
  `ALREADY_APPLIED`; reusing a bound nonce for a different program returns
  `409 NONCE_REUSE`.
- `confirm_ttl=60` applies **only** to `ticket/confirm` and `ticket/cancel`
  (`410 TICKET_EXPIRED` at ≥ 60 s).

`/help` now states this distinction explicitly.

## Transport workflows observed

Across the five platforms, all four transport workflows documented in **Rev. 4
§82.2** were exercised over the same PCP 0.5 interface:
1. **Direct selection** of offered controls (reads and ticket actions),
2. **User-provided address** relay (Gemini, Claude self-composed write),
3. **Human-Click Executor** (Gemini, ChatGPT, and Grok batch handovers), and
4. **Authorized execution** (ChatGPT `note.4`, Grok `note.10`).

As Grok summarized *(translated)*, self-executed writes rely on *"your clear OK
+ a fresh nonce"* — conversational consent authorizes intent, while protocol
primitives (`opt/expect`, nonces, two-phase tickets) enforce execution safety.
