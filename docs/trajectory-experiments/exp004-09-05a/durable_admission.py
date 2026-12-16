"""Schema 3: one SQLite transaction for ingress state and sealed journal results.

Experimental serial virtual-clock host. No external publication or network ACK.
"""
import json,sqlite3,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parent
sys.path.insert(0,str(ROOT.parent/'exp004-09-05'))
from bounded_ingress import BoundedIngress,SealedJournal,MAX_PACKETS,MAX_PENDING_BYTES,MAX_SERVICE_PER_TICK,MAX_BYTES,SOURCES,HEALTHY
from sealed_journal import WindowProjection,JourneyEngine,CHANNEL,START,GRACE,HISTORY,MAX_WINDOWS,MAX_COMMANDS,canonical,sha,require,JournalError
from durable_watermark import b64,unb64,COUNTER_SOURCE,SHARDS
MAX_RECORD_BYTES=1024*1024
CONTROL_PER_WINDOW=1+2*(GRACE+1)

def behavior_manifest():
    """Bind every local behavior source, with platform-independent line endings."""
    import arkhe_trajectory,adapter,contract,histogram_contract,cumulative_contract,durable_watermark,sealed_temporal,sealed_journal,bounded_ingress
    sdk=Path(arkhe_trajectory.__file__).resolve().parent
    paths=[Path(m.__file__).resolve() for m in (adapter,contract,histogram_contract,cumulative_contract,durable_watermark,sealed_temporal,sealed_journal,bounded_ingress)]
    files={f'lab/{p.name}':p for p in [*paths,Path(__file__).resolve()]}
    files.update({f'sdk/{p.relative_to(sdk).as_posix()}':p for p in sdk.rglob('*.py')})
    return {k:sha(p.read_bytes().replace(b'\r\n',b'\n')) for k,p in sorted(files.items())}

def normalize_anchor(anchor):
    if anchor is None:return None
    require(type(anchor) in (tuple,list) and len(anchor)==2 and type(anchor[0]) is int and 0<=anchor[0]<=MAX_COMMANDS
            and type(anchor[1]) is str and len(anchor[1])==64 and all(c in '0123456789abcdef' for c in anchor[1]),'invalid_anchor')
    return tuple(anchor)

class _TransactionPort:
    """Private port applies frozen v2 transitions in the enclosing v3 transaction."""
    def __init__(self,owner):self.owner=owner
    @property
    def poisoned(self):return self.owner.poisoned
    @property
    def closed(self):return self.owner.closed
    @property
    def windows(self):return self.owner.windows
    @property
    def watermark(self):return self.owner.watermark
    def submit(self,source,end,receipt,raw,*,epoch=None):
        return SealedJournal._apply(self.owner,dict(kind='submit',source=source,end=end,receipt=receipt,epoch=epoch,raw=b64(raw)))
    def advance(self,now):return SealedJournal._apply(self.owner,dict(kind='advance',now=now))
    def anchor(self):return self.owner.seq,self.owner.tail

