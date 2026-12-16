"""EXP-004.05: composition of three independent temporal assessments."""
from dataclasses import dataclass
from datetime import datetime
from .contracts import aware,json_value
from .errors import ConfigurationError
from .present import PresentPolicy,PresentAssessment,evaluate_present
from .history import HistoricalPolicy,HistoricalAssessment,_hash,evaluate_history
from .recovery import RecoveryPolicy,RecoveryAssessment,RecoveryEpisode,evaluate_recovery

@dataclass(frozen=True)
class TemporalPolicy:
    present:PresentPolicy
    historical:HistoricalPolicy
    recovery:RecoveryPolicy
    def __post_init__(self):
        if not isinstance(self.present,PresentPolicy) or not isinstance(self.historical,HistoricalPolicy) or not isinstance(self.recovery,RecoveryPolicy):
            raise ConfigurationError('temporal policy: explicit component policies required')
        if self.historical.horizon_seconds%self.present.bucket_seconds or self.recovery.confirmation_seconds%self.present.bucket_seconds:
            raise ConfigurationError('temporal policy: horizons must be whole buckets')
        if self.recovery.progress_groups>len({r.group for r in self.present.rules}) or set(self.recovery.tolerances)-{r.metric for r in self.present.rules}:
            raise ConfigurationError('temporal policy: recovery groups/tolerances incompatible')
    @classmethod
    def from_dict(cls,data):
        if not isinstance(data,dict) or set(data)!={'present','historical','recovery'}:
            raise ConfigurationError('temporal policy: invalid fields')
        return cls(PresentPolicy.from_dict(data['present']),HistoricalPolicy.from_dict(data['historical']),RecoveryPolicy.from_dict(data['recovery']))
    def to_dict(self):return json_value(self)
    @property
    def policy_hash(self):return _hash(self.to_dict())

@dataclass(frozen=True)
class OperationalVerdict:
    status:str
    reason_codes:tuple[str,...]
    evidence_event_ids:tuple[str,...]
    evidence_truncated:bool

@dataclass(frozen=True)
class TemporalAssessment:
    temporal_schema_version:str
    tenant_id:str
    journey_id:str
    journey_version:str
    trajectory_id:str
    configuration_hash:str
    temporal_policy_hash:str
    evaluated_at:datetime
    watermark:datetime|None
    present_state:PresentAssessment
    historical_context:HistoricalAssessment
    recovery_trajectory:RecoveryAssessment
    episode_lifecycle:tuple[RecoveryEpisode,...]
    episode_lineage_status:str
    unmatched_historical_episode_ids:tuple[str,...]
    operational_verdict:OperationalVerdict
    def to_dict(self):return json_value(self)

