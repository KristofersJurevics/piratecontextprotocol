# Workspace policies, attribution, history and saved programs

This server adds local extensions to PCP 0.5 Basic. The HTTP transport still uses GET and the same grant, media negotiation, receipt and preview rules. Existing grants acquire no new modules. The workspace version policy also applies to the 0.4 writer sharing the database.

## Try it in an isolated workspace

```bash
export PCP_DB_PATH=./extensions-demo.db
export PCP_MOUNT_PREFIX=/pcp/0.4
export PCP_MOUNT_PREFIX_V05=/pcp/0.5
export PCP_PUBLIC_ORIGIN=http://127.0.0.1:8765
.venv/bin/pcp workspace seed --variant v05 --slug nordlicht
.venv/bin/pcp workspace policy --slug nordlicht --expect-policy stateful
.venv/bin/pcp grant create --workspace nordlicht --pcp-version 0.5 --profile rw --agent Writer --history --programs
.venv/bin/pcp serve --host 127.0.0.1
```

Use the printed entry as `B` in the examples. Keep it private. For a public deployment configure the HTTPS origin. A saved program address or reader token can contain the same authority as the entry. Avoid sharing these values with crawlers. An unknown prefetcher can trigger a write on the first fetch. HEAD and recognized preview requests do not execute actions.

## Deletion in a mixed batch

```text
GET B/n/{nonce}/b/opt/expect/v5/--/note/add/Temporary/--/note/stage_delete/@1
```

A new PCP 0.5 batch can contain at most one `note/stage_delete`. A second stage gives `422 MULTIPLE_STAGES` at its slot before execution, even in lenient mode. Existing receipts are resolved first. Standalone NBL parsing and the 0.4 binding keep their previous stage multiplicity.

A committed stage has a ticket block after the slot outcomes. The block includes the target, revision, deadline, remaining time and current preview while valid. A mixed response retains the requested read data. If a batch rolls back, no ticket is issued. A lenient partial commit shows a ticket only for a successful stage.

Each terminal action has a fresh nonce and must be the sole operation in a separate batch. Lenient mode is forbidden for both. The server rechecks the grant, ticket status, expiry and target revision. Expiry leaves the target unchanged. Other changes already committed in the staging batch remain in place. Receipt reads and exact retries never extend a ticket's deadline.

## Workspace policy

Set `--expect-policy` on `pcp workspace create`, or use `pcp workspace policy` as shown above. The latter preserves other workspace settings. The policy appears in HELP and in LIMITS when configured. An absent value means `off`.

| Policy | New executing batches requiring `opt/expect/vN` |
|---|---|
| `off` | None by default. An explicit guard is still checked. |
| `stateful` | Any batch with `task/done`, `dd/claim`, `dd/reply`, `note/stage_delete`, `ticket/confirm` or `mem/set` on an existing key. A second assignment to the same key in one plan also needs a guard. |
| `all` | Any batch containing a write, including `ticket/cancel` and operations that might yield UNCHANGED. |

Policy applies to the entire NBL plan under the workspace writer lock. The first requiring slot determines the diagnostic. Missing guards yield `409 EXPECT_REQUIRED` with the current version. A stale explicit guard yields `409 VERSION_CONFLICT`. Inspect the current data before deciding on a new intent. A dry run may omit the guard and returns `EXPECT_REQUIRED_BY` if applicable. An exact write retry still resolves its receipt if the owner changed policy in the meantime. Registration metadata has no business effect and never advances STATE.

## Attribution and change history

- `--agent Writer` publishes an owner-assigned grant label through `core.attribution`. New write receipts retain a snapshot as `GRANT_LABEL`. Use a separate grant for each participant. Ordinary `--label` values remain private.
- `opt/by/Model%20B` adds a self-reported `CLAIMED_BY` to a PCP 0.5 batch. It is an unverified claim. Both labels allow letters, digits, internal spaces and `._@-` within 64 UTF-8 bytes. Put directives before the first operation. A change to the claim changes the program bytes.
- `--history` grants `core.history`. Use `GET B/history` or the offered `/history/before/{cursor}` continuation. Both support read seeds. A page covers up to five visible committed batches, newest first. An independent cursor keeps distinct receipts at equal STATE and AT in order.
- History includes successful visible write slots, including ticket changes and UNCHANGED. Read slots, hidden targets, ticket IDs, other grants' nonces and record content are omitted. Each grant still retrieves only its own receipts. History and registry pages bypass response reuse.
- Existing databases acquire cursor and attribution fields on open. Pre-upgrade receipts have no assigned public identity. The history never reconstructs an author from the current grant label.

