# EXP-004.09.05 — bounded ingress result
Base PR #29 merged fd7456c8e492ceb5fb098e23fcdfa6a8b3012eef; four PR workflows passed. No changes to SDK, v2 journal, prior evidence, Defensive SDK or Revenue Radar.

## Local synthetic results
7 scenarios × 3 profiles × 16 windows = 336. 21/21 anchored journal reopens exact. Control 112/112 full assessment hashes match frozen B, 11/11 critical, no rejects/expiry/journal loss. Ten unit tests pass: item/byte caps, fixed cardinality, actual receipt, expiry, tick bounds, conservative delivery envelope, critical preservation, poisoned session failure paths.

| Metric | Control | Uncooperative | Cooperative |
|---|---:|---:|---:|
| Offered | 448 | 658 | 777 |
| Explicit rejections | 0 | 210 | 224 |
| Expired after admission | 0 | 28 | 28 |
| Forwarded | 448 | 420 | 525 |
| Sender retries | 0 | 0 | 119 |
| Journal continuity loss windows | 0 | 42 | 14 |
| Ingress loss windows | 0 | 35 | 35 |
| Degraded visibility windows | 0 | 91 | 91 |
| Critical retained / baseline 11 | 11 | 0 | 6 |
| Critical downgrades flagged | 0 | 11/11 | 5/5 |
| Healthy/recovery output suppressed | 0 | 0 | 14 |
| Queue wait P95 (virtual ticks, forwarded only) | 0 | 1 | 1 |
| Max pending packets | 1 | 4 | 4 |
| Max pending payload bytes | 25031 | 65184 | 65184 |

Cooperation reduced journal continuity-loss windows by 28/42 (66.7%) and preserved six critical verdicts relative to the uncooperative profile, at a cost of 119 explicit attempts and 14 additional rejection events. It did not eliminate loss, especially when service was stalled. Queue wait percentiles exclude rejected/expired messages; they are virtual schedule evidence, not physical latency. Both stress profiles had 56 clean ingress windows after stress (8 windows × 7 scenarios); history visibility remains degraded within the observation horizon. No health claim from queue drainage. Full source assessment hash parity: 112/112, 21/112 uncooperative, 42/112 cooperative. All limits and accounting verified on each offer/forward/expiry. Independent audit reproduces frozen evidence byte-for-byte.

## Decision and next gate
Synthetic bounded admission gate PASS locally; CI independent pending. The separate ingress envelope is **not** persisted atomically with the v2 journal; a crash with pending/rejected evidence can erase ingress-loss history. Current implementation is serial with a virtual clock, not real producer concurrency, network flow control, physical throughput, total process memory bound, actual crash recovery or publish SLA. The fixed 5s wait and residual loss-related critical downgrades remain; no production release or adoption. Do not interpret rejection as confirmed loss of unique content; it is potential evidence loss, even for redundant offers. The journal's raw verdict remains unchanged; the distinct output envelope conservatively suppresses healthy conclusions on current loss. No externally published result.

Next proposed substep EXP-004.09.05.A: durable admission/decision envelope with explicit recovery semantics, bounded producer identities and crash/replay validation; no silent gap or upgrade after process restart. Then real scheduler/concurrency/latency benchmark under sustained input, before further production claims.
