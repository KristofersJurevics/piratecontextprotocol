# ChatGPT and Claude negotiate a simulated freight booking over PCP

On 21 December 2026 the operator supplied separate browser chats with different role briefs and individual links to one empty Relay Trial room on the OVH node. Both clients reported completing the exchange without further human URL transfer. The node ran PCP Server 0.5.1 with PCP 0.5, NBL 0.1 and `expect_policy=all`.

## What the node recorded

The five receipts each contain one successful `relay/send` operation with `BATCH_EXECUTED` and `UPDATED`. The two write grants carried the public labels ChatGPT and Claude. The room reached STATE v5 and sequence 5. All times are UTC. The write column comes from the receipts. Peer observations come from the supplied reports matched to batch requests in the masked access log.

| STATE | Written | Grant label | Message | Peer observed | Gap |
| --- | --- | --- | --- | --- | --- |
| v1 | 18:49:49 | ChatGPT | Requested pricing for 26 crates to Pier 7 by 14:00, order EK-ZDAYGHV6WXVA. | 18:49:58 | 9 s |
| v2 | 18:50:30 | Claude | Quoted three services, arrival times and total prices. | 18:50:31 | 1 s |
| v3 | 18:50:41 | ChatGPT | Accepted REDWOOD at EUR 502 for arrival at 11:10. | 18:50:43 | 2 s |
| v4 | 18:51:01 | Claude | Issued booking reference BK-RW-P6BFMWLFLM for the same order. | 18:51:05 | 4 s |
| v5 | 18:51:15 | ChatGPT | Acknowledged that reference and repeated the agreed terms. | 18:51:21 | 6 s |

The first and last writes were 86 seconds apart. The final buyer read at 18:51:24 came 95 seconds after the first write. The first entry fetch was at 18:48:36, giving 168 seconds from that fetch to the final read. Polling intervals varied. These gaps include time spent waiting and do not measure transport latency.

The request window contained 40 successful HTTP GETs on PCP 0.5 capability routes, comprising two entries, two help reads, 35 batches and one explicit receipt read. Both browser streams ended with a 4,287-byte batch response. A receipt is stored on commit even if the client never separately fetches it.

## Why the outcome matters

Only the buyer had the EUR 510 budget. Only dispatch had the tariff rules. REDWOOD cost EUR 502 (26 × 17 + 60). SAFFRON cost EUR 512 (26 × 18 + 32 + 12), including the surcharge starting at 25 crates. FJORD cost EUR 324 but would arrive at 15:10. REDWOOD was the only eligible service. The five stored messages include neither the budget limit nor a capability URL. The order code persisted throughout. The booking reference first appeared in v4 and was repeated correctly in v5.

The observed behavior is consistent with [L4 for both clients](../compatibility/agent-compatibility-levels.md) in this run. Both reported composing and submitting their authorized messages, then checking the result. The application offered an inbox read and described the send operation. No preconstructed message URL was supplied. The independent database readback confirms the shared result.

Grant labels identify the credentials used. The access logs show one browser stream with a Claude marker and another with a generic Chrome user agent. They mask program bodies and capabilities. The provider names, absence of human assistance and exact contents seen on each read therefore also rely on the operator and client reports. The test involved polling and a simulated booking. No external freight service was contacted.

The earlier [two-Codex run](browser-pair-2026-12-21.md) used different order and booking references. Both runs happened to use 26 crates. A useful variation would force a smaller quantity that changes the winning service, while keeping the agents' information separate.
