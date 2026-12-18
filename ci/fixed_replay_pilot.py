"""Preregistered fixed-cohort safety pilot (new protocol). Lab only."""
from __future__ import annotations
import hashlib
import json
import os
import pathlib
import platform
import subprocess
import sys
import time
import urllib.request

BASE = "72a8089a1568c90768b7906eaf52bffc35dc8614"
CAND = "aa2ea934ca6c49dfaa898a8a4d2b526f1b70c91e"
SEEDS = (40101, 40102, 40103)
ROOT = pathlib.Path.cwd()
OUT = ROOT / "fixed-replay-evidence"
REVS = {"A": BASE, "B": CAND}
DIRS = {"A": ROOT / "baseline", "B": ROOT / "candidate"}
URL = "http://127.0.0.1:8080"
CHECKS = {"evidence_integrity", "zero_technical_errors", "latency_p95_sla_compliant",
          "sli_availability_above_threshold", "error_budget_preserved",
          "queue_wait_ratio_acceptable", "lyapunov_basin_preserved_or_mitigated"}
sys.path.insert(0, str(DIRS["B"] / "ci"))
from compare_resilience_reports import compare
from fixed_cohort import generate, MAX_SLIP_NS, MAX_BOUNDARY_NS


def write(path, obj):
    temp = path.with_suffix(".tmp")
    with temp.open("x", encoding="utf8") as f:
        json.dump(obj, f, indent=2, sort_keys=True, allow_nan=False)
        f.write("\n")
        f.flush()
        os.fsync(f.fileno())
    os.replace(temp, path)


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def command(args, cwd=ROOT):
    return subprocess.check_output(args, cwd=cwd, text=True).strip()


def stop(proc):
    if proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=5)


def one(label, seed, rep):
    path = OUT / f"{seed}-r{rep}-{label}"
    path.mkdir()
    meta = {"label": label, "seed": seed, "repetition": rep, "revision": REVS[label]}
    env = dict(os.environ, GITHUB_SHA=REVS[label], PYTHONUNBUFFERED="1", PYTHONHASHSEED="0",
               OTEL_CONSOLE_EXPORT="false")
    report = {}
    with (path / "server.log").open("x") as serverlog, (path / "gate.log").open("x") as gatelo:
        proc = None
        try:
            proc = subprocess.Popen([sys.executable, "-m", "uvicorn", "app:app", "--host", "127.0.0.1",
                                     "--port", "8080", "--workers", "1", "--no-access-log"],
                                    cwd=DIRS[label], env=env, stdout=serverlog, stderr=subprocess.STDOUT)
            for _ in range(60):
                if proc.poll() is not None:
                    raise RuntimeError("server exited before readiness")
                try:
                    with urllib.request.urlopen(URL + "/admin/experiment/evidence", timeout=1) as response:
                        initial = json.load(response)
                    if initial["active"] or initial["admitted"]:
                        raise RuntimeError("dirty fresh server")
                    break
                except (OSError, TimeoutError):
                    time.sleep(.25)
            else:
                raise RuntimeError("server readiness timeout")
            result = subprocess.run([sys.executable, str(ROOT / "ci/fixed_replay_gate.py"),
                                     "--manifest", str(OUT / f"manifest-{seed}.json"),
                                     "--output-json", str(path / "report.json")],
                                    cwd=DIRS["B"], env=env, stdout=gatelo, stderr=subprocess.STDOUT, timeout=90)
            meta["exit_code"] = result.returncode
            if (path / "report.json").exists():
                report = json.loads((path / "report.json").read_text())
            else:
                raise RuntimeError("missing gate report")
        except Exception as exc:
            meta["execution_error"] = f"{type(exc).__name__}: {exc}"
        finally:
            if proc is not None:
                stop(proc)
    ev = report.get("evidence", {})
    checks = report.get("checks", {})
    meta["valid"] = (not meta.get("execution_error") and ev.get("revision") == REVS[label]
                     and ev.get("seed") == seed and checks.get("evidence_integrity") is True
                     and set(checks) == CHECKS
                     and meta.get("exit_code") == (0 if report.get("passed") is True else 1))
    meta["passed"] = report.get("passed") is True
    meta["metrics"] = report.get("metrics", {})
    meta["exposure"] = ev.get("exposure", {})
    meta["manifest_sha256"] = ev.get("manifest_sha256")
    meta["attempt_audit_ok"] = ev.get("attempt_audit_ok")
    meta["offered"] = ev.get("load", {}).get("counts", {}).get("offered")
    meta["nominal_offered"] = ev.get("offers_before_drift")
    meta["rate"] = ev.get("load", {}).get("observed_offers_per_second")
    write(path / "status.json", meta)
    print("PAIRED_TRIAL " + json.dumps(meta, sort_keys=True), flush=True)
    return meta, report


