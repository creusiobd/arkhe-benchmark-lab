import copy
import unittest
from fixed_cohort import (generate, validate_document, exposure, NOMINAL_NS, DRIFT_NS, MAX_SLIP_NS)


class ReplayContract(unittest.TestCase):
    def setUp(self):
        self.manifest = generate(40101)
        self.start = 10_000_000_000
        self.request = self.start + NOMINAL_NS + 2_000_000
        self.drift = self.request + 1_000_000
        self.end = self.drift + DRIFT_NS
        self.records = []
        for o in self.manifest.offers:
            tx = f"gate_{self.manifest.seed}_{o.index}"
            sent = self.start + o.offset_ns if o.phase == "nominal" else self.drift + o.offset_ns - NOMINAL_NS
            self.records.append({"transaction_id":tx,"attempt_id":tx+"_1","payload":o.payload(),"sent_ns":sent})

    def check(self, records=None, drift=None):
        return exposure(self.manifest, self.records if records is None else records,
                        self.start, self.drift if drift is None else drift, self.request, self.end)

    def test_seed_reproducible(self):
        self.assertEqual(self.manifest.document(),generate(40101).document())
        self.assertNotEqual(self.manifest.document(),generate(40102).document())
        self.assertEqual(validate_document(self.manifest.document()),self.manifest)

    def test_horizon_and_strict_order(self):
        offsets = [o.offset_ns for o in self.manifest.offers]
        self.assertEqual(offsets, sorted(set(offsets)))
        self.assertLess(offsets[-1], NOMINAL_NS + DRIFT_NS)

    def test_exact_dispatches_match_manifest(self):
        result = self.check()
        self.assertEqual(result["failures"], [])
        self.assertEqual(result["observed_sha256"], self.manifest.document()["sha256"])

    def test_retry_is_not_new_primary(self):
        retry = copy.deepcopy(self.records[0])
        retry["attempt_id"] = retry["transaction_id"]+"_2"
        result = self.check(self.records+[retry])
        self.assertEqual(result["failures"], [])
        self.assertEqual(result["observed"], len(self.records))

    def test_retry_gap_rejected(self):
        retry = copy.deepcopy(self.records[0])
        retry["attempt_id"] = retry["transaction_id"]+"_3"
        self.assertIn("attempt_sequence_gap", self.check(self.records+[retry])["failures"])

    def test_missing_offer_rejected(self):
        self.assertIn("primary_identity_mismatch", self.check(self.records[1:])["failures"])

    def test_duplicate_rejected(self):
        self.assertIn("duplicate_attempt", self.check(self.records+[self.records[0]])["failures"])

    def test_payload_mismatch_rejected(self):
        records = copy.deepcopy(self.records)
        records[0]["payload"]["amount_cents"] = 1
        self.assertIn("primary_payload_mismatch", self.check(records)["failures"])

    def test_late_dispatch_rejected(self):
        records = copy.deepcopy(self.records)
        records[0]["sent_ns"] += MAX_SLIP_NS+1
        self.assertIn("primary_dispatch_slip", self.check(records)["failures"])

    def test_boundary_delay_rejected(self):
        self.assertIn("drift_boundary_slip",self.check(drift=self.drift+100_000_000)["failures"])

    def test_wrong_phase_rejected(self):
        records = copy.deepcopy(self.records)
        records[0]["sent_ns"] = self.drift
        self.assertIn("primary_outside_phase",self.check(records)["failures"])

    def test_tampered_manifest_rejected(self):
        doc = self.manifest.document()
        doc["body"]["offers"][0]["amount_cents"] = 1
        with self.assertRaises(ValueError):
            validate_document(doc)


if __name__ == "__main__":
    unittest.main()
