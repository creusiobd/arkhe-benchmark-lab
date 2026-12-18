"""Benchmark rounds must not treat an HTTP 409 or contaminated cohort as evidence."""
import asyncio
import unittest
from unittest.mock import patch

import httpx

from benchmark_runner import BenchmarkOrchestrator


def snapshot(generation, n=0):
    return {"generation": generation, "pool_generation": generation,
            "active": 0, "pool_waiters": 0, "pool_available": 30, "pool_capacity": 30,
            "admitted": n, "terminal": n, "attempts_total": n, "error_records_dropped": 0,
            "outcomes": {"unknown": 0, "technical_error": 0}}


class FakeLoad:
    def __init__(self, *_, **__):
        self.ready = asyncio.Event()
        self.stop = asyncio.Event()

    async def run(self):
        self.ready.set()
        await self.stop.wait()

    def report(self):
        return {"drained": self.stop.is_set(), "counts": {
            "attempts": 1, "offered": 1, "finished_transactions": 1, "http_200": 1}}


class TestBenchmarkRoundIsolation(unittest.IsolatedAsyncioTestCase):
    async def test_refused_reset_does_not_start_load(self):
        def handle(request):
            if request.url.path.endswith("/evidence"):
                return httpx.Response(200, json=snapshot(1))
            if request.url.path.endswith("/reset"):
                return httpx.Response(409, json={"detail": "active_attempts_drain_required"})
            return httpx.Response(200, json={})
        async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
            with patch("benchmark_runner.ManagedLoad") as factory:
                with self.assertRaises(httpx.HTTPStatusError):
                    async with BenchmarkOrchestrator().managed_round(client, 1):
                        self.fail("benchmark must not run after a refused reset")
                factory.assert_not_called()

    async def test_round_drains_and_reconciles_before_return(self):
        async def run(final_count):
            snapshots = iter((snapshot(1), snapshot(2), snapshot(2, final_count)))
            def handle(request):
                if request.url.path.endswith("/evidence"):
                    return httpx.Response(200, json=next(snapshots))
                if request.url.path.endswith("/config"):
                    return httpx.Response(200, json={"stochastic_mode": True, "target_tps": 120})
                return httpx.Response(200, json={})
            async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
                with patch("benchmark_runner.ManagedLoad", FakeLoad):
                    async with BenchmarkOrchestrator().managed_round(client, 1):
                        pass
        await run(1)
        with self.assertRaisesRegex(RuntimeError, "benchmark_round_evidence_not_reconciled"):
            await run(2)

    async def test_failed_round_persists_evidence_before_raise(self):
        import json
        import tempfile
        from pathlib import Path
        from experiment_evidence import ExperimentEvidenceWriter, JOURNAL
        snapshots = iter((snapshot(1), snapshot(2), snapshot(2, 2)))

        def handle(request):
            if request.url.path.endswith("/evidence"):
                return httpx.Response(200, json=next(snapshots))
            if request.url.path.endswith("/config"):
                return httpx.Response(200, json={"stochastic_mode": True, "target_tps": 120})
            return httpx.Response(200, json={})

        with tempfile.TemporaryDirectory() as directory:
            benchmark = BenchmarkOrchestrator()
            benchmark.evidence_writer = ExperimentEvidenceWriter(Path(directory), 1)
            benchmark.evidence_writer.start({})
            async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
                with patch("benchmark_runner.ManagedLoad", FakeLoad):
                    with self.assertRaisesRegex(RuntimeError, "client_attempt_count_mismatch"):
                        async with benchmark.managed_round(client, 1):
                            pass
            records = [json.loads(line) for line in (benchmark.evidence_writer.path / JOURNAL).read_text().splitlines()]
            evidence = next(r["payload"] for r in records if r["event"] == "ROUND_EVIDENCE")
            self.assertIn("client_attempt_count_mismatch", evidence["reconciliation_failures"])
            self.assertEqual(evidence["final"]["admitted"], 2)
