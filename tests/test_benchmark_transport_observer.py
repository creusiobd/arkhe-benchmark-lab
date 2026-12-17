"""Observer delivery faults must not be converted to server success."""
import asyncio
import hashlib
import unittest

import httpx

from ci.resilience_load import ManagedLoad
from benchmark_runner import round_reconciliation_failures


class TransportObserverTests(unittest.IsolatedAsyncioTestCase):
    async def test_delayed_gateway_504_is_observed_not_erased(self):
        # Real TCP, controlled delivery delay beyond old 2s observation budget.
        # A 504 has already been decided by the synthetic gateway.
        async def handle(reader, writer):
            try:
                headers = await reader.readuntil(b"\r\n\r\n")
                if b"x-attempt-id: gate_1_0_1" in headers.lower():
                    await asyncio.sleep(2.15)
                    status = b"504 Gateway Timeout"
                else:
                    status = b"200 OK"
                writer.write(b"HTTP/1.1 " + status + b"\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")
                await writer.drain()
            finally:
                writer.close()
                await writer.wait_closed()

        server = await asyncio.start_server(handle, "127.0.0.1", 0)
        port = server.sockets[0].getsockname()[1]
        async with server:
            baseline = ManagedLoad(f"http://127.0.0.1:{port}", 1)
            async with httpx.AsyncClient(timeout=2.0, trust_env=False) as client:
                await baseline.charge(client, 0, {})
            self.assertEqual(baseline.counts["transport_unknown"], 1)
            self.assertEqual(baseline.transport_errors[0]["exception_type"], "ReadTimeout")
            self.assertEqual(baseline.counts["http_504"], 0)
            candidate = ManagedLoad(f"http://127.0.0.1:{port}", 1,
                                    observer_timeout=4.0, absolute_attempt_timeout=True,
                                    drain_timeout=15.0)
            async with httpx.AsyncClient(timeout=4.0, trust_env=False) as client:
                await candidate.charge(client, 0, {})
            self.assertEqual(candidate.counts["http_504"], 1)
            self.assertEqual(candidate.counts["http_200"], 1)
            self.assertEqual(candidate.counts["response_over_2000ms"], 1)
            self.assertEqual(candidate.counts["transport_unknown"], 0)

    async def test_persistent_transport_loss_remains_unknown(self):
        async def handle(request):
            raise httpx.ReadError("controlled loss", request=request)
        load = ManagedLoad("http://lab", 1, observer_timeout=4.0, absolute_attempt_timeout=True)
        async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
            await load.charge(client, 0, {})
        self.assertEqual(load.counts["transport_unknown"], 3)
        self.assertEqual(len(load.transport_errors), 3)
        self.assertEqual(load.transport_errors[0]["attempt_digest"],
                         hashlib.sha256(b"gate_1_0_1").hexdigest())
        self.assertEqual(load.counts["http_200"], 0)

    def test_exact_failed_round_reconciliation(self):
        baseline = {"generation": 5, "pool_generation": 4}
        final = {**baseline, "admitted": 4934, "terminal": 4934,
                 "attempts_total": 4934, "active": 0, "pool_waiters": 0,
                 "pool_available": 30, "pool_capacity": 30, "error_records_dropped": 0,
                 "outcomes": {"unknown": 0, "technical_error": 405}}
        report = {"drained": True, "counts": {"attempts": 4934, "offered": 4580,
                  "finished_transactions": 4580, "http_200": 4529,
                  "http_503": 359, "http_504": 41, "transport_unknown": 5}}
        self.assertCountEqual(round_reconciliation_failures(baseline, final, report),
                              ["transport_unknown", "http_response_count_mismatch", "http_error_count_mismatch"])
        # Observe five real server error responses; no synthetic reclassification.
        report["counts"]["http_504"] += 5
        report["counts"]["transport_unknown"] = 0
        self.assertEqual(round_reconciliation_failures(baseline, final, report), [])
