# EXP-004.09.06.D — Windows fixture resource cleanup

PR #35, original head e4f740ae4d6fd5fa1aef6160c8f167cab0db3105, workflow 49931699646. Windows SDK validation Python 3.10/3.11/3.12 failed in LifecycleAudit.test_fail_closed after the corruption fixture tests during TemporaryDirectory cleanup. WinError 32 on truncated/catalog.sqlite (3.10 also emitted WinError 267 during retry). Ubuntu 3.10–3.12 passed. Each failed Windows run reported 347 passed, 1 failed and 48 subtests passed.

Root cause: sqlite3.Connection context manager commits/rolls back but does not close the connection. The tamper/truncation fixture retained an open connection in the local db variable; Windows disallows unlinking the open temporary file. Fix: contextlib.closing enclosing the SQLite transaction, plus deterministic check that the connection refuses further SQL after close. All corruption scenarios retained; no suppression of cleanup errors, no timeout relaxations, no workflow or SDK changes.

Local Linux after fix: 3 lifecycle audit tests PASS (1.083s), 234 trajectory regression tests PASS (0.400s). Original freeze and artifact hashes verified unchanged. The corrected resource-lifetime behavior is validated locally; Windows confirmation requires fresh CI. No production durability or performance claim.
