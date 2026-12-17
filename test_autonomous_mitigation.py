"""
test_autonomous_mitigation.py
Validação automatizada do fechamento de ciclo (Closed-Loop Autonomous Mitigation).
Comprova que o ARKHÉ atua no minuto 0 de Drift e impede a degradação do SLA.
"""
import sys
import time
import os
import json
import subprocess
from contextlib import contextmanager
from pathlib import Path
import httpx

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

BASE_URL = "http://localhost:8080"

@contextmanager
def managed_load(config):
    """CI-only isolated generator: same stochastic load, starts after reset."""
    if os.environ.get("ARKHE_E2E_MANAGED_LOAD") != "1":
        yield
        return
    env = dict(os.environ, TARGET_URL=BASE_URL+"/v1/charge",
               CONFIG_URL=BASE_URL+"/admin/load/config",
               TARGET_TPS=str(config["target_tps"]))
    process = subprocess.Popen([sys.executable, str(Path(__file__).with_name("load_gen.py"))], env=env)
    try:
        yield
        assert process.poll() is None, "Gerador de carga encerrou prematuramente"
    finally:
        if process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()


def record_observation(label, res):
    obs=res["telemetry"]
    sre=res["sre_governance"]
    failures=[{k:j.get(k) for k in ("tx_id","attempt_id","status","total_ms","stages")}
              for j in res.get("recent_journeys", []) if j.get("sla_impact") in
              ("BURNED_ERROR_BUDGET","BREACH_CRITICAL")]
    print("E2E_EVIDENCE "+json.dumps(dict(label=label, traffic=obs["traffic"],
          outcomes=obs["outcomes"], resources=obs["resources"], runtime=obs["runtime"],
          mitigation=res["mitigation"], governance=sre,
          sentinel={k:res.get("sentinel", {}).get(k) for k in ("triggered","trigger_reason","vector")},
          recent_event_logs=res.get("event_logs", [])[:10],
          recent_failure_sample=failures), ensure_ascii=True, sort_keys=True), flush=True)


def validate_final(final_res, baseline):
    mit=final_res["mitigation"];sre=final_res["sre_governance"]
    traffic=final_res["telemetry"]["traffic"];start=baseline["telemetry"]["traffic"]
    outcomes=final_res["telemetry"]["outcomes"]
    assert traffic["unique_transactions_total"]-start["unique_transactions_total"] >= 50, "Carga insuficiente durante drift"
    assert outcomes["technical_timeouts"]+outcomes["pool_exhaustion_errors"]==sre["technical_errors_count"], "Contagem de erros inconsistente"
    assert mit["active"] is True, "O agente de mitigação deveria estar ativo!"
    assert mit["pool_capacity"] == 60, "O pool deveria ter sofrido autoscaling para 60 slots!"
    assert sre["technical_errors_count"] <= 2, f"Erros ({sre['technical_errors_count']}) excederam limite aceitável de 2!"
    assert sre["current_sli_availability_pct"] >= 99.0, f"SLI ({sre['current_sli_availability_pct']}) caiu abaixo de 99.0%!"
    assert sre["traditional_alert_triggered"] is False, "O alarme tradicional SRE não deveria ter disparado!"


