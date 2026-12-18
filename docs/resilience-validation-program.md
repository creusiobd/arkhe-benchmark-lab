# ARKHÉ — E2E observation integrity and prospective validation program

Status: corrective CI candidate plus proposed preregistration; NOT production authorization.
Related: PR #46, commit 30171e8, run 50163193842, Docker job 154698053160.
The separate Resilience Gate run 50163193860 succeeded. Python 3.11/3.12 unit suites succeeded.

## E2E incident: integrity block, not a repeated single HTTP 504

| round | server terminal | client HTTP | server technical errors | observed HTTP 4xx/5xx | transport unknown |
|---|---:|---:|---:|---:|---:|
| 1 | 3354 | 3354 | 33 | 33 | 0 |
| 2 | 4830 | 4830 | 335 | 335 | 0 |
| 3 | 4934 | 4929 | 405 | 400 | 5 |

Round 3: server approved 4529, client HTTP 200 4529, HTTP 503 359, HTTP 504 41. All server work and pool drained, no server unknown, no dropped error records, generations preserved; all 4580 offered transactions finished on the client. But five HTTP observations lacked a response. The aggregate difference is consistent with unobserved technical-error responses; without identity-level transport evidence we cannot assert which HTTP statuses or exception types were lost. Benchmark intentionally tests rupture without mitigation, so expected technical failures must be counted; they are not equivalent to failing the separate zero-error gate.

Corrective candidate: use passive benchmark observer timeout of 4s with a hard total attempt deadline, 15s drain (three attempts x 4s plus 0.45s backoff), and 17s parent wait. Preserve the actual server 1500ms gateway SLA and the Resilience Gate's existing 2s client timeout and 10s drain. Track actual HTTP delivery over 1.5s/2s independently; store per-unknown attempt digest, exception class, elapsed time and loss. Unknowns and mismatches still block. Persist per-round JSONL before raising, including partial drain/snapshot failures; collect it even when E2E fails. The historical failure class was not recorded: this is a hypothesis-driven observer correction, to be confirmed on the original Docker runner. Do NOT infer an observed HTTP status from server counters.

A real loopback TCP fault fixture delays a real 504 until 2.15s: the old observer records ReadTimeout and retries; the new observer records 504, late delivery and retry 200 separately. A persistent ReadError still produces unknown attempts and blocks reconciliation. The synthetic fixture diagnoses a plausible failure mechanism, not historical proof.

## Workstream A — paired prospective statistical validation (proposed EXP-004.PEF-A)

Separate three outcomes: (1) experiment integrity; (2) deploy safety under the frozen gate; (3) efficacy superiority. No substituting one for another. A CI green status is not a scientific finding.

1. Freeze baseline/candidate commit, dependency lock, machine limits, cache/mitigation policy, all seeds and run order, time/offer horizon, metrics and exclusions before execution. A: existing closed-loop actuator, B: same detector and policy + in-flight handoff. For detector lead-time, compare ARKHÉ vs SRE *on identical telemetry snapshots* with actuation disabled; a separate trial measures actuator benefit.
2. Generate a manifest of immutable primary offers: logical arrival offset, identity, amount, synthetic risk profile and stage-specific independent random streams. Scenario changes at predetermined logical offsets; replay the *same* offer cohort and drift horizon, absolute monotonic pacing, and report schedule lateness, missed offers, and achieved TPS. Retry attempts may differ because they are outcomes, not exposure to force identical. Preserve original offer digest and observed admission mapping; do not compare only wall-clock run duration. Instrument server/client terminal outcome identities and retain unknowns.
3. Run alternating/randomized AB/BA pairs with reset/drain isolation, matching worker/network resource budgets, identical bounded observation windows and independent seeds across pairs. Fixed 100-frame gate remains a safety check. Benchmark uses fixed horizon rather than stopping at first comparator alert; no detections are censored and separately reported, not replaced with observation end and treated as measured alerts. No multiplication of accelerated test times into proven production minutes.
4. Primary efficacy estimand proposed: paired difference in failed unique transaction proportion by fixed horizon (B-A, negative favorable). Distinguish attempt-level technical errors, business declines, unknowns and eventual transaction status; no counting retries as separate customers or forced minimum loss. Secondary: timeout rate, restricted mean time-to-alert within common horizon, signed observed lead time among both-alert pairs and censoring rate, p95/p99, retry amplification, post-mitigation time to stable state/overshoot/queue clearance, resource overhead.
5. Pilot e.g. 20 independent seed pairs across scenarios for variance/feasibility ONLY; freeze practical margin Delta, alpha=0.05 one-sided, target power >=80% (proposed), and final N based on pilot paired-difference variance or simulation of the analysis with cluster dependence. Pilot excluded from confirmatory sample. Treat seed/round pair as independent unit, not correlated attempts; paired cluster bootstrap confidence intervals or paired permutation test appropriate to design. Report effect sizes and intervals, not just p-values; handle multiple secondary tests as exploratory or adjust. No selective seed retries, no optional stopping, no dropping failed pairs to inflate results.
6. Gate scientific conclusion: prespecified paired CI excludes zero (or the practical superiority margin) in favorable direction; no unexplained missing evidence; all separately defined safety/non-inferiority constraints passed. Invalid execution = INCONCLUSIVE with evidence and prespecified rerun rule; failed efficacy = NOT DEMONSTRATED; safety failure = BLOCK even with statistical gain. A theoretical binomial upper one-sided 95% bound after zero failures is 1-0.05^(1/n); 2995 independent observations are needed to put that bound below 0.1%. Real correlated load invalidates treating 4569 attempts as independent; use clustered analysis/representativeness and do not claim production SLA from lab runs.
7. For stability define candidate state x (queue backlog, utilization, retries, service latency); establish an explicit V(x) or empirical recovery envelope, observation windows, maximum overshoot vs sustained recovery conditions and missing observation handling before testing. Keep current acceptance checks frozen until the new contract is separately reviewed. Report actual maxima and post-activation recovery; do not equate actuator flag with stability proof.

