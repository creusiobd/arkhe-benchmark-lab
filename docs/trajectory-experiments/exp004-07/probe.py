import concurrent.futures,hashlib,http.client,json,os,sqlite3,statistics,subprocess,sys,tempfile,time
from pathlib import Path
from datetime import datetime,timedelta,timezone
from collections import Counter
from arkhe_trajectory import JourneyEngine,DurableTemporalSession
from arkhe_trajectory.journal import JournalError
from adapter import CHANNELS,UNITS,MAX_BYTES,canonical,payload,parse,event
from host import config
from simulator import Simulator,SCENARIOS
ROOT=Path(__file__).resolve().parent
START=datetime(2026,12,16,tzinfo=timezone.utc)
CFG,POLICY=config()
GOOD=dict(bucket_duration_s=10,bucket_complete=1,p95_latency_ms=160,terminal_count=100,timeout_rate=0,resolved_attempt_count=100,timeout_count=0,technical_decline_rate=0,technical_failure_count=0,queue_lag=0,worker_occupancy=.1,occupancy_coverage=1,retry_rate=0,attempt_count=100,retry_count=0,arrival_count=100)
def metrics(w):
    m=dict(bucket_duration_s=10,bucket_complete=1,arrival_count=w['arrivals'],occupancy_coverage=1)
    for k in ('p95_latency_ms','timeout_rate','retry_rate','queue_lag','technical_decline_rate','worker_occupancy','internal_work_per_arrival'):
        if w[k] is not None:m[k]=w[k]
    for k,v in {'terminal_count':'terminal','resolved_attempt_count':'resolved_attempts','timeout_count':'timeouts','technical_failure_count':'technical_failure','attempt_count':'attempts','retry_count':'retries'}.items():m[k]=w[v]
    return m
