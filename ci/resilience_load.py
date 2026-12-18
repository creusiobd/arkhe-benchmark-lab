"""CI-only stochastic load; producer ownership and bounded drain."""
import asyncio
import hashlib
import json
import random
from collections import Counter
from time import monotonic_ns
import httpx


class ManagedLoad:
    def __init__(self, base_http, seed, tps=120.0, *, observer_timeout=2.0,
                 absolute_attempt_timeout=False, drain_timeout=10.0):
        self.url = base_http.rstrip("/") + "/v1/charge"
        self.seed, self.tps = seed, tps
        self.stop, self.ready = asyncio.Event(), asyncio.Event()
        self.tasks, self.counts = set(), Counter()
        self.rng, self.payload_rng = random.Random(seed), random.Random(seed ^ 0xA51)
        self.schedule = hashlib.sha256()
        self.peak_pending = 0
        self.started_ns = self.stopped_ns = None
        self.drained = False
        self.observer_timeout = observer_timeout
        self.absolute_attempt_timeout = absolute_attempt_timeout
        self.drain_timeout = drain_timeout
        self.transport_errors = []
        self.transport_errors_dropped = 0

    def record_transport_error(self, attempt_id, exc, started_ns):
        self.counts["transport_unknown"] += 1
        if len(self.transport_errors) < 4096:
            self.transport_errors.append({
                "attempt_digest": hashlib.sha256(attempt_id.encode()).hexdigest(),
                "exception_type": type(exc).__name__,
                "elapsed_ms": round((monotonic_ns() - started_ns) / 1e6, 3),
            })
        else:
            self.transport_errors_dropped += 1

    async def charge(self, client, index, payload):
        try:
            for attempt in range(1, 4):
                self.counts["attempts"] += 1
                tx = f"gate_{self.seed}_{index}"
                attempt_id = f"{tx}_{attempt}"
                started_ns = monotonic_ns()
                headers = {"x-transaction-id": tx, "x-attempt-id": attempt_id}
                try:
                    if self.absolute_attempt_timeout:
                        async with asyncio.timeout(self.observer_timeout):
                            response = await client.post(self.url, json=payload, headers=headers)
                    else:
                        response = await client.post(self.url, json=payload, headers=headers)
                    self.counts[f"http_{response.status_code}"] += 1
                    # Preserve observer delivery latency independently of server SLA.
                    elapsed_ms = (monotonic_ns() - started_ns) / 1e6
                    if elapsed_ms > 1500:
                        self.counts["response_over_1500ms"] += 1
                    if elapsed_ms > 2000:
                        self.counts["response_over_2000ms"] += 1
                    retry = response.status_code in (503, 504)
                except (TimeoutError, httpx.TimeoutException, httpx.NetworkError) as exc:
                    self.record_transport_error(attempt_id, exc, started_ns)
                    retry = True
                except httpx.TransportError as exc:
                    self.record_transport_error(attempt_id, exc, started_ns)
                    return  # preserve prior no-retry behavior for other transport faults
                except Exception:
                    self.counts["client_error"] += 1
                    return
                if not retry or attempt == 3:
                    return
                await asyncio.sleep(0.150 * attempt)
        except asyncio.CancelledError:
            self.counts["cancelled_tasks"] += 1
            raise
        finally:
            self.counts["finished_transactions"] += 1

    def next_offer(self, index):
        gap = self.rng.expovariate(self.tps)
        payload = {"card_token": f"tok_{self.payload_rng.randint(1000,9999)}_4242",
                   "amount_cents": self.payload_rng.choice([4900,12000,18900,35000])}
        self.schedule.update(json.dumps([index, gap.hex(), payload],
                             sort_keys=True, separators=(",", ":")).encode()+b"\n")
        return gap, payload

    async def run(self):
        limits = httpx.Limits(max_keepalive_connections=400, max_connections=1000)
        async with httpx.AsyncClient(limits=limits, timeout=self.observer_timeout, trust_env=False) as client:
            self.started_ns = monotonic_ns()
            self.ready.set()
            try:
                while not self.stop.is_set():
                    index = self.counts["offered"]
                    gap, payload = self.next_offer(index)
                    self.counts["offered"] += 1
                    task = asyncio.create_task(self.charge(client, index, payload))
                    self.tasks.add(task)
                    task.add_done_callback(self.tasks.discard)
                    self.peak_pending = max(self.peak_pending, len(self.tasks))
                    try:
                        await asyncio.wait_for(self.stop.wait(), timeout=gap)
                    except asyncio.TimeoutError:
                        pass
            finally:
                self.stopped_ns = monotonic_ns()
                if self.tasks:
                    _, pending = await asyncio.wait(tuple(self.tasks), timeout=self.drain_timeout)
                    if pending:
                        self.counts["undrained"] += len(pending)
                        for task in pending:
                            task.cancel()
                        await asyncio.gather(*pending, return_exceptions=True)
                self.drained = not self.counts["undrained"]

    def report(self):
        seconds = ((self.stopped_ns-self.started_ns)/1e9
                   if self.stopped_ns is not None and self.started_ns is not None else None)
        return dict(seed=self.seed, target_tps=self.tps, schedule_sha256=self.schedule.hexdigest(),
                    emission_seconds=seconds, observed_offers_per_second=(
                        self.counts["offered"]/seconds if seconds else None),
                    counts=dict(self.counts), peak_pending=self.peak_pending, drained=self.drained,
                    observer_timeout_sec=self.observer_timeout,
                    absolute_attempt_timeout=self.absolute_attempt_timeout,
                    drain_timeout_sec=self.drain_timeout,
                    transport_errors=list(self.transport_errors),
                    transport_errors_dropped=self.transport_errors_dropped)
