import json,unittest,tempfile,sqlite3
from contextlib import closing
from dataclasses import replace
from datetime import timedelta
from pathlib import Path
from arkhe_trajectory import JourneyEngine,JourneyConfig,TrajectoryEvent,ConfigurationError,EventRejectedError,DurableJourneySession,JournalError
from arkhe_trajectory.temporal import TemporalPolicy,compose
from arkhe_trajectory.temporal_journal import DurableTemporalSession
from arkhe_trajectory.present import PresentPolicy
from arkhe_trajectory.history import HistoricalPolicy
from arkhe_trajectory.recovery import RecoveryPolicy
from tests.trajectory.test_present import GOOD,START,ROOT
from tests.trajectory.test_recovery import BAD

class TemporalTests(unittest.TestCase):
    def setUp(self):
        self.cfg=JourneyConfig.from_dict(json.loads((ROOT/'configs/journeys/cards-channel-present.json').read_text()))
        p=PresentPolicy.from_dict(json.loads((ROOT/'configs/journeys/cards-present-policy.json').read_text()))
        h=HistoricalPolicy('history','1',300,512,64)
        r=RecoveryPolicy('recovery','1',30,300,'arrival_count',50,2,2,64)
        self.policy=TemporalPolicy(p,h,r)
        self.now=START;self.i=0;self.en=JourneyEngine(self.cfg,clock=lambda:self.now)
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.db=Path(self.tmp.name)/'temporal.db'
    def event(self,t,m=None,trajectory='a',receipt=None):
        self.i+=1;self.now=START+timedelta(seconds=t if receipt is None else receipt)
        return TrajectoryEvent(self.cfg.tenant_id,self.cfg.journey_id,self.cfg.version,trajectory,f'e{self.i}',
          'channel_window',START+timedelta(seconds=t),self.now,GOOD if m is None else m)
    def add(self,t,m=None,trajectory='a',receipt=None):
        e=self.event(t,m,trajectory,receipt);self.en.ingest(e);return e
    def a(self,t=None,as_of=None):
        if t is not None:self.now=START+timedelta(seconds=t)
        return self.en.assess_temporal(self.cfg.tenant_id,'a',self.policy,as_of=None if as_of is None else START+timedelta(seconds=as_of))
    def start(self):self.add(10);self.add(20,BAD)
    def close(self):
        self.start()
        for t in (30,40,50):self.add(t)
        return self.a()
    def session(self,**kwargs):return DurableTemporalSession(self.cfg,self.policy,self.db,clock=lambda:self.now,**kwargs)
    def test_nominal(self):
        self.add(10);a=self.a();self.assertEqual(a.operational_verdict.status,'NOMINAL');self.assertEqual(a.historical_context.coverage,'PARTIAL')
    def test_critical_partial(self):
        self.add(10,dict(bucket_duration_s=10,bucket_complete=1,p95_latency_ms=2000,terminal_count=100))
        a=self.a();self.assertEqual(a.operational_verdict.status,'CRITICAL');self.assertEqual(a.present_state.evidence_quality,'PARTIAL')
    def test_anomaly(self):
        self.add(10,dict(GOOD,p95_latency_ms=800));self.assertEqual(self.a().operational_verdict.status,'MONITOR_ANOMALY')
    def test_degrading_degraded(self):
        self.add(10,dict(GOOD,p95_latency_ms=800,queue_lag=30));self.assertEqual(self.a().operational_verdict.status,'DEGRADATION_EMERGING')
        self.add(20,dict(GOOD,p95_latency_ms=800,queue_lag=30));self.assertEqual(self.a().operational_verdict.status,'DEGRADED')
    def test_nominal_historical_not_critical(self):
        self.start();self.add(30);a=self.a();self.assertEqual(a.present_state.status,'NOMINAL')
        self.assertEqual(a.operational_verdict.status,'RECOVERY_IN_PROGRESS')
    def test_reconcile_closure(self):
        a=self.close();self.assertEqual(a.operational_verdict.status,'RECOVERED')
        self.assertEqual(a.historical_context.episodes[0].status,'OPEN_UNCONFIRMED')
        self.assertEqual(a.episode_lifecycle[0].status,'CLOSED_CONFIRMED')
        self.assertEqual(a.episode_lifecycle[0].episode_id,a.historical_context.episodes[0].episode_id)
    def test_critical_relapse_priority(self):
        self.close();self.add(60,BAD);a=self.a()
        self.assertEqual(a.recovery_trajectory.status,'RELAPSE');self.assertEqual(a.operational_verdict.status,'CRITICAL')
        self.assertEqual(len(a.episode_lifecycle),2)
    def test_noncritical_relapse_priority(self):
        self.close();self.add(60,dict(GOOD,p95_latency_ms=800,queue_lag=30));a=self.a()
        self.assertEqual(a.operational_verdict.status,'RELAPSE')
    def test_unknown_after_closure_without_load(self):
        self.close();self.add(60,dict(GOOD,arrival_count=0));a=self.a()
        self.assertEqual(a.operational_verdict.status,'UNKNOWN');self.assertEqual(a.episode_lifecycle[0].status,'CLOSED_CONFIRMED')
    def test_unknown_present(self):
        self.start();self.add(30,dict(GOOD,terminal_count=0));self.assertEqual(self.a().operational_verdict.status,'UNKNOWN')
    def test_prior_contracts_identical(self):
        self.start();self.add(30)
        a=self.a();p,h,r=self.policy.present,self.policy.historical,self.policy.recovery
        self.assertEqual(a.present_state.to_dict(),self.en.assess_present(self.cfg.tenant_id,'a',p).to_dict())
        self.assertEqual(a.historical_context.to_dict(),self.en.assess_history(self.cfg.tenant_id,'a',p,h).to_dict())
        self.assertEqual(a.recovery_trajectory.to_dict(),self.en.assess_recovery(self.cfg.tenant_id,'a',p,h,r).to_dict())
    def test_single_clock(self):
        self.start();calls=[]
        self.en.clock=lambda:(calls.append(1) or self.now)
        self.a();self.assertEqual(len(calls),1)
    def test_no_future(self):
        self.start()
        with self.assertRaises(EventRejectedError):self.a(as_of=30)
    def test_policy_roundtrip(self):
        self.assertEqual(self.policy.policy_hash,TemporalPolicy.from_dict(self.policy.to_dict()).policy_hash)
    def test_policy_incompatible(self):
        with self.assertRaises(ConfigurationError):TemporalPolicy(self.policy.present,self.policy.historical,replace(self.policy.recovery,confirmation_seconds=31))
    def test_mixed_identity_rejected(self):
        self.add(10);a=self.a()
        with self.assertRaises(ConfigurationError):compose(a.present_state,replace(a.historical_context,trajectory_id='b'),a.recovery_trajectory,self.policy,watermark=a.watermark,max_evidence_refs=32)
    def test_journal_atomic_reopen_exact(self):
        with self.session() as s:
            for t,m in [(10,GOOD),(20,BAD),(30,GOOD),(40,GOOD),(50,GOOD)]:
                a=s.ingest_temporal(self.event(t,m))
            saved=a.to_dict();self.assertEqual(a.temporal.operational_verdict.status,'RECOVERED')
        with self.session() as s:
            b=s.assess_temporal(self.cfg.tenant_id,'a')
            self.assertEqual(saved['temporal'],b.to_dict())
            records=s.read_episode_records(self.cfg.tenant_id,'a',b.episode_lifecycle[0].episode_id)
            self.assertTrue(any(q['episode']['status']=='CLOSED_CONFIRMED' for q in records['records']))
    def test_archive_after_ttl(self):
        with self.session() as s:
            for t,m in [(10,GOOD),(20,BAD),(30,GOOD),(40,GOOD),(50,GOOD)]:a=s.ingest_temporal(self.event(t,m))
            eid=a.temporal.episode_lifecycle[0].episode_id
            self.now=START+timedelta(seconds=7250);b=s.assess_temporal(self.cfg.tenant_id,'a')
            self.assertEqual(b.operational_verdict.status,'UNKNOWN')
            out=s.read_episode_records(self.cfg.tenant_id,'a',eid)
            self.assertTrue(any(q['episode']['status']=='CLOSED_CONFIRMED' for q in out['records']))
        with self.session() as s:
            self.assertTrue(s.read_episode_records(self.cfg.tenant_id,'a',eid)['records'])
    def test_policy_binding(self):
        with self.session():pass
        changed=TemporalPolicy(self.policy.present,self.policy.historical,replace(self.policy.recovery,minimum_load=51))
        with self.assertRaises(JournalError):DurableTemporalSession(self.cfg,changed,self.db,clock=lambda:self.now)
    def test_legacy_schema_not_silently_migrated(self):
        with DurableJourneySession(self.cfg,self.db,clock=lambda:self.now):pass
        with self.assertRaises(JournalError):self.session()
    def test_new_schema_old_reader_rejected(self):
        with self.session():pass
        with self.assertRaises(JournalError):DurableJourneySession(self.cfg,self.db,clock=lambda:self.now)
    def test_chain_tamper_detected(self):
        with self.session() as s:s.ingest_temporal(self.event(10))
        with closing(sqlite3.connect(self.db)) as db, db:db.execute("UPDATE ledger SET record='{}' WHERE seq=1")
        with self.assertRaises(JournalError):self.session()
    def test_capacity_no_partial_append(self):
        with self.session(max_rows=1) as s:
            s.ingest_temporal(self.event(10))
            with self.assertRaises(JournalError):s.ingest_temporal(self.event(20))
        with self.session(max_rows=1) as s:self.assertEqual(s._count,1)
    def test_receipt_mismatch_rejected(self):
        with self.session() as s:
            ev=self.event(10);self.now=START+timedelta(seconds=11)
            with self.assertRaises(EventRejectedError):s.ingest_temporal(ev)
            s.ingest_temporal(self.event(20));self.assertEqual(s._count,1)
    def test_archive_isolation_pagination(self):
        with self.session() as s:
            for t,m in [(10,GOOD),(20,BAD),(30,GOOD),(40,GOOD),(50,GOOD)]:a=s.ingest_temporal(self.event(t,m))
            page=s.read_episode_records(self.cfg.tenant_id,'a',limit=1);self.assertEqual(len(page['records']),1)
            self.assertTrue(page['has_more'])
            nxt=s.read_episode_records(self.cfg.tenant_id,'a',after_seq=page['next_after_seq'],limit=1)
            self.assertGreater(nxt['records'][0]['seq'],page['records'][0]['seq'])
            self.assertEqual(s.read_episode_records(self.cfg.tenant_id,'b')['records'],[])
            with self.assertRaises(EventRejectedError):s.read_episode_records('other','a')
    def test_duplicate_operation_returns_no_extra_credit(self):
        with self.session() as s:
            s.ingest_temporal(self.event(10));s.ingest_temporal(self.event(20,BAD));e=self.event(30)
            a=s.ingest_temporal(e);b=s.ingest_temporal(e)
            self.assertEqual(a.to_dict(),b.to_dict());self.assertEqual(b.temporal.recovery_trajectory.contiguous_healthy_seconds,10)
            self.assertEqual(s._count,4)
    def test_record_size_rejection(self):
        with self.session(max_record_bytes=1024) as s:
            with self.assertRaises(JournalError):s.ingest_temporal(self.event(10))
        with self.session(max_record_bytes=1024) as s:self.assertEqual(s._count,0)
    def test_policy_mismatch_composition(self):
        self.add(10);a=self.a()
        with self.assertRaises(ConfigurationError):compose(a.present_state,replace(a.historical_context,present_policy_hash='bad'),a.recovery_trajectory,self.policy,watermark=a.watermark,max_evidence_refs=32)
    def test_unmatched_history_fail_closed(self):
        a=self.close()
        h=replace(a.historical_context,episodes=(replace(a.historical_context.episodes[0],episode_id='other'),))
        b=compose(a.present_state,h,a.recovery_trajectory,self.policy,watermark=a.watermark,max_evidence_refs=32)
        self.assertEqual(b.operational_verdict.status,'UNKNOWN');self.assertEqual(b.episode_lineage_status,'UNRECONCILED')
    def test_critical_not_silenced_by_lineage(self):
        self.start();a=self.a()
        h=replace(a.historical_context,episodes=())
        b=compose(a.present_state,h,a.recovery_trajectory,self.policy,watermark=a.watermark,max_evidence_refs=32)
        self.assertEqual(b.operational_verdict.status,'CRITICAL');self.assertEqual(b.episode_lineage_status,'UNRECONCILED')
    def test_record_rollback_on_sql_failure(self):
        with self.session() as s:
            s.ingest_temporal(self.event(10))
            s._db.execute("CREATE TRIGGER fail_second BEFORE INSERT ON ledger WHEN NEW.seq=2 BEGIN SELECT RAISE(ABORT,'injected fault'); END")
            s._db.commit()
            with self.assertRaises(JournalError):s.ingest_temporal(self.event(20,BAD))
            self.assertTrue(s.closed);self.assertTrue(s.tainted)
        with self.session() as s:
            self.assertEqual(s._count,1)
            self.assertEqual(s.engine.state.stats()['events_count'],1)
    def test_replay_detects_forged_assessment_even_rehashed(self):
        from arkhe_trajectory.journal import encode,chain
        with self.session() as s:s.ingest_temporal(self.event(10))
        with closing(sqlite3.connect(self.db)) as db, db:
            d=json.loads(db.execute('SELECT record FROM ledger WHERE seq=1').fetchone()[0])
            d['assessment']['temporal']['operational_verdict']['status']='CRITICAL'
            record=encode(d);digest=chain('0'*64,record)
            db.execute('UPDATE ledger SET record=?, digest=? WHERE seq=1',(record,digest))
            db.execute('UPDATE metadata SET tail=? WHERE id=1',(digest,))
        with self.assertRaises(JournalError):self.session()
    def test_missing_ledger_row_detected(self):
        with self.session() as s:s.ingest_temporal(self.event(10));s.ingest_temporal(self.event(20))
        with closing(sqlite3.connect(self.db)) as db, db:db.execute('DELETE FROM ledger WHERE seq=2')
        with self.assertRaises(JournalError):self.session()
    def test_temporal_archive_after_eviction(self):
        raw=self.cfg.to_dict();raw['max_trajectories']=1;self.cfg=JourneyConfig.from_dict(raw)
        with self.session() as s:
            for t,m in [(10,GOOD),(20,BAD),(30,GOOD),(40,GOOD),(50,GOOD)]:a=s.ingest_temporal(self.event(t,m))
            eid=a.temporal.episode_lifecycle[0].episode_id
            s.ingest_temporal(self.event(60,GOOD,'b'))
            a=s.assess_temporal(self.cfg.tenant_id,'a');self.assertEqual(a.operational_verdict.status,'UNKNOWN')
            self.assertTrue(any(q['episode']['status']=='CLOSED_CONFIRMED' for q in s.read_episode_records(self.cfg.tenant_id,'a',eid)['records']))
    def test_archive_detached(self):
        with self.session() as s:
            s.ingest_temporal(self.event(10));s.ingest_temporal(self.event(20,BAD))
            a=s.read_episode_records(self.cfg.tenant_id,'a')
            a['records'][0]['episode']['status']='fake'
            self.assertEqual(s.read_episode_records(self.cfg.tenant_id,'a')['records'][0]['episode']['status'],'OPEN_UNCONFIRMED')
    def test_journal_receipt_late_valid_and_no_lookahead(self):
        with self.session() as s:
            s.ingest_temporal(self.event(10,dict(GOOD,p95_latency_ms=2000),receipt=11))
            a=s.assess_temporal(self.cfg.tenant_id,'a',START+timedelta(seconds=10))
            self.assertEqual(a.operational_verdict.status,'UNKNOWN')
            b=s.assess_temporal(self.cfg.tenant_id,'a')
            self.assertEqual(b.operational_verdict.status,'CRITICAL')
    def test_temporal_scope(self):
        cfg=JourneyConfig.from_dict(json.loads((ROOT/'configs/journeys/cards.json').read_text()))
        with self.assertRaises(ConfigurationError):DurableTemporalSession(cfg,self.policy,self.db)
        with self.assertRaises(ConfigurationError):JourneyEngine(cfg,clock=lambda:self.now).assess_temporal(cfg.tenant_id,'x',self.policy)
    def test_verdict_ref_limit_critical_first(self):
        self.close();self.add(60,BAD);a=self.a()
        b=compose(a.present_state,a.historical_context,a.recovery_trajectory,self.policy,watermark=a.watermark,max_evidence_refs=1)
        self.assertEqual(b.operational_verdict.evidence_event_ids,('e6',));self.assertTrue(b.operational_verdict.evidence_truncated)
    def test_delayed_exact_retransmission(self):
        with self.session() as s:
            s.ingest_temporal(self.event(10));s.ingest_temporal(self.event(20,BAD));e=self.event(30)
            s.ingest_temporal(e);self.now=START+timedelta(seconds=35)
            a=s.ingest_temporal(e)
            self.assertEqual(a.temporal.recovery_trajectory.contiguous_healthy_seconds,10)
            self.assertEqual(s.engine.state.stats()['events_count'],3)
        with self.session() as s:self.assertEqual(s._count,4)
    def test_retransmission_after_ttl_rejected(self):
        with self.session() as s:
            e=self.event(10);s.ingest_temporal(e);self.now=START+timedelta(seconds=7210)
            with self.assertRaises(EventRejectedError):s.ingest_temporal(e)
            self.assertEqual(s._count,1)
    def test_policy_hash_identity_changes(self):
        self.assertNotEqual(self.policy.policy_hash,TemporalPolicy(self.policy.present,self.policy.historical,replace(self.policy.recovery,minimum_load=51)).policy_hash)
    def test_binding_drift_refused_before_write(self):
        with self.session() as s:
            s.ingest_temporal(self.event(10))
            s.policy=TemporalPolicy(self.policy.present,self.policy.historical,replace(self.policy.recovery,minimum_load=51))
            with self.assertRaises(JournalError):s.ingest_temporal(self.event(20))
            self.assertEqual(s._count,1)
        with self.session() as s:self.assertEqual(s._count,1)
