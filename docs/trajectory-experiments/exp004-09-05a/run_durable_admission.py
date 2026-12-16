"""Raw DES plus admission restart; compare frozen .05 result before new historical guard."""
import argparse,gzip,json,tempfile
from collections import Counter
from pathlib import Path
from durable_admission import DurableAdmission,canonical,sha
from test_durable_admission import call
from run_ingress import initial,packets_for,PROFILES,STRESS,SEED
from run_watermark import points
from simulator import Simulator,SCENARIOS
from bounded_ingress import HEALTHY
ROOT=Path(__file__).resolve().parent

def reopen(j,path):
    anchor=j.anchor();pending=j.pending();frames=j.frames();envelopes=j.envelopes();j.close()
    j=DurableAdmission(path,expected_anchor=anchor)
    assert j.pending()==pending and j.frames()==frames and j.envelopes()==envelopes
    return j

def replay(scenario,profile,path,prior):
    sim=Simulator(scenario,SEED);data=sim.run();j=DurableAdmission(path);st=Counter();rows=[]
    try:
        state=initial();call(j,'bootstrap',points(state,0))
        for w in data['windows']:
            end=int(w['t_s']);packets,_=packets_for(sim,state,w);call(j,'begin',end);retry=[];offers_seen=[];stress=profile!='control' and end in STRESS
            for offset in range(6):
                call(j,'open_tick',end+offset)
                if stress:
                    if offset==0:offers=[(p,'duplicate_flood') for p in [packets[0]]*6]+[(p,'original') for p in packets]
                    elif offset==4 and profile=='cooperative':offers=[(p,'retry') for p in retry]
                    else:offers=[]
                else:offers=[(p,'original') for i,p in enumerate(packets) if (0,1,3,5)[i]==offset]
                for p,kind in offers:
                    s,ep,raw=p;a=call(j,'offer',s,end,raw,epoch=ep);status=a['result'];offers_seen.append(dict(source=s,kind=kind,arrival=end+offset,sha256=sha(raw),status=status))
                    if kind=='original' and status.startswith('BACKPRESSURE') and profile=='cooperative':retry.append(p)
                if end==40 and offset==0:
                    j=reopen(j,path);st['pending_reopens']+=1
                    # A lost response is retried using the SAME request ID, not a new logical offer.
                    before=j.anchor();assert j.offer(s,end,raw,epoch=ep,request_id=a['request_id'])==a;assert j.anchor()==before;st['replayed_ack']+=1
                if end==70 and offset==5:j=reopen(j,path);st['preseal_reopens']+=1
                receipt=call(j,'finish_tick',0 if stress and end==70 else 2)
                if offset<5:assert receipt['result'] is None
            r=receipt['result'];expected=prior[scenario,profile,end];assert offers_seen==expected['attempts']
            compare=dict(r);compare.pop('previous_commit_anchor');compare['delivery_verdict']=compare.pop('candidate_delivery_verdict');compare['reasons']=[x for x in compare['reasons'] if x!='historical_visibility_guard']
            baseline={k:v for k,v in expected.items() if k not in {'attempts','journal_anchor','hash_parity','reference_verdict','scenario','profile'}}
            assert compare==baseline,(scenario,profile,end,set(compare)^set(baseline))
            assert r['source_frame_sha256']==sha(canonical(j.frames()[-1])) and receipt['commit_anchor']==list(j.anchor())
            assert j.envelopes()[-1]==receipt and j.pending()['packets']==0 and j.pending()['bytes']==0
            if r['visibility']=='DEGRADED':assert r['delivery_verdict'] not in HEALTHY
            if r['source_verdict']=='CRITICAL':assert r['delivery_verdict']=='CRITICAL'
            if end==70:
                j=reopen(j,path);st['postseal_reopens']+=1;before=j.anchor();assert j.finish_tick(0 if stress else 2,request_id=receipt['request_id'])==receipt;assert j.anchor()==before;st['replayed_ack']+=1
            st.update(windows=1,prior_equal=1,offered=r['counts']['offered'],accepted=r['counts'].get('accepted',0),rejected=r['counts'].get('rejected',0),expired=r['counts'].get('expired',0),forwarded=r['counts'].get('forwarded',0),
                      historical_guard=int(r['candidate_delivery_verdict']!=r['delivery_verdict']),degraded=int(r['visibility']=='DEGRADED'),critical=int(r['delivery_verdict']=='CRITICAL'))
            rows.append(dict(scenario=scenario,profile=profile,end=end,receipt=receipt,previous_candidate_sha256=sha(canonical({k:expected[k] for k in compare})),candidate_equal=True))
        anchor=j.anchor();j=reopen(j,path);st['final_replay_exact']=1
        return dict(scenario=scenario,profile=profile,journal_seq=anchor[0],journal_tail=anchor[1],**st),rows
    finally:j.close()

def run(out):
    p=ROOT.parent/'exp004-09-05'/'evidence'/'records.jsonl.gz';prior={(r['scenario'],r['profile'],r['end']):r for r in map(json.loads,gzip.decompress(p.read_bytes()).splitlines())}
    summaries=[];records=[]
    with tempfile.TemporaryDirectory() as tmp:
        for scenario in SCENARIOS:
            for profile in PROFILES:
                s,r=replay(scenario,profile,Path(tmp)/(scenario+'-'+profile+'.sqlite'),prior);summaries.append(s);records.extend(r)
    totals={}
    for p in PROFILES:
        t=Counter()
        for s in summaries:
            if s['profile']==p:t.update({k:v for k,v in s.items() if type(v) is int})
        totals[p]=dict(t)
    assert len(records)==336 and all(t['prior_equal']==112 and t['final_replay_exact']==7 and t['replayed_ack']==14 for t in totals.values())
    assert totals['control']['historical_guard']==0 and totals['control']['critical']==11
    out.mkdir(parents=True,exist_ok=True);summary=dict(schema=3,seed=SEED,records=len(records),totals=totals,scenarios=summaries,passed=True)
    (out/'summary.json').write_bytes(canonical(summary)+b'\n');(out/'records.jsonl').write_bytes(b''.join(canonical(r)+b'\n' for r in records));print(canonical(totals).decode())

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--output',type=Path,required=True);run(p.parse_args().output)
