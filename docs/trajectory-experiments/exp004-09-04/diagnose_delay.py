"""Post-hoc diagnosis, not a frozen protocol gate: isolate chosen publication delay."""
import argparse,json
from collections import Counter
from pathlib import Path
from durable_watermark import at,CHANNEL,canonical
from cumulative_contract import WindowProjection
from arkhe_trajectory import JourneyEngine
from adapter import event
from run_contract import metrics
from simulator import Simulator,SCENARIOS

def run(out):
    proj=WindowProjection();cfg=proj.histogram.core.cfg;policy=proj.histogram.core.policy
    transitions=Counter();immediate=Counter();delayed=Counter();late_reasons=Counter()
    for scenario in SCENARIOS:
        clock0=[at(0)];clock5=[at(0)]
        a=JourneyEngine(cfg,clock=lambda:clock0[0]);b=JourneyEngine(cfg,clock=lambda:clock5[0])
        for w in Simulator(scenario,108).run()["windows"]:
            end=int(w["t_s"]);clock0[0]=at(end);clock5[0]=at(end+5)
            m=metrics(w)
            a.ingest(event(cfg,CHANNEL,at(end),m,clock0[0]));b.ingest(event(cfg,CHANNEL,at(end),m,clock5[0]))
            x=a.assess_temporal(cfg.tenant_id,CHANNEL,policy).to_dict()
            y=b.assess_temporal(cfg.tenant_id,CHANNEL,policy).to_dict()
            i=x["operational_verdict"]["status"];d=y["operational_verdict"]["status"]
            immediate[i]+=1;delayed[d]+=1;transitions[i+"->"+d]+=1
            for k,v in y.items():
                if type(v) is dict:
                    for reason in v.get("reasons",[]):
                        if reason.startswith("late_"):late_reasons[k+":"+reason]+=1
    data=dict(seed=108,windows=112,immediate=dict(immediate),delayed=dict(delayed),transitions=dict(transitions),late_reasons=dict(late_reasons),
              changed=sum(n for k,n in transitions.items() if k.split("->")[0]!=k.split("->")[1]))
    out.write_bytes(canonical(data)+b"\n");print(canonical(data).decode())

if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--output",type=Path,required=True);run(p.parse_args().output)
