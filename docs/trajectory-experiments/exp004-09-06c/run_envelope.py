"""Independent arrival clock and bounded handoff over the unchanged v3 journal."""
import argparse,gzip,json,os,platform,tempfile
from collections import Counter
from pathlib import Path
from threading import Event,Thread,BoundedSemaphore,Lock
from time import monotonic_ns,process_time_ns,sleep
import sys
ROOT=Path(__file__).resolve().parent
sys.path.insert(0,str(ROOT.parent/'exp004-09-06b'))
from run_sustained import inputs,references,call,canonical,sha,HEALTHY,DurableAdmission,percentiles,scheduled,WINDOWS
from paced_ingress import wait_until
HANDOFF=2
LATE_NS=20_000_000
STALL_TICK=24
SCENARIOS=('nominal','progressive')

def phase(i):return 'baseline' if i<4 else 'overload' if i<10 else 'reduced'

def plan(fixture,tick_ns):
    slots=[];groups=[]
    for i,(end,packets) in enumerate(fixture[1]):
        for off in range(6):
            tick=i*6+off;group=[]
            batch=scheduled('paced8' if phase(i)=='overload' else 'paced2',off,packets)
            for j,packet in enumerate(batch):
                due=tick*tick_ns+tick_ns//10+j*(tick_ns*6//10)//len(batch)
                group.append(len(slots));slots.append((tick,j,due,packet))
            groups.append(group)
    return slots,groups

class ArrivalClock:
    def __init__(self,slots,origin):
        self.slots=slots;self.origin=origin;self.tokens=BoundedSemaphore(HANDOFF)
        self.ready=[Event() for _ in slots];self.observed=[None]*len(slots)
        self.cancel=Event();self.lock=Lock();self.pending=0;self.peak=0;self.error=None
        self.thread=Thread(target=self.run,daemon=True)
    def run(self):
        try:
            for i,(_,_,due,_) in enumerate(self.slots):
                while not self.cancel.is_set():
                    left=self.origin+due-monotonic_ns()
                    if left<=0:break
                    self.cancel.wait(left/1e9)
                if self.cancel.is_set():return
                with self.lock:
                    arrived=monotonic_ns()-self.origin
                    accepted=self.tokens.acquire(blocking=False)
                    if accepted:self.pending+=1;self.peak=max(self.peak,self.pending)
                    self.observed[i]=(arrived,accepted,self.pending)
                self.ready[i].set()
        except BaseException as exc:self.error=exc;self.cancel.set()
    def take(self,i):
        if not self.ready[i].wait(10):raise RuntimeError('unaccounted_slot')
        with self.lock:
            a,accepted,depth=self.observed[i]
            if accepted:self.pending-=1;self.tokens.release()
            return a,accepted,depth,monotonic_ns()-self.origin
    def close(self):
        self.cancel.set();self.thread.join(5)
        if self.thread.is_alive() or self.error:raise RuntimeError('arrival_clock_failed') from self.error

def rss_bytes():
    try:
        for line in Path('/proc/self/status').read_text().splitlines():
            if line.startswith('VmRSS:'):return int(line.split()[1])*1024
    except OSError:pass
    return None

