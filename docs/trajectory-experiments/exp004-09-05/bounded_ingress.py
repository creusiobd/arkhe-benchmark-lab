"""Deterministic single-window bounded admission; no external publisher or durable queue."""
from collections import deque,Counter
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parent.parent/'exp004-09-04b'))
from sealed_journal import SealedJournal,canonical,sha,GRACE,SOURCES
from durable_watermark import MAX_BYTES,JournalError

MAX_PACKETS=4
MAX_PENDING_BYTES=65536
MAX_SERVICE_PER_TICK=2
HEALTHY={'NOMINAL','RECOVERED','RECOVERY_IN_PROGRESS'}

class IngressError(RuntimeError):pass

def require(ok,message):
    if not ok:raise IngressError(message)

class BoundedIngress:
    """Nonblocking virtual FIFO, one active window, explicit deadline control.

    Arrival is not SDK receipt. Pending byte limit is raw payload bytes, not RSS.
    Outcome digest/counters are local experimental evidence, not a durable outbox.
    On failure, poison session; no partial decision may be returned as committed.
    """
    def __init__(self,journal,*,max_packets=MAX_PACKETS,max_pending_bytes=MAX_PENDING_BYTES):
        require(type(max_packets) is int and 1<=max_packets<=MAX_PACKETS,'packet_limit')
        require(type(max_pending_bytes) is int and 1<=max_pending_bytes<=MAX_PENDING_BYTES,'byte_limit')
        self.journal=journal;self.max_packets=max_packets;self.max_pending_bytes=max_pending_bytes
        self.active=False;self.poisoned=False;self.queue=deque();self.pending_bytes=0
        self.last_loss_end=None
    def _guard(self):require(not self.poisoned and not self.journal.poisoned and not self.journal.closed,'session_unavailable')
    def begin(self,end):
        self._guard();require(not self.active and not self.queue and self.pending_bytes==0,'active_window')
        require(type(end) is int and end==self.journal.watermark+10 and end<=self.journal.windows*10,'window_order')
        self.end=end;self.now=end-1;self.active=True;self.tick_open=False
        self.count=Counter();self.wait=[0]*(GRACE+1);self.peak_packets=0;self.peak_bytes=0
        self.trace=sha(canonical(dict(end=end,max_packets=self.max_packets,max_pending_bytes=self.max_pending_bytes,service=MAX_SERVICE_PER_TICK)))
    def _trace(self,record):self.trace=sha(canonical([self.trace,record]))
    def _check(self):
        require(0<=len(self.queue)<=self.max_packets and 0<=self.pending_bytes<=self.max_pending_bytes,'queue_bounds')
        require(self.pending_bytes==sum(len(x[3]) for x in self.queue),'byte_accounting')
        require(self.count['offered']==self.count['accepted']+self.count['rejected'],'offer_accounting')
        require(self.count['accepted']==self.count['forwarded']+self.count['expired']+len(self.queue),'queue_accounting')
    def open_tick(self,now):
        self._guard();require(self.active and not self.tick_open and type(now) is int and now==self.now+1 and now<=self.end+GRACE,'tick_order')
        self.now=now;self.tick_open=True
    def offer(self,source,end,raw,*,epoch=None):
        self._guard();require(self.active and self.tick_open,'offer_outside_tick')
        self.count['offered']+=1
        # Invalid cardinality is collapsed into constant reason keys; invalid bytes not hashed/copied.
        valid=(type(source) is str and source in SOURCES and type(end) is int and end==self.end
               and type(raw) is bytes and 0<len(raw)<=MAX_BYTES
               and ((source=='gauge' and epoch is None) or (source!='gauge' and type(epoch) is int and -86400<=epoch<=end)))
        digest=sha(raw) if valid else None
        if not valid:status='INVALID'
        elif len(self.queue)>=self.max_packets:status='BACKPRESSURE_ITEMS'
        elif self.pending_bytes+len(raw)>self.max_pending_bytes:status='BACKPRESSURE_BYTES'
        else:
            status='ACCEPTED';self.queue.append((source,end,epoch,raw,self.now));self.pending_bytes+=len(raw)
            self.count['accepted']+=1;self.peak_packets=max(self.peak_packets,len(self.queue));self.peak_bytes=max(self.peak_bytes,self.pending_bytes)
        if status!='ACCEPTED':self.count['rejected']+=1;self.count['reject_'+status]+=1
        self._trace(dict(kind='offer',tick=self.now,source=source if valid else None,sha256=digest,status=status));self._check()
        return status
    def finish_tick(self,budget=MAX_SERVICE_PER_TICK):
        self._guard();require(self.active and self.tick_open and type(budget) is int and 0<=budget<=MAX_SERVICE_PER_TICK,'service_budget')
        self.tick_open=False;self.count['service_slots']+=budget;self._trace(dict(kind='service',tick=self.now,budget=budget))
        try:
            for _ in range(min(budget,len(self.queue))):
                source,end,epoch,raw,arrival=self.queue.popleft();self.pending_bytes-=len(raw)
                # Never backdate SDK receipt to ingress arrival.
                r=self.journal.submit(source,end,self.now,raw,epoch=epoch);self.count['forwarded']+=1
                self.wait[self.now-arrival]+=1;self.count['journal_'+r['status']]+=1
                self._trace(dict(kind='forward',source=source,arrival=arrival,receipt=self.now,sha256=sha(raw),status=r['status']))
            self._check()
            if self.now!=self.end+GRACE:return None
            # Deadline control is not behind data queue; discard expired pending messages, never backfill later.
            while self.queue:
                source,end,epoch,raw,arrival=self.queue.popleft();self.pending_bytes-=len(raw);self.count['expired']+=1
                self._trace(dict(kind='expire',source=source,arrival=arrival,at=self.now,sha256=sha(raw)))
            self._check();self.count['pending']=len(self.queue)
            self.count['pending_bytes']=self.pending_bytes
            f=self.journal.advance(self.now)['frames'][0];require(f['end']==self.end,'seal_mismatch')
            loss=bool(self.count['rejected'] or self.count['expired']);downstream_loss=f['current_continuity']=='LOST'
            if loss or downstream_loss:self.last_loss_end=self.end
            history_loss=self.last_loss_end is not None and self.end-self.last_loss_end<300
            # Do not amend journal verdict. Distinct operational envelope is conservative on intake loss.
            output='UNKNOWN' if (loss or downstream_loss) and f['verdict'] in HEALTHY else f['verdict']
            reasons=[]
            if self.count['rejected']:reasons.append('ingress_rejected_offers')
            if self.count['expired']:reasons.append('ingress_deadline_expired')
            if downstream_loss:reasons.append('journal_continuity_lost')
            if history_loss:reasons.append('recent_visibility_loss')
            result=dict(end=self.end,trace_sha256=self.trace,counts=dict(self.count),wait_histogram=self.wait[:],peak_packets=self.peak_packets,
                peak_pending_bytes=self.peak_bytes,source_frame_sha256=sha(canonical(f)),source_assessment_sha256=f['assessment_sha256'],
                source_verdict=f['verdict'],delivery_verdict=output,ingress_loss=loss,current_visibility='DEGRADED' if loss or downstream_loss else 'CONTINUOUS',
                visibility='DEGRADED' if history_loss or f['visibility']=='DEGRADED' else 'CONTINUOUS',reasons=reasons,
                finalized_at=f['finalized_at'],journal_anchor=list(self.journal.anchor()),external_published_at=None)
            self.active=False;return result
        except BaseException:
            self.poisoned=True;raise
