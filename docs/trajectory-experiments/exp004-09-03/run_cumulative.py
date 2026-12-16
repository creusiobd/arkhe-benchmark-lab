"""Paired controlled and interrupted replay with independently derived per-window truth."""
import argparse
from collections import Counter
from datetime import datetime,timedelta,timezone
from pathlib import Path
from cumulative_contract import WindowProjection,COUNTER_SOURCE,COUNTER_KEYS,SHARDS,GAUGE_KEYS,canonical,sha
from fixtures_cumulative import counters,histogram
from adapter import event
from run_contract import metrics
from simulator import Simulator,SCENARIOS
from arkhe_trajectory import JourneyEngine

SEED=107
START=datetime(2026,12,16,tzinfo=timezone.utc)
CHANNEL="channel-1"
WINDOW=timedelta(seconds=10)

def run(out):
    out.mkdir(parents=True,exist_ok=True)
    rows=[];summaries=[]
    for scenario in SCENARIOS:
        sim=Simulator(scenario,SEED);data=sim.run()
        clock=[START]
        projections={p:WindowProjection() for p in ("clean","interrupted")}
        cfg=projections["clean"].histogram.core.cfg;policy=projections["clean"].histogram.core.policy
        direct=JourneyEngine(cfg,clock=lambda:clock[0])
        engines={p:JourneyEngine(cfg,clock=lambda:clock[0]) for p in projections}
        states={p:dict(epoch=START-WINDOW,counts={k:0 for k in COUNTER_KEYS},samples=[[],[]]) for p in projections}
        stats={p:Counter() for p in projections}
        def points(state,t):
            ep=state["epoch"]
            return {COUNTER_SOURCE:(ep,counters(state["counts"],CHANNEL,ep,t)),
                    **{s:(ep,histogram(state["samples"][i],CHANNEL,ep,t,u)) for i,(s,u) in enumerate(zip(SHARDS,("ms","s")))}}
        # Explicit prior observed zero at START, never used as a window.
        for name,proj in projections.items():
            for source,(ep,raw) in points(states[name],START).items():
                assert proj.normalizer.accept(raw,source=source,channel=CHANNEL,epoch=ep,end=START,receipt=START).status=="BASELINE"
        for w in data["windows"]:
            sec=int(w["t_s"]);t=START+timedelta(seconds=sec);clock[0]=t
            samples=[[tr.completed-tr.arrived for tx,tr in sim.transactions.items() if tx%2==i and (sec-10)*1000<=tr.completed<sec*1000] for i in range(2)]
            truth=metrics(w)
            assert sum(map(len,samples))==truth["terminal_count"]
            gauge={k:v for k,v in truth.items() if k in GAUGE_KEYS}
            direct.ingest(event(cfg,CHANNEL,t,truth,t))
            ref=direct.assess_temporal(cfg.tenant_id,CHANNEL,policy).to_dict()
            for name,proj in projections.items():
                state=states[name];st=stats[name];st["windows"]+=1
                if name=="interrupted" and sec==90:
                    state.update(epoch=t-WINDOW,counts={k:0 for k in COUNTER_KEYS},samples=[[],[]])
                for k in COUNTER_KEYS:state["counts"][k]+=truth[k]
                for i in range(2):state["samples"][i].extend(samples[i])
                p=points(state,t)
                if name=="interrupted" and sec==50:p={}
                if name=="interrupted" and sec==120:
                    # New epoch overlaps last observation; only shard-a is invalid.
                    ep=t-2*WINDOW;p["shard-a"]=(ep,histogram(state["samples"][0],CHANNEL,ep,t))
                outcome,e=proj.ingest(gauge,channel=CHANNEL,end=t,receipt=t,points=p)
                stream=outcome["streams"]
                expected={"channel-counters":"DELTA","shard-a":"DELTA","shard-b":"DELTA"}
                if name=="interrupted":
                    if sec==50:expected=dict.fromkeys(expected,"MISSING")
                    if sec in (60,90):expected=dict.fromkeys(expected,"BASELINE")
                    if sec==120:expected["shard-a"]="REJECTED"
                    if sec==130:expected["shard-a"]="BASELINE"
                ok=e is not None and all(stream[k]["status"]==v for k,v in expected.items())
                for k,v in expected.items():
                    st[v]+=1
                    if v=="DELTA":
                        if k==COUNTER_SOURCE:
                            expected_hash=sha(canonical([tuple(truth[x] for x in COUNTER_KEYS),(),None]))
                        else:
                            from bisect import bisect_left
                            from fixtures import FINE
                            ss=samples[SHARDS.index(k)];counts=[0]*(len(FINE)+1)
                            for x in ss:counts[bisect_left(FINE,x)]+=1
                            expected_hash=sha(canonical([counts,FINE,sum(ss)]))
                        ok=ok and stream[k]["delta_sha256"]==expected_hash
                if e is not None:
                    em=e.metrics
                    for k in COUNTER_KEYS:
                        ok=ok and (em.get(k)==truth[k] if expected[COUNTER_SOURCE]=="DELTA" else k not in em)
                    if all(v=="DELTA" for v in expected.values()):
                        ok=ok and em.get("p95_latency_ms")==truth.get("p95_latency_ms")
                    else:
                        ok=ok and "p95_latency_ms" not in em
                        st["continuity_partial_windows"]+=1
                    engines[name].ingest(e)
                    assessment=engines[name].assess_temporal(cfg.tenant_id,CHANNEL,policy).to_dict()
                    parity=assessment==ref
                    a=assessment["operational_verdict"]["status"];b=ref["operational_verdict"]["status"]
                    st["assessment_differences"]+=not parity;st["verdict_differences"]+=a!=b
                    if name=="clean":ok=ok and parity
                else:parity=False;a=None;b=ref["operational_verdict"]["status"]
                st["gate_failures"]+=not ok
                rows.append(dict(scenario=scenario,profile=name,seed=SEED,t_s=sec,truth=truth,
                                 window_samples=samples,expected=expected,outcome=outcome,parity=parity,verdict=a,reference_verdict=b,gate=ok))
        summaries.extend(dict(scenario=scenario,profile=p,**dict(st)) for p,st in stats.items())
    result=dict(seed=SEED,windows_per_profile=112,records=len(rows),scenarios=summaries,
                passed=len(rows)==224 and all(r["gate"] for r in rows))
    (out/"records.jsonl").write_bytes(b"".join(canonical(r)+b"\n" for r in rows))
    (out/"summary.json").write_bytes(canonical(result)+b"\n")
    print(canonical(result).decode())
    if not result["passed"]:raise SystemExit(1)

if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--output",type=Path,required=True);run(p.parse_args().output)
