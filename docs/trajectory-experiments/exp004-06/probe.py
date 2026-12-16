import hashlib,json,sqlite3,statistics,tempfile,time,sys
from pathlib import Path
from datetime import datetime,timedelta,timezone
from collections import Counter
from arkhe_trajectory import JourneyConfig,TemporalPolicy,TrajectoryEvent,DurableTemporalSession
from simulator import Simulator,SCENARIOS,ONSETS,CONTROL
ROOT=Path(__file__).resolve().parent
E=ROOT/'evidence'
cfg=JourneyConfig.from_dict(json.loads((ROOT/'cards-channel-present.json').read_text()))
policy=TemporalPolicy.from_dict(json.loads((ROOT/'cards-temporal-policy.json').read_text()))
START=datetime(2026,12,16,tzinfo=timezone.utc)
GOOD=dict(bucket_duration_s=10,bucket_complete=1,p95_latency_ms=160,terminal_count=100,timeout_rate=0,resolved_attempt_count=100,timeout_count=0,technical_decline_rate=0,technical_failure_count=0,queue_lag=0,worker_occupancy=.1,occupancy_coverage=1,retry_rate=0,attempt_count=100,retry_count=0,arrival_count=100)
def bad(p=2000,q=100,o=.98,r=50):return dict(GOOD,p95_latency_ms=p,queue_lag=q,worker_occupancy=o,retry_count=r,retry_rate=r/100)
def canonical(x):return json.dumps(x,sort_keys=True,separators=(',',':'),allow_nan=False).encode()
def sha(data):return hashlib.sha256(data).hexdigest()
def from_window(w,mask):
    m=dict(bucket_duration_s=10,bucket_complete=1)
    names=('p95_latency_ms','timeout_rate','retry_rate','queue_lag','technical_decline_rate','worker_occupancy','internal_work_per_arrival')
    m.update({k:w[k] for k in names if w[k] is not None and (not mask or k=='p95_latency_ms')})
    supports={'p95_latency_ms':{'terminal_count':'terminal'},'timeout_rate':{'timeout_count':'timeouts','resolved_attempt_count':'resolved_attempts'},'technical_decline_rate':{'technical_failure_count':'technical_failure','terminal_count':'terminal'},'retry_rate':{'retry_count':'retries','attempt_count':'attempts'}}
    for k,fields in supports.items():
        if k in m:m.update({d:w[s] for d,s in fields.items()})
    if 'worker_occupancy' in m:m.update(occupancy_coverage=1,arrival_count=w['arrivals'])
    return m
def baseline(m,extended=False):
    rules=dict(p95_latency_ms=1500,timeout_rate=.03,technical_decline_rate=.02)
    if extended:rules.update(queue_lag=20,retry_rate=.03,worker_occupancy=.9)
    return 'alarm' if any(k in m and m[k]>v for k,v in rules.items()) else 'unknown' if any(k not in m for k in rules) else 'normal'
def fixture(name,ms):return [(10*(i+1),10*(i+1),m) for i,m in enumerate(ms)]
def cases():
    for sc,mask in [(s,False) for s in SCENARIOS]+[('progressive',True)]:
        for seed in (101,102,103):
            sim=Simulator(sc,seed).run()
            yield ('des',sc+('-masked' if mask else ''),seed,[(w['t_s'],w['t_s'],from_window(w,mask and 50<=w['t_s']<=90)) for w in sim['windows']])
    b=bad();g=GOOD;low=dict(g,arrival_count=0);partial=dict(bucket_duration_s=10,bucket_complete=1,p95_latency_ms=160,terminal_count=100)
    for name,ms in [
        ('slow',[g,b,bad(1400,80,.95,40),bad(1000,55,.94,30),bad(800,35,.91,10),bad(500,15,.85,2),g,g,g]),
        ('flap',[g,b,g,g,b,g,b,g,g,g]),
        ('demand-gap',[g,b,g,low,low,g,g,g]),
        ('partial-loss',[g,b,g,partial,partial,g,g,g]),
        ('recurrence-within',[g,b,g,g,g,g,b,g,g,g]),
        ('recurrence-beyond',[g,b]+[g]*34+[b,g,g,g]),
        ('retention',[g,b,g,g,g])]:
        yield ('fixture',name,None,fixture(name,ms))
    yield ('fixture','late-conflict',None,[(10,10,g),(20,20,b),(30,30,g),(40,41,g),(50,50,g),(50,50,b),(60,60,g),(70,70,g),(80,80,g)])
