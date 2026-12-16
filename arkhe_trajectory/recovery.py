"""EXP-004.04: deterministic, opt-in recovery reducer over retained evidence.

A closed episode in this retrospective ledger is not a durable journal entry.
Never mutates the present or historical assessment, nor executes actions.
"""
from dataclasses import dataclass, fields, field
from datetime import datetime,timedelta,timezone
from types import MappingProxyType
from collections.abc import Mapping
from .contracts import identifier, finite, json_value
from .errors import ConfigurationError
from .history import _hash, _minus, ADVERSE
from .present import evaluate_present

@dataclass(frozen=True)
class RecoveryPolicy:
    policy_id:str
    version:str
    confirmation_seconds:int
    relapse_seconds:int
    load_metric:str
    minimum_load:int
    progress_buckets:int
    progress_groups:int
    max_episodes:int
    tolerances:Mapping[str,float]=field(default_factory=dict)
    def __post_init__(self):
        for name in ('policy_id','version','load_metric'):
            identifier(getattr(self,name),name,ConfigurationError)
        for name,low,high in [('confirmation_seconds',1,86400),('relapse_seconds',0,86400),
                              ('minimum_load',1,1000000000),('progress_buckets',2,32),
                              ('progress_groups',2,64),('max_episodes',1,512)]:
            v=getattr(self,name)
            if type(v) is not int or not low<=v<=high:raise ConfigurationError(f'{name}: invalid bounds')
        if not isinstance(self.tolerances,Mapping) or len(self.tolerances)>64:
            raise ConfigurationError('tolerances: mapping required')
        for k,v in self.tolerances.items():
            identifier(k,'tolerance metric',ConfigurationError)
            if not finite(v) or v<0:raise ConfigurationError('tolerance: finite nonnegative value required')
        object.__setattr__(self,'tolerances',MappingProxyType(dict(self.tolerances)))
    @classmethod
    def from_dict(cls,data):
        required={f.name for f in fields(cls)}-{'tolerances'}
        if not isinstance(data,dict) or required-set(data) or set(data)-required-{'tolerances'}:
            raise ConfigurationError('recovery policy: explicit fields required')
        return cls(**data)
    def to_dict(self):return json_value(self)
    @property
    def policy_hash(self):return _hash(self.to_dict())

@dataclass(frozen=True)
class RecoveryEpisode:
    episode_id:str
    status:str
    started_at:datetime
    last_adverse_at:datetime
    recovered_at:datetime|None
    relapse_of:str|None
    relapse_count:int
    started_event_id:str
    confirmed_event_id:str|None
    left_censored:bool

@dataclass(frozen=True)
class RecoveryAssessment:
    temporal_schema_version:str
    tenant_id:str
    journey_id:str
    journey_version:str
    trajectory_id:str
    configuration_hash:str
    present_policy_hash:str
    historical_policy_hash:str
    recovery_policy_hash:str
    evaluated_at:datetime
    bucket_end:datetime
    status:str
    episode_id:str|None
    contiguous_healthy_seconds:int
    load_representative:bool|None
    last_confirmed_at:datetime|None
    observed_present_status:str
    evidence_quality:str
    episodes:tuple[RecoveryEpisode,...]
    episodes_truncated:bool
    reasons:tuple[str,...]
    evidence_event_ids:tuple[str,...]
    evidence_truncated:bool
    def to_dict(self):return json_value(self)

def _progress(before,after,present,policy):
    if before is None or before.evidence_quality!='SUFFICIENT' or after.evidence_quality!='SUFFICIENT':
        return False,False
    old={s.metric:s for s in before.signals};new={s.metric:s for s in after.signals}
    groups={};worsened=False;critical_worse=False
    for r in present.rules:
        a,b=old.get(r.metric),new.get(r.metric)
        if not a or not b or not a.valid or not b.valid:return False,False
        tol=policy.tolerances.get(r.metric,0)
        worse=b.value>a.value+tol
        improved=a.value>r.healthy_at_most and b.value<a.value-tol
        g=groups.setdefault(r.group,[False,False]);g[0]|=improved;g[1]|=worse
        # New adverse movement, not merely a harmless gauge fluctuation.
        worsened|=worse and (b.warning or b.critical)
        critical_worse|=worse and b.critical
    rank=lambda a:ADVERSE.get(a.status,0)
    return (sum(yes and not no for yes,no in groups.values())>=policy.progress_groups and
            not critical_worse and rank(after)<=rank(before)),(worsened or rank(after)>rank(before))

