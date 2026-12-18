# FIX-07 — Experimental Evidence Persistence & Lifecycle Integrity

Base: PR #46, aa8d2fdce3cb8698a94feda702dd3aebab337f1c. Lab-only; no SDK, detector, mitigation policy, timings, workload or acceptance threshold modification.

> Um sistema inteligente não deve apenas preservar a integridade das suas decisões. Deve preservar a integridade das evidências que permitem compreender por que decidiu, por que falhou e quais são os limites daquilo que afirma conhecer.

## RCA

CI run 50169008670, job 154717109312: closed-loop passed; benchmark failed before round 1, PermissionError writing artifacts/benchmark_round_evidence.jsonl. The image uses UID/GID 10001 and the bind mount previously exposed the repository directory. A new mandatory write uncovered a mount ownership mismatch; exact historic UID/mode was not logged.

## Persistence contract

- Provision a dedicated host directory, owned by UID/GID 10001 in CI. Do not mount the whole repository or elevate the container. Compose does not implicitly create the host path.
- Each invocation creates a fresh run UUID directory. Preflight writes, fsyncs, reads, deletes a probe and fsyncs its parent before any benchmark rounds.
- Journal schema 1: UTC observation timestamp, sequence, run ID, previous SHA-256, current SHA-256, event and payload. JSON is canonical and finite; fsync after each append. No retry of a possibly partially written record.
- Successful sequence: INITIALIZED, STORAGE_VERIFIED, then ROUND_STARTED / COHORT_ISOLATED / RUNNING / DRAINING / ROUND_EVIDENCE / RECONCILED per round, followed by SEALED. The journal seal alone is not a successful result: the manifest is the commit marker, written atomically after file and lifecycle verification.
- Missing manifest, partial write, mismatching digests, invalid state order, reconciliation mismatch, or missing results/report reject the dossier. Verifier reruns the same client/server conservation checks from stored records independently of writer memory.
- The summary retains the original hypothesis criterion; a sealed dossier means the experiment is complete and internally consistent, not that the statistical hypothesis was confirmed.
- If evidence storage fails, stop/drain the producer, print fallback evidence before file append, retain the primary exception, and fail CI. Partial journals and diagnostic logs are not successful dossiers.
- Host verifies the sealed dossier and revision, captures logs and passive /admin/experiment/evidence snapshot before teardown, uploads regardless of test outcome. PUBLISHED is a CI action outcome, never a self-declared journal event.

## Local usage

Linux Docker Compose: prepare a fresh dedicated directory with write access for container UID/GID 10001 and read access for the host collecting results, e.g. a new directory owned by 10001:10001 (0755). Set BENCHMARK_ARTIFACT_DIR_HOST to that path, then execute the existing Compose benchmark command against an isolated healthy lab with the external load generator stopped. On host, run python experiment_evidence.py <directory> to validate a single fresh dossier. For native Python, set BENCHMARK_ARTIFACT_DIR to a writable local directory. Output is now nested under run-<uuid>; consumers must select the exact run, not old root filenames.

## Verification and boundaries

Focused local suite: tests.test_experiment_evidence, tests.test_benchmark_reset_contract, tests.test_benchmark_transport_observer, tests.test_experiment_integrity. Docker E2E and full CI remain required. The paired comparison protocol (3 seeds × 2 repetitions per revision) is unchanged and not performed by FIX-07.

Hash chaining and fsync provide corruption detection and process-level persistence, not signed provenance or protection against privileged replacement, remote storage loss, arbitrary crash before a snapshot, or full journal durability of simulator state. Existing ExperimentLedger remains in memory; snapshots are emitted at explicit lifecycle boundaries, not every transaction/class transition. No claim of complete crash recovery. No change of operational authority.
