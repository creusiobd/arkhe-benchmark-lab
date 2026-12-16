"""Experimental fixed-deadline composition, not a production SDK entry point.

Keep original receipt times. No future evidence or post-deadline backfill.
Caller owns the durable seal and supplies an actual evaluation clock.
"""
from datetime import datetime, timedelta, timezone
from arkhe_trajectory.contracts import aware
from arkhe_trajectory.errors import ConfigurationError
from arkhe_trajectory.present import evaluate_present
from arkhe_trajectory.history import evaluate_history
from arkhe_trajectory.recovery import evaluate_recovery
from arkhe_trajectory.temporal import compose


def assess_sealed(policy, events, *, evaluated_at, bucket_end, delay_seconds,
                  context_loss, identity, max_evidence_refs):
    evaluated_at=aware(evaluated_at,'evaluated_at');bucket_end=aware(bucket_end,'bucket_end')
    cadence=policy.present.bucket_seconds
    if type(delay_seconds) is not int or not 0<=delay_seconds<cadence:
        raise ConfigurationError('invalid seal delay')
    delay=timedelta(seconds=delay_seconds)
    if (bucket_end-datetime(1970,1,1,tzinfo=timezone.utc))%timedelta(seconds=cadence):
        raise ConfigurationError('unaligned seal')
    if evaluated_at!=bucket_end+delay:
        raise ConfigurationError('evaluation must occur at explicit seal deadline')
    snapshot=tuple(e for e in events if e.event_time<=bucket_end and e.ingested_at<=evaluated_at)
    if any(any(getattr(e,k)!=identity[k] for k in ('tenant_id','journey_id','journey_version','trajectory_id')) for e in snapshot):
        raise ConfigurationError('seal identity mismatch')
    timely=tuple(e for e in snapshot if e.ingested_at<=e.event_time+delay)
    # No stale previous bucket may masquerade as the current bucket missing at seal.
    current=timely if any(e.event_time==bucket_end for e in timely) else ()
    kwargs=dict(evaluated_at=evaluated_at,context_loss=context_loss,identity=identity,max_evidence_refs=max_evidence_refs)
    p=evaluate_present(policy.present,current,**kwargs)
    h=evaluate_history(policy.present,policy.historical,snapshot,close_delay_seconds=delay_seconds,**kwargs)
    r=evaluate_recovery(policy.present,policy.historical,policy.recovery,snapshot,close_delay_seconds=delay_seconds,**kwargs)
    return compose(p,h,r,policy,watermark=max((e.event_time for e in timely),default=None),max_evidence_refs=max_evidence_refs)
