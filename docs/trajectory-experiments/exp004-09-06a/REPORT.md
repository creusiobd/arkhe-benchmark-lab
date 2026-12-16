# EXP-004.09.06.A — real concurrent producer admission

## Gate result (local experimental run)
Base 0482a348a3eed34f448fa43f550bd0a8332d9b2b (PR #31 merged, four workflows green). Linux x86_64, Python 3.12.16, seed 108. Three scenarios (nominal, progressive, abrupt), 16 virtual windows each, 3 profiles = 144 windows; 636 committed offers, 9 exact anchored reopens of concurrent journals and 9 exact serial replays plus anchored reopens. No SDK or prior evidence change.

| Profile | Participants | Offers | Accepted | Rejected | Forwarded | Expired | Degraded windows | CRITICAL |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| serial | 1 | 192 | 192 | 0 | 192 | 0 | 0 | 7 |
| paired | 2 | 192 | 192 | 0 | 192 | 0 | 0 | 7 |
| burst8 | 8 | 252 | 192 | 60 | 180 | 12 | 39 | 2 |

All 48 serial source frame/assessment hashes match the frozen control. Paired preserved 48/48 source verdicts and continuous visibility, with no rejection/expiry. Stress had fewer critical conclusions (2 vs 7), not improved health; lost critical conclusions are flagged with degraded visibility. All DEGRADED envelopes suppress healthy/recovery claims; positive source CRITICAL remains CRITICAL. Every committed receipt and final seal reproduced on an independent serial journal in its observed order. No timing comparison against previous virtual experiments.

| Profile | Handoff-to-ack P50 ms | P95 ms | P99 ms | Owner call P95 ms |
|---|---:|---:|---:|---:|
| serial | 0.253 | 0.449 | 1.261 | 0.399 |
| paired | 0.356 | 0.666 | 4.066 | 0.386 |
| burst8 | 0.563 | 2.116 | 4.355 | 0.445 |

Physical timing via monotonic clock; includes queue blocking, owner scheduling, commit and producer wakeup. The owner-call measurement includes application processing, not only SQLite fsync. Samples cover all committed offers including rejection; excludes serial setup/teardown and final window seal from per-offer result. Window processing sample includes begin, six virtual ticks and sealing, not a physical 10-second window. These numbers are a single local run, not a latency SLA or sustained throughput. Nondeterministic arrival order, timing and accepted source subset can change; audit reproduces archived order exactly and executes new concurrent cases with invariant checks, not identical timing. Artifacts include per-offer timestamps, slot/source/hash, complete receipts and seals.

234/234 SDK local regressions PASS. Independent local targeted audit 3/3 PASS (47.495s): archive hashes, failed writer and producer bound, archived replay and fresh execution; full historical matrix required in CI. No production readiness claim.

## Decision and next step
Local gate PASS (including independent targeted audit); remote CI/review pending. Preserve the command reservation and one-writer SQLite ownership; external handoff queue is volatile with capacity two, max one outstanding per producer, up to eight per burst, timeout aborts experiment without a successful seal. No network ACK, producer restart recovery or distributed concurrency proven. No CPU parallelism, physical deadline enforcement, sustained throughput, resource sizing, or storage retention measured. EXP-004.09.06.B should measure sustained throughput under bounded queue and explicit physical arrival pacing; distinguish overload, rejection, unconfirmed work and replay. Expand only after observing evidence under real duration and resource constraints.
