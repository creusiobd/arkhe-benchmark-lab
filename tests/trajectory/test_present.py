import json
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from dataclasses import replace
from arkhe_trajectory import JourneyConfig, JourneyEngine, TrajectoryEvent, ConfigurationError, EventRejectedError
from arkhe_trajectory.present import PresentPolicy

ROOT=Path(__file__).resolve().parents[2]
START=datetime(2026,12,16,tzinfo=timezone.utc)
GOOD=dict(bucket_duration_s=10,bucket_complete=1,p95_latency_ms=160,terminal_count=100,
          timeout_rate=0,resolved_attempt_count=100,timeout_count=0,technical_decline_rate=0,technical_failure_count=0,
          queue_lag=0,worker_occupancy=.1,occupancy_coverage=1,retry_rate=0,attempt_count=100,retry_count=0,arrival_count=100)
class PresentTests(unittest.TestCase):
    def setUp(self):
        raw=json.loads((ROOT/'configs/journeys/cards-channel.json').read_text())
        raw.update(journey_id='card-channel-present',version='3')
        self.cfg=JourneyConfig.from_dict(raw)
        self.now=START;self.n=0
        self.engine=JourneyEngine(self.cfg,clock=lambda:self.now)
        self.policy=PresentPolicy.from_dict(json.loads((ROOT/'configs/journeys/cards-present-policy.json').read_text()))
    def add(self,t,metrics=None,trajectory='a',event_id=None,receipt=None):
        self.now=START+timedelta(seconds=t if receipt is None else receipt);self.n+=1
        e=TrajectoryEvent(self.cfg.tenant_id,self.cfg.journey_id,self.cfg.version,trajectory,event_id or f'e{self.n}',
            'channel_window',START+timedelta(seconds=t),self.now,GOOD if metrics is None else metrics)
        self.engine.ingest(e)
        return e
    def assess(self,t=None,trajectory='a',as_of=None):
        if t is not None:self.now=START+timedelta(seconds=t)
        return self.engine.assess_present(self.cfg.tenant_id,trajectory,self.policy,as_of=None if as_of is None else START+timedelta(seconds=as_of))
    def test_nominal(self):
        self.add(10);a=self.assess();self.assertEqual((a.status,a.evidence_quality),('NOMINAL','SUFFICIENT'))
    def test_critical_partial(self):
        self.add(10,dict(bucket_duration_s=10,bucket_complete=1,p95_latency_ms=2000,terminal_count=100))
        a=self.assess();self.assertEqual((a.status,a.evidence_quality),('CRITICAL','PARTIAL'));self.assertEqual(a.critical_metrics,('p95_latency_ms',))
    def test_percentile_low_sample(self):
        self.add(10,dict(GOOD,p95_latency_ms=2000,terminal_count=4))
        self.assertEqual(self.assess().status,'UNKNOWN')
    def test_zero_denominator(self):
        self.add(10,dict(GOOD,attempt_count=0));self.assertEqual(self.assess().status,'UNKNOWN')
    def test_ratio_inconsistent(self):
        self.add(10,dict(GOOD,retry_rate=.5,retry_count=1));self.assertEqual(self.assess().status,'UNKNOWN')
    def test_invalid_range(self):
        self.add(10,dict(GOOD,worker_occupancy=1.1));self.assertEqual(self.assess().status,'UNKNOWN')
    def test_gauge_requires_full_coverage(self):
        self.add(10,dict(GOOD,occupancy_coverage=.9));self.assertEqual(self.assess().status,'UNKNOWN')
    def test_same_group_one_vote(self):
        self.add(10,dict(GOOD,p95_latency_ms=800,technical_decline_rate=.03,technical_failure_count=3))
        a=self.assess();self.assertEqual(a.status,'ANOMALOUS');self.assertEqual(a.warning_groups,('service_impact',))
    def test_two_groups_then_persistent(self):
        for t,expected in [(10,'DEGRADING'),(20,'DEGRADED')]:
            self.add(t,dict(GOOD,p95_latency_ms=800,queue_lag=25))
            self.assertEqual(self.assess().status,expected)
    def test_persistence_same_groups(self):
        self.add(10,dict(GOOD,p95_latency_ms=800,queue_lag=25))
        self.add(20,dict(GOOD,queue_lag=25,retry_rate=.1,retry_count=10))
        self.assertEqual(self.assess().status,'DEGRADING')
    def test_gap_breaks_persistence(self):
        self.add(10,dict(GOOD,p95_latency_ms=800,queue_lag=25))
        self.add(30,dict(GOOD,p95_latency_ms=800,queue_lag=25))
        self.assertEqual(self.assess().status,'DEGRADING')
    def test_duplicate_bucket_not_persistence(self):
        m=dict(GOOD,p95_latency_ms=800,queue_lag=25)
        e=self.add(10,m);self.engine.ingest(e);self.add(10,m)
        self.assertEqual(self.assess().status,'DEGRADING')
    def test_conflict_bucket(self):
        self.add(10);self.add(10,dict(GOOD,p95_latency_ms=2000))
        self.assertEqual(self.assess().status,'UNKNOWN')
    def test_no_historical_leak(self):
        self.add(10,dict(GOOD,retry_rate=.8,retry_count=80))
        self.add(20,dict(GOOD,retry_rate=.8,retry_count=80))
        self.add(30);self.assertEqual(self.assess().status,'NOMINAL')
    def test_recent_adverse_slope(self):
        for t,v in [(10,500),(20,650),(30,800)]:self.add(t,dict(GOOD,p95_latency_ms=v))
        self.assertEqual(self.assess().status,'DEGRADING')
    def test_flat_warning_not_degrading(self):
        for t in (10,20,30):self.add(t,dict(GOOD,p95_latency_ms=800))
        self.assertEqual(self.assess().status,'ANOMALOUS')
    def test_freshness(self):
        self.add(10);self.assertEqual(self.assess(30).status,'NOMINAL')
        self.assertEqual(self.assess(31).status,'UNKNOWN')
    def test_no_lookahead(self):
        self.add(10,dict(GOOD,p95_latency_ms=2000),receipt=15)
        self.assertEqual(self.assess(as_of=10).status,'UNKNOWN')
        self.assertEqual(self.assess().status,'CRITICAL')
    def test_isolation(self):
        self.add(10,dict(GOOD,p95_latency_ms=2000),'a')
        self.add(10,GOOD,'b');self.assertEqual(self.assess(trajectory='b').status,'NOMINAL')
        self.assertEqual(self.assess(trajectory='a').status,'CRITICAL')
    def test_check_no_mutation(self):
        self.add(10);before=self.engine.state.stats();a=self.assess();b=self.assess()
        self.assertEqual(a.to_dict(),b.to_dict());self.assertEqual(before,self.engine.state.stats())
    def test_malformed_interval(self):
        self.add(11);self.assertEqual(self.assess().status,'UNKNOWN')
    def test_policy_validation(self):
        with self.assertRaises(ConfigurationError):replace(self.policy,bucket_seconds=0)
    def test_unsupported_scope(self):
        raw=json.loads((ROOT/'configs/journeys/cards.json').read_text())
        en=JourneyEngine(JourneyConfig.from_dict(raw),clock=lambda:self.now)
        with self.assertRaises(ConfigurationError):en.assess_present(raw['tenant_id'],'a',self.policy)
    def test_late_context_loss(self):
        self.add(30);self.add(10,receipt=40)
        a=self.assess();self.assertEqual(a.status,'UNKNOWN');self.assertIn('lateness_exceeded',a.reasons)
    def test_policy_hash(self):
        self.add(10);a=self.assess()
        self.assertEqual(a.policy_hash,self.policy.policy_hash)
        self.assertEqual(a.configuration_hash,self.cfg.configuration_hash)
    def test_critical_threshold_boundary(self):
        self.add(10,dict(GOOD,p95_latency_ms=1500));self.assertEqual(self.assess().status,'ANOMALOUS')
    def test_latest_incomplete_does_not_borrow_old(self):
        self.add(10);self.add(20,dict(bucket_duration_s=10,bucket_complete=1,p95_latency_ms=160,terminal_count=100))
        self.assertEqual(self.assess().status,'UNKNOWN')
    def test_future_asof(self):
        self.add(10)
        with self.assertRaises(EventRejectedError):self.assess(as_of=11)
    def test_recent_queue_slope_requires_two_windows(self):
        for t,q in [(10,0),(20,6),(30,12)]:
            self.add(t,dict(GOOD,queue_lag=q))
        self.assertNotIn('capacity',self.assess().warning_groups)
        self.add(40,dict(GOOD,queue_lag=18))
        self.assertIn('capacity',self.assess().warning_groups)
    def test_queue_slope_expires_on_recent_flat_values(self):
        for t,q in [(10,0),(20,6),(30,12),(40,18),(50,0),(60,0),(70,0)]:
            self.add(t,dict(GOOD,queue_lag=q))
        self.assertEqual(self.assess().status,'NOMINAL')
    def test_date_min_no_overflow(self):
        self.now=datetime.min.replace(tzinfo=timezone.utc)
        e=TrajectoryEvent(self.cfg.tenant_id,self.cfg.journey_id,self.cfg.version,'a','min','channel_window',self.now,self.now,GOOD)
        self.engine.ingest(e)
        self.assertEqual(self.assess().status,'NOMINAL')
    def test_capacity_loss(self):
        raw=self.cfg.to_dict();raw['max_events']=3
        self.cfg=JourneyConfig.from_dict(raw);self.engine=JourneyEngine(self.cfg,clock=lambda:self.now)
        for t in (10,20,30,40):self.add(t)
        a=self.assess();self.assertEqual(a.status,'UNKNOWN');self.assertIn('event_capacity_exceeded',a.reasons)
    def test_policy_hash_changes(self):
        self.assertNotEqual(self.policy.policy_hash,replace(self.policy,freshness_seconds=30).policy_hash)
    def test_present_quality_immutable(self):
        self.add(10);a=self.assess()
        with self.assertRaises(AttributeError):a.status='CRITICAL'
        d=a.to_dict();d['signals'][0]['value']=999
        self.assertEqual(a.signals[0].value,160)
    def test_evidence_current_first(self):
        raw=self.cfg.to_dict();raw['max_evidence_refs']=1
        self.cfg=JourneyConfig.from_dict(raw);self.engine=JourneyEngine(self.cfg,clock=lambda:self.now)
        for t,v in [(10,500),(20,650),(30,800)]:self.add(t,dict(GOOD,p95_latency_ms=v))
        a=self.assess();self.assertEqual(a.evidence_event_ids,('e3',));self.assertTrue(a.evidence_truncated)
    def test_partial_noncritical_positive_evidence(self):
        self.add(10,dict(bucket_duration_s=10,bucket_complete=1,p95_latency_ms=800,terminal_count=100))
        a=self.assess();self.assertEqual((a.status,a.evidence_quality),('ANOMALOUS','PARTIAL'))
