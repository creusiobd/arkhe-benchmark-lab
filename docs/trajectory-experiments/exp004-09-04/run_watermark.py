"""Deterministic ordered reference vs durable, unordered timely/failed source deliveries."""
import argparse
from collections import Counter
from pathlib import Path
import tempfile
from durable_watermark import DurableWatermark,CHANNEL,COUNTER_SOURCE,SHARDS,canonical,sha,at
from fixtures_cumulative import counters,histogram
from cumulative_contract import COUNTER_KEYS,GAUGE_KEYS
from simulator import Simulator,SCENARIOS
from run_contract import metrics
from adapter import event
from arkhe_trajectory import JourneyEngine

SEED=108
PROFILES=("control","interrupted")

def points(state,end):
    ep=state["epoch"]
    return {COUNTER_SOURCE:(ep,counters(state["counts"],CHANNEL,at(ep),at(end))),
            **{s:(ep,histogram(state["samples"][i],CHANNEL,at(ep),at(end),u)) for i,(s,u) in enumerate(zip(SHARDS,("ms","s")))}}

def replay(scenario,profile,db):
    sim=Simulator(scenario,SEED);data=sim.run()
    j=DurableWatermark(db)
    cfg=j.proj.histogram.core.cfg;policy=j.proj.histogram.core.policy
    clock=[at(0)];direct=JourneyEngine(cfg,clock=lambda:clock[0])
    state=dict(epoch=-10,counts={k:0 for k in COUNTER_KEYS},samples=[[],[]])
    j.bootstrap(points(state,0))
    st=Counter();rows=[];frames=[]
    for w in data["windows"]:
        end=int(w["t_s"]);clock[0]=at(end+5)
        samples=[[tr.completed-tr.arrived for tx,tr in sim.transactions.items() if tx%2==i and (end-10)*1000<=tr.completed<end*1000] for i in range(2)]
        truth=metrics(w);assert sum(map(len,samples))==truth["terminal_count"]
        gauge={k:v for k,v in truth.items() if k in GAUGE_KEYS}
        direct.ingest(event(cfg,CHANNEL,at(end),truth,at(end+5)))
        ref=direct.assess_temporal(cfg.tenant_id,CHANNEL,policy).to_dict();ref_hash=sha(canonical(ref))
        if profile=="interrupted" and end==90:
            state.update(epoch=end-10,counts={k:0 for k in COUNTER_KEYS},samples=[[],[]])
        for k in COUNTER_KEYS:state["counts"][k]+=truth[k]
        for i in range(2):state["samples"][i].extend(samples[i])
        p=points(state,end)
        # Rotating source order, all on time. Some same-byte repeated receipts.
        packets=[("gauge",None,canonical(gauge))]+[(s,ep,raw) for s,(ep,raw) in p.items()]
        rotate=end//10%4;packets=packets[rotate:]+packets[:rotate]
        if profile=="interrupted" and end==50:packets=[x for x in packets if x[0]=="gauge"]
        deliveries=[]
        for i,(s,ep,raw) in enumerate(packets):
            receipt=end+i
            r=j.submit(s,end,receipt,raw,epoch=ep);deliveries.append(dict(source=s,receipt=receipt,**r))
            assert r["status"]=="BUFFERED"
            if i==0:
                r=j.submit(s,end,receipt,raw,epoch=ep);assert r["status"]=="DUPLICATE";st["duplicates"]+=1
        if profile=="interrupted" and end==120:
            # Different but syntactically valid bytes for one occupied slot.
            ep,raw=p["shard-a"]
            import json
            changed=json.loads(raw);changed["unit"]="us"
            r=j.submit("shard-a",end,end+4,canonical(changed),epoch=ep)
            assert r["status"]=="CONFLICT";st["conflicts"]+=1
        if end==80:
            # Reopen with an unsealed, fully received window; no synthetic replay of external actions.
            tail=j.tail;j.close();j=DurableWatermark(db);assert j.tail==tail;st["mid_restarts"]+=1
        sealed=j.advance(end+5)
        assert sealed["watermark"]==end and len(sealed["frames"])==1
        f=sealed["frames"][0];frames.append(f)
        if profile=="interrupted" and end==50:
            for s,(ep,raw) in p.items():
                late=j.submit(s,end,end+6,raw,epoch=ep);assert late["status"]=="LATE";st["late"]+=1
        assert j.advance(j.now)["frames"]==[]
        parity=f["assessment_sha256"]==ref_hash
        reference_verdict=ref["operational_verdict"]["status"]
        continuity_missing=profile=="interrupted" and end in (50,60,90,120,130)
        em=f["metrics"] or {}
        ok=(f["event_id"] is not None and (f["current_continuity"]=="LOST")==continuity_missing
            and (em.get("p95_latency_ms")==truth.get("p95_latency_ms") if not continuity_missing else "p95_latency_ms" not in em))
        for k in COUNTER_KEYS:
            if profile=="interrupted" and end in (50,60,90):ok=ok and k not in em
            else:ok=ok and em.get(k)==truth[k]
        if profile=="control":ok=ok and parity and f["visibility"]=="CONTINUOUS"
        if reference_verdict=="CRITICAL" and f["verdict"]!="CRITICAL":
            st["critical_downgrades"]+=1
            if f["visibility"]=="DEGRADED":st["critical_downgrades_flagged"]+=1
            else:ok=False
        st["windows"]+=1;st["gate_failures"]+=not ok
        st["assessment_differences"]+=not parity;st["verdict_differences"]+=reference_verdict!=f["verdict"]
        st["continuity_losses"]+=f["current_continuity"]=="LOST";st["visibility_degraded"]+=f["visibility"]=="DEGRADED"
        st["reference_critical"]+=reference_verdict=="CRITICAL";st["observed_critical"]+=f["verdict"]=="CRITICAL"
        rows.append(dict(scenario=scenario,profile=profile,seed=SEED,end=end,truth=truth,window_samples=samples,
                         deliveries=deliveries,frame_sha256=sha(canonical(f)),reference_assessment_sha256=ref_hash,
                         visibility=f["visibility"],current_continuity=f["current_continuity"],reasons=f["reasons"],
                         metrics=em,verdict=f["verdict"],reference_verdict=reference_verdict,gate=ok))
    tail=j.tail;seq=j.seq;j.close()
    with DurableWatermark(db) as recovered:
        replay_ok=recovered.tail==tail and recovered.seq==seq and recovered.frames()==frames
    st["replay_exact"]=int(replay_ok);st["gate_failures"]+=not replay_ok
    return dict(scenario=scenario,profile=profile,journal_tail=tail,journal_commands=seq,**dict(st)),rows

def run(out):
    out.mkdir(parents=True,exist_ok=True)
    result=[];records=[]
    with tempfile.TemporaryDirectory() as tmp:
        for scenario in SCENARIOS:
            for profile in PROFILES:
                s,r=replay(scenario,profile,Path(tmp)/(scenario+"-"+profile+".sqlite"))
                result.append(s);records.extend(r)
    summary=dict(seed=SEED,windows_per_profile=112,records=len(records),scenarios=result,
                 passed=len(records)==224 and all(not x["gate_failures"] for x in result))
    (out/"records.jsonl").write_bytes(b"".join(canonical(r)+b"\n" for r in records))
    (out/"summary.json").write_bytes(canonical(summary)+b"\n")
    print(canonical(summary).decode())
    if not summary["passed"]:raise SystemExit(1)

if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--output",type=Path,required=True);run(p.parse_args().output)
