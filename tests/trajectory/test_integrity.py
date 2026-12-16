"""EXP-002 acceptance tests; synthetic clock, never production data."""
import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from arkhe_trajectory import (
    JourneyConfig, JourneyEngine, TrajectoryEvent, DurableJourneySession,
    ConfigurationError, EventRejectedError,
)

BASE=Path(__file__).resolve().parents[2]
LEGACY_HASH="f23a5492cf55fd69a07c094f73a1dbd1b1b863222110e0f3d753f3998d82d61f"

def legacy():
    return json.loads((BASE/"configs/journeys/cards.json").read_text())

def channel(age=20):
    d=legacy()
    d.update(evaluation_scope="channel", journey_id="card-channel-health",version="2",
             steps=[s for s in d["steps"] if s["step_id"]=="channel_window"])
    for rule in d["rules"]:
        rule["max_age_seconds"]=age
    return d

def transaction():
    d=legacy()
    d.update(evaluation_scope="transaction", journey_id="card-authorization-transaction",version="2",
             entry_step_id="receipt",steps=[s for s in d["steps"] if s["step_id"]!="channel_window"],
             baseline={}, rules=[])
    return d

class IntegrityTests(unittest.TestCase):
    def setUp(self):
        self.start=datetime(2026,12,16,tzinfo=timezone.utc)
        self.now=self.start
        self.counter=0
    def engine(self,raw):
        self.cfg=JourneyConfig.from_dict(raw)
        return JourneyEngine(self.cfg,clock=lambda:self.now)
    def make(self,t,step="channel_window",metrics=None,trajectory="one",event_time=None):
        self.now=self.start+timedelta(seconds=t)
        self.counter+=1
        return TrajectoryEvent(tenant_id=self.cfg.tenant_id,journey_id=self.cfg.journey_id,
             journey_version=self.cfg.version,trajectory_id=trajectory,event_id=f"e{self.counter}",
             step_id=step,event_time=self.start+timedelta(seconds=event_time if event_time is not None else t),
             ingested_at=self.now,metrics=dict(self.cfg.baseline) if metrics is None else metrics)
    def warmup(self,engine):
        for t in (0,10,20):
            a=engine.ingest(self.make(t))
        self.assertEqual(a.status,"normal")
    def test_legacy_hash_unchanged(self):
        self.assertEqual(JourneyConfig.from_dict(legacy()).configuration_hash,LEGACY_HASH)
    def test_metric_freshness_boundary_and_loss(self):
        engine=self.engine(channel());self.warmup(engine)
        for t,expected in [(30,"normal"),(40,"normal"),(50,"insufficient_evidence")]:
            a=engine.ingest(self.make(t,metrics={"p95_latency_ms":300}))
            self.assertEqual(a.status,expected)
        self.assertIn("queue_lag:queue-rising:stale",a.missing_metrics)
    def test_freshness_uses_evaluation_clock_not_watermark(self):
        engine=self.engine(channel());self.warmup(engine)
        self.now=self.start+timedelta(seconds=41)
        a=engine.check(self.cfg.tenant_id,"one")
        self.assertEqual(a.status,"insufficient_evidence")
        self.assertIn("p95_latency_ms:latency-slo:stale",a.missing_metrics)
    def test_gap_resets_warmup_and_recovery(self):
        engine=self.engine(channel());self.warmup(engine)
        self.assertEqual(engine.ingest(self.make(60)).status,"insufficient_evidence")
        self.assertEqual(engine.ingest(self.make(70)).status,"insufficient_evidence")
        self.assertEqual(engine.ingest(self.make(80)).status,"normal")
    def test_late_receipt_does_not_refresh_old_evidence(self):
        engine=self.engine(channel())
        a=engine.ingest(self.make(40,event_time=0))
        self.assertEqual(a.status,"insufficient_evidence")
        self.assertIn("p95_latency_ms:latency-slo:stale",a.missing_metrics)
    def test_current_deviation_remains_when_another_metric_stale(self):
        engine=self.engine(channel());self.warmup(engine)
        a=engine.ingest(self.make(50,metrics={"p95_latency_ms":1800}))
        self.assertEqual(a.status,"insufficient_evidence")
        self.assertIn("latency-slo",[f.rule_id for f in a.findings])
    def test_stale_metric_not_current_finding(self):
        engine=self.engine(channel());self.warmup(engine)
        a=engine.ingest(self.make(30,metrics={"p95_latency_ms":1800}))
        self.assertIn("latency-slo",[f.rule_id for f in a.findings])
        a=engine.ingest(self.make(60,metrics={"queue_lag":10}))
        self.assertEqual(a.status,"insufficient_evidence")
        self.assertNotIn("latency-slo",[f.rule_id for f in a.findings])
    def test_transaction_complete_and_in_progress(self):
        engine=self.engine(transaction())
        for t,step in enumerate(("receipt","validation","fraud_check","limit_lookup","authorization","response")):
            a=engine.ingest(self.make(t,step,{}))
            self.assertEqual(a.status,"normal" if step=="response" else "insufficient_evidence")
        self.assertFalse(a.missing_metrics)
    def test_transaction_terminal_without_entry_is_insufficient(self):
        engine=self.engine(transaction())
        a=engine.ingest(self.make(0,"response",{}))
        self.assertEqual(a.status,"insufficient_evidence")
        self.assertIn("receipt",a.missing_expected_steps)
    def test_transaction_invalid_transition_is_not_normal(self):
        engine=self.engine(transaction());engine.ingest(self.make(0,"receipt",{}))
        a=engine.ingest(self.make(1,"response",{}))
        self.assertEqual(a.status,"deviation")
        self.assertIn("unexpected_transition",[f.reason for f in a.findings])
    def test_transaction_deadline_remains(self):
        engine=self.engine(transaction());engine.ingest(self.make(0,"receipt",{}))
        self.now=self.start+timedelta(seconds=20)
        a=engine.check(self.cfg.tenant_id,"one")
        self.assertEqual(a.status,"insufficient_evidence")
        self.assertIn("step_deadline_exceeded",[f.reason for f in a.findings])
    def test_cross_domain_event_rejected(self):
        engine=self.engine(transaction())
        with self.assertRaises(EventRejectedError):
            engine.ingest(self.make(0,"channel_window",{}))
    def test_scope_validation(self):
        for raw in (dict(channel(),evaluation_scope="wrong"),
                    dict(transaction(),rules=legacy()["rules"]),
                    dict(transaction(),entry_step_id=None),channel(0),channel(301),
                    dict(channel(),steps=legacy()["steps"])):
            with self.subTest(raw=raw),self.assertRaises(ConfigurationError):
                JourneyConfig.from_dict(raw)
    def test_config_roundtrip_and_hash(self):
        cfg=JourneyConfig.from_dict(channel())
        self.assertEqual(cfg,JourneyConfig.from_dict(cfg.to_dict()))
        self.assertNotEqual(cfg.configuration_hash,JourneyConfig.from_dict(channel(21)).configuration_hash)
    def test_freshness_durable_replay(self):
        self.engine(channel())
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/"journey.db"
            with DurableJourneySession(self.cfg,path,clock=lambda:self.now) as session:
                for t in (0,10,20):
                    session.ingest(self.make(t))
                a=session.ingest(self.make(50,metrics={"p95_latency_ms":300}))
                self.assertEqual(a.status,"insufficient_evidence")
            with DurableJourneySession(self.cfg,path,clock=lambda:self.now) as session:
                self.assertEqual(session.check(self.cfg.tenant_id,"one").status,"insufficient_evidence")
    def test_profiles_match_packaged_config(self):
        from importlib import resources
        for name in ("cards-transaction","cards-channel"):
            local=json.loads((BASE/"configs/journeys"/(name+".json")).read_text())
            package=json.loads(resources.files("arkhe_trajectory").joinpath("presets",name+".json").read_text())
            self.assertEqual(local,package)
            self.assertEqual(JourneyConfig.from_dict(local).version,"2")
    def test_rules_with_distinct_age_do_not_share_cached_results(self):
        d=channel();d["rules"]=[
            dict(rule_id="short",metric="queue_lag",operator="gt",threshold=0,aggregation="mean",step_id="channel_window",max_age_seconds=10),
            dict(rule_id="long",metric="queue_lag",operator="gt",threshold=0,aggregation="mean",step_id="channel_window",max_age_seconds=60)]
        engine=self.engine(d)
        for t,value in [(0,100),(30,10)]:
            a=engine.ingest(self.make(t,metrics={"queue_lag":value}))
        findings={f.rule_id:f for f in a.findings}
        self.assertEqual(findings["short"].observed,10)
        self.assertEqual(findings["long"].observed,55)
        self.assertEqual(findings["short"].sample_count,1)
        self.assertEqual(findings["long"].sample_count,2)
        self.assertEqual(len(findings["short"].evidence_event_ids),1)
    def test_persistence_cannot_bridge_an_outage(self):
        d=channel();d["rules"]=[dict(rule_id="persistent",metric="queue_lag",operator="gt",threshold=20,
           step_id="channel_window",persistence=2,max_age_seconds=20)]
        engine=self.engine(d)
        self.assertEqual(engine.ingest(self.make(0,metrics={"queue_lag":50})).status,"insufficient_evidence")
        self.assertEqual(engine.ingest(self.make(40,metrics={"queue_lag":60})).status,"insufficient_evidence")
        self.assertEqual(engine.ingest(self.make(50,metrics={"queue_lag":60})).status,"deviation")
    def test_historical_check_does_not_use_future_refresh(self):
        engine=self.engine(channel());self.warmup(engine)
        engine.ingest(self.make(30,metrics={"p95_latency_ms":300}))
        engine.ingest(self.make(60))
        a=engine.check(self.cfg.tenant_id,"one",as_of=self.start+timedelta(seconds=50))
        self.assertEqual(a.status,"insufficient_evidence")
        self.assertIn("queue_lag:queue-rising:stale",a.missing_metrics)
    def test_cross_tenant_rejected_without_polluting_channel(self):
        from dataclasses import replace
        engine=self.engine(channel());self.warmup(engine)
        with self.assertRaises(EventRejectedError):
            engine.ingest(replace(self.make(30),tenant_id="another-tenant"))
        self.assertEqual(engine.ingest(self.make(40)).status,"normal")
    def test_transaction_scope_rejects_disconnected_and_no_terminal(self):
        d=transaction();d["steps"].append({"step_id":"orphan"})
        with self.assertRaises(ConfigurationError):JourneyConfig.from_dict(d)
        d=transaction();d["steps"][-1].update(expected_next=["receipt"],max_delay_seconds=1)
        with self.assertRaises(ConfigurationError):JourneyConfig.from_dict(d)
    def test_invalid_freshness_values(self):
        for age in (True,-1,float("inf"),float("nan")):
            with self.subTest(age=age),self.assertRaises(ConfigurationError):JourneyConfig.from_dict(channel(age))
    def test_cli_new_preset_keeps_version_and_stays_valid(self):
        import contextlib,io
        from arkhe_trajectory.cli import main
        with tempfile.TemporaryDirectory() as tmp,contextlib.redirect_stdout(io.StringIO()):
            path=Path(tmp)/"channel.json"
            self.assertEqual(main(["init","--preset","cards-channel","--tenant","test-tenant","--output",str(path)]),0)
            c=JourneyConfig.from_dict(json.loads(path.read_text()))
            self.assertEqual((c.version,c.evaluation_scope,c.tenant_id),("2","channel","test-tenant"))
