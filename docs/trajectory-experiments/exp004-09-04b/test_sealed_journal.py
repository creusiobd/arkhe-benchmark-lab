import json,sqlite3,tempfile,unittest
from contextlib import closing
from pathlib import Path
from sealed_journal import SealedJournal,DurableWatermark,JournalError,canonical,sha,at,SOURCES
from test_watermark import inputs,submit_all,GAUGE

class JournalV2Tests(unittest.TestCase):
    def setUp(self):self.tmp=tempfile.TemporaryDirectory();self.path=Path(self.tmp.name)/'journal.sqlite'
    def tearDown(self):self.tmp.cleanup()
    def boot(self,j):j.bootstrap(inputs(0,0))
    def test_deadline_and_receipt_provenance(self):
        with SealedJournal(self.path) as j:
            self.boot(j);j.submit('gauge',10,10,canonical(GAUGE))
            for i,(s,(ep,raw)) in enumerate(inputs(100,10).items()):j.submit(s,10,10+(1,3,5)[i],raw,epoch=ep)
            # Boundary is admissible before advance at the same tick.
            f=j.advance(15)['frames'][0];self.assertEqual(f['verdict'],'CRITICAL')
            self.assertEqual(f['source_evidence']['gauge']['receipt'],10)
            self.assertEqual(sorted(x['receipt'] for x in f['source_evidence'].values()),[10,11,13,15])
            self.assertEqual(f['projected_receipt_at'],at(15).isoformat());self.assertEqual(f['event_time'],at(10).isoformat())
            self.assertEqual(f['evaluation_at'],at(15).isoformat());self.assertEqual(f['assessment_sha256'],sha(canonical(f['assessment'])))
            self.assertEqual(f['virtual_commit_tick'],15);self.assertIsNone(f['external_published_at'])
            self.assertEqual(f['assessment']['historical_context']['late_buckets'],0)
    def test_early_tick_and_after_seal(self):
        with SealedJournal(self.path) as j:
            self.boot(j);submit_all(j,100,10);self.assertEqual(j.advance(14)['frames'],[])
            f=j.advance(15)['frames'][0]
            self.assertEqual(j.submit('gauge',10,15,canonical(GAUGE))['status'],'DUPLICATE_FINALIZED')
            self.assertEqual(j.submit('gauge',10,15,canonical(dict(GAUGE,queue_lag=8)))['status'],'LATE')
            self.assertEqual(j.advance(16)['frames'],[]);self.assertEqual(j.frames(),[f])
            f['verdict']='altered';self.assertNotEqual(j.frames()[0]['verdict'],'altered')
    def test_previous_critical_does_not_masquerade_as_current(self):
        with SealedJournal(self.path) as j:
            self.boot(j);submit_all(j,100,10);self.assertEqual(j.advance(15)['frames'][0]['verdict'],'CRITICAL')
            f=j.advance(25)['frames'][0];self.assertEqual(f['verdict'],'UNKNOWN');self.assertEqual(f['last_confirmed_critical'],10)
            self.assertEqual(f['visibility'],'DEGRADED')
    def test_missing_gauge_unknown_no_invented_observation(self):
        with SealedJournal(self.path) as j:
            self.boot(j)
            for s,(ep,raw) in inputs(100,10).items():j.submit(s,10,10,raw,epoch=ep)
            f=j.advance(15)['frames'][0];self.assertIsNone(f['observation']);self.assertEqual(f['verdict'],'UNKNOWN')
            self.assertEqual(f['visibility'],'DEGRADED');self.assertEqual(f['decision_status'],'EVALUATED')
    def test_missed_deadline_not_evaluated(self):
        with SealedJournal(self.path) as j:
            self.boot(j);submit_all(j,100,10);f=j.advance(16)['frames'][0]
            self.assertIsNone(f['verdict']);self.assertIsNone(f['assessment']);self.assertIsNone(f['evaluation_at']);self.assertIsNone(f['observation'])
            self.assertEqual(f['decision_status'],'NOT_EVALUATED');self.assertIn('finalization_deadline_missed',f['reasons'])
            submit_all(j,200,20);f2=j.advance(25)['frames'][0];self.assertNotIn('p95_latency_ms',f2['metrics']);self.assertEqual(f2['visibility'],'DEGRADED')
    def test_multi_missed_deadline(self):
        with SealedJournal(self.path) as j:
            self.boot(j);frames=j.advance(35)['frames'];self.assertEqual([f['end'] for f in frames],[10,20,30]);self.assertEqual([f['decision_status'] for f in frames],['NOT_EVALUATED','NOT_EVALUATED','EVALUATED'])
            self.assertEqual(frames[-1]['verdict'],'UNKNOWN');self.assertEqual(j.advance(35)['frames'],[])
    def test_conflict_and_post_deadline(self):
        with SealedJournal(self.path) as j:
            self.boot(j);submit_all(j,100,10);ep,raw=inputs(102,10)['shard-a'];self.assertEqual(j.submit('shard-a',10,11,raw,epoch=ep)['status'],'CONFLICT')
            f=j.advance(15)['frames'][0];self.assertNotIn('p95_latency_ms',f['metrics']);self.assertEqual(f['visibility'],'DEGRADED')
            self.assertNotIn(f['verdict'],('NOMINAL','RECOVERED','RECOVERY_IN_PROGRESS'))
            self.assertEqual(j.submit('shard-a',10,16,raw,epoch=ep)['status'],'LATE');self.assertEqual(j.frames(),[f])
    def test_rollback_restart_and_anchor(self):
        with SealedJournal(self.path) as j:
            self.boot(j);submit_all(j,100,10);pre=j.anchor()
            with self.assertRaisesRegex(JournalError,'injected'):j.advance(15,fail_before_commit=True)
            for fn in (j.frames,j.anchor):
                with self.assertRaisesRegex(JournalError,'reopen'):fn()
        with SealedJournal(self.path,expected_anchor=pre) as j:
            self.assertEqual(j.frames(),[]);f=j.advance(15)['frames'][0];after=j.anchor()
        with SealedJournal(self.path,expected_anchor=after) as j:
            self.assertEqual(j.frames(),[f]);self.assertEqual(j.advance(15)['frames'],[])
            submit_all(j,200,20);self.assertEqual(j.advance(25)['frames'][0]['metrics']['terminal_count'],100)
    def test_stale_writer(self):
        with SealedJournal(self.path) as a,SealedJournal(self.path) as b:
            self.boot(a)
            with self.assertRaisesRegex(JournalError,'stale_owner'):b.advance(1)
            with self.assertRaisesRegex(JournalError,'reopen'):b.frames()
    def test_schema_isolation_both_directions(self):
        other=self.path.with_name('v1.sqlite')
        with DurableWatermark(other) as j:self.boot(j)
        with self.assertRaisesRegex(JournalError,'binding_mismatch'):SealedJournal(other)
        with SealedJournal(self.path) as j:self.boot(j);anchor=j.anchor()
        with self.assertRaisesRegex(JournalError,'binding_mismatch'):DurableWatermark(self.path)
        with self.assertRaisesRegex(JournalError,'binding_mismatch'):SealedJournal(self.path,windows=15)
        with SealedJournal(self.path,expected_anchor=anchor) as j:self.assertEqual(j.frames(),[])
    def test_tamper_and_handle_cleanup(self):
        with SealedJournal(self.path) as j:self.boot(j)
        with closing(sqlite3.connect(self.path)) as db:
            with db:db.execute("UPDATE journal SET record='{}' WHERE seq=1")
        with self.assertRaisesRegex(JournalError,'journal_digest'):SealedJournal(self.path)
        self.path.unlink();self.assertFalse(self.path.exists())
    def test_rehashed_result_still_rejected_on_replay(self):
        with SealedJournal(self.path) as j:self.boot(j);submit_all(j,100,10);j.advance(15)
        with closing(sqlite3.connect(self.path)) as db:
            with db:
                seq,record=db.execute('SELECT seq,record FROM journal ORDER BY seq DESC LIMIT 1').fetchone()
                prev=db.execute('SELECT digest FROM journal WHERE seq=?',(seq-1,)).fetchone()[0]
                r=json.loads(record);self.assertNotEqual(r['result']['frames'][0]['verdict'],'NOMINAL');r['result']['frames'][0]['verdict']='NOMINAL';record=canonical(r).decode()
                db.execute('UPDATE journal SET record=?,digest=? WHERE seq=?',(record,sha(canonical([prev,record])),seq))
        with self.assertRaisesRegex(JournalError,'replay_divergence'):SealedJournal(self.path)
    def test_truncation_with_trusted_anchor(self):
        with SealedJournal(self.path) as j:self.boot(j);submit_all(j,100,10);j.advance(15);anchor=j.anchor()
        with closing(sqlite3.connect(self.path)) as db:
            with db:db.execute('DELETE FROM journal WHERE seq=?',(anchor[0],))
        with self.assertRaisesRegex(JournalError,'anchor_mismatch'):SealedJournal(self.path,expected_anchor=anchor)
        with SealedJournal(self.path) as j:self.assertEqual(j.frames(),[]) # unanchored valid prefix is indistinguishable
    def test_missing_anchor_db_not_silently_created(self):
        with self.assertRaisesRegex(JournalError,'anchor_missing'):SealedJournal(self.path,expected_anchor=(1,'x'))
    def test_closed_snapshot(self):
        with SealedJournal(self.path) as j:self.boot(j)
        with self.assertRaisesRegex(JournalError,'reopen'):j.frames()

if __name__=='__main__':unittest.main(verbosity=2)
