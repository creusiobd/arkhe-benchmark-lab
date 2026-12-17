import asyncio
import json
import os
import sys
import time
from pathlib import Path
from typing import List
from contextlib import asynccontextmanager
from ci.resilience_load import ManagedLoad
from experiment_evidence import ExperimentEvidenceWriter, round_reconciliation_failures

if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    except Exception:
        pass

import httpx
import numpy as np
from scipy import stats

from arkhe_detector import ArkheTrajectoryEngine
from traditional_monitor import TraditionalSREMonitor
from coi_engine import COIEngine, COIParameters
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
        self.coi_engine = COIEngine()
        self.evidence_writer: ExperimentEvidenceWriter | None = None

    def _event(self, event: str, payload: dict):
        if self.evidence_writer is not None:
            self.evidence_writer.append(event, payload)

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
            self._event("RUNNING", {"round": round_num})
            yield
        except BaseException as error:
            primary = error
            raise
        finally:
            load.stop.set()
            collection_errors = {}
            evidence_error = None
            # Even when the sink is unavailable, stop and drain the producer.
            try:
                self._event("DRAINING", {"round": round_num})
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

    async def run_single_round(self, round_num: int) -> dict:
        print(f"\n{'='*25} BATERIA {round_num}/{self.target_rounds} {'='*25}")
        
        arkhe_engine = ArkheTrajectoryEngine()
        traditional_monitor = TraditionalSREMonitor(sustained_checks_required=2)
        
        async with httpx.AsyncClient(timeout=3.0) as client, self.managed_round(client, round_num):
            print("[*] Estabilizando tráfego nominal de baseline (3s)...")
            await asyncio.sleep(3.0)

            # Escala de tempo:
            # Nominal -> Drift aos 120s/scale -> Ruptura aos 360s/scale
            t_drift_start = 120.0 / self.time_scale
            t_rupture_start = 360.0 / self.time_scale
            
            t0 = time.time()
            drift_injected = False
            rupture_injected = False
            
            t_arkhe_alert = None
            arkhe_details = None
            t_traditional_alert = None
            traditional_details = None
            
            snapshots_collected = []

            print(f"[*] Monitoramento cego iniciado (Escala {self.time_scale}x). Aguardando convergência de tráfego...")

            while True:
                now = time.time()
                elapsed = now - t0
                
                # Injeção de anomalia de acordo com a cronologia
                if elapsed >= t_drift_start and not drift_injected:
                    (await client.post(f"{CHAOS_URL}/set_drift?antifraud_latency_ms=255.0&jitter_ms=20.0")).raise_for_status()
                    drift_injected = True
                    print(f"\n[⚡ CAOS] Injeção de Drift aos {elapsed:.1f}s: Latência base subiu para 255ms (Pool esperado ~68%)")

                if elapsed >= t_rupture_start and not rupture_injected:
                    (await client.post(f"{CHAOS_URL}/set_drift?antifraud_latency_ms=420.0&jitter_ms=30.0")).raise_for_status()
                    rupture_injected = True
                    print(f"\n[🔥 CAOS] Injeção de Ruptura aos {elapsed:.1f}s: Latência base subiu para 420ms (Demanda > Capacidade 30 slots)")

                try:
                    res = await client.get(TELEMETRY_URL)
                    snap = res.json()
                    snapshots_collected.append(snap)
                except Exception as e:
                    print(f"[!] Erro de leitura de telemetria: {e}")
                    await asyncio.sleep(0.5)
                    continue

                # 1. Avaliação pelo Motor ARKHÉ
                arkhe_engine.add_snapshot(snap)
                if t_arkhe_alert is None:
                    arkhe_res = arkhe_engine.evaluate()
                    if arkhe_res.triggered:
                        t_arkhe_alert = elapsed
                        arkhe_details = arkhe_res
                        print(f"\n>>> [ARKHÉ ALERTA ANTECIPADO] Detectado aos {elapsed:.1f}s!")
                        print(f"    Motivo: {arkhe_res.trigger_reason}")
                        print(f"    Vetor S_ARKHE: {arkhe_res.vector}")
                        print(f"    Confiança: {arkhe_res.confidence_score*100:.0f}%")

                # 2. Avaliação pelo Monitor Tradicional (Baseline SRE)
                if t_traditional_alert is None:
                    trad_res = traditional_monitor.evaluate(snap)
                    if trad_res.triggered:
                        t_traditional_alert = elapsed
                        traditional_details = trad_res
                        print(f"\n>>> [ALERTA TRADICIONAL DISPARADO] SRE Baseline aos {elapsed:.1f}s!")
                        print(f"    Regra violada: {trad_res.trigger_rule}")
                        print(f"    P95: {trad_res.p95_ms:.1f}ms | Erros: {trad_res.error_rate*100:.1f}%")

                # Condição de encerramento da rodada
                if t_traditional_alert is not None:
                    # Coleta mais alguns segundos para fechamento
                    await asyncio.sleep(2.0)
                    break

                # Timeout de segurança se o sistema não colapsar após a ruptura
                if elapsed > (t_rupture_start + (90.0 / max(0.5, self.time_scale / 10.0))):
                    print("[!] Limite de segurança de tempo atingido para a rodada.")
                    break

                await asyncio.sleep(max(0.2, 1.0 / (self.time_scale / 5.0)))

            # Cálculos comparativos
            t_ark = t_arkhe_alert if t_arkhe_alert is not None else elapsed
            t_tra = t_traditional_alert if t_traditional_alert is not None else elapsed
            real_delta_t = t_tra - t_ark
            
            # Normalização para a escala real em produção (minutos equivalentes)
            equiv_delta_t_sec = real_delta_t * self.time_scale
            equiv_delta_t_min = equiv_delta_t_sec / 60.0

            # Transações perdidas por falha técnica acumuladas
            last_snap = snapshots_collected[-1]
            lost_txs = last_snap["outcomes"]["technical_timeouts"] + last_snap["outcomes"]["pool_exhaustion_errors"]
            coi_report = self.coi_engine.calculate(
                delta_t_seconds=equiv_delta_t_sec,
                lost_unique_txs=max(10, lost_txs)
            )

            str_arkhe = f"{t_arkhe_alert:.1f}s" if t_arkhe_alert is not None else "Não detectado"
            str_trad = f"{t_traditional_alert:.1f}s" if t_traditional_alert is not None else f"Não disparou (fim aos {elapsed:.1f}s)"

            print(f"\n[★] RESULTADOS DA BATERIA {round_num}:")
            print(f"    Tempo disparo ARKHÉ:       {str_arkhe}")
            print(f"    Tempo disparo Tradicional: {str_trad}")
            print(f"    Antecedência Real no Teste (Δt): {real_delta_t:.1f}s")
            print(f"    Antecedência Equivalente Prod:   {equiv_delta_t_min:.2f} minutos")
            print(f"    Prejuízo Evitável (COI Líquido): R$ {coi_report.direct_margin_loss_brl:,.2f}")
            print(f"    GMV Total Protegido:             R$ {coi_report.total_gmv_loss_brl:,.2f}")

            return {
                "round": round_num,
                "t_arkhe": t_arkhe_alert,
                "t_traditional": t_traditional_alert,
                "delta_t_test_sec": real_delta_t,
                "delta_t_prod_minutes": equiv_delta_t_min,
                "coi": coi_report,
                "arkhe_reason": arkhe_details.trigger_reason if arkhe_details else None,
                "traditional_rule": traditional_details.trigger_rule if traditional_details else None
            }

    async def execute_all(self):
        root = Path(os.environ.get("BENCHMARK_ARTIFACT_DIR", "artifacts/benchmark"))
        self.evidence_writer = ExperimentEvidenceWriter(root, self.target_rounds)
        try:
            self.evidence_writer.start({"time_scale": self.time_scale,
                                        "revision": os.getenv("BENCHMARK_REVISION", "unknown")})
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
        
        results = []
        for r in range(1, self.target_rounds + 1):
            res = await self.run_single_round(r)
            results.append(res)
            await asyncio.sleep(2.0)

        # Análise Estatística
        deltas = [r["delta_t_prod_minutes"] for r in results]
        mean_delta = np.mean(deltas)
        median_delta = np.median(deltas)
        std_delta = np.std(deltas)
        
        # Teste de Hipótese Unilateral: H0: Delta_t < 5.0 minutos vs H1: Delta_t >= 5.0 minutos
        # t-test one-sample
        t_stat, p_val_two_sided = stats.ttest_1samp(deltas, popmean=5.0)
        p_val = (p_val_two_sided / 2.0) if t_stat > 0 else 1.0 - (p_val_two_sided / 2.0)

        print(f"\n================================================================")
        print(f"                  RELATÓRIO ESTATÍSTICO FINAL                  ")
        print(f"================================================================")
        print(f"Amostras:                 {len(deltas)} rodadas")
        print(f"Média de Antecedência:    {mean_delta:.2f} minutos")
        print(f"Mediana de Antecedência:  {median_delta:.2f} minutos")
        print(f"Desvio Padrão:            {std_delta:.2f} minutos")
        print(f"Faixa Observada:          [{min(deltas):.2f}m - {max(deltas):.2f}m]")
        print(f"Teste de Hipótese (Δt ≥ 5m): t = {t_stat:.3f}, p-value = {p_val:.4e}")
        
        if p_val < 0.05:
            print(f"[✓ SUCESSO] A hipótese de antecedência do ARKHÉ foi COMPROVADA estatisticamente (p < 0.05)!")
        else:
            print(f"[!] A hipótese necessita de mais amostras ou ajuste de limiares.")

        # Salva resultado em JSON para relatórios
        summary_payload = {
            "rounds_count": len(deltas),
            "mean_delta_t_minutes": round(float(mean_delta), 2),
            "median_delta_t_minutes": round(float(median_delta), 2),
            "std_delta_t_minutes": round(float(std_delta), 2),
            "min_delta_t_minutes": round(float(min(deltas)), 2),
            "max_delta_t_minutes": round(float(max(deltas)), 2),
            "p_value": float(p_val),
            "hypothesis_confirmed": bool(p_val < 0.05),
            "rounds": [
                {
                    "round": r["round"],
                    "delta_t_minutes": round(r["delta_t_prod_minutes"], 2),
                    "direct_margin_loss_brl": r["coi"].direct_margin_loss_brl,
                    "total_gmv_loss_brl": r["coi"].total_gmv_loss_brl
                }
                for r in results
            ]
        }

        dossier = self.evidence_writer.seal(summary_payload, generate_html_report)
        print(f"EVIDENCE_SEALED {dossier}", flush=True)

if __name__ == "__main__":
    scale = float(os.getenv("BENCHMARK_SCALE", sys.argv[1] if len(sys.argv) > 1 else 8.0))
    rounds = int(os.getenv("BENCHMARK_ROUNDS", sys.argv[2] if len(sys.argv) > 2 else 5))
    runner = BenchmarkOrchestrator(time_scale=scale, target_rounds=rounds)
    asyncio.run(runner.execute_all())
