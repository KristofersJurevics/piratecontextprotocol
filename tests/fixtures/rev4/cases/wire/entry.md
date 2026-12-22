# Nordlicht

PCP: 0.5 | NBL: 0.1

STATE: v5 | UTC: 2026-12-20T12:00:00Z

COVERAGE: COMPLETE | SCOPE: Nordlicht

```text
note.1 | EUR 16 each, previously EUR 14
note.2 | 500 copies confirmed
QUOTE | EUR 8000, previous EUR 7000, delta +1000 | SOURCES: note.1 note.2
note.3 | Straße der Forschung
SAVED SEARCH: STRASSE | HIT: note.3 | MORE: false
task.3 | OPEN | Review the quote
task.2 | DONE | Collect evidence
task.1 | DONE | Set quantity
dd.1 | OPEN | Verify the new quote
mem.status | Quote awaiting review
```

## NEXT

- REVIEW · Read price, quantity, task and post together · READ <https://node.example/pcp/0.5/AAAAAAAAAAAAAAAAAAAAAA/n/R000000000000012/b/note/read/1/--/note/read/2/--/task/read/3/--/dd/read/1>
- TASK_3 · Read task 3 · READ <https://node.example/pcp/0.5/AAAAAAAAAAAAAAAAAAAAAA/s/R000000000000006/read/task/3>
- SEARCH · Find STRASSE in the notes · READ <https://node.example/pcp/0.5/AAAAAAAAAAAAAAAAAAAAAA/n/R000000000000013/b/note/search/STRASSE>

MODULES: core.read core.write nbl.batch std.note std.task std.memory std.board std.ticket core.next

LIMITS: max_url_bytes=2000 max_batch_ops=10 max_text_bytes=1024 confirm_ttl=60

## COMMANDS

- `WRITE note/add/TEXT → note`
- `READ note/read/ID.note → note`
- `READ note/search/TEXT → list`
- `WRITE note/stage_delete/ID.note → ticket`
- `WRITE task/add/TEXT[/prio=PRIO][/due=DATE][/ref=REF] → task`
- `READ task/read/ID.task → task`
- `WRITE task/done/ID.task → task`
- `WRITE mem/set/KEY/TEXT → memory`
- `READ mem/read/KEY → memory`
- `WRITE dd/post/TEXT[/ref=REF] → dd`
- `WRITE dd/claim/ID.dd → dd`
- `WRITE dd/reply/ID.dd/TEXT[/ref=REF] → dd`
- `READ dd/read/ID.dd → dd`
- `WRITE ticket/confirm/TICKET → void`
- `WRITE ticket/cancel/TICKET → void`

## MORE

- NOTES · List notes · READ <https://node.example/pcp/0.5/AAAAAAAAAAAAAAAAAAAAAA/s/R000000000000001/list/notes>
- NOTE_3 · Read note 3 · READ <https://node.example/pcp/0.5/AAAAAAAAAAAAAAAAAAAAAA/s/R000000000000002/read/note/3>
- NOTE_2 · Read note 2 · READ <https://node.example/pcp/0.5/AAAAAAAAAAAAAAAAAAAAAA/s/R000000000000003/read/note/2>
- NOTE_1 · Read note 1 · READ <https://node.example/pcp/0.5/AAAAAAAAAAAAAAAAAAAAAA/s/R000000000000004/read/note/1>
- TASKS · List tasks · READ <https://node.example/pcp/0.5/AAAAAAAAAAAAAAAAAAAAAA/s/R000000000000005/list/tasks>
- TASK_2 · Read task 2 · READ <https://node.example/pcp/0.5/AAAAAAAAAAAAAAAAAAAAAA/s/R000000000000007/read/task/2>
- TASK_1 · Read task 1 · READ <https://node.example/pcp/0.5/AAAAAAAAAAAAAAAAAAAAAA/s/R000000000000008/read/task/1>
- BOARD · List posts · READ <https://node.example/pcp/0.5/AAAAAAAAAAAAAAAAAAAAAA/s/R000000000000009/list/board>
- DD_1 · Read board item 1 · READ <https://node.example/pcp/0.5/AAAAAAAAAAAAAAAAAAAAAA/s/R000000000000010/read/dd/1>
- QUOTE · Read both quote sources in one request · READ <https://node.example/pcp/0.5/AAAAAAAAAAAAAAAAAAAAAA/n/R000000000000011/b/note/read/1/--/note/read/2>
- STATUS · Read status revision · READ <https://node.example/pcp/0.5/AAAAAAAAAAAAAAAAAAAAAA/n/R000000000000014/b/mem/read/status>
- HELP · Read command reference · READ <https://node.example/pcp/0.5/AAAAAAAAAAAAAAAAAAAAAA/help>
- REFRESH · Refresh workspace · READ <https://node.example/pcp/0.5/AAAAAAAAAAAAAAAAAAAAAA/s/R000000000000015>

NONCES: R000000000000016 R000000000000017 R000000000000018
