import tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from bounded_ingress import BoundedIngress,SealedJournal,IngressError,canonical,MAX_PENDING_BYTES
from test_watermark import inputs,GAUGE
from run_ingress import initial,packets_for
from simulator import Simulator
from run_watermark import points

class IngressTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.path=Path(self.tmp.name)/'j.sqlite';self.j=SealedJournal(self.path);self.j.bootstrap(inputs(0,0))
    def tearDown(self):self.j.close();self.tmp.cleanup()
    def start(self,**kwargs):
        q=BoundedIngress(self.j,**kwargs);q.begin(10);q.open_tick(10);return q
    def finish(self,q,budget=2):
        out=q.finish_tick(budget)
        for t in range(11,16):q.open_tick(t);out=q.finish_tick(budget)
        return out
    def test_item_cap(self):
        q=self.start(max_packets=2)
        for _ in range(2):self.assertEqual(q.offer('gauge',10,canonical(GAUGE)),'ACCEPTED')
        self.assertEqual(q.offer('gauge',10,canonical(GAUGE)),'BACKPRESSURE_ITEMS')
        r=self.finish(q,0);self.assertEqual(r['counts']['accepted'],2);self.assertEqual(r['counts']['expired'],2);self.assertEqual(r['peak_packets'],2)
        self.assertEqual(r['delivery_verdict'],'UNKNOWN');self.assertEqual(r['counts']['pending_bytes'],0)
    def test_byte_cap(self):
        q=self.start(max_pending_bytes=100)
        self.assertEqual(q.offer('gauge',10,b'x'*60),'ACCEPTED');self.assertEqual(q.offer('gauge',10,b'x'*41),'BACKPRESSURE_BYTES')
        r=self.finish(q,0);self.assertEqual(r['peak_pending_bytes'],60);self.assertEqual(r['counts']['reject_BACKPRESSURE_BYTES'],1)
    def test_invalid_cardinality_and_size(self):
        q=self.start()
        for i in range(50):self.assertEqual(q.offer('rogue-'+str(i),10,b'{}'),'INVALID')
        self.assertEqual(q.offer('gauge',10,b'x'*(MAX_PENDING_BYTES+1)),'INVALID')
        r=self.finish(q);self.assertEqual(r['counts']['reject_INVALID'],51);self.assertEqual(r['peak_packets'],0)
        self.assertEqual(r['current_visibility'],'DEGRADED');self.assertEqual(r['delivery_verdict'],'UNKNOWN')
    def test_actual_receipt_not_arrival(self):
        q=self.start();q.offer('gauge',10,canonical(GAUGE));q.finish_tick(0)
        q.open_tick(11);q.finish_tick(0)
        q.open_tick(12);q.finish_tick(1)
        for t in range(13,16):q.open_tick(t);r=q.finish_tick(2)
        self.assertEqual(r['wait_histogram'][2],1);self.assertEqual(self.j.frames()[0]['source_evidence']['gauge']['receipt'],12)
    def test_no_delivery_after_deadline(self):
        q=self.start();q.offer('gauge',10,canonical(GAUGE));r=self.finish(q,0);f=self.j.frames()[0]
        self.assertEqual(r['counts']['expired'],1);self.assertIsNone(f['source_evidence']['gauge']);self.assertIsNone(f['observation'])
        with self.assertRaises(IngressError):q.offer('gauge',10,canonical(GAUGE))
        q.begin(20);q.open_tick(20);q.finish_tick(2);self.assertEqual(self.j.frames(),[f]);self.assertEqual(len(q.queue),0)
    def test_tick_and_service_bounds(self):
        q=self.start()
        with self.assertRaises(IngressError):q.open_tick(11)
        with self.assertRaises(IngressError):q.finish_tick(3)
        self.finish(q)
        with self.assertRaises(IngressError):q.begin(30)
    def test_gate_suppresses_raw_healthy_without_mutation(self):
        # Real nominal simulation, deliberately dropped redundant offer.
        self.j.close();self.path.unlink();self.j=SealedJournal(self.path);state=initial();self.j.bootstrap(points(state,0))
        sim=Simulator('nominal',108);w=sim.run()['windows'][0];packets,_=packets_for(sim,state,w);q=self.start()
        for s,ep,raw in packets:self.assertEqual(q.offer(s,10,raw,epoch=ep),'ACCEPTED')
        s,ep,raw=packets[0];self.assertEqual(q.offer(s,10,raw,epoch=ep),'BACKPRESSURE_ITEMS')
        r=self.finish(q);self.assertEqual(r['source_verdict'],'NOMINAL');self.assertEqual(r['delivery_verdict'],'UNKNOWN')
        self.assertEqual(self.j.frames()[0]['verdict'],'NOMINAL');self.assertEqual(r['current_visibility'],'DEGRADED')
    def test_positive_critical_not_hidden(self):
        q=self.start()
        for s,(ep,raw) in inputs(100,10).items():q.offer(s,10,raw,epoch=ep)
        q.offer('gauge',10,canonical(GAUGE));q.offer('gauge',10,canonical(GAUGE));r=self.finish(q)
        self.assertEqual(r['source_verdict'],'CRITICAL');self.assertEqual(r['delivery_verdict'],'CRITICAL')
    def test_failure_poisoned_no_envelope(self):
        q=self.start();q.offer('gauge',10,canonical(GAUGE))
        with patch.object(self.j,'submit',side_effect=RuntimeError('downstream failure')):
            with self.assertRaisesRegex(RuntimeError,'downstream'):q.finish_tick()
        with self.assertRaisesRegex(IngressError,'unavailable'):q.open_tick(11)
        self.assertEqual(self.j.frames(),[])
    def test_seal_failure_no_envelope(self):
        q=self.start();q.finish_tick();
        for t in range(11,15):q.open_tick(t);q.finish_tick()
        q.open_tick(15)
        with patch.object(self.j,'advance',side_effect=RuntimeError('seal failure')):
            with self.assertRaisesRegex(RuntimeError,'seal'):q.finish_tick()
        with self.assertRaisesRegex(IngressError,'unavailable'):q.begin(20)
        self.assertEqual(self.j.frames(),[])

if __name__=='__main__':unittest.main(verbosity=2)
