# Nordlicht / deletion preview

PCP: 0.5 | NBL: 0.1

STATE: v5 | UTC: 2026-12-20T12:00:00Z

COVERAGE: COMPLETE | SCOPE: ticket target

```text
RESULT: OK | CODE: BATCH_EXECUTED | MODE: atomic | OPS: 1/1
EXECUTED_STATE: v5 | CURRENT_STATE: v5 | AT: 2026-12-20T11:59:48Z
@1 OK | note/stage_delete | OBJECT: note.3 | CODE: DELETE_STAGED
TICKET: t_BBBBBBBBBBBBBBBBBBBBBQ | EXPIRES_AT: 2026-12-20T12:00:48Z | REMAINING_SECONDS: 48
TARGET: note.3 | REVISION: 1 | EFFECT: delete note.3
PREVIEW: Straße der Forschung
```

## NEXT

- NOTE_3 · Read note 3 · READ <https://node.example/pcp/0.5/AAAAAAAAAAAAAAAAAAAAAA/s/R000000000000060/read/note/3>
- CANCEL · Cancel deletion of note.3 · WRITE `https://node.example/pcp/0.5/AAAAAAAAAAAAAAAAAAAAAA/n/R000000000000061/b/ticket/cancel/t_BBBBBBBBBBBBBBBBBBBBBQ`
- CONFIRM · Confirm deletion of note.3 · WRITE `https://node.example/pcp/0.5/AAAAAAAAAAAAAAAAAAAAAA/n/R000000000000062/b/ticket/confirm/t_BBBBBBBBBBBBBBBBBBBBBQ`

MODULES: core.read core.write nbl.batch std.note std.task std.memory std.board std.ticket core.next

LIMITS: max_url_bytes=2000 max_batch_ops=10 max_text_bytes=1024 confirm_ttl=60

## MORE

- RECEIPT · Retrieve stored result · READ <https://node.example/pcp/0.5/AAAAAAAAAAAAAAAAAAAAAA/s/R000000000000063/receipt/X123456789012345>
- HELP · Read command reference · READ <https://node.example/pcp/0.5/AAAAAAAAAAAAAAAAAAAAAA/help>
- REFRESH · Refresh workspace · READ <https://node.example/pcp/0.5/AAAAAAAAAAAAAAAAAAAAAA/s/R000000000000064>

NONCES: R000000000000065 R000000000000066 R000000000000067
