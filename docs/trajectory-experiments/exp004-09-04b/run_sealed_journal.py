"""Raw synthetic source messages -> versioned durable candidate -> independent replay."""
import argparse,gzip,json,tempfile
from pathlib import Path
from collections import Counter
from sealed_journal import SealedJournal,CHANNEL,canonical,sha,at
from run_watermark import points
from cumulative_contract import COUNTER_KEYS,GAUGE_KEYS
from simulator import Simulator,SCENARIOS
from run_contract import metrics
from adapter import event
from arkhe_trajectory import JourneyEngine
from run_sealed import semantic

ROOT=Path(__file__).resolve().parent
SEED=108
PROFILES=('control','interrupted')

def replay(scenario,profile,db,prior):
    sim=Simulator(scenario,SEED);data=sim.run();j=SealedJournal(db)
    try:
        cfg=j.proj.histogram.core.cfg;policy=j.proj.histogram.core.policy
        now=[at(0)];direct=JourneyEngine(cfg,clock=lambda:now[0])
        state=dict(epoch=-10,counts={k:0 for k in COUNTER_KEYS},samples=[[],[]]);j.bootstrap(points(state,0))
        st=Counter();rows=[];frames=[]
        for w in data['windows']:
            end=int(w['t_s']);now[0]=at(end)
            samples=[[tr.completed-tr.arrived for tx,tr in sim.transactions.items() if tx%2==i and (end-10)*1000<=tr.completed<end*1000] for i in range(2)]
            truth=metrics(w);assert sum(map(len,samples))==truth['terminal_count']
            direct.ingest(event(cfg,CHANNEL,at(end),truth,at(end)));ref=direct.assess_temporal(cfg.tenant_id,CHANNEL,policy)
            expected=prior[scenario,profile,end]
            if profile=='interrupted' and end==90:state.update(epoch=end-10,counts={k:0 for k in COUNTER_KEYS},samples=[[],[]])
            for k in COUNTER_KEYS:state['counts'][k]+=truth[k]
            for i in range(2):state['samples'][i].extend(samples[i])
            p=points(state,end);gauge={k:v for k,v in truth.items() if k in GAUGE_KEYS}
            packets=[('gauge',None,canonical(gauge))]+[(s,ep,raw) for s,(ep,raw) in p.items()]
            rotate=end//10%4;packets=packets[rotate:]+packets[:rotate]
            if profile=='interrupted' and end==50:packets=[x for x in packets if x[0]=='gauge']
            receipts={};deliveries=[]
            for i,(s,ep,raw) in enumerate(packets):
                receipt=end+(0,1,3,5)[i];r=j.submit(s,end,receipt,raw,epoch=ep);assert r['status']=='BUFFERED'
                receipts[s]=(receipt,sha(raw));deliveries.append(dict(source=s,receipt=receipt,**r));st['deadline_receipts']+=receipt==end+5
                if i==0:assert j.submit(s,end,receipt,raw,epoch=ep)['status']=='DUPLICATE';st['duplicates']+=1
            if profile=='interrupted' and end==120:
                ep,raw=p['shard-a'];changed=json.loads(raw);changed['unit']='us'
                assert j.submit('shard-a',end,end+5,canonical(changed),epoch=ep)['status']=='CONFLICT';st['conflicts']+=1
            if end==80:
                anchor=j.anchor();j.close();j=SealedJournal(db,expected_anchor=anchor);assert j.frames()==frames;st['preseal_restarts']+=1
            f=j.advance(end+5)['frames'][0];frames.append(f)
            assert j.watermark==end and j.frames()==frames
            if end==110:
                anchor=j.anchor();j.close();j=SealedJournal(db,expected_anchor=anchor);assert j.frames()==frames;st['postseal_restarts']+=1
            if profile=='interrupted' and end==50:
                for s,(ep,raw) in p.items():assert j.submit(s,end,end+6,raw,epoch=ep)['status']=='LATE';st['late']+=1
            assert j.advance(j.now)['frames']==[] and j.frames()==frames
            lost=profile=='interrupted' and end in (50,60,90,120,130)
            em=f['metrics'] or {};assert (f['current_continuity']=='LOST')==lost
            assert (f['visibility']==expected['source_visibility']) and (f['current_continuity']==expected['source_continuity'])
            assert f['event_id'] and f['projected_receipt_at']==at(end+5).isoformat() and f['event_time']==at(end).isoformat()
            assert f['evaluation_at']==at(end+5).isoformat() and f['external_published_at'] is None
            assert f['assessment_sha256']==sha(canonical(f['assessment']))
            assert f['observation']['ingested_at']==at(end+5).isoformat()
            for s,x in f['source_evidence'].items():
                if s not in receipts:assert x is None
                else:assert (x['receipt'],x['sha256'])==receipts[s]
            assert (em.get('p95_latency_ms')==truth.get('p95_latency_ms') if not lost else 'p95_latency_ms' not in em)
            for k in COUNTER_KEYS:
                assert (k not in em if profile=='interrupted' and end in (50,60,90) else em.get(k)==truth[k])
            # The previous stage independently computed the expected candidate from frozen v1 frames.
            candidate_equal=f['assessment_sha256']==expected['assessment_sha256'];assert candidate_equal
            d=json.loads(canonical(f['assessment']));del d['evaluated_at']
            for name in ('present_state','historical_context','recovery_trajectory'):del d[name]['evaluated_at']
            del d['present_state']['bucket_age_seconds']
            parity=d==semantic(ref);assert parity==expected['semantic_equal']
            if profile=='control':assert parity
            critical=ref.operational_verdict.status=='CRITICAL';downgrade=critical and f['verdict']!='CRITICAL'
            if downgrade:assert f['visibility']=='DEGRADED'
            st.update(windows=1,candidate_equal=int(candidate_equal),semantic_equal=int(parity),reference_critical=int(critical),
                      observed_critical=int(f['verdict']=='CRITICAL'),critical_downgrades=int(downgrade),
                      critical_downgrades_flagged=int(downgrade and f['visibility']=='DEGRADED'),continuity_losses=int(lost))
            rows.append(dict(scenario=scenario,profile=profile,end=end,frame_sha256=sha(canonical(f)),assessment_sha256=f['assessment_sha256'],
                expected_candidate_sha256=expected['assessment_sha256'],source_evidence=f['source_evidence'],deliveries=deliveries,
                observation_sha256=sha(canonical(f['observation'])),event_time=f['event_time'],projected_receipt_at=f['projected_receipt_at'],
                evaluation_at=f['evaluation_at'],virtual_commit_tick=f['virtual_commit_tick'],verdict=f['verdict'],reference_verdict=ref.operational_verdict.status,
                semantic_equal=parity,visibility=f['visibility'],continuity=f['current_continuity'],reasons=f['reasons']))
        anchor=j.anchor();j.close()
        with SealedJournal(db,expected_anchor=anchor) as r:assert r.frames()==frames and r.anchor()==anchor
        st['replay_exact']=1
        return dict(scenario=scenario,profile=profile,journal_seq=anchor[0],journal_tail=anchor[1],**st),rows
    finally:j.close()

