import contextlib
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

import httpx

from benchmark_runner import BenchmarkOrchestrator
from experiment_evidence import (ExperimentEvidenceWriter, JOURNAL, MANIFEST,
                                 REPORT, RESULTS, verify_dossier)
from tests.test_benchmark_reset_contract import FakeLoad, snapshot
from decision_evidence import DecisionReplay, SCIENTIFIC_CONTRACT
from report_generator import generate_html_report


def fake_html(_, output):
    generate_html_report(_, output)


def decision_trace(writer, number=1, *, censored=False, missing=False):
    replay = DecisionReplay()
    count = 0
    for i in range(1, 6):
        count += 1
        elapsed = i * 1_000_000_000
        if missing and i == 1:
            writer.append("OBSERVATION_FAILED", {"round": number, "index": count,
                          "elapsed_ns": elapsed, "error_type": "ReadTimeout"})
            continue
        snap = {"timestamp": float(i), "resources": {"antifraud_pool_utilization_ratio": .7},
                "queueing": {}, "traffic": {"attempts_total": i*100},
                "outcomes": {"technical_timeouts": 0, "pool_exhaustion_errors": 0},
                "latency_ms": {"p95": 1500 if i >= 4 and not censored else 100}}
        obs = {"round": number, "index": count, "elapsed_ns": elapsed, "snapshot": snap}
        writer.append("OBSERVATION_CAPTURED", obs)
        writer.append("DECISION_EVALUATED", replay.evaluate(obs))
    writer.append("OBSERVATION_ENDED", {"round": number, "observation_count": count,
                  "elapsed_ns": 127_000_000_000 if censored else 5_000_000_000,
                  "reason": "time_limit" if censored else "traditional_alert"})


def complete_round(writer, number=1, failures=None, **trace_options):
    writer.append("ROUND_STARTED", {"round": number})
    writer.append("COHORT_ISOLATED", {"round": number, "baseline": snapshot(2)})
    writer.append("RUNNING", {"round": number})
    decision_trace(writer, number, **trace_options)
    writer.append("DRAINING", {"round": number})
    writer.append("ROUND_EVIDENCE", {"round": number, "baseline": snapshot(2), "final": snapshot(2, 1),
                                   "load": FakeLoad().report() | {"drained": True},
                                   "reconciliation_failures": failures or [], "collection_errors": {}})
    writer.append("RECONCILED", {"round": number})


def summary(writer):
    return writer.derive_summary()


class EvidenceWriterTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.root = Path(self.folder.name) / "benchmark"

    def writer(self):
        writer = ExperimentEvidenceWriter(self.root, 1)
        writer.start({"revision": "test", "scientific_contract": SCIENTIFIC_CONTRACT, "time_scale": 10})
        return writer

    def test_preflight_creates_directory_and_records(self):
        writer = self.writer()
        self.assertTrue(writer.path.is_dir())
        records = [json.loads(line) for line in (writer.path / JOURNAL).read_text().splitlines()]
        self.assertEqual([r["event"] for r in records], ["INITIALIZED", "STORAGE_VERIFIED"])
        self.assertFalse((writer.path / ".preflight").exists())

    def test_preflight_permission_denial(self):
        with patch("experiment_evidence.atomic_write", side_effect=PermissionError("denied")):
            with self.assertRaises(PermissionError):
                self.writer()

    @unittest.skipIf(os.geteuid() == 0, "requires non-root filesystem permissions")
    def test_real_nonroot_directory_denies_write(self):
        self.root.mkdir()
        self.root.chmod(0o555)
        try:
            with self.assertRaises(PermissionError):
                self.writer()
        finally:
            self.root.chmod(0o755)

    def test_false_empty_failure_list_cannot_hide_mismatched_cohort(self):
        writer = self.writer()
        writer.append("ROUND_STARTED", {"round": 1})
        writer.append("COHORT_ISOLATED", {"round": 1, "baseline": snapshot(2)})
        writer.append("RUNNING", {"round": 1})
        decision_trace(writer)
        writer.append("DRAINING", {"round": 1})
        writer.append("ROUND_EVIDENCE", {
            "round": 1, "baseline": snapshot(2), "final": snapshot(2, 2),
            "load": FakeLoad().report() | {"drained": True},
            "reconciliation_failures": [], "collection_errors": {}})
        writer.append("RECONCILED", {"round": 1})
        with self.assertRaisesRegex(ValueError, "unreconciled_round"):
            writer.seal(summary(writer), fake_html)
        self.assertFalse((writer.path / MANIFEST).exists())

    def test_reexecution_keeps_prior_journal_bytes(self):
        first = self.writer()
        prior = (first.path / JOURNAL).read_bytes()
        second = self.writer()
        self.assertNotEqual(first.path, second.path)
        self.assertEqual((first.path / JOURNAL).read_bytes(), prior)
        with self.assertRaises(FileExistsError):
            first.start({})

    def test_seal_and_independent_verify(self):
        writer = self.writer()
        complete_round(writer)
        path = writer.seal(summary(writer), fake_html)
        manifest = verify_dossier(path)
        self.assertEqual(manifest["record_count"], 20)
        self.assertEqual(set(manifest["files"]), {JOURNAL, RESULTS, REPORT})

    def test_unsealed_interruption_is_rejected(self):
        writer = self.writer()
        complete_round(writer)
        with self.assertRaises(FileNotFoundError):
            verify_dossier(writer.path)

    def test_partial_write_or_corruption_is_rejected(self):
        writer = self.writer()
        complete_round(writer)
        path = writer.seal(summary(writer), fake_html)
        with (path / JOURNAL).open("ab") as stream:
            stream.write(b'{"partial":')
        with self.assertRaisesRegex(ValueError, "evidence_file_mismatch"):
            verify_dossier(path)

    def test_reconciliation_failure_cannot_seal(self):
        writer = self.writer()
        complete_round(writer, failures=["unknown"])
        with self.assertRaisesRegex(ValueError, "unreconciled_round"):
            writer.seal(summary(writer), fake_html)
        self.assertFalse(writer.sealed)
        self.assertFalse((writer.path / MANIFEST).exists())

    def test_report_generation_failure_is_not_swallowed(self):
        writer = self.writer()
        complete_round(writer)
        with self.assertRaises(OSError):
            writer.seal(summary(writer), lambda *_: (_ for _ in ()).throw(OSError("disk")))
        self.assertFalse((writer.path / MANIFEST).exists())

    def test_fsync_failure_blocks_additional_appends(self):
        writer = self.writer()
        with patch("experiment_evidence.os.fsync", side_effect=OSError("disk")):
            with self.assertRaises(OSError):
                writer.append("ROUND_STARTED", {"round": 1})
        self.assertTrue(writer.faulted)
        with self.assertRaisesRegex(RuntimeError, "evidence_writer_not_available"):
            writer.append("INCONCLUSIVE", {})

    def test_summary_must_match_rounds(self):
        writer = self.writer()
        complete_round(writer)
        with self.assertRaisesRegex(ValueError, "semantic_summary_mismatch"):
            writer.seal({"rounds_count": 2, "rounds": []}, fake_html)

    def test_contradictory_summary_rejected_before_seal(self):
        writer = self.writer()
        complete_round(writer)
        false = summary(writer) | {"hypothesis_confirmed": True, "p_value": .000001,
                                   "mean_delta_t_minutes": 99.0}
        with self.assertRaisesRegex(ValueError, "semantic_summary_mismatch"):
            writer.seal(false, fake_html)
        self.assertFalse((writer.path / MANIFEST).exists())

    def test_censored_is_not_imputed(self):
        writer = self.writer()
        complete_round(writer, censored=True)
        result = summary(writer)
        self.assertEqual(result["hypothesis_status"], "INCONCLUSIVE")
        self.assertIsNone(result["p_value"])
        self.assertIsNone(result["rounds"][0]["delta_t_minutes"])
        self.assertEqual(result["censored_rounds"], 1)
        path = writer.seal(result, fake_html)
        self.assertEqual(verify_dossier(path)["status"], "SEALED")
        self.assertNotIn("Rejeitada com 99%", (path / REPORT).read_text())

    def test_missing_observation_is_not_silently_excluded(self):
        writer = self.writer()
        complete_round(writer, missing=True)
        result = summary(writer)
        self.assertEqual(result["incomplete_rounds"], 1)
        self.assertEqual(result["hypothesis_status"], "INCONCLUSIVE")
        self.assertIsNone(result["rounds"][0]["delta_t_minutes"])

    def test_rehashed_false_summary_rejected(self):
        from experiment_evidence import canonical, digest
        writer = self.writer()
        complete_round(writer)
        path = writer.seal(summary(writer), fake_html)
        false = summary(writer) | {"hypothesis_confirmed": True, "p_value": .000001}
        data = canonical(false) + b"\n"
        (path / RESULTS).write_bytes(data)
        manifest = json.loads((path / MANIFEST).read_bytes())
        manifest["files"][RESULTS] = {"sha256": digest(data), "bytes": len(data)}
        (path / MANIFEST).write_bytes(canonical(manifest))
        with self.assertRaisesRegex(ValueError, "semantic_summary_mismatch"):
            verify_dossier(path)

    def test_report_must_match_semantic_summary(self):
        writer = self.writer()
        complete_round(writer)
        with self.assertRaisesRegex(ValueError, "semantic_report_mismatch"):
            writer.seal(summary(writer), lambda _src, out: Path(out).write_text("<html>wrong</html>"))
        self.assertFalse((writer.path / MANIFEST).exists())

    def test_missing_decision_pair_rejected(self):
        from decision_evidence import derive_summary
        writer = self.writer()
        complete_round(writer)
        records = [json.loads(line) for line in (writer.path / JOURNAL).read_text().splitlines()]
        records.pop(next(i for i, r in enumerate(records) if r["event"] == "DECISION_EVALUATED"))
        with self.assertRaisesRegex(ValueError, "missing_decision"):
            derive_summary(records)

    def test_report_rehashed_still_rejected(self):
        from experiment_evidence import canonical, digest
        writer = self.writer()
        complete_round(writer)
        path = writer.seal(summary(writer), fake_html)
        data = b"<html>False proof</html>"
        (path / REPORT).write_bytes(data)
        manifest = json.loads((path / MANIFEST).read_bytes())
        manifest["files"][REPORT] = {"sha256": digest(data), "bytes": len(data)}
        (path / MANIFEST).write_bytes(canonical(manifest))
        with self.assertRaisesRegex(ValueError, "semantic_report_mismatch"):
            verify_dossier(path)

    def test_decision_replay_rejects_forged_output(self):
        from decision_evidence import derive_summary
        writer = self.writer()
        complete_round(writer)
        records = [json.loads(line) for line in (writer.path / JOURNAL).read_text().splitlines()]
        decision = next(r for r in records if r["event"] == "DECISION_EVALUATED")
        decision["payload"]["arkhe"]["triggered"] = True
        with self.assertRaisesRegex(ValueError, "decision_replay_mismatch"):
            derive_summary(records)