def evaluate_recovery(present,historical,policy,events,*,evaluated_at,context_loss,identity,max_evidence_refs,close_delay_seconds=0):
    cadence=present.bucket_seconds
    if historical.horizon_seconds%cadence or policy.confirmation_seconds%cadence:
        raise ConfigurationError('recovery confirmation and history must be whole buckets')
    if policy.progress_groups>len({r.group for r in present.rules}) or set(policy.tolerances)-{r.metric for r in present.rules}:
        raise ConfigurationError('recovery progress groups/tolerances incompatible with present policy')
    if type(close_delay_seconds) is not int or not 0<=close_delay_seconds<present.bucket_seconds:
        raise ConfigurationError('invalid bucket close delay')
    close_delay=timedelta(seconds=close_delay_seconds)
    step=timedelta(seconds=cadence);epoch=datetime(1970,1,1,tzinfo=timezone.utc)
    end=_minus(evaluated_at,(evaluated_at-epoch)%step)
    if close_delay_seconds and evaluated_at!=end+close_delay:
        raise ConfigurationError('evaluation must occur at bucket close deadline')
    visible=sorted((e for e in events if e.event_time<=end and e.ingested_at<=evaluated_at),key=lambda e:(e.event_time,e.event_id))
    slots={};late=set();unaligned=False
    for e in visible:
        if (e.event_time-epoch)%step:unaligned=True;continue
        if e.ingested_at>e.event_time+close_delay:late.add(e.event_time)
        else:slots.setdefault(e.event_time,[]).append(e)
    # At minimum inspect newest bucket; do not invent missing observations before first retained datum.
    wanted=min([end,*slots,*late]);limit=_minus(end,(historical.max_scan_buckets-1)*step)
    begin=max(wanted,limit);lost=bool(context_loss or wanted<limit or unaligned)
    global_reasons=[]
    if context_loss:global_reasons.append(context_loss)
    if wanted<limit:global_reasons.append('scan_limit')
    if unaligned:global_reasons.append('unaligned_observations')
    prefix=[];ledger=[];active=None;status='UNKNOWN';streak=progress=0
    prev=None;previous_state='UNKNOWN';last_confirmed=None
    reasons=[];load=None;last_a=None;refs=[];ref_truncated=False
    progress_refs=[];confirmation_refs=[]
    def append_refs(dst,src):
        for x in src:
            if x not in dst:dst.append(x)
    def open_episode(t,ref,relapse_of=None):
        row=dict(episode_id=_hash(dict(identity,present_policy_hash=present.policy_hash,start=t.isoformat())),
                 status='OPEN_UNCONFIRMED',started_at=t,last_adverse_at=t,recovered_at=None,relapse_of=relapse_of,
                 relapse_count=0,started_event_id=ref,confirmed_event_id=None,left_censored=prev is None or prev.status=='UNKNOWN' or lost)
        ledger.append(row);return row
    for i in range(min(historical.max_scan_buckets,int((end-begin)//step)+1)):
        t=begin+i*step;es=slots.get(t,[])
        reasons=[];load=None;last_a=None;refs=[];ref_truncated=False
        previous_state=status
        if not es:
            status='UNKNOWN';streak=progress=0;prev=None
            confirmation_refs=[];progress_refs=[]
            reasons.append('late_only_bucket' if t in late else 'missing_bucket')
            continue
        prefix.extend(es)
        a=evaluate_present(present,prefix,evaluated_at=min(t+close_delay,evaluated_at),context_loss=None,identity=identity,max_evidence_refs=max_evidence_refs)
        last_a=a;refs=list(a.evidence_event_ids);ref_truncated=a.evidence_truncated
        ev=es[0];count=ev.metrics.get(policy.load_metric)
        load=bool(finite(count) and count>=policy.minimum_load and count==int(count)) if count is not None else None
        if not a.signals:load=None
        reliable=a.evidence_quality=='SUFFICIENT' and t not in late and not lost
        healthy=reliable and a.status=='NOMINAL' and all(s.valid and s.healthy for s in a.signals) and load is True
        adverse=a.status in ADVERSE
        progressing,worsening=_progress(prev,a,present,policy)
        # No credit from an untrusted or missing bucket, even if clocks advance.
        if not reliable or load is not True:
            if not reliable:reasons.append('late_receipt' if t in late else 'evidence_incomplete')
            if load is not True:reasons.append('load_not_representative' if load is False else 'load_unknown')
        if not reliable or load is not True:
            progress=0;progress_refs=[]
        elif progressing:
            progress+=1
            if prev is not None:append_refs(progress_refs,prev.evidence_event_ids)
            append_refs(progress_refs,a.evidence_event_ids)
        else:progress=0;progress_refs=[]
        if adverse:
            streak=0;confirmation_refs=[]
            if active is None:
                prior_closed=ledger[-1] if ledger and ledger[-1]['recovered_at'] is not None else None
                linked=prior_closed is not None and (t-prior_closed['recovered_at']).total_seconds()<=policy.relapse_seconds
                active=open_episode(t,ev.event_id,prior_closed['episode_id'] if linked else None)
                status='RELAPSE' if linked else 'ACTIVE_DEGRADATION'
                if linked:active['relapse_count']+=1
            else:
                active['last_adverse_at']=t
                if previous_state=='CONVERGING' or (previous_state=='DECELERATING' and worsening):
                    status='RELAPSE';active['relapse_count']+=1
                elif progress>=policy.progress_buckets:status='DECELERATING'
                else:status='ACTIVE_DEGRADATION'
            if status=='DECELERATING':append_refs(refs,progress_refs)
        elif active is not None:
            if not reliable or load is not True:
                status='UNKNOWN';streak=0;confirmation_refs=[]
            elif healthy:
                if previous_state!='CONVERGING':streak=0;confirmation_refs=[]
                streak+=cadence;append_refs(confirmation_refs,a.evidence_event_ids);append_refs(refs,confirmation_refs)
                status='CONVERGING'
                if streak>=policy.confirmation_seconds:
                    status='RECOVERED';active['status']='CLOSED_CONFIRMED';active['recovered_at']=t
                    active['confirmed_event_id']=ev.event_id;last_confirmed=t;active=None
            else:
                streak=0;confirmation_refs=[]
                status='DECELERATING' if progress>=policy.progress_buckets else 'ACTIVE_DEGRADATION'
                if status=='DECELERATING':append_refs(refs,progress_refs)
        elif ledger and ledger[-1]['recovered_at'] is not None and (t-ledger[-1]['recovered_at']).total_seconds()<=policy.relapse_seconds:
            if healthy:
                if previous_state=='RECOVERED':
                    streak=policy.confirmation_seconds;status='RECOVERED'
                else:
                    streak+=cadence;append_refs(confirmation_refs,a.evidence_event_ids)
                    status='RECOVERED' if streak>=policy.confirmation_seconds else 'UNKNOWN'
                    if status=='RECOVERED':last_confirmed=t
                append_refs(refs,confirmation_refs)
            else:status='UNKNOWN';streak=0;confirmation_refs=[]
        else:
            streak=0;confirmation_refs=[]
            status='NOT_APPLICABLE' if reliable and a.status!='UNKNOWN' else 'UNKNOWN'
            if status=='NOT_APPLICABLE':reasons.append('no_active_episode_in_retained_observations')
        prev=a if reliable and load is True else None
    if lost and (last_a is None or last_a.status not in ADVERSE):
        status='UNKNOWN';streak=0;confirmation_refs=[]
    if status=='RECOVERED' and last_confirmed is None:
        status='UNKNOWN';streak=0
    # Current proof first, then supporting references. Repeated evaluations do not add credit.
    refs=tuple(dict.fromkeys(refs))
    episode_id=(active['episode_id'] if active else ledger[-1]['episode_id'] if ledger and status!='NOT_APPLICABLE' else None)
    return RecoveryAssessment('1',**identity,present_policy_hash=present.policy_hash,historical_policy_hash=historical.policy_hash,
        recovery_policy_hash=policy.policy_hash,evaluated_at=evaluated_at,bucket_end=end,status=status,episode_id=episode_id,
        contiguous_healthy_seconds=min(streak,policy.confirmation_seconds),load_representative=load,last_confirmed_at=last_confirmed,
        observed_present_status=last_a.status if last_a else 'UNKNOWN',evidence_quality=last_a.evidence_quality if last_a and not lost and end not in late and load is not None else 'PARTIAL' if last_a and any(s.valid for s in last_a.signals) else 'INSUFFICIENT',
        episodes=tuple(RecoveryEpisode(**x) for x in ledger[-policy.max_episodes:]),episodes_truncated=len(ledger)>policy.max_episodes,
        reasons=tuple(dict.fromkeys(global_reasons+reasons)),evidence_event_ids=refs[:max_evidence_refs],
        evidence_truncated=ref_truncated or len(refs)>max_evidence_refs)
