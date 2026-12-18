"""Lab-only durable evidence sink. Does not evaluate or authorize mitigation."""
from __future__ import annotations

import hashlib
import json
import os
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

JOURNAL = "benchmark_round_evidence.jsonl"
RESULTS = "benchmark_results.json"
REPORT = "arkhe_benchmark_report.html"
MANIFEST = "manifest.json"
ZERO_HASH = "0" * 64
SCHEMA = 2

from decision_evidence import TRACE_EVENTS, derive_summary
from report_generator import render_html_report


def canonical(value: Any) -> bytes:
    return json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False,
                      separators=(",", ":")).encode("utf-8")


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sync_directory(path: Path) -> None:
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def atomic_write(path: Path, content: bytes) -> None:
    temporary = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
    try:
        with temporary.open("xb") as stream:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
        sync_directory(path.parent)
    finally:
        temporary.unlink(missing_ok=True)


def round_reconciliation_failures(baseline, final, report):
    """Independent observer and server accounting; unknowns always block."""
    counts = report["counts"]
    checks = {
        "producer_not_drained": not report["drained"],
        "generation_changed": final["generation"] != baseline["generation"],
        "pool_generation_changed": final["pool_generation"] != baseline["pool_generation"],
        "active_attempts": bool(final["active"]),
        "pool_waiters": bool(final["pool_waiters"]),
        "pool_not_drained": final["pool_available"] != final["pool_capacity"],
        "nonterminal_admissions": final["admitted"] != final["terminal"],
        "server_attempt_count_mismatch": final["admitted"] != final["attempts_total"],
        "empty_cohort": final["admitted"] <= 0,
        "client_attempt_count_mismatch": final["admitted"] != counts.get("attempts", 0),
        "unfinished_offers": counts.get("offered", 0) != counts.get("finished_transactions", -1),
        "server_unknown": bool(final["outcomes"]["unknown"]),
        "server_error_records_dropped": bool(final["error_records_dropped"]),
        "http_response_count_mismatch": sum(v for k, v in counts.items() if k.startswith("http_")) != final["terminal"],
        "http_error_count_mismatch": sum(v for k, v in counts.items() if k.startswith(("http_4", "http_5"))) != final["outcomes"]["technical_error"],
        "transport_error_records_dropped": bool(report.get("transport_errors_dropped", 0)),
    }
    # The fixed cohort is an opt-in transport diagnostic. Existing
    # decision-stopped scientific runs retain their original contract.
    if report.get("cohort_mode") == "fixed" or report.get("planned_offers") is not None:
        planned = report.get("planned_offers")
        checks["fixed_cohort_incomplete"] = (
            type(planned) is not int or planned <= 0 or counts.get("offered", 0) != planned
        )
        try:
            # Independent regeneration from the preregistered seed/TPS/count.
            from ci.resilience_load import planned_schedule_sha256
            expected_hash = planned_schedule_sha256(report.get("seed"), report.get("target_tps"), planned)
        except (TypeError, ValueError, OverflowError):
            expected_hash = None
        checks["fixed_cohort_schedule_mismatch"] = (
            expected_hash is None or report.get("cohort_mode") != "fixed"
            or expected_hash != report.get("planned_schedule_sha256")
            or expected_hash != report.get("schedule_sha256")
        )
    checks.update({k: bool(counts.get(k, 0)) for k in
                   ("transport_unknown", "client_error", "cancelled_tasks", "undrained")})
    return [name for name, failed in checks.items() if failed]


