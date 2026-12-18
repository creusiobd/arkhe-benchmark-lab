# Resilience Gate — in-flight antifraud tail remediation

## Incident and confirmed mechanism

Failed GitHub merge revision `42e6be123a79de99294cd43467dfb4caf98da42c`, PR #46: seed 40101, ordinal 243, drift-to-drift terminal HTTP 504. The producer finished 757 offered transactions in 758 attempts; 757 HTTP 200 and one HTTP 504. The drained ledger preserved the failed attempt after its retry. Availability was 99.868% and remaining error budget 0%, so the zero-error release gate correctly failed.

The SHA-256 digest `ddb11c719494a1f0fbf7c3961abe14c359bd5e45db4042f10d4ee0122e6d3749` resolves to synthetic attempt `gate_40101_242_1`. The seeded antifraud exponential sample at 255 ms mean is **1534.3086999 ms**, exceeding the unchanged 1500 ms gateway deadline even before other pipeline stages. The old actuator checked eligibility and activation before acquiring a pool lease and did not reconsider it during the simulated slow service. Scaling slots did not accelerate that already-started work.

The unchanged baseline gate reproduced the same digest/ordinal/504 locally once, and the controlled attempt regression reproduced 504 even after actual detector-driven confirmation. This is a stochastic tail and actuator-coverage problem, not an evidence-integrity bug, nor proof of queue exhaustion.

## Fix — simulated, confirmed in-flight handoff

- Preserve the original exponential samples, seed, traffic profile, fast-path eligibility rule, 12 ms synthetic fast-path latency, detector, 200 ms confirmation, gateway deadline, and gate rules.
- Re-evaluate active authority after acquiring the pool lease, so work queued before mitigation can enter the existing fast path.
- Eligible slow simulated work awaits either its original sampled completion or the activation signal. Only confirmed activation publishes that signal. If still authorized and the remaining slow service exceeds 12 ms, complete the existing synthetic fast path. No external call is cancelled or replayed: this stage is only a synthetic wait and calculates the same risk score on both paths.
- The original gateway timeout and task cancellation remain authoritative. No timeout, business decline, unknown outcome, or lease release is hidden.
- Record completed handoffs with attempt digest, original sampled duration, elapsed pre-handoff and actual service duration, and latched confirmation evidence. Counters and activation reset only after the existing drain contract. The historical dashboard `prevented_failures` counter counts completed synthetic fast paths; it is not a counterfactual count of failures actually prevented.

No change to `ci/resilience_gate.py`, `ci/resilience_load.py`, detector or workflow. The change is a distinct runtime remediation commit on top of the draft experimental-isolation PR, not a claim that the isolation fix itself removed the error.

## Local evidence

Exact failure red/green: original app returned 504 under confirmed actuation, corrected app returned 200 for the same identity, service distribution, drift and authority. Negative controls continue failing with a real 504 when mitigation is disabled, enabled but unconfirmed, or the token is ineligible. Additional tests preserve business declines, cancellation classification, drain, and reset. Combined 68 targeted tests passed in each of Python 3.11 and Python 3.12.

| Seed/repeat | Baseline | Candidate | Candidate attempts | Max observed P95 (ms) | Peak observed rho | Completed handoffs |
|---|---|---|---:|---:|---:|---:|
| 40101/1 | FAIL | PASS | 747 | 300.8 | 0.6667 | 17 |
| 40101/2 | PASS | PASS | 750 | 309.0 | 0.6667 | 19 |
| 40102/1 | PASS | PASS | 760 | 300.1 | 0.6000 | 17 |
| 40102/2 | PASS | PASS | 761 | 290.7 | 0.6333 | 18 |
| 40103/1 | PASS | PASS | 775 | 322.6 | 0.7000 | 19 |
| 40103/2 | PASS | PASS | 776 | 321.7 | 0.6000 | 17 |

Every candidate run: zero technical errors, 100% SLI availability and remaining budget, and reconciled final evidence. Actual load counts vary with real scheduling: the unchanged report comparator classified **all six pairs INCONCLUSIVE** (different offered cohorts and/or drift boundary). The aggregate data is descriptive, not statistical causal proof. The controlled regression is the causal evidence. Full reports and test outputs are in [pr46-inflight-tail-replay.json](evidence/pr46-inflight-tail-replay.json).

## Boundary of the result; no deployment authorization

- This is a **synthetic lab-only** cache/fast-path, not authorization to bypass actual antifraud. Real payments would require cancellation/idempotency, verified cached-decision provenance, decision freshness and authorization constraints; an expired or unavailable safe alternative must fail closed.
- Current gate traffic always uses suffix 4242 (hex 42 yields modulo-10 bucket 6): all such tokens are eligible under the existing rule, not a representative 70/30 split. Negative ineligible tests establish no bypass, not zero errors on mixed traffic.
- The current gate checks final rho OR mitigation active, final P95, and average Wq/Ws, despite displaying max thresholds. The observed rho peaks above 0.5 are not evidence of strict maximum compliance. A separate pre-registered contract is required for sustained post-mitigation stability, observed maximum limits and an actual Lyapunov V(x)/descent condition. Do not alter these predicates to resolve this incident.
- An unbounded exponential model cannot offer a deterministic zero-error guarantee without a genuinely authorized alternative. The local six-run result is not a guarantee over other seeds, load patterns or platforms.
- GitHub-hosted full suites, Docker Compose jobs and the remote gate are required before merging. Keep PR #46 draft and main untouched.
