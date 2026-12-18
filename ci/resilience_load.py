"""CI-only stochastic load; producer ownership and bounded drain."""
import asyncio
import hashlib
import json
import math
import random
from collections import Counter
from time import monotonic_ns
import httpx


MAX_FIXED_OFFERS = 10000


def offer_values(rng, payload_rng, tps):
    return (rng.expovariate(tps),
            {"card_token": f"tok_{payload_rng.randint(1000,9999)}_4242",
             "amount_cents": payload_rng.choice([4900,12000,18900,35000])})


def update_schedule(digest, index, gap, payload):
    digest.update(json.dumps([index, gap.hex(), payload],
                             sort_keys=True, separators=(",", ":")).encode()+b"\n")


def planned_schedule_sha256(seed, tps, offers):
    """Pre-register a bounded population (arrivals/payloads), not actual timing."""
    if type(offers) is not int or not 1 <= offers <= MAX_FIXED_OFFERS:
        raise ValueError("fixed_offer_count")
    if type(seed) is not int or type(tps) not in (int, float) or not math.isfinite(tps) or tps <= 0:
        raise ValueError("fixed_offer_parameters")
    rng, payload_rng = random.Random(seed), random.Random(seed ^ 0xA51)
    digest = hashlib.sha256()
    for index in range(offers):
        gap, payload = offer_values(rng, payload_rng, tps)
        update_schedule(digest, index, gap, payload)
    return digest.hexdigest()


class ManagedLoad:
    def __init__(self, base_http, seed, tps=120.0, *, observer_timeout=2.0,
                 absolute_attempt_timeout=False, drain_timeout=10.0, planned_offers=None):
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
        self.max_offer_wait_overrun_ns = 0
        self.max_response_elapsed_ns = 0
        self.planned_offers = planned_offers
        self.planned_schedule = (planned_schedule_sha256(seed, tps, planned_offers)
                                 if planned_offers is not None else None)

    def record_transport_error(self, attempt_id, exc, started_ns):
        self.counts["transport_unknown"] += 1
        if len(self.transport_errors) < 4096:
            self.transport_errors.append({
                "attempt_digest": hashlib.sha256(attempt_id.encode()).hexdigest(),
                "exception_type": type(exc).__name__,
                "elapsed_ms": round((monotonic_ns() - started_ns) / 1e6, 3),
                "started_offset_ns": (started_ns - self.started_ns
                                      if self.started_ns is not None else None),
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
                    elapsed_ns = monotonic_ns() - started_ns
                    self.max_response_elapsed_ns = max(self.max_response_elapsed_ns, elapsed_ns)
                    elapsed_ms = elapsed_ns / 1e6
                    if elapsed_ms > self.observer_timeout * 1000:
                        self.counts["response_over_observer_timeout"] += 1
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
        gap, payload = offer_values(self.rng, self.payload_rng, self.tps)
        update_schedule(self.schedule, index, gap, payload)
        return gap, payload

    async def run(self):
        limits = httpx.Limits(max_keepalive_connections=400, max_connections=1000)
        async with httpx.AsyncClient(limits=limits, timeout=self.observer_timeout, trust_env=False) as client:
            self.started_ns = monotonic_ns()
            self.ready.set()
            try:
                while not self.stop.is_set() and (
                    self.planned_offers is None or self.counts["offered"] < self.planned_offers
                ):
                    index = self.counts["offered"]
                    gap, payload = self.next_offer(index)
                    self.counts["offered"] += 1
                    task = asyncio.create_task(self.charge(client, index, payload))
                    self.tasks.add(task)
                    task.add_done_callback(self.tasks.discard)
                    self.peak_pending = max(self.peak_pending, len(self.tasks))
                    wait_started_ns = monotonic_ns()
                    try:
                        await asyncio.wait_for(self.stop.wait(), timeout=gap)
                    except asyncio.TimeoutError:
                        # Includes timer/scheduling overhead; not a pure loop-lag measure.
                        overrun_ns = max(0, monotonic_ns() - wait_started_ns - int(gap * 1e9))
                        self.max_offer_wait_overrun_ns = max(self.max_offer_wait_overrun_ns, overrun_ns)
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
                    cohort_mode="fixed" if self.planned_offers is not None else "externally_stopped",
                    planned_offers=self.planned_offers, planned_schedule_sha256=self.planned_schedule,
                    max_offer_wait_overrun_ns=self.max_offer_wait_overrun_ns,
                    max_response_elapsed_ns=self.max_response_elapsed_ns,
                    observer_timeout_sec=self.observer_timeout,
                    absolute_attempt_timeout=self.absolute_attempt_timeout,
                    drain_timeout_sec=self.drain_timeout,
                    transport_errors=list(self.transport_errors),
                    transport_errors_dropped=self.transport_errors_dropped)
