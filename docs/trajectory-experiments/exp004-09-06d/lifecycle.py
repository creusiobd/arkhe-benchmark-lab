"""Durable single-owner command bridge; unchanged bounded admission journal."""
import json,sqlite3,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parent
sys.path.insert(0,str(ROOT.parent/'exp004-09-06c'))
from run_envelope import DurableAdmission,canonical,sha,HEALTHY
from durable_watermark import b64,unb64

SEGMENT=24
class LifecycleError(RuntimeError):pass
class InjectedStop(RuntimeError):pass

def require(ok,msg):
    if not ok:raise LifecycleError(msg)

def snapshot(j):
    return dict(anchor=list(j.anchor()),pending=j.pending(),frames_sha256=sha(canonical(j.frames())),
                envelopes_sha256=sha(canonical(j.envelopes())))

def invoke(j,seq,cmd):
    k=cmd['kind'];keys=set(cmd)
    if k=='bootstrap' and keys=={'kind','points'}:
        return j.bootstrap({s:(ep,unb64(raw)) for s,(ep,raw) in cmd['points'].items()},request_id=seq)
    if k=='begin' and keys=={'kind','end'}:return j.begin(cmd['end'],request_id=seq)
    if k=='open_tick' and keys=={'kind','now'}:return j.open_tick(cmd['now'],request_id=seq)
    if k=='finish_tick' and keys=={'kind','budget'}:return j.finish_tick(cmd['budget'],request_id=seq)
    if k=='offer' and keys=={'kind','source','end','raw','epoch'}:
        return j.offer(cmd['source'],cmd['end'],unb64(cmd['raw']),epoch=cmd['epoch'],request_id=seq)
    if k=='outer_loss' and keys=={'kind','end','reason'} and cmd['reason']=='OUTER_OVERFLOW':
        return j.offer(None,cmd['end'],b'',request_id=seq)
    raise LifecycleError('invalid_command')

def encoded(obj):return canonical(obj).decode()
def parse(raw):
    obj=json.loads(raw);require(encoded(obj)==raw,'noncanonical');return obj

def anchor_valid(anchor):
    return type(anchor) in (tuple,list) and len(anchor)==2 and type(anchor[0]) is int and anchor[0]>=0 and type(anchor[1]) is str and len(anchor[1])==64 and all(c in '0123456789abcdef' for c in anchor[1])