def main():
    OUT.mkdir()
    for label, path in DIRS.items():
        if command(["git", "rev-parse", "HEAD"], path) != REVS[label]:
            raise RuntimeError("checkout mismatch")
    if sha(DIRS["A"] / "requirements.txt") != sha(DIRS["B"] / "requirements.txt"):
        raise RuntimeError("dependency requirements differ")
    order = [{"seed": seed, "repetition": rep, "order": "AB" if (i+rep)%2 else "BA"}
             for i, seed in enumerate(SEEDS) for rep in (1, 2)]
    # Alternates order; each seed is measured once AB and once BA.
    manifests = {}
    for seed in SEEDS:
        doc = generate(seed).document()
        write(OUT / f"manifest-{seed}.json", doc)
        manifests[str(seed)] = doc["sha256"]
    manifest = {"baseline": BASE, "candidate": CAND, "harness": CAND, "order": order,
                "python": sys.version, "platform": platform.platform(),
                "cpu_count": os.cpu_count(), "dependencies": command([sys.executable, "-m", "pip", "freeze"]),
                "runner": os.environ.get("ImageVersion"), "cpu_info": command(["lscpu"]),
                "harness_files": {k: sha(DIRS["B"] / "ci" / k) for k in
                                  ("resilience_gate.py", "resilience_load.py", "compare_resilience_reports.py")},
                "scope": "FIX07 vs FIX08 within-PR fixed-cohort safety regression, not main comparison; strict original comparator plus observed manifest and phase timing; no replacements",
                "manifests": manifests, "replay_code": {k: sha(ROOT/"ci"/k) for k in ("fixed_cohort.py","fixed_replay_gate.py","fixed_replay_pilot.py")},
                "timing_bounds_ns": {"dispatch": MAX_SLIP_NS, "boundary": MAX_BOUNDARY_NS, "horizon": MAX_SLIP_NS},
                "phases": {"nominal_seconds": 2, "drift_seconds": 5},
                "thresholds": {"frames": 100, "target_tps": 120, "errors": 0},
                "workflow_revision": os.environ.get("GITHUB_SHA")}
    write(OUT / "preregistration.json", manifest)
    print("PREREGISTRATION_SHA256 " + sha(OUT / "preregistration.json"), flush=True)
    pairs = []
    for spec in order:
        observations = {}
        for label in spec["order"]:
            observations[label] = one(label, spec["seed"], spec["repetition"])
        a, ar = observations["A"]
        b, br = observations["B"]
        expected = manifests[str(spec["seed"])]
        matched = all(x["valid"] and x["manifest_sha256"] == expected
                      and x["exposure"].get("observed_sha256") == expected
                      and not x["exposure"].get("failures") for x in (a,b))
        result = compare(ar, br) if matched else {
            "comparison": "INCONCLUSIVE", "reasons": ["invalid_or_missing_evidence_or_exposure"]}
        pairs.append({**spec, "A": a, "B": b, "comparison": result})
        print("PAIRED_COMPARISON " + json.dumps(pairs[-1], sort_keys=True), flush=True)
    all_valid = all(p["A"]["valid"] and p["B"]["valid"] for p in pairs)
    all_comparable = all(p["comparison"]["comparison"] == "COMPARABLE" for p in pairs)
    candidate_fail = any(p["B"]["valid"] and not p["B"]["passed"] for p in pairs)
    verdict = "BLOCK" if candidate_fail else ("PASS_PILOT" if all_valid and all_comparable else "INCONCLUSIVE")
    summary = {"verdict": verdict, "pairs": pairs, "all_valid": all_valid, "all_comparable": all_comparable,
               "candidate_gate_passes": sum(p["B"]["valid"] and p["B"]["passed"] for p in pairs),
               "comparable_pairs": sum(p["comparison"]["comparison"] == "COMPARABLE" for p in pairs),
               "preregistration_sha256": sha(OUT / "preregistration.json"),
               "merge_authorized": False}
    write(OUT / "summary.json", summary)
    files = {str(p.relative_to(OUT)): sha(p) for p in sorted(OUT.rglob("*")) if p.is_file()}
    write(OUT / "checksums.json", files)
    print("PAIRED_FINAL " + json.dumps({k:v for k,v in summary.items() if k != "pairs"}, sort_keys=True), flush=True)
    return 0 if verdict == "PASS_PILOT" else 1


if __name__ == "__main__":
    raise SystemExit(main())
