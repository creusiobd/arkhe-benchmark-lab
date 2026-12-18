"""Focused, offline admission observer tests; actual frozen journal and lifecycle."""
import sqlite3
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[3]
saved_path = sys.path[:]
sys.path[:0] = [
    str(ROOT / "docs/performance/pef003b"),
    str(ROOT / "docs/trajectory-experiments/exp004-09-05a"),
    str(ROOT / "docs/trajectory-experiments/exp004-09-06d"),
]
try:
    from admission_observer import AdmissionObserver
    from durable_admission import DurableAdmission, JournalError, canonical, behavior_manifest
    from durable_watermark import CHANNEL, COUNTER_SOURCE, SHARDS, at, b64
    from cumulative_contract import COUNTER_KEYS
    from fixtures_cumulative import counters, histogram
    from lifecycle import Lifecycle, InjectedStop, snapshot
finally:
    sys.path[:] = saved_path

GAUGE = canonical(dict(bucket_duration_s=10, bucket_complete=1, queue_lag=0,
                       worker_occupancy=.2, occupancy_coverage=1))


def points(n, end):
    return {COUNTER_SOURCE: (-10, counters({k: n for k in COUNTER_KEYS}, CHANNEL, at(-10), at(end))),
            **{s: (-10, histogram([101] * (n // 2), CHANNEL, at(-10), at(end),
                                    bounds=(0, 100, 101, 200))) for s in SHARDS}}


def bad_clock():
    raise RuntimeError("test observer fault")


def observer(mode):
    return AdmissionObserver(enabled=mode != "off", **({"clock": bad_clock} if mode == "fault" else {}))


class AdmissionObserverAudit(unittest.TestCase):
    def check_report(self, ob, mode, commits, outcome="returned"):
        r = ob.report()
        self.assertEqual(r.command_outcome, outcome)
        self.assertEqual(r.status, {"off": "disabled", "on": "complete", "fault": "observer_error"}[mode])
        if mode == "on":
            self.assertEqual(r.commit_calls, commits)
            self.assertGreaterEqual(r.command_ns, 0)
            if commits:
                self.assertEqual(r.commit_outcome, "returned")
                self.assertGreaterEqual(r.command_ns, r.commit_ns)
            else:
                self.assertIsNone(r.commit_ns)
                self.assertIsNone(r.commit_outcome)
        else:
            self.assertIsNone(r.command_ns)
            self.assertIsNone(r.commit_ns)
        self.assertIsNone(sys.getprofile())

    def direct_case(self, path, mode):
        receipts = []
        with DurableAdmission(path, windows=2) as j:
            def call(name, *args, request_id=None, **kw):
                ob = observer(mode)
                r = ob.run(getattr(j, name), *args, journal_db=j.db,
                           request_id=j.seq + 1 if request_id is None else request_id, **kw)
                self.check_report(ob, mode, int(request_id is None))
                receipts.append(r)
                return r
            call("bootstrap", points(0, 0))
            call("begin", 10)
            call("open_tick", 10)
            for s, (ep, raw) in points(100, 10).items():
                call("offer", s, 10, raw, epoch=ep)
            a = call("offer", "gauge", 10, GAUGE)
            self.assertEqual(a["result"], "ACCEPTED")
            self.assertEqual(call("offer", "gauge", 10, GAUGE, request_id=a["request_id"]), a)
            self.assertEqual(call("offer", "gauge", 10, GAUGE)["result"], "BACKPRESSURE_ITEMS")
            call("finish_tick", 2)
            for tick in range(11, 16):
                call("open_tick", tick)
                sealed = call("finish_tick", 2)
            self.assertEqual(sealed["result"]["delivery_verdict"], "CRITICAL")
            self.assertEqual(sealed["result"]["visibility"], "DEGRADED")
            call("begin", 20)
            call("open_tick", 20)
            self.assertEqual(call("offer", "gauge", 20, GAUGE)["result"], "ACCEPTED")
            self.assertEqual(call("offer", None, 20, b"")["result"], "INVALID")
            for tick in range(20, 26):
                if tick != 20:
                    call("open_tick", tick)
                sealed = call("finish_tick", 0)
            self.assertEqual(sealed["result"]["counts"]["expired"], 1)
            self.assertNotIn(sealed["result"]["delivery_verdict"], {"NOMINAL", "RECOVERED", "RECOVERY_IN_PROGRESS"})
            before = snapshot(j)
            ledger = j.db.execute("SELECT * FROM journal ORDER BY seq").fetchall()
            binding = j.binding
            anchor = j.anchor()
        with DurableAdmission(path, windows=2, expected_anchor=anchor) as j:
            self.assertEqual(snapshot(j), before)
            self.assertEqual(j.db.execute("SELECT * FROM journal ORDER BY seq").fetchall(), ledger)
        return canonical([receipts, before, ledger, binding])

    def test_direct_canonical_equivalence(self):
        with tempfile.TemporaryDirectory() as tmp:
            manifest = behavior_manifest()
            results = [self.direct_case(Path(tmp) / (m + ".sqlite"), m) for m in ("off", "on", "fault")]
            self.assertEqual(results[0], results[1])
            self.assertEqual(results[0], results[2])
            self.assertEqual(behavior_manifest(), manifest)

    def test_rollback_and_reopen(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "j.sqlite"
            with DurableAdmission(path) as j:
                j.bootstrap(points(0, 0), request_id=1)
                j.begin(10, request_id=2)
                j.open_tick(10, request_id=3)
                before = snapshot(j)
                anchor = j.anchor()
                ob = AdmissionObserver(enabled=True)
                with self.assertRaisesRegex(JournalError, "injected"):
                    ob.run(j.offer, "gauge", 10, GAUGE, request_id=4, fail_before_commit=True, journal_db=j.db)
                self.check_report(ob, "on", 0, "raised")
            with DurableAdmission(path, expected_anchor=anchor) as j:
                self.assertEqual(snapshot(j), before)

    def lifecycle_case(self, path, mode):
        owner = Lifecycle(path)
        cmds = [dict(kind="bootstrap", points={s: [ep, b64(raw)] for s, (ep, raw) in points(0, 0).items()}),
                dict(kind="begin", end=10), dict(kind="open_tick", now=10),
                dict(kind="offer", source="gauge", end=10, raw=b64(GAUGE), epoch=None),
                dict(kind="finish_tick", budget=0)]
        try:
            for i, cmd in enumerate(cmds):
                fault = {2: "after_intent", 3: "after_journal"}.get(i)
                ob = observer(mode)
                if fault:
                    anchor = owner.anchor()
                    with self.assertRaises(InjectedStop):
                        ob.run(owner.submit, cmd, stop=fault, journal_db=owner.j.db)
                    self.check_report(ob, mode, int(fault == "after_journal"), "raised")
                    owner.close()
                    owner = Lifecycle(path, expected_anchor=anchor)
                    self.assertEqual(owner.evidence()[-1]["seq"], i + 1)
                else:
                    ob.run(owner.submit, cmd, journal_db=owner.j.db)
                    self.check_report(ob, mode, 1)
            result = canonical([owner.anchor(), owner.evidence(), snapshot(owner.j)])
        finally:
            owner.close()
        return result

    def test_lifecycle_equivalence_across_faults(self):
        with tempfile.TemporaryDirectory() as tmp:
            results = [self.lifecycle_case(Path(tmp) / m, m) for m in ("off", "on", "fault")]
            self.assertEqual(results[0], results[1])
            self.assertEqual(results[0], results[2])

    def test_disabled_no_clock_one_shot(self):
        target = object()
        with patch.object(sys, "setprofile", side_effect=AssertionError("must not install")):
            ob = AdmissionObserver(clock=bad_clock)
            self.assertIs(ob.run(lambda: target), target)
            self.check_report(ob, "off", 0)
            with self.assertRaisesRegex(RuntimeError, "one_shot"):
                ob.run(lambda: self.fail("second call"))

    def test_exact_connection_and_autocommit(self):
        with closing(sqlite3.connect(":memory:", isolation_level=None)) as a, closing(sqlite3.connect(":memory:")) as b:
            def call():
                b.commit()
                a.execute("CREATE TABLE sample (n)")
                a.execute("INSERT INTO sample VALUES (1)")
            ob = AdmissionObserver(enabled=True)
            ob.run(call, journal_db=a)
            self.check_report(ob, "on", 0)
            self.assertEqual(a.execute("SELECT * FROM sample").fetchall(), [(1,)])

    def test_commit_exception(self):
        db = sqlite3.connect(":memory:")
        db.close()
        ob = AdmissionObserver(enabled=True)
        with self.assertRaises(sqlite3.ProgrammingError):
            ob.run(db.commit, journal_db=db)
        # A no-argument direct bound commit must emit c_exception on all supported CPython versions.
        r = ob.report()
        self.assertEqual((r.status, r.command_outcome, r.commit_calls, r.commit_outcome),
                         ("complete", "raised", 1, "raised"))
        self.assertGreaterEqual(r.command_ns, r.commit_ns)

    def test_direct_commit_return_is_observed(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "direct.sqlite"
            with closing(sqlite3.connect(path)) as db:
                db.execute("CREATE TABLE sample (n)")
                db.execute("INSERT INTO sample VALUES (1)")
                ob = AdmissionObserver(enabled=True)
                self.assertIsNone(ob.run(db.commit, journal_db=db))
                self.check_report(ob, "on", 1)
            with closing(sqlite3.connect(path)) as db:
                self.assertEqual(db.execute("SELECT * FROM sample").fetchall(), [(1,)])

    def test_missing_direct_commit_events_are_not_complete(self):
        # Model a runtime that reports the installed hook but delivers no C events.
        callbacks = [None]
        def set_fake(callback):
            callbacks[0] = callback
        def get_fake():
            return callbacks[0]
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "missing.sqlite"
            with closing(sqlite3.connect(path)) as db:
                db.execute("CREATE TABLE sample (n)")
                db.execute("INSERT INTO sample VALUES (1)")
                ob = AdmissionObserver(enabled=True)
                with patch.object(sys, "setprofile", side_effect=set_fake), patch.object(sys, "getprofile", side_effect=get_fake):
                    self.assertIsNone(ob.run(db.commit, journal_db=db))
                r = ob.report()
                self.assertEqual((r.status, r.command_outcome, r.commit_calls),
                                 ("missing_commit_events", "returned", 0))
                self.assertIsNone(r.command_ns)
                self.assertIsNone(r.commit_ns)
                self.assertIsNone(callbacks[0])
            with closing(sqlite3.connect(path)) as db:
                self.assertEqual(db.execute("SELECT * FROM sample").fetchall(), [(1,)])

    def test_unsupported_native_target_censors_but_preserves_call(self):
        with closing(sqlite3.connect(":memory:", isolation_level=None)) as db:
            ob = AdmissionObserver(enabled=True)
            cursor = ob.run(db.execute, "CREATE TABLE sample (n)", journal_db=db)
            self.assertIsInstance(cursor, sqlite3.Cursor)
            r = ob.report()
            self.assertEqual((r.status, r.command_outcome), ("unsupported_target", "returned"))
            self.assertIsNone(r.command_ns)
            self.assertIsNone(r.commit_ns)
            self.assertEqual(db.execute("SELECT * FROM sample").fetchall(), [])
            ob = AdmissionObserver(enabled=True)
            with self.assertRaises(TypeError):
                ob.run(db.commit, 1, journal_db=db)
            self.assertEqual((ob.report().status, ob.report().command_outcome), ("unsupported_target", "raised"))
            self.assertIsNone(ob.report().commit_ns)

    def test_multi_commit_censors(self):
        with closing(sqlite3.connect(":memory:")) as db:
            def target():
                db.commit()
                db.commit()
                return 42
            ob = AdmissionObserver(enabled=True)
            self.assertEqual(ob.run(target, journal_db=db), 42)
            r = ob.report()
            self.assertEqual((r.status, r.commit_calls), ("multiple_commits", 2))
            self.assertIsNone(r.commit_ns)
            self.assertIsNone(r.command_ns)

    def test_clock_fault_mid_command(self):
        with closing(sqlite3.connect(":memory:")) as db:
            ticks = iter([3, 4, 2])
            ob = AdmissionObserver(enabled=True, clock=lambda: next(ticks))
            self.assertIsNone(ob.run(db.commit, journal_db=db))
            r = ob.report()
            self.assertEqual(r.status, "clock_invalid")
            self.assertEqual(r.commit_calls, 1)
            self.assertIsNone(r.commit_ns)
            self.assertIsNone(r.command_ns)

    def test_existing_profiler_preserved(self):
        with closing(sqlite3.connect(":memory:")) as db:
            def prior(*args):
                pass
            sys.setprofile(prior)
            try:
                ob = AdmissionObserver(enabled=True)
                ob.run(db.commit, journal_db=db)
                self.assertIs(sys.getprofile(), prior)
                self.assertEqual(ob.report().status, "blocked_existing_profiler")
            finally:
                sys.setprofile(None)

    def test_displaced_hook_preserved(self):
        with closing(sqlite3.connect(":memory:")) as db:
            def replacement(*args):
                pass
            def target():
                sys.setprofile(replacement)
                db.commit()
                return 42
            ob = AdmissionObserver(enabled=True)
            try:
                self.assertEqual(ob.run(target, journal_db=db), 42)
                self.assertIs(sys.getprofile(), replacement)
                self.assertEqual(ob.report().status, "hook_displaced")
                self.assertIsNone(ob.report().command_ns)
            finally:
                sys.setprofile(None)

    def test_detach_failure_censors(self):
        real_setprofile = sys.setprofile
        def install_only(callback):
            if callback is None:
                raise RuntimeError("detach denied")
            real_setprofile(callback)
        with closing(sqlite3.connect(":memory:")) as db:
            ob = AdmissionObserver(enabled=True)
            try:
                with patch.object(sys, "setprofile", side_effect=install_only):
                    ob.run(db.commit, journal_db=db)
                self.assertEqual(ob.report().status, "detach_failed")
                self.assertIsNone(ob.report().commit_ns)
            finally:
                real_setprofile(None)

    def test_install_failed_and_domain_exception(self):
        with closing(sqlite3.connect(":memory:")) as db:
            with patch.object(sys, "setprofile", side_effect=RuntimeError("blocked")):
                ob = AdmissionObserver(enabled=True)
                ob.run(db.commit, journal_db=db)
                self.assertEqual(ob.report().status, "install_failed")
            marker = RuntimeError("original")
            def target():
                raise marker
            ob = AdmissionObserver(enabled=True, clock=bad_clock)
            try:
                ob.run(target, journal_db=db)
            except RuntimeError as got:
                self.assertIs(got, marker)
            else:
                self.fail("lost domain exception")
            self.check_report(ob, "fault", 0, "raised")


if __name__ == "__main__":
    unittest.main()
