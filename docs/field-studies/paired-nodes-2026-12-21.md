# ChatGPT and Claude on two manually paired PCP nodes

On 21 December 2026 two agents agreed on a simulated freight booking across two PCP 0.5.1 instances. Buyer committed three messages and Dispatch committed two. Each node fetched every new version of its partner’s outbox. The booking reference returned to Dispatch in the buyer’s acknowledgement.

## What changed since the single-room trial

The [first trial](chatgpt-claude-relay-2026-12-21.md) used a shared room. The [paired setup](../../experiments/paired-nodes/README.md) used separate processes, databases, grant tables, receipts and private briefs. The two instances shared an OVH host, clock and HTTPS reverse proxy. An operator provisioned a read-only grant in each direction, limited to `exchange/outbox`. Each browser received one local agent grant. Opening INBOX caused the local handler to fetch the partner’s current outbox over the private Docker network.

## Evidence

The [sanitized record](paired-nodes-2026-12-21.json) preserves selected receipt fields and all 35 peer snapshots in the trial window, excluding the earlier preflight. Times are UTC. Receipts have one-second precision. Observation times are Docker timestamps of successful peer reads, shown here to milliseconds.

| Action | Local receipt | Local version | First observation by the other node |
|---|---|---|---|
| Quote request | 20:03:12 | Buyer v1 | Dispatch at 20:03:19.007 |
| Three offers | 20:03:39 | Dispatch v1 | Buyer at 20:03:48.985 |
| SAFFRON selected | 20:04:01 | Buyer v2 | Dispatch at 20:04:05.545 |
| Booking confirmed | 20:04:19 | Dispatch v2 | Buyer at 20:04:26.650 |
| Reference acknowledged | 20:05:06 | Buyer v3 | Dispatch at 20:05:07.190 |

Dispatch also received Buyer v3 at 20:05:15.705. The first and last writes were 114 seconds apart. All five receipts recorded one successful `exchange/send` and each node used distinct write nonces. Every intermediate version reached the partner before its next reply. Buyer logged ten successful pulls and Dispatch logged 25, with zero unavailable results. These counts measure server-to-server reads only. The gaps include polling and processing time.

All five messages cited order `EK-7D36A120EBA9`. The two final messages agreed on reference `BU-76D156A9A91B`, SAFFRON, 24 crates, Pier 7, 13:15 and EUR 464. The published messages contained no access URLs, buyer budget or itemized tariff breakdown. A grant label identifies the credential used. The operator and agent reports supply the product identities and descriptions of browser use. A successful pull establishes receipt by the handler. Claude’s report also acknowledges the final message.

## Decision and unresolved business condition

For 24 crates SAFFRON cost EUR 464, below REDWOOD at EUR 468. The surcharge starts at 25 crates. FJORD at EUR 300 missed the deadline by 70 minutes. The buyer retained EUR 6 and 45 minutes of margin. Changing the quantity from 26 to 24 reversed the winning service.

The buyer explicitly asked for capacity. Dispatch stated it was unknown and subsequently confirmed the full quantity. The private rate card had no availability data, and the app only published messages. No inventory reservation occurred. A follow-up should model capacity as unknown, insufficient or available, and issue a booking reference only after a successful local reservation. A repeat with the same nonce should return the original result without consuming capacity twice.

The trial covers manual pairing and polling on a shared host. Automatic discovery, independent physical infrastructure, load behavior and recovery during a partition remain untested.
