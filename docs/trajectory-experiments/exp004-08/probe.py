import sys,subprocess,tempfile,json,time,statistics,hashlib,concurrent.futures
from pathlib import Path
from datetime import datetime,timedelta,timezone
from collections import Counter
from bridge import PREV,ROOT
from adapter import canonical,payload,CHANNELS,attrs
from correlation import read_context,correlate,SCOPE,SERVICE
from sli import evaluate,advisory
from arkhe_trajectory import DurableTemporalSession
from host import config
import http.client,sqlite3
START=datetime(2026,12,16,tzinfo=timezone.utc)
EPOCH=datetime(1970,1,1,tzinfo=timezone.utc)
CFG,POLICY=config()
GOOD=dict(bucket_duration_s=10,bucket_complete=1,p95_latency_ms=160,terminal_count=100,timeout_rate=0,resolved_attempt_count=100,timeout_count=0,technical_decline_rate=0,technical_failure_count=0,queue_lag=0,worker_occupancy=.1,occupancy_coverage=1,retry_rate=0,attempt_count=100,retry_count=0,arrival_count=100)
def ns(t):return (t-EPOCH)//timedelta(microseconds=1)*1000
def context_payload(ch,t,tid,sid,kind,code='request_completed'):
    n=ns(t);resource={'attributes':attrs({'service.name':SERVICE,'arkhe.channel':ch})}
    if kind=='span':return {'resourceSpans':[{'resource':resource,'scopeSpans':[{'scope':SCOPE,'spans':[{'traceId':tid,'spanId':sid,'name':'authorization','startTimeUnixNano':str(n-500_000_000),'endTimeUnixNano':str(n),'status':{'code':1},'kind':2}]}]}]}
    return {'resourceLogs':[{'resource':resource,'scopeLogs':[{'scope':SCOPE,'logRecords':[{'traceId':tid,'spanId':sid,'timeUnixNano':str(n-100_000_000),'severityNumber':9,'body':{'stringValue':code}}]}]}]}
