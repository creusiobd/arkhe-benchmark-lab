import json,unittest
from datetime import timedelta
from dataclasses import replace
from arkhe_trajectory import JourneyEngine,JourneyConfig,TrajectoryEvent,ConfigurationError,EventRejectedError
from arkhe_trajectory.present import PresentPolicy
from arkhe_trajectory.history import HistoricalPolicy
from arkhe_trajectory.recovery import RecoveryPolicy
from tests.trajectory.test_present import GOOD,START,ROOT

BAD=dict(GOOD,p95_latency_ms=2000,queue_lag=100,worker_occupancy=.98,retry_rate=.5,retry_count=50)
class RecoveryTests(unittest.TestCase):
    def setUp(self):
        self.cfg=JourneyConfig.from_dict(json.loads((ROOT/'configs/journeys/cards-channel-present.json').read_text()))
        self.present=PresentPolicy.from_dict(json.loads((ROOT/'configs/journeys/cards-present-policy.json').read_text()))
        self.history=HistoricalPolicy('history','1',300,512,64)
        self.policy=RecoveryPolicy('recovery','1',30,300,'arrival_count',50,2,2,64)
        self.now=START;self.i=0;self.en=JourneyEngine(self.cfg,clock=lambda:self.now)
    def add(self,t,m=None,trajectory='a',receipt=None):
        self.i+=1;self.now=START+timedelta(seconds=t if receipt is None else receipt)
        e=TrajectoryEvent(self.cfg.tenant_id,self.cfg.journey_id,self.cfg.version,trajectory,f'e{self.i}','channel_window',
            START+timedelta(seconds=t),self.now,GOOD if m is None else m)
        self.en.ingest(e);return e
    def r(self,t=None,trajectory='a',as_of=None):
        if t is not None:self.now=START+timedelta(seconds=t)
        return self.en.assess_recovery(self.cfg.tenant_id,trajectory,self.present,self.history,self.policy,
             as_of=None if as_of is None else START+timedelta(seconds=as_of))
    def start(self):self.add(10);self.add(20,BAD)
    def close(self):
        self.start()
        for t in (30,40,50):self.add(t)
        return self.r()
    def test_no_episode(self):
        self.add(10);self.assertEqual(self.r().status,'NOT_APPLICABLE')
    def test_open_at_critical(self):
        self.start();a=self.r();self.assertEqual(a.status,'ACTIVE_DEGRADATION');self.assertEqual(a.contiguous_healthy_seconds,0)
        self.assertEqual(a.episode_id,self.en.assess_history(self.cfg.tenant_id,'a',self.present,self.history).episodes[0].episode_id)
    def test_three_complete_buckets(self):
        self.start()
        for t,s,n in [(30,'CONVERGING',10),(40,'CONVERGING',20),(50,'RECOVERED',30)]:
            self.add(t);a=self.r();self.assertEqual((a.status,a.contiguous_healthy_seconds),(s,n))
        self.assertEqual(a.episodes[0].recovered_at,START+timedelta(seconds=50))
        self.assertEqual(a.episodes[0].status,'CLOSED_CONFIRMED')
    def test_duplicate_no_credit(self):
        self.start();e=self.add(30);self.en.ingest(e);self.add(30)
        self.assertEqual(self.r().contiguous_healthy_seconds,10)
    def test_check_no_credit_and_gap(self):
        self.start();self.add(30)
        self.assertEqual(self.r(39).contiguous_healthy_seconds,10)
        a=self.r(40);self.assertEqual((a.status,a.contiguous_healthy_seconds),('UNKNOWN',0))
    def test_gap_restarts(self):
        self.start();self.add(30);self.add(50);self.assertEqual(self.r().contiguous_healthy_seconds,10)
        self.add(60);self.add(70);self.assertEqual(self.r().status,'RECOVERED')
    def test_no_load(self):
        self.start();self.add(30,dict(GOOD,arrival_count=0))
        a=self.r();self.assertEqual(a.status,'UNKNOWN');self.assertFalse(a.load_representative)
    def test_load_absent(self):
        self.start();m=dict(GOOD);m.pop('arrival_count');self.add(30,m)
        self.assertEqual(self.r().status,'UNKNOWN')
    def test_load_boundary(self):
        self.start();self.add(30,dict(GOOD,arrival_count=50))
        self.assertEqual(self.r().contiguous_healthy_seconds,10)
    def test_low_samples(self):
        self.start();self.add(30,dict(GOOD,terminal_count=4))
        self.assertEqual(self.r().status,'UNKNOWN')
    def test_hysteresis(self):
        self.start();self.add(30);self.add(40,dict(GOOD,p95_latency_ms=500))
        a=self.r();self.assertEqual(a.contiguous_healthy_seconds,0);self.assertNotEqual(a.status,'RECOVERED')
    def test_queue_empty_not_recovered(self):
        self.start();self.add(30,dict(BAD,queue_lag=0))
        self.assertNotEqual(self.r().status,'CONVERGING')
    def test_relapse_during_convergence(self):
        self.start();self.add(30);eid=self.r().episode_id;self.add(40,BAD)
        a=self.r();self.assertEqual(a.status,'RELAPSE');self.assertEqual(a.episode_id,eid);self.assertEqual(a.contiguous_healthy_seconds,0)
        self.add(50,BAD);self.assertEqual(self.r().status,'ACTIVE_DEGRADATION')
    def test_relapse_after_closure(self):
        eid=self.close().episode_id;self.add(60,BAD);a=self.r()
        self.assertEqual(a.status,'RELAPSE');self.assertEqual(len(a.episodes),2)
        self.assertEqual(a.episodes[-1].relapse_of,eid);self.assertEqual(a.episodes[0].recovered_at,START+timedelta(seconds=50))
    def test_new_episode_after_horizon(self):
        self.policy=replace(self.policy,relapse_seconds=20);eid=self.close().episode_id
        for t in (60,70,80):self.add(t)
        self.assertEqual(self.r().status,'NOT_APPLICABLE')
        self.add(90,BAD);a=self.r();self.assertEqual(a.status,'ACTIVE_DEGRADATION');self.assertIsNone(a.episodes[-1].relapse_of);self.assertNotEqual(a.episode_id,eid)
    def test_relapse_horizon_inclusive(self):
        self.policy=replace(self.policy,relapse_seconds=20);eid=self.close().episode_id
        self.add(60);self.add(70,BAD);a=self.r();self.assertEqual(a.status,'RELAPSE');self.assertEqual(a.episodes[-1].relapse_of,eid)
    def test_deceleration_two_comparisons(self):
        self.start()
        self.add(30,dict(BAD,p95_latency_ms=1800,queue_lag=80,retry_count=40,retry_rate=.4))
        self.assertEqual(self.r().status,'ACTIVE_DEGRADATION')
        self.add(40,dict(BAD,p95_latency_ms=1600,queue_lag=60,retry_count=30,retry_rate=.3))
        self.assertEqual(self.r().status,'DECELERATING')
    def test_critical_worsening_blocks_deceleration(self):
        self.start()
        for t,l,q in [(30,2200,80),(40,2400,60)]:self.add(t,dict(BAD,p95_latency_ms=l,queue_lag=q))
        self.assertNotEqual(self.r().status,'DECELERATING')
    def test_late_bucket_no_credit(self):
        self.start();self.add(30,receipt=31);self.add(40)
        self.assertEqual(self.r().contiguous_healthy_seconds,10)
    def test_conflict_no_credit(self):
        self.start();self.add(30);self.add(30,BAD)
        self.assertEqual(self.r().status,'UNKNOWN')
    def test_backdated_no_future(self):
        self.start();self.add(30);self.add(40);self.add(50)
        self.assertEqual(self.r(as_of=30).status,'CONVERGING')
    def test_no_mutation(self):
        self.start();self.add(30)
        p=self.en.assess_present(self.cfg.tenant_id,'a',self.present).to_dict()
        h=self.en.assess_history(self.cfg.tenant_id,'a',self.present,self.history).to_dict()
        a=self.r();self.assertEqual(a.to_dict(),self.r().to_dict())
        self.assertEqual(p,self.en.assess_present(self.cfg.tenant_id,'a',self.present).to_dict())
        self.assertEqual(h,self.en.assess_history(self.cfg.tenant_id,'a',self.present,self.history).to_dict())
    def test_trajectory_isolation(self):
        self.start();self.add(20,GOOD,'b');self.assertEqual(self.r(trajectory='b').status,'NOT_APPLICABLE')
        self.assertEqual(self.r().status,'ACTIVE_DEGRADATION')
    def test_context_loss_unknown(self):
        raw=self.cfg.to_dict();raw['max_events']=3;self.cfg=JourneyConfig.from_dict(raw);self.en=JourneyEngine(self.cfg,clock=lambda:self.now)
        self.start();self.add(30);self.add(40)
        a=self.r();self.assertEqual(a.status,'UNKNOWN');self.assertIn('event_capacity_exceeded',a.reasons)
    def test_scan_limit_blocks_confirmation(self):
        self.history=replace(self.history,max_scan_buckets=3)
        self.start()
        for t in (30,40,50):self.add(t)
        a=self.r();self.assertEqual(a.status,'UNKNOWN');self.assertIn('scan_limit',a.reasons)
    def test_invalid_policy(self):
        with self.assertRaises(ConfigurationError):replace(self.policy,confirmation_seconds=0)
        self.policy=replace(self.policy,confirmation_seconds=31)
        with self.assertRaises(ConfigurationError):self.r()
    def test_scope_rejected(self):
        cfg=JourneyConfig.from_dict(json.loads((ROOT/'configs/journeys/cards.json').read_text()))
        en=JourneyEngine(cfg,clock=lambda:self.now)
        with self.assertRaises(ConfigurationError):en.assess_recovery(cfg.tenant_id,'a',self.present,self.history,self.policy)
    def test_future_asof(self):
        self.start()
        with self.assertRaises(EventRejectedError):self.r(as_of=100)
    def test_partial_critical_active(self):
        self.add(10,dict(bucket_duration_s=10,bucket_complete=1,p95_latency_ms=2000,terminal_count=100))
        a=self.r();self.assertEqual(a.status,'ACTIVE_DEGRADATION');self.assertFalse(a.load_representative)
    def test_postclose_gap_requires_new_confirmation(self):
        self.close();self.add(70);a=self.r()
        self.assertEqual(a.status,'UNKNOWN');self.assertEqual(a.episodes[0].recovered_at,START+timedelta(seconds=50))
        self.add(80);self.add(90);self.assertEqual(self.r().status,'RECOVERED')
        self.assertEqual(self.r().episodes[0].recovered_at,START+timedelta(seconds=50))
    def test_late_contradiction_reconstruction_not_closure(self):
        self.start();self.add(30);self.add(40);self.add(50);self.assertEqual(self.r().status,'RECOVERED')
        # Late contradictory evidence exceeds the existing lateness guard -> loss.
        self.add(40,BAD,receipt=51)
        a=self.r();self.assertEqual(a.status,'UNKNOWN');self.assertFalse(any(e.recovered_at for e in a.episodes))
    def test_evidence_refs_span_confirmation(self):
        self.close();a=self.r()
        self.assertTrue({'e3','e4','e5'}.issubset(a.evidence_event_ids))
    def test_episode_truncation_explicit(self):
        self.policy=replace(self.policy,max_episodes=1)
        self.close();self.add(60,BAD);a=self.r()
        self.assertTrue(a.episodes_truncated);self.assertEqual(len(a.episodes),1);self.assertIsNotNone(a.episodes[0].relapse_of)
    def test_policy_hash_and_immutable(self):
        self.start();a=self.r()
        self.assertEqual(a.recovery_policy_hash,self.policy.policy_hash)
        with self.assertRaises(AttributeError):a.status='RECOVERED'
        self.assertNotEqual(self.policy.policy_hash,replace(self.policy,minimum_load=51).policy_hash)
    def test_current_zero_load_after_closure(self):
        self.close();self.add(60,dict(GOOD,arrival_count=0));a=self.r()
        self.assertEqual(a.status,'UNKNOWN');self.assertEqual(a.episodes[0].status,'CLOSED_CONFIRMED')
    def test_progress_reversal_is_relapse(self):
        self.start()
        for t,l,q,rr in [(30,1800,80,.4),(40,1600,60,.3),(50,1900,90,.5)]:
            self.add(t,dict(BAD,p95_latency_ms=l,queue_lag=q,retry_rate=rr,retry_count=int(rr*100)))
        self.assertEqual(self.r().status,'RELAPSE')
    def test_recovery_requires_all_independent_signals(self):
        self.start();self.add(30,dict(GOOD,retry_rate=.025,retry_count=5,attempt_count=200))
        # Within warning bound .03, but not below healthy threshold .02.
        a=self.r();self.assertEqual(a.observed_present_status,'NOMINAL');self.assertEqual(a.contiguous_healthy_seconds,0)
    def test_policy_tolerance_invalid_metric(self):
        self.policy=replace(self.policy,tolerances={'unknown_rule':1})
        with self.assertRaises(ConfigurationError):self.r()
