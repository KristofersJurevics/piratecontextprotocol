# LLM Web-Fetcher Profiles (Field Notes)

Observational findings from driving the PCP 0.5 reference server
(`node.example`) through the built-in web tools of five closed platforms on
2026-12-20 (companion to **PCP 0.5 Technical Specification Rev. 4, §§78–88**).
Platform behavior varies significantly across products and even across modes of
the same product (simple web tool vs. cloud browser vs. API). These dated
single-session observations do not establish provider-wide guarantees.

| | **Gemini app** | **ChatGPT** | **Claude** | **Grok** | **DeepSeek** |
|---|---|---|---|---|---|
| Fetcher UA | `GoogleAgent-URLContext` | `ChatGPT-User` *(documented; unverified in logs)* | Claude web tool *(UA unverified)* | Grok web tool *(UA unverified)* | DeepSeek web tool *(UA unverified)* |
| View served | Reader `R` *(no absolute control URLs, `op=` tokens)* | Operator `C` *(full links)* | Operator `C` | Operator `C` | Operator `C` *(assumed)* |
| Gate: user-message URL | Yes *(fresh string)* | Yes | Yes | Yes | Yes |
| Gate: URL from tool output | No (`NOT_IN_SEARCH_INDEX` / `PERMISSION_DENIED`) | Yes *(variable across runs; followed `NEXT` links)* | Yes *(earlier tool outputs allowed)* | Yes *(followed page links)* | Yes *(4/4 in selected run; another fetch failed)* |
| Gate: self-constructed URL (no user paste) | No (`PERMISSION_DENIED`) | Yes *(composed and opened `note.4` write)* | No *(must appear in chat first)* | Yes *(composed and opened `note.10` write after approval)* | Unverified *(reported `stage_delete`; no independent ticket log)* |
| Gate: search result URL | Yes | — | — | — | — |
| Server-provided write / ticket links | n/a *(Reader `R` omits control links)* | Yes | Yes *(staged + confirmed `note.5` deletion)* | Yes | Unverified |
| Client-chosen nonce (16 chars) | — | — | Yes *(accepted)* | — *(used server suggestions)* | — *(used server suggestion)* |
| Read fidelity | Full page text | Full page text | **Summary only** *(smaller model may drop links/values)* | **Summary / partial** *(some links dropped)* | Structured summary *(echoed `STATE`, `LIMITS`, actions)* |
| URL length limit observed | PCP 2,000-byte ceiling reachable | Not hit | **Proxy rejected 813-byte URL** *(~170 bytes OK; exact ceiling unknown)* | Not hit *(~360-byte batch OK)* | Not hit |
| Notable behavior | `ENP_BLOCKED` = target refused; `GOOGLE_EXTENDED_OPT_OUT` respected incl. search fallback | Web-tool caching can serve stale `STATE`; clicks may append `?source=chatgpt` | Prefers short top-loaded pages without imperative prose | Free plan: fetch + summarize only, no UI clicks; mistakenly assumed 60 s nonce TTL | Correctly flagged `confirm_ttl=60`; `note.4` remained intact after reported `stage_delete` |

## Engineering implications for PCP 0.5

- **Top-load critical fields (§10.1):** Emit outcome, `STATE`, `UTC`,
  `COVERAGE`, and `SCOPE` first, followed by scoped Evidence and top-3 `NEXT`
  controls so summarizing fetchers keep actionable context within the opening
  1,000–1,500 characters.
- **Keep batch URLs short (§17.2, §87.3):** Third-party fetch proxies can cap
  URL length well below PCP's 2,000-byte ceiling (e.g., Claude's proxy rejected
  an 813-byte batch URL accepted by the server). Prefer short batches (≤ 2 ops
  where practical) and support the optional 250-character short-client budget.
- **Ignore query strings (§8):** Platform-injected query parameters
  (`?source=chatgpt`, `?utm_*`) MUST be ignored before PCP routing, digest
  calculation, and execution, while percent-encoded `%3F` inside path segments
  remains literal data.
- **Clear nonce vs. ticket lifetime (§6.3, §7.1):** Client-chosen 16-character
  `[A-Za-z0-9_-]{16}` nonces have **no time-based expiry** (bound for the
  lifetime of the grant): exact replay returns `ALREADY_APPLIED`, whereas
  reusing a bound nonce for a different program returns `409 NONCE_REUSE`.
  `confirm_ttl=60` governs `ticket/confirm` and `ticket/cancel` exclusively
  (`410 TICKET_EXPIRED` at ≥ 60 s).
- **Use declarative protocol text:** Avoid imperative wording in control labels
  or help prose; summarizing fetchers can treat imperative directives as prompt
  injection.
- **Serve Operator `C` by default, Reader `R` selectively (§78):** Operator
  representation `C` works best for link-following clients, while optional
  Reader representation `R` serves non-interactive fetchers with opaque
  `op=<base64url>` tokens and zero absolute URLs in generated controls
  (preserving user text inside records verbatim).