class ExperimentEvidenceWriter:
    """Single-writer, run-isolated, fail-closed evidence persistence (Linux).

    Hash chaining detects corruption, not authenticity against a privileged writer.
    An interrupted/unsealed run is deliberately not a valid successful dossier.
    """

    def __init__(self, root: Path, expected_rounds: int):
        if expected_rounds < 1:
            raise ValueError("expected_rounds must be positive")
        self.root = root
        self.expected_rounds = expected_rounds
        self.run_id = uuid.uuid4().hex
        self.path = root / f"run-{self.run_id}"
        self.sequence = 0
        self.previous = ZERO_HASH
        self.faulted = False
        self.sealed = False

    def start(self, metadata: dict[str, Any]) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        # Never reuse a previously created run, even on explicit retry.
        self.path.mkdir(mode=0o755, exist_ok=False)
        sync_directory(self.root)
        probe = self.path / ".preflight"
        atomic_write(probe, b"arkhe-evidence-probe\n")
        if probe.read_bytes() != b"arkhe-evidence-probe\n":
            raise OSError("evidence_probe_readback_mismatch")
        probe.unlink()
        sync_directory(self.path)
        with (self.path / JOURNAL).open("xb") as stream:
            stream.flush()
            os.fsync(stream.fileno())
        sync_directory(self.path)
        self.append("INITIALIZED", {"expected_rounds": self.expected_rounds, **metadata})
        self.append("STORAGE_VERIFIED", {})

    def append(self, event: str, payload: dict[str, Any]) -> None:
        if self.faulted or self.sealed:
            raise RuntimeError("evidence_writer_not_available")
        record = {"schema": SCHEMA, "run_id": self.run_id, "sequence": self.sequence + 1,
                  "previous_sha256": self.previous, "event": event, "payload": payload,
                  "utc": datetime.now(timezone.utc).isoformat()}
        record["sha256"] = digest(canonical(record))
        try:
            with (self.path / JOURNAL).open("ab") as stream:
                stream.write(canonical(record) + b"\n")
                stream.flush()
                os.fsync(stream.fileno())
        except BaseException:
            # A partial write cannot be repaired or retried without audit.
            self.faulted = True
            raise
        self.previous = record["sha256"]
        self.sequence += 1

    def fail(self, error: BaseException) -> None:
        if not self.faulted and not self.sealed and self.sequence:
            self.append("INCONCLUSIVE", {"error_type": type(error).__name__,
                                         "reason": str(error)[:512]})

    def derive_summary(self) -> dict[str, Any]:
        records = [json.loads(line) for line in (self.path / JOURNAL).read_bytes().splitlines()]
        return derive_summary(records)

    def seal(self, summary: dict[str, Any], report_generator) -> Path:
        if canonical(summary) != canonical(self.derive_summary()):
            raise ValueError("semantic_summary_mismatch")
        atomic_write(self.path / RESULTS, canonical(summary) + b"\n")
        temporary = self.path / ".report.tmp"
        try:
            report_generator(str(self.path / RESULTS), str(temporary))
            html = temporary.read_bytes()
            if not html.strip():
                raise ValueError("empty_benchmark_report")
            atomic_write(self.path / REPORT, html)
        finally:
            temporary.unlink(missing_ok=True)
        self.append("SEALED", {"expected_rounds": self.expected_rounds})
        manifest = {"schema": SCHEMA, "run_id": self.run_id,
                    "status": "SEALED", "expected_rounds": self.expected_rounds,
                    "last_sha256": self.previous, "record_count": self.sequence,
                    "files": {name: {"sha256": digest((self.path / name).read_bytes()),
                                     "bytes": (self.path / name).stat().st_size}
                              for name in (JOURNAL, RESULTS, REPORT)}}
        # Validate on-disk bytes before the manifest commits a successful seal.
        _verify(self.path, manifest)
        atomic_write(self.path / MANIFEST, canonical(manifest) + b"\n")
        verify_dossier(self.path)
        self.sealed = True
        return self.path


def verify_dossier(path: Path) -> dict[str, Any]:
    """Validate independently from writer memory; reject partial/stale dossiers."""
    return _verify(path, json.loads((path / MANIFEST).read_bytes()))


