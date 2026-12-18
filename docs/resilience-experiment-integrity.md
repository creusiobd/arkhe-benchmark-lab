# FIX — Resilience Gate Experimental Isolation & Evidence Integrity

Scope: benchmark lab only; PR #45 (PEF-003.A) remains independent. No threshold, target rate (120 TPS), stochastic model or mitigation policy relaxation.

## Invariants and evidence
- FIX-01: the gate owns the producer, refuses a dirty pre-reset, stops new offers and drains all retry tasks before the final snapshot. Reset/recover reject active attempts or occupied pools with 409.
- FIX-02: acquisitions return their semaphore lease; release targets that generation, even after replacement. Pool generation and occupancy are recorded.
- FIX-03: admission and terminal outcomes belong to one generation. Reset never deletes active tickets. Unknown, transport ambiguity or missing evidence blocks the gate.
- FIX-04: error records include generation, digest of attempt ID, admission and terminal scenario, and classified HTTP failure. Overflow blocks evidence approval. HTTP 500 is included. The legacy counters remain available for reconciliation.
- FIX-05: compare JSON artifacts with `python ci/compare_resilience_reports.py baseline.json candidate.json`. The comparator requires reconciled cohorts, identical protocol, seed, offered workload digest, nominal offer boundary, Python version and emission durations within 5%. Non-equivalence is INCONCLUSIVE (exit 1), not a pass. Metric deltas are descriptive; gate decisions remain independent.
- FIX-06: use seeds 40101, 40102 and 40103, repeat each twice per revision on an equivalent single-worker runner, fresh processes with the same dependencies and configuration. Example: `python ci/resilience_gate.py --frames 100 --seed 40101 --output-json run-40101.json`. Preserve artifacts even on failure. Independent seeded arrival/payload and per-attempt service streams reproduce random draws; OS scheduling, HTTP, queue order, mitigation and frame timing may differ. Record actual rates, compare matched runs and report inconclusive pairs rather than claim reproducibility. This protocol is not yet experimentally validated; the default CI executes only seed 40101.

## Acceptance
Zero technical errors and unchanged gate thresholds; exact cohort reconciliation; no premature mitigation in the nominal window; no unknown or missing terminal response. No claim of baseline/candidate equivalence until paired evidence exists. Reports from the old gate do not contain the required evidence and cannot establish equivalence. For PEF comparison, run the same FIX harness on both revisions after review, without adapting thresholds to obtain green CI.

## PR #46 regression follow-up — 2026-12-17

All five CI jobs failed in the shared unittest suite (589 tests, 11 errors, 1 skip each), before the stochastic gate ran. The same HTTP 409 was reproduced locally: dashboard tests assigned private `_sem._value` rather than acquiring/releasing permits. The first contaminated fixture prevented the next nine dashboard setups and both app isolation tests from resetting. Fixtures now use real leases and LIFO cleanup, and the API test setup asserts reset success. A new regression explicitly proves that an occupied pool with no open admission still rejects reset/recover without mutation.

The Docker benchmark runner previously ignored reset status while an external producer was running. It now owns and drains one producer per round, checks all reset/chaos HTTP responses, and reconciles final counts; the workflow no longer resumes the external generator ahead of the statistical audit. The round generator uses seeded arrival/payload streams (40200 + round), preserving the configured stochastic service model; this is a harness revision, not grounds for claiming equivalence with earlier benchmark results. Do not run the external load generator alongside this runner. No changes to gate thresholds, service deadline, detector, or mitigation policy.

Local replay evidence: [pr46-local-replays.json](evidence/pr46-local-replays.json). Six prior-declared runs of the same runtime revision: all reconciled; 40101 failed twice with the same gateway 504, 40102 and 40103 passed twice each. Only the 40101 repeat pair met all comparison conditions; the other pairs were inconclusive because exposure differed. The failed synthetic attempt's recreated unmitigated antifraud service draw is 1534.31 ms, greater than the 1500 ms total gateway deadline. This is evidence of a real residual tail risk, not a reason to replace the seed or relax the gate. One additional run using the exact CI dependency versions passed but had different exposure. These local results do not establish baseline/candidate equivalence or production reliability.

Two accelerated benchmark smoke rounds completed with distinct generations and fully reconciled attempts, including real errors under intentional rupture. Local WebSocket and closed-loop scripts also passed (no Docker daemon validation). Full GitHub CI and the FIX-05 paired-revision protocol remain required; keep the PR in draft until reviewed.

### Regression verification
- Python 3.12.16: full discovery from the exact PR checkout plus dashboard/API/isolation fixture corrections, 590 total, 589 passed, 1 pre-existing skip, 0 errors/failures (435.521 s). The two newly added benchmark contract tests were created after discovery and passed in a separate execution.
- Python 3.11.18: all root-level unittest modules including the new benchmark tests, 244 total, 243 passed, 1 skip, 0 errors/failures. Nested audit suites on 3.11 remain to be confirmed by GitHub Actions.
- Focused integration/contract suite, final code: 66/66 passed on both Python versions with dependencies matching the failed CI jobs; Ruff CI selection passed.
- Local, non-Docker WebSocket and closed-loop smoke passed; Docker Compose deployment and remote gate remain unverified. Do not treat the test-double pilot connectivity diagnostics as real cluster evidence.