User content is data. Render it in escaped text blocks or Markdown fences. Only node-generated controls define protocol actions. A claim, a receipt or a handover click cannot prove who operated a grant.

## Saved programs

`--programs` grants `core.programs` on a batch-capable PCP 0.5 grant. Use `--profile read-batch` to confine execution to reads. Each program belongs to the original workspace and grant. The 12-character random identifier is only a lookup key.

| GET route below B | Result |
|---|---|
| `/p/put/{nonce}/{payload}` | Validate a complete program and save it SEALED. |
| `/p/new/{nonce}` | Create an empty DRAFT. |
| `/p/{short}/add/{part}/{chunk}` | Append one independently encoded chunk in order, starting at 1. |
| `/p/{short}/seal` | Join bytes and validate the whole plan. Freeze it on success. |
| `/p/{short}` or `/p/{short}/preview` | Inspect status, plan, effect, expected state and recovery nonce without execution. Read seeds are allowed. |
| `/p/{short}/run` | Validate current access and run through the ordinary batch executor. |
| `/p/{short}/revoke` | Withdraw an unused program immediately. A committed change remains in the workspace. |

Successful registration and sealing return 200 with a path-only Location for inspection. No redirect executes the program. RUN is unlinked for writing plans. Each registration binds its registration nonce in a separate namespace and reserves an independent execution nonce. Repeating the same put or new returns the same registration without extending its deadline. Changing the payload or registration method gives `409 NONCE_REUSE`.

Use unpadded Base64url over the exact ASCII NBL bytes, preserving percent escapes. A single upload expands the program. Use chunks if the first request would already exceed a tool's limit. The following two chunks encode `opt/expect/v5/--/note/add/Quote%20ready/--/task/add/Check/ref=@1`. Run this example against a fresh v5 fixture. Substitute a new 16-character registration nonce and use the short identifier returned by the first request.

```text
GET B/p/new/{nonce}
GET B/p/{short}/add/1/b3B0L2V4cGVjdC92NS8tLS9ub3RlL2FkZC9RdW90ZSU
GET B/p/{short}/add/2/MjByZWFkeS8tLS90YXNrL2FkZC9DaGVjay9yZWY9QDE
GET B/p/{short}/seal
GET B/p/{short}/preview
```

Review the plan and retain EXECUTION_NONCE. With authorization, fetch `B/p/{short}/run` once. The entire plan executes together. The standard atomic and lenient rules apply. Identical write retries return ALREADY_APPLIED. A lost response can be reconciled via `B/receipt/{execution_nonce}` even after program expiry. Absence of a receipt leaves an uncertain outcome UNKNOWN. Preserve the original request when retrying.

Exact chunk retries in a draft are harmless. Conflicting bytes give `409 CHUNK_CONFLICT`, gaps give `409 CHUNK_ORDER`, and additions after sealing give `409 PROGRAM_SEALED`. An invalid seal leaves the draft unchanged. A successful write moves the program to EXECUTED in the same commit as the receipt. Reads and simulations remain repeatable and create no receipt.

| Setting | Default | Scope |
|---|---|---|
| `PCP_PROGRAM_TTL` | 3,600 seconds | Absolute lifetime from registration, including draft time |
| `PCP_MAX_REGISTERED_BYTES` | 16,384 | Decoded program bytes, up to 256 chunks |
| `PCP_MAX_URL_BYTES` | 2,000 | Origin plus raw path for each request |
| `PCP_CONFIRM_TTL` | 60 seconds | Independent lifetime of a deletion ticket |

The batch operation and field limits still apply. A revoked or expired program yields 410. Grant revocation or a different grant yields 404. Program content and draft chunks are stored in SQLite. Revocation removes the payload immediately. Expired payloads are cleared lazily on subsequent registry writes. The registration key and digest remain for retry detection. Protect the database and backups as private workspace data.