def _verify(path: Path, manifest: dict[str, Any]) -> dict[str, Any]:
    if (manifest["schema"] != SCHEMA or manifest["status"] != "SEALED"
            or path.name != f"run-{manifest['run_id']}"
            or set(manifest["files"]) != {JOURNAL, RESULTS, REPORT}):
        raise ValueError("invalid_manifest")
    for name, expected in manifest["files"].items():
        data = (path / name).read_bytes()
        if not data or expected != {"sha256": digest(data), "bytes": len(data)}:
            raise ValueError(f"evidence_file_mismatch:{name}")
    raw = (path / JOURNAL).read_bytes()
    if not raw.endswith(b"\n"):
        raise ValueError("partial_journal_record")
    records = [json.loads(line) for line in raw.splitlines()]
    previous = ZERO_HASH
    for sequence, record in enumerate(records, 1):
        body = {k: v for k, v in record.items() if k != "sha256"}
        if (record["schema"] != SCHEMA or record["run_id"] != manifest["run_id"]
                or record["sequence"] != sequence or record["previous_sha256"] != previous
                or record["sha256"] != digest(canonical(body))):
            raise ValueError("journal_chain_mismatch")
        previous = record["sha256"]
    expected = manifest["expected_rounds"]
    if type(expected) is not int or expected < 1:
        raise ValueError("invalid_round_count")
    if (len(records) != manifest["record_count"] or previous != manifest["last_sha256"]
            or len(records) < 3 or [r["event"] for r in records[:2]] != ["INITIALIZED", "STORAGE_VERIFIED"]
            or records[-1]["event"] != "SEALED"
            or records[0]["payload"]["expected_rounds"] != expected
            or records[-1]["payload"]["expected_rounds"] != expected):
        raise ValueError("incomplete_experiment_lifecycle")
    cursor = 2
    for n in range(1, expected + 1):
        start = records[cursor:cursor+3]
        cursor += 3
        trace = []
        while cursor < len(records) and records[cursor]["event"] in TRACE_EVENTS:
            trace.append(records[cursor])
            cursor += 1
        end = records[cursor:cursor+3]
        cursor += 3
        if ([r["event"] for r in start] != ["ROUND_STARTED", "COHORT_ISOLATED", "RUNNING"]
                or [r["event"] for r in end] != ["DRAINING", "ROUND_EVIDENCE", "RECONCILED"]
                or any(r["payload"]["round"] != n for r in start+trace+end)):
            raise ValueError("incomplete_experiment_lifecycle")
        evidence = end[1]["payload"]
        if (evidence["reconciliation_failures"] or evidence["collection_errors"]
                or evidence["final"] is None or evidence["load"] is None
                or evidence["baseline"] != start[1]["payload"]["baseline"]
                or round_reconciliation_failures(evidence["baseline"], evidence["final"], evidence["load"])):
            raise ValueError("unreconciled_round")
    if cursor != len(records)-1:
        raise ValueError("unexpected_lifecycle_events")
    summary = json.loads((path / RESULTS).read_bytes())
    if canonical(summary) != canonical(derive_summary(records)):
        raise ValueError("semantic_summary_mismatch")
    if (path / REPORT).read_bytes() != render_html_report(summary).encode("utf-8"):
        raise ValueError("semantic_report_mismatch")
    return manifest


if __name__ == "__main__":
    root = Path(sys.argv[1])
    runs = list(root.glob("run-*"))
    if len(runs) != 1:
        raise SystemExit("expected exactly one fresh run dossier")
    manifest = verify_dossier(runs[0])
    expected_revision = os.getenv("BENCHMARK_REVISION")
    if expected_revision:
        first = json.loads((runs[0] / JOURNAL).read_bytes().splitlines()[0])
        if first["payload"]["revision"] != expected_revision:
            raise SystemExit("evidence revision mismatch")
    print(f"EVIDENCE_VERIFIED run={manifest['run_id']} records={manifest['record_count']}")