def compose(p,h,r,policy,*,watermark,max_evidence_refs):
    """Check identity, time, policy and compose without mutating input contracts."""
    if not isinstance(p,PresentAssessment) or not isinstance(h,HistoricalAssessment) or not isinstance(r,RecoveryAssessment) or not isinstance(policy,TemporalPolicy):
        raise ConfigurationError('composition: typed assessments and policy required')
    ident=('tenant_id','journey_id','journey_version','trajectory_id','configuration_hash','evaluated_at')
    if any(getattr(p,k)!=getattr(a,k) for k in ident for a in (h,r)):
        raise ConfigurationError('composition: identity or evaluation time mismatch')
    if (p.policy_hash!=policy.present.policy_hash or h.present_policy_hash!=p.policy_hash or r.present_policy_hash!=p.policy_hash or
        h.historical_policy_hash!=policy.historical.policy_hash or r.historical_policy_hash!=h.historical_policy_hash or
        r.recovery_policy_hash!=policy.recovery.policy_hash):
        raise ConfigurationError('composition: policy mismatch')
    if type(max_evidence_refs) is not int or max_evidence_refs<1:
        raise ConfigurationError('composition: positive evidence limit required')
    if watermark is not None and aware(watermark,'watermark')>p.evaluated_at:
        raise ConfigurationError('composition: future watermark')
    hids={e.episode_id for e in h.episodes};rids={e.episode_id for e in r.episodes}
    unmatched=tuple(sorted(hids-rids))
    lineage='UNRECONCILED' if unmatched or (rids and not hids) else 'MATCHED' if hids and rids else 'NO_EPISODE'
    reasons=[]
    # Positive current evidence has priority over recovery and historical memory.
    if p.status=='CRITICAL':status='CRITICAL';reasons.append('valid_current_critical')
    elif r.status=='RELAPSE' and p.status in ('DEGRADING','DEGRADED'):status='RELAPSE';reasons.append('observed_recurrence')
    elif p.status=='DEGRADED':status='DEGRADED';reasons.append('confirmed_current_degradation')
    elif p.status=='DEGRADING':status='DEGRADATION_EMERGING';reasons.append('current_degradation_emerging')
    elif p.status=='UNKNOWN':status='UNKNOWN';reasons.append('present_insufficient')
    elif p.status=='ANOMALOUS':status='MONITOR_ANOMALY';reasons.append('current_anomaly')
    elif p.status=='NOMINAL' and lineage=='UNRECONCILED':status='UNKNOWN';reasons.append('episode_lineage_unreconciled')
    elif p.status=='NOMINAL' and r.status=='UNKNOWN':status='UNKNOWN';reasons.append('recovery_insufficient')
    elif p.status=='NOMINAL' and r.status in ('CONVERGING','DECELERATING','ACTIVE_DEGRADATION'):
        status='RECOVERY_IN_PROGRESS';reasons.append('episode_not_confirmed_closed')
    elif p.status=='NOMINAL' and r.status=='RECOVERED' and r.episode_id in rids and any(e.episode_id==r.episode_id and e.status=='CLOSED_CONFIRMED' for e in r.episodes):
        status='RECOVERED';reasons.append('recovery_confirmed')
    elif p.status=='NOMINAL' and r.status=='NOT_APPLICABLE' and not any(e.status=='OPEN_UNCONFIRMED' for e in r.episodes):
        status='NOMINAL';reasons.append('nominal_current_no_known_active_episode')
    else:status='UNKNOWN';reasons.append('inconsistent_or_uncovered_combination')
    if h.coverage!='COMPLETE_WITHIN_HORIZON':reasons.append('historical_coverage_'+h.coverage.lower())
    if unmatched:reasons.append('unmatched_observed_episode')
    if rids and not hids:reasons.append('recovery_without_historical_anchor')
    if r.episodes_truncated:reasons.append('episode_ledger_truncated')
    if p.evidence_quality!='SUFFICIENT':reasons.append('present_evidence_'+p.evidence_quality.lower())
    refs=list(p.evidence_event_ids)+list(r.evidence_event_ids)
    for e in r.episodes:
        refs.extend(x for x in (e.started_event_id,e.confirmed_event_id) if x)
    for e in h.episodes:refs.extend((e.started_event_id,e.last_adverse_event_id))
    refs=tuple(dict.fromkeys(refs))
    verdict=OperationalVerdict(status,tuple(dict.fromkeys(reasons)),refs[:max_evidence_refs],
        len(refs)>max_evidence_refs or p.evidence_truncated or r.evidence_truncated or r.episodes_truncated)
    return TemporalAssessment('1',**{k:getattr(p,k) for k in ident},temporal_policy_hash=policy.policy_hash,
        watermark=watermark,present_state=p,historical_context=h,recovery_trajectory=r,
        episode_lifecycle=r.episodes,episode_lineage_status=lineage,
        unmatched_historical_episode_ids=unmatched,operational_verdict=verdict)

def evaluate_temporal(policy,events,*,evaluated_at,context_loss,identity,max_evidence_refs):
    snapshot=tuple(events)
    kwargs=dict(evaluated_at=evaluated_at,context_loss=context_loss,identity=identity,max_evidence_refs=max_evidence_refs)
    p=evaluate_present(policy.present,snapshot,**kwargs)
    h=evaluate_history(policy.present,policy.historical,snapshot,**kwargs)
    r=evaluate_recovery(policy.present,policy.historical,policy.recovery,snapshot,**kwargs)
    watermark=max((e.event_time for e in snapshot if e.event_time<=evaluated_at and e.ingested_at<=evaluated_at),default=None)
    return compose(p,h,r,policy,watermark=watermark,max_evidence_refs=max_evidence_refs)
