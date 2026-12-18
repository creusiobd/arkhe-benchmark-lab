import unittest
from experiment_integrity import AdaptivePoolSemaphore, ExperimentLedger, attempt_rng
from ci.resilience_load import ManagedLoad
from ci.compare_resilience_reports import compare
from ci.resilience_gate import reconcile
import copy


class PoolTests(unittest.IsolatedAsyncioTestCase):
    async def test_old_lease_does_not_inflate_new_generation(self):
        pool = AdaptivePoolSemaphore(30)
        lease = await pool.acquire()
        pool.reset_capacity(30)
        pool.release(lease)
        self.assertEqual(pool.available_slots, 30)
        self.assertEqual(pool.generation, 1)

    async def test_current_generation_scale_and_release(self):
        pool = AdaptivePoolSemaphore(2)
        lease = await pool.acquire()
        pool.scale_to(4)
        self.assertEqual(pool.available_slots, 3)
        pool.release(lease)
        self.assertEqual(pool.available_slots, 4)


class LedgerTests(unittest.TestCase):
    def test_refuses_reset_with_active_attempt(self):
        ledger = ExperimentLedger()
        ticket = ledger.begin("nominal", "x")
        before = ledger.snapshot()
        with self.assertRaises(RuntimeError):
            ledger.reset(2)
        self.assertEqual(before, ledger.snapshot())
        ledger.end(ticket, "technical_error", "pool_wait_timeout", "drift")
        self.assertEqual(ledger.snapshot()["errors"][0]["admitted_phase"], "nominal")
        self.assertEqual(ledger.snapshot()["errors"][0]["terminal_phase"], "drift")
        with self.assertRaises(RuntimeError):
            ledger.end(ticket, "technical_error", "duplicate", "drift")
        ledger.reset(2)
        self.assertEqual(ledger.snapshot()["admitted"], 0)
        self.assertEqual(ledger.snapshot()["errors"], [])

    def test_seeded_schedule_and_service(self):
        a, b, c = [ManagedLoad("http://localhost", s) for s in (40101,40101,40102)]
        for i in range(100):
            self.assertEqual(a.next_offer(i), b.next_offer(i))
            c.next_offer(i)
        self.assertEqual(a.report()["schedule_sha256"], b.report()["schedule_sha256"])
        self.assertNotEqual(a.report()["schedule_sha256"], c.report()["schedule_sha256"])
        self.assertEqual(attempt_rng(1,"id","af").random(), attempt_rng(1,"id","af").random())
        self.assertNotEqual(attempt_rng(1,"id","af").random(), attempt_rng(1,"id","acq").random())

    def test_reconcile_and_detect_gap(self):
        def snap(n):
            return dict(generation=2, pool_generation=1, seed=1, admitted=n, terminal=n,
                        active=0, attempts_total=n, outcomes={"approved":n,"business_declined":0,"technical_error":0,"unknown":0},
                        pool_waiters=0, pool_available=30, pool_capacity=30, errors=[],
                        error_records_dropped=0, legacy_errors=0)
        e = dict(seed=1, phases={"reset":snap(0),"before_drift":snap(1),"last_frame":snap(2),"drained":snap(3)},
                 load={"drained":True,"counts":{"attempts":3,"offered":3,"finished_transactions":3,"http_200":3}})
        self.assertTrue(reconcile(e,0))
        e["load"]["counts"]["transport_unknown"]=1
        self.assertFalse(reconcile(e,0))

    def test_compare_rejects_non_equivalent_schedule(self):
        r = {"passed":True,"checks":{"evidence_integrity":True},"metrics":{"technical_errors":0},
             "evidence":{"protocol":{"version":1},"seed":1,"target_tps":120,"stochastic":True,
                         "python":"3.12","offers_before_drift":2,"load":{"schedule_sha256":"same",
                         "counts":{"offered":5},"emission_seconds":5}}}
        self.assertEqual(compare(r,r)["comparison"],"COMPARABLE")
        c=copy.deepcopy(r)
        c["evidence"]["load"]["schedule_sha256"]="other"
        self.assertEqual(compare(r,c)["comparison"],"INCONCLUSIVE")
