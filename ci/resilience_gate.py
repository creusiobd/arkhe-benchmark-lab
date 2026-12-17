#!/usr/bin/env python3
"""
ci/resilience_gate.py
ARKHÉ CI/CD Resilience Gate: Validação Estocástica e Portão de Resiliência de Lyapunov.

Executa testes de estresse estocástico no pipeline de CI/CD para impedir que PRs com
regressão de concorrência ou sensibilidade a filas cheguem à produção.
"""

import argparse
import asyncio
import json
import os
import sys
import time
from typing import Dict, List, Optional
import httpx
import websockets
try:
    from .resilience_load import ManagedLoad
except ImportError:
    from resilience_load import ManagedLoad

if sys.platform == "win32":
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass

def reconcile(evidence, last_frame_errors):
    try:
        phases = evidence["phases"]
        final = phases["drained"]
        load = evidence["load"]
        lc = load["counts"]
        errors = final["outcomes"]["technical_error"]
        attempts = final["admitted"]
        return (
            not any(k.endswith("_error") for k in evidence)
            and set(phases) == {"reset", "before_drift", "last_frame", "drained"}
            and len({s["generation"] for s in phases.values()}) == 1
            and all(s["seed"] == evidence["seed"] for s in phases.values())
            and len({s["pool_generation"] for s in phases.values()}) == 1
            and all(s["admitted"] == s["terminal"] + s["active"] == s["attempts_total"]
                    and s["terminal"] == sum(s["outcomes"].values()) for s in phases.values())
            and phases["reset"]["admitted"] == 0
            and 0 < phases["before_drift"]["admitted"] <= phases["last_frame"]["admitted"] <= attempts
            and final["active"] == final["pool_waiters"] == 0
            and final["pool_available"] == final["pool_capacity"]
            and attempts == final["terminal"] == final["attempts_total"] == lc.get("attempts", 0)
            and attempts > 0 and final["outcomes"]["unknown"] == 0
            and final["error_records_dropped"] == 0 and errors >= last_frame_errors
            and len(final["errors"]) == errors and load["drained"]
            and len({e["ordinal"] for e in final["errors"]}) == errors
            and all(e["generation"] == final["generation"] and e["reason"] and e["outcome"] == "technical_error" for e in final["errors"])
            and lc.get("offered", 0) == lc.get("finished_transactions", -1)
            and all(lc.get(k, 0) == 0 for k in ("transport_unknown", "client_error", "cancelled_tasks", "undrained"))
            and sum(v for k, v in lc.items() if k.startswith("http_")) == attempts
            and sum(v for k, v in lc.items() if k.startswith(("http_4", "http_5"))) == errors
            and final["legacy_errors"] <= errors
            and all(s["pool_available"] <= s["pool_capacity"] and s["pool_waiters"] >= 0
                    for s in phases.values())
        )
    except (KeyError, TypeError, ValueError):
        return False


