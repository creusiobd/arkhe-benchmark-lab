"""Explicit schema-2 SQLite temporal journal; existing schema-1 is unchanged."""
from dataclasses import dataclass
from datetime import datetime
import json
from .contracts import TrajectoryEvent,TrajectoryAssessment,aware,identifier,json_value
from .config import JourneyConfig
from .errors import ConfigurationError,EventRejectedError
from .journal import DurableJourneySession,JournalError,encode
from .temporal import TemporalPolicy,TemporalAssessment

@dataclass(frozen=True)
class TemporalIngestResult:
    legacy:TrajectoryAssessment
    temporal:TemporalAssessment
    def to_dict(self):return json_value(self)

class DurableTemporalSession(DurableJourneySession):
    """Bind immutable policy, persist event+composed result atomically, replay on open.
    Archive pagination is read-only and never restores live certainty after loss.
    Single-owner local plaintext database, no externally anchored hash or compaction.
    """
    def __init__(self,config,policy,db_path,clock=None,max_rows=100000,max_record_bytes=4*1024*1024):
        cfg=JourneyConfig.from_dict(config.to_dict() if isinstance(config,JourneyConfig) else config)
        if cfg.evaluation_scope!='channel' or not isinstance(policy,TemporalPolicy):
            raise ConfigurationError('temporal journal: channel with TemporalPolicy required')
        if type(max_record_bytes) is not int or not 1024<=max_record_bytes<=64*1024*1024:
            raise JournalError('max_record_bytes: invalid bound')
        self.policy=policy
        self.max_record_bytes=max_record_bytes
        super().__init__(cfg,db_path,clock=clock,max_rows=max_rows)
        self._bound_header=self._binding()
    def _binding(self):
        return encode(dict(schema=2,configuration_hash=self.config.configuration_hash,
            temporal_policy_hash=self.policy.policy_hash,temporal_policy=self.policy.to_dict(),
            max_rows=self.max_rows,max_record_bytes=self.max_record_bytes))
    def _guard_binding(self):
        if self.closed or self.tainted:raise JournalError('journal closed or tainted')
        if self._binding()!=self._bound_header:raise JournalError('temporal journal binding drift')
    def _record(self,kind,payload):
        self._guard_binding()
        return super()._record(kind,payload)
    def _validate_record(self,record):
        if len(record.encode('utf-8'))>self.max_record_bytes:
            raise JournalError('temporal journal record exceeds capacity')
    def _apply(self,kind,payload):
        if kind in ('ingest','ingest_temporal'):
            event=TrajectoryEvent.from_dict(payload)
            # Prevent historical as_of from seeing data received only later.
            if event.ingested_at!=self._receipt:
                # Exact retransmissions of already accepted, still-retained events
                # have original receipt provenance and cannot add new evidence.
                key=self.engine._key(event.tenant_id,event.trajectory_id)
                known=self.engine.state.peek(key,self._receipt)
                prior=known.events.get(event.event_id) if known is not None else None
                if prior is None or prior.to_dict()!=event.to_dict():
                    raise EventRejectedError('temporal journal: new event ingested_at must equal host receipt')
            old=self.engine.ingest(event)
            if kind=='ingest':return old
            # After event acceptance, any failure in composition is fatal, never a
            # side-effect-free rejection (base would otherwise leave memory ahead of disk).
            try:
                temporal=self.engine.assess_temporal(event.tenant_id,event.trajectory_id,self.policy)
            except Exception as exc:
                raise JournalError('temporal assessment failed after ingest') from exc
            return TemporalIngestResult(old,temporal)
        if kind=='assess_temporal':
            at=datetime.fromisoformat(payload['as_of']) if payload['as_of'] is not None else None
            return self.engine.assess_temporal(payload['tenant_id'],payload['trajectory_id'],self.policy,at)
        return super()._apply(kind,payload)
    def ingest_temporal(self,event):
        event=TrajectoryEvent.from_dict(event.to_dict() if isinstance(event,TrajectoryEvent) else event)
        return self._record('ingest_temporal',event.to_dict())
    def assess_temporal(self,tenant_id,trajectory_id,as_of=None):
        return self._record('assess_temporal',dict(tenant_id=tenant_id,trajectory_id=trajectory_id,
            as_of=aware(as_of,'as_of').isoformat() if as_of is not None else None))
    def read_episode_records(self,tenant_id,trajectory_id,episode_id=None,*,after_seq=0,limit=100):
        """One item per matching ledger row; exact previously committed snapshots."""
        self._guard_binding()
        self.engine._key(tenant_id,trajectory_id)
        if episode_id is not None:identifier(episode_id,'episode_id',EventRejectedError)
        if type(after_seq) is not int or after_seq<0 or type(limit) is not int or not 1<=limit<=200:
            raise JournalError('archive pagination invalid')
        records=[]
        for seq,record,digest in self._db.execute('SELECT seq,record,digest FROM ledger WHERE seq>? ORDER BY seq',(after_seq,)):
            data=json.loads(record)
            if data['kind'] not in ('ingest_temporal','assess_temporal'):continue
            a=data['assessment']['temporal'] if data['kind']=='ingest_temporal' else data['assessment']
            if a['tenant_id']!=tenant_id or a['trajectory_id']!=trajectory_id:continue
            episodes=[e for e in a['episode_lifecycle'] if episode_id is None or e['episode_id']==episode_id]
            if not episodes:continue
            records.append(dict(seq=seq,digest=digest,receipt=data['receipt'],evaluated_at=a['evaluated_at'],
                configuration_hash=a['configuration_hash'],temporal_policy_hash=a['temporal_policy_hash'],
                operational_verdict=a['operational_verdict'],episode=episodes[-1],episodes=episodes))
            if len(records)>limit:break
        more=len(records)>limit;records=records[:limit]
        return dict(records=records,has_more=more,next_after_seq=records[-1]['seq'] if records else after_seq)
