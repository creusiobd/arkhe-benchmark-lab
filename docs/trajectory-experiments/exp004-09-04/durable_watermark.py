"""EXP-004.09.04: bounded host journal, fixed virtual schedule, no SDK changes."""
import base64
import json
import math
import sqlite3
from datetime import datetime,timedelta,timezone
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parent
PREV=ROOT.parent/"exp004-09-03"
if not PREV.exists():PREV=ROOT.parent/"trajectory_sdk_exp004_09_03"
sys.path.insert(0,str(PREV))
from cumulative_contract import WindowProjection,COUNTER_SOURCE,SHARDS,GAUGE_KEYS,canonical,sha
from histogram_contract import MAX_BYTES,unique,no_constant
from arkhe_trajectory import JourneyEngine

CHANNEL="channel-1"
SOURCES=("gauge",COUNTER_SOURCE,*SHARDS)
START=datetime(2026,12,16,tzinfo=timezone.utc)
GRACE=5
HISTORY=300
MAX_WINDOWS=64
MAX_COMMANDS=2048

class JournalError(RuntimeError):pass

def require(ok,msg):
    if not ok:raise JournalError(msg)

def at(s):return START+timedelta(seconds=s)
def b64(raw):return base64.b64encode(raw).decode("ascii")
def unb64(s):return base64.b64decode(s,validate=True)

