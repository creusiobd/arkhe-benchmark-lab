"""PEF-003.A: pure, synthetic local tests. No app server, network or actuator."""
import hashlib
import json
import sqlite3
import sys
import tempfile
import unittest
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from arkhe_trajectory import (JourneyConfig, JourneyEngine, TrajectoryEvent,
                              DurableTemporalSession, ConfigurationError)
from arkhe_trajectory.temporal import TemporalPolicy, evaluate_temporal
from arkhe_trajectory.present import PresentPolicy
from arkhe_trajectory.history import HistoricalPolicy
from arkhe_trajectory.recovery import RecoveryPolicy

ROOT = Path(__file__).resolve().parents[2]
# These paths contain laboratory-only modules, not production entry points.
_paths = [str(ROOT / "docs/performance/pef003a"),
          str(ROOT / "docs/trajectory-experiments/exp004-09-04a")]
sys.path[:0] = _paths
try:
    from cognitive_observer import CognitiveObserver
    from sealed_temporal import assess_sealed
finally:
    del sys.path[:len(_paths)]

START = datetime(2026, 12, 16, tzinfo=timezone.utc)
GOOD = dict(bucket_duration_s=10, bucket_complete=1, p95_latency_ms=160,
            terminal_count=100, timeout_rate=0, resolved_attempt_count=100,
            timeout_count=0, technical_decline_rate=0, technical_failure_count=0,
            queue_lag=0, worker_occupancy=.1, occupancy_coverage=1,
            retry_rate=0, attempt_count=100, retry_count=0, arrival_count=100)
BAD = dict(GOOD, p95_latency_ms=2000, queue_lag=100,
           worker_occupancy=.98, retry_rate=.5, retry_count=50)


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


