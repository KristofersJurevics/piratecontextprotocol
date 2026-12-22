# PCP → Anything

Connect an existing JSON API to PCP without writing a Python handler. The first adapter in PCP Server 0.5.4 publishes a read-only operation. You choose the endpoint and the fields to share. The agent gets a regular PCP link and can use it with a browser.

## First connection

1. Open `pcp cockpit` on your machine, or sign in at `/pcp/admin/` on your own node. Use the regular workspace. The disposable demo has no external connectors.
2. Choose **Applications → PCP → Anything**. Click **Use the PCP release feed** to prefill a working endpoint, then **Inspect response**. This sends a real GET from the server to `https://pcp.cx/try/manifest.json`.
3. Pick `server.version` and `protocol`. Give the first field the public name `server_version`. Unchecked fields stay out of the application.
4. Choose **Create application**. If your node has no workspace, create one. In the link builder, choose which of the installed fields to show and check the preview. Click **Compile link** and open the resulting URL.

The first page shows the current values. HELP advertises `releases/read`. The application fetches fresh data on each read. A changed upstream value does not advance the local workspace version.

## Let an agent supply a value

Put a placeholder such as `{city}` in a path or query value and enter its default in the form. For a service you control, the endpoint might look like this.

```text
https://api.example.org/forecast?city={city}&units=metric
```

An application with ID `forecast` advertises `forecast/read/{city}`. An agent can choose other cities on subsequent requests. The server encodes the supplied value and keeps the configured origin fixed. The first-page default does not restrict the agent to that value. If only one value is allowed, use a fixed URL with no placeholder.

The adapter accepts up to eight named text parameters. Parameter names use lowercase letters, digits and underscores and start with a letter. Their order in the operation follows the order of the default inputs. The picker shows up to 128 scalar fields, including values inside objects and arrays. Choose up to 32. Array positions refer to the current response. If a selected value disappears or becomes an object, the call fails with `SOURCE_UNAVAILABLE`.

## Operating the connection

Use side-effect-free endpoints. Inspecting, previewing and opening a link can each fetch the source. Keep credentials and personal information out of endpoint URLs and defaults. The adapter stores its configuration beside the database in `*.apps/`. It sends a GET without forwarding browser cookies or agent credentials. The upstream service will see the request and its parameters.

Public HTTPS endpoints work when the node has network access. To opt in to an internal API, set `PCP_ANYTHING_ORIGINS` on the server and cockpit processes to a comma-separated list of exact origins including scheme and port. Restart the processes after a change. For example, `http://127.0.0.1:8081` allows a service on that listener. Inside Docker, loopback refers to the current container. Use the service's network name on a private Docker network instead.

The endpoint must return HTTP 200 and JSON with a JSON media type. Redirects are rejected. The response limit is 256 KiB. DNS or connection failures and invalid responses produce a generic error for the agent. The upstream response body is never used as a diagnostic.

**Applications → Install application** lists your installed connections. Disabling a connection pauses all its links. Removing and reinstalling a connection gives it a new identity, so old links remain invalid. Revoke a single link under **Links & Access**.

For authenticated services, writes or custom business logic, use the [application interface](https://pcp.cx/try/applications.html). For [MCP snapshots](https://pcp.cx/try/mcp.html), choose **Applications → PCP → MCP**.
