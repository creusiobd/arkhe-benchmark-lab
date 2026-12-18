"""Regression for an in-flight stochastic tail surviving an authorized mitigation."""
import asyncio
import hashlib
import unittest

import httpx
import app as lab
from experiment_integrity import attempt_rng

SEED = 40101
ATTEMPT = "gate_40101_242_1"
TOKEN = "tok_4242"


class TestInflightMitigation(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        await lab.reset_simulation(seed=SEED)
        self.addAsyncCleanup(lab.reset_simulation)
        await lab.trigger_scenario("drift")

    async def charge(self, attempt=ATTEMPT, token=TOKEN):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=lab.app), base_url="http://lab"
        ) as client:
            return await client.post("/v1/charge", json={"card_token": token},
                                     headers={"x-attempt-id": attempt})

    async def wait_for_service(self):
        async with asyncio.timeout(0.5):
            while lab.antifraud_pool.available_slots == lab.antifraud_pool.capacity:
                await asyncio.sleep(0.001)

    async def confirm_using_real_detector(self):
        # Hold 19 additional leases to produce sustained observed occupancy.
        # No direct mutation of controller flags, detector, clock, or seed.
        leases = []
        try:
            for _ in range(19):
                leases.append(await lab.antifraud_pool.acquire())
            for _ in range(12):
                await lab.build_telemetry_payload()
                if lab.sim_env.mitigation_active:
                    return
                await asyncio.sleep(0.05)
            self.fail("mitigation not confirmed")
        finally:
            for lease in leases:
                lab.antifraud_pool.release(lease)

    async def test_exact_failed_attempt_can_handoff_after_confirmation(self):
        self.assertEqual(hashlib.sha256(ATTEMPT.encode()).hexdigest(),
                         "ddb11c719494a1f0fbf7c3961abe14c359bd5e45db4042f10d4ee0122e6d3749")
        self.assertGreater(attempt_rng(SEED, ATTEMPT, "antifraud").expovariate(1 / .255), 1.5)
        await lab.toggle_mitigation()
        task = asyncio.create_task(self.charge())
        try:
            await self.wait_for_service()
            self.assertFalse(lab.sim_env.mitigation_active)
            await self.confirm_using_real_detector()
            response = await task
        finally:
            if not task.done():
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)
        self.assertEqual(response.status_code, 200, response.text)
        final = await lab.experiment_evidence()
        self.assertEqual(final["outcomes"]["approved"], 1)
        self.assertEqual(final["outcomes"]["technical_error"], 0)
        self.assertEqual(final["active"], 0)
        self.assertEqual(final["pool_available"], final["pool_capacity"])
        routing = final["antifraud_routing"]
        self.assertEqual(routing["inflight_handoffs_completed"], 1)
        self.assertEqual(routing["handoff_records_dropped"], 0)
        handoff = routing["handoffs"][0]
        self.assertEqual(handoff["attempt_digest"], hashlib.sha256(ATTEMPT.encode()).hexdigest())
        self.assertGreater(handoff["planned_service_ms"], 1500)
        self.assertTrue(handoff["confirmation"]["confirmed"])
        self.assertGreaterEqual(handoff["confirmation"]["observed_persistence_ms"], 200)
        self.assertLess(handoff["service_elapsed_ms"], 1500)
        self.assertEqual(response.json()["status"], "AUTHORIZED")

    async def test_unmitigated_tail_still_times_out_and_reconciles(self):
        response = await self.charge()
        self.assertEqual(response.status_code, 504, response.text)
        final = await lab.experiment_evidence()
        self.assertEqual(final["outcomes"]["technical_error"], 1)
        self.assertEqual(final["errors"][0]["reason"], "gateway_timeout_504")
        self.assertEqual(final["active"], 0)
        self.assertEqual(final["pool_available"], final["pool_capacity"])

    async def test_ineligible_attempt_still_times_out_after_confirmation(self):
        # 4d hex = 77, not eligible (77 % 10 == 7).
        await lab.toggle_mitigation()
        task = asyncio.create_task(self.charge(token="tok_424d"))
        try:
            await self.wait_for_service()
            await self.confirm_using_real_detector()
            response = await task
        finally:
            if not task.done():
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)
        self.assertEqual(response.status_code, 504, response.text)
        final = await lab.experiment_evidence()
        self.assertEqual(final["outcomes"]["technical_error"], 1)
        self.assertEqual(final["pool_available"], final["pool_capacity"])

    async def test_enabled_but_unconfirmed_is_not_authority(self):
        await lab.toggle_mitigation()
        response = await self.charge()
        self.assertEqual(response.status_code, 504)
        final = await lab.experiment_evidence()
        self.assertEqual(final["outcomes"]["technical_error"], 1)
        self.assertEqual(final["antifraud_routing"]["inflight_handoffs_completed"], 0)
        self.assertEqual(final["pool_available"], final["pool_capacity"])

    async def test_cancellation_releases_lease_without_approval(self):
        await lab.toggle_mitigation()
        task = asyncio.create_task(self.charge())
        try:
            await self.wait_for_service()
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        final = await lab.experiment_evidence()
        self.assertEqual(final["active"], 0)
        self.assertEqual(final["outcomes"]["unknown"], 1)
        self.assertEqual(final["outcomes"]["approved"], 0)
        self.assertEqual(final["pool_available"], final["pool_capacity"])
        self.assertEqual(final["antifraud_routing"]["inflight_handoffs_completed"], 0)

    async def test_direct_fast_path_preserves_business_decline_and_reset(self):
        await lab.toggle_mitigation()
        # Confirm with occupied pool and no running charge, then check that a
        # qualifying high-risk token follows exactly the same business rule.
        await self.confirm_using_real_detector()
        response = await self.charge(token="tok_425b")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["status"], "DECLINED_ANTIFRAUD")
        final = await lab.experiment_evidence()
        self.assertEqual(final["outcomes"]["business_declined"], 1)
        self.assertEqual(final["antifraud_routing"]["synthetic_fast_path_completed"], 1)
        self.assertEqual(final["antifraud_routing"]["inflight_handoffs_completed"], 0)
        await lab.reset_simulation(seed=SEED)
        self.assertFalse(lab.sim_env.mitigation_activation.is_set())
        self.assertEqual((await lab.experiment_evidence())["antifraud_routing"]["synthetic_fast_path_completed"], 0)