class DurableWatermark:
    """One fixed channel, bounded schedule; transaction records input+derived result.
    No external publication, multiprocess exactly-once or physical clock guarantee.
    """
    def __init__(self,path,windows=16):
        require(type(windows) is int and 1<=windows<=MAX_WINDOWS,"invalid_schedule")
        self.windows=windows
        self.proj=WindowProjection()
        core=self.proj.histogram.core
        require(core.cfg.max_lateness_seconds==GRACE and core.policy.historical.horizon_seconds==HISTORY,"policy_drift")
        self.binding=canonical(dict(schema=1,channel=CHANNEL,start=START.isoformat(),windows=windows,grace=GRACE,history=HISTORY,
                                    config_sha256=core.config_sha,policy_sha256=core.policy_sha,max_commands=MAX_COMMANDS)).decode()
        self.clock=[START];self.engine=JourneyEngine(core.cfg,clock=lambda:self.clock[0])
        self.slots={};self.now=0;self.watermark=0;self.last_loss=None;self.last_critical=None;self.booted=False
        self.seq=0;self.tail=sha(self.binding.encode());self.poisoned=False
        self.db=sqlite3.connect(path,isolation_level=None,timeout=2)
        try:
            self.db.execute("PRAGMA synchronous=FULL")
            self.db.execute("BEGIN IMMEDIATE")
            self.db.execute("CREATE TABLE IF NOT EXISTS binding(value TEXT NOT NULL)")
            self.db.execute("CREATE TABLE IF NOT EXISTS journal(seq INTEGER PRIMARY KEY,record TEXT NOT NULL,digest TEXT NOT NULL)")
            bind=self.db.execute("SELECT value FROM binding").fetchall()
            if not bind:self.db.execute("INSERT INTO binding VALUES(?)",(self.binding,))
            else:require(bind==[(self.binding,)],"binding_mismatch")
            require(self.db.execute("PRAGMA integrity_check").fetchone()==("ok",),"sqlite_integrity")
            for seq,record,digest in self.db.execute("SELECT seq,record,digest FROM journal ORDER BY seq"):
                require(seq==self.seq+1 and seq<=MAX_COMMANDS,"journal_sequence")
                require(digest==sha(canonical([self.tail,record])),"journal_digest")
                r=json.loads(record)
                require(canonical(r).decode()==record,"journal_encoding")
                result=self._apply(r["command"])
                require(canonical(result)==canonical(r["result"]),"replay_divergence")
                self.seq=seq;self.tail=digest
            self.db.commit()
        except BaseException:
            self.db.rollback();self.db.close();raise

    def close(self):self.db.close()
    def __enter__(self):return self
    def __exit__(self,*args):self.close()

    def _record(self,cmd,*,fail_before_commit=False):
        require(not self.poisoned,"reopen_required")
        self.db.execute("BEGIN IMMEDIATE")
        try:
            tail=self.db.execute("SELECT seq,digest FROM journal ORDER BY seq DESC LIMIT 1").fetchone()
            require(tail==((self.seq,self.tail) if self.seq else None),"stale_owner")
            require(self.seq<MAX_COMMANDS,"journal_capacity")
            result=self._apply(cmd)
            record=canonical(dict(command=cmd,result=result)).decode()
            digest=sha(canonical([self.tail,record]))
            self.db.execute("INSERT INTO journal VALUES(?,?,?)",(self.seq+1,record,digest))
            if fail_before_commit:raise JournalError("injected_before_commit")
            self.db.commit()
            self.seq+=1;self.tail=digest
            return result
        except BaseException:
            self.db.rollback();self.poisoned=True;raise

    def bootstrap(self,points):
        require(type(points) is dict and set(points)=={COUNTER_SOURCE,*SHARDS},"baseline_sources")
        require(all(type(raw) is bytes and 0<len(raw)<=MAX_BYTES for _,raw in points.values()),"baseline_size")
        return self._record(dict(kind="bootstrap",points={s:[ep,b64(raw)] for s,(ep,raw) in points.items()}))

    def submit(self,source,end,receipt,raw,*,epoch=None):
        require(type(raw) is bytes and len(raw)<=MAX_BYTES,"message_size")
        # Invalid identities/timestamps are retained as bounded reason codes, not unlimited content.
        require(type(source) is str and len(source)<=64 and type(end) is int and type(receipt) is int and (epoch is None or type(epoch) is int),"message_type")
        return self._record(dict(kind="submit",source=source,end=end,receipt=receipt,epoch=epoch,raw=b64(raw)))

    def advance(self,now,*,fail_before_commit=False):
        require(type(now) is int,"clock_type")
        return self._record(dict(kind="advance",now=now),fail_before_commit=fail_before_commit)

    def _time(self,t):
        require(self.now<=t<=self.windows*10+GRACE+60,"clock_regression_or_bound")
        self.now=t

    def _apply(self,cmd):
        kind=cmd["kind"]
        if kind=="bootstrap":
            require(not self.booted and self.seq==0 and self.now==0 and self.watermark==0,"baseline_already_started")
            decisions={}
            for source,(ep,raw) in cmd["points"].items():
                r=self.proj.normalizer.accept(unb64(raw),source=source,channel=CHANNEL,epoch=at(ep),end=START,receipt=START)
                require(r.status=="BASELINE","invalid_bootstrap")
                decisions[source]=r.to_dict()
            self.booted=True
            return decisions
        if kind=="submit":
            end,receipt,source,epoch=cmd["end"],cmd["receipt"],cmd["source"],cmd["epoch"]
            self._time(receipt)
            if source not in SOURCES or end%10 or not 10<=end<=self.windows*10:
                return {"status":"REJECTED","reason":"unbound_slot"}
            raw=unb64(cmd["raw"]);digest=sha(raw)
            if receipt<end:return {"status":"REJECTED","reason":"future_window","sha256":digest}
            if (source=="gauge" and epoch is not None) or (source!="gauge" and (type(epoch) is not int or not -86400<=epoch<=end)):
                return {"status":"REJECTED","reason":"epoch_binding","sha256":digest}
            key=(end,source);prev=self.slots.get(key)
            same=prev is not None and prev["sha256"]==digest and prev["epoch"]==epoch
            if end<=self.watermark or receipt>end+GRACE:
                return {"status":"DUPLICATE_FINALIZED" if end<=self.watermark and same and not prev["conflict"] else "LATE",
                        "reason":"sealed_or_deadline","sha256":digest}
            if prev is not None:
                if same:return {"status":"DUPLICATE","reason":"same_bytes","sha256":digest}
                prev["conflict"]=True
                return {"status":"CONFLICT","reason":"slot_disputed","sha256":digest}
            self.slots[key]=dict(raw=raw,sha256=digest,epoch=epoch,receipt=receipt,conflict=False)
            return {"status":"BUFFERED","reason":"await_watermark","sha256":digest}
        require(kind=="advance","unknown_command")
        now=cmd["now"];self._time(now)
        frames=[]
        while self.watermark+10<=self.windows*10 and self.watermark+10+GRACE<=now:
            end=self.watermark+10
            frames.append(self._seal(end,now))
            self.watermark=end
        return {"watermark":self.watermark,"frames":frames}

    def _seal(self,end,now):
        slots={s:self.slots.get((end,s)) for s in SOURCES}
        reasons=[]
        for s,x in slots.items():
            if x is None:reasons.append("missing:"+s)
            elif x["conflict"]:reasons.append("conflict:"+s)
        event=None;outcome=None;assessment=None;verdict=None
        self.clock[0]=at(now)
        if now!=end+GRACE:
            reasons.append("finalization_deadline_missed")
        elif slots["gauge"] is not None and not slots["gauge"]["conflict"]:
            try:
                gauge=json.loads(slots["gauge"]["raw"].decode("utf-8"),object_pairs_hook=unique,parse_constant=no_constant)
                require(type(gauge) is dict and set(gauge)<=GAUGE_KEYS,"gauge_schema")
                # Mandatory window markers and finite bounded actual gauges checked by canonical core.
                require(all(type(v) in (int,float) and math.isfinite(v) and 0<=v<=1e15 for v in gauge.values()),"gauge_numeric")
                require(gauge.get("bucket_duration_s")==10 and gauge.get("bucket_complete") in (0,1),"gauge_window")
                if set(gauge)!=GAUGE_KEYS or gauge.get("bucket_complete")!=1 or gauge.get("occupancy_coverage")!=1:
                    reasons.append("gauge_coverage_incomplete")
            except (ValueError,TypeError,OverflowError,RecursionError,JournalError):
                reasons.append("invalid_gauge")
            else:
                points={s:(at(x["epoch"]),x["raw"]) for s,x in slots.items() if s!="gauge" and x is not None and not x["conflict"]}
                outcome,event=self.proj.ingest(gauge,channel=CHANNEL,end=at(end),receipt=at(now),points=points)
                for source,r in outcome["streams"].items():
                    if r["status"]!="DELTA":reasons.append(source+":"+r["reason"])
                if event is None:reasons.append("projection_rejected")
                else:
                    self.engine.ingest(event)
                    c=self.proj.histogram.core
                    assessment=self.engine.assess_temporal(c.cfg.tenant_id,CHANNEL,c.policy).to_dict()
                    verdict=assessment["operational_verdict"]["status"]
                    if verdict=="CRITICAL":self.last_critical=end
        if reasons:self.last_loss=end
        historical_loss=self.last_loss is not None and end-self.last_loss<HISTORY
        return dict(end=end,finalized_at=now,visibility="DEGRADED" if reasons or historical_loss else "CONTINUOUS",
                    current_continuity="LOST" if reasons else "CONTINUOUS",history_compromised=historical_loss,
                    last_loss=self.last_loss,last_confirmed_critical=self.last_critical,reasons=sorted(set(reasons)),
                    source_evidence={s:None if x is None else dict(sha256=x["sha256"],receipt=x["receipt"],conflict=x["conflict"]) for s,x in slots.items()},
                    projection=outcome,event_id=None if event is None else event.event_id,
                    metrics=None if event is None else dict(event.metrics),verdict=verdict,
                    assessment_sha256=None if assessment is None else sha(canonical(assessment)))

    def frames(self):
        out=[]
        for (raw,) in self.db.execute("SELECT record FROM journal ORDER BY seq"):
            r=json.loads(raw)
            if r["command"]["kind"]=="advance":out.extend(r["result"]["frames"])
        return out
