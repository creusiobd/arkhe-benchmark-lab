"""Deterministic candidate experiment, independent of frozen parent implementation."""
import argparse,json,sys
from collections import Counter
from pathlib import Path
from datetime import timedelta
ROOT=Path(__file__).resolve().parent
PARENT=ROOT.parent/'exp004-09-04'
sys.path.insert(0,str(PARENT))
from durable_watermark import at,CHANNEL,canonical,sha
from cumulative_contract import WindowProjection
from arkhe_trajectory import JourneyEngine
from adapter import event
from run_contract import metrics
from simulator import Simulator,SCENARIOS
from sealed_temporal import assess_sealed


def identity(cfg):
    return dict(tenant_id=cfg.tenant_id,journey_id=cfg.journey_id,journey_version=cfg.version,
                trajectory_id=CHANNEL,configuration_hash=cfg.configuration_hash)


def semantic(a):
    # Actual evaluation-time metadata is expressly not evidence equivalence.
    d=a.to_dict()
    del d['evaluated_at']
    for field in ('present_state','historical_context','recovery_trajectory'):
        del d[field]['evaluated_at']
    del d['present_state']['bucket_age_seconds']
    return d


def candidate(cfg,policy,events,end,loss=None):
    return assess_sealed(policy,events,bucket_end=at(end),evaluated_at=at(end+5),delay_seconds=5,
                         context_loss=loss,identity=identity(cfg),max_evidence_refs=cfg.max_evidence_refs)


def run(out):
    core=WindowProjection().histogram.core;cfg=core.cfg;policy=core.policy
    reference={};stats={};rows=[]
    profiles=[str(x) for x in range(6)]+['mixed']
    for scenario in SCENARIOS:
        now=[at(0)];baseline=JourneyEngine(cfg,clock=lambda:now[0]);snapshots={k:[] for k in profiles}
        for w in Simulator(scenario,108).run()['windows']:
            end=int(w['t_s']);m=metrics(w);now[0]=at(end)
            baseline.ingest(event(cfg,CHANNEL,at(end),m,at(end)))
            a=baseline.assess_temporal(cfg.tenant_id,CHANNEL,policy);reference[scenario,end]=a
            ref=semantic(a)
            for profile in profiles:
                n=end//10%6 if profile=='mixed' else int(profile)
                e=event(cfg,CHANNEL,at(end),m,at(end+n));snapshots[profile].append(e)
                b=candidate(cfg,policy,snapshots[profile],end);eq=semantic(b)==ref
                assert b.evaluated_at==at(end+5) and b.present_state.bucket_age_seconds==5
                assert e.ingested_at==at(end+n)
                st=stats.setdefault(profile,Counter());st['windows']+=1;st['semantic_equal']+=eq
                st['verdict_equal']+=a.operational_verdict.status==b.operational_verdict.status
                rows.append(dict(profile=profile,scenario=scenario,end=end,receipt=end+n,evaluation=end+5,event_id=e.event_id,
                    input_sha256=sha(canonical(e.to_dict())),reference_sha256=sha(canonical(ref)),candidate_sha256=sha(canonical(semantic(b))),
                    assessment_sha256=sha(canonical(b.to_dict())),verdict=b.operational_verdict.status,semantic_equal=eq))
    parent={};host=[]
    for line in (PARENT/'evidence/records.jsonl').read_text().splitlines():
        r=json.loads(line);scenario=r['scenario'];profile=r['profile'];end=r['end'];m=r['metrics'];key=(scenario,profile)
        events=parent.setdefault(key,[])
        if m:events.append(event(cfg,CHANNEL,at(end),m,at(end+5)))
        a=reference[scenario,end];b=candidate(cfg,policy,events,end,'transport_visibility_degraded' if r['current_continuity']=='LOST' else None)
        eq=semantic(a)==semantic(b);critical=a.operational_verdict.status=='CRITICAL';downgrade=critical and b.operational_verdict.status!='CRITICAL'
        st=stats.setdefault('host_'+profile,Counter());st['windows']+=1;st['semantic_equal']+=eq;st['reference_critical']+=critical
        st['observed_critical']+=b.operational_verdict.status=='CRITICAL';st['critical_downgrades']+=downgrade
        st['critical_downgrades_flagged']+=downgrade and r['visibility']=='DEGRADED'
        host.append(dict(scenario=scenario,profile=profile,end=end,source_visibility=r['visibility'],source_continuity=r['current_continuity'],
             source_frame_sha256=r['frame_sha256'],projected_receipt=end+5 if m else None,evaluation=end+5,semantic_equal=eq,
             reference_verdict=a.operational_verdict.status,verdict=b.operational_verdict.status,assessment_sha256=sha(canonical(b.to_dict()))))
    passed=all(stats[k]['windows']==stats[k]['semantic_equal']==stats[k]['verdict_equal']==112 for k in profiles)
    passed &= stats['host_control']['windows']==stats['host_control']['semantic_equal']==112
    passed &= stats['host_interrupted']['windows']==112 and stats['host_interrupted']['critical_downgrades']==stats['host_interrupted']['critical_downgrades_flagged']
    legacy=json.loads((PARENT/'evidence/delay-diagnosis.json').read_text());assert legacy['changed']==71
    summary=dict(seed=108,delay_seconds=5,profiles={k:dict(v) for k,v in stats.items()},legacy_changed=legacy['changed'],passed=bool(passed))
    out.mkdir(parents=True,exist_ok=True)
    for name,data in [('records.jsonl',rows),('host-records.jsonl',host)]:
        (out/name).write_bytes(b''.join(canonical(r)+b'\n' for r in data))
    (out/'summary.json').write_bytes(canonical(summary)+b'\n');print(canonical(summary).decode())
    if not passed:raise SystemExit(1)

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--output',type=Path,required=True);run(p.parse_args().output)
