"""EXP-004.02: pure, opt-in channel present-state evaluator.

No extra engine, clock, history store or action authority. Policy is explicit,
and observations come from JourneyEngine's existing validated event state.
"""
from dataclasses import dataclass, fields
from datetime import datetime, timezone, timedelta
from hashlib import sha256
import json
import math
from .contracts import finite, identifier, json_value
from .errors import ConfigurationError

def _strict(cls, data):
    if not isinstance(data, dict) or set(data)-{f.name for f in fields(cls)}:
        raise ConfigurationError(f'{cls.__name__}: invalid fields')
    try:
        return cls(**data)
    except TypeError as exc:
        raise ConfigurationError(f'{cls.__name__}: invalid configuration') from exc

@dataclass(frozen=True)
class PresentRule:
    metric: str
    group: str
    warning_above: float
    healthy_at_most: float
    critical_above: float | None = None
    maximum: float | None = None
    minimum_samples: int = 1
    support_metric: str | None = None
    numerator_metric: str | None = None
    coverage_metric: str | None = None
    integer_value: bool = False
    slope_above: float | None = None
    def __post_init__(self):
        for name in ('metric','group','support_metric','numerator_metric','coverage_metric'):
            val=getattr(self,name)
            if val is not None or name in ('metric','group'):
                identifier(val,name,ConfigurationError)
        for name in ('warning_above','healthy_at_most','critical_above','maximum','slope_above'):
            val=getattr(self,name)
            if val is None and name in ('critical_above','maximum','slope_above'):
                continue
            if not finite(val) or val<0:raise ConfigurationError(f'{name}: nonnegative finite value required')
        if self.healthy_at_most>self.warning_above or (self.critical_above is not None and self.critical_above<self.warning_above):
            raise ConfigurationError('rule threshold ordering')
        if self.maximum is not None and max(self.warning_above,self.critical_above or 0)>self.maximum:
            raise ConfigurationError('threshold exceeds maximum')
        if type(self.minimum_samples) is not int or self.minimum_samples<1:
            raise ConfigurationError('minimum_samples: positive integer')
        if type(self.integer_value) is not bool or (self.numerator_metric is not None and (self.support_metric is None or self.maximum!=1)):
            raise ConfigurationError('ratio needs denominator and maximum=1')
        if self.minimum_samples>1 and not self.support_metric:
            raise ConfigurationError('support_metric required')
        names=[v for v in (self.metric,self.support_metric,self.numerator_metric,self.coverage_metric) if v is not None]
        if len(names)!=len(set(names)):raise ConfigurationError('rule field roles must be distinct')

@dataclass(frozen=True)
class PresentPolicy:
    policy_id: str
    version: str
    rules: tuple[PresentRule,...]
    bucket_seconds: int
    freshness_seconds: int
    trend_buckets: int = 3
    persistent_buckets: int = 2
    quorum_groups: int = 2
    def __post_init__(self):
        identifier(self.policy_id,'policy_id',ConfigurationError);identifier(self.version,'version',ConfigurationError)
        for name,lo,hi in (('bucket_seconds',1,86400),('freshness_seconds',1,86400),('trend_buckets',3,32),('persistent_buckets',2,32),('quorum_groups',2,32)):
            val=getattr(self,name)
            if type(val) is not int or not lo<=val<=hi:raise ConfigurationError(f'{name}: invalid integer bounds')
        if self.freshness_seconds<self.bucket_seconds:raise ConfigurationError('freshness must cover cadence')
        if not isinstance(self.rules,(tuple,list)) or not 1<=len(self.rules)<=64 or not all(isinstance(r,PresentRule) for r in self.rules):
            raise ConfigurationError('rules: 1..64 PresentRule values required')
        object.__setattr__(self,'rules',tuple(self.rules))
        if len({r.metric for r in self.rules})!=len(self.rules) or len({r.group for r in self.rules})<self.quorum_groups:
            raise ConfigurationError('unique metric and sufficient distinct groups required')
    @classmethod
    def from_dict(cls,data):
        if not isinstance(data,dict) or not isinstance(data.get('rules'),(list,tuple)):
            raise ConfigurationError('policy: object with rules required')
        return _strict(cls,dict(data,rules=tuple(_strict(PresentRule,r) for r in data['rules'])))
    def to_dict(self):return json_value(self)
    @property
    def policy_hash(self):
        return sha256(json.dumps(self.to_dict(),sort_keys=True,separators=(',',':'),allow_nan=False).encode()).hexdigest()

