# EXP-004.09.04.A — evidence and decision
Base: PR #27 merged at 804aa97b5ee12848ee9c514fa3b4cb5738dc9cc4. Synthetic only. No release or production change authorized.

## Result
- Legacy +5s: 71/112 verdict changes (63.4%); frozen diagnosis unchanged.
- Candidate: 7 profiles × 112 windows = 784/784 same substantive temporal assessments as immediate reference, including 112/112 at receipt +5s. Comparison strips only evaluation timestamp fields and present bucket age; actual input receipt, evaluation, and full digest are recorded separately. No thresholds or metric derivations changed.
- Frozen durable host output replay: control 112/112 semantically identical, critical 11/11 retained. Interrupted profile: 28/112 semantic parity; 5/11 critical retained, 6/6 critical downgrades flagged by original DEGRADED visibility. No missing signal invented. Parent frames replayed without altering their bytes; this is not a durable candidate journal run.
- Candidate unit tests: 11 passed locally, including no lookahead, missing current, late evidence, conflicting signals, gap/duplicate and load guards, critical under loss, recovery confirmation and identity/deadline checks.
- Compatibility: original assess_temporal path unchanged; history/recovery pure evaluators accept optional close delay, default zero; positive delay requires exact deadline. Explicit laboratory composition only. Existing package version remains 0.3.0a5; no release. Deadline guard hardened after initial result, replay verifies identical candidate evidence.

## Decision and limitations
**Candidate semantic gate PASS locally; operational adoption remains BLOCKED.** Original durable schema and frozen journal stays unchanged. Next substep EXP-004.09.04.B: bind candidate semantics to a versioned durable journal, validate real source receipt vs projection receipt vs seal/publication time, loss/restart/replay/tamper, exactly-on-time boundary and missed deadline policy. No historical snapshot rewriting. Additional +5s decision latency remains explicit. No production timing, throughput or alert-anticipation claim. Actual independent CI pending. Defensive SDK, Revenue Radar and earlier evidence untouched.
