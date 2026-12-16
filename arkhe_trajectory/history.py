"""EXP-004.03: bounded retrospective episode reconstruction, not recovery.
No second engine or state store; facts retain their source and temporal limits.
"""
from dataclasses import dataclass, fields
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
from .contracts import identifier, json_value
from .errors import ConfigurationError
from .present import evaluate_present

def _hash(value):
    return sha256(json.dumps(value,sort_keys=True,separators=(',',':'),allow_nan=False).encode()).hexdigest()

@dataclass(frozen=True)
class HistoricalPolicy:
    policy_id: str
    version: str
    horizon_seconds: int
    max_scan_buckets: int
    max_milestones: int
    def __post_init__(self):
        identifier(self.policy_id,'policy_id',ConfigurationError);identifier(self.version,'version',ConfigurationError)
        for name,limit in [('horizon_seconds',86400),('max_scan_buckets',4096),('max_milestones',512)]:
            val=getattr(self,name)
            if type(val) is not int or not 1<=val<=limit:raise ConfigurationError(f'{name}: invalid bounds')
    @classmethod
    def from_dict(cls,data):
        if not isinstance(data,dict) or set(data)!={f.name for f in fields(cls)}:
            raise ConfigurationError('historical policy: explicit fields required')
        return cls(**data)
    def to_dict(self):return json_value(self)
    @property
    def policy_hash(self):return _hash(self.to_dict())

@dataclass(frozen=True)
class HistoricalSignal:
    metric: str
    valid_buckets: int
    warning_buckets: int
    critical_buckets: int
    peak: float
    peak_at: datetime
    peak_event_id: str
    last_value: float
    last_at: datetime
    weighted_ratio: float | None
    mean_bucket_ratio: float | None
    numerator_total: int | None
    denominator_total: int | None

@dataclass(frozen=True)
class Milestone:
    at: datetime
    kind: str
    event_id: str | None
    detail: str

@dataclass(frozen=True)
class Episode:
    episode_id: str
    status: str
    started_at: datetime
    last_adverse_at: datetime
    ended_at: datetime | None
    maximum_status: str
    onset_pattern: str
    left_censored: bool
    started_before_horizon: bool
    coverage_interrupted: bool
    adverse_buckets: int
    renewed_pressure_count: int
    nominal_since: datetime | None
    started_event_id: str
    last_adverse_event_id: str
    peaks: tuple[HistoricalSignal,...]

@dataclass(frozen=True)
class HistoricalAssessment:
    temporal_schema_version: str
    tenant_id: str
    journey_id: str
    journey_version: str
    trajectory_id: str
    configuration_hash: str
    present_policy_hash: str
    historical_policy_hash: str
    evaluated_at: datetime
    horizon_start_exclusive: datetime
    horizon_end: datetime
    scan_start: datetime
    coverage: str
    expected_buckets: int
    covered_buckets: int
    missing_buckets: int
    invalid_buckets: int
    late_buckets: int
    partial_buckets: int
    unscanned_buckets: int
    signals: tuple[HistoricalSignal,...]
    episodes: tuple[Episode,...]
    milestones: tuple[Milestone,...]
    milestones_truncated: bool
    reasons: tuple[str,...]
    inferred_relationships: tuple=()
    causal_hypotheses: tuple=()
    def to_dict(self):return json_value(self)

def _minus(t,d):
    try:return t-d
    except OverflowError:return datetime.min.replace(tzinfo=timezone.utc)

class _Summary:
    def __init__(self,rule):
        self.rule=rule;self.n=self.w=self.c=0;self.peak=None;self.total_num=self.total_den=0;self.mean=0.
    def add(self,s,event,t):
        if not s.valid:return
        self.n+=1;self.w+=int(s.warning);self.c+=int(s.critical)
        if self.peak is None or s.value>self.peak:
            self.peak=s.value;self.peak_at=t;self.peak_ref=event.event_id
        self.last=s.value;self.last_at=t
        if self.rule.numerator_metric:
            self.total_num+=int(event.metrics[self.rule.numerator_metric])
            self.total_den+=int(event.metrics[self.rule.support_metric])
            self.mean+=(s.value-self.mean)/self.n
    def result(self):
        if not self.n:return None
        ratio=self.rule.numerator_metric is not None
        return HistoricalSignal(self.rule.metric,self.n,self.w,self.c,self.peak,self.peak_at,self.peak_ref,self.last,self.last_at,
            self.total_num/self.total_den if ratio and self.total_den else None,self.mean if ratio else None,
            self.total_num if ratio else None,self.total_den if ratio else None)

