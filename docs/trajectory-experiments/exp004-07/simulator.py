"""Deterministic, discrete-event card authorization simulation. No SDK, network or real card data."""
from collections import deque, Counter
from dataclasses import dataclass, field
from hashlib import sha256
from heapq import heappush, heappop
from math import ceil

WINDOW_MS=10_000
HORIZON_MS=160_000
ARRIVAL_END_MS=120_000
WORKERS=12
QUEUE_CAPACITY=200
TIMEOUT_MS=500
BACKOFF_MS=150

SCENARIOS=("nominal","legitimate_peak","progressive","abrupt","short_oscillation","business_decline_shift","progressive_no_retry")
ONSETS={"progressive":30,"abrupt":40,"progressive_no_retry":30}
CONTROL={"nominal","legitimate_peak","short_oscillation","business_decline_shift"}

def deterministic_fraction(seed,*parts):
    b=sha256(("|".join(map(str,(seed,*parts)))).encode()).digest()
    return int.from_bytes(b[:8],"big")/2**64

def service_ms(scenario,t,seed,tx,attempt):
    s=t/1000
    nominal=120
    if scenario in ("progressive","progressive_no_retry") and 30<=s<75:
        nominal=120+int((min(s,65)-30)/35*1380)
    elif scenario=="abrupt" and 40<=s<65:
        nominal=1500
    elif scenario=="short_oscillation" and 50<=s<53:
        nominal=350
    return int(nominal*(.9+.2*deterministic_fraction(seed,tx,attempt,"service")))

def arrival_schedule(scenario,seed):
    out=[]
    for sec in range(120):
        n=(20 if 40<=sec<80 else 5) if scenario=="legitimate_peak" else 10
        for i in range(n):
            t=sec*1000+int((i+.1+.8*deterministic_fraction(seed,sec,i,"arrival"))*1000/n)
            out.append(t)
    assert len(out)==1200
    return out

@dataclass
class Attempt:
    tx:int
    index:int
    submitted:int
    resolved:bool=False
    started:int|None=None

@dataclass
class Transaction:
    arrived:int
    outcome:str|None=None
    attempts:int=0
    completed:int|None=None

