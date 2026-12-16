# EXP-004.09.06.C — bounded envelope: first 60s measurement

Dependency: EXP-004.09.06.B commit 6808ead75b9ae4df9bce73883e03a5b6ffbb9fc1. Linux/Python 3.12.16. Progressive fixture, 16 windows / 96 physical ticks of 625 ms, one uninterrupted journal, 60.000121 s observed. Commands and SDK unchanged. Protocol hash frozen before execution. Clarification of protocol wording: the injected stall is one overload tick with eight scheduled slots, not four; actual loss is observed, not assumed.

| Phase | Duration | Target/observed offers/s | Offered | Accepted | Rejected | Outer overflow (subset of rejected) | Forwarded | Expired | Degraded windows | Critical windows | Late arrivals/ticks |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|
| baseline | 15s | 3.2/3.2 | 48 | 48 | 0 | 0 | 48 | 0 | 0/4 | 0 | 0/0 |
| overload | 22.5s | 12.8/12.8 | 288 | 84 | 204 | 6 | 72 | 12 | 6/6 | 4 | 0/0 |
| reduced | 22.5s | 3.2/3.2 | 72 | 72 | 0 | 0 | 72 | 0 | 6/6 | 0 | 0/0 |

408 offered = 204 accepted + 204 rejected. 204 accepted = 192 forwarded + 12 expired. The 6 pre-admission losses are included in 204 rejections as journal INVALID sentinels, with outer_overflow recorded separately; no double counting. All receipts and seals independently replayed; original and replay journals reopened against exact anchors. No healthy/recovery verdict when visibility degraded. Positive source CRITICAL preserved. Reduced input pressure did not erase historical uncertainty (all six reduced windows remained DEGRADED).

| Phase | Local receipt p50 / p95 / p99 (ms) | Decision from final physical tick due p50 / p95 / p99 (ms) |
|---|---|---|
| baseline | 0.551 / 1.062 / 1.259 | 306.690 / 313.042 / 313.042 |
| overload | 0.414 / 1.184 / 281.913 | 445.718 / 450.189 / 450.189 |
| reduced | 0.489 / 1.401 / 1.734 | 306.408 / 311.560 / 311.560 |

Receipt means local admission or rejection receipt, not business or network ACK. Final-tick decision delay includes planned slot spacing, not pure SDK compute latency. Small samples and injected stall, so quantiles are observations, not SLA. Process CPU time 1.203s; first/last sampled RSS 25,239,552/28,631,040 bytes (3,391,488 byte increase); SQLite file at final window 6,795,264 bytes. RSS and file growth do not establish memory leak or resource ceiling. Journal file size excludes transient SQLite side files. Handoff peak 2.

**Functional gate PASS; physical pace observed PASS (60s run only); overload loss-free gate NOT MET; recovery of visibility NOT demonstrated.** The baseline 3.2 offers/s and reduced 3.2 offers/s were loss-free, but the reduced phase did not restore visibility. Not a general operating envelope yet: different physical cadence versus B, limited synthetic inputs, one progressive scenario, one run, duplicate offers, fixed logical budget, volatile pre-admission state until durable marker. All physical SDK SLA claims remain unverified. No assertion of capacity knee, production TPS or true saturation. Timing for this run is not guaranteed repeatable.

The 5/15/60 minute CLI durations are time-dilated, not constant-rate soak; they were not executed. To reach true longer same-rate testing, expand the bounded journal lifecycle under a separate explicit contract (retention, rotation/continuity, command budget, crash-safe outer ingress), then test repeated independent runs and actual CPU/disk saturation. Do not erase recent loss to meet the recovery gate.

## Reproduce
From repo root with dependencies:
```sh
python docs/trajectory-experiments/exp004-09-06c/run_envelope.py --seconds 60 --scenario progressive --output /tmp/arkhe-06c
python -m unittest discover -s tests/audit -p test_operational_envelope.py -q
```
Local regression: 234 trajectory tests and 3 targeted operational-envelope audits passed (14.849s, including fresh 9.6s nominal smoke; smoke physical pace NOT MET). Remote CI pending.