Deliverables: immutable manifest SHA-256, replay engine, paired reconciler (strict primary cohort), per-round JSONL, analysis code/config, power justification, negative/censored controls, full raw evidence, and blinded confirmatory report. CI smoke and release gate separate from long statistical workflow.

## Workstream B — synthetic risk profiles and authorization boundary (proposed EXP-004.PEF-B)

Do not modify existing production semantics or deploy a bypass. Lab currently uses suffix 4242 always eligible; change through an independent versioned load profile and preregistration, not by altering a seed until gate passes. The SDK's detector is advisory; a separate policy authority authorizes a bounded action. Preserve immutable transaction identity + idempotency key across retries. A synthetically eligible token is not proof of a valid real fraud decision.

Model synthetic ground truth independent of token routing: risk class, contextual change, cache/decision presence, freshness, policy version, integrity/provenance, scope (merchant/transaction/amount/currency/context), revocation, dependency failure. Include legitimate declines and genuine high-risk test cases; no actual payment data. Suggested strata: 100% eligible (existing reference), 70/30 mixed, mostly ineligible 10/90, 0% eligible, expired or revoked decisions, high-risk/uncertain and concurrent retries, drift+rupture and network jitter. Percentages are test-design proposals, not production risk distributions; deliberately sample rare negative cases separately. Generate deterministic strata by manifest with independent streams.

Architecture:
- Observer: detects degradation with evidence and uncertainty, no approval authority.
- Policy decision point: authenticated approved policy; verify explicit allowed action, transaction binding/amount/currency/context, decision freshness and policy version, revocation, provenance and idempotency before reuse. No valid decision = no reusable approval. High risk, unknown, changed context, stale cache, unavailable policy or unverifiable evidence fail closed to normal authoritative path, permitted manual review/temporary failure where applicable. Never convert failure into approval or override a business decline. Define actual rules and governance with owner before real use.
- Policy enforcement point: checks bounded lifetime and revocation again at execution; only existing authorized equivalent synthetic result may be reused; one terminal side effect/idempotent commit. No duplicate external authorizations. Cancellation, timeout and race cannot bypass policy. Kill switch immediately revokes future reuse, including queued/in-flight handoffs before commit.
- Audit: attempt digest, correlation/idempotency digest, policy and decision version, purpose, eligibility reason, time, TTL/revocation result, authority decision and actual terminal outcome; no card tokens or PII in artifacts. Unknown evidence blocks any automatic action.

Test matrix / release gate:
- Valid exact-scope synthetic prior decision -> equivalently approved or declined; same result as authoritative reference.
- Expired, wrong scope, amount/context changed, revoked, policy mismatch, tampered/missing decision, policy offline, high-risk/unknown -> zero unauthorized fast-path/approval; normal path or explicit safe refusal.
- Concurrent duplicate retries, cancellation before/after switch, reset/refusal, actuator disabled during handoff -> zero duplicate terminal effects, no lease leak, no false approval and full reconciled evidence.
- Check risk confusion matrix against independent oracle by stratum (false approval, false decline, recall, coverage, abstention), decision latency, timeout, approval/business decline separation, evidence integrity; proposed hard safety gate: zero violations in defined tests, no dropped or unknown evidence; statistical limits for real rates require separate sample design and governance. Availability improvements cannot compensate for authorization violations.
- Validate 70/30 mixed/0% eligibility even if legitimate SLA errors occur; this is not automatically a zero-error deployment promise. Report a trade-off/coverage curve, not a claim of universal 100% availability.

Stages: lab only -> independent adversarial policy tests -> read-only shadow mode with a consenting payment partner (no authority or payment writes) -> controlled pilot only after formal risk/compliance review, operational runbook and explicit owner approval. No real antifraud bypass implementation in PR #46. Do not collect real payment secrets or assume regulatory approval.

## Order of execution

P0: observer correction, targeted tests, original Docker E2E rerun, always-upload evidence; PR #46 remains draft until all mandatory checks pass. P1: preregister Workstream A design and fixed-cohort replay; causal efficacy decision. P2: implement B synthetic policy fixture and safety tests, then extend A by strata. P3: prospective independent validation. P4: review stable post-mitigation contract and separate production authorization gates. Proposed numerical experimental parameters must be ratified before confirmatory runs.

## Local implementation evidence

- 14 targeted tests passed in each Python 3.11 and 3.12; syntax compilation passed.
- Three real HTTP benchmark rounds (loopback Uvicorn, scale 10) completed with exit 0 and no reconciliation failures or transport unknowns. This run started before the additive partial-collection-error persistence change; the observer behavior is identical. The new persistence path has its own negative regression test.
- Separate 100-frame Resilience Gate smoke on seed 40101 passed with zero technical errors. This is not Docker validation or a paired superiority trial.
- [Summary and gate evidence](evidence/pr46-observer-local-summary.json), [raw round evidence (gzip)](evidence/pr46-observer-local-rounds.jsonl.gz). No claim that the original five unknowns have been definitively diagnosed; original Docker job must be rerun.