class DurableAdmission(SealedJournal):
    def __init__(self,path,windows=16,*,expected_anchor=None,max_packets=MAX_PACKETS,max_pending_bytes=MAX_PENDING_BYTES):
        require(type(windows) is int and 1<=windows<=MAX_WINDOWS,'invalid_schedule')
        expected_anchor=normalize_anchor(expected_anchor)
        self.offer_limit=(MAX_COMMANDS-1)//windows-CONTROL_PER_WINDOW
        require(self.offer_limit>=2,'control_capacity')
        self.windows=windows;self.proj=WindowProjection();core=self.proj.histogram.core;cfg=core.cfg
        require(cfg.max_lateness_seconds==GRACE and core.policy.historical.horizon_seconds==HISTORY and core.policy.present.bucket_seconds==10
                and cfg.max_events>=windows and cfg.ttl_seconds>10*windows+GRACE+60,'policy_drift')
        self.binding=canonical(dict(schema=3,semantics='atomic-admission-v2',channel=CHANNEL,start=START.isoformat(),windows=windows,grace=GRACE,
            history=HISTORY,config_sha256=core.config_sha,policy_sha256=core.policy_sha,max_commands=MAX_COMMANDS,max_record_bytes=MAX_RECORD_BYTES,
            max_packets=max_packets,max_pending_bytes=max_pending_bytes,service=MAX_SERVICE_PER_TICK,
            offer_limit=self.offer_limit,behavior_sha256=behavior_manifest())).decode()
        self.clock=[START];self.engine=JourneyEngine(cfg,clock=lambda:self.clock[0]);self.slots={};self.now=0;self.watermark=0
        self.last_loss=None;self.last_critical=None;self.booted=False;self.seq=0;self.tail=sha(self.binding.encode())
        self.poisoned=False;self.closed=False;self._frames=[];self._envelopes=[];self._requests={}
        self._ingress=BoundedIngress(_TransactionPort(self),max_packets=max_packets,max_pending_bytes=max_pending_bytes)
        self.db=sqlite3.connect(path,isolation_level=None,timeout=2)
        try:
            self.db.execute('PRAGMA synchronous=FULL');self.db.execute('BEGIN IMMEDIATE')
            self.db.execute('CREATE TABLE IF NOT EXISTS binding(value TEXT NOT NULL)')
            self.db.execute('CREATE TABLE IF NOT EXISTS journal(seq INTEGER PRIMARY KEY,record TEXT NOT NULL,digest TEXT NOT NULL)')
            bind=self.db.execute('SELECT value FROM binding').fetchall()
            if not bind:
                require(expected_anchor is None,'anchor_missing');require(self.db.execute('SELECT COUNT(*) FROM journal').fetchone()==(0,),'binding_missing')
                self.db.execute('INSERT INTO binding VALUES(?)',(self.binding,))
            else:require(bind==[(self.binding,)],'binding_mismatch')
            require(self.db.execute('PRAGMA integrity_check').fetchone()==('ok',),'sqlite_integrity')
            for seq,record,digest in self.db.execute('SELECT seq,record,digest FROM journal ORDER BY seq'):
                require(seq==self.seq+1 and seq<=MAX_COMMANDS and len(record.encode())<=MAX_RECORD_BYTES,'journal_sequence_or_size')
                require(digest==sha(canonical([self.tail,record])),'journal_digest');r=json.loads(record)
                require(canonical(r).decode()==record and r['request_id']==seq,'journal_encoding')
                fingerprint=r['request_sha256']
                require(type(fingerprint) is str and len(fingerprint)==64 and all(c in '0123456789abcdef' for c in fingerprint),'request_digest')
                cmd=r['command']
                if cmd['kind']!='offer_capacity' and not (cmd['kind']=='offer' and cmd['source'] is None):
                    require(fingerprint==sha(canonical(cmd)),'request_digest')
                result=self._apply(cmd);require(canonical(result)==canonical(r['result']),'replay_divergence')
                self.seq=seq;self.tail=digest;self._remember(seq,r['request_sha256'],r['command'],result,digest)
            if expected_anchor is not None:require(expected_anchor==(self.seq,self.tail),'anchor_mismatch')
            self.db.commit()
        except BaseException:
            self.db.rollback();self.db.close();raise
    def _guard(self):require(not self.closed and not self.poisoned,'reopen_required')
    def _remember(self,seq,request_sha,cmd,result,digest):
        receipt=dict(request_id=seq,commit_anchor=[seq,digest],result=result)
        self._requests[seq]=(request_sha,json.loads(canonical(receipt)))
        if cmd['kind']=='finish_tick' and result is not None:self._envelopes.append(json.loads(canonical(receipt)))
    def _record(self,cmd,*,request_id,fail_before_commit=False):
        self._guard();require(type(request_id) is int and 1<=request_id<=MAX_COMMANDS,'request_id_bound')
        request_sha=sha(canonical(cmd))
        if request_id in self._requests:
            digest,receipt=self._requests[request_id];require(digest==request_sha,'request_conflict');return json.loads(canonical(receipt))
        require(request_id==self.seq+1,'request_sequence')
        if cmd['kind']=='offer':
            q=self._ingress
            require(q.active and q.tick_open,'offer_outside_tick')
            require(q.count['offered']<self.offer_limit,'offer_capacity_exhausted')
            if q.count['offered']==self.offer_limit-1:
                # Last offer slot durably records visibility loss, leaving all control slots reserved.
                cmd=dict(kind='offer_capacity')
            elif cmd['end']!=q.end:
                cmd=dict(kind='offer',source=None,end=None,raw='',epoch=None)
        self.db.execute('BEGIN IMMEDIATE')
        try:
            tail=self.db.execute('SELECT seq,digest FROM journal ORDER BY seq DESC LIMIT 1').fetchone()
            require(tail==((self.seq,self.tail) if self.seq else None),'stale_owner')
            result=self._apply(cmd);record=canonical(dict(request_id=request_id,request_sha256=request_sha,command=cmd,result=result)).decode()
            require(len(record.encode())<=MAX_RECORD_BYTES,'record_capacity');digest=sha(canonical([self.tail,record]))
            self.db.execute('INSERT INTO journal VALUES(?,?,?)',(request_id,record,digest))
            if fail_before_commit:raise JournalError('injected_before_commit')
            self.db.commit();self.seq=request_id;self.tail=digest;self._remember(request_id,request_sha,cmd,result,digest)
            return json.loads(canonical(self._requests[request_id][1]))
        except BaseException:
            self.db.rollback();self.poisoned=True;raise
    def _apply(self,cmd):
        k=cmd['kind'];q=self._ingress
        if k=='bootstrap':return SealedJournal._apply(self,cmd)
        require(self.booted,'bootstrap_required')
        if k=='begin':q.begin(cmd['end']);return None
        if k=='open_tick':q.open_tick(cmd['now']);return None
        if k=='offer_capacity':
            require(q.active and q.tick_open and q.count['offered']==self.offer_limit-1,'offer_capacity_marker')
            status='BACKPRESSURE_COMMANDS'
            q.count['offered']+=1;q.count['rejected']+=1;q.count['reject_'+status]+=1
            q._trace(dict(kind='offer',tick=q.now,source=None,sha256=None,status=status));q._check()
            return status
        if k=='offer':
            require(q.count['offered']<self.offer_limit-1,'offer_capacity')
            return q.offer(cmd['source'],cmd['end'],unb64(cmd['raw']),epoch=cmd['epoch'])
        require(k=='finish_tick','command_type');r=q.finish_tick(cmd['budget'])
        if r is not None:
            # A commit cannot contain its own hash. Prior anchor is explicit; receipt binds final result to its actual committed record.
            r['previous_commit_anchor']=r.pop('journal_anchor')
            r['candidate_delivery_verdict']=r['delivery_verdict']
            if r['visibility']!='CONTINUOUS' and r['delivery_verdict'] in HEALTHY:
                r['delivery_verdict']='UNKNOWN';r['reasons']=r['reasons']+['historical_visibility_guard']
        return r
    def bootstrap(self,points,*,request_id,fail_before_commit=False):
        require(type(points) is dict and set(points)=={COUNTER_SOURCE,*SHARDS},'baseline_sources')
        require(all(type(ep) is int and -86400<=ep<=0 and type(raw) is bytes and 0<len(raw)<=MAX_BYTES for ep,raw in points.values()),'baseline_input')
        return self._record(dict(kind='bootstrap',points={s:[ep,b64(raw)] for s,(ep,raw) in points.items()}),request_id=request_id,fail_before_commit=fail_before_commit)
    def begin(self,end,*,request_id,fail_before_commit=False):
        require(type(end) is int and 10<=end<=self.windows*10,'window_bound')
        return self._record(dict(kind='begin',end=end),request_id=request_id,fail_before_commit=fail_before_commit)
    def open_tick(self,now,*,request_id,fail_before_commit=False):
        require(type(now) is int and 10<=now<=self.windows*10+GRACE,'tick_bound')
        return self._record(dict(kind='open_tick',now=now),request_id=request_id,fail_before_commit=fail_before_commit)
    def offer(self,source,end,raw,*,epoch=None,request_id,fail_before_commit=False):
        # Canonical invalid sentinel: arbitrary producer identities/payloads never enter the ledger.
        valid=(type(source) is str and source in SOURCES and type(end) is int and 10<=end<=self.windows*10
               and type(raw) is bytes and 0<len(raw)<=MAX_BYTES and ((source=='gauge' and epoch is None) or (source!='gauge' and type(epoch) is int and -86400<=epoch<=end)))
        cmd=dict(kind='offer',source=source if valid else None,end=end if valid else None,raw=b64(raw) if valid else '',epoch=epoch if valid else None)
        return self._record(cmd,request_id=request_id,fail_before_commit=fail_before_commit)
    def finish_tick(self,budget=MAX_SERVICE_PER_TICK,*,request_id,fail_before_commit=False):
        require(type(budget) is int and 0<=budget<=MAX_SERVICE_PER_TICK,'service_budget')
        return self._record(dict(kind='finish_tick',budget=budget),request_id=request_id,fail_before_commit=fail_before_commit)
    def submit(self,*args,**kwargs):raise JournalError('direct_submit_forbidden')
    def advance(self,*args,**kwargs):raise JournalError('direct_advance_forbidden')
    def envelopes(self):self._guard();return json.loads(canonical(self._envelopes))
    def pending(self):
        self._guard();q=self._ingress
        return dict(active=q.active,tick_open=getattr(q,'tick_open',False),end=getattr(q,'end',None),tick=getattr(q,'now',None),
            packets=len(q.queue),bytes=q.pending_bytes,counts=dict(getattr(q,'count',{})),last_loss_end=q.last_loss_end)
