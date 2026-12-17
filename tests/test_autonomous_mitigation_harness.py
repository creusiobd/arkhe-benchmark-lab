"""Contract of stochastic E2E gate; no weakening of failure limits."""
import os
import unittest
from unittest.mock import patch, MagicMock
from test_autonomous_mitigation import validate_final, managed_load

def frame(errors, unique, active=True):
    return {"mitigation":{"active":active,"pool_capacity":60},
            "sre_governance":{"technical_errors_count":errors,
               "current_sli_availability_pct":99.42,"traditional_alert_triggered":False},
            "telemetry":{"traffic":{"unique_transactions_total":unique},
                "outcomes":{"technical_timeouts":errors,"pool_exhaustion_errors":0}}}

class MitigationHarnessTests(unittest.TestCase):
    def test_three_errors_still_fail(self):
        with self.assertRaisesRegex(AssertionError,"excederam"):
            validate_final(frame(3,200),frame(0,100))
        validate_final(frame(2,200),frame(0,100))

    def test_insufficient_traffic_not_pass(self):
        with self.assertRaisesRegex(AssertionError,"Carga insuficiente"):
            validate_final(frame(0,149),frame(0,100))

    def test_inconsistent_error_counter_not_pass(self):
        f=frame(1,200);f["telemetry"]["outcomes"]["technical_timeouts"]=2
        with self.assertRaisesRegex(AssertionError,"Contagem"):
            validate_final(f,frame(0,100))

    @patch.dict(os.environ,{"ARKHE_E2E_MANAGED_LOAD":"1"})
    @patch("test_autonomous_mitigation.subprocess.Popen")
    def test_generator_cleaned_on_failure(self,popen):
        process=MagicMock();process.poll.return_value=None;popen.return_value=process
        with self.assertRaisesRegex(RuntimeError,"fixture"):
            with managed_load({"target_tps":120}):
                raise RuntimeError("fixture")
        process.terminate.assert_called_once()
        process.wait.assert_called_once_with(timeout=5)
        self.assertEqual(popen.call_args.kwargs["env"]["TARGET_TPS"],"120")