def start(db,limit=100000):
    p=subprocess.Popen([sys.executable,str(ROOT/'host.py'),str(db),str(limit)],stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
    port=int(p.stdout.readline().strip());return p,port
def stop(p):
    p.terminate();p.wait(timeout=10)
    err=p.stderr.read()
    if err:print('host stderr:',err,file=sys.stderr)
def post(port,data,ctype='application/json',path='/v1/metrics'):
    body=data if isinstance(data,bytes) else canonical(data)
    t=time.perf_counter_ns()
    c=http.client.HTTPConnection('127.0.0.1',port,timeout=15)
    try:
        c.request('POST',path,body,{'Content-Type':ctype});r=c.getresponse();r.read()
        return r.status,(time.perf_counter_ns()-t)/1e6
    finally:c.close()
def rows(db):
    with sqlite3.connect(db) as c:
        assert c.execute('pragma integrity_check').fetchone()==('ok',)
        return [json.loads(r[0]) for r in c.execute('select record from ledger order by seq')]
def p95(a):return sorted(a)[max(0,int(len(a)*.95+.999999)-1)]
def rss(p):
    try:return int(next(l.split()[1] for l in Path(f'/proc/{p.pid}/status').read_text().splitlines() if l.startswith('VmRSS:')))
    except (FileNotFoundError,StopIteration):return None
def main():
    gates=[];recorded=[];diagnosis=[];results=[]
    def gate(n,ok):gates.append({'gate':n,'pass':bool(ok)})
    def compare(db,expected):
        rec=rows(db);gate('direct_parity:'+db.stem,[r['assessment']['temporal'] for r in rec]==expected)
        recorded.extend({'case':db.stem,'record':r} for r in rec)
        with DurableTemporalSession(CFG,POLICY,db) as s:gate('reopen:'+db.stem,s._count==len(rec))
    with tempfile.TemporaryDirectory() as tmp:
        root=Path(tmp)
        # 7 fresh DES seeds/scenarios. Real HTTP transport, synthetic virtual time.
        for sc in SCENARIOS:
            sim=Simulator(sc,104).run();db=root/(sc+'.db');p,port=start(db);clock=[START];direct=JourneyEngine(CFG,clock=lambda:clock[0]);expected=[];codes=[]
            try:
                for w in sim['windows']:
                    clock[0]=START+timedelta(seconds=w['t_s']);m=metrics(w);b=payload('channel-1',clock[0],m)
                    ch,t,m2=parse(b);assert m2==m
                    direct.ingest(event(CFG,ch,t,m2,t));expected.append(direct.assess_temporal(CFG.tenant_id,ch,POLICY).to_dict())
                    codes.append(post(port,b)[0])
            finally:stop(p)
            gate('http_200:'+sc,all(c==200 for c in codes));compare(db,expected)
            results.append(dict(scenario=sc,seed=104,windows=len(codes),verdicts=dict(Counter(x['operational_verdict']['status'] for x in expected)),synthetic_technical_success=1-sim['totals'].get('technical_failure',0)/sim['totals']['terminal']))
        # Explain UNKNOWN in the exact 004.06 legitimate-peak seeds, without tuning.
        for seed in (101,102,103):
            sim=Simulator('legitimate_peak',seed).run();clock=[START];e=JourneyEngine(CFG,clock=lambda:clock[0])
            for w in sim['windows']:
                if w['t_s']>120:continue
                clock[0]=START+timedelta(seconds=w['t_s']);m=metrics(w);e.ingest(event(CFG,'channel-1',clock[0],m,clock[0]));a=e.assess_temporal(CFG.tenant_id,'channel-1',POLICY)
                if a.operational_verdict.status=='UNKNOWN':diagnosis.append(dict(seed=seed,t=w['t_s'],arrivals=w['arrivals'],terminal=w['terminal'],attempts=w['attempts'],resolved=w['resolved_attempts'],reasons=list(a.present_state.reasons),quality=a.present_state.evidence_quality,invalid=[dict(metric=s.metric,reason=s.reason,samples=s.sample_count) for s in a.present_state.signals if not s.valid]))
        gate('unknown_peak_reproduced',len(diagnosis)==9 and all(any(q['reason']=='insufficient_samples' for q in d['invalid']) for d in diagnosis))
        db=root/'contract.db';p,port=start(db);t=START+timedelta(seconds=10);b=payload('channel-1',t,GOOD)
        try:
            gate('nominal_ack',post(port,b)[0]==200)
            gate('duplicate_ack',post(port,b)[0]==200)
            # A second owner on the same database must not be admitted.
            try:
                with DurableTemporalSession(CFG,POLICY,db):locked=False
            except JournalError:locked=True
            gate('second_process_owner_refused',locked)
            high=payload('channel-1',t,GOOD);high['resourceMetrics'][0]['scopeMetrics'][0]['metrics'][0]['gauge']['dataPoints'][0]['attributes']=[{'key':'user_id','value':{'stringValue':'synthetic123'}}]
            gate('reject_high_cardinality',post(port,high)[0]==400)
            gate('reject_unknown_channel',post(port,payload('channel-5',t,GOOD))[0]==400)
            gate('reject_unknown_metric',post(port,dict(resourceMetrics=[]))[0]==400)
            wrong=payload('channel-1',t,GOOD);wrong['resourceMetrics'][0]['scopeMetrics'][0]['metrics'][0]['unit']='s-not-valid'
            gate('reject_wrong_unit',post(port,wrong)[0]==400)
            gate('reject_oversize',post(port,b'x'*(MAX_BYTES+1))[0]==413)
            gate('reject_bad_json',post(port,b'{bad')[0]==400)
            gate('reject_duplicate_json_field',post(port,b'{"resourceMetrics":[],"resourceMetrics":[]}')[0]==400)
            gate('reject_binary',post(port,b'x','application/x-protobuf')[0]==415)
            gate('reject_trace_endpoint',post(port,{},path='/v1/traces')[0]==404)
            gate('reject_out_of_order',post(port,payload('channel-1',START,GOOD))[0]==400)
            gate('conflicting_bucket_ack',post(port,payload('channel-1',t,dict(GOOD,p95_latency_ms=2000)))[0]==200)
            gate('partial_evidence_ack',post(port,payload('channel-2',t,{'bucket_duration_s':10,'bucket_complete':1,'p95_latency_ms':160,'terminal_count':100}))[0]==200)
        finally:stop(p)
        rr=rows(db);gate('rejections_no_journal_effect',len(rr)==4)
        gate('same_evidence_id',rr[0]['payload']['event_id']==rr[1]['payload']['event_id'])
        gate('conflict_unknown',rr[2]['assessment']['temporal']['operational_verdict']['status']=='UNKNOWN')
        gate('partial_unknown',rr[3]['assessment']['temporal']['operational_verdict']['status']=='UNKNOWN')
        recorded.extend({'case':'contract','record':r} for r in rr)
        # Restart process after ACK, validate committed state and append next virtual bucket.
        p,port=start(db)
        try:gate('restart_append_ack',post(port,payload('channel-3',t+timedelta(seconds=10),GOOD))[0]==200)
        finally:stop(p)
        gate('restart_preserves_rows',len(rows(db))==5 and rows(db)[:4]==rr)
        recorded.append({'case':'contract','record':rows(db)[-1]})
        # 4 concurrent clients, ordered virtual steps, serialized SQLite writer.
        db=root/'stress.db';p,port=start(db);lat=[];codes=[];memory=[];wall=time.perf_counter()
        try:
            with concurrent.futures.ThreadPoolExecutor(max_workers=4) as ex:
                for i in range(1,61):
                    t=START+timedelta(seconds=i*10)
                    ms=[dict(GOOD,p95_latency_ms=2000,queue_lag=100,worker_occupancy=.98) if ch=='channel-1' and 20<=i<=25 else GOOD for ch in CHANNELS]
                    out=list(ex.map(lambda pair:post(port,payload(pair[0],t,pair[1])),zip(CHANNELS,ms)))
                    codes.extend(x[0] for x in out);lat.extend(x[1] for x in out);memory.append(rss(p))
        finally:stop(p)
        elapsed=time.perf_counter()-wall;rr=rows(db);gate('stress_all_ack_persisted',len(rr)==240 and all(c==200 for c in codes))
        per={ch:Counter(r['assessment']['temporal']['operational_verdict']['status'] for r in rr if r['payload']['trajectory_id']==ch) for ch in CHANNELS}
        gate('stress_isolation',all(per[ch]=={'NOMINAL':60} for ch in CHANNELS[1:]) and per['channel-1']['CRITICAL']==6 and per['channel-1']['RECOVERED']>0)
        with DurableTemporalSession(CFG,POLICY,db) as s:gate('stress_reopen',s._count==240)
        perf=dict(requests=len(codes),elapsed_s=elapsed,observed_requests_per_s=len(codes)/elapsed,http_p50_ms=statistics.median(lat),http_p95_ms=p95(lat),http_max_ms=max(lat),rss_initial_kib=memory[0],rss_peak_observed_kib=max(x for x in memory if x is not None),db_bytes=db.stat().st_size,verdicts={k:dict(v) for k,v in per.items()})
        recorded.extend({'case':'stress','record':r} for r in rr)
        # Hard capacity reached: explicit failure, retained first committed entry.
        db=root/'capacity.db';p,port=start(db,1)
        try:
            gate('capacity_initial_ack',post(port,payload('channel-1',START+timedelta(seconds=10),GOOD))[0]==200)
            gate('capacity_503',post(port,payload('channel-1',START+timedelta(seconds=20),GOOD))[0]==503)
        finally:stop(p)
        gate('capacity_no_partial_row',len(rows(db))==1)
        recorded.extend({'case':'capacity','record':r} for r in rows(db))
    proof=dict(gates=gates,passed=sum(g['pass'] for g in gates),total=len(gates),results=results,unknown_diagnosis=diagnosis,performance=perf,records=len(recorded),policy_hash=POLICY.policy_hash,config_hash=CFG.configuration_hash,records_sha256=hashlib.sha256(canonical(recorded)).hexdigest())
    E=ROOT/'evidence';(E/'proof.json').write_text(json.dumps(proof,indent=2)+'\n');(E/'records.jsonl').write_bytes(b'\n'.join(map(canonical,recorded))+b'\n')
    print(json.dumps(proof,indent=2))
if __name__=='__main__':main()
