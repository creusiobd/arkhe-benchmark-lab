"""Integration regressions run in the lab's dependency-complete CI."""
import asyncio
import unittest
from unittest.mock import patch
import httpx
from fastapi import HTTPException
import app as lab


class TestExperimentAppIsolation(unittest.IsolatedAsyncioTestCase):
    async def test_reset_and_recover_refuse_open_admission(self):
        await lab.reset_simulation(seed=40101)
        entered, finish = asyncio.Event(), asyncio.Event()
        async def held(*args):
            lab.sim_env.attempts_total += 1
            entered.set()
            await finish.wait()
            return {"status": "AUTHORIZED"}
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=lab.app), base_url="http://lab") as client:
            with patch.object(lab, "_process_charge", held):
                task = asyncio.create_task(client.post("/v1/charge", json={}, headers={"x-attempt-id":"test_1"}))
                try:
                    await asyncio.wait_for(entered.wait(), 2)
                    before = (await client.get("/admin/experiment/evidence")).json()
                    for path in ("/admin/chaos/reset", "/admin/chaos/scenario/recover"):
                        self.assertEqual((await client.post(path)).status_code, 409)
                        self.assertEqual((await client.get("/admin/experiment/evidence")).json(), before)
                finally:
                    finish.set()
                    await task
            final = (await client.get("/admin/experiment/evidence")).json()
            self.assertEqual(final["terminal"], 1)
            self.assertEqual(final["active"], 0)
            self.assertEqual((await client.post("/admin/chaos/reset")).status_code, 200)

    async def test_http_500_is_counted_and_classified(self):
        await lab.reset_simulation(seed=40101)
        async def failed(*args):
            lab.sim_env.attempts_total += 1
            raise HTTPException(500, "Internal pipeline collapse")
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=lab.app), base_url="http://lab") as client:
            with patch.object(lab, "_process_charge", failed):
                response = await client.post("/v1/charge", json={}, headers={"x-attempt-id":"failed_1"})
            self.assertEqual(response.status_code, 500)
            evidence = (await client.get("/admin/experiment/evidence")).json()
            self.assertEqual(evidence["outcomes"]["technical_error"], 1)
            self.assertEqual(evidence["errors"][0]["reason"], "internal_500")
            self.assertEqual(evidence["active"], 0)
            await lab.reset_simulation()
