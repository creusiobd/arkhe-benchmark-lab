import json,os,sqlite3,subprocess,sys,tempfile,unittest
from contextlib import closing,ExitStack
from pathlib import Path
from durable_admission import DurableAdmission,SealedJournal,JournalError,canonical,sha
from test_watermark import inputs,GAUGE
from run_ingress import initial,packets_for
from run_watermark import points
from simulator import Simulator

ROOT=Path(__file__).resolve().parent

def call(j,method,*args,**kw):return getattr(j,method)(*args,request_id=j.seq+1,**kw)

def open_window(j,end):call(j,'begin',end);call(j,'open_tick',end)

def finish(j,end,budget=2):
    r=call(j,'finish_tick',budget)
    for t in range(end+1,end+6):call(j,'open_tick',t);r=call(j,'finish_tick',budget)
    return r

class DurableAdmissionTests(unittest.TestCase):
    def setUp(self):self.tmp=tempfile.TemporaryDirectory();self.path=Path(self.tmp.name)/'j.sqlite'
    def tearDown(self):self.tmp.cleanup()
    def boot(self,j):call(j,'bootstrap',inputs(0,0));open_window(j,10)
    def test_pending_reject_and_receipt_recovered(self):
        with DurableAdmission(self.path,max_packets=2) as j:
            self.boot(j);a=call(j,'offer','gauge',10,canonical(GAUGE));call(j,'offer','gauge',10,canonical(GAUGE));r=call(j,'offer','gauge',10,canonical(GAUGE));snap=j.pending();anchor=j.anchor()
            self.assertEqual(r['result'],'BACKPRESSURE_ITEMS')
        with DurableAdmission(self.path,max_packets=2,expected_anchor=anchor) as j:
            self.assertEqual(j.pending(),snap);self.assertEqual(j.offer('gauge',10,canonical(GAUGE),request_id=a['request_id']),a)
            self.assertEqual(j.offer('gauge',10,canonical(GAUGE),request_id=r['request_id']),r);self.assertEqual(j.anchor(),anchor)
            f=finish(j,10,0);self.assertEqual(f['result']['counts']['expired'],2);self.assertEqual(f['result']['counts']['rejected'],1)
            self.assertEqual(f['commit_anchor'],list(j.anchor()));self.assertEqual(j.envelopes(),[f])
    def test_conflicting_request_id(self):
        with DurableAdmission(self.path) as j:
            self.boot(j);r=call(j,'offer','gauge',10,canonical(GAUGE));a=j.anchor()
            with self.assertRaisesRegex(JournalError,'request_conflict'):j.offer('gauge',10,b'{}',request_id=r['request_id'])
            with self.assertRaisesRegex(JournalError,'request_sequence'):j.finish_tick(request_id=j.seq+2)
            self.assertEqual(j.anchor(),a);self.assertEqual(j.pending()['packets'],1)
    def test_offer_rollback(self):
        with DurableAdmission(self.path) as j:
            self.boot(j);before=j.pending();a=j.anchor()
            with self.assertRaisesRegex(JournalError,'injected'):call(j,'offer','gauge',10,canonical(GAUGE),fail_before_commit=True)
            with self.assertRaisesRegex(JournalError,'reopen'):j.pending()
        with DurableAdmission(self.path,expected_anchor=a) as j:self.assertEqual(j.pending(),before);self.assertEqual(call(j,'offer','gauge',10,canonical(GAUGE))['result'],'ACCEPTED')
    def test_forward_rollback(self):
        with DurableAdmission(self.path) as j:
            self.boot(j);call(j,'offer','gauge',10,canonical(GAUGE));before=j.pending();a=j.anchor()
            with self.assertRaisesRegex(JournalError,'injected'):call(j,'finish_tick',2,fail_before_commit=True)
            with self.assertRaisesRegex(JournalError,'reopen'):j.frames()
        with DurableAdmission(self.path,expected_anchor=a) as j:self.assertEqual(j.pending(),before);call(j,'finish_tick',2);self.assertEqual(j.pending()['packets'],0);self.assertEqual(j.pending()['counts']['forwarded'],1)
    def test_seal_rollback_atomic(self):
        with DurableAdmission(self.path) as j:
            self.boot(j);call(j,'offer','gauge',10,canonical(GAUGE));call(j,'finish_tick',0)
            for t in range(11,15):call(j,'open_tick',t);call(j,'finish_tick',0)
            call(j,'open_tick',15);a=j.anchor();before=j.pending()
            with self.assertRaisesRegex(JournalError,'injected'):call(j,'finish_tick',0,fail_before_commit=True)
            with self.assertRaisesRegex(JournalError,'reopen'):j.envelopes()
        with DurableAdmission(self.path,expected_anchor=a) as j:
            self.assertEqual(j.pending(),before);self.assertEqual(j.frames(),[]);self.assertEqual(j.envelopes(),[])
            r=call(j,'finish_tick',0);self.assertEqual(len(j.frames()),1);self.assertEqual(j.envelopes(),[r]);self.assertEqual(r['result']['counts']['expired'],1)
    def test_history_guard_after_reopen(self):
        with DurableAdmission(self.path) as j:
            state=initial();call(j,'bootstrap',points(state,0));sim=Simulator('nominal',108);ws=sim.run()['windows'];open_window(j,10)
            packets,_=packets_for(sim,state,ws[0]);
            for s,ep,raw in packets:call(j,'offer',s,10,raw,epoch=ep)
            s,ep,raw=packets[0];self.assertEqual(call(j,'offer',s,10,raw,epoch=ep)['result'],'BACKPRESSURE_ITEMS')
            first=finish(j,10);self.assertEqual(first['result']['source_verdict'],'NOMINAL');self.assertEqual(first['result']['delivery_verdict'],'UNKNOWN');a=j.anchor()
        with DurableAdmission(self.path,expected_anchor=a) as j:
            self.assertEqual(j.pending()['last_loss_end'],10);open_window(j,20);packets,_=packets_for(sim,state,ws[1]);
            for s,ep,raw in packets:call(j,'offer',s,20,raw,epoch=ep)
            r=finish(j,20)['result'];self.assertEqual(r['candidate_delivery_verdict'],'NOMINAL');self.assertEqual(r['delivery_verdict'],'UNKNOWN');self.assertIn('historical_visibility_guard',r['reasons']);self.assertEqual(j.envelopes()[0],first)
    def test_history_guard_expires_at_horizon(self):
        with DurableAdmission(self.path,windows=31) as j:
            call(j,'bootstrap',inputs(0,0))
            for i in range(1,32):
                end=i*10;open_window(j,end)
                for source,(ep,raw) in inputs(100*i,end).items():call(j,'offer',source,end,raw,epoch=ep)
                call(j,'offer','gauge',end,canonical(GAUGE))
                if i==1:call(j,'offer','gauge',end,canonical(GAUGE))
                r=finish(j,end)['result']
                self.assertEqual(r['visibility'],'DEGRADED' if i<31 else 'CONTINUOUS')
                self.assertEqual(r['delivery_verdict'],'CRITICAL')
    def test_critical_guard_positive(self):
        with DurableAdmission(self.path) as j:
            self.boot(j)
            for s,(ep,raw) in inputs(100,10).items():call(j,'offer',s,10,raw,epoch=ep)
            call(j,'offer','gauge',10,canonical(GAUGE));call(j,'offer','gauge',10,canonical(GAUGE));r=finish(j,10)['result'];self.assertEqual(r['delivery_verdict'],'CRITICAL')
    def test_schema_and_bypass(self):
        with DurableAdmission(self.path) as j:
            self.boot(j)
            for fn in (j.submit,j.advance):
                with self.assertRaisesRegex(JournalError,'forbidden'):fn()
        with self.assertRaisesRegex(JournalError,'binding_mismatch'):SealedJournal(self.path)
        path=self.path.with_name('v2.sqlite')
        with SealedJournal(path) as j:j.bootstrap(inputs(0,0))
        with self.assertRaisesRegex(JournalError,'binding_mismatch'):DurableAdmission(path)
    def test_invalid_input_not_retained(self):
        with DurableAdmission(self.path) as j:
            self.boot(j);r=call(j,'offer','unbounded-producer',10,b'secret'*100000);self.assertEqual(r['result'],'INVALID')
            rec=j.db.execute('SELECT record FROM journal WHERE seq=?',(r['request_id'],)).fetchone()[0];self.assertNotIn('unbounded-producer',rec);self.assertEqual(json.loads(rec)['command']['raw'],'')
    def test_wrong_window_redacted_and_protocol_error_nonpoisoning(self):
        with DurableAdmission(self.path) as j:
            self.boot(j);r=call(j,'offer','gauge',20,b'private-payload');a=j.anchor()
            self.assertEqual(r['result'],'INVALID')
            record=json.loads(j.db.execute('SELECT record FROM journal WHERE seq=?',(r['request_id'],)).fetchone()[0])
            self.assertEqual(record['command']['raw'],'');self.assertIsNone(record['command']['end'])
            self.assertEqual(j.offer('gauge',20,b'private-payload',request_id=r['request_id']),r)
            with self.assertRaisesRegex(JournalError,'request_conflict'):j.offer('gauge',20,b'other',request_id=r['request_id'])
            call(j,'finish_tick');a=j.anchor()
            with self.assertRaisesRegex(JournalError,'offer_outside_tick'):call(j,'offer','gauge',10,b'{}')
            self.assertEqual(j.anchor(),a);call(j,'open_tick',11)
            self.assertEqual(call(j,'offer','gauge',10,canonical(GAUGE))['result'],'ACCEPTED')
    def test_capacity_reserves_all_control_commands(self):
        from durable_admission import MAX_COMMANDS,CONTROL_PER_WINDOW
        with ExitStack() as stack:
            j=stack.enter_context(DurableAdmission(self.path,windows=64))
            call(j,'bootstrap',inputs(0,0))
            for i in range(1,65):
                end=i*10;open_window(j,end)
                for n in range(j.offer_limit-1):call(j,'offer','gauge',end,b'{}')
                cap=call(j,'offer','gauge',end,b'overflow')
                self.assertEqual(cap['result'],'BACKPRESSURE_COMMANDS')
                self.assertEqual(j.offer('gauge',end,b'overflow',request_id=cap['request_id']),cap)
                anchor=j.anchor()
                with self.assertRaisesRegex(JournalError,'offer_capacity_exhausted'):call(j,'offer','gauge',end,b'{}')
                self.assertEqual(j.anchor(),anchor)
                if i==1:
                    j.close()
                    with DurableAdmission(self.path,windows=64,expected_anchor=cap['commit_anchor']) as restored:
                        self.assertEqual(restored.anchor(),anchor)
                        self.assertEqual(restored.offer('gauge',end,b'overflow',request_id=cap['request_id']),cap)
                        with self.assertRaisesRegex(JournalError,'offer_capacity_exhausted'):call(restored,'offer','gauge',end,b'{}')
                    j=stack.enter_context(DurableAdmission(self.path,windows=64,expected_anchor=anchor))
                r=finish(j,end)
                self.assertEqual(r['result']['counts']['reject_BACKPRESSURE_COMMANDS'],1)
                self.assertEqual(r['result']['visibility'],'DEGRADED')
                self.assertNotIn(r['result']['delivery_verdict'],{'NOMINAL','RECOVERED','RECOVERY_IN_PROGRESS'})
            self.assertLessEqual(j.seq,MAX_COMMANDS)
            self.assertEqual(j.seq,1+64*(CONTROL_PER_WINDOW+j.offer_limit))
            self.assertEqual(len(j.envelopes()),64);j.close()
    def test_receipt_anchor_and_behavior_binding(self):
        from unittest.mock import patch
        from durable_admission import behavior_manifest
        with DurableAdmission(self.path) as j:
            self.boot(j);r=call(j,'offer','gauge',10,b'{}')
            manifest=json.loads(j.binding)['behavior_sha256']
            self.assertIn('lab/durable_watermark.py',manifest);self.assertIn('lab/durable_admission.py',manifest)
            self.assertIn('sdk/engine.py',manifest);self.assertIn('sdk/temporal.py',manifest)
        with DurableAdmission(self.path,expected_anchor=r['commit_anchor']) as j:self.assertEqual(list(j.anchor()),r['commit_anchor'])
        with self.assertRaisesRegex(JournalError,'invalid_anchor'):DurableAdmission(self.path,expected_anchor=[True,r['commit_anchor'][1]])
        changed=behavior_manifest();changed['lab/durable_watermark.py']='0'*64
        with patch('durable_admission.behavior_manifest',return_value=changed):
            with self.assertRaisesRegex(JournalError,'binding_mismatch'):DurableAdmission(self.path)
    def test_tamper_and_rehashed_result(self):
        with DurableAdmission(self.path) as j:self.boot(j);call(j,'offer','gauge',10,canonical(GAUGE))
        with closing(sqlite3.connect(self.path)) as db:
            with db:
                seq,record=db.execute('SELECT seq,record FROM journal ORDER BY seq DESC LIMIT 1').fetchone();prev=db.execute('SELECT digest FROM journal WHERE seq=?',(seq-1,)).fetchone()[0]
                r=json.loads(record);r['result']='BACKPRESSURE_ITEMS';record=canonical(r).decode();db.execute('UPDATE journal SET record=?,digest=? WHERE seq=?',(record,sha(canonical([prev,record])),seq))
        with self.assertRaisesRegex(JournalError,'replay_divergence'):DurableAdmission(self.path)
        self.path.unlink()
    def test_stale_writer(self):
        with DurableAdmission(self.path) as a,DurableAdmission(self.path) as b:
            call(a,'bootstrap',inputs(0,0))
            with self.assertRaisesRegex(JournalError,'stale_owner'):call(b,'bootstrap',inputs(0,0))
    def test_truncation_anchor(self):
        with DurableAdmission(self.path) as j:self.boot(j);call(j,'offer','gauge',10,canonical(GAUGE));a=j.anchor()
        with closing(sqlite3.connect(self.path)) as db:
            with db:db.execute('DELETE FROM journal WHERE seq=?',(a[0],))
        with self.assertRaisesRegex(JournalError,'anchor_mismatch'):DurableAdmission(self.path,expected_anchor=a)
    def test_process_exit_before_and_after_commit(self):
        with DurableAdmission(self.path) as j:self.boot(j);a=j.anchor();before=j.pending()
        code="""import os,sys\nfrom durable_admission import DurableAdmission\nfrom test_watermark import GAUGE\nfrom durable_watermark import canonical\nclass Crash(DurableAdmission):\n def _apply(self,cmd):\n  r=super()._apply(cmd)\n  if getattr(self,'crash',False):os._exit(73)\n  return r\nj=Crash(sys.argv[1]);j.crash=sys.argv[2]=='before';j.offer('gauge',10,canonical(GAUGE),request_id=j.seq+1);os._exit(74)\n"""
        env=dict(os.environ,PYTHONPATH=str(ROOT)+os.pathsep+os.environ.get('PYTHONPATH',''))
        for phase,expected in [('before',73),('after',74)]:
            r=subprocess.run([sys.executable,'-c',code,str(self.path),phase],env=env);self.assertEqual(r.returncode,expected)
            if phase=='before':
                with DurableAdmission(self.path,expected_anchor=a) as j:self.assertEqual(j.pending(),before)
            else:
                with DurableAdmission(self.path) as j:
                    self.assertEqual(j.pending()['packets'],1);current=j.anchor();r=j.offer('gauge',10,canonical(GAUGE),request_id=a[0]+1);self.assertEqual(r['result'],'ACCEPTED');self.assertEqual(j.anchor(),current);self.assertEqual(j.pending()['counts']['offered'],1)

if __name__=='__main__':unittest.main(verbosity=2)
