import unittest
from datetime import datetime,timedelta,timezone
from cumulative_contract import CumulativeNormalizer,WindowProjection,COUNTER_SOURCE,COUNTER_KEYS,SHARDS,canonical
from fixtures_cumulative import counters,histogram

T=datetime(2026,12,16,tzinfo=timezone.utc)
C="channel-1"
def time(n):return T+timedelta(seconds=10*n)
def vals(n):return {k:n for k in COUNTER_KEYS}

class CumulativeTests(unittest.TestCase):
    def setUp(self):self.c=CumulativeNormalizer()
    def count(self,n,end,epoch=0,channel=C,raw=None):
        return self.c.accept(counters(vals(n),channel,time(epoch),time(end)) if raw is None else raw,source=COUNTER_SOURCE,channel=channel,epoch=time(epoch),end=time(end),receipt=time(end))
    def hist(self,samples,end,epoch=0,unit="ms",bounds=(0,100,101,200),source="shard-a"):
        return self.c.accept(histogram(samples,C,time(epoch),time(end),unit,bounds),source=source,channel=C,epoch=time(epoch),end=time(end),receipt=time(end))

    def test_first_contiguous_and_zero(self):
        self.assertEqual(self.count(100,1).status,"BASELINE")
        self.assertEqual(self.count(105,2).values,(5,)*7)
        self.assertEqual(self.count(105,3).values,(0,)*7)

    def test_gap_rebases_no_average(self):
        self.count(100,1)
        self.assertEqual(self.count(140,3).reason,"observation_gap")
        self.assertEqual(self.count(147,4).values,(7,)*7)

    def test_reset_known_and_unknown(self):
        self.count(100,1)
        a=self.count(3,2,epoch=1)
        self.assertEqual((a.status,a.reason),("BASELINE","epoch_reset"))
        self.assertEqual(self.count(9,3,epoch=1).values,(6,)*7)
        self.assertEqual(self.count(90,4,epoch=4).reason,"epoch_reset")
        self.assertEqual(self.count(91,5,epoch=4).values,(1,)*7)

    def test_regression_conflict_order_and_recovery(self):
        self.count(100,1)
        self.assertEqual(self.count(99,2).reason,"counter_or_bucket_regression")
        self.assertEqual(self.count(102,2).values,(2,)*7)
        self.assertEqual(self.count(102,2).status,"DUPLICATE")
        self.assertEqual(self.count(103,2).reason,"conflicting_point")
        self.assertEqual(self.count(100,1).reason,"out_of_order")
        self.assertEqual(self.count(105,3,epoch=1).reason,"overlapping_epoch")
        self.assertEqual(self.count(108,3).values,(6,)*7)

    def test_isolation_and_restart(self):
        self.count(100,1)
        self.assertEqual(self.count(5,2,channel="channel-2").status,"BASELINE")
        self.assertEqual(self.count(110,2).values,(10,)*7)
        self.c=CumulativeNormalizer()
        self.assertEqual(self.count(999,3).status,"BASELINE")
        self.assertEqual(self.count(1000,4).values,(1,)*7)

    def test_histogram_delta_and_normalization(self):
        self.assertEqual(self.hist([100,101],1,unit="s").status,"BASELINE")
        a=self.hist([100,101,101,180],2,unit="us")
        self.assertEqual(a.values,(0,0,1,1,0));self.assertEqual(a.sum_ms,281)
        self.assertEqual(self.hist([100,101,101,180],3).values,(0,)*5)

    def test_histogram_regression_and_schema(self):
        self.hist([100,101],1)
        self.assertEqual(self.hist([101,101,101],2).reason,"counter_or_bucket_regression")
        self.assertEqual(self.hist([100,101,101],2,bounds=(0,100,102,200)).reason,"schema_changed_within_epoch")
        self.assertEqual(self.hist([100,101,101],2).values,(0,0,1,0,0))

    def test_histogram_impossible_delta_sum(self):
        self.hist([105],1,bounds=(0,100,200))
        self.assertEqual(self.hist([199],2,bounds=(0,100,200)).reason,"histogram_sum_inconsistent")

    def test_wire_and_limits(self):
        import json
        raw=counters(vals(10),C,T,time(1))
        for field,v in (("aggregationTemporality",1),("isMonotonic",False),("channel","channel-2"),("startTimeUnixNano","0")):
            p=json.loads(raw);p[field]=v
            self.assertEqual(self.count(10,1,raw=canonical(p)).status,"REJECTED")
        self.assertEqual(self.count(1000001,1).status,"REJECTED")
        self.assertEqual(self.count(1,1,raw=b'{"a":1,"a":2}').status,"REJECTED")
        self.assertEqual(self.c.accept(raw,source=COUNTER_SOURCE,channel=C,epoch=T,end=time(1),receipt=time(2)).reason,"receipt_time")

    def test_partial_projection_no_invention(self):
        p=WindowProjection()
        gauge=dict(bucket_duration_s=10,bucket_complete=1,queue_lag=1,worker_occupancy=.2,occupancy_coverage=1)
        def ingest(n,end,missing=False):
            points={COUNTER_SOURCE:(T,counters(vals(n),C,T,time(end)))}
            if not missing:
                for s in SHARDS:points[s]=(T,histogram([101]*(n//2),C,T,time(end),bounds=(0,100,101,200)))
            return p.ingest(gauge,channel=C,end=time(end),receipt=time(end),points=points)
        a,e=ingest(100,1)
        self.assertEqual(a["admission"]["quality"],"PARTIAL")
        self.assertNotIn("arrival_count",e.metrics);self.assertNotIn("p95_latency_ms",e.metrics)
        a,e=ingest(110,2)
        self.assertEqual(e.metrics["arrival_count"],10);self.assertEqual(e.metrics["p95_latency_ms"],101)
        a,e=ingest(120,3,True)
        self.assertEqual(e.metrics["arrival_count"],10);self.assertNotIn("p95_latency_ms",e.metrics)
        a,e=ingest(130,4)
        self.assertNotIn("p95_latency_ms",e.metrics)
        a,e=ingest(140,5)
        self.assertEqual(e.metrics["p95_latency_ms"],101)
        with self.assertRaises(ValueError):
            p.ingest(dict(gauge,arrival_count=1),channel=C,end=time(6),receipt=time(6),points={})

if __name__=="__main__":unittest.main(verbosity=2)
