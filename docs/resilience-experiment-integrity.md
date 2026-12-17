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