ADVERSE={'DEGRADING':1,'DEGRADED':2,'CRITICAL':3}

def evaluate_history(present,policy,events,*,evaluated_at,context_loss,identity,max_evidence_refs,close_delay_seconds=0):
    """Reconstruct observations known at each aligned bucket close.
    Optional close delay is evaluated against actual receipt; default zero
    preserves the original event-time close contract.

    Later receipts are disclosed, not backfilled into earlier classifications.
    Scan retained older buckets to preserve an unconfirmed episode anchor;
    if scan/retention is lost, lineage is explicitly incomplete.
    """
    if policy.horizon_seconds%present.bucket_seconds:
        raise ConfigurationError('historical horizon must be whole buckets')
    if type(close_delay_seconds) is not int or not 0<=close_delay_seconds<present.bucket_seconds:
        raise ConfigurationError('invalid bucket close delay')
    close_delay=timedelta(seconds=close_delay_seconds)
    step=timedelta(seconds=present.bucket_seconds)
    epoch=datetime(1970,1,1,tzinfo=timezone.utc)
    end=_minus(evaluated_at,(evaluated_at-epoch)%step)
    if close_delay_seconds and evaluated_at!=end+close_delay:
        raise ConfigurationError('evaluation must occur at bucket close deadline')
    horizon_start=_minus(end,timedelta(seconds=policy.horizon_seconds))
    expected=policy.horizon_seconds//present.bucket_seconds
    first=_minus(end,(expected-1)*step)
    visible=sorted((e for e in events if e.event_time<=evaluated_at and e.ingested_at<=evaluated_at),
                   key=lambda e:(e.event_time,e.event_id))
    by_time={};late={};unaligned=0
    for e in visible:
        if (e.event_time-epoch)%step:
            unaligned+=1;continue
        if e.event_time>end:continue
        if e.ingested_at>e.event_time+close_delay:late.setdefault(e.event_time,[]).append(e)
        else:by_time.setdefault(e.event_time,[]).append(e)
    aligned=set(by_time)|set(late)
    wanted=min([first,*aligned])
    limit=_minus(end,(policy.max_scan_buckets-1)*step)
    scan_start=max(wanted,limit)
    reasons=[]
    if context_loss:reasons.append(context_loss)
    if wanted<limit:reasons.append('scan_limit')
    if unaligned:reasons.append('unaligned_observations')
    scan_steps=min(policy.max_scan_buckets,int((end-scan_start)//step)+1)
    unscanned=max(0,expected-min(expected,scan_steps))
    # Date-min horizon underflow also cannot pretend full coverage.
    counters={'covered':0,'missing':0,'invalid':0,'partial':0,'late':0}
    sums={r.metric:_Summary(r) for r in present.rules}; ep=None; prev=None
    milestones=[]; marker_seen=set(); prefix=[]; any_valid=False
    def mark(t,kind,event_id,detail):milestones.append(Milestone(t,kind,event_id,detail))
    for i in range(scan_steps):
        t=scan_start+i*step
        inside=t>horizon_start or (horizon_start==datetime.min.replace(tzinfo=timezone.utc) and t==horizon_start)
        es=by_time.get(t,[])
        if t in late:
            if inside:counters['late']+=1
            mark(t,'LATE_RECEIPT',late[t][0].event_id,f'{len(late[t])} late observation(s); not backfilled into closed bucket')
        if not es:
            if inside:counters['missing']+=1
            if prev!='UNKNOWN':mark(t,'COVERAGE_GAP',None,'missing on-time bucket')
            if ep:ep['coverage_interrupted']=True;ep['nominal_since']=None
            prev='UNKNOWN';continue
        prefix.extend(es)
        a=evaluate_present(present,prefix,evaluated_at=min(t+close_delay,evaluated_at),context_loss=None,identity=identity,max_evidence_refs=max_evidence_refs)
        current=es[0]
        if not a.signals:
            if inside:counters['invalid']+=1
            mark(t,'INVALID_BUCKET',current.event_id,';'.join(a.reasons))
        elif a.evidence_quality=='SUFFICIENT':
            if inside:counters['covered']+=1
            if inside:any_valid=True
        else:
            if inside:counters['partial']+=1
            if inside and any(s.valid for s in a.signals):any_valid=True
        if t in late:
            # Even a complete on-time bucket has unresolved late evidence.
            if ep:ep['coverage_interrupted']=True
        if a.status!=prev:
            mark(t,'STATE_OBSERVED',current.event_id,a.status)
        if a.signals:
            for s in a.signals:
                if inside:sums[s.metric].add(s,current,t)
            # Change markers are host-reported context, not proof of causality.
            for e in es:
                kind=e.dimensions.get('change_kind');ref=e.dimensions.get('change_id')
                if kind in ('deployment','configuration_change','incident_marker') and isinstance(ref,str) and 0<len(ref)<=256 and all(ord(c)>=32 and ord(c)!=127 for c in ref):
                    if (kind,ref) not in marker_seen:
                        marker_seen.add((kind,ref));mark(t,'REPORTED_CHANGE',e.event_id,kind+':'+ref)
        if a.status in ADVERSE:
            if ep is None:
                ep=dict(episode_id=_hash(dict(identity,present_policy_hash=present.policy_hash,start=t.isoformat())),
                    status='OPEN_UNCONFIRMED',started_at=t,last_adverse_at=t,ended_at=None,maximum_status=a.status,
                    onset_pattern='ABRUPT_OBSERVED' if prev=='NOMINAL' and a.status=='CRITICAL' else 'PROGRESSIVE_OBSERVED' if prev=='ANOMALOUS' or a.status=='DEGRADING' and prev=='NOMINAL' else 'INDETERMINATE',
                    left_censored=prev in (None,'UNKNOWN') or context_loss is not None or wanted<limit,
                    started_before_horizon=not inside,coverage_interrupted=False,adverse_buckets=0,renewed_pressure_count=0,
                    nominal_since=None,started_event_id=current.event_id,last_adverse_event_id=current.event_id,
                    peaks={r.metric:_Summary(r) for r in present.rules})
                mark(t,'EPISODE_OBSERVED',current.event_id,ep['episode_id'])
            elif ep['nominal_since'] is not None:
                ep['renewed_pressure_count']+=1;mark(t,'RENEWED_PRESSURE',current.event_id,'not a confirmed relapse')
            ep['last_adverse_at']=t;ep['last_adverse_event_id']=current.event_id;ep['adverse_buckets']+=1
            if ADVERSE[a.status]>ADVERSE[ep['maximum_status']]:ep['maximum_status']=a.status
            ep['nominal_since']=None
        elif ep:
            if a.status=='NOMINAL' and t not in late:
                if ep['nominal_since'] is None:
                    ep['nominal_since']=t;mark(t,'NOMINAL_OBSERVED',current.event_id,'not confirmed recovery')
            else:ep['nominal_since']=None
        if ep:
            if a.evidence_quality!='SUFFICIENT' or t in late:ep['coverage_interrupted']=True
            for s in a.signals:ep['peaks'][s.metric].add(s,current,t)
        prev=a.status
    counted=counters['covered']+counters['partial']+counters['missing']+counters['invalid']
    unscanned=max(unscanned,expected-counted)
    if counters['missing']:reasons.append('missing_buckets')
    if counters['invalid']:reasons.append('invalid_buckets')
    if counters['partial']:reasons.append('partial_buckets')
    if counters['late']:reasons.append('late_receipts')
    if unscanned:reasons.append('unscanned_buckets')
    coverage='COMPLETE_WITHIN_HORIZON' if counters['covered']==expected and not reasons else 'PARTIAL' if any_valid else 'UNKNOWN'
    if ep:
        if context_loss or wanted<limit:ep['coverage_interrupted']=True
        ep['peaks']=tuple(x for v in ep['peaks'].values() if (x:=v.result()) is not None)
    capped=len(milestones)>policy.max_milestones
    if capped:
        # retain start and most recent evidence; never imply complete timeline
        n=policy.max_milestones
        milestones=milestones[:1]+(milestones[-(n-1):] if n>1 else [])
    return HistoricalAssessment('1',**identity,present_policy_hash=present.policy_hash,historical_policy_hash=policy.policy_hash,
        evaluated_at=evaluated_at,horizon_start_exclusive=horizon_start,horizon_end=end,scan_start=scan_start,coverage=coverage,
        expected_buckets=expected,covered_buckets=counters['covered'],missing_buckets=counters['missing'],
        invalid_buckets=counters['invalid'],late_buckets=counters['late'],partial_buckets=counters['partial'],unscanned_buckets=unscanned,
        signals=tuple(x for v in sums.values() if (x:=v.result()) is not None),episodes=(Episode(**ep),) if ep else (),
        milestones=tuple(milestones),milestones_truncated=capped,reasons=tuple(dict.fromkeys(reasons)))
