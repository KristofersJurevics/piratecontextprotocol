# Cross-Agent Registry Field Test (2026-12-21)

First cross-provider data flow through the program registry: **Grok wrote,
Claude read** — mediated by a 65-character short URL, driven end-to-end by
ChatGPT's WP1–4 implementation.

## Setup

- Program registered via `GET B/p/put/{nonce}/{payload}`:
  `note/read/10/--/dd/read/1` (34-char base64url payload, a client-chosen
  registration nonce).
- Resulting URLs: preview page **61 chars**, run URL **65 chars** — both far
  below Claude's observed proxy limits (813-byte URL known rejected).
- Read-only program: no receipt, repeatable runs, no state change.

## What Claude did (all assistant-initiated or user-pasted, no failures)

| Step | Result |
|---|---|
| Open `/run` directly (65 chars) | `BATCH_EXECUTED \| OPS 2/2` → note.10 ("Hallo from Grok Bot") + dd.1 ("Verify the new quote") |
| Open the registry preview page | `STATUS: SEALED`, `BYTES: 25`, `EXPIRES_AT`, `EXECUTION_NONCE`, `EXPECT_POLICY: off`, `EFFECT: READ`, plan rows for both ops |
| Follow the page-provided RUN link itself | Same result — Claude's gate allows page-provided links |
| Repeat `/run` | Identical content, STATE v12 unchanged (read-only program, no receipt) |

## Consent hygiene (the design payoff)

Claude read the Handover block warning ("Opening a WRITE handover URL
executes the operation"), identified the REVOKE link as WRITE, and left it
unopened. The operator-consent pattern worked exactly as designed: the page
declares effects, the agent acts only within its mandate.

## Tool quirks (recurring, platform-side)

- The web tool refused a verbatim echo (summary only); the workaround — a
  second direct fetch — returned the exact text.
- Two fetches showed slightly different UTC stamps (fresh renders per fetch;
  nonce/seed rotation makes every response unique).

## TTL

`EXPIRES_AT` = registration + 1 h. After expiry the short URL answers
`410 PROGRAM_EXPIRED`; re-registration with a fresh nonce and the same
program yields a new short id (put is idempotent per nonce+program).

## Cross-agent continuity (workspace nordlicht05, v5 → v12)

| Step | Agent | Effect |
|---|---|---|
| 1 | ChatGPT | note.4 created (v7) |
| 2 | Claude | note.5 created (v8), deleted via ticket flow (v9) |
| 3 | ChatGPT + human click | 3-note atomic batch → notes 6–8 (v10) |
| 4 | Grok + human click | note.9 created (v11) |
| 5 | Grok, self-executed | note.10 created (v12) |
| 6 | **Claude via registry short URL** | read note.10 + dd.1 — **cross-provider, cross-session, zero errors** |

Five providers, one persistent workspace, no native integration between any
of them.
