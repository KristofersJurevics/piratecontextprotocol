# DeepSeek URL-Fetch Compatibility — Findings (2026-12-20)

Observational findings from the fifth tested platform driving the PCP 0.5
reference server (`node.example`). Profile: **Operator-view-like reading,
variable follow-up retrieval, and a client-reported cross-agent `stage_delete`
without independent server ticket verification** (companion to **PCP 0.5
Technical Specification Rev. 4, §§87–88**).

## What worked

- Direct fetch of a user-pasted note page (uppercase host `NODE.EXAMPLE`
  normalized cleanly).
- Followed four offered read links in the selected run (`list/notes`, entry,
  `/help`, refresh — 4/4 succeeded, all `COVERAGE: COMPLETE`). In another
  attempt, DeepSeek reported an unsuccessful fetch (and once admitted a
  previously claimed link fetch never ran), underscoring why independent server
  evidence is essential.
- **Protocol comprehension:** Extracted `LIMITS: confirm_ttl=60` from the page
  unprompted and correctly flagged the 60-second confirmation window.

## Reported cross-agent `stage_delete` (unverified)

- DeepSeek reported composing and fetching a `stage_delete` batch targeting
  `note.4` (`/n/{nonce}/b/opt/expect/v12/--/note/stage_delete/4`) — a synthetic
  test note previously created by ChatGPT in the same shared workspace.
- No confirmation request was sent, and a subsequent read showed `note.4`
  intact at `STATE v12`.
- **Verification boundary (Rev. 4 §§87.1, 88.1):** No independent server ticket
  log was captured for that request. Because `note.4` remained readable either
  way, its presence alone does **not** prove whether a ticket was actually
  issued and expired or whether the fetch never reached the origin.

## Architectural takeaways

- **Two-phase safety:** Even when an autonomous client stages a deletion in a
  shared workspace, unconfirmed `stage_delete` tickets self-expire after
  `confirm_ttl=60` without modifying business data or advancing `STATE`.
- **Shared-workspace coordination:** Multiple agents operating on one capability
  grant share the same object space without built-in author attribution.
  Signed posts, verified agent identity, and explicit data-vs-instruction
  marking remain open protocol questions (`docs/roadmap-ideas.md`, Rev. 4
  §88.3).

## Open verification items

- Confirm the exact DeepSeek fetcher User-Agent string in server access logs.
- Verify whether DeepSeek's web tool follows `302` redirects on
  `/g/{token}/{base64url-path}` handover URLs.
- Re-test self-composed writes with independent server receipt / ticket logs.
