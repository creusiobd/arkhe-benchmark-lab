"""Replay both fixed profiles, independently derive the ground truth."""
import argparse
from collections import Counter
from datetime import datetime,timedelta,timezone
from pathlib import Path
from histogram_contract import HistogramContract, canonical, sha, SHARDS
from fixtures import COARSE,FINE,wire
from adapter import event
from run_contract import metrics
from simulator import Simulator,SCENARIOS
from arkhe_trajectory import JourneyEngine

SEED=106
START=datetime(2026,12,16,tzinfo=timezone.utc)
CHANNEL="channel-1"

def truth(samples,p):
    return sorted(samples)[(p*len(samples)+99)//100-1] if samples else None

def contained(q,v):
    if v is None:return q is None
    return q is not None and q["lower_ms"]<=v and (q["upper_ms"] is None or v<=q["upper_ms"])

def run(out):
    out.mkdir(parents=True,exist_ok=True)
    c=HistogramContract();cfg=c.core.cfg;policy=c.core.policy
    results=[];records=[];passed=True
    for scenario in SCENARIOS:
        sim=Simulator(scenario,SEED);data=sim.run()
        clock=[START]
        direct=JourneyEngine(cfg,clock=lambda:clock[0])
        engines={name:JourneyEngine(cfg,clock=lambda:clock[0]) for name in ("fine","coarse")}
        counters={name:Counter() for name in engines}
        for w in data["windows"]:
            end_ms=int(w["t_s"]*1000);start_ms=end_ms-10_000
            t=START+timedelta(milliseconds=end_ms);s=START+timedelta(milliseconds=start_ms);clock[0]=t
            partition=[[tr.completed-tr.arrived for tx,tr in sim.transactions.items()
                        if tx%2==i and start_ms<=tr.completed<end_ms] for i in range(2)]
            samples=partition[0]+partition[1];p95=truth(samples,95);p99=truth(samples,99)
            original=metrics(w)
            assert len(samples)==w["terminal"] and original.get("p95_latency_ms")==p95
            direct.ingest(event(cfg,CHANNEL,t,original,t))
            ref=direct.assess_temporal(cfg.tenant_id,CHANNEL,policy).to_dict()
            gauge=dict(original);gauge.pop("p95_latency_ms",None)
            for name,bounds in (("fine",FINE),("coarse",COARSE)):
                shards=[(shard,wire(lat,bounds,CHANNEL,s,t,unit)) for shard,lat,unit in zip(SHARDS,partition,("ms","s"))]
                a,e=c.admit(gauge,channel=CHANNEL,start=s,end=t,receipt=t,shards=shards)
                count=counters[name];count["windows"]+=1;count[a["quality"]]+=1
                ok=e is not None and contained(a.get("p95"),p95) and contained(a.get("p99"),p99)
                parity=None;verdict=None
                if e is not None:
                    projected=e.metrics.get("p95_latency_ms")
                    exact=a["p95"] is not None and a["p95"]["exact_ms"] is not None
                    if exact: count["exact_p95"]+=1
                    elif p95 is not None: count["ambiguous_p95"]+=1
                    else: count["empty"]+=1
                    ok=ok and (projected==p95 if exact else "p95_latency_ms" not in e.metrics)
                    engines[name].ingest(e)
                    assessment=engines[name].assess_temporal(cfg.tenant_id,CHANNEL,policy).to_dict()
                    parity=assessment==ref
                    verdict=assessment["operational_verdict"]["status"]
                    count["assessment_differences"]+=not parity
                    count["verdict_differences"]+=verdict!=ref["operational_verdict"]["status"]
                    if name=="fine":ok=ok and parity and projected==p95
                count["gate_failures"]+=not ok
                passed=passed and ok
                records.append(dict(scenario=scenario,seed=SEED,t_s=w["t_s"],profile=name,
                    partition_samples_ms=partition,gauge=gauge,reference_p95=p95,reference_p99=p99,
                    admission=a,parity=parity,verdict=verdict,reference_verdict=ref["operational_verdict"]["status"],gate=ok))
        results.extend(dict(scenario=scenario,profile=name,**dict(count)) for name,count in counters.items())
    summary=dict(seed=SEED,windows_per_profile=112,records=len(records),passed=passed and len(records)==224,scenarios=results)
    (out/"records.jsonl").write_bytes(b"".join(canonical(r)+b"\n" for r in records))
    (out/"summary.json").write_bytes(canonical(summary)+b"\n")
    print(canonical(summary).decode())
    if not summary["passed"]:raise SystemExit(1)

if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--output",type=Path,required=True);run(p.parse_args().output)
