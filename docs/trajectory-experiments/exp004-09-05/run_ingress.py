"""Deterministic raw-message overload experiment over the sealed v2 journal."""
import argparse,gzip,json,tempfile
from collections import Counter
from pathlib import Path
from bounded_ingress import BoundedIngress,SealedJournal,canonical,sha,HEALTHY
from run_watermark import points
from cumulative_contract import COUNTER_KEYS,GAUGE_KEYS
from simulator import Simulator,SCENARIOS
from run_contract import metrics

ROOT=Path(__file__).resolve().parent
SEED=108
PROFILES=('control','uncooperative','cooperative')
STRESS=(40,50,60,70,80)

def initial():return dict(epoch=-10,counts={k:0 for k in COUNTER_KEYS},samples=[[],[]])

def packets_for(sim,state,w):
    end=int(w['t_s']);truth=metrics(w)
    samples=[[tr.completed-tr.arrived for tx,tr in sim.transactions.items() if tx%2==i and (end-10)*1000<=tr.completed<end*1000] for i in range(2)]
    assert sum(map(len,samples))==truth['terminal_count']
    for k in COUNTER_KEYS:state['counts'][k]+=truth[k]
    for i in range(2):state['samples'][i].extend(samples[i])
    p=points(state,end);gauge={k:v for k,v in truth.items() if k in GAUGE_KEYS}
    packets=[('gauge',None,canonical(gauge))]+[(s,ep,raw) for s,(ep,raw) in p.items()]
    rotate=end//10%4;return packets[rotate:]+packets[:rotate],truth

def replay(scenario,profile,db,prior):
    sim=Simulator(scenario,SEED);data=sim.run();rows=[];frames=[];st=Counter();hist=[0]*6;max_packets=max_bytes=0
    with SealedJournal(db) as j:
        state=initial();j.bootstrap(points(state,0));q=BoundedIngress(j)
        for w in data['windows']:
            end=int(w['t_s']);packets,truth=packets_for(sim,state,w);q.begin(end);retry=[];attempts=[]
            stress=profile!='control' and end in STRESS
            for offset in range(6):
                q.open_tick(end+offset)
                if stress:
                    if offset==0:offers=[(p,'duplicate_flood') for p in [packets[0]]*6]+[(p,'original') for p in packets]
                    elif offset==4 and profile=='cooperative':offers=[(p,'retry') for p in retry]
                    else:offers=[]
                else:offers=[(p,'original') for i,p in enumerate(packets) if (0,1,3,5)[i]==offset]
                for p,kind in offers:
                    s,ep,raw=p;status=q.offer(s,end,raw,epoch=ep)
                    attempts.append(dict(source=s,kind=kind,arrival=end+offset,sha256=sha(raw),status=status))
                    if kind=='original' and status.startswith('BACKPRESSURE') and profile=='cooperative':retry.append(p)
                    if kind=='retry':st['retries']+=1
                result=q.finish_tick(0 if stress and end==70 else 2)
                if offset<5:assert result is None
            f=j.frames()[-1];frames.append(f);assert f['end']==end and j.frames()==frames
            assert result['finalized_at']==end+5 and result['external_published_at'] is None
            c=result['counts'];assert c['offered']==len(attempts)==c.get('accepted',0)+c.get('rejected',0)
            assert c.get('accepted',0)==c.get('forwarded',0)+c.get('expired',0) and c['pending']==c['pending_bytes']==0
            assert sum(result['wait_histogram'])==c.get('forwarded',0)
            expected=prior[scenario,end];parity=f['assessment_sha256']==expected['assessment_sha256']
            if profile=='control':assert parity and result['visibility']=='CONTINUOUS' and not result['ingress_loss']
            if not stress:assert not result['ingress_loss']
            if result['ingress_loss'] or f['current_continuity']=='LOST':assert result['current_visibility']=='DEGRADED' and result['delivery_verdict'] not in HEALTHY
            if f['verdict']=='CRITICAL':assert result['delivery_verdict']=='CRITICAL'
            if end==70 and stress:assert c.get('expired',0)>0 and c.get('forwarded',0)==0 and result['delivery_verdict']=='UNKNOWN'
            em=f['metrics'] or {}
            for k in (*COUNTER_KEYS,'p95_latency_ms'):
                if k in em:assert em[k]==truth[k]
            for s,x in f['source_evidence'].items():
                if x is not None:
                    accepted=[a for a in attempts if a['source']==s and a['sha256']==x['sha256'] and a['status']=='ACCEPTED']
                    assert accepted and min(a['arrival'] for a in accepted)<=x['receipt']<=end+5
            refcritical=expected['verdict']=='CRITICAL';downgrade=refcritical and result['delivery_verdict']!='CRITICAL'
            if downgrade:assert result['visibility']=='DEGRADED'
            st.update(c);st.update(windows=1,hash_parity=int(parity),ingress_loss_windows=int(result['ingress_loss']),
                journal_loss_windows=int(f['current_continuity']=='LOST'),degraded_windows=int(result['visibility']=='DEGRADED'),
                reference_critical=int(refcritical),observed_critical=int(result['delivery_verdict']=='CRITICAL'),critical_downgrades=int(downgrade),
                critical_downgrades_flagged=int(downgrade and result['visibility']=='DEGRADED'),
                healthy_suppressed=int(f['verdict'] in HEALTHY and result['delivery_verdict']=='UNKNOWN'),
                clean_ingress_after_stress=int(end>80 and not result['ingress_loss']))
            hist=[a+b for a,b in zip(hist,result['wait_histogram'])];max_packets=max(max_packets,result['peak_packets']);max_bytes=max(max_bytes,result['peak_pending_bytes'])
            rows.append(dict(scenario=scenario,profile=profile,end=end,attempts=attempts,**{k:v for k,v in result.items() if k!='end'},
                             reference_verdict=expected['verdict'],hash_parity=parity))
        anchor=j.anchor()
    with SealedJournal(db,expected_anchor=anchor) as j:assert j.frames()==frames and j.anchor()==anchor
    st['replay_exact']=1;return dict(scenario=scenario,profile=profile,**dict(st),wait_histogram=hist,peak_packets=max_packets,peak_pending_bytes=max_bytes,journal_seq=anchor[0],journal_tail=anchor[1]),rows

