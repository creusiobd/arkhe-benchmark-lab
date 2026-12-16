"""Fresh simulations; byte-level audit, direct core parity, no threshold tuning."""
import argparse
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path
import json
from arkhe_trajectory import JourneyEngine
from adapter import canonical, payload, event
from contract import CanonicalContract, SOURCE, sha
from simulator import Simulator, SCENARIOS

def metrics(w):
    m = dict(bucket_duration_s=10,bucket_complete=1,arrival_count=w["arrivals"],occupancy_coverage=1)
    for k in ("p95_latency_ms","timeout_rate","retry_rate","queue_lag","technical_decline_rate","worker_occupancy","internal_work_per_arrival"):
        if w[k] is not None: m[k]=w[k]
    for k,v in {"terminal_count":"terminal","resolved_attempt_count":"resolved_attempts","timeout_count":"timeouts","technical_failure_count":"technical_failure","attempt_count":"attempts","retry_count":"retries"}.items():
        m[k]=w[v]
    return m

def run(out):
    out.mkdir(parents=True, exist_ok=True)
    c=CanonicalContract()
    start=datetime(2026,12,16,tzinfo=timezone.utc)
    rows=[]; scenarios=[]
    for sc in SCENARIOS:
        clock=[start]
        direct=JourneyEngine(c.cfg,clock=lambda:clock[0])
        gated=JourneyEngine(c.cfg,clock=lambda:clock[0])
        quality=Counter(); verdict=Counter(); differences=0
        for w in Simulator(sc,105).run()["windows"]:
            t=start+timedelta(seconds=w["t_s"]);clock[0]=t
            m=metrics(w); raw=canonical(payload("channel-1",t,m))
            a=c.admit(raw,source=SOURCE,receipt=t); quality[a.quality]+=1
            row=dict(scenario=sc,seed=105,t_s=w["t_s"],admission=a.to_dict(),metrics=m,
                     reconstructed_wire_sha256=sha(raw))
            if a.event is not None:
                direct.ingest(event(c.cfg,"channel-1",t,m,t));gated.ingest(a.event)
                x=direct.assess_temporal(c.cfg.tenant_id,"channel-1",c.policy).to_dict()
                y=gated.assess_temporal(c.cfg.tenant_id,"channel-1",c.policy).to_dict()
                differences+=x!=y
                verdict[y["operational_verdict"]["status"]]+=1
                row.update(parity=x==y,assessment_sha256=sha(canonical(y)),verdict=y["operational_verdict"]["status"])
            rows.append(row)
        scenarios.append(dict(scenario=sc,quality=dict(quality),verdicts=dict(verdict),differences=differences))
    summary=dict(seed=105,windows=len(rows),scenarios=scenarios,passed=len(rows)==112 and all(not s["differences"] and not s["quality"].get("REJECTED") for s in scenarios))
    (out/"records.jsonl").write_bytes(b"".join(canonical(x)+b"\n" for x in rows))
    (out/"summary.json").write_bytes(canonical(summary)+b"\n")
    print(json.dumps(summary,indent=2))
    if not summary["passed"]: raise SystemExit(1)

if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--output",type=Path,required=True);run(p.parse_args().output)
