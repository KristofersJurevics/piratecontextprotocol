# Nordlicht / task.3

PCP: 0.5 | NBL: 0.1

STATE: v6 | UTC: 2026-12-20T12:00:00Z

COVERAGE: COMPLETE | SCOPE: task.3

```text
task.3 | DONE | Review the quote
```

## NEXT

- QUOTE · Read both quote sources in one request · READ <https://node.example/pcp/0.5/AAAAAAAAAAAAAAAAAAAAAA/n/R000000000000030/b/note/read/1/--/note/read/2>
- TASKS · List tasks · READ <https://node.example/pcp/0.5/AAAAAAAAAAAAAAAAAAAAAA/s/R000000000000031/list/tasks>
- BOARD · List posts · READ <https://node.example/pcp/0.5/AAAAAAAAAAAAAAAAAAAAAA/s/R000000000000032/list/board>

MODULES: core.read core.write nbl.batch std.note std.task std.memory std.board std.ticket core.next

LIMITS: max_url_bytes=2000 max_batch_ops=10 max_text_bytes=1024 confirm_ttl=60

## MORE

- ENTRY · Workspace · READ <https://node.example/pcp/0.5/AAAAAAAAAAAAAAAAAAAAAA/s/R000000000000033>
- HELP · Read command reference · READ <https://node.example/pcp/0.5/AAAAAAAAAAAAAAAAAAAAAA/help>
- REFRESH · Refresh this view · READ <https://node.example/pcp/0.5/AAAAAAAAAAAAAAAAAAAAAA/s/R000000000000034/read/task/3>
