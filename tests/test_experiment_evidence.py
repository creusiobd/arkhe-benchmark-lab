import contextlib
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import httpx

from benchmark_runner import BenchmarkOrchestrator
from experiment_evidence import (ExperimentEvidenceWriter, JOURNAL, MANIFEST,
                                 REPORT, RESULTS, verify_dossier)
from tests.test_benchmark_reset_contract import FakeLoad, snapshot


def fake_html(_, output):
    Path(output).write_text("<html>test</html>", encoding="utf-8")


def complete_round(writer, number=1, failures=None):
    writer.append("ROUND_STARTED", {"round": number})
    writer.append("COHORT_ISOLATED", {"round": number, "baseline": snapshot(2)})
    writer.append("RUNNING", {"round": number})
    writer.append("DRAINING", {"round": number})
    writer.append("ROUND_EVIDENCE", {"round": number, "baseline": snapshot(2), "final": snapshot(2, 1),
                                   "load": FakeLoad().report() | {"drained": True},
                                   "reconciliation_failures": failures or [], "collection_errors": {}})
    writer.append("RECONCILED", {"round": number})


def summary():
    return {"rounds_count": 1, "rounds": [{"round": 1}]}


class EvidenceWriterTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.root = Path(self.folder.name) / "benchmark"

    def writer(self):
        writer = ExperimentEvidenceWriter(self.root, 1)
        writer.start({"revision": "test"})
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
        writer.append("DRAINING", {"round": 1})
        writer.append("ROUND_EVIDENCE", {
            "round": 1, "baseline": snapshot(2), "final": snapshot(2, 2),
            "load": FakeLoad().report() | {"drained": True},
            "reconciliation_failures": [], "collection_errors": {}})
        writer.append("RECONCILED", {"round": 1})
        with self.assertRaisesRegex(ValueError, "unreconciled_round"):
            writer.seal(summary(), fake_html)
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
        path = writer.seal(summary(), fake_html)
        manifest = verify_dossier(path)
        self.assertEqual(manifest["record_count"], 9)
        self.assertEqual(set(manifest["files"]), {JOURNAL, RESULTS, REPORT})

    def test_unsealed_interruption_is_rejected(self):
        writer = self.writer()
        complete_round(writer)
        with self.assertRaises(FileNotFoundError):
            verify_dossier(writer.path)

    def test_partial_write_or_corruption_is_rejected(self):
        writer = self.writer()
        complete_round(writer)
        path = writer.seal(summary(), fake_html)
        with (path / JOURNAL).open("ab") as stream:
            stream.write(b'{"partial":')
        with self.assertRaisesRegex(ValueError, "evidence_file_mismatch"):
            verify_dossier(path)

    def test_reconciliation_failure_cannot_seal(self):
        writer = self.writer()
        complete_round(writer, failures=["unknown"])
        with self.assertRaisesRegex(ValueError, "unreconciled_round"):
            writer.seal(summary(), fake_html)
        self.assertFalse(writer.sealed)
        self.assertFalse((writer.path / MANIFEST).exists())

    def test_report_generation_failure_is_not_swallowed(self):
        writer = self.writer()
        complete_round(writer)
        with self.assertRaises(OSError):
            writer.seal(summary(), lambda *_: (_ for _ in ()).throw(OSError("disk")))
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
        with self.assertRaisesRegex(ValueError, "summary_round_mismatch"):
            writer.seal({"rounds_count": 2, "rounds": []}, fake_html)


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
                return {"round": n, "delta_t_prod_minutes": float(n),
                        "coi": SimpleNamespace(direct_margin_loss_brl=1, total_gmv_loss_brl=2)}
            with patch.object(runner, "run_single_round", side_effect=round_result), \
                 patch("benchmark_runner.generate_html_report", side_effect=fake_html), \
                 patch("benchmark_runner.asyncio.sleep", new_callable=AsyncMock):
                await runner.execute_all()
            self.assertEqual(verify_dossier(runner.evidence_writer.path)["expected_rounds"], 3)