class Lifecycle:
    def __init__(self,directory,*,expected_anchor=None,windows=16):
        self.path=Path(directory);self.path.mkdir(parents=True,exist_ok=True)
        self.db=None;self.j=None;self.poisoned=True
        catalog=self.path/'catalog.sqlite';journal=self.path/'journal.sqlite'
        require(catalog.exists()==journal.exists(),'missing_peer')
        if expected_anchor is not None:require(anchor_valid(expected_anchor) and catalog.exists(),'invalid_or_missing_anchor')
        new=not catalog.exists()
        try:
            self.j=DurableAdmission(journal,windows=windows)
            self.binding=encoded(dict(schema=1,segment_size=SEGMENT,journal_binding_sha256=sha(self.j.binding.encode())))
            self.seq=0;self.tail=sha(self.binding.encode())
            self.db=sqlite3.connect(catalog,isolation_level=None,timeout=2)
            self.db.execute('PRAGMA synchronous=FULL')
            self.db.execute('CREATE TABLE IF NOT EXISTS binding(value TEXT NOT NULL)')
            self.db.execute('CREATE TABLE IF NOT EXISTS entries(seq INTEGER PRIMARY KEY,segment INTEGER NOT NULL,command TEXT NOT NULL,intent TEXT NOT NULL,receipt TEXT,checkpoint TEXT,digest TEXT)')
            binding=self.db.execute('SELECT value FROM binding').fetchall()
            if new:
                require(not binding and self.j.seq==0,'new_binding_conflict')
                self.db.execute('INSERT INTO binding VALUES(?)',(self.binding,))
            else:require(binding==[(self.binding,)],'binding_mismatch')
            require(self.db.execute('PRAGMA integrity_check').fetchone()==('ok',),'catalog_integrity')
            self._recover(expected_anchor)
            self.poisoned=False
        except BaseException:self.close();raise

    def _recover(self,expected):
        rows=self.db.execute('SELECT seq,segment,command,intent,receipt,checkpoint,digest FROM entries ORDER BY seq').fetchall()
        prefix={0:self.tail};pending=None
        for i,seg,raw,intent,receipt,cp,digest in rows:
            require(pending is None and i==self.seq+1 and seg==(i-1)//SEGMENT,'sequence_or_segment')
            cmd=parse(raw);require(intent==sha(canonical([self.tail,i,seg,cmd])),'intent_digest')
            if receipt is None:
                require(cp is None and digest is None,'partial_receipt');pending=(i,seg,cmd,intent);continue
            require(i<=self.j.seq,'journal_behind_catalog')
            r=parse(receipt);checkpoint=parse(cp) if cp is not None else None
            require((checkpoint is not None)==(i%SEGMENT==0),'checkpoint_boundary')
            require(digest==sha(canonical([intent,r,checkpoint])),'catalog_digest')
            require(invoke(self.j,i,cmd)==r,'receipt_divergence')
            if checkpoint is not None:require(checkpoint['anchor']==r['commit_anchor'],'checkpoint_anchor')
            self.seq=i;self.tail=digest;prefix[i]=digest
        if expected is not None:require(prefix.get(expected[0])==expected[1],'external_anchor_mismatch')
        require(self.j.seq in (self.seq,self.seq+1) if pending else self.j.seq==self.seq,'journal_ahead')
        if self.seq and self.seq%SEGMENT==0 and self.j.seq==self.seq:
            require(parse(rows[self.seq-1][5])==snapshot(self.j),'checkpoint_state')
        if pending:self._finish(*pending)

    def _finish(self,i,seg,cmd,intent,stop=None):
        receipt=invoke(self.j,i,cmd)
        if stop=='after_journal':raise InjectedStop(stop)
        cp=snapshot(self.j) if i%SEGMENT==0 else None
        digest=sha(canonical([intent,receipt,cp]))
        result=self.db.execute('UPDATE entries SET receipt=?,checkpoint=?,digest=? WHERE seq=? AND intent=? AND receipt IS NULL',
            (encoded(receipt),encoded(cp) if cp is not None else None,digest,i,intent))
        require(result.rowcount==1,'receipt_conflict')
        self.seq=i;self.tail=digest
        return receipt

    def submit(self,cmd,*,stop=None):
        require(not self.poisoned and self.db is not None,'reopen_required')
        require(stop in (None,'after_intent','after_journal'),'fault_stage')
        i=self.seq+1;seg=(i-1)//SEGMENT
        # Round-trip before persistence to reject arbitrary noncanonical payloads.
        cmd=parse(encoded(cmd));intent=sha(canonical([self.tail,i,seg,cmd]))
        try:
            self.db.execute('INSERT INTO entries VALUES(?,?,?,?,NULL,NULL,NULL)',(i,seg,encoded(cmd),intent))
            if stop=='after_intent':raise InjectedStop(stop)
            return self._finish(i,seg,cmd,intent,stop)
        except BaseException:self.poisoned=True;raise

    def anchor(self):
        require(not self.poisoned,'reopen_required');return self.seq,self.tail
    def evidence(self):
        require(not self.poisoned,'reopen_required')
        return [dict(seq=i,segment=seg,command=parse(cmd),receipt=parse(r),checkpoint=parse(cp) if cp else None,digest=d)
                for i,seg,cmd,r,cp,d in self.db.execute('SELECT seq,segment,command,receipt,checkpoint,digest FROM entries ORDER BY seq')]
    def close(self):
        self.poisoned=True
        if self.db is not None:self.db.close();self.db=None
        if self.j is not None:self.j.close();self.j=None
    def __enter__(self):return self
    def __exit__(self,*exc):self.close()