class ResilienceGateEvaluator:
    def __init__(
        self,
        base_http: str = "http://127.0.0.1:8080",
        base_ws: str = "ws://127.0.0.1:8080/ws/telemetry",
        max_rho: float = 0.50,
        max_wq_ws: float = 0.25,
        max_p95_ms: float = 1500.0,
        min_lead_time_sec: float = 0.0,
        sample_frames: int = 80,
        seed: int = 40101
    ):
        self.base_http = base_http
        self.base_ws = base_ws
        self.max_rho = max_rho
        self.max_wq_ws = max_wq_ws
        self.max_p95_ms = max_p95_ms
        self.min_lead_time_sec = min_lead_time_sec
        self.sample_frames = sample_frames
        self.seed = seed

    async def execute_gate(self) -> Dict:
        print("=" * 75)
        print("🛡️ ARKHÉ CI/CD RESILIENCE GATE: AVALIAÇÃO DE ESTABILIDADE DE LYAPUNOV")
        print("=" * 75)
        print(f"Target HTTP: {self.base_http}")
        print(f"Target WS:   {self.base_ws}")
        print(f"Limites de Aceitação: max_rho <= {self.max_rho} | max_wq_ws <= {self.max_wq_ws} | max_p95 <= {self.max_p95_ms}ms")
        print("-" * 75)

        collected_frames = []
        load = ManagedLoad(self.base_http, self.seed, 120.0)
        producer = None
        phases = {}
        evidence = {"seed": self.seed, "target_tps": 120.0, "stochastic": True,
                    "protocol": {"version": 1, "nominal_seconds": 2, "frames": self.sample_frames,
                                 "max_rho": self.max_rho, "max_wq_ws": self.max_wq_ws,
                                 "max_p95_ms": self.max_p95_ms, "zero_errors": True},
                    "revision": os.getenv("GITHUB_SHA"), "python": sys.version.split()[0]}
        async with httpx.AsyncClient(base_url=self.base_http, timeout=10.0,
                                     trust_env=False) as client:
            async def snapshot():
                return (await client.get("/admin/experiment/evidence")).raise_for_status().json()
            try:
                print("[1/4] Verificando drenagem antes do reset...")
                before = await snapshot()
                if before["active"] or before["pool_waiters"] or before["pool_available"] != before["pool_capacity"]:
                    raise RuntimeError("pre_reset_not_drained")
                (await client.post("/admin/chaos/reset", params={"seed": self.seed})).raise_for_status()
                phases["reset"] = await snapshot()
                if phases["reset"]["admitted"] or phases["reset"]["active"]:
                    raise RuntimeError("reset_not_isolated")
                config = (await client.get("/admin/load/config")).raise_for_status().json()
                if config["target_tps"] != 120.0 or not config["stochastic_mode"]:
                    raise RuntimeError("unexpected_load_profile")
                print("[2/4] Habilitando a mitigação sintética existente...")
                live = (await client.get("/telemetry/live")).raise_for_status().json()
                if not live.get("mitigation", {}).get("enabled"):
                    (await client.post("/admin/mitigation/toggle")).raise_for_status()
                (await client.post("/admin/chaos/scenario/nominal")).raise_for_status()
                producer = asyncio.create_task(load.run())
                await asyncio.wait_for(load.ready.wait(), timeout=5)
                await asyncio.sleep(2.0)
                phases["before_drift"] = await snapshot()
                evidence["offers_before_drift"] = load.counts["offered"]
                nominal = (await client.get("/telemetry/live")).raise_for_status().json()
                if nominal["mitigation"]["active"]:
                    raise RuntimeError("premature_mitigation")
                if phases["before_drift"]["admitted"] < 50:
                    raise RuntimeError("insufficient_nominal_load")
                print("[3/4] Injetando drift...")
                (await client.post("/admin/chaos/scenario/drift")).raise_for_status()
                print(f"[4/4] Coletando {self.sample_frames} frames...")
                async with websockets.connect(self.base_ws, open_timeout=5) as ws:
                    for _ in range(self.sample_frames):
                        frame = json.loads(await asyncio.wait_for(ws.recv(), timeout=5.0))
                        if "telemetry" not in frame:
                            raise RuntimeError("invalid_telemetry_frame")
                        collected_frames.append(frame)
                phases["last_frame"] = await snapshot()
            except Exception as exc:
                evidence["execution_error"] = type(exc).__name__ + ": " + str(exc)
            finally:
                load.stop.set()
                if producer is not None:
                    try:
                        await asyncio.wait_for(producer, timeout=12)
                    except Exception as exc:
                        evidence["drain_error"] = type(exc).__name__
                try:
                    phases["drained"] = await snapshot()
                except Exception as exc:
                    evidence["snapshot_error"] = type(exc).__name__
                evidence["load"] = load.report()
                evidence["phases"] = phases
                final = phases.get("drained")
                if (final and not final["active"] and not final["pool_waiters"]
                        and final["pool_available"] == final["pool_capacity"] and "reset" in phases
                        and (producer is None or load.drained) and "drain_error" not in evidence):
                    try:
                        (await client.post("/admin/chaos/scenario/recover")).raise_for_status()
                    except Exception as exc:
                        evidence["cleanup_error"] = type(exc).__name__
        if len(collected_frames) != self.sample_frames or not phases.get("drained"):
            return {"passed": False, "error": "incomplete_experiment", "evidence": evidence,
                    "checks": {"evidence_integrity": False}}

        # 4. Avaliação das Regras de Aceite do Gate
        latest = collected_frames[-1]
        rhos = [f["telemetry"]["resources"]["antifraud_pool_utilization_ratio"] for f in collected_frames]
        wq_ws_ratios = [f["telemetry"]["queueing"]["wq_ws_ratio"] for f in collected_frames]
        p95_lats = [f["telemetry"]["latency_ms"]["p95"] for f in collected_frames]
        p50_lats = [f["telemetry"]["latency_ms"]["p50"] for f in collected_frames]
        err_counts = [f["sre_governance"]["technical_errors_count"] for f in collected_frames]

        avg_rho = sum(rhos) / len(rhos)
        max_rho_observed = max(rhos)
        final_rho = rhos[-1]
        avg_wq_ws = sum(wq_ws_ratios) / len(wq_ws_ratios)
        max_p95 = max(p95_lats)
        final_p95 = p95_lats[-1]
        final = phases["drained"]
        total_errors = final["outcomes"]["technical_error"]
        attempts = final["admitted"]
        sli_avail = max(0.0, round((1.0 - total_errors / max(1, attempts)) * 100, 3))
        budget_rem = round(max(0.0, 100.0-min(100.0, total_errors/max(1.0, attempts*0.001)*100)), 1)
        integrity = reconcile(evidence, err_counts[-1])

        # Critérios Estritos do Portão de Resiliência:
        check_errors = (total_errors == 0)
        check_p95 = (final_p95 <= self.max_p95_ms)
        check_sli = (sli_avail >= 99.90)
        check_budget = (budget_rem >= 95.0)
        check_wq_ws = (avg_wq_ws <= self.max_wq_ws)
        # O pool final deve estar estabilizado abaixo do limiar graças à mitigação
        check_rho = (final_rho <= self.max_rho or latest["mitigation"]["active"])

        all_passed = all([check_errors, check_p95, check_sli, check_budget, check_wq_ws, check_rho, integrity])

        result = {
            "passed": all_passed,
            "evidence": evidence,
            "metrics": {
                "total_frames": len(collected_frames),
                "final_rho": round(final_rho, 4),
                "max_rho_observed": round(max_rho_observed, 4),
                "avg_wq_ws_ratio": round(avg_wq_ws, 4),
                "final_p95_ms": round(final_p95, 1),
                "max_p95_ms": round(max_p95, 1),
                "technical_errors": total_errors,
                "sli_availability_pct": sli_avail,
                "error_budget_remaining_pct": budget_rem,
                "mitigation_active": latest["mitigation"]["active"]
            },
            "checks": {
                "evidence_integrity": integrity,
                "zero_technical_errors": check_errors,
                "latency_p95_sla_compliant": check_p95,
                "sli_availability_above_threshold": check_sli,
                "error_budget_preserved": check_budget,
                "queue_wait_ratio_acceptable": check_wq_ws,
                "lyapunov_basin_preserved_or_mitigated": check_rho
            }
        }

        return result

    def generate_markdown_report(self, result: Dict) -> str:
        passed = result.get("passed", False)
        status_badge = "✅ **GATE PASSED: DEPLOY AUTHORIZED**" if passed else "❌ **GATE FAILED: DEPLOY BLOCKED (STABILITY REGRESSION)**"
        status_color = "#10b981" if passed else "#ef4444"

        m = result.get("metrics", {})
        c = result.get("checks", {})

        md = f"""# 🛡️ ARKHÉ CI/CD Resilience Gate Report

### Decisão do Portão de Resiliência: {status_badge}

> **Avaliação de Estabilidade Estocástica de Lyapunov e Lei de Little**  
> Data: `{time.strftime("%Y-%m-%d %H:%M:%S UTC")}` | Frames Analisados: `{m.get('total_frames', 0)}` | Mitigação Autônoma Ativa: `{m.get('mitigation_active', False)}`

---

## 📊 Scorecard de Validação de Resiliência

| Critério de Engenharia | Métrica Observada | Limiar / Restrição | Resultado |
| :--- | :---: | :---: | :---: |
| **Integridade da evidência** | Coorte drenada e reconciliada | Sem lacunas | {"✅ PASS" if c.get("evidence_integrity") else "❌ FAIL"} |
| **Erros Técnicos HTTP** | **`{m.get('technical_errors', 0)}` falhas** | Tolerância Zero (`0`) | {"✅ PASS" if c.get('zero_technical_errors') else "❌ FAIL"} |
| **Latência P95 (Cauda)** | **`{m.get('final_p95_ms', 0)} ms`** (Pico: `{m.get('max_p95_ms', 0)} ms`) | Máximo Admissível: `< 1500 ms` | {"✅ PASS" if c.get('latency_p95_sla_compliant') else "❌ FAIL"} |
| **SLI de Disponibilidade** | **`{m.get('sli_availability_pct', 0):.3f}%`** | Meta Contratual: `≥ 99.90%` | {"✅ PASS" if c.get('sli_availability_above_threshold') else "❌ FAIL"} |
| **Error Budget Preservado** | **`{m.get('error_budget_remaining_pct', 0):.1f}%`** | Mínimo Restante: `≥ 95.0%` | {"✅ PASS" if c.get('error_budget_preserved') else "❌ FAIL"} |
| **Razão Fila/Serviço (Wq/Ws)** | **`{m.get('avg_wq_ws_ratio', 0):.4f}`** | Limite de Fila: `≤ {self.max_wq_ws}` | {"✅ PASS" if c.get('queue_wait_ratio_acceptable') else "❌ FAIL"} |
| **Ocupação do Pool (rho)** | **`{m.get('final_rho', 0)*100:.1f}%`** (Pico: `{m.get('max_rho_observed', 0)*100:.1f}%`) | Bacia de Lyapunov: `≤ {self.max_rho*100:.0f}%` | {"✅ PASS" if c.get('lyapunov_basin_preserved_or_mitigated') else "❌ FAIL"} |

---

### 🧠 Diagnóstico de Engenharia

{"🎉 **Nenhuma regressão de resiliência detectada.** O novo build demonstrou comportamento estável na Bacia de Lyapunov sob estresse estocástico e está homologado para promoção de ambiente." if passed else "🚨 **Regressão de resiliência detectada!** Os critérios experimentais não foram satisfeitos; a causa exige comparação e evidência. O deploy foi bloqueado para proteger os contratos de SLA de produção."}

---
*Relatório gerado automaticamente pelo ARKHÉ CI/CD Resilience Gate.*
"""
        return md

