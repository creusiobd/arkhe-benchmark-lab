import json,unittest
from dataclasses import replace
from datetime import timedelta
from pathlib import Path
from arkhe_trajectory import JourneyEngine,JourneyConfig,TrajectoryEvent,ConfigurationError,EventRejectedError
from arkhe_trajectory.present import PresentPolicy
from arkhe_trajectory.history import HistoricalPolicy
from tests.trajectory.test_present import GOOD,START,ROOT

class HistoryTests(unittest.TestCase):
    def setUp(self):
        self.cfg=JourneyConfig.from_dict(json.loads((ROOT/'configs/journeys/cards-channel-present.json').read_text()))
        self.present=PresentPolicy.from_dict(json.loads((ROOT/'configs/journeys/cards-present-policy.json').read_text()))
        self.policy=HistoricalPolicy('cards-history','1',30,64,16)
        self.now=START;self.n=0;self.engine=JourneyEngine(self.cfg,clock=lambda:self.now)
    def add(self,t,m=None,trajectory='a',receipt=None,dimensions=None,event_id=None):
        self.n+=1;self.now=START+timedelta(seconds=t if receipt is None else receipt)
        e=TrajectoryEvent(self.cfg.tenant_id,self.cfg.journey_id,self.cfg.version,trajectory,event_id or f'e{self.n}',
          'channel_window',START+timedelta(seconds=t),self.now,GOOD if m is None else m,dimensions or {})
        self.engine.ingest(e);return e
    def h(self,t=None,trajectory='a',as_of=None):
        if t is not None:self.now=START+timedelta(seconds=t)
        return self.engine.assess_history(self.cfg.tenant_id,trajectory,self.present,self.policy,
                    as_of=None if as_of is None else START+timedelta(seconds=as_of))
    def test_complete_nominal_coverage(self):
        for t in (10,20,30):self.add(t)
        a=self.h();self.assertEqual(a.coverage,'COMPLETE_WITHIN_HORIZON');self.assertEqual(a.covered_buckets,3);self.assertEqual(a.episodes,())
    def test_warmup_is_partial(self):
        self.add(10);a=self.h();self.assertEqual(a.coverage,'PARTIAL');self.assertEqual(a.missing_buckets,2)
    def test_no_data_unknown(self):
        self.assertEqual(self.h().coverage,'UNKNOWN')
    def test_episode_open_and_nominal_not_closed(self):
        self.add(10);self.add(20,dict(GOOD,p95_latency_ms=1800));self.add(30)
        a=self.h();e=a.episodes[0];self.assertEqual(e.status,'OPEN_UNCONFIRMED')
        self.assertEqual(e.started_at,START+timedelta(seconds=20));self.assertEqual(e.last_adverse_at,e.started_at)
        self.assertEqual(e.nominal_since,START+timedelta(seconds=30))
        self.assertEqual(e.onset_pattern,'ABRUPT_OBSERVED')
        self.assertIsNone(e.ended_at)
    def test_single_anomaly_not_episode(self):
        self.add(10,dict(GOOD,p95_latency_ms=800));self.assertEqual(self.h().episodes,())
    def test_progressive_onset(self):
        self.add(10,dict(GOOD,p95_latency_ms=800));self.add(20,dict(GOOD,p95_latency_ms=800,queue_lag=30))
        self.assertEqual(self.h().episodes[0].onset_pattern,'PROGRESSIVE_OBSERVED')
    def test_renewed_pressure_not_new_episode(self):
        self.policy=replace(self.policy,horizon_seconds=60)
        self.add(10);self.add(20,dict(GOOD,p95_latency_ms=2000));self.add(30)
        self.add(40,dict(GOOD,p95_latency_ms=2000));a=self.h()
        self.assertEqual(len(a.episodes),1);self.assertEqual(a.episodes[0].renewed_pressure_count,1);self.assertIsNone(a.episodes[0].nominal_since)
    def test_gap_is_partial_no_recovery(self):
        self.add(10,dict(GOOD,p95_latency_ms=2000));self.add(30)
        a=self.h();self.assertEqual(a.coverage,'PARTIAL');self.assertTrue(a.episodes[0].coverage_interrupted)
    def test_late_not_backfilled(self):
        self.add(10);self.add(20,dict(GOOD,p95_latency_ms=2000),receipt=21);self.add(30)
        a=self.h();self.assertEqual(a.late_buckets,1);self.assertEqual(a.coverage,'PARTIAL');self.assertEqual(a.episodes,())
    def test_conflicting_bucket(self):
        self.add(10);self.add(10,dict(GOOD,p95_latency_ms=2000));a=self.h()
        self.assertEqual(a.invalid_buckets,1);self.assertEqual(a.episodes,())
    def test_duplicate_bucket_no_double_count(self):
        e=self.add(10,dict(GOOD,p95_latency_ms=2000));self.engine.ingest(e);self.add(10,dict(GOOD,p95_latency_ms=2000))
        a=self.h();self.assertEqual(a.covered_buckets,1);self.assertEqual(a.episodes[0].adverse_buckets,1)
    def test_no_future_lookahead(self):
        self.add(10);self.add(20,dict(GOOD,p95_latency_ms=2000))
        a=self.h(as_of=10);self.assertFalse(a.episodes)
    def test_tenant_and_trajectory_isolation(self):
        self.add(10,dict(GOOD,p95_latency_ms=2000),'a');self.add(10,GOOD,'b')
        self.assertFalse(self.h(trajectory='b').episodes)
        with self.assertRaises(EventRejectedError):self.engine.assess_history('other','a',self.present,self.policy)
    def test_policy_hash_stable_and_identity(self):
        self.add(10,dict(GOOD,p95_latency_ms=2000));a=self.h();b=self.h()
        self.assertEqual(a.to_dict(),b.to_dict());self.assertEqual(a.present_policy_hash,self.present.policy_hash)
        self.assertEqual(a.historical_policy_hash,self.policy.policy_hash)
        self.assertEqual(a.episodes[0].episode_id,b.episodes[0].episode_id)
    def test_episode_anchor_before_horizon(self):
        self.add(10,dict(GOOD,p95_latency_ms=2000));initial=self.h().episodes[0].episode_id
        for t in (20,30,40,50):self.add(t)
        a=self.h();self.assertEqual(a.episodes[0].episode_id,initial);self.assertTrue(a.episodes[0].started_before_horizon)
        self.assertEqual(a.episodes[0].status,'OPEN_UNCONFIRMED')
    def test_retention_loss_explicit(self):
        self.add(10,dict(GOOD,p95_latency_ms=2000));a=self.h(t=7210)
        self.assertEqual(a.coverage,'UNKNOWN');self.assertIn('ttl_expired',a.reasons)
    def test_bounded_scan(self):
        self.policy=replace(self.policy,max_scan_buckets=2)
        for t in (10,20,30):self.add(t)
        a=self.h();self.assertEqual(a.coverage,'PARTIAL');self.assertIn('scan_limit',a.reasons)
    def test_weighted_ratio_not_mean(self):
        self.add(10,dict(GOOD,attempt_count=100,retry_count=50,retry_rate=.5))
        self.add(20,dict(GOOD,attempt_count=200,retry_count=0,retry_rate=0))
        s=next(s for s in self.h().signals if s.metric=='retry_rate')
        self.assertAlmostEqual(s.weighted_ratio,1/6);self.assertAlmostEqual(s.mean_bucket_ratio,.25)
    def test_peak_references(self):
        self.add(10,dict(GOOD,queue_lag=9));self.add(20,dict(GOOD,queue_lag=17))
        s=next(s for s in self.h().signals if s.metric=='queue_lag')
        self.assertEqual(s.peak,17);self.assertEqual(s.peak_event_id,'e2');self.assertIsNone(s.weighted_ratio)
    def test_change_marker_not_cause(self):
        self.add(10,dimensions={'change_kind':'deployment','change_id':'d1'})
        self.add(20,dict(GOOD,p95_latency_ms=1800));a=self.h()
        self.assertTrue(any(m.kind=='REPORTED_CHANGE' for m in a.milestones))
        self.assertEqual(a.causal_hypotheses,());self.assertEqual(a.inferred_relationships,())
    def test_history_no_present_mutation(self):
        self.add(10,dict(GOOD,p95_latency_ms=2000));self.add(20)
        a=self.engine.assess_present(self.cfg.tenant_id,'a',self.present).to_dict()
        self.h();b=self.engine.assess_present(self.cfg.tenant_id,'a',self.present).to_dict()
        self.assertEqual(a,b)
    def test_partial_critical_preserved(self):
        self.add(10,dict(bucket_duration_s=10,bucket_complete=1,p95_latency_ms=2000,terminal_count=100))
        a=self.h();self.assertEqual(a.coverage,'PARTIAL');self.assertEqual(a.episodes[0].maximum_status,'CRITICAL')
    def test_invalid_policy(self):
        with self.assertRaises(ConfigurationError):replace(self.policy,horizon_seconds=0)
    def test_future_asof(self):
        self.add(10)
        with self.assertRaises(EventRejectedError):self.h(as_of=20)
    def test_milestone_limit(self):
        self.policy=replace(self.policy,max_milestones=1)
        self.add(10);self.add(20,dict(GOOD,p95_latency_ms=2000));self.add(30)
        a=self.h();self.assertEqual(len(a.milestones),1);self.assertTrue(a.milestones_truncated)
    def test_late_conflict_not_rewriting_old_snapshot(self):
        self.add(10,dict(GOOD,p95_latency_ms=2000))
        before=self.h().episodes[0].episode_id
        self.add(10,GOOD,receipt=11)
        a=self.h();self.assertEqual(a.episodes[0].episode_id,before)
        self.assertEqual(a.episodes[0].maximum_status,'CRITICAL')
        self.assertTrue(a.episodes[0].coverage_interrupted)
        self.assertEqual(a.late_buckets,1)
        self.assertTrue(any(m.kind=='LATE_RECEIPT' and m.event_id=='e2' for m in a.milestones))
    def test_scan_limit_left_censor(self):
        self.policy=replace(self.policy,max_scan_buckets=2)
        for t in (10,20,30):self.add(t,dict(GOOD,p95_latency_ms=2000))
        a=self.h();self.assertTrue(a.episodes[0].left_censored);self.assertIn('scan_limit',a.reasons)
    def test_history_horizon_multiple(self):
        self.policy=replace(self.policy,horizon_seconds=31)
        with self.assertRaises(ConfigurationError):self.h()
    def test_history_object_is_immutable(self):
        self.add(10,dict(GOOD,p95_latency_ms=2000));a=self.h()
        with self.assertRaises(AttributeError):a.episodes[0].status='RECOVERED'
        d=a.to_dict();d['episodes'][0]['status']='RECOVERED'
        self.assertEqual(a.episodes[0].status,'OPEN_UNCONFIRMED')
    def test_scope_rejected(self):
        raw=json.loads((ROOT/'configs/journeys/cards.json').read_text())
        en=JourneyEngine(JourneyConfig.from_dict(raw),clock=lambda:self.now)
        with self.assertRaises(ConfigurationError):en.assess_history(raw['tenant_id'],'a',self.present,self.policy)
    def test_capacity_loss_preserves_observed_episode(self):
        raw=self.cfg.to_dict();raw['max_events']=3
        self.cfg=JourneyConfig.from_dict(raw);self.engine=JourneyEngine(self.cfg,clock=lambda:self.now)
        self.add(10);self.add(20,dict(GOOD,p95_latency_ms=2000));self.add(30);self.add(40)
        a=self.h();self.assertIn('event_capacity_exceeded',a.reasons)
        self.assertTrue(a.episodes[0].coverage_interrupted)
    def test_horizon_signal_peaks_do_not_include_older_episode_peak(self):
        self.add(10,dict(GOOD,p95_latency_ms=2000))
        for t in (20,30,40):self.add(t)
        a=self.h();self.assertEqual(next(s.peak for s in a.signals if s.metric=='p95_latency_ms'),160)
        self.assertEqual(next(s.peak for s in a.episodes[0].peaks if s.metric=='p95_latency_ms'),2000)
    def test_missing_marker_id_not_invented(self):
        self.add(10,dimensions={'change_kind':'deployment'})
        self.assertFalse(any(m.kind=='REPORTED_CHANGE' for m in self.h().milestones))