class OrchestrationEvidenceTests(unittest.IsolatedAsyncioTestCase):
    async def test_failed_preflight_prevents_benchmark_start(self):
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, {"BENCHMARK_ARTIFACT_DIR": folder}):
            runner = BenchmarkOrchestrator()
            with patch.object(runner, "_execute_benchmark", new_callable=AsyncMock) as execute, \
                 patch("experiment_evidence.atomic_write", side_effect=PermissionError("denied")):
                with self.assertRaises(PermissionError):
                    await runner.execute_all()
                execute.assert_not_awaited()

    async def test_primary_failure_survives_evidence_failure_and_drains(self):
        snapshots = iter((snapshot(1), snapshot(2), snapshot(2, 1)))
        def handle(request):
            if request.url.path.endswith("/evidence"):
                return httpx.Response(200, json=next(snapshots))
            if request.url.path.endswith("/config"):
                return httpx.Response(200, json={"stochastic_mode": True, "target_tps": 120})
            return httpx.Response(200, json={})

        with tempfile.TemporaryDirectory() as folder:
            benchmark = BenchmarkOrchestrator()
            benchmark.evidence_writer = ExperimentEvidenceWriter(Path(folder), 1)
            benchmark.evidence_writer.start({})
            load = FakeLoad()
            original = benchmark.evidence_writer.append

            def fail_drain(event, payload):
                if event in ("DRAINING", "ROUND_EVIDENCE"):
                    raise PermissionError("injected persistence fault")
                return original(event, payload)

            async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
                with patch("benchmark_runner.ManagedLoad", return_value=load), \
                     patch.object(benchmark.evidence_writer, "append", side_effect=fail_drain):
                    output = io.StringIO()
                    with contextlib.redirect_stdout(output):
                        with self.assertRaisesRegex(ValueError, "primary") as error:
                            async with benchmark.managed_round(client, 1):
                                raise ValueError("primary")
                    self.assertTrue(load.stop.is_set())
                    self.assertIn("BENCHMARK_ROUND_EVIDENCE", output.getvalue())
                    self.assertTrue(any("Evidence failure" in note for note in error.exception.__notes__))

    async def test_execute_all_seals_and_calls_report(self):
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, {"BENCHMARK_ARTIFACT_DIR": folder}):
            runner = BenchmarkOrchestrator(target_rounds=3)
            async def round_result(n):
                complete_round(runner.evidence_writer, n)
                return None
            with patch.object(runner, "run_single_round", side_effect=round_result), \
                 patch("benchmark_runner.generate_html_report", side_effect=fake_html), \
                 patch("benchmark_runner.asyncio.sleep", new_callable=AsyncMock):
                await runner.execute_all()
            self.assertEqual(verify_dossier(runner.evidence_writer.path)["expected_rounds"], 3)
