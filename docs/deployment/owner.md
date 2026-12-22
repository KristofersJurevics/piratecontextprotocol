# Node administration

## Web sign-in for the node owner

Run the following on the host with the same `PCP_DB_PATH` as the service. In a container use `docker compose exec pcp pcp admin setup`. The CLI prompts for a password of at least 15 characters twice. There is one account per node database. Only the CLI can create or reset it.

```bash
export PCP_PUBLIC_ORIGIN=https://node.example
pcp admin setup --username admin
pcp serve --host 127.0.0.1
```

Open `https://node.example/pcp/admin`. Forward `/pcp/admin` and its subpaths to the PCP listener over HTTPS, preserving the original host, path and scheme. The Caddy template already does this. Run trusted applications only on the same origin. On a local machine use `http://127.0.0.1:8765/pcp/admin`. The admin namespace returns 404 until setup. The agent quickstart and capability URLs continue to use GET and HEAD without a login.

The password is stored as an Argon2id hash in a separate, owner-only file alongside the workspace database, e.g. `pcp.db.admin.db`. Keep that file private and persistent. Sessions last up to 12 hours or 30 days when **Keep me signed in** is checked. **Sign out** ends the current session. Admin changes use same-origin POSTs with session-bound CSRF protection. Failed logins are throttled.

Use `pcp admin reset-password` to change the password and revoke every admin session. This leaves agent grants intact. Both commands accept `--password-stdin` for a private pipe. Keep passwords out of command arguments and URLs.

## Local cockpit

Run the optional owner UI on [127.0.0.1:8766](http://127.0.0.1:8766/). Choose one of these commands.

```bash
.venv/bin/pcp cockpit --demo     # Disposable Nordlicht workspace and synthetic agents
.venv/bin/pcp cockpit            # Use PCP_DB_PATH (default ./pcp.db)
```

Use `--port` to change the local port. The regular cockpit shares the server database and uses `PCP_PUBLIC_ORIGIN` for copied URLs when configured. Otherwise the URLs point to the local listener.

Opening **Demo Workspace** starts a separate temporary Nordlicht database on first use. While exploring the demo, the tools use the sample data. **Exit demo** returns to the local database. Running `pcp cockpit --demo` starts the whole cockpit with disposable data. Stopping the process discards the sample changes in both modes.

- **Server** shows listener uptime, request volume, active grants across all workspaces, database size and free disk space. Choose a one-hour or 24-hour chart. An empty local chart offers a test read of the quickstart.
- **Links & Access** groups the link builder, grants and activity. Select a workspace name to switch or create a workspace.
- Use **Grants** to issue, copy or revoke access. New entry URLs stay in the current browser tab. Paste an older URL to use it again, since SQLite stores only the capability hash.
- Open **Activity** to filter committed receipts by grant and operation. Inspect active deletion tickets on **Activity** or **Demo Workspace**.
- Use **Developer → NBL Playground** with a batch-capable 0.5 grant to inspect a plan, run a simulation or execute it through PCP. Enable **Save programs as short URLs** on the grant for short previews and automatic chunking.
- **Developer → Protocol Inspector** lists node routes and lets you search the operation registry. **Documentation** includes local examples and the agent quickstart.
- **Settings** shows the local process configuration and limits. Copy the environment values for deployment. Saving the workspace version policy takes effect immediately on the shared database.
- **Applications → Install application** manages locally installed packages and offers the offline Weather example. **Create application** generates a starter ZIP. Choose an application to configure its first fetch and compile a link.
- **Applications → Share files** lets you review local text files and [share a temporary snapshot](../applications/sharing.md). Use the **(?)** buttons throughout the dashboard for explanations.
- **Applications → PCP → Anything** connects a read-only JSON endpoint, inspects the response and lets you choose which fields to share. [Open the guide](../applications/anything.md).
- **Applications → PCP → MCP** discovers tools, saves reusable mappings and shares selected results from an owner-approved read. [Try the offline examples](../applications/mcp.md).

The cockpit uses bundled assets and vanilla JavaScript. The loopback listener uses the same sign-in when started with a configured administrator. Restart any running local cockpit after initial setup. Without an administrator, the local tool and the disposable demo open directly. Keep those listeners private. The demo inside the web admin UI requires an active admin session.

## Keeping or removing MCP data

With the default database, the node saves applications under `pcp.db.apps/` and reusable mappings under `pcp.db.apps/.mappings/`. Include hidden files when backing up that directory. Treat backups as private because they may include captured results and fixed input values.

| To do this | Choose |
| --- | --- |
| Stop one agent link | **Links & Access → Grants → Revoke** |
| Pause all links to a saved snapshot | **Applications → Install application → Disable** |
| Delete the saved snapshot and disconnect its links | **Applications → Install application → Remove** |
| Forget the saved input rules and field paths | Reconnect to the tool and choose **Delete mapping** |
| End a temporary file share | **Stop sharing** in the tab that created it |

Deleting a mapping leaves previously saved snapshots intact. A recipient may already have copied a result.

## Reading the server status

A standalone `pcp serve` process publishes a local report next to its SQLite file, e.g. `pcp.db.metrics.json`. Share the database directory with the cockpit for that report. A single listener writes it every five seconds, independently of request handling. A stopped service or a missing heartbeat for 15 seconds shows as offline. Without a report, the cockpit measures its own built-in PCP endpoint and labels it accordingly. No public metrics endpoint is added.

The report contains timestamps, running state and rolling counts per minute (requests, HTTP errors and reader requests). It contains no paths, grant IDs, agent strings or content. Each window includes the current partial minute. Health checks, robots.txt, cockpit polling and static assets are excluded. Receipts and active grants are database totals, independent of listener traffic.

**Check now** requests only the configured HTTPS origin’s versioned `/healthz` endpoint. It checks the PCP response and does not follow redirects. **Copy test prompt** lets you verify a real external reader separately. A healthy endpoint can still return 404 for a revoked, expired, unknown or differently bound grant. Use **Check a link** against the corresponding database. The browser extracts the capability locally and sends only its digest to the owner endpoint. It never follows the submitted URL.

## Compile a chatbot link

1. Open **Links & Access** (or **Build link** in Demo Workspace). Set the agent label, access and lifetime.
2. Choose a first-page preset or arrange notes, tasks, posts and memory yourself. Give the page a title, add context and prioritize up to three eligible NEXT actions. The preview uses the same server projection with an inert placeholder capability. Check Operator and Reader output, Markdown, HTML or the estimated first 1,000 characters.
3. Choose **Compile link** once. The server issues a new, individually revocable PCP 0.5 grant. Its entry URL contains just the capability. The layout lives in SQLite. Current records are fetched again on subsequent reads. A picked list stores IDs, so it can also include older records beyond the normal first page.
4. Keep **Fat landing page** as the destination or start at an offered read. Add a message and use **Copy for chat** to copy both the message and URL. **Copy link** copies just the address. A fresh address adds a read seed where supported. The message stays in the browser tab until you share it. The page brief is visible to anyone holding the grant.
5. Under **Grants**, use **For chat** to share again, **New link from these settings** to make a separate version, or **Revoke grant** to withdraw access.

**Access and page content are separate.** A whole-workspace link can retrieve records omitted from the first page. Choose **Selected records only** to limit follow-up reads, lists and searches to the chosen IDs and keys. These links are read-only. Choosing a different starting destination preserves the grant's permissions.

For a remote chatbot, run the ordinary PCP listener on a reachable host. Configure the cockpit with the same database, route prefix and `PCP_PUBLIC_ORIGIN` as that listener. Nested admin demo addresses also require the owner's session. Create a normal grant for a remote chatbot.