def window_check(row,slots,groups,ref,tick_ns):
    i=row['index'];s=row['seal']['result'];c=s['counts'];attempts=row['attempts']
    assert row['phase']==phase(i) and len(row['ticks'])==6
    assert [a['id'] for a in attempts]==[k for g in groups[i*6:i*6+6] for k in g]
    # Canonical Counter snapshots omit zero-valued keys (including accepted).
    # Keep the accounting strict by checking independent durable receipt outcomes.
    accepted=c.get('accepted',0);rejected=c.get('rejected',0)
    assert len(attempts)==c['offered']==accepted+rejected
    assert accepted==c.get('forwarded',0)+c.get('expired',0) and c['pending']==c['pending_bytes']==0
    assert sum(a['receipt']['result']=='ACCEPTED' for a in attempts)==accepted
    assert sum(a['receipt']['result']!='ACCEPTED' for a in attempts)==rejected
    assert len({a['receipt']['request_id'] for a in attempts})==len(attempts)
    for a in attempts:
        tick,j,due,p=slots[a['id']]
        assert a['tick']==tick and a['due_ns']==due and a['payload_sha256']==sha(p[2])
        assert due<=a['arrived_ns']<=a['taken_ns']<=a['committed_ns']
        assert 0<=a['depth']<=HANDOFF
        if a['outer_overflow']:assert a['receipt']['result']=='INVALID'
    for off,t in enumerate(row['ticks']):
        assert t['tick']==i*6+off and t['due_ns']==t['tick']*tick_ns
        assert t['due_ns']<=t['open_ns']<=t['sealed_ns']
        for a in attempts:
            if a['tick']==t['tick']:assert t['open_ns']<=a['taken_ns']<=a['committed_ns']<=t['sealed_ns']
    assert s['peak_packets']<=4 and s['peak_pending_bytes']<=65536
    if s['visibility']=='DEGRADED':assert s['delivery_verdict'] not in HEALTHY
    if s['source_verdict']=='CRITICAL':assert s['delivery_verdict']=='CRITICAL'
    if ref['source_verdict']=='CRITICAL' and s['delivery_verdict']!='CRITICAL':assert s['visibility']=='DEGRADED'
    if any(a['outer_overflow'] for a in attempts):assert s['visibility']=='DEGRADED' and s['ingress_loss']
    assert s['external_published_at'] is None

