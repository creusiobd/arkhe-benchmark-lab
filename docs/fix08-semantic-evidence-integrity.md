# FIX-08 — Semantic Evidence Integrity & Decision Provenance

Base FIX-07: `72a8089a1568c90768b7906eaf52bffc35dc8614`. Lab-only; no change to SDK, detector rules, mitigation policy, workload or gate thresholds.

## RCA and design

Audit EXP-004.PEF-A.02 reproduced a contradictory summary accepted by schema 1's seal/verify path. The HTML also hard-coded a rejection of H0. Physical integrity cannot establish scientific derivation.

Schema **2** deliberately refuses legacy schema-1 dossiers; preserve those bytes and use their original revision to verify their physical integrity. Never rewrite old evidence. New journal events between RUNNING and DRAINING:

- CONTROL_APPLIED: acknowledged drift/rupture configuration, monotonic elapsed time.
- OBSERVATION_CAPTURED: full telemetry, round/index, elapsed ns at receipt (not wall clock or request start). Fsync before evaluating.
- DECISION_EVALUATED: both existing detectors' serialized outputs, null after first alert (no further evaluation; ARKHÉ history still receives snapshots). Fsync before processing another observation.
- OBSERVATION_FAILED: indexed collection error; no silent gap, no invented sample.
- OBSERVATION_ENDED: explicit stopping reason and horizon. A crash midway remains an incomplete journal, not a sealed result.

Replay fresh detector instances from the recorded inputs, checking exact normalized decision outputs and ordering, then calculate first-alert deltas. Derive the summary from durable bytes; verifier independently recomputes it and compares the canonical JSON and regenerated HTML exactly. No independently supplied result can pass if it differs from derivation. This is consistency/reproducibility, not signed provenance or independent correctness of detector algorithms; a privileged writer could fabricate inputs and regenerate a whole chain. Host/container numerical stack compatibility is required; mismatches fail closed.

## Scientific policy

Observed delta only when both first alerts occurred and no failed observation exists. CENSORED and INCOMPLETE rounds preserve what is known, use null delta, and make the hypothesis INCONCLUSIVE (never impute the horizon). A completed, reconciled run can seal an inconclusive scientific result. No observations, missing decision pairs, missing end, malformed trace, unknown transaction outcomes, or failed reconciliation reject sealing. Descriptive statistics use observed rounds only. One-sided t-test against 5 min at alpha .05, unchanged criterion; requires all rounds observed, at least two observations, nonzero variance and finite p-value. Rounded p-value stored to 14 significant digits; threshold applies to that recorded value. No causal or production claim.

Economic outputs retain historical illustrative assumptions (180 BRL ticket, 2.5% take rate, proxy floor 10). The proxy is last observed technical attempts, NOT unique lost sales or counterfactually avoided losses. HTML identifies it as modeled exposure, not proof.

## Boundaries

The runtime ExperimentLedger remains volatile; this is decision-observation durability in the statistical benchmark, not a universal transaction event store. The pilot uses a separate frozen gate with fixed cohorts. Re-run it for exact FIX-08 after CI. Prior pilot evidence remains unchanged. Because observation receipt time is now recorded rather than request-start wall time, comparisons of lead times across journal schemas require explicit qualification. Per-event fsync introduces observer overhead; no detector, actuation, or thresholds are changed.

## Acceptance

Run full unit suite, Docker CI (including independent host verifier), then paired safety pilot on fixed seeds 40101–40103, two repetitions each of FIX-07 vs FIX-08. Keep PR draft; explicit authorization required for merge.
