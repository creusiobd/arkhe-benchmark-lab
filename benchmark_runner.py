import asyncio
import json
import os
import sys
import time
from pathlib import Path
from contextlib import asynccontextmanager
from ci.resilience_load import ManagedLoad
from experiment_evidence import ExperimentEvidenceWriter, round_reconciliation_failures
from decision_evidence import DecisionReplay, Observation, SCIENTIFIC_CONTRACT

if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    except Exception:
        pass

import httpx
from report_generator import generate_html_report

LAB_HOST = os.getenv("LAB_HOST", "http://localhost:8080")
TELEMETRY_URL = f"{LAB_HOST}/telemetry/as_of"
CHAOS_URL = f"{LAB_HOST}/admin/chaos"

class BenchmarkOrchestrator:
    def __init__(self, time_scale: float = 10.0, target_rounds: int = 5):
        """
        :param time_scale: Fator de aceleração da linha do tempo.
                           1.0 = Tempo Real (15 min/rodada)
                           10.0 = Acelerado (~90s por rodada, ideal para validação local)
        """
        self.time_scale = time_scale
        self.target_rounds = target_rounds
        self.evidence_writer: ExperimentEvidenceWriter | None = None

    def _event(self, event: str, payload: dict):
        if self.evidence_writer is not None:
            self.evidence_writer.append(event, payload)

    async def _live_event(self, event: str, payload: dict):
        """Keep fsync/serialization off the load loop, with a durable ACK.

        Calls are sequential and awaited. Cancellation must not race a later
        append with a writer still active in a worker thread.
        """
        if self.evidence_writer is None:
            return
        task = asyncio.create_task(asyncio.to_thread(self._event, event, payload))
        try:
            await asyncio.shield(task)
        except asyncio.CancelledError as cancellation:
            while not task.done():
                try:
                    await asyncio.shield(task)
                except asyncio.CancelledError:
                    continue
                except Exception:
                    break
            try:
                task.result()
            except Exception as error:
                cancellation.add_note(f"Evidence failure: {type(error).__name__}")
            raise

    async def wait_for_service(self, client: httpx.AsyncClient, max_retries: int = 15):
        for _ in range(max_retries):
            try:
                res = await client.get(TELEMETRY_URL, timeout=1.5)
                if res.status_code == 200:
                    return True
            except Exception:
                pass
            await asyncio.sleep(1.0)
        raise RuntimeError(f"Serviço {LAB_HOST} indisponível.")

    @asynccontextmanager
    async def managed_round(self, client, round_num):
        """Own the load lifecycle and fail closed if a round cannot be isolated."""
        self._event("ROUND_STARTED", {"round": round_num})
        await self.wait_for_service(client)
        deadline = time.monotonic() + 10.0
        while True:
            initial = (await client.get(f"{LAB_HOST}/admin/experiment/evidence")).raise_for_status().json()
            if (initial["active"] == initial["pool_waiters"] == 0
                    and initial["pool_available"] == initial["pool_capacity"]):
                break
            if time.monotonic() >= deadline:
                raise RuntimeError("benchmark_pre_reset_not_drained")
            await asyncio.sleep(0.1)

        # Do not proceed or report a successful reset if the server refuses it.
        (await client.post(f"{CHAOS_URL}/reset")).raise_for_status()
        baseline = (await client.get(f"{LAB_HOST}/admin/experiment/evidence")).raise_for_status().json()
        if baseline["admitted"] or baseline["active"]:
            raise RuntimeError("benchmark_reset_not_isolated")
        config = (await client.get(f"{LAB_HOST}/admin/load/config")).raise_for_status().json()
        if not config["stochastic_mode"]:
            raise RuntimeError("benchmark_requires_stochastic_load")
        # Seed only arrivals/payloads; the benchmark retains its original stochastic service model.
        seed = 40200 + round_num
        # Passive statistical observer, not the transactional gateway. A bounded
        # 4s collection window leaves 2.5s for transport/scheduling after the
        # unchanged 1.5s gateway deadline. Late delivery remains visible.
        # 3 x 4s + 0.45s retry backoff < 15s drain; unknowns still fail closed.
        load = ManagedLoad(LAB_HOST, seed, config["target_tps"],
                           observer_timeout=4.0, absolute_attempt_timeout=True,
                           drain_timeout=15.0)
        self._event("COHORT_ISOLATED", {"round": round_num, "baseline": baseline,
                                        "target_tps": config["target_tps"], "seed": seed})
        producer = asyncio.create_task(load.run())
        primary = None
        try:
            await asyncio.wait_for(load.ready.wait(), timeout=5)
            print("[✓] Ambiente resetado para estado nominal (45ms).")
            print(f"[*] Gerador isolado: {config['target_tps']} TPS, seed={seed}.")
            await self._live_event("RUNNING", {"round": round_num})
            yield
        except BaseException as error:
            primary = error
            raise
        finally:
            load.stop.set()
            collection_errors = {}
            evidence_error = None
            cleanup_cancel = None
            # Even when the sink is unavailable, stop and drain the producer.
            try:
                await self._live_event("DRAINING", {"round": round_num})
            except asyncio.CancelledError as error:
                cleanup_cancel = error
                collection_errors["cleanup_cancelled"] = "CancelledError"
            except Exception as error:
                evidence_error = error
                collection_errors["evidence_storage"] = type(error).__name__
            try:
                await asyncio.wait_for(producer, timeout=17)
            except asyncio.CancelledError:
                if not producer.cancelled() or asyncio.current_task().cancelling() > (1 if isinstance(primary, asyncio.CancelledError) else 0):
                    raise
                collection_errors["producer_drain"] = "CancelledError"
            except Exception as exc:
                collection_errors["producer_drain"] = type(exc).__name__
            try:
                report = load.report()
            except Exception as error:
                report = None
                collection_errors["load_report"] = type(error).__name__
            final = None
            try:
                final = (await client.get(f"{LAB_HOST}/admin/experiment/evidence")).raise_for_status().json()
            except Exception as exc:
                collection_errors["server_snapshot"] = type(exc).__name__
            failures = list(collection_errors)
            if final is not None and report is not None:
                try:
                    failures.extend(round_reconciliation_failures(baseline, final, report))
                except Exception as error:
                    collection_errors["reconciliation"] = type(error).__name__
                    failures.append("reconciliation")
            evidence = {"round": round_num, "baseline": baseline, "final": final,
                        "load": report, "reconciliation_failures": failures,
                        "collection_errors": collection_errors}
            # Emit an independent fallback before touching the filesystem.
            print("BENCHMARK_ROUND_EVIDENCE " + json.dumps(evidence, ensure_ascii=False, sort_keys=True), flush=True)
            try:
                self._event("ROUND_EVIDENCE", evidence)
            except Exception as error:
                if evidence_error is None:
                    evidence_error = error
            if cleanup_cancel is not None:
                if evidence_error is not None:
                    cleanup_cancel.add_note(f"Evidence failure: {type(evidence_error).__name__}")
                raise cleanup_cancel
            if evidence_error is not None:
                print(f"EVIDENCE_STORAGE_UNAVAILABLE {type(evidence_error).__name__}", flush=True)
                if primary is not None:
                    primary.add_note(f"Evidence failure: {type(evidence_error).__name__}")
                else:
                    raise evidence_error
            if failures:
                message = "benchmark_round_evidence_not_reconciled: " + ",".join(failures)
                if primary is not None:
                    primary.add_note(message)
                else:
                    raise RuntimeError(message)
            if primary is None and evidence_error is None and not failures:
                self._event("RECONCILED", {"round": round_num})

    async def run_single_round(self, round_num: int) -> None:
        print(f"\n{'='*25} BATERIA {round_num}/{self.target_rounds} {'='*25}")
        replay = DecisionReplay()
        async with httpx.AsyncClient(timeout=3.0) as client, self.managed_round(client, round_num):
            await asyncio.sleep(3.0)
            t_drift_start = 120.0 / self.time_scale
            t_rupture_start = 360.0 / self.time_scale
            limit = t_rupture_start + 90.0 / max(0.5, self.time_scale / 10.0)
            t0 = time.monotonic_ns()
            drift_injected = rupture_injected = False
            index = 0
            while True:
                elapsed = (time.monotonic_ns() - t0) / 1e9
                if elapsed >= t_drift_start and not drift_injected:
                    (await client.post(f"{CHAOS_URL}/set_drift?antifraud_latency_ms=255.0&jitter_ms=20.0")).raise_for_status()
                    drift_injected = True
                    await self._live_event("CONTROL_APPLIED", {"round": round_num, "phase": "drift",
                        "elapsed_ns": time.monotonic_ns() - t0, "latency_ms": 255, "jitter_ms": 20})
                if elapsed >= t_rupture_start and not rupture_injected:
                    (await client.post(f"{CHAOS_URL}/set_drift?antifraud_latency_ms=420.0&jitter_ms=30.0")).raise_for_status()
                    rupture_injected = True
                    await self._live_event("CONTROL_APPLIED", {"round": round_num, "phase": "rupture",
                        "elapsed_ns": time.monotonic_ns() - t0, "latency_ms": 420, "jitter_ms": 30})
                index += 1
                try:
                    snap = (await client.get(TELEMETRY_URL)).raise_for_status().json()
                    if not isinstance(snap, dict):
                        raise ValueError("invalid_telemetry")
                except (httpx.HTTPError, ValueError) as error:
                    await self._live_event("OBSERVATION_FAILED", {"round": round_num, "index": index,
                        "elapsed_ns": time.monotonic_ns() - t0, "error_type": type(error).__name__})
                    if (time.monotonic_ns() - t0) / 1e9 <= limit:
                        await asyncio.sleep(0.5)
                        continue
                    reason = "time_limit"
                    break
                observation: Observation = {"round": round_num, "index": index,
                    "elapsed_ns": time.monotonic_ns() - t0, "snapshot": snap}
                # Persist inputs before evaluation, so a crash cannot erase an observed input.
                await self._live_event("OBSERVATION_CAPTURED", observation)
                decisions = replay.evaluate(observation)
                await self._live_event("DECISION_EVALUATED", decisions)
                if replay.traditional_alert_ns is not None:
                    reason = "traditional_alert"
                    await asyncio.sleep(2.0)
                    break
                if (time.monotonic_ns() - t0) / 1e9 > limit:
                    reason = "time_limit"
                    break
                await asyncio.sleep(max(0.2, 1.0 / (self.time_scale / 5.0)))
            await self._live_event("OBSERVATION_ENDED", {"round": round_num, "observation_count": index,
                "elapsed_ns": time.monotonic_ns() - t0, "reason": reason})

    async def execute_all(self):
        root = Path(os.environ.get("BENCHMARK_ARTIFACT_DIR", "artifacts/benchmark"))
        self.evidence_writer = ExperimentEvidenceWriter(root, self.target_rounds)
        try:
            self.evidence_writer.start({"time_scale": self.time_scale,
                                        "revision": os.getenv("BENCHMARK_REVISION", "unknown"),
                                        "scientific_contract": SCIENTIFIC_CONTRACT})
            await self._execute_benchmark()
        except BaseException as primary:
            print(f"EXPERIMENT_INCONCLUSIVE {type(primary).__name__}: {primary}", flush=True)
            try:
                self.evidence_writer.fail(primary)
            except Exception as error:
                primary.add_note(f"Unable to persist final failure: {type(error).__name__}")
            raise

    async def _execute_benchmark(self):
        print(f"================================================================")
        print(f"   ARKHÉ VALIDATION PROTOCOL: BENCHMARK CEGO vs SRE BASELINE    ")
        print(f"================================================================")
        print(f"Parâmetros: {self.target_rounds} baterias | Aceleração temporal: {self.time_scale}x")
        
        for r in range(1, self.target_rounds + 1):
            await self.run_single_round(r)
            await asyncio.sleep(2.0)

        # The only source of the scientific summary is the persisted journal.
        summary = self.evidence_writer.derive_summary()
        print("BENCHMARK_SCIENTIFIC_SUMMARY " + json.dumps(summary, sort_keys=True), flush=True)
        dossier = self.evidence_writer.seal(summary, generate_html_report)
        print(f"EVIDENCE_SEALED {dossier}", flush=True)

if __name__ == "__main__":
    scale = float(os.getenv("BENCHMARK_SCALE", sys.argv[1] if len(sys.argv) > 1 else 8.0))
    rounds = int(os.getenv("BENCHMARK_ROUNDS", sys.argv[2] if len(sys.argv) > 2 else 5))
    runner = BenchmarkOrchestrator(time_scale=scale, target_rounds=rounds)
    asyncio.run(runner.execute_all())
