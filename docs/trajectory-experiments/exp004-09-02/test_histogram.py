import json
import unittest
from datetime import datetime, timedelta, timezone
from histogram_contract import HistogramContract, quantile, canonical, SHARDS, MAX_BYTES
from fixtures import wire
from test_contract import GOOD

START = datetime(2026,12,16,tzinfo=timezone.utc)
END = START+timedelta(seconds=10)
CHANNEL = "channel-1"

def gauge(n):
    m=dict(GOOD,terminal_count=n,attempt_count=n,resolved_attempt_count=n,arrival_count=n)
    del m["p95_latency_ms"]
    if n==0:
        for k in ("timeout_rate","retry_rate","technical_decline_rate","internal_work_per_arrival"): m.pop(k,None)
    return m

def pair(a,b,bounds=(0,100,101,200),units=("ms","ms")):
    return [(s,wire(samples,bounds,CHANNEL,START,END,u)) for s,samples,u in zip(SHARDS,(a,b),units)]

def modify(shards, fn):
    s, raw=shards[0]
    obj=json.loads(raw)
    fn(obj)
    return [(s,canonical(obj)),shards[1]]

class HistogramTests(unittest.TestCase):
    def setUp(self): self.c=HistogramContract()
    def admit(self,shards,m=None):
        return self.c.admit(gauge(100) if m is None else m,channel=CHANNEL,start=START,end=END,receipt=END,shards=shards)
    def rejected(self,shards,m=None,reason=None):
        a,e=self.admit(shards,m)
        self.assertEqual(a["quality"],"REJECTED");self.assertIsNone(e)
        if reason: self.assertIn(reason,a["reasons"])

    def test_exact_and_two_unit_conversion(self):
        for units in (("ms","s"),("us","ms"),("s","us")):
            with self.subTest(units=units):
                a,e=self.admit(pair([101]*50,[101]*50,units=units))
                self.assertEqual(a["p95"]["exact_ms"],101)
                self.assertEqual(a["p99"]["exact_ms"],101)
                self.assertEqual(e.metrics["p95_latency_ms"],101)
                self.assertEqual(a["quality"],"COMPLETE")
                self.assertNotIn("p99_latency_ms",e.metrics)

    def test_no_interpolation(self):
        a,e=self.admit(pair([120]*50,[190]*50))
        self.assertEqual(a["p95"],dict(rank=95,lower_ms=102,upper_ms=200,exact_ms=None))
        self.assertEqual(a["quality"],"PARTIAL")
        self.assertNotIn("p95_latency_ms",e.metrics)

    def test_empty_and_overflow(self):
        a,e=self.admit(pair([],[]),gauge(0))
        self.assertIsNone(a["p95"]);self.assertIsNone(a["p99"])
        self.assertNotIn("p95_latency_ms",e.metrics)
        a,e=self.admit(pair([201]*50,[1000]*50))
        self.assertEqual(a["p95"]["lower_ms"],201);self.assertIsNone(a["p95"]["upper_ms"])
        self.assertNotIn("p95_latency_ms",e.metrics)

    def test_nearest_rank_boundaries(self):
        self.assertEqual(quantile((0,100,101),(1,93,5,1),95)["exact_ms"],101)
        self.assertEqual(quantile((0,100,101),(1,93,5,1),99)["exact_ms"],101)
        self.assertEqual(quantile((0,100,101),(1,93,5,1),100)["lower_ms"],102)
        self.assertEqual(quantile((0,),(1,0),95)["exact_ms"],0)

    def test_merge_not_average(self):
        a,e=self.admit(pair([101]*95,[200]*5),gauge(100))
        self.assertEqual(a["p95"]["exact_ms"],101)
        self.assertEqual(a["p99"]["upper_ms"],200)
        self.assertIsNone(a["p99"]["exact_ms"])

    def test_shard_identity_and_coverage(self):
        p=pair([101]*50,[101]*50)
        self.rejected(p[:1],reason="shard_coverage")
        self.rejected([p[0],p[0]],reason="shard_coverage")
        self.rejected([("other",p[0][1]),p[1]],reason="unbound_shard")
        self.rejected([p[0],pair([101]*50,[101]*50,(0,100,102,200))[1]],reason="incompatible_bounds")
        self.rejected(p,gauge(99),reason="terminal_histogram_mismatch")
        self.rejected(p,dict(gauge(100),p95_latency_ms=101),reason="dual_latency_authority")

    def test_invalid_fields(self):
        p=pair([101]*50,[101]*50)
        for field,value in (("aggregationTemporality",2),("aggregationTemporality",True),("unit","ns"),("channel","channel-2"),("metric","unknown")):
            with self.subTest(field=field,value=value):
                self.rejected(modify(p,lambda o:o.update({field:value})))
        for field,value in (("count","49"),("count",50),("count",True),("bucketCounts",["0","0","50","0"]),
             ("bucketCounts",["0","0","50","0","-1"]),("explicitBounds",[0,100,100,200]),
             ("explicitBounds",[0,100,101.5,200]),("explicitBounds",[0,100,101,-200]),
             ("startTimeUnixNano","0"),("timeUnixNano","0"),("sum",0),("sum",999999)):
            with self.subTest(field=field,value=value):
                self.rejected(modify(p,lambda o:o["dataPoint"].update({field:value})))

    def test_json_bounds(self):
        p=pair([101]*50,[101]*50)
        for raw in (b"",b"x"*(MAX_BYTES+1),b'{"a":1,"a":2}',b'{"x":NaN}',b'\xff',b'[]'):
            self.rejected([("shard-a",raw),p[1]])

    def test_deterministic_merging(self):
        p=pair([101]*50,[101]*50)
        a,e=self.admit(p);b,f=self.admit(list(reversed(p)))
        self.assertEqual(a,b);self.assertEqual(e.event_id,f.event_id)

if __name__=="__main__": unittest.main(verbosity=2)
