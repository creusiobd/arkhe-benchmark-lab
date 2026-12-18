"""Prospective fixed-cohort safety pilot; preserves original Resilience Gate separately."""
import argparse
import asyncio
from collections import Counter
import hashlib
import json
import os
from pathlib import Path
import sys
from time import monotonic_ns

import httpx
import websockets
from fixed_cohort import (AttemptObserver, NOMINAL_NS, DRIFT_NS, TPS, exposure, sleep_until,
                          validate_document)
# Frozen original gate and load from candidate checkout, identical for A and B.
sys.path.insert(0, str(Path.cwd() / "ci"))
from resilience_load import ManagedLoad
from resilience_gate import reconcile

HTTP = "http://127.0.0.1:8080"
WS = "ws://127.0.0.1:8080/ws/telemetry"


def persist(path, value):
    with path.open("x", encoding="utf-8") as f:
        json.dump(value, f, sort_keys=True, indent=2, allow_nan=False)
        f.write("\n")
        f.flush()
        os.fsync(f.fileno())


async def execute(manifest, output):
    load = ManagedLoad(HTTP, manifest.seed, TPS)
    phases, frames, records, failures = {}, [], [], {}
    nominal_start = drift_start = drift_requested = end_ns = None
    collector = None
    evidence = {"seed": manifest.seed, "revision": os.environ.get("GITHUB_SHA"),
                "target_tps": TPS, "stochastic": True, "python": sys.version.split()[0],
                "protocol": {"version": "fixed-cohort-1", "nominal_seconds": 2, "drift_seconds": 5,
                             "frames": 100, "max_rho": .5, "max_wq_ws": .25,
                             "max_p95_ms": 1500.0, "zero_errors": True},
                "manifest_sha256": manifest.document()["sha256"]}
    async with httpx.AsyncClient(timeout=10, trust_env=False) as control, \
        httpx.AsyncClient(timeout=load.observer_timeout, trust_env=False,
                         limits=httpx.Limits(max_keepalive_connections=400, max_connections=1000)) as client:
        observed = AttemptObserver(client, records)
        async def snap():
            return (await control.get(HTTP+"/admin/experiment/evidence")).raise_for_status().json()
        async def segment(phase, start):
            shift = 0 if phase == "nominal" else NOMINAL_NS
            for o in manifest.offers:
                if o.phase != phase:
                    continue
                await sleep_until(start + o.offset_ns - shift)
                load.counts["offered"] += 1
                task = asyncio.create_task(load.charge(observed, o.index, o.payload()))
                load.tasks.add(task)
                task.add_done_callback(load.tasks.discard)
                load.peak_pending = max(load.peak_pending, len(load.tasks))
        async def collect():
            async with websockets.connect(WS, open_timeout=5) as ws:
                for _ in range(100):
                    frame = json.loads(await asyncio.wait_for(ws.recv(), 5))
                    if "telemetry" not in frame:
                        raise RuntimeError("invalid_frame")
                    frames.append({"received_ns": monotonic_ns(), "frame": frame})
            phases["last_frame"] = await snap()
        try:
            initial = await snap()
            if initial["active"] or initial["pool_waiters"] or initial["pool_available"] != initial["pool_capacity"]:
                raise RuntimeError("dirty_server")
            (await control.post(HTTP+"/admin/chaos/reset", params={"seed": manifest.seed})).raise_for_status()
            phases["reset"] = await snap()
            config = (await control.get(HTTP+"/admin/load/config")).raise_for_status().json()
            if config["target_tps"] != TPS or not config["stochastic_mode"]:
                raise RuntimeError("unexpected_load_profile")
            if not (await control.get(HTTP+"/telemetry/live")).raise_for_status().json()["mitigation"]["enabled"]:
                (await control.post(HTTP+"/admin/mitigation/toggle")).raise_for_status()
            (await control.post(HTTP+"/admin/chaos/scenario/nominal")).raise_for_status()
            nominal_start = load.started_ns = monotonic_ns()
            await segment("nominal", nominal_start)
            await sleep_until(nominal_start + NOMINAL_NS)
            phases["before_drift"] = await snap()
            if (await control.get(HTTP+"/telemetry/live")).raise_for_status().json()["mitigation"]["active"]:
                raise RuntimeError("premature_mitigation")
            if phases["before_drift"]["admitted"] < 50:
                raise RuntimeError("insufficient_nominal_load")
            evidence["offers_before_drift"] = load.counts["offered"]
            drift_requested = monotonic_ns()
            (await control.post(HTTP+"/admin/chaos/scenario/drift")).raise_for_status()
            drift_start = monotonic_ns()
            collector = asyncio.create_task(collect())
            await segment("drift", drift_start)
            await sleep_until(drift_start + DRIFT_NS)
            end_ns = load.stopped_ns = monotonic_ns()
            await asyncio.wait_for(collector, 15)
        except Exception as exc:
            failures["execution_error"] = f"{type(exc).__name__}: {exc}"
        finally:
            if collector is not None and not collector.done():
                collector.cancel()
                await asyncio.gather(collector, return_exceptions=True)
            if load.tasks:
                _, pending = await asyncio.wait(tuple(load.tasks), timeout=load.drain_timeout)
                load.counts["undrained"] += len(pending)
                for t in pending:
                    t.cancel()
                await asyncio.gather(*pending, return_exceptions=True)
            load.drained = not load.counts["undrained"]
            try:
                phases["drained"] = await snap()
            except Exception as exc:
                failures["snapshot_error"] = type(exc).__name__
    exposure_result = exposure(manifest, records, nominal_start or 0, drift_start, drift_requested, end_ns)
    load_report = load.report()
    load_report["schedule_sha256"] = exposure_result["observed_sha256"]
    # independent HTTP audit: exact count and matching error identities.
    observed_counts = Counter(f"http_{r['status']}" for r in records if "status" in r)
    server = phases.get("drained", {})
    client_errors = sorted(hashlib.sha256(r["attempt_id"].encode()).hexdigest()
                           for r in records if r.get("status", 0) >= 400)
    server_errors = sorted(r["attempt_digest"] for r in server.get("errors", []))
    audit_ok = (len(records) == load.counts["attempts"] and observed_counts ==
                Counter({k:v for k,v in load.counts.items() if k.startswith("http_")})
                and client_errors == server_errors and load.transport_errors_dropped == 0)
    last_attempts = {}
    for row in records:
        tx = row["transaction_id"]
        prior = last_attempts.get(tx)
        if prior is None or row["attempt_id"] > prior["attempt_id"]:
            last_attempts[tx] = row
    final_statuses = Counter(str(r["status"]) if "status" in r else "unknown" for r in last_attempts.values())
    evidence.update(failures, phases=phases, load=load_report, exposure=exposure_result,
                    attempt_audit_ok=audit_ok, client_final_status_by_unique_transaction=dict(final_statuses),
                    timeline={"nominal_start_ns": nominal_start, "drift_requested_ns": drift_requested,
                              "drift_ack_ns": drift_start, "emission_end_ns": end_ns})
    persist(output / "attempts.json", records)
    persist(output / "frames.json", frames)
    if len(frames) != 100 or not server:
        return {"passed": False, "checks": {"evidence_integrity": False}, "evidence": evidence}
    fs = [f["frame"] for f in frames]
    rhos = [f["telemetry"]["resources"]["antifraud_pool_utilization_ratio"] for f in fs]
    wqs = [f["telemetry"]["queueing"]["wq_ws_ratio"] for f in fs]
    p95s = [f["telemetry"]["latency_ms"]["p95"] for f in fs]
    error_frames = [f["sre_governance"]["technical_errors_count"] for f in fs]
    errors, n = server["outcomes"]["technical_error"], server["admitted"]
    sli = max(0.0, round((1.0-errors/max(1,n))*100, 3))
    budget = round(max(0.,100.-min(100.,errors/max(1.,n*.001)*100)),1)
    avg_wq = sum(wqs)/len(wqs)
    active = fs[-1]["mitigation"]["active"]
    integrity = (reconcile(evidence, error_frames[-1]) and audit_ok and not exposure_result["failures"]
                 and exposure_result["observed_sha256"] == evidence["manifest_sha256"])
    checks = {"evidence_integrity": integrity, "zero_technical_errors": errors == 0,
              "latency_p95_sla_compliant": p95s[-1] <= 1500,
              "sli_availability_above_threshold": sli >= 99.90, "error_budget_preserved": budget >= 95.,
              "queue_wait_ratio_acceptable": avg_wq <= .25,
              "lyapunov_basin_preserved_or_mitigated": rhos[-1] <= .5 or active}
    metrics = {"total_frames": len(fs), "final_rho": rhos[-1], "max_rho_observed": max(rhos),
               "avg_wq_ws_ratio": avg_wq, "final_p95_ms": p95s[-1], "max_p95_ms": max(p95s),
               "technical_errors": errors, "sli_availability_pct": sli,
               "error_budget_remaining_pct": budget, "mitigation_active": active}
    return {"passed": all(checks.values()), "checks": checks, "metrics": metrics, "evidence": evidence}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--output-json", type=Path, required=True)
    args = parser.parse_args()
    manifest = validate_document(json.loads(args.manifest.read_text()))
    result = asyncio.run(execute(manifest, args.output_json.parent))
    persist(args.output_json, result)
    print("FIXED_REPLAY_RESULT " + json.dumps({"passed":result["passed"], "checks":result["checks"],
          "exposure":result["evidence"]["exposure"], "metrics":result.get("metrics")}), flush=True)
    return 0 if result["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