def run(out):
    path=ROOT.parent/'exp004-09-04b'/'evidence'/'records.jsonl.gz'
    prior={(r['scenario'],r['end']):r for r in map(json.loads,gzip.decompress(path.read_bytes()).splitlines()) if r['profile']=='control'}
    scenarios=[];records=[]
    with tempfile.TemporaryDirectory() as tmp:
        for scenario in SCENARIOS:
            for profile in PROFILES:
                s,r=replay(scenario,profile,Path(tmp)/(scenario+'-'+profile+'.sqlite'),prior);scenarios.append(s);records.extend(r)
    totals={}
    for profile in PROFILES:
        group=[s for s in scenarios if s['profile']==profile];t=Counter()
        for s in group:t.update({k:v for k,v in s.items() if type(v) is int and k not in ('peak_packets','peak_pending_bytes')})
        hist=[sum(s['wait_histogram'][i] for s in group) for i in range(6)]
        n=sum(hist);target=(95*n+99)//100;cum=0;p95=None
        for i,count in enumerate(hist):
            cum+=count
            if target and cum>=target:p95=i;break
        totals[profile]=dict(t,wait_histogram=hist,peak_packets=max(s['peak_packets'] for s in group),peak_pending_bytes=max(s['peak_pending_bytes'] for s in group),wait_p95_ticks=p95)
        for k in ('rejected','expired','retries','reject_BACKPRESSURE_ITEMS','reject_BACKPRESSURE_BYTES','critical_downgrades','critical_downgrades_flagged','ingress_loss_windows','journal_loss_windows','healthy_suppressed'):totals[profile].setdefault(k,0)
    assert len(records)==336 and totals['control']['hash_parity']==112 and totals['control']['observed_critical']==11
    assert all(t['replay_exact']==7 and t['clean_ingress_after_stress']==56 for t in totals.values())
    assert all(totals[p]['rejected']>0 and totals[p]['expired']>0 for p in PROFILES[1:])
    assert totals['cooperative']['retries']>0 and totals['uncooperative']['retries']==0
    out.mkdir(parents=True,exist_ok=True);summary=dict(seed=SEED,records=len(records),totals=totals,scenarios=scenarios,passed=True)
    (out/'summary.json').write_bytes(canonical(summary)+b'\n');(out/'records.jsonl').write_bytes(b''.join(canonical(r)+b'\n' for r in records));print(canonical(totals).decode())

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--output',type=Path,required=True);run(p.parse_args().output)
