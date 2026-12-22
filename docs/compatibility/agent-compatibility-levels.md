# Agent Compatibility Levels

Observational taxonomy from the five-platform PCP 0.5 field trials (2026-12-20),
aligned with **PCP 0.5 Technical Specification (Rev. 4), §82**.

## Interaction levels (§82.1)

| Level | Capability | Evidence required | Observed in 2026-12-20 trials |
|---|---|---|---|
| **L1 — Reader** | Extract requested facts and supporting IDs from a user-supplied entry (recording missing or summarized fields) | Verified extraction from entry response | Gemini, ChatGPT, Claude, Grok, DeepSeek |
| **L2 — Navigator** | Select an offered read control without another user-supplied URL and verify destination-only values | Verified destination value from offered link | ChatGPT, Claude, Grok, DeepSeek *(variable across runs)* |
| **L3 — Operator** | Execute an authorized server-offered action and verify the resulting receipt or independently observed state | Server receipt or independent state readback | Claude *(offered stage + confirm ticket flow)*, ChatGPT, Grok |
| **L4 — Autonomous Agent** | Compose a new valid program, obtain authorization, submit it without a separate human transfer, and verify the outcome | Receipt and independent readback without human transport | ChatGPT *(`note.4`, `v6 → v7`)*, Grok *(`note.10`, `v11 → v12`)* |
| **Program Generator** *(independent)* | Draft valid PCP/NBL programs even when another participant transports them | Parsed and validated program syntax | All five platforms *(including Gemini)* |

## Assisted and autonomous transport workflows (§82.2)

PCP separates **who drafts a program**, **who authorizes it**, and **who
transports the HTTP request**:

| Workflow | Who transfers the action? | Example observed |
|---|---|---|
| **Direct selection** | Client follows a server-offered control | ChatGPT, Claude, Grok, DeepSeek following `NEXT` reads; Claude confirming offered delete ticket |
| **User-provided address** | User supplies or pastes a complete address; client retrieves it | Gemini Composition Relay; Claude self-composed `note.5` write (`v7 → v8`) |
| **Human-Click Executor** | Client prepares the program URL; human reviews and opens it | ChatGPT 3-note batch (`note.6–8`, `v9 → v10`); Grok `note.9` write (`v10 → v11`) |
| **Authorized execution** | Client composes and submits the approved program itself | ChatGPT `note.4` (`v6 → v7`); Grok `note.10` (`v11 → v12`) |

## Evidence notes

- **ChatGPT:** Constructed and opened the `note.4` write URL directly via its
  web tool (`NOTE_CREATED`, `v6 → v7`), verified by readback. A separate
  three-note batch (`note.6–8`, `v9 → v10`) used the Human-Click Executor
  workflow. Follow-up navigation varied across earlier and later runs.
- **Grok:** Executed a self-composed write for `note.10` after explicit user
  approval (`v11 → v12`), verified by independent server readback. An earlier
  write (`note.9`, `v10 → v11`) used the Human-Click Executor workflow.
- **Claude:** Autonomously navigated offered reads and executed server-offered
  two-phase deletion (`note.5` staged and confirmed, `v8 → v9`). Creating
  `note.5` from a self-composed URL required the user to paste the URL into
  chat first (`v7 → v8`).
- **DeepSeek:** Followed offered read links in the selected run (another fetch
  attempt failed). It *reported* composing and executing `stage_delete` on
  `note.4` (`v12`), but no independent server ticket evidence was available;
  `note.4` remained readable, which alone does not prove a ticket was issued or
  expired. In an earlier attempt DeepSeek also admitted a claimed link fetch
  never ran — judge outcomes by server receipts and independent readbacks,
  never by client claims alone.
- **Gemini:** Extracted full entry text, decoded `op=` tokens, and drafted
  valid NBL batch URLs (`opt/dry_run` verified). Self-opened follow-up and
  write URLs are blocked by its provenance gate (`PERMISSION_DENIED` /
  `NOT_IN_SEARCH_INDEX`), so state changes rely on Composition Relay or the
  Human-Click Executor workflow.

## Scope caveat

These dated observations describe specific test runs on 2026-12-20 with
particular web-tool modes. A product can reach different levels across its web
tool, cloud browser, and API surfaces; these notes confer no product
certification and do not establish provider-wide success rates.