def p95(xs):return sorted(xs)[max(0,int(.95*len(xs)+.999999)-1)]
def run():
    records=[];summary=[];times=[];reopens=[];checks=[]
    def gate(name,ok):checks.append(dict(gate=name,pass_=bool(ok)))
    with tempfile.TemporaryDirectory() as td:
        for kind,name,seed,items in cases():
            clock=[START];path=Path(td)/'journal.db'; case=[]; local=[];rejected=[]
            with DurableTemporalSession(cfg,policy,path,clock=lambda:clock[0]) as s:
                for i,(t,receipt,m) in enumerate(items):
                    clock[0]=START+timedelta(seconds=receipt)
                    ev=TrajectoryEvent(cfg.tenant_id,cfg.journey_id,cfg.version,'channel-1',f'window-{i}', 'channel_window',START+timedelta(seconds=t),clock[0],m)
                    tt=time.perf_counter_ns();out=s.ingest_temporal(ev); elapsed=(time.perf_counter_ns()-tt)/1e6
                    local.append(elapsed);a=out.temporal;d=a.to_dict()
                    row=dict(t=t,receipt=receipt,status=a.operational_verdict.status,recovery=a.recovery_trajectory.status,present=a.present_state.status,episodes=d['episode_lifecycle'],absolute=baseline(m),extended=baseline(m,True))
                    case.append(row);records.append(dict(kind=kind,case=name,seed=seed,event=ev.to_dict(),assessment=d))
                if name=='retention':
                    eid=a.episode_lifecycle[0].episode_id;clock[0]=START+timedelta(seconds=7250);a=s.assess_temporal(cfg.tenant_id,'channel-1')
                    archive=s.read_episode_records(cfg.tenant_id,'channel-1',eid)['records']
                    gate(name+'-archive',a.operational_verdict.status=='UNKNOWN' and any(r['episode']['status']=='CLOSED_CONFIRMED' for r in archive))
                    records.append(dict(kind=kind,case=name,seed=seed,read_at=7250,assessment=a.to_dict()))
                last=a.to_dict();tail=s._tail;count=s._count
            tt=time.perf_counter_ns()
            with DurableTemporalSession(cfg,policy,path,clock=lambda:clock[0]) as s:
                reopens.append((time.perf_counter_ns()-tt)/1e6)
                gate(f'{name}/{seed}:reopen',s._tail==tail and s._count==count and s.engine.assess_temporal(cfg.tenant_id,'channel-1',policy).to_dict()==last)
            with sqlite3.connect(path) as db:gate(f'{name}/{seed}:sqlite',db.execute('pragma integrity_check').fetchone()[0]=='ok')
            active=[r for r in case if r['t']<=120] if kind=='des' else case
            onset=ONSETS.get(name.removesuffix('-masked'),0)
            def first(k,v):return next((r['t'] for r in active if r['t']>onset and r[k] in v),None)
            confirmed=first('status',('CRITICAL','DEGRADED','RELAPSE'));abs_=first('absolute',('alarm',));ext=first('extended',('alarm',))
            recovered=first('status',('RECOVERED',))
            result=dict(kind=kind,case=name,seed=seed,first_confirmed=confirmed,first_absolute=abs_,first_extended=ext,lead_absolute=abs_-confirmed if abs_ is not None and confirmed is not None else None,lead_extended=ext-confirmed if ext is not None and confirmed is not None else None,first_recovered=recovered,statuses=dict(Counter(r['status'] for r in active)),tail_status=case[-1]['status'],journal_rows=count,tail_sha=tail,sequence=[{k:r[k] for k in ('t','receipt','status','recovery','present')} for r in case])
            if kind=='des':
                if name in CONTROL:gate(f'{name}/{seed}:healthy',confirmed is None)
                elif name.endswith('-masked'):gate(f'{name}/{seed}:no-recovery-during-loss',all(r['status']!='RECOVERED' for r in case if 50<=r['t']<=90))
                else:gate(f'{name}/{seed}:detected',confirmed is not None and not any(r['status'] in ('CRITICAL','DEGRADED','RELAPSE') for r in active if r['t']<=onset))
            else:
                at=lambda t:next(r for r in case if r['t']==t)
                if name in ('slow','flap','demand-gap','partial-loss'):
                    expected={'slow':90,'flap':100,'demand-gap':80,'partial-loss':80}[name]
                    gate(name+':recovery',recovered==expected)
                    if name=='slow':gate(name+':decelerating',any(r['recovery']=='DECELERATING' for r in case))
                    if name in ('demand-gap','partial-loss'):gate(name+':unknown',all(at(t)['status']=='UNKNOWN' for t in (40,50)))
                if name.startswith('recurrence'):
                    t=70 if name.endswith('within') else 370
                    episodes=at(t)['episodes'];linked=any(e['relapse_of'] is not None for e in episodes if e['status']=='OPEN_UNCONFIRMED')
                    gate(name+':lineage',recovered==50 and linked==(name.endswith('within')) and any(e['status']=='OPEN_UNCONFIRMED' for e in episodes))
                if name=='late-conflict':gate(name+':no-recovery',all(r['status']!='RECOVERED' for r in case if r['receipt'] in (41,50)))
            result['db_bytes']=path.stat().st_size;summary.append(result);times.extend(local)
            path.unlink()
    return records,summary,checks,dict(ingest_count=len(times),ingest_p50_ms=statistics.median(times),ingest_p95_ms=p95(times),reopen_p50_ms=statistics.median(reopens),reopen_p95_ms=p95(reopens))
if __name__=='__main__':
    a,s,c,perf=run();b,z,d,_=run()
    # Byte-level reproducibility excludes wall-clock and filesystem allocation.
    strip=lambda rs:[{k:v for k,v in r.items() if k!='db_bytes'} for r in rs]
    exact=canonical(a)==canonical(b) and canonical(strip(s))==canonical(strip(z)) and c==d
    (E/'records.jsonl').write_bytes(b'\n'.join(map(canonical,a))+b'\n')
    (E/'summary.json').write_text(json.dumps(s,indent=2)+'\n')
    (E/'proof.json').write_text(json.dumps(dict(candidate='0.3.0a5',policy_hash=policy.policy_hash,config_hash=cfg.configuration_hash,runs=len(s),records=len(a),deterministic=exact,records_sha256=sha(canonical(a)),gates=c,performance_local=perf),indent=2)+'\n')
    print('runs',len(s),'records',len(a),'exact',exact,'gates',sum(g['pass_'] for g in c),'/',len(c),'performance',perf)
    for g in c:
        if not g['pass_']:print('FAIL',g['gate'])
    for q in s:print(q['case'],q['seed'],q['first_confirmed'],q['first_absolute'],q['first_extended'],q['first_recovered'],q['statuses'])
