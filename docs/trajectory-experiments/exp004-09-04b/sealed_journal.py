"""Version 2 experimental durable host, not a production publication service."""
import json,math,sqlite3,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parent
sys.path.insert(0,str(ROOT.parent/'exp004-09-04'))
sys.path.insert(0,str(ROOT.parent/'exp004-09-04a'))
from durable_watermark import (DurableWatermark,JournalError,WindowProjection,JourneyEngine,
    CHANNEL,SOURCES,START,GRACE,HISTORY,MAX_WINDOWS,MAX_COMMANDS,GAUGE_KEYS,
    canonical,sha,at,require,unique,no_constant)
from sealed_temporal import assess_sealed

class SealedJournal(DurableWatermark):
    """Reuse v1 admission and atomic command persistence; new binding and seal.

    Candidate snapshots are accessible only after commit, or verified replay.
    Virtual clock ticks are not measured wall-clock commit/publication times.
    """
    def __init__(self,path,windows=16,*,expected_anchor=None):
        require(type(windows) is int and 1<=windows<=MAX_WINDOWS,'invalid_schedule')
        self.windows=windows;self.proj=WindowProjection();core=self.proj.histogram.core
        cfg=core.cfg
        require(cfg.max_lateness_seconds==GRACE and core.policy.historical.horizon_seconds==HISTORY
                and core.policy.present.bucket_seconds==10 and cfg.max_events>=windows
                and cfg.ttl_seconds>10*windows+GRACE+60,'policy_drift')
        self.binding=canonical(dict(schema=2,semantics='fixed-deadline-v1',channel=CHANNEL,start=START.isoformat(),
            windows=windows,grace=GRACE,history=HISTORY,config_sha256=core.config_sha,
            policy_sha256=core.policy_sha,max_commands=MAX_COMMANDS,
            candidate_sha256=sha((ROOT.parent/'exp004-09-04a'/'sealed_temporal.py').read_bytes()))).decode()
        self.clock=[START];self.engine=JourneyEngine(cfg,clock=lambda:self.clock[0])
        self.slots={};self.now=0;self.watermark=0;self.last_loss=None;self.last_critical=None;self.booted=False
        self.seq=0;self.tail=sha(self.binding.encode());self.poisoned=False;self.closed=False;self._frames=[]
        self.db=sqlite3.connect(path,isolation_level=None,timeout=2)
        try:
            self.db.execute('PRAGMA synchronous=FULL');self.db.execute('BEGIN IMMEDIATE')
            self.db.execute('CREATE TABLE IF NOT EXISTS binding(value TEXT NOT NULL)')
            self.db.execute('CREATE TABLE IF NOT EXISTS journal(seq INTEGER PRIMARY KEY,record TEXT NOT NULL,digest TEXT NOT NULL)')
            bind=self.db.execute('SELECT value FROM binding').fetchall()
            if not bind:
                require(expected_anchor is None,'anchor_missing')
                require(self.db.execute('SELECT COUNT(*) FROM journal').fetchone()==(0,),'binding_missing')
                self.db.execute('INSERT INTO binding VALUES(?)',(self.binding,))
            else:require(bind==[(self.binding,)],'binding_mismatch')
            require(self.db.execute('PRAGMA integrity_check').fetchone()==('ok',),'sqlite_integrity')
            for seq,record,digest in self.db.execute('SELECT seq,record,digest FROM journal ORDER BY seq'):
                require(seq==self.seq+1 and seq<=MAX_COMMANDS,'journal_sequence')
                require(digest==sha(canonical([self.tail,record])),'journal_digest')
                r=json.loads(record)
                require(canonical(r).decode()==record,'journal_encoding')
                result=self._apply(r['command'])
                require(canonical(result)==canonical(r['result']),'replay_divergence')
                self.seq=seq;self.tail=digest
            if expected_anchor is not None:
                require(expected_anchor==(self.seq,self.tail),'anchor_mismatch')
            self.db.commit()
        except BaseException:
            self.db.rollback();self.db.close();raise

    def close(self):
        if not self.closed:self.db.close();self.closed=True

    def _record(self,cmd,*,fail_before_commit=False):
        require(not self.closed,'journal_closed')
        return super()._record(cmd,fail_before_commit=fail_before_commit)

    def anchor(self):
        require(not self.closed and not self.poisoned,'reopen_required')
        return self.seq,self.tail

    def frames(self):
        require(not self.closed and not self.poisoned,'reopen_required')
        # Verified committed local snapshot, not an unvalidated read of mutable DB rows.
        return json.loads(canonical(self._frames))

    def _seal(self,end,now):
        slots={s:self.slots.get((end,s)) for s in SOURCES};reasons=[]
        for s,x in slots.items():
            if x is None:reasons.append('missing:'+s)
            elif x['conflict']:reasons.append('conflict:'+s)
        observation=None;projection=None;assessment=None;verdict=None
        self.clock[0]=at(now)
        if now!=end+GRACE:reasons.append('finalization_deadline_missed')
        elif slots['gauge'] is not None and not slots['gauge']['conflict']:
            try:
                gauge=json.loads(slots['gauge']['raw'].decode('utf-8'),object_pairs_hook=unique,parse_constant=no_constant)
                require(type(gauge) is dict and set(gauge)<=GAUGE_KEYS,'gauge_schema')
                require(all(type(v) in (int,float) and math.isfinite(v) and 0<=v<=1e15 for v in gauge.values()),'gauge_numeric')
                require(gauge.get('bucket_duration_s')==10 and gauge.get('bucket_complete') in (0,1),'gauge_window')
                if set(gauge)!=GAUGE_KEYS or gauge.get('bucket_complete')!=1 or gauge.get('occupancy_coverage')!=1:
                    reasons.append('gauge_coverage_incomplete')
            except (ValueError,TypeError,OverflowError,RecursionError,JournalError):reasons.append('invalid_gauge')
            else:
                points={s:(at(x['epoch']),x['raw']) for s,x in slots.items() if s!='gauge' and x is not None and not x['conflict']}
                projection,observation=self.proj.ingest(gauge,channel=CHANNEL,end=at(end),receipt=at(now),points=points)
                for s,r in projection['streams'].items():
                    if r['status']!='DELTA':reasons.append(s+':'+r['reason'])
                if observation is None:reasons.append('projection_rejected')
                else:
                    require(observation.event_time==at(end) and observation.ingested_at==at(now),'projection_clock_binding')
                    self.engine.ingest(observation)
        if now==end+GRACE:
            c=self.proj.histogram.core;cfg=c.cfg
            key=(cfg.tenant_id,cfg.journey_id,cfg.version,CHANNEL)
            state=self.engine.state.find(key,at(now));events=tuple(state.events.values()) if state else ()
            if observation is not None:
                require(any(x.event_id==observation.event_id and x.to_dict()==observation.to_dict() for x in events),'sdk_ingest_not_retained')
            if state and state.context_loss_reason:reasons.append('sdk:'+state.context_loss_reason)
            identity=dict(tenant_id=cfg.tenant_id,journey_id=cfg.journey_id,journey_version=cfg.version,
                          trajectory_id=CHANNEL,configuration_hash=cfg.configuration_hash)
            assessment=assess_sealed(c.policy,events,evaluated_at=at(now),bucket_end=at(end),delay_seconds=GRACE,
                context_loss='transport_visibility_degraded' if reasons else None,identity=identity,max_evidence_refs=cfg.max_evidence_refs).to_dict()
            verdict=assessment['operational_verdict']['status']
            if verdict=='CRITICAL':self.last_critical=end
            if reasons:require(verdict not in ('NOMINAL','RECOVERED','RECOVERY_IN_PROGRESS'),'unsafe_loss_verdict')
        if reasons:self.last_loss=end
        historical_loss=self.last_loss is not None and end-self.last_loss<HISTORY
        frame=dict(schema=2,end=end,deadline=end+GRACE,finalized_at=now,virtual_commit_tick=now,external_published_at=None,
            event_time=at(end).isoformat(),projected_receipt_at=observation.ingested_at.isoformat() if observation else None,
            evaluation_at=at(now).isoformat() if assessment else None,decision_status='EVALUATED' if assessment else 'NOT_EVALUATED',
            visibility='DEGRADED' if reasons or historical_loss else 'CONTINUOUS',current_continuity='LOST' if reasons else 'CONTINUOUS',
            history_compromised=historical_loss,last_loss=self.last_loss,last_confirmed_critical=self.last_critical,reasons=sorted(set(reasons)),
            source_evidence={s:None if x is None else dict(sha256=x['sha256'],receipt=x['receipt'],conflict=x['conflict']) for s,x in slots.items()},
            projection=projection,event_id=observation.event_id if observation else None,metrics=dict(observation.metrics) if observation else None,
            observation=observation.to_dict() if observation else None,verdict=verdict,assessment=assessment,
            assessment_sha256=sha(canonical(assessment)) if assessment else None)
        # Snapshot is not exposed by frames() if the enclosing transaction fails.
        self._frames.append(json.loads(canonical(frame)))
        return frame