@dataclass(frozen=True)
class SignalEvidence:
    metric: str
    group: str
    value: float | None
    valid: bool
    reason: str
    sample_count: int | None
    warning: bool = False
    critical: bool = False
    healthy: bool = False

@dataclass(frozen=True)
class PresentAssessment:
    temporal_schema_version: str
    tenant_id: str
    journey_id: str
    journey_version: str
    trajectory_id: str
    configuration_hash: str
    policy_hash: str
    evaluated_at: datetime
    bucket_end: datetime | None
    bucket_age_seconds: float | None
    status: str
    evidence_quality: str
    signals: tuple[SignalEvidence,...]
    warning_groups: tuple[str,...] = ()
    critical_metrics: tuple[str,...] = ()
    evidence_event_ids: tuple[str,...] = ()
    evidence_truncated: bool = False
    reasons: tuple[str,...] = ()
    def to_dict(self):return json_value(self)

def _count(v):return finite(v) and v>=0 and v==int(v)

def _signal(rule, metrics):
    value=metrics.get(rule.metric)
    support=metrics.get(rule.support_metric) if rule.support_metric else None
    count=int(support) if rule.support_metric and _count(support) else None
    def invalid(reason):return SignalEvidence(rule.metric,rule.group,value,False,reason,count)
    if not finite(value):return invalid('missing_metric')
    if value<0 or (rule.maximum is not None and value>rule.maximum) or (rule.integer_value and not _count(value)):
        return invalid('invalid_range')
    if rule.support_metric and (count is None or count<rule.minimum_samples):return invalid('insufficient_samples')
    if rule.numerator_metric:
        num=metrics.get(rule.numerator_metric)
        if not _count(num) or count is None or count==0 or num>count:return invalid('invalid_ratio_counts')
        if not math.isclose(value,num/count,rel_tol=1e-9,abs_tol=1e-12):return invalid('ratio_count_mismatch')
    if rule.coverage_metric and metrics.get(rule.coverage_metric)!=1:return invalid('incomplete_coverage')
    return SignalEvidence(rule.metric,rule.group,value,True,'observed',count,value>rule.warning_above,
        rule.critical_above is not None and value>rule.critical_above,value<=rule.healthy_at_most)

