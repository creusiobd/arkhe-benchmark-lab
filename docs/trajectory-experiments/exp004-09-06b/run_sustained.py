"""Short sustained physical pacing over unchanged schema-3 virtual journal."""
import argparse,gzip,json,platform,tempfile
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from time import monotonic_ns
from paced_ingress import paced_burst,wait_until,due_offset,TICK_NS,LATE_NS,HANDOFF_ITEMS
from run_concurrency import DurableAdmission,canonical,sha,HEALTHY,inputs,references,call,percentiles,WINDOWS

SCENARIOS=('nominal','progressive')
PROFILES=('baseline','paced2','paced8')
WORKERS=dict(baseline=1,paced2=2,paced8=8)
OFFERS_PER_WINDOW=dict(baseline=4,paced2=12,paced8=48)
DURATION_NS=WINDOWS*6*TICK_NS
ROOT=Path(__file__).resolve().parent

def scheduled(profile,offset,packets):
    original=[p for i,p in enumerate(packets) if (0,1,3,5)[i]==offset]
    if profile=='baseline':return original
    if profile=='paced2':return original+[packets[0]]*(2-len(original))
    if profile=='paced8':return packets+[packets[offset%4]]*4
    raise ValueError('profile')

def tick_due(end,offset):return ((end//10-1)*6+offset)*TICK_NS

def check_row(row,expected,packets):
    end=row['end'];profile=row['profile'];attempts=row['attempts'];seal=row['seal']['result'];c=seal['counts']
    assert seal['end']==end and seal['finalized_at']==end+5 and seal['external_published_at'] is None
    assert len(attempts)==OFFERS_PER_WINDOW[profile]==c['offered']==c.get('accepted',0)+c.get('rejected',0)
    assert c.get('accepted',0)==c.get('forwarded',0)+c.get('expired',0)
    assert c['pending']==c['pending_bytes']==0 and seal['peak_packets']<=4 and seal['peak_pending_bytes']<=65536
    assert sum(seal['wait_histogram'])==c.get('forwarded',0)
    assert sum(a['receipt']['result']=='ACCEPTED' for a in attempts)==c.get('accepted',0)
    assert len({a['receipt']['request_id'] for a in attempts})==len(attempts)
    assert len(row['ticks'])==6
    for offset,t in enumerate(row['ticks']):
        due=tick_due(end,offset);tick=end+offset;assert t['tick']==tick and t['due_ns']==due
        assert due<=t['open_ns']<=t['sealed_ns']<=row['completed_ns']
        batch=[a for a in attempts if a['tick']==tick];plan=scheduled(profile,offset,packets)
        assert sorted(a['slot'] for a in batch)==list(range(len(plan)))
        for a in batch:
            source,_,raw=plan[a['slot']]
            assert a['source']==source and a['payload_sha256']==sha(raw)
            assert a['due_ns']==due+due_offset(a['slot'],len(plan))
            stamps=[a[k] for k in ('offered_ns','taken_ns','commit_start_ns','commit_end_ns','ack_ns')]
            assert all(type(x) is int for x in stamps) and stamps==sorted(stamps)
            assert max(t['open_ns'],a['due_ns'])<=stamps[0]<=stamps[-1]<=t['sealed_ns']
        for a,b in zip(batch,batch[1:]):assert a['commit_end_ns']<=b['commit_start_ns']
    assert all(end<=a['tick']<=end+5 for a in attempts)
    assert row['completed_ns']>=tick_due(end,5)+TICK_NS
    if seal['visibility']=='DEGRADED':assert seal['delivery_verdict'] not in HEALTHY
    if seal['source_verdict']=='CRITICAL':assert seal['delivery_verdict']=='CRITICAL'
    if expected['source_verdict']=='CRITICAL' and seal['delivery_verdict']!='CRITICAL':assert seal['visibility']=='DEGRADED'
    if profile=='paced8':
        assert c.get('rejected',0)>0 and seal['visibility']=='DEGRADED'
    else:
        assert not seal['ingress_loss'] and seal['visibility']=='CONTINUOUS'
        assert seal['source_verdict']==expected['source_verdict']
    if profile=='baseline':
        assert seal['source_frame_sha256']==expected['source_frame_sha256']
        assert seal['source_assessment_sha256']==expected['source_assessment_sha256']

def execute(scenario,profile,fixture,refs,path):
    baseline,windows=fixture;rows=[]
    with ThreadPoolExecutor(max_workers=WORKERS[profile]) as pool:
        with DurableAdmission(path,windows=WINDOWS) as j:
            call(j,'bootstrap',baseline);origin=monotonic_ns()
            for end,packets in windows:
                attempts=[];ticks=[]
                call(j,'begin',end)
                for offset in range(6):
                    tick=end+offset;due=tick_due(end,offset)
                    wait_until(origin+due);call(j,'open_tick',tick);opened=monotonic_ns()-origin
                    plan=scheduled(profile,offset,packets)
                    if plan:attempts.extend(paced_burst(j,pool,plan,end,tick,origin,due))
                    seal=call(j,'finish_tick',2)
                    ticks.append(dict(tick=tick,due_ns=due,open_ns=opened,sealed_ns=monotonic_ns()-origin))
                wait_until(origin+tick_due(end,5)+TICK_NS)
                row=dict(scenario=scenario,profile=profile,end=end,attempts=attempts,ticks=ticks,seal=seal,completed_ns=monotonic_ns()-origin)
                check_row(row,refs[scenario,end],packets)
                assert seal['result']['source_frame_sha256']==sha(canonical(j.frames()[-1]))
                rows.append(row)
            anchor=j.anchor();envelopes=j.envelopes();frames=j.frames()
        with DurableAdmission(path,windows=WINDOWS,expected_anchor=anchor) as reopened:
            assert reopened.envelopes()==envelopes and reopened.frames()==frames
    return rows

def replay(rows,fixture,refs,path):
    baseline,windows=fixture;assert len(rows)==WINDOWS
    with DurableAdmission(path,windows=WINDOWS) as j:
        call(j,'bootstrap',baseline)
        for row,(end,packets) in zip(rows,windows):
            assert row['end']==end
            check_row(row,refs[row['scenario'],end],packets)
            call(j,'begin',end)
            for offset in range(6):
                tick=end+offset;call(j,'open_tick',tick);plan=scheduled(row['profile'],offset,packets)
                for a in (a for a in row['attempts'] if a['tick']==tick):
                    source,epoch,raw=plan[a['slot']]
                    assert call(j,'offer',source,end,raw,epoch=epoch)==a['receipt']
                seal=call(j,'finish_tick',2)
            assert seal==row['seal']
        anchor=j.anchor();envelopes=j.envelopes();frames=j.frames()
    with DurableAdmission(path,windows=WINDOWS,expected_anchor=anchor) as reopened:
        assert reopened.envelopes()==envelopes and reopened.frames()==frames

def summarize_case(rows):
    assert len(rows)==WINDOWS
    c=Counter();attempts=[];ticks=[]
    for row in rows:
        s=row['seal']['result'];counts=s['counts'];attempts.extend(row['attempts']);ticks.extend(row['ticks'])
        for k in ('offered','accepted','rejected','forwarded','expired'):c[k]+=counts.get(k,0)
        c['degraded']+=s['visibility']=='DEGRADED';c['critical']+=s['delivery_verdict']=='CRITICAL'
        c['unknown']+=s['delivery_verdict']=='UNKNOWN'
    duration=rows[-1]['completed_ns'];assert duration>=DURATION_NS
    late=sum(a['offered_ns']-a['due_ns']>LATE_NS for a in attempts)
    late_tick=sum(t['sealed_ns']>t['due_ns']+TICK_NS for t in ticks)
    # Strictly describe the observed pace, not a throughput capacity or SLA.
    return dict(c,scenario=rows[0]['scenario'],profile=rows[0]['profile'],windows=len(rows),
        duration_ns=duration,planned_duration_ns=DURATION_NS,planned_offers=len(attempts),
        offered_per_s=round(c['offered']*1e9/duration,3),forwarded_per_s=round(c['forwarded']*1e9/duration,3),
        target_offers_per_s=round(len(attempts)*1e9/DURATION_NS,3),late_offers=late,late_ticks=late_tick,
        pace_met=late==0 and late_tick==0 and duration<=DURATION_NS+LATE_NS,
        delivery_contract='VIRTUAL_TIME_ONLY',physical_deadline_verified=False,
        schedule_lag=percentiles([a['offered_ns']-a['due_ns'] for a in attempts]),
        receipt_latency=percentiles([a['ack_ns']-a['offered_ns'] for a in attempts]),
        commit_call=percentiles([a['commit_end_ns']-a['commit_start_ns'] for a in attempts]))

def summarize(rows,scenarios):
    return [summarize_case([r for r in rows if r['scenario']==s and r['profile']==p]) for s in scenarios for p in PROFILES]

def verify_archive(rows,summary):
    assert summary['passed'] is True and summary['schema']==1 and summary['tick_ns']==TICK_NS and summary['late_ns']==LATE_NS
    assert summary['scenarios']==list(SCENARIOS) and summary['records']==len(rows)==len(SCENARIOS)*len(PROFILES)*WINDOWS
    assert summary['cases']==summarize(rows,SCENARIOS)
    refs=references()
    with tempfile.TemporaryDirectory() as tmp:
        for s in SCENARIOS:
            fixture=inputs(s)
            for p in PROFILES:replay([r for r in rows if r['scenario']==s and r['profile']==p],fixture,refs,Path(tmp)/(s+'-'+p+'.sqlite'))

def run(out,scenarios=SCENARIOS):
    refs=references();rows=[]
    with tempfile.TemporaryDirectory() as tmp:
        for s in scenarios:
            fixture=inputs(s)
            for p in PROFILES:
                path=Path(tmp)/(s+'-'+p+'.sqlite')
                data=execute(s,p,fixture,refs,path)
                replay(data,fixture,refs,path.with_suffix('.replay.sqlite'));rows.extend(data)
    result=dict(schema=1,passed=True,seed=108,tick_ns=TICK_NS,late_ns=LATE_NS,handoff_items=HANDOFF_ITEMS,
        scenarios=list(scenarios),records=len(rows),cases=summarize(rows,scenarios),
        environment=dict(python=platform.python_version(),system=platform.system(),machine=platform.machine()))
    out.mkdir(parents=True,exist_ok=True)
    (out/'summary.json').write_bytes(canonical(result)+b'\n')
    (out/'records.jsonl.gz').write_bytes(gzip.compress(b''.join(canonical(r)+b'\n' for r in rows),mtime=0))
    print(canonical(result).decode())

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--output',type=Path,required=True);p.add_argument('--smoke',action='store_true')
    a=p.parse_args();run(a.output,('nominal',) if a.smoke else SCENARIOS)