def run(out):
    p=ROOT.parent/'exp004-09-04a'/'evidence'/'host-records.jsonl.gz'
    prior={(r['scenario'],r['profile'],r['end']):r for r in map(json.loads,gzip.decompress(p.read_bytes()).splitlines())}
    summaries=[];records=[]
    with tempfile.TemporaryDirectory() as tmp:
        for scenario in SCENARIOS:
            for profile in PROFILES:
                s,r=replay(scenario,profile,Path(tmp)/(scenario+'-'+profile+'.sqlite'),prior);summaries.append(s);records.extend(r)
    totals={p:dict(sum((Counter({k:v for k,v in s.items() if type(v) is int}) for s in summaries if s['profile']==p),Counter())) for p in PROFILES}
    # Keep zero-valued counters visible in aggregate evidence.
    for p in PROFILES:
        for k in ('critical_downgrades','critical_downgrades_flagged','continuity_losses'):totals[p].setdefault(k,0)
    assert len(records)==224 and all(totals[p]['candidate_equal']==112 and totals[p]['replay_exact']==7 for p in PROFILES)
    summary=dict(schema=2,seed=SEED,records=len(records),scenarios=summaries,totals=totals,passed=True)
    out.mkdir(parents=True,exist_ok=True);(out/'summary.json').write_bytes(canonical(summary)+b'\n')
    (out/'records.jsonl').write_bytes(b''.join(canonical(r)+b'\n' for r in records));print(canonical(totals).decode())

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--output',type=Path,required=True);run(p.parse_args().output)