def execute(scenario,tick_ns,path):
    fixture=inputs(scenario);refs=references();slots,groups=plan(fixture,tick_ns);rows=[]
    with DurableAdmission(path,windows=WINDOWS) as j:
        call(j,'bootstrap',fixture[0]);origin=monotonic_ns();cpu=process_time_ns();clock=ArrivalClock(slots,origin);clock.thread.start()
        try:
            for i,(end,_) in enumerate(fixture[1]):
                call(j,'begin',end);attempts=[];ticks=[]
                for off in range(6):
                    t=i*6+off;due=t*tick_ns
                    wait_until(origin+due);call(j,'open_tick',end+off);opened=monotonic_ns()-origin
                    if t==STALL_TICK:wait_until(origin+due+tick_ns*7//10)
                    for k in groups[t]:
                        _,_,slot_due,p=slots[k];arrived,accepted,depth,taken=clock.take(k)
                        receipt=call(j,'offer',p[0],end,p[2],epoch=p[1]) if accepted else call(j,'offer',None,end,b'')
                        attempts.append(dict(id=k,tick=t,due_ns=slot_due,arrived_ns=arrived,taken_ns=taken,committed_ns=monotonic_ns()-origin,
                            depth=depth,outer_overflow=not accepted,payload_sha256=sha(p[2]),receipt=receipt))
                    seal=call(j,'finish_tick',2);ticks.append(dict(tick=t,due_ns=due,open_ns=opened,sealed_ns=monotonic_ns()-origin))
                row=dict(scenario=scenario,index=i,end=end,phase=phase(i),attempts=attempts,ticks=ticks,seal=seal,
                    process_cpu_ns=process_time_ns()-cpu,rss_bytes=rss_bytes(),journal_bytes=path.stat().st_size)
                window_check(row,slots,groups,refs[scenario,end],tick_ns);rows.append(row)
            wait_until(origin+96*tick_ns);duration=monotonic_ns()-origin
            assert clock.pending==0 and all(x is not None for x in clock.observed) and clock.peak<=HANDOFF
        finally:clock.close()
        anchor=j.anchor();frames=j.frames();envelopes=j.envelopes()
    with DurableAdmission(path,windows=WINDOWS,expected_anchor=anchor) as j:assert j.frames()==frames and j.envelopes()==envelopes
    return rows,duration,clock.peak

def replay(rows,tick_ns,path):
    scenario=rows[0]['scenario'];fixture=inputs(scenario);refs=references();slots,groups=plan(fixture,tick_ns)
    with DurableAdmission(path,windows=WINDOWS) as j:
        call(j,'bootstrap',fixture[0])
        for i,row in enumerate(rows):
            end=fixture[1][i][0];assert row['index']==i and row['end']==end and row['scenario']==scenario
            window_check(row,slots,groups,refs[scenario,end],tick_ns);call(j,'begin',end)
            for off in range(6):
                call(j,'open_tick',end+off)
                for a in (x for x in row['attempts'] if x['tick']==i*6+off):
                    p=slots[a['id']][3]
                    r=call(j,'offer',None,end,b'') if a['outer_overflow'] else call(j,'offer',p[0],end,p[2],epoch=p[1])
                    assert r==a['receipt']
                seal=call(j,'finish_tick',2)
            assert seal==row['seal']
        anchor=j.anchor();frames=j.frames();envelopes=j.envelopes()
    with DurableAdmission(path,windows=WINDOWS,expected_anchor=anchor) as j:assert j.frames()==frames and j.envelopes()==envelopes

def summarize(rows,tick_ns,duration,peak):
    result={}
    for name in ('baseline','overload','reduced'):
        group=[r for r in rows if r['phase']==name];a=[a for r in group for a in r['attempts']];ticks=[t for r in group for t in r['ticks']]
        c=Counter()
        for r in group:
            s=r['seal']['result'];c.update({k:s['counts'].get(k,0) for k in ('offered','accepted','rejected','forwarded','expired')})
            c['degraded']+=s['visibility']=='DEGRADED';c['critical']+=s['delivery_verdict']=='CRITICAL'
        late=sum(x['arrived_ns']-x['due_ns']>LATE_NS for x in a);miss=sum(t['sealed_ns']>t['due_ns']+tick_ns for t in ticks)
        start=ticks[0]['due_ns'];planned=len(ticks)*tick_ns;elapsed=max(start+planned,ticks[-1]['sealed_ns'])-start
        assert c['offered']==len(a) and c['offered']==c['accepted']+c['rejected'] and c['accepted']==c['forwarded']+c['expired']
        result[name]=dict(c,windows=len(group),outer_overflow=sum(x['outer_overflow'] for x in a),late_arrivals=late,late_ticks=miss,
            target_offers_s=round(len(a)*1e9/planned,3),observed_offers_s=round(len(a)*1e9/elapsed,3),
            observation_span_ns=elapsed,pace_met=late==miss==0,loss_free=c['rejected']==c['expired']==0,
            receipt=percentiles([x['committed_ns']-x['arrived_ns'] for x in a]),
            decision_from_final_tick_due=percentiles([r['ticks'][-1]['sealed_ns']-r['ticks'][-1]['due_ns'] for r in group]))
    assert duration>=96*tick_ns and peak<=HANDOFF
    return dict(phases=result,planned_ns=96*tick_ns,duration_ns=duration,peak_handoff=peak,physical_deadline_verified=False,
        total_pace_met=duration<=96*tick_ns+LATE_NS and all(p['pace_met'] for p in result.values()),
        process_cpu_ns=rows[-1]['process_cpu_ns'],rss_samples_bytes=[r['rss_bytes'] for r in rows],journal_final_bytes=rows[-1]['journal_bytes'])

def run(out,seconds,scenario):
    tick_ns=int(seconds*1e9/96)
    with tempfile.TemporaryDirectory() as tmp:
        rows,duration,peak=execute(scenario,tick_ns,Path(tmp)/'live.sqlite')
        replay(rows,tick_ns,Path(tmp)/'replay.sqlite')
    summary=dict(schema=1,scenario=scenario,tick_ns=tick_ns,passed=True,records=len(rows),environment=dict(system=platform.system(),python=platform.python_version()),**summarize(rows,tick_ns,duration,peak))
    out.mkdir(parents=True,exist_ok=True);(out/'summary.json').write_bytes(canonical(summary)+b'\n')
    (out/'records.jsonl.gz').write_bytes(gzip.compress(b''.join(canonical(r)+b'\n' for r in rows),mtime=0));print(json.dumps(summary))

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--output',type=Path,required=True);p.add_argument('--seconds',type=float,choices=(9.6,60,300,900,3600),default=60)
    p.add_argument('--scenario',choices=SCENARIOS,default='progressive');a=p.parse_args();run(a.output,a.seconds,a.scenario)
