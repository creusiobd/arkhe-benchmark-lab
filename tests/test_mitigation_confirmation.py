import unittest

from arkhe_detector import ArkheTrajectoryEngine, MitigationConfirmation


MS = 1_000_000


class TestMitigationConfirmation(unittest.TestCase):
    def setUp(self):
        self.gate = MitigationConfirmation()

    def observe(self, triggered, ms):
        return self.gate.observe(triggered, ms * MS)

    def test_transient_detector_trigger_remains_advisory(self):
        engine = ArkheTrajectoryEngine()
        # An ordinary occupancy burst can satisfy the raw slope rule.
        for ms, rho in [(0, .13), (50, .17), (100, .23), (150, .37), (200, .40), (250, .13)]:
            engine.add_snapshot({"timestamp": ms / 1000,
                                 "resources": {"antifraud_pool_utilization_ratio": rho}})
            advisory = engine.evaluate()
            if ms in (150, 200):
                self.assertTrue(advisory.triggered)
            self.assertFalse(self.observe(advisory.triggered, ms))
        self.assertEqual(self.gate.duration_ms, 0)

    def test_sustained_drift_confirms_without_scenario_label(self):
        engine = ArkheTrajectoryEngine()
        for ms, rho in [(0,.13),(50,.20),(100,.30),(150,.40),
                        (200,.50),(250,.60),(300,.70),(350,.80)]:
            engine.add_snapshot({"timestamp": ms / 1000,
                                 "resources": {"antifraud_pool_utilization_ratio": rho}})
            allowed = self.observe(engine.evaluate().triggered, ms)
            self.assertEqual(allowed, ms == 350)
        self.assertTrue(self.gate.evidence()["confirmed"])
        self.assertEqual(self.gate.evidence()["observed_persistence_ms"], 200)

    def test_duplicate_reads_do_not_advance_time(self):
        for _ in range(100):
            self.assertFalse(self.observe(True, 100))
        self.assertEqual(self.gate.duration_ms, 0)

    def test_irregular_cadence_uses_real_elapsed_time(self):
        for ms in (0, 120, 199):
            self.assertFalse(self.observe(True, ms))
        self.assertTrue(self.observe(True, 200))

    def test_negative_observation_breaks_persistence(self):
        for ms in (0, 50, 100, 150):
            self.assertFalse(self.observe(True, ms))
        self.assertFalse(self.observe(False, 175))
        self.assertFalse(self.observe(True, 200))
        self.assertFalse(self.observe(True, 300))
        self.assertTrue(self.observe(True, 400))

    def test_observability_gap_breaks_persistence(self):
        self.assertFalse(self.observe(True, 0))
        self.assertFalse(self.observe(True, 50))
        self.assertFalse(self.observe(True, 201))
        self.assertEqual(self.gate.duration_ms, 0)
        self.assertFalse(self.observe(True, 301))
        self.assertTrue(self.observe(True, 401))

    def test_clock_regression_breaks_persistence(self):
        self.assertFalse(self.observe(True, 100))
        self.assertFalse(self.observe(True, 200))
        self.assertFalse(self.observe(True, 150))
        self.assertEqual(self.gate.duration_ms, 0)

    def test_reset_clears_previous_authority(self):
        for ms in (0, 100, 200):
            self.observe(True, ms)
        self.assertTrue(self.gate.confirmed)
        self.gate.reset()
        self.assertFalse(self.gate.confirmed)
        self.assertFalse(self.observe(True, 201))


if __name__ == "__main__":
    unittest.main()
