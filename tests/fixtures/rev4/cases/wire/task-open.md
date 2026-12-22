# Nordlicht / task.3

PCP: 0.5 | NBL: 0.1

STATE: v5 | UTC: 2026-12-20T12:00:00Z

COVERAGE: COMPLETE | SCOPE: task.3

```text
task.3 | OPEN | Review the quote
```

## NEXT

- QUOTE · Read both quote sources in one request · READ <https://node.example/pcp/0.5/AAAAAAAAAAAAAAAAAAAAAA/n/R000000000000020/b/note/read/1/--/note/read/2>
- PREVIEW_3 · Preview completion of task.3 · PREVIEW <https://node.example/pcp/0.5/AAAAAAAAAAAAAAAAAAAAAA/n/R000000000000021/b/opt/expect/v5/--/opt/dry_run/--/task/done/3>
- COMPLETE · Complete task.3 · WRITE `https://node.example/pcp/0.5/AAAAAAAAAAAAAAAAAAAAAA/n/R000000000000022/b/opt/expect/v5/--/task/done/3`

MODULES: core.read core.write nbl.batch std.note std.task std.memory std.board std.ticket core.next

LIMITS: max_url_bytes=2000 max_batch_ops=10 max_text_bytes=1024 confirm_ttl=60

## MORE

- ENTRY · Workspace · READ <https://node.example/pcp/0.5/AAAAAAAAAAAAAAAAAAAAAA/s/R000000000000023>
- HELP · Read command reference · READ <https://node.example/pcp/0.5/AAAAAAAAAAAAAAAAAAAAAA/help>
- REFRESH · Refresh this view · READ <https://node.example/pcp/0.5/AAAAAAAAAAAAAAAAAAAAAA/s/R000000000000024/read/task/3>