class ObserverAudit(unittest.TestCase):
    def setUp(self):
        def read(name):
            return json.loads((ROOT / "configs/journeys" / name).read_text())
        self.cfg = JourneyConfig.from_dict(read("cards-channel-present.json"))
        self.policy = TemporalPolicy(
            PresentPolicy.from_dict(read("cards-present-policy.json")),
            HistoricalPolicy("history", "1", 300, 512, 64),
            RecoveryPolicy("recovery", "1", 30, 300, "arrival_count", 50, 2, 2, 64))
        self.identity = dict(tenant_id=self.cfg.tenant_id, journey_id=self.cfg.journey_id,
                             journey_version=self.cfg.version, trajectory_id="a",
                             configuration_hash=self.cfg.configuration_hash)

    def event(self, t, metrics, delay=0):
        return TrajectoryEvent(self.cfg.tenant_id, self.cfg.journey_id, self.cfg.version,
                               "a", f"e{t}", "channel_window",
                               START + timedelta(seconds=t),
                               START + timedelta(seconds=t+delay), metrics)

    def evaluate(self, route, mode, events, t, loss=None, limit=4096):
        root = evaluate_temporal if route == "direct" else assess_sealed
        observer = CognitiveObserver(route=route, root=root, enabled=mode != "off",
                                     max_samples=limit)
        kw = dict(evaluated_at=START + timedelta(seconds=t+(5 if route == "sealed" else 0)),
                  context_loss=loss, identity=self.identity,
                  max_evidence_refs=self.cfg.max_evidence_refs)
        if route == "sealed":
            kw.update(bucket_end=START+timedelta(seconds=t), delay_seconds=5)
        if mode == "fault":
            with patch("cognitive_observer.perf_counter_ns", side_effect=RuntimeError("test fault")):
                result = observer.run(root, self.policy, events, **kw)
        else:
            result = observer.run(root, self.policy, events, **kw)
        return result.to_dict(), observer.report()

    def scenario(self, route, mode, limit=4096):
        delay = 5 if route == "sealed" else 0
        events, results, reports = [], [], []
        frames = [(10, GOOD, None), (20, BAD, None), (30, GOOD, None),
                  (40, GOOD, None), (50, GOOD, None), (60, BAD, None),
                  (70, dict(GOOD, terminal_count=0), None),
                  (80, GOOD, "transport_loss")]
        for t, metrics, loss in frames:
            events.append(self.event(t, metrics, delay))
            result, report = self.evaluate(route, mode, tuple(events), t, loss, limit)
            results.append(result)
            reports.append(report)
        return results, reports

    def test_off_on_fault_identical_both_routes(self):
        for route in ("direct", "sealed"):
            baseline, off = self.scenario(route, "off")
            enabled, reports = self.scenario(route, "on")
            failed, faults = self.scenario(route, "fault")
            with self.subTest(route=route):
                self.assertEqual(canonical(baseline), canonical(enabled))
                self.assertEqual(canonical(baseline), canonical(failed))
                self.assertEqual([r["operational_verdict"]["status"] for r in baseline],
                                 ["NOMINAL", "CRITICAL", "RECOVERY_IN_PROGRESS",
                                  "RECOVERY_IN_PROGRESS", "RECOVERED", "CRITICAL",
                                  "UNKNOWN", "UNKNOWN"])
                self.assertTrue(all(r.status == "disabled" and not r.samples for r in off))
                self.assertTrue(all(r.status == "observer_error" and r.dropped > 0 for r in faults))
                for report in reports:
                    self.assertEqual(report.status, "complete")
                    self.assertEqual(report.roots_started, 1)
                    self.assertEqual(report.stages_started, len(report.samples))
                    self.assertEqual(report.dropped, 0)
                    self.assertEqual({s.stage for s in report.samples if s.scope == "root"},
                                     {"diagnostic", "present", "history", "recovery", "compose"})
                    self.assertTrue(any(s.stage == "present" and s.scope == "nested"
                                        for s in report.samples))
                    self.assertTrue(all(s.duration_ns >= 0 and s.outcome == "ok" for s in report.samples))
                self.assertIsNone(sys.getprofile())

    def test_overflow_does_not_change_results(self):
        baseline, _ = self.scenario("sealed", "off")
        result, reports = self.scenario("sealed", "on", limit=1)
        self.assertEqual(canonical(baseline), canonical(result))
        for r in reports:
            self.assertEqual(r.status, "overflow")
            self.assertEqual(len(r.samples), 1)
            self.assertEqual(r.stages_started, r.dropped+1)
            self.assertGreater(r.dropped, 0)

    def test_existing_profiler_is_preserved(self):
        def existing(frame, event, arg):
            return None
        self.assertIsNone(sys.getprofile())
        sys.setprofile(existing)
        try:
            value, report = self.evaluate("direct", "on", (), 10)
            preserved = sys.getprofile() is existing
        finally:
            sys.setprofile(None)
        self.assertTrue(preserved)
        self.assertEqual(report.status, "blocked_existing_profiler")
        self.assertEqual(value["operational_verdict"]["status"], "UNKNOWN")

    def test_domain_exception_propagates_and_detaches(self):
        observer = CognitiveObserver(route="sealed", root=assess_sealed, enabled=True)
        with self.assertRaises(ConfigurationError):
            observer.run(assess_sealed, self.policy, (), evaluated_at=START,
                         bucket_end=START, delay_seconds=5, context_loss=None,
                         identity=self.identity, max_evidence_refs=32)
        self.assertIsNone(sys.getprofile())
        samples = observer.report().samples
        self.assertEqual(len(samples), 1)
        self.assertEqual(samples[0].outcome, "no_result")

    def test_single_domain_call_and_disabled_clock(self):
        calls = []
        obs = CognitiveObserver()
        with patch("cognitive_observer.perf_counter_ns", side_effect=AssertionError("no clock")):
            self.assertIs(obs.run(lambda: calls.append(1)), None)
        self.assertEqual(calls, [1])
        self.assertEqual(obs.report().status, "disabled")

    def journal_run(self, mode):
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "journal.db"
            now = [START]
            hashes, reports, clock_calls = [], [], []
            def clock():
                clock_calls.append(1)
                return now[0]
            with DurableTemporalSession(self.cfg, self.policy, db, clock=clock) as session:
                for t, metrics in ((10, GOOD), (20, BAD), (30, GOOD), (40, GOOD), (50, GOOD)):
                    now[0] = START + timedelta(seconds=t)
                    evt = self.event(t, metrics)
                    obs = CognitiveObserver(enabled=mode != "off")
                    if mode == "fault":
                        with patch("cognitive_observer.perf_counter_ns", side_effect=RuntimeError("test fault")):
                            result = obs.run(session.ingest_temporal, evt)
                    else:
                        result = obs.run(session.ingest_temporal, evt)
                    hashes.append(hashlib.sha256(canonical(result.to_dict())).hexdigest())
                    reports.append(obs.report().status)
                end_state = session.engine.state.stats()
            with closing(sqlite3.connect(db)) as connection:
                # Compare the full logical records, not platform-specific DB bytes.
                rows = connection.execute("SELECT * FROM ledger ORDER BY seq").fetchall()
            with DurableTemporalSession(self.cfg, self.policy, db, clock=clock) as reopened:
                restored = reopened.engine.state.stats()
            return (hashes, rows, end_state, restored, len(clock_calls)), reports

    def test_sdk_durable_receipts_and_replay_equivalent(self):
        baseline, _ = self.journal_run("off")
        observed, reports = self.journal_run("on")
        failed, failures = self.journal_run("fault")
        self.assertEqual(baseline, observed)
        self.assertEqual(baseline, failed)
        self.assertEqual(reports, ["complete"]*5)
        self.assertEqual(failures, ["observer_error"]*5)

    def test_mid_call_clock_failure_preserves_output(self):
        baseline, _ = self.evaluate("direct", "off", (self.event(10, GOOD),), 10)
        from time import perf_counter_ns
        calls = []
        def unstable_clock():
            calls.append(1)
            if len(calls) == 5:
                raise RuntimeError("mid-call fault")
            return perf_counter_ns()
        with patch("cognitive_observer.perf_counter_ns", side_effect=unstable_clock):
            result, report = self.evaluate("direct", "on", (self.event(10, GOOD),), 10)
        self.assertEqual(canonical(baseline), canonical(result))
        self.assertEqual(report.status, "observer_error")
        self.assertGreater(len(report.samples), 0)
        self.assertGreater(report.dropped, 0)
        self.assertIsNone(sys.getprofile())

    def test_missing_root_and_install_failure(self):
        calls = []
        observer = CognitiveObserver(enabled=True)
        observer.run(lambda: calls.append(1))
        self.assertEqual(observer.report().status, "no_root")
        with self.assertRaises(RuntimeError):
            observer.run(lambda: calls.append(2))
        observer = CognitiveObserver(enabled=True)
        with patch("cognitive_observer.sys.setprofile", side_effect=RuntimeError("denied")):
            observer.run(lambda: calls.append(3))
        self.assertEqual(calls, [1, 3])
        self.assertEqual(observer.report().status, "install_failed")
        self.assertIsNone(sys.getprofile())

    def test_sealed_late_or_missing_evidence(self):
        for events in ((self.event(10, GOOD, 5), self.event(20, BAD, 6)),
                       (self.event(10, GOOD, 5),)):
            off, _ = self.evaluate("sealed", "off", events, 20)
            on, report = self.evaluate("sealed", "on", events, 20)
            self.assertEqual(canonical(off), canonical(on))
            self.assertEqual(on["operational_verdict"]["status"], "UNKNOWN")
            self.assertEqual(report.status, "complete")

    def test_engine_clock_and_state_unchanged(self):
        def run(enabled):
            now = [START+timedelta(seconds=10)]
            calls = []
            def clock():
                calls.append(1)
                return now[0]
            engine = JourneyEngine(self.cfg, clock=clock)
            engine.ingest(self.event(10, GOOD))
            obs = CognitiveObserver(enabled=enabled)
            result = obs.run(engine.assess_temporal, self.cfg.tenant_id, "a", self.policy)
            return canonical(result.to_dict()), engine.state.stats(), len(calls)
        self.assertEqual(run(False), run(True))


if __name__ == "__main__":
    unittest.main()