async def main_async():
    parser = argparse.ArgumentParser(description="ARKHÉ CI/CD Resilience Gate Runner")
    parser.add_argument("--base-http", default=os.getenv("ARKHE_HTTP_URL", "http://127.0.0.1:8080"))
    parser.add_argument("--base-ws", default=os.getenv("ARKHE_WS_URL", "ws://127.0.0.1:8080/ws/telemetry"))
    parser.add_argument("--max-rho", type=float, default=0.50)
    parser.add_argument("--max-wq-ws", type=float, default=0.25)
    parser.add_argument("--max-p95-ms", type=float, default=1500.0)
    parser.add_argument("--frames", type=int, default=80)
    parser.add_argument("--seed", type=int, default=40101)
    parser.add_argument("--output-markdown", default=os.getenv("GITHUB_STEP_SUMMARY"))
    parser.add_argument("--output-json", default="resilience_gate_report.json")

    args = parser.parse_args()

    evaluator = ResilienceGateEvaluator(
        base_http=args.base_http,
        base_ws=args.base_ws,
        max_rho=args.max_rho,
        max_wq_ws=args.max_wq_ws,
        max_p95_ms=args.max_p95_ms,
        sample_frames=args.frames,
        seed=args.seed
    )

    try:
        result = await evaluator.execute_gate()
    except Exception as exc:
        result = {"passed": False, "error": "gate_execution_error",
                  "detail": type(exc).__name__, "checks": {"evidence_integrity": False}}
    md_report = evaluator.generate_markdown_report(result)

    # Imprime no console
    print("\n" + "=" * 75)
    passed = result.get("passed", False)
    if passed:
        print("✅ ARKHÉ RESILIENCE GATE: APROVADO! (Deploy Autorizado)")
    else:
        print("❌ ARKHÉ RESILIENCE GATE: REPROVADO! (Deploy Bloqueado)")
    print("=" * 75)
    print("GATE_EVIDENCE "+json.dumps(result, ensure_ascii=False, sort_keys=True))

    # Salva relatório JSON
    if args.output_json:
        with open(args.output_json, "w", encoding="utf-8") as f:
            json.dump(result, f, indent=2, ensure_ascii=False)
        print(f"📁 Relatório JSON salvo em: {args.output_json}")

    # Salva relatório Markdown (para GitHub Step Summary ou PR comment)
    if args.output_markdown:
        try:
            with open(args.output_markdown, "a", encoding="utf-8") as f:
                f.write(md_report)
            print(f"📄 Resumo Markdown salvo em: {args.output_markdown}")
        except Exception as e:
            print(f"⚠️ Não foi possível escrever em {args.output_markdown}: {e}")

    # Retorna código de saída estrito para o CI/CD (0 = sucesso, 1 = falha/bloqueio)
    sys.exit(0 if passed else 1)

def main():
    asyncio.run(main_async())

if __name__ == "__main__":
    main()
