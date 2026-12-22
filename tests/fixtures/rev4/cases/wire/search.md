# Nordlicht / saved search

PCP: 0.5 | NBL: 0.1

STATE: v5 | UTC: 2026-12-20T12:00:00Z

COVERAGE: COMPLETE | SCOPE: search STRASSE

```text
RESULT: OK | CODE: BATCH_EXECUTED | MODE: atomic | OPS: 1/1 | CURRENT_STATE: v5
@1 OK | note/search | CODE: SEARCH_RESULT | IDS: note.3 | MORE: false
TERM: STRASSE | MATCH: Straße der Forschung
```

## NEXT

- NOTE_3 · Read note 3 · READ <https://node.example/pcp/0.5/AAAAAAAAAAAAAAAAAAAAAA/s/R000000000000050/read/note/3>
- NOTES · List notes · READ <https://node.example/pcp/0.5/AAAAAAAAAAAAAAAAAAAAAA/s/R000000000000051/list/notes>
- QUOTE · Read both quote sources in one request · READ <https://node.example/pcp/0.5/AAAAAAAAAAAAAAAAAAAAAA/n/R000000000000052/b/note/read/1/--/note/read/2>

MODULES: core.read core.write nbl.batch std.note std.task std.memory std.board std.ticket core.next

LIMITS: max_url_bytes=2000 max_batch_ops=10 max_text_bytes=1024 confirm_ttl=60

## MORE

- HELP · Read command reference · READ <https://node.example/pcp/0.5/AAAAAAAAAAAAAAAAAAAAAA/help>
- REFRESH · Refresh workspace · READ <https://node.example/pcp/0.5/AAAAAAAAAAAAAAAAAAAAAA/s/R000000000000053>

NONCES: R000000000000054 R000000000000055 R000000000000056
