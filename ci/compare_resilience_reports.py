"""Compare only reconciled, equivalently exposed synthetic cohorts."""
import argparse
import json


def compare(baseline, candidate):
    a, b = baseline.get("evidence", {}), candidate.get("evidence", {})
    reasons = []
    if not all(r.get("checks", {}).get("evidence_integrity") is True for r in (baseline, candidate)):
        reasons.append("unreconciled_evidence")
    for key in ("protocol", "seed", "target_tps", "stochastic", "python", "offers_before_drift"):
        if a.get(key) is None or a.get(key) != b.get(key):
            reasons.append(key)
    la, lb = a.get("load", {}), b.get("load", {})
    for key in ("schedule_sha256",):
        if not la.get(key) or la.get(key) != lb.get(key):
            reasons.append(key)
    if la.get("counts", {}).get("offered") != lb.get("counts", {}).get("offered"):
        reasons.append("offered")
    x, y = la.get("emission_seconds"), lb.get("emission_seconds")
    if not x or not y or abs(x-y)/max(x,y) > .05:
        reasons.append("emission_duration")
    am, bm = baseline.get("metrics", {}), candidate.get("metrics", {})
    deltas = {k: bm[k]-v for k,v in am.items() if k in bm and type(v) in (int,float)
              and type(bm[k]) in (int,float)}
    return {"comparison": "INCONCLUSIVE" if reasons else "COMPARABLE",
            "reasons": reasons, "baseline_passed": baseline.get("passed"),
            "candidate_passed": candidate.get("passed"), "metric_deltas_descriptive": deltas}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("baseline")
    parser.add_argument("candidate")
    args = parser.parse_args()
    with open(args.baseline, encoding="utf-8") as a, open(args.candidate, encoding="utf-8") as b:
        result = compare(json.load(a), json.load(b))
    print(json.dumps(result, indent=2))
    raise SystemExit(0 if result["comparison"] == "COMPARABLE" else 1)


if __name__ == "__main__":
    main()