class Simulator:
    def __init__(self,scenario,seed):
        if scenario not in SCENARIOS: raise ValueError("unknown scenario")
        self.scenario=scenario;self.seed=seed
        self.max_attempts=1 if scenario=="progressive_no_retry" else 3
        self.heap=[];self.serial=0;self.now=0
        self.transactions={};self.attempts={};self.queue=deque();self.busy=0
        self.events=[];self.attempt_log=[];self.windows=[]
        self.counters=Counter();self.latencies=[]
        self.busy_area=0;self.queue_area=0;self.max_queue=0;self.max_busy=0
        self.total=Counter();self.max_seen_queue=0;self.max_seen_busy=0;self.last_worker_completion=0
        for tx,t in enumerate(arrival_schedule(scenario,seed)):self.schedule(t,2,"arrival",tx)
        for t in range(WINDOW_MS,HORIZON_MS+1,WINDOW_MS):self.schedule(t,0,"window",None)

    def schedule(self,t,priority,kind,data):
        self.serial+=1;heappush(self.heap,(t,priority,self.serial,kind,data))
    def count(self,key,n=1):
        self.counters[key]+=n;self.total[key]+=n
    def emit(self,tx,step,t,outcome=None):
        self.events.append(dict(tx=tx,step=step,t_ms=t,outcome=outcome))
    def log(self,key,kind):
        self.attempt_log.append(dict(t_ms=self.now,tx=key[0],attempt=key[1],kind=kind))
    def mark(self):
        self.max_queue=max(self.max_queue,len(self.queue));self.max_busy=max(self.max_busy,self.busy)
        self.max_seen_queue=max(self.max_seen_queue,len(self.queue));self.max_seen_busy=max(self.max_seen_busy,self.busy)
        assert self.busy<=WORKERS and len(self.queue)<=QUEUE_CAPACITY

    def start(self,key):
        a=self.attempts[key];a.started=self.now;self.busy+=1;self.count("worker_starts");self.log(key,"worker_start")
        self.schedule(self.now+service_ms(self.scenario,self.now,self.seed,*key),1,"complete",key);self.mark()
    def submit(self,tx):
        tr=self.transactions[tx]
        if tr.outcome is not None:return
        tr.attempts+=1;key=(tx,tr.attempts)
        a=Attempt(tx,tr.attempts,self.now);self.attempts[key]=a
        self.count("attempts");self.log(key,"submitted")
        if a.index>1:self.count("retries")
        if self.busy<WORKERS:self.start(key)
        elif len(self.queue)<QUEUE_CAPACITY:
            self.queue.append(key);self.log(key,"queued");self.mark()
        else:
            self.count("queue_rejected");self.log(key,"queue_rejected")
            self.resolve_failure(key,"rejected");return
        self.schedule(self.now+TIMEOUT_MS,3,"timeout",key)

    def resolve_failure(self,key,kind):
        a=self.attempts[key]
        if a.resolved:return
        a.resolved=True;self.count("resolved_attempts")
        if kind=="timeout":self.count("timeouts");self.log(key,"timeout")
        tr=self.transactions[a.tx]
        if tr.outcome is not None:return
        if tr.attempts<self.max_attempts:self.schedule(self.now+BACKOFF_MS,2,"retry",a.tx)
        else:self.finish(a.tx,"technical_failure")
    def finish(self,tx,outcome):
        tr=self.transactions[tx]
        assert tr.outcome is None
        tr.outcome=outcome;tr.completed=self.now
        self.count("terminal");self.count(outcome)
        self.latencies.append(self.now-tr.arrived)
        if outcome=="technical_failure":self.emit(tx,"technical_response",self.now,outcome)
        else:
            self.emit(tx,"authorization",self.now,outcome)
            self.emit(tx,"response",self.now+1,outcome)

    def snapshot(self):
        c=self.counters
        def ratio(a,b):return a/b if b else None
        sorted_lat=sorted(self.latencies)
        row=dict(t_s=self.now/1000,arrivals=c["arrivals"],attempts=c["attempts"],retries=c["retries"],
           resolved_attempts=c["resolved_attempts"],timeouts=c["timeouts"],queue_rejected=c["queue_rejected"],
           terminal=c["terminal"],approved=c["approved"],business_decline=c["business_decline"],technical_failure=c["technical_failure"],
           queue_lag=len(self.queue),queue_peak=self.max_queue,queue_mean=self.queue_area/WINDOW_MS,
           worker_occupancy=self.busy_area/(WINDOW_MS*WORKERS),worker_occupancy_peak=self.max_busy/WORKERS,
           p95_latency_ms=sorted_lat[ceil(.95*len(sorted_lat))-1] if sorted_lat else None,
           retry_rate=ratio(c["retries"],c["attempts"]),timeout_rate=ratio(c["timeouts"],c["resolved_attempts"]),
           technical_decline_rate=ratio(c["technical_failure"],c["terminal"]),
           internal_work_per_arrival=ratio(c["attempts"],c["arrivals"]))
        self.windows.append(row)
        self.counters=Counter();self.latencies=[];self.busy_area=0;self.queue_area=0
        self.max_queue=len(self.queue);self.max_busy=self.busy

    def run(self):
        while self.heap:
            t,_,_,kind,data=heappop(self.heap)
            self.busy_area+=self.busy*(t-self.now);self.queue_area+=len(self.queue)*(t-self.now);self.now=t
            if kind=="window":self.snapshot()
            elif kind=="arrival":
                self.transactions[data]=Transaction(t);self.count("arrivals")
                self.emit(data,"receipt",t);self.emit(data,"validation",t+10);self.emit(data,"fraud_check",t+20)
                self.emit(data,"limit_lookup",t+30);self.schedule(t+30,2,"submit",data)
            elif kind in ("submit","retry"):self.submit(data)
            elif kind=="timeout":self.resolve_failure(data,"timeout")
            elif kind=="complete":
                a=self.attempts[data];self.busy-=1;self.last_worker_completion=self.now;self.count("worker_completions");self.log(data,"worker_complete")
                if not a.resolved:
                    a.resolved=True;self.count("resolved_attempts")
                    if self.transactions[a.tx].outcome is None:
                        decline_p=.65 if self.scenario=="business_decline_shift" and 40_000<=self.transactions[a.tx].arrived<80_000 else .08
                        outcome="business_decline" if deterministic_fraction(self.seed,a.tx,"business")<decline_p else "approved"
                        self.finish(a.tx,outcome)
                else:self.count("late_worker_completions")
                if self.queue:self.start(self.queue.popleft())
            self.mark()
        assert len(self.transactions)==1200 and all(t.outcome is not None for t in self.transactions.values())
        assert self.total["attempts"]==sum(t.attempts for t in self.transactions.values())
        assert self.total["attempts"]==self.total["worker_completions"]+self.total["queue_rejected"]
        assert self.total["resolved_attempts"]==self.total["attempts"]
        assert self.busy==0 and not self.queue
        assert self.total["terminal"]==self.total["approved"]+self.total["business_decline"]+self.total["technical_failure"]
        return dict(scenario=self.scenario,seed=self.seed,events=sorted(self.events,key=lambda e:(e["t_ms"],e["tx"],e["step"])),
           attempt_log=self.attempt_log,windows=self.windows,totals=dict(self.total),max_queue=self.max_seen_queue,max_busy=self.max_seen_busy,
           amplification=self.total["attempts"]/1200,all_work_drained_s=self.last_worker_completion/1000)
