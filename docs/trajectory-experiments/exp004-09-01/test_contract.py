import unittest
from datetime import datetime, timedelta, timezone
from adapter import canonical, payload
from contract import CanonicalContract, SOURCE, MAX_BYTES
from arkhe_trajectory import JourneyEngine

T = datetime(2026, 12, 16, 0, 0, 10, tzinfo=timezone.utc)
GOOD = dict(bucket_duration_s=10, bucket_complete=1, p95_latency_ms=160, terminal_count=100,
            timeout_rate=0, resolved_attempt_count=100, timeout_count=0, technical_decline_rate=0,
            technical_failure_count=0, queue_lag=0, worker_occupancy=.1, occupancy_coverage=1,
            retry_rate=0, attempt_count=100, retry_count=0, arrival_count=100, internal_work_per_arrival=1)

class ContractTests(unittest.TestCase):
    def setUp(self):
        self.c = CanonicalContract()

    def admit(self, m=None, *, raw=None, receipt=T, source=SOURCE, channel="channel-1"):
        return self.c.admit(canonical(payload(channel, T, GOOD if m is None else m)) if raw is None else raw,
                            source=source, receipt=receipt)

    def test_complete_and_provenance(self):
        a = self.admit()
        self.assertEqual(a.quality, "COMPLETE")
        self.assertEqual(dict(a.event.metrics), GOOD)
        self.assertFalse(a.provenance["source_authenticated"])
        self.assertEqual(len(a.provenance["policy_sha256"]), 64)

    def test_partial_never_imputes(self):
        for k in ("p95_latency_ms", "timeout_count", "occupancy_coverage", "internal_work_per_arrival"):
            with self.subTest(k=k):
                m = dict(GOOD); del m[k]
                a = self.admit(m)
                self.assertEqual(a.quality, "PARTIAL")
                self.assertNotIn(k, a.event.metrics)
                self.assertIn("missing:" + k, a.reasons)

    def test_quality_not_verdict(self):
        a = self.admit(dict(GOOD, p95_latency_ms=2500))
        self.assertEqual(a.quality, "COMPLETE")
        b = self.admit(dict(GOOD, p95_latency_ms=2500, bucket_complete=0))
        self.assertEqual(b.quality, "PARTIAL")
        self.assertEqual(b.event.metrics["p95_latency_ms"], 2500)

    def test_invalid_semantics(self):
        for m in (dict(GOOD, timeout_rate=.1), dict(GOOD, timeout_count=101),
                  dict(GOOD, queue_lag=.5), dict(GOOD, worker_occupancy=1.01),
                  dict(GOOD, retry_rate=-.1), dict(GOOD, arrival_count=0),
                  dict(GOOD, internal_work_per_arrival=.5)):
            with self.subTest(m=m):
                a = self.admit(m)
                self.assertEqual(a.quality, "REJECTED")
                self.assertIsNone(a.event)

    def test_partial_support_and_coverage(self):
        for m in (dict(GOOD, terminal_count=49), dict(GOOD, occupancy_coverage=.99),
                  dict(GOOD, bucket_complete=0)):
            self.assertEqual(self.admit(m).quality, "PARTIAL")
        m = dict(GOOD, timeout_count=0, resolved_attempt_count=0); del m["timeout_rate"]
        self.assertEqual(self.admit(m).quality, "PARTIAL")

    def test_amplification_not_fraction(self):
        self.assertEqual(self.admit(dict(GOOD, attempt_count=200, internal_work_per_arrival=2)).quality, "COMPLETE")

    def test_time_and_binding(self):
        self.assertEqual(self.admit(receipt=T-timedelta(seconds=1)).reasons, ("future_timestamp",))
        self.assertEqual(self.admit(receipt=T+timedelta(seconds=5)).quality, "PARTIAL")
        self.assertEqual(self.admit(receipt=T+timedelta(seconds=6)).reasons, ("late_beyond_policy",))
        self.assertEqual(self.admit(source="other").reasons, ("unbound_source",))
        self.assertEqual(self.admit(channel="channel-5").quality, "REJECTED")

    def test_json_boundaries(self):
        for raw in (b"", b"x"*(MAX_BYTES+1), b'{"a":1,"a":2}', b'{"a":NaN}', b'\xff', b'[]'):
            self.assertEqual(self.admit(raw=raw).quality, "REJECTED")

    def test_wire_boundaries(self):
        for mutation in ("unit", "flags", "scope", "attributes", "mixed_time"):
            p = payload("channel-1", T, GOOD)
            scope = p["resourceMetrics"][0]["scopeMetrics"][0]
            metric = scope["metrics"][0]; dp = metric["gauge"]["dataPoints"][0]
            if mutation == "unit": metric["unit"] = "wrong"
            if mutation == "flags": dp["flags"] = False
            if mutation == "scope": scope["scope"]["version"] = "2"
            if mutation == "attributes": dp["attributes"] = [{"key":"user_id","value":{"stringValue":"test"}}]
            if mutation == "mixed_time": dp["timeUnixNano"] = str(int(dp["timeUnixNano"]) + 10_000_000_000)
            self.assertEqual(self.admit(raw=canonical(p)).quality, "REJECTED")

    def test_deterministic_identity(self):
        import json
        a = self.admit()
        p = payload("channel-1", T, GOOD)
        p["resourceMetrics"][0]["scopeMetrics"][0]["metrics"].reverse()
        b = self.admit(raw=json.dumps(p, indent=2).encode())
        self.assertEqual(a.event.event_id, b.event.event_id)
        self.assertEqual(a.provenance["semantic_sha256"], b.provenance["semantic_sha256"])
        self.assertNotEqual(a.provenance["raw_sha256"], b.provenance["raw_sha256"])
        self.assertNotEqual(a.event.event_id, self.admit(channel="channel-2").event.event_id)

    def test_partial_core_does_not_claim_nominal(self):
        m = dict(bucket_duration_s=10, bucket_complete=1, p95_latency_ms=160, terminal_count=100)
        a = self.admit(m)
        e = JourneyEngine(self.c.cfg, clock=lambda:T)
        e.ingest(a.event)
        self.assertEqual(e.assess_temporal(self.c.cfg.tenant_id, "channel-1", self.c.policy).operational_verdict.status, "UNKNOWN")

if __name__ == "__main__":
    unittest.main(verbosity=2)
