# EXP-004.09.06.C — cross-platform audit correction

Observed on PR #34, commit 858e05077ddfd725a465eef79df93528c8a2263d, workflow run 49921438398. SDK validation Ubuntu Python 3.10/3.11/3.12 passed. Windows Python 3.10/3.11/3.12 failed on the same fresh smoke (jobs 153860839909, 153860839778, 153860839301): KeyError 'accepted' at window_check. Each failed job reported 343 passed and one failed. This is not a Docker/auth/deploy issue. The trace identifies a sparse Counter snapshot with no accepted key, compatible with an entirely rejected window. Exact host scheduling cause was not captured; do not assert Windows itself loses evidence.

Reproduced deterministically using actual journal transactions for a window of 12 invalid/outer-loss markers and zero accepted messages. The previous checker fails with the same KeyError. Corrected checker interprets missing optional Counter keys as zero, while requiring exact reconciliation with the durable per-attempt receipts (including unique IDs). The negative test also rejects a forged acceptance with internally consistent but false aggregate totals. No SDK core, journal, deadline, CI, or delivery verdict behavior changed.

Original frozen runner bytes preserved in frozen/run_envelope.py.txt; freeze.sha256 remains unchanged and the audit verifies the original byte identity against it. correction.sha256 binds the corrected runner. Archived records, summary and artifact hashes are untouched; replay with the corrected checker must still pass. No rerun is substituted for historical measurements.

Remote Windows verification must pass on the corrected commit before integration. Local execution is Linux; the Windows failure is reproduced by its semantic input, not by emulating Windows.

Local after correction: deterministic reproduction failed before patch and passed after patch; 234 trajectory regression tests PASS; 4 targeted audits PASS (15.015 s), including archived replay and a fresh nominal smoke (physical pace NOT MET).
