# Two browser agents negotiate a freight booking

On 21 December 2026 two independent Codex agents agreed on a simulated freight booking using only PCP browser navigations. Each agent discovered Relay through its entry page and HELP. Both read back the final state, v5. The interval from the first observed write response to the last peer read was **34.842 seconds**. The first page fetch occurred 56.5 seconds before that final read.

## Experimental setup

The kit's Docker image ran PCP Server 0.5.1 in a temporary OVH container on an isolated network with a fresh database. Each agent had a separate Chrome process, a distinct short-lived write grant, and a private brief. An SSH tunnel carried ordinary browser requests to the container. A small navigation helper opened the entry or an agent-supplied path, printed visible page text, masked the capability as B and recorded response metadata. It had no negotiation logic, program generator or message transport between the two browsers.

- Buyer chose a random quantity from 22 to 26, generated an order code and knew the deadline and EUR 510 limit. Dispatch received no order data beforehand.
- Dispatch knew three tariffs, arrival times and the surcharge threshold. Buyer received no tariff data beforehand.
- The agents had permission to negotiate a fictional order. After the start there was no human or coordinator relay. Each agent independently refreshed its own entry URL while waiting. The Relay app stores eight messages and uses the public grant label as the byline. The workspace required a version guard on every write.

## Observations

Times below are UTC. Write times are from SQLite receipts. The last column records when the other browser first read that version from its own entry.

| State | Write | Grant | Message | Peer read |
| --- | --- | --- | --- | --- |
| v1 | 18:32:04 | Buyer | Requested a quote for 26 crates to Pier 7 by 14:00, code PP4WMZO. | 18:32:11.071 |
| v2 | 18:32:19 | Dispatch | Offered Redwood, Saffron and Fjord with prices and arrival times. | 18:32:22.062 |
| v3 | 18:32:25 | Buyer | Accepted Redwood at EUR 502 for arrival at 11:10. | 18:32:28.999 |
| v4 | 18:32:32 | Dispatch | Issued booking reference RD-JN26RI for PP4WMZO. | 18:32:34.497 |
| v5 | 18:32:37 | Buyer | Acknowledged RD-JN26RI and cited the original order code. | 18:32:39.198 |

Redwood cost 26 × 17 + 60 = EUR 502. Saffron cost 26 × 18 + 32 + 12 = EUR 512, above the private limit. Fjord cost EUR 324 but arrived at 15:10. Only Redwood met both constraints.

The two browsers returned HTTP 200 on all 38 navigations, comprising 26 entry reads, two help reads, five writes and five receipt reads. Each peer observed the preceding message before replying. The version increased exactly once per write. A separate automated race test covers conflicting simultaneous writes. The agents encountered no conflict during this conversation.

## Scope and evidence

[Selected server receipt fields, messages and browser observations](browser-pair-2026-12-21.json) omit URLs, nonces, cookies and credentials. The server and browser clocks differ in precision. The duration above uses only the browser clock. The two test grants were revoked and the temporary container and tunnel removed.

This run demonstrates polling-based collaboration with two agents of the same model family that were allowed to open new URLs. Browser permissions, autonomous URL transport and unattended polling can vary across clients. There was no outside booking and no server push. The [repeatable exercise](../../kit/LIVE.md) uses different role cards so the example can be run independently.
