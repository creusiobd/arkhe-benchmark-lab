import unittest
from dataclasses import replace
from run_sealed import at,candidate,identity,CHANNEL,event,WindowProjection
from sealed_temporal import assess_sealed
from arkhe_trajectory.errors import ConfigurationError
from tests.trajectory.test_recovery import GOOD,BAD

class SealedTests(unittest.TestCase):
    def setUp(self):
        core=WindowProjection().histogram.core;self.cfg=core.cfg;self.policy=core.policy;self.events=[]
    def add(self,t,metrics=GOOD,receipt=None):
        e=event(self.cfg,CHANNEL,at(t),metrics,at(t+5 if receipt is None else receipt));self.events.append(e);return e
    def assess(self,t,loss=None):return candidate(self.cfg,self.policy,self.events,t,loss)
    def start(self):self.add(10);self.add(20,BAD)
    def test_deadline(self):
        self.add(10);a=self.assess(10);self.assertEqual(a.present_state.bucket_age_seconds,5)
        self.assertEqual(a.historical_context.late_buckets,0);self.assertEqual(a.historical_context.covered_buckets,1)
    def test_invalid_deadline_or_delay(self):
        for t,d in [(14,5),(16,5),(20,10),(10,-1),(10,False)]:
            with self.subTest(t=t,d=d),self.assertRaises(ConfigurationError):
                assess_sealed(self.policy,[],bucket_end=at(10),evaluated_at=at(t),delay_seconds=d,context_loss=None,
                              identity=identity(self.cfg),max_evidence_refs=self.cfg.max_evidence_refs)
    def test_no_lookahead(self):
        self.add(10);a=self.assess(10).to_dict();self.add(20,BAD);self.assertEqual(self.assess(10).to_dict(),a)
    def test_late_only_never_backfilled(self):
        self.start();self.add(30,receipt=36);old=self.assess(30).to_dict();self.add(40)
        a=self.assess(40);self.assertEqual(a.historical_context.late_buckets,1)
        self.assertEqual(a.recovery_trajectory.contiguous_healthy_seconds,10)
        self.assertEqual(self.assess(30).to_dict(),old)
    def test_missing_current_no_stale_critical(self):
        self.start();self.assertEqual(self.assess(20).operational_verdict.status,'CRITICAL')
        self.assertEqual(self.assess(30).operational_verdict.status,'UNKNOWN')
    def test_conflict_fail_closed(self):
        self.add(10);self.add(10,BAD);a=self.assess(10)
        self.assertEqual(a.operational_verdict.status,'UNKNOWN');self.assertIn('conflicting_bucket',a.present_state.reasons)
    def test_gap_and_duplicates_no_credit(self):
        self.start();e=self.add(30);self.events.append(e);self.assertEqual(self.assess(30).recovery_trajectory.contiguous_healthy_seconds,10)
        self.add(50);self.assertEqual(self.assess(50).recovery_trajectory.contiguous_healthy_seconds,10)
    def test_load_required(self):
        self.start();self.add(30,dict(GOOD,arrival_count=0));self.assertEqual(self.assess(30).recovery_trajectory.contiguous_healthy_seconds,0)
    def test_critical_visible_under_loss(self):
        self.start();self.assertEqual(self.assess(20,'transport_loss').operational_verdict.status,'CRITICAL')
    def test_healthy_confirmation_uses_three_buckets(self):
        self.start()
        for t,n in [(30,10),(40,20),(50,30)]:
            self.add(t);a=self.assess(t);self.assertEqual(a.recovery_trajectory.contiguous_healthy_seconds,n)
        self.assertEqual(a.operational_verdict.status,'RECOVERED')
    def test_identity_rejected(self):
        e=self.add(10);self.events=[replace(e,trajectory_id='other')]
        with self.assertRaises(ConfigurationError):self.assess(10)

if __name__=='__main__':unittest.main()
