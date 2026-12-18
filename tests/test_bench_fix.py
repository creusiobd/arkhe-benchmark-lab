"""BENCH-FIX: bounded diagnostic populations and fail-closed delivery evidence."""
import asyncio
import hashlib
import json
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx

from benchmark_runner import BenchmarkOrchestrator, round_reconciliation_failures
from ci.resilience_load import ManagedLoad, planned_schedule_sha256
from experiment_evidence import ExperimentEvidenceWriter, JOURNAL
from tests.test_benchmark_reset_contract import FakeLoad, snapshot


def final_snapshot(count, errors=0):
    result = snapshot(2, count)
    result["outcomes"] = {"unknown": 0, "technical_error": errors}
    return result


class BenchFixTests(unittest.IsolatedAsyncioTestCase):
    async def fixed_run(self, response_delay, *, interrupted=False):
        load = ManagedLoad("http://lab", 40203, 120, planned_offers=12)
        received = []
        real_client = httpx.AsyncClient

        async def handle(request):
            received.append((request.headers["x-attempt-id"], json.loads(request.content)))
            if interrupted:
                load.stop.set()
            await asyncio.sleep(response_delay)
            return httpx.Response(200)
        with patch("ci.resilience_load.httpx.AsyncClient",
                   side_effect=lambda **kw: real_client(transport=httpx.MockTransport(handle), **kw)):
            await load.run()
        return load.report(), received

    async def test_same_population_even_when_delivery_timing_changes(self):
        first, first_received = await self.fixed_run(0)
        second, second_received = await self.fixed_run(.015)
        self.assertEqual(first_received, second_received)
        expected = planned_schedule_sha256(40203, 120, 12)
        for report in (first, second):
            self.assertEqual(report["planned_offers"], 12)
            self.assertEqual(report["counts"]["offered"], 12)
            self.assertEqual(report["schedule_sha256"], expected)
            self.assertEqual(report["planned_schedule_sha256"], expected)
            self.assertEqual(round_reconciliation_failures(snapshot(2), final_snapshot(12), report), [])
        self.assertNotEqual(expected, planned_schedule_sha256(40202, 120, 12))
        # A forged matching claimed/delivered digest does not pass regeneration.
        forged = first | {"schedule_sha256": "f" * 64, "planned_schedule_sha256": "f" * 64}
        self.assertIn("fixed_cohort_schedule_mismatch",
                      round_reconciliation_failures(snapshot(2), final_snapshot(12), forged))

    async def test_interrupted_fixed_cohort_is_not_a_success(self):
        report, received = await self.fixed_run(0, interrupted=True)
        self.assertLess(len(received), 12)
        failures = round_reconciliation_failures(snapshot(2), final_snapshot(len(received)), report)
        self.assertIn("fixed_cohort_incomplete", failures)
        self.assertIn("fixed_cohort_schedule_mismatch", failures)

    def test_bounded_plan_and_historical_path(self):
        for count in (0, 10001, True, 1.5):
            with self.assertRaises(ValueError):
                ManagedLoad("http://lab", 1, planned_offers=count)
        # Reconstruct the logged PR #47 round without touching historical evidence.
        report = {"drained": True, "counts": {"attempts": 4025, "offered": 3948,
                  "finished_transactions": 3948, "http_200": 3948, "http_503": 58,
                  "http_504": 17, "transport_unknown": 2}}
        self.assertCountEqual(round_reconciliation_failures(snapshot(2), final_snapshot(4025, 77), report),
                              ["transport_unknown", "http_response_count_mismatch", "http_error_count_mismatch"])

    async def test_504_beyond_unchanged_four_second_observer_remains_unknown(self):
        # Real loopback TCP. Commit server outcome before transport delay;
        # client deadline unchanged; a later retry is a distinct attempt.
        terminal = {}
        delayed_done = asyncio.Event()
        async def handle(reader, writer):
            delayed = False
            try:
                header = await reader.readuntil(b"\r\n\r\n")
                attempt = next(line.split(b":", 1)[1].strip().decode()
                               for line in header.split(b"\r\n")
                               if line.lower().startswith(b"x-attempt-id:"))
                delayed = attempt.endswith("_1")
                terminal[hashlib.sha256(attempt.encode()).hexdigest()] = 504 if delayed else 200
                if delayed:
                    await asyncio.sleep(4.15)
                status = b"504 Gateway Timeout" if delayed else b"200 OK"
                writer.write(b"HTTP/1.1 " + status + b"\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")
                try:
                    await writer.drain()
                except (ConnectionError, OSError):
                    pass
            finally:
                writer.close()
                try:
                    await writer.wait_closed()
                except (ConnectionError, OSError):
                    pass
                if delayed:
                    delayed_done.set()

        server = await asyncio.start_server(handle, "127.0.0.1", 0)
        port = server.sockets[0].getsockname()[1]
        load = ManagedLoad(f"http://127.0.0.1:{port}", 40203, observer_timeout=4.0,
                           absolute_attempt_timeout=True, drain_timeout=15.0)
        async with server:
            async with httpx.AsyncClient(timeout=4.0, trust_env=False) as client:
                await load.charge(client, 0, {})
            await asyncio.wait_for(delayed_done.wait(), 2.0)
        self.assertEqual(load.counts["transport_unknown"], 1)
        self.assertEqual(load.counts["http_504"], 0)
        self.assertEqual(load.counts["http_200"], 1)
        self.assertEqual(terminal[load.transport_errors[0]["attempt_digest"]], 504)
        report = load.report()
        report["drained"] = True
        report["counts"]["offered"] = 1
        self.assertCountEqual(round_reconciliation_failures(snapshot(2), final_snapshot(2, 1), report),
                              ["transport_unknown", "http_response_count_mismatch", "http_error_count_mismatch"])

    async def test_slow_durable_write_does_not_block_load_loop(self):
        entered, release = threading.Event(), threading.Event()
        runner = BenchmarkOrchestrator()
        loop_thread = threading.get_ident()
        writer_thread = []
        with tempfile.TemporaryDirectory() as folder:
            runner.evidence_writer = ExperimentEvidenceWriter(Path(folder), 1)
            runner.evidence_writer.start({})
            original = runner.evidence_writer.append

            def slow_write(event, payload):
                writer_thread.append(threading.get_ident())
                entered.set()
                if not release.wait(2):
                    raise AssertionError("load loop starved by synchronous evidence write")
                original(event, payload)

            async def deliver_under_write():
                while not entered.is_set():
                    await asyncio.sleep(.001)
                load = ManagedLoad("http://lab", 1, observer_timeout=4.0,
                                   absolute_attempt_timeout=True)
                async def handle(request):
                    await asyncio.sleep(.015)
                    return httpx.Response(504 if request.headers["x-attempt-id"].endswith("_1") else 200)
                try:
                    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
                        await load.charge(client, 0, {})
                    self.assertEqual(load.counts["http_504"], 1)
                    self.assertEqual(load.counts["http_200"], 1)
                    self.assertEqual(load.counts["transport_unknown"], 0)
                finally:
                    release.set()

            with patch.object(runner.evidence_writer, "append", side_effect=slow_write):
                await asyncio.gather(runner._live_event("RUNNING", {"round": 1}), deliver_under_write())
            self.assertNotEqual(writer_thread, [loop_thread])
            records = [json.loads(l) for l in (runner.evidence_writer.path / JOURNAL).read_bytes().splitlines()]
            self.assertEqual(records[-1]["event"], "RUNNING")
            self.assertEqual(records[-1]["sequence"], 3)

    async def test_cancelled_write_joins_worker_before_propagating(self):
        entered, release, finished = threading.Event(), threading.Event(), threading.Event()
        runner = BenchmarkOrchestrator()
        with tempfile.TemporaryDirectory() as folder:
            runner.evidence_writer = ExperimentEvidenceWriter(Path(folder), 1)
            runner.evidence_writer.start({})
            original = runner.evidence_writer.append

            def slow_write(event, payload):
                entered.set()
                if not release.wait(2):
                    raise AssertionError("worker timed out")
                original(event, payload)
                finished.set()

            with patch.object(runner.evidence_writer, "append", side_effect=slow_write):
                task = asyncio.create_task(runner._live_event("RUNNING", {"round": 1}))
                while not entered.is_set():
                    await asyncio.sleep(.001)
                task.cancel()
                await asyncio.sleep(.005)
                self.assertFalse(task.done())
                release.set()
                with self.assertRaises(asyncio.CancelledError):
                    await task
            self.assertTrue(finished.is_set())
            runner._event("INCONCLUSIVE", {"reason": "controlled cancellation"})
            records = [json.loads(l) for l in (runner.evidence_writer.path / JOURNAL).read_bytes().splitlines()]
            self.assertEqual([r["event"] for r in records[-2:]], ["RUNNING", "INCONCLUSIVE"])
            self.assertEqual(records[-1]["previous_sha256"], records[-2]["sha256"])

    async def test_cancel_during_drain_does_not_publish_reconciled(self):
        entered, release = threading.Event(), threading.Event()
        runner = BenchmarkOrchestrator()
        load = FakeLoad()
        snapshots = iter((snapshot(1), snapshot(2), snapshot(2, 1)))
        def handle(request):
            if request.url.path.endswith("/evidence"):
                return httpx.Response(200, json=next(snapshots))
            if request.url.path.endswith("/config"):
                return httpx.Response(200, json={"stochastic_mode": True, "target_tps": 120})
            return httpx.Response(200, json={})
        with tempfile.TemporaryDirectory() as folder:
            runner.evidence_writer = ExperimentEvidenceWriter(Path(folder), 1)
            runner.evidence_writer.start({})
            original = runner.evidence_writer.append
            def slow_drain(event, payload):
                if event == "DRAINING":
                    entered.set()
                    if not release.wait(2):
                        raise AssertionError("worker timed out")
                original(event, payload)
            async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
                async def run():
                    async with runner.managed_round(client, 1):
                        pass
                with patch("benchmark_runner.ManagedLoad", return_value=load), patch.object(
                    runner.evidence_writer, "append", side_effect=slow_drain
                ):
                    task = asyncio.create_task(run())
                    while not entered.is_set():
                        await asyncio.sleep(.001)
                    task.cancel()
                    release.set()
                    with self.assertRaises(asyncio.CancelledError):
                        await task
            self.assertTrue(load.stop.is_set())
            records = [json.loads(l) for l in (runner.evidence_writer.path / JOURNAL).read_bytes().splitlines()]
            self.assertNotIn("RECONCILED", [r["event"] for r in records])
            record = next(r for r in records if r["event"] == "ROUND_EVIDENCE")
            self.assertIn("cleanup_cancelled", record["payload"]["reconciliation_failures"])
