# Reusing an MCP mapping with a changing backlog

On 22 December 2026 we used PCP Server 0.5.7 and the Backlog MCP server on the same machine. We ran a separate copy of the Backlog backend with a fresh database and synthetic tickets. A browser drove the PCP owner dashboard. An HTTP client then read the generated PCP links.

The first link returned two tickets. After a third ticket matched the filter, a new link returned three. **Opening the first link again still returned the original two.**

## What the owner selected

The test board started with four high-priority tickets.

| Key | Title | Type | Status | Matches |
| --- | --- | --- | --- | --- |
| BL-1 | Alpha | task | todo | Yes |
| BL-2 | Beta | task | review | Yes |
| BL-3 | Gamma | task | done | No |
| BL-4 | Delta | bug | todo | No |

1. In **Applications → PCP → MCP**, we connected to the local Streamable HTTP endpoint with a test token and clicked **Discover tools**.
2. We chose `list_issues`, checked `todo` and `review` under `status` and selected `task` under `type`. We reviewed the arguments and clicked **Run once**.
3. In **Columns**, we selected only `issues[*].key` and `issues[*].title`. We clicked **Save mapping**, then **Create application → Compile link**.
4. We added BL-5, a task named Epsilon in `todo`, directly to the test board. We reconnected, chose the same tool and checked that the saved filters and columns were restored.
5. We approved a new read, created a second application and compiled a second link. We fetched both links again with `Accept: text/markdown`.

## What the reader received

These are the selected data rows from the two responses, in the order returned by Backlog. The capability URLs are omitted.

**First link, read again after BL-5 was added**

```text
issues_key | ["BL-1", "BL-2"]
issues_title | ["Alpha", "Beta"]
```

**Second link**

```text
issues_key | ["BL-5", "BL-1", "BL-2"]
issues_title | ["Epsilon", "Alpha", "Beta"]
```

The reader received neither excluded ticket. The checks also verified that ticket descriptions, priority, the MCP endpoint and its token stayed out of both responses.

## Other checks

The same browser session selected the five status counts from `backlog_overview` using the `columns` group and a `count` filter. It also read a ticket with `get_issue`, retrieved its description with `read_text` and checked the sample chat and benchmark with `chat_list` and `benchmark_list`. `list_questions` returned an empty list. That check covered empty results only.

The production service was queried for its catalog only. This exercise covered owner-approved reads and snapshot sharing. Live calls by agents, remote writes and production load were outside the test.

To repeat the snapshot comparison without Backlog, use the [Library example](../applications/mcp.md). Set the first limit to 2, save the mapping and compile a link. Repeat with a limit of 3 and a new application ID. Open both links to compare their rows.
