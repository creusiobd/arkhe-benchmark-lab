# EXP-004.09.06.B — Result: paced sustained admission

**Principle:** scale intelligence without silently scaling uncertainty in its conclusions.

Base: PR #32, merge f0ed0225bbca3ebf3265968ee9b489ac7a0afe8b. Local Linux x86_64, Python 3.12.16, seed 108. Only laboratory/audit additions; SDK unchanged. Protocol and experiment sources frozen before run (freeze.sha256).

## Result of the full controlled run

96 sealed windows, six independent 9.6 s cases (57.6 s planned total), physical monotonic time; virtual journal event time is unchanged. Each profile uses one bounded SQLite writer and 1/2/8 producer threads, not independent SDK processes.

| Scenario | Profile | Target offers/s | Actual offers/s | Forwarded/s | Offered | Accepted | Rejected | Expired | Forwarded | Degraded windows | Critical windows | Late offers | Late ticks | Pace met |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|
| nominal | baseline | 6.667 | 6.667 | 6.667 | 64 | 64 | 0 | 0 | 64 | 0 | 0 | 0 | 0 | YES |
| nominal | paced2 | 20 | 20 | 20 | 192 | 192 | 0 | 0 | 192 | 0 | 0 | 0 | 1 | NO |
| nominal | paced8 | 80 | 79.740 | 19.935 | 768 | 224 | 544 | 32 | 192 | 16 | 0 | 4 | 16 | NO |
| progressive | baseline | 6.667 | 6.667 | 6.667 | 64 | 64 | 0 | 0 | 64 | 0 | 4 | 1 | 2 | NO |
| progressive | paced2 | 20 | 20 | 20 | 192 | 192 | 0 | 0 | 192 | 0 | 4 | 0 | 8 | NO |
| progressive | paced8 | 80 | 79.797 | 19.949 | 768 | 224 | 544 | 32 | 192 | 16 | 4 | 6 | 16 | NO |

2,048 offered = 960 accepted + 1,088 explicitly rejected. 960 accepted = 896 forwarded + 64 expired. No pending after each seal. No suppressed loss; 32/32 overload windows marked DEGRADED; 12 CRITICAL delivery verdicts across progressive profiles, including four in overload. No degraded window delivered a healthy/recovery conclusion. Serial replay of all receipts/seals and anchored reopen of original and replay journals passed. Non-overloaded outputs retain source verdict parity with prior reference; baseline also retains frame and assessment hash parity.

**Functional gate: PASS. Physical pacing gate: NOT MET (5/6 cases)**. In particular, average offer rate does not establish timely scheduling: 11 offers exceeded 20 ms lateness and 43/576 physical ticks sealed after their 100 ms budget. Local P99 receipt latencies range 1.632–3.710 ms (offer to durable local receipt, not end-to-end decision latency). Summary includes separate scheduling/commit metrics. Timing varies between executions; deterministic replay validates observations and decisions, not physical timing.

The high-pressure result uses the deliberately limited logical service budget of 2 commands per tick. 80 offers/s includes duplicates, not transaction TPS; it does not establish a CPU/disk saturation point. Handoff is volatile before admission; no claim of network delivery or power-loss durability. No physical deadline or production capacity validated. The short sample is a first continuous-rate experiment, not an endurance/soak test.

## Evidence and reproducibility

- evidence/summary.json: metrics, rates, timing gates.
- evidence/records.jsonl.gz: complete observed ordering, receipts, seals, timing.
- evidence/artifacts.sha256: byte integrity.
- tests/audit/test_sustained_admission.py: checksums, independent deterministic archive replay, fresh nominal paced smoke and fault/late-schedule assertions.

From repository root with dependencies installed:
```sh
python -m pytest tests/trajectory -q
python -m pytest tests/audit/test_sustained_admission.py -q
python docs/trajectory-experiments/exp004-09-06b/run_sustained.py --output /tmp/arkhe-06b
```

Local regression: 234 trajectory tests and 3 targeted audit tests passed (50.077 s for audit, including fresh 48-window smoke). Remote CI must independently validate the proposed commit.

## Next gate

Do not infer a supported production rate. Repeat the baseline at physical clock cadence, isolate scheduling overhead, add an independent arrival clock with bounded durable/explicit overflow accounting, and run longer (minutes, then soak) across increasing arrival rates, tracking resource usage and decision latency. Define acceptance criteria for deadline attainment separately from perception integrity. No capacity claim until repeatable performance and epistemic invariants hold together.
