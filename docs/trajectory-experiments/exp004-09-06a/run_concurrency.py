"""Capture and independently replay actual arrival order; timings are observational."""
import argparse,gzip,json,platform,tempfile
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from time import monotonic_ns
from concurrent_ingress import DurableAdmission,canonical,sha,HEALTHY,burst,MAX_PRODUCERS,HANDOFF_ITEMS
from run_ingress import initial,packets_for,STRESS,SEED
from run_watermark import points
from simulator import Simulator

ROOT=Path(__file__).resolve().parent
SCENARIOS=('nominal','progressive','abrupt')
PROFILES=('serial','paired','burst8')
WORKERS=dict(serial=1,paired=2,burst8=8)
WINDOWS=16

def call(j,name,*args,**kw):return getattr(j,name)(*args,request_id=j.seq+1,**kw)

def inputs(scenario):
    sim=Simulator(scenario,SEED);data=sim.run();state=initial()
    baseline=points(state,0)
    windows=[]
    for w in data['windows']:
        packets,_=packets_for(sim,state,w);windows.append((int(w['t_s']),packets))
    assert len(windows)==WINDOWS
    return baseline,windows

def scheduled(profile,end,offset,packets):
    if profile=='burst8' and end in STRESS:
        return ([packets[0]]*4+packets) if offset==0 else []
    if profile=='paired' or profile=='burst8':
        return packets[:2] if offset==0 else packets[2:] if offset==3 else []
    return [p for i,p in enumerate(packets) if (0,1,3,5)[i]==offset]

def budget(profile,end):return 0 if profile=='burst8' and end==70 else 2

def references():
    p=ROOT.parent/'exp004-09-05a'/'evidence'/'records.jsonl.gz'
    return {(r['scenario'],r['end']):r['receipt']['result'] for r in map(json.loads,gzip.decompress(p.read_bytes()).splitlines()) if r['profile']=='control'}

def verify_window(row,expected,packets):
    result=row['seal']['result'];counts=result['counts'];attempts=row['attempts']
    profile=row['profile'];end=row['end']
    assert result['end']==end and result['finalized_at']==end+5 and result['external_published_at'] is None
    assert counts['offered']==len(attempts)==counts.get('accepted',0)+counts.get('rejected',0)
    assert counts.get('accepted',0)==counts.get('forwarded',0)+counts.get('expired',0)
    assert counts['pending']==counts['pending_bytes']==0
    assert result['peak_packets']<=4 and result['peak_pending_bytes']<=65536
    assert sum(result['wait_histogram'])==counts.get('forwarded',0)
    assert Counter(a['receipt']['result']=='ACCEPTED' for a in attempts)[True]==counts.get('accepted',0)
    assert len({a['receipt']['request_id'] for a in attempts})==len(attempts)
    for offset in range(6):
        batch=[a for a in attempts if a['tick']==end+offset]
        planned=scheduled(profile,end,offset,packets)
        assert sorted(a['slot'] for a in batch)==list(range(len(planned)))
        for a in batch:
            source,_,raw=planned[a['slot']]
            assert a['source']==source and a['payload_sha256']==sha(raw)
            stamps=[a[k] for k in ('offered_ns','taken_ns','commit_start_ns','commit_end_ns','ack_ns')]
            assert all(type(t) is int and 0<=t<=row['elapsed_ns'] for t in stamps)
            assert stamps==sorted(stamps)
        for a,b in zip(batch,batch[1:]):assert a['commit_end_ns']<=b['commit_start_ns']
    assert all(0<=a['tick']-end<=5 for a in attempts)
    assert row['max_participants']==max(len(scheduled(profile,end,i,packets)) for i in range(6))
    if result['visibility']=='DEGRADED':assert result['delivery_verdict'] not in HEALTHY
    if result['source_verdict']=='CRITICAL':assert result['delivery_verdict']=='CRITICAL'
    if expected['source_verdict']=='CRITICAL' and result['delivery_verdict']!='CRITICAL':assert result['visibility']=='DEGRADED'
    stressed=profile=='burst8' and end in STRESS
    if stressed:
        assert counts.get('rejected',0)>0 and result['visibility']=='DEGRADED'
        if end==70:assert counts.get('expired',0)>0 and counts.get('forwarded',0)==0
    else:
        assert not result['ingress_loss']
    if profile in ('serial','paired'):
        assert result['visibility']=='CONTINUOUS' and result['source_verdict']==expected['source_verdict']
    if profile=='serial':
        assert result['source_frame_sha256']==expected['source_frame_sha256']
        assert result['source_assessment_sha256']==expected['source_assessment_sha256']

