import sqlite3
import tempfile
import unittest
from pathlib import Path
from durable_watermark import DurableWatermark,JournalError,COUNTER_SOURCE,SHARDS,canonical,at,CHANNEL
from fixtures_cumulative import counters,histogram
from cumulative_contract import COUNTER_KEYS

GAUGE=dict(bucket_duration_s=10,bucket_complete=1,queue_lag=0,worker_occupancy=.2,occupancy_coverage=1)
def inputs(n,end,epoch=-10):
    v={k:n for k in COUNTER_KEYS}
    return {COUNTER_SOURCE:(epoch,counters(v,CHANNEL,at(epoch),at(end))),
            **{s:(epoch,histogram([101]*(n//2),CHANNEL,at(epoch),at(end),bounds=(0,100,101,200))) for s in SHARDS}}
def submit_all(j,n,end,offset=0):
    j.submit("gauge",end,end+offset,canonical(GAUGE))
    for s,(ep,raw) in inputs(n,end).items():j.submit(s,end,end+offset,raw,epoch=ep)

class WatermarkTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.path=Path(self.tmp.name)/"journal.sqlite"
    def tearDown(self):self.tmp.cleanup()

    def test_deadline_and_idempotence(self):
        with DurableWatermark(self.path) as j:
            j.bootstrap(inputs(0,0));submit_all(j,100,10)
            self.assertEqual(j.submit("gauge",10,12,canonical(GAUGE))["status"],"DUPLICATE")
            self.assertEqual(j.advance(14)["frames"],[])
            f=j.advance(15)["frames"][0]
            self.assertEqual(f["metrics"]["p95_latency_ms"],101)
            self.assertEqual(f["visibility"],"CONTINUOUS")
            self.assertEqual(j.submit("gauge",10,15,canonical(GAUGE))["status"],"DUPLICATE_FINALIZED")
            self.assertEqual(j.submit("gauge",10,16,canonical(dict(GAUGE,queue_lag=5)))["status"],"LATE")
            self.assertEqual(j.advance(16)["frames"],[])
            self.assertEqual(j.frames(),[f])

    def test_conflict_and_partial(self):
        with DurableWatermark(self.path) as j:
            j.bootstrap(inputs(0,0));submit_all(j,100,10)
            ep,raw=inputs(102,10)["shard-a"]
            self.assertEqual(j.submit("shard-a",10,11,raw,epoch=ep)["status"],"CONFLICT")
            f=j.advance(15)["frames"][0]
            self.assertEqual(f["visibility"],"DEGRADED")
            self.assertNotIn("p95_latency_ms",f["metrics"])
            self.assertEqual(f["metrics"]["terminal_count"],100)
            self.assertIn("conflict:shard-a",f["reasons"])

    def test_late_and_missed_deadline(self):
        with DurableWatermark(self.path) as j:
            j.bootstrap(inputs(0,0));submit_all(j,100,10)
            f=j.advance(16)["frames"][0]
            self.assertIsNone(f["verdict"]);self.assertIsNone(f["event_id"])
            self.assertIn("finalization_deadline_missed",f["reasons"])
            submit_all(j,200,20)
            f=j.advance(25)["frames"][0]
            self.assertEqual(f["visibility"],"DEGRADED")
            self.assertNotIn("p95_latency_ms",f["metrics"])
            self.assertNotIn("terminal_count",f["metrics"])

    def test_restart_and_rollback(self):
        with DurableWatermark(self.path) as j:
            j.bootstrap(inputs(0,0));submit_all(j,100,10)
            with self.assertRaisesRegex(JournalError,"injected"):
                j.advance(15,fail_before_commit=True)
            with self.assertRaisesRegex(JournalError,"reopen"):
                j.advance(15)
        with DurableWatermark(self.path) as j:
            self.assertEqual(j.frames(),[])
            f=j.advance(15)["frames"][0]
        with DurableWatermark(self.path) as j:
            self.assertEqual(j.frames(),[f]);self.assertEqual(j.advance(15)["frames"],[])
            submit_all(j,200,20);self.assertEqual(j.advance(25)["frames"][0]["metrics"]["terminal_count"],100)

    def test_stale_writer_and_binding(self):
        with DurableWatermark(self.path) as a,DurableWatermark(self.path) as b:
            a.bootstrap(inputs(0,0))
            with self.assertRaisesRegex(JournalError,"stale_owner"):b.advance(1)
        with self.assertRaisesRegex(JournalError,"binding_mismatch"):DurableWatermark(self.path,windows=15)

    def test_tamper_detected(self):
        with DurableWatermark(self.path) as j:j.bootstrap(inputs(0,0))
        with sqlite3.connect(self.path) as db:db.execute("UPDATE journal SET record='{}' WHERE seq=1")
        with self.assertRaisesRegex(JournalError,"journal_digest"):DurableWatermark(self.path)

    def test_history_guard_duration(self):
        with DurableWatermark(self.path,windows=33) as j:
            j.bootstrap(inputs(0,0))
            j.advance(15)
            for i in range(2,34):
                submit_all(j,100*i,10*i)
                f=j.advance(10*i+5)["frames"][0]
                if i==2:self.assertEqual(f["current_continuity"],"LOST")
                if 3<=i<32:
                    self.assertEqual(f["current_continuity"],"CONTINUOUS")
                    self.assertTrue(f["history_compromised"])
                if i>=32:self.assertEqual(f["visibility"],"CONTINUOUS")

    def test_invalid_gauge_and_unbound(self):
        with DurableWatermark(self.path) as j:
            j.bootstrap(inputs(0,0))
            self.assertEqual(j.submit("rogue",10,10,b"{}")["status"],"REJECTED")
            j.submit("gauge",10,10,b'{"bucket_duration_s":10,"bucket_complete":1,"queue_lag":1e999}')
            f=j.advance(15)["frames"][0]
            self.assertIsNone(f["event_id"]);self.assertIn("invalid_gauge",f["reasons"])

if __name__=="__main__":unittest.main(verbosity=2)