def evaluate_present(policy, events, *, evaluated_at, context_loss, identity, max_evidence_refs):
    """Evaluate only data observed by evaluated_at; no mutation, no lookahead."""
    # Same-time events need identical evidence, otherwise fail closed for bucket.
    slots={}
    for e in events:
        if e.event_time<=evaluated_at and e.ingested_at<=evaluated_at:
            slots.setdefault(e.event_time,[]).append(e)
    end=max(slots,default=None)
    age=(evaluated_at-end).total_seconds() if end else None
    reasons=[]
    if context_loss:reasons.append(context_loss)
    used=set()
    epoch=datetime(1970,1,1,tzinfo=timezone.utc)
    step=timedelta(seconds=policy.bucket_seconds)
    cache={}
    def prior(t,i):
        try:return t-i*step
        except OverflowError:return None
    def bucket(t):
        if t in cache:return cache[t]
        es=sorted(slots.get(t,()),key=lambda e:e.event_id)
        if not es:
            cache[t]=(None,'missing_bucket');return cache[t]
        used.add(es[0].event_id)
        m=es[0].metrics
        if any(e.metrics!=m or e.dimensions!=es[0].dimensions for e in es[1:]):
            for e in es:used.add(e.event_id)
            result=(None,'conflicting_bucket')
        elif (t-epoch)%step or m.get('bucket_duration_s')!=policy.bucket_seconds or m.get('bucket_complete')!=1:
            result=(None,'invalid_bucket_interval')
        else:result=({r.metric:_signal(r,m) for r in policy.rules},None)
        cache[t]=result;return result
    def emit(status,quality,signals=(),groups=(),criticals=()):
        # Retain the current bucket evidence before supporting trend refs.
        current_ids=sorted(e.event_id for e in slots.get(end,()) if e.event_id in used)
        refs=tuple(current_ids+sorted(used-set(current_ids)))
        return PresentAssessment('1',**identity,policy_hash=policy.policy_hash,evaluated_at=evaluated_at,
            bucket_end=end,bucket_age_seconds=age,status=status,evidence_quality=quality,signals=tuple(signals),
            warning_groups=tuple(sorted(groups)),critical_metrics=tuple(sorted(criticals)),
            evidence_event_ids=refs[:max_evidence_refs],evidence_truncated=len(refs)>max_evidence_refs,
            reasons=tuple(dict.fromkeys(reasons)))
    if end is None or age>policy.freshness_seconds:
        reasons.append('no_observations' if end is None else 'stale_bucket')
        return emit('UNKNOWN','INSUFFICIENT')
    latest,err=bucket(end)
    if err:
        reasons.append(err);return emit('UNKNOWN','INSUFFICIENT')
    def slope(t,rule):
        if t is None:return None
        vals=[]
        for i in reversed(range(policy.trend_buckets)):
            sigs,_=bucket(prior(t,i))
            if sigs is None or not sigs[rule.metric].valid:return None
            vals.append(sigs[rule.metric].value)
        # Regular, contiguous buckets: centered least-squares in metric/second.
        center=(len(vals)-1)/2
        try:
            v=math.fsum((i-center)*val for i,val in enumerate(vals))/(policy.bucket_seconds*math.fsum((i-center)**2 for i in range(len(vals))))
            return v if math.isfinite(v) else None
        except (OverflowError,ValueError):return None
    def groups_at(t):
        if t is None:return set()
        sigs,_=bucket(t)
        if sigs is None:return set()
        groups={s.group for s in sigs.values() if s.valid and s.warning}
        for rule in policy.rules:
            if rule.slope_above is not None and all((v:=slope(prior(t,i),rule)) is not None and v>rule.slope_above for i in range(policy.persistent_buckets)):
                groups.add(rule.group)
        return groups
    signals=tuple(latest[r.metric] for r in policy.rules)
    for s in signals:
        if not s.valid:reasons.append(s.metric+':'+s.reason)
    valid=sum(s.valid for s in signals)
    quality='SUFFICIENT' if valid==len(signals) and not context_loss else 'PARTIAL' if valid else 'INSUFFICIENT'
    criticals={s.metric for s in signals if s.valid and s.critical}
    groups=groups_at(end)
    if criticals:return emit('CRITICAL',quality,signals,groups,criticals)
    # Loss prevents contextual assertions. Positive critical evidence stays visible.
    if context_loss:return emit('UNKNOWN',quality,signals,groups)
    persistent=set(groups)
    for i in range(1,policy.persistent_buckets):
        persistent &= groups_at(prior(end,i))
    if len(persistent)>=policy.quorum_groups:status='DEGRADED'
    elif len(groups)>=policy.quorum_groups:status='DEGRADING'
    elif persistent and any(s.valid and s.warning and s.group in persistent and (v:=slope(end,r)) is not None and v>0
                            for r,s in ((r,latest[r.metric]) for r in policy.rules)):
        status='DEGRADING'
    elif groups:status='ANOMALOUS'
    elif quality!='SUFFICIENT':status='UNKNOWN'
    else:status='NOMINAL'
    return emit(status,quality,signals,groups,criticals)