def execute_case(scenario,profile,fixture,refs,db):
    baseline,windows=fixture;rows=[]
    with ThreadPoolExecutor(max_workers=WORKERS[profile]) as pool:
        with DurableAdmission(db,windows=WINDOWS) as j:
            call(j,'bootstrap',baseline)
            for end,packets in windows:
                start=monotonic_ns();attempts=[];participants=0
                call(j,'begin',end)
                for offset in range(6):
                    tick=end+offset;call(j,'open_tick',tick)
                    planned=scheduled(profile,end,offset,packets)
                    if planned:
                        attempts.extend(burst(j,pool,planned,end,tick,start));participants=max(participants,len(planned))
                    seal=call(j,'finish_tick',budget(profile,end))
                elapsed=monotonic_ns()-start
                row=dict(scenario=scenario,profile=profile,end=end,attempts=attempts,seal=seal,elapsed_ns=elapsed,max_participants=participants)
                verify_window(row,refs[scenario,end],packets)
                assert seal['result']['source_frame_sha256']==sha(canonical(j.frames()[-1]))
                rows.append(row)
            anchor=j.anchor();envelopes=j.envelopes();frames=j.frames()
        with DurableAdmission(db,windows=WINDOWS,expected_anchor=anchor) as restored:
            assert restored.envelopes()==envelopes and restored.frames()==frames
    return rows

def replay_case(rows,fixture,refs,db):
    """Independent serial submission in the exact recorded order, not by timing."""
    baseline,windows=fixture
    assert len(rows)==WINDOWS
    with DurableAdmission(db,windows=WINDOWS) as j:
        call(j,'bootstrap',baseline)
        for row,(end,packets) in zip(rows,windows):
            assert row['end']==end
            verify_window(row,refs[row['scenario'],end],packets)
            call(j,'begin',end)
            for offset in range(6):
                tick=end+offset;call(j,'open_tick',tick)
                planned=scheduled(row['profile'],end,offset,packets)
                for a in (a for a in row['attempts'] if a['tick']==tick):
                    source,epoch,raw=planned[a['slot']]
                    assert call(j,'offer',source,end,raw,epoch=epoch)==a['receipt']
                seal=call(j,'finish_tick',budget(row['profile'],end))
            assert seal==row['seal']
        anchor=j.anchor();frames=j.frames();envelopes=j.envelopes()
    with DurableAdmission(db,windows=WINDOWS,expected_anchor=anchor) as restored:
        assert restored.frames()==frames and restored.envelopes()==envelopes

def percentiles(values):
    values=sorted(values)
    return {f'p{p}_ns':values[(p*len(values)+99)//100-1] for p in (50,95,99)}

def summarize(rows):
    profiles={}
    for profile in PROFILES:
        group=[r for r in rows if r['profile']==profile];attempts=[a for r in group for a in r['attempts']]
        c=Counter()
        for r in group:
            s=r['seal']['result'];counts=s['counts']
            for k in ('offered','accepted','rejected','forwarded','expired'):c[k]+=counts.get(k,0)
            c['degraded']+=s['visibility']=='DEGRADED';c['critical']+=s['delivery_verdict']=='CRITICAL'
            c['unknown']+=s['delivery_verdict']=='UNKNOWN'
        profiles[profile]=dict(c,windows=len(group),max_participants=max(r['max_participants'] for r in group),
            handoff_to_receipt=percentiles([a['ack_ns']-a['offered_ns'] for a in attempts]),
            owner_commit_call=percentiles([a['commit_end_ns']-a['commit_start_ns'] for a in attempts]),
            pre_writer_wait=percentiles([a['taken_ns']-a['offered_ns'] for a in attempts]),
            window_processing=percentiles([r['elapsed_ns'] for r in group]))
    return profiles

def verify_archive(rows,metadata):
    assert metadata['schema']==1 and metadata['seed']==SEED and metadata['handoff_items']==HANDOFF_ITEMS
    assert metadata['profiles']==summarize(rows)
    assert len(rows)==len(SCENARIOS)*len(PROFILES)*WINDOWS
    refs=references()
    with tempfile.TemporaryDirectory() as tmp:
        for scenario in SCENARIOS:
            fixture=inputs(scenario)
            for profile in PROFILES:
                batch=[r for r in rows if r['scenario']==scenario and r['profile']==profile]
                replay_case(batch,fixture,refs,Path(tmp)/(scenario+'-'+profile+'.sqlite'))

def run(out):
    refs=references();rows=[]
    with tempfile.TemporaryDirectory() as tmp:
        for scenario in SCENARIOS:
            fixture=inputs(scenario)
            for profile in PROFILES:
                path=Path(tmp)/(scenario+'-'+profile+'.sqlite')
                batch=execute_case(scenario,profile,fixture,refs,path)
                replay_case(batch,fixture,refs,path.with_suffix('.replay.sqlite'))
                rows.extend(batch)
    summary=dict(schema=1,seed=SEED,handoff_items=HANDOFF_ITEMS,records=len(rows),profiles=summarize(rows),
        environment=dict(python=platform.python_version(),system=platform.system(),machine=platform.machine()),passed=True)
    out.mkdir(parents=True,exist_ok=True)
    (out/'summary.json').write_bytes(canonical(summary)+b'\n')
    (out/'records.jsonl.gz').write_bytes(gzip.compress(b''.join(canonical(r)+b'\n' for r in rows),mtime=0))
    print(canonical(summary).decode())

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--output',type=Path,required=True);run(p.parse_args().output)
