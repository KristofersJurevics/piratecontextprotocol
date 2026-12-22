# Share selected text files with an agent

[Open PCP Link](https://pcp.cx/share) in a browser, or choose **Applications → Share files** in the PCP dashboard. Your device connects out to the relay. You can leave your router as it is.

1. Click **Choose folder** or **Choose files**. For a first test, create a file called `sample.txt` with a few lines of invented data. Folder contents start unchecked.
2. Select the files and click **Review selection**. Check the names and the full text for anything private. Only the text in this preview can be shared. Later edits need a new link.
3. Pick a lifetime and click **Create link**. **Copy for chat** copies the link and a request to summarize the files. Paste it into a chat with web access. Keep the original tab open while the agent reads.
4. Click **Stop sharing** to end access. Leaving the page or losing the connection also ends the share. The relay enforces a ten-minute maximum even if your browser goes to sleep.

The browser accepts up to 12 UTF-8 files within 32 KiB including names and formatting. Supported extensions are `.txt`, `.md`, `.csv`, `.tsv`, `.json`, `.rst`, `.yaml`, `.yml`, `.toml`, `.py`, `.js` and `.ts`. Choose distinct names. Folder paths are omitted. The picker skips dotfiles and lists up to 500 eligible files.

## Who can read the files?

Anyone with the URL can read and save the snapshot while it is active. The relay at pcp.cx can see the selected names and text on request. The relay keeps active connections in memory and has no file archive. The browser, chat provider or recipient may keep copies, even after you stop sharing. Use non-sensitive material you have permission to share. Leave out passwords, personal information and private keys.

A reader can request the snapshot again or open HELP. It cannot browse the folder, edit files or run commands. The reader needs permission to open the URL. If a chat cannot fetch it, check the page is still open and the countdown is running.

## Terminal

With PCP server 0.5.5 or later installed, run `pcp link share sample.txt --ttl 300`. Check the preview and confirm with `y`. Press Ctrl+C to stop early.

## Run a relay

For a local test, start `pcp link relay --origin http://127.0.0.1:8790` and run `pcp link share sample.txt --relay http://127.0.0.1:8790` in another terminal. Only local clients can open that link.

For a public relay, use a dedicated HTTPS origin and a single relay process. Set `PCP_LINK_ORIGIN` on the dashboard server to the relay origin. Browser connections must come from that same origin or a loopback dashboard. The terminal client also accepts `--relay`. The optional `link` profile in the Caddy Compose example shows an isolated container. Set the hostname in the Compose file and enable the commented proxy block before starting it with `docker compose --profile link up -d`. Allow WebSocket upgrades and exclude private URLs from logs.

This experimental file profile uses `pcp-files.v1` on `/link/files/v1` and read-only PCP 0.4 entry URLs. It implements a limited subset of the [PCP Link design](https://pcp.cx/try/link.html) with a separate browser handshake. You can also share [MCP tool results](https://pcp.cx/try/mcp.html). Live tool execution remains a proposal.