def start(db,ctx,limit=1000):
    p=subprocess.Popen([sys.executable,str(ROOT/'bridge.py'),str(db),str(ctx),str(limit)],stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
    line=p.stdout.readline()
    if not line:raise RuntimeError(p.stderr.read())
    return p,int(line.strip())
def stop(p):
    p.terminate();p.wait(timeout=10)
    if (err:=p.stderr.read()):print(err,file=sys.stderr)
def post(port,path,data):
    start=time.perf_counter_ns();c=http.client.HTTPConnection('127.0.0.1',port,timeout=15)
    try:
        c.request('POST',path,canonical(data),{'Content-Type':'application/json'});r=c.getresponse();r.read();return r.status,(time.perf_counter_ns()-start)/1e6
    finally:c.close()
def rows(db):
    with sqlite3.connect(db) as c:
        assert c.execute('pragma integrity_check').fetchone()==('ok',)
        return [json.loads(r[0]) for r in c.execute('select record from ledger order by seq')]
def quantile(xs,p):return sorted(xs)[max(0,int(len(xs)*p+.999999)-1)]
def main():
    checks=[];output={};records=[];contexts=[]
    def gate(name,ok):checks.append(dict(name=name,passed=bool(ok)))
    with tempfile.TemporaryDirectory() as td:
        root=Path(td);db=root/'main.db';ctx=root/'context.db';p,port=start(db,ctx,5)
        t=START+timedelta(seconds=10);tid='1'*32;sid='2'*16
        log=context_payload('channel-1',t,tid,sid,'log');span=context_payload('channel-1',t,tid,sid,'span')
        try:
            gate('metric_ack',post(port,'/v1/metrics',payload('channel-1',t,GOOD))[0]==200)
            gate('log_before_span',post(port,'/v1/logs',log)[0]==200)
            first=read_context(ctx);gate('unmatched_before_span',len(correlate(first,'channel-1',ns(t)-10**10,ns(t),1)['links'])==0)
            gate('span_ack',post(port,'/v1/traces',span)[0]==200)
            gate('span_duplicate_ack',post(port,'/v1/traces',span)[0]==200)
            gate('log_duplicate_ack',post(port,'/v1/logs',log)[0]==200)
            conflict=context_payload('channel-1',t,tid,sid,'span');conflict['resourceSpans'][0]['scopeSpans'][0]['spans'][0]['name']='network'
            gate('span_conflict_409',post(port,'/v1/traces',conflict)[0]==409)
            gate('cross_channel_log_ack',post(port,'/v1/logs',context_payload('channel-2',t,tid,sid,'log'))[0]==200)
            gate('other_span_log_ack',post(port,'/v1/logs',context_payload('channel-1',t,tid,'3'*16,'log'))[0]==200)
            outside=context_payload('channel-1',t,tid,sid,'log','retry_scheduled');outside['resourceLogs'][0]['scopeLogs'][0]['logRecords'][0]['timeUnixNano']=str(ns(t)-600_000_000)
            gate('outside_span_log_ack',post(port,'/v1/logs',outside)[0]==200)
            gate('bounded_context_503',post(port,'/v1/traces',context_payload('channel-1',t,'4'*32,sid,'span'))[0]==503)
            invalid=context_payload('channel-1',t,'0'*32,sid,'span');gate('invalid_id_rejected',post(port,'/v1/traces',invalid)[0]==400)
            invalid=context_payload('channel-1',t,tid,sid,'log','customer-data');gate('free_text_rejected',post(port,'/v1/logs',invalid)[0]==400)
            # 30 complete windows, 2 technical failures out of 100 each for channel1.
            bad=dict(GOOD,p95_latency_ms=160,technical_failure_count=2,technical_decline_rate=.02)
            for i in range(2,32):
                tt=START+timedelta(seconds=i*10)
                assert post(port,'/v1/metrics',payload('channel-1',tt,bad))[0]==200
                assert post(port,'/v1/metrics',payload('channel-2',tt,GOOD))[0]==200
            gate('metric_duplicate_ack',post(port,'/v1/metrics',payload('channel-1',tt,bad))[0]==200)
        finally:stop(p)
        cc=read_context(ctx);rr=rows(db);records+=rr;contexts+=cc
        output['correlation']=correlate(cc,'channel-1',ns(t)-10**10,ns(t),5)
        gate('dedup_and_capacity',len(cc)==5)
        gate('exact_join_only',len(output['correlation']['links'])==1 and len(output['correlation']['unmatched_log_seq'])==2)
        gate('cross_channel_no_link',not correlate(cc,'channel-2',ns(t)-10**10,ns(t),5)['links'])
        gate('cutoff_no_lookahead',not correlate(cc,'channel-1',ns(t)-10**10,ns(t),1)['links'])
        gate('context_not_in_sdk_metric_dimensions',all(not r['payload']['dimensions'] for r in rr))
        gate('no_context_write_added_to_metric_journal',len(rr)==62)
        with DurableTemporalSession(CFG,POLICY,db) as s:gate('journal_replay',s._count==len(rr))
        short=evaluate(rr,'channel-1',tt,60);long=evaluate(rr,'channel-1',tt,300)
        good=evaluate(rr,'channel-2',tt,300)
        output['sli']={'short':short,'long':long,'good':good,'advisory':advisory(short,long)}
        gate('weighted_technical_success',long['terminal_count']==3000 and long['technical_failures']==60 and long['technical_success']==.98)
        gate('burn_rate_20',short['burn_rate']==20 and long['burn_rate']==20 and advisory(short,long)=='BURN_ADVISORY')
        gate('healthy_zero_burn',good['technical_success']==1 and good['burn_rate']==0 and advisory(good,good)=='NO_BURN_ADVISORY')
        gate('missing_window_unknown',evaluate(rr,'channel-2',tt+timedelta(seconds=10),300)['status']=='UNKNOWN')
        import copy
        altered=copy.deepcopy(rr[-1]);altered['payload']['metrics']['technical_failure_count']=3
        gate('conflict_unknown',evaluate(rr+[altered],'channel-1',tt,300)['status']=='UNKNOWN')
        gate('insufficient_volume_unknown',evaluate(rr,'channel-1',tt,60,min_terminals=1000)['status']=='UNKNOWN')
        gate('unknown_no_advisory',advisory(short,evaluate(rr,'channel-2',tt+timedelta(seconds=10),300))=='UNKNOWN')
        p,port=start(db,ctx,5)
        try:gate('restart_duplicate_ack',post(port,'/v1/logs',log)[0]==200)
        finally:stop(p)
        gate('restart_context_unchanged',read_context(ctx)==cc)
        # 30s paced local ramp, 3 stages at 12/24/48 planned mixed POST/s.
        db=root/'ramp.db';ctx=root/'ramp-context.db';p,port=start(db,ctx,1000)
        phase_results=[];seq=0
        try:
            with concurrent.futures.ThreadPoolExecutor(max_workers=4) as ex:
                for frequency in (1,2,4):
                    phase_start=time.monotonic();lat=[];counts=Counter();groups=0
                    for j in range(10*frequency):
                        due=phase_start+j/frequency;time.sleep(max(0,due-time.monotonic()))
                        seq+=1;tt=START+timedelta(seconds=seq*10)
                        def send(ch):
                            i=CHANNELS.index(ch)+1;tid=f'{seq*10+i:032x}';sid=f'{i:016x}'
                            return [post(port,'/v1/metrics',payload(ch,tt,GOOD)),post(port,'/v1/traces',context_payload(ch,tt,tid,sid,'span')),post(port,'/v1/logs',context_payload(ch,tt,tid,sid,'log'))]
                        for arr in ex.map(send,CHANNELS):
                            for status,ms in arr:counts[status]+=1;lat.append(ms)
                        groups+=1
                    time.sleep(max(0,phase_start+10-time.monotonic()))
                    elapsed=time.monotonic()-phase_start
                    phase_results.append(dict(target_post_s=12*frequency,requests=len(lat),seconds=elapsed,actual_post_s=len(lat)/elapsed,p50_ms=statistics.median(lat),p95_ms=quantile(lat,.95),max_ms=max(lat),codes=dict(counts)))
        finally:stop(p)
        rr=rows(db);cc=read_context(ctx);records+=rr;contexts+=cc
        gate('ramp_all_840_ack',sum(q['codes'].get(200,0) for q in phase_results)==840 and sum(q['requests'] for q in phase_results)==840)
        gate('ramp_280_metric_560_context',len(rr)==280 and len(cc)==560)
        gate('ramp_isolation_nominal',all(r['assessment']['temporal']['operational_verdict']['status']=='NOMINAL' for r in rr))
        with DurableTemporalSession(CFG,POLICY,db) as s:gate('ramp_reopen',s._count==280)
        output['ramp']=phase_results
    output.update(gates=checks,passed=sum(g['passed'] for g in checks),total=len(checks),metric_rows=len(records),context_rows=len(contexts),policy_hash=POLICY.policy_hash,config_hash=CFG.configuration_hash)
    E=ROOT/'evidence';(E/'proof.json').write_text(json.dumps(output,indent=2)+'\n');(E/'metric-records.jsonl').write_bytes(b'\n'.join(map(canonical,records))+b'\n');(E/'context-records.jsonl').write_bytes(b'\n'.join(map(canonical,contexts))+b'\n')
    print(json.dumps(output,indent=2))
if __name__=='__main__':main()