def test_closed_loop():
    print("=" * 70)
    print("🧪 TESTE DE VALIDAÇÃO: CLOSED-LOOP AUTONOMOUS SELF-HEALING (ARKHÉ)")
    print("=" * 70)

    with httpx.Client(base_url=BASE_URL, timeout=10.0) as client:
        # 1. Reset para fábrica
        print("\n1. Resetando ambiente para estado nominal de fábrica...")
        r = client.post("/admin/chaos/reset")
        assert r.status_code == 200

        # 2. Ativar Mitigação Autônoma
        print("2. Ativando o Agente Atuador Closed-Loop (/admin/mitigation/toggle)...")
        # Verifica estado atual
        live = client.get("/telemetry/live").json()
        if not live.get("mitigation", {}).get("enabled"):
            r = client.post("/admin/mitigation/toggle")
            state = r.json()
        else:
            state = {"mitigation_enabled": True}
        print(f"   Status da Mitigação: Enabled={state['mitigation_enabled']}")
        assert state['mitigation_enabled'] is True

        # 2.5 Estabilizar regime nominal por 2 segundos para calibrar baseline de trajetória
        print("2.5. Calibrando baseline nominal de operação sob tráfego contínuo...", flush=True)
        client.post("/admin/chaos/scenario/nominal").raise_for_status()
        config=client.get("/admin/load/config").raise_for_status().json()
        assert config["stochastic_mode"] is True, "O ensaio exige carga estocástica"
        if os.environ.get("ARKHE_E2E_MANAGED_LOAD") == "1":
            assert client.get("/telemetry/live").raise_for_status().json()["telemetry"]["traffic"]["attempts_total"] == 0, "Tráfego prévio ao gerador isolado"
        with managed_load(config):
            time.sleep(2.0)
            baseline=client.get("/telemetry/live").raise_for_status().json()
            record_observation("nominal_baseline",baseline)
            assert baseline["telemetry"]["traffic"]["unique_transactions_total"] >= 50, "Carga nominal insuficiente"
            assert not baseline["mitigation"]["active"], "Mitigação ativa antes do drift"
            assert baseline["mitigation"]["pool_capacity"] == 30, "Pool alterado antes do drift"
            assert not baseline["mitigation"]["fast_path_active"], "Bypass ativo antes do drift"
            assert not baseline["mitigation"]["actions"], "Atuação registrada antes do drift"

            # 3. Injetar Drift Silencioso no Antifraude
            print("\n3. Injetando Caos: 2. Drift Silencioso (255ms, Demanda > Pool 30)...", flush=True)
            r = client.post("/admin/chaos/scenario/drift")
            assert r.status_code == 200

            # 4. Observar atuação autônoma sob tráfego simultâneo
            print("4. Aguardando atuação do Mitigador sob tráfego simultâneo...", flush=True)
            deadline = time.monotonic() + 12.0
            step = 0
            while time.monotonic() < deadline:
                time.sleep(0.5)
                step += 1
                res = client.get("/telemetry/live").raise_for_status().json()
                record_observation("drift_poll",res)
                mit = res["mitigation"]
                sre = res["sre_governance"]
                sent = res["sentinel"]
                print(f"   [T+{step*0.5:04.1f}s] Sentinel Score: {sent['score']} | Mitigação Ativa: {mit['active']} | "
                      f"Pool: {mit['pool_capacity']} slots | Erros: {sre['technical_errors_count']} | "
                      f"SLI: {sre['current_sli_availability_pct']}% | Budget: {sre['error_budget_remaining_pct']}%", flush=True)
                if mit["active"]:
                    print("   ⚡ Mitigação engatada com sucesso!", flush=True)
                    break

            # Coleta 2 segundos adicionais pós-mitigação para estabilização
            time.sleep(2.0)

            # 5. Verificações Finais de Auditoria
            final_res = client.get("/telemetry/live").raise_for_status().json()
            record_observation("final",final_res)
            final_mit = final_res["mitigation"]
            final_sre = final_res["sre_governance"]

            print("\n" + "=" * 70, flush=True)
            print("📊 RELATÓRIO DE AUDITORIA DO AGENTE ATUADOR:", flush=True)
            print(f"   • Sentinel Detectou e Disparou Mitigação: {final_mit['active']}", flush=True)
            print(f"   • Pool Autoscaling (Predictive HPA): {final_mit['pool_capacity']} slots", flush=True)
            print(f"   • Erros Técnicos Gerados (503/504): {final_sre['technical_errors_count']}", flush=True)
            print(f"   • Error Budget Preservado: {final_sre['error_budget_remaining_pct']}%", flush=True)
            print(f"   • SLI de Disponibilidade: {final_sre['current_sli_availability_pct']}%", flush=True)
            print(f"   • Alarme SRE Tradicional Acordou?: {final_sre['traditional_alert_triggered']}", flush=True)
            print("=" * 70, flush=True)

            validate_final(final_res,baseline)
            for action_name in ("PREDICTIVE_HPA", "FAST_PATH_BYPASS"):
                action = next(a for a in final_mit["actions"] if a["action"] == action_name)
                evidence = action["evidence"]
                confirmation = evidence["confirmation"]
                assert evidence["trigger_reason"], "Atuação sem razão diagnóstica"
                assert confirmation["confirmed"], "Atuação sem confirmação temporal"
                assert confirmation["observed_persistence_ms"] >= 200, "Persistência insuficiente"
            print("\n✅ SUCESSO: Fechamento de ciclo comprovado matematicamente e operacionalmente!", flush=True)

if __name__ == "__main__":
    try:
        test_closed_loop()
    except Exception as e:
        import traceback
        traceback.print_exc()
        print(f"❌ Falha no teste: {e}", flush=True)
        sys.exit(1)

