import unittest
from scripts.verify_trajectory_evidence import check_bytes,hashes,verify
class EvidenceLockTests(unittest.TestCase):
    def test_frozen_historical_evidence(self):
        result=verify()
        self.assertEqual(result['locked_files'],14)
        self.assertEqual(result['experiments']['exp004-07/evidence/initial']['passed'],48)
    def test_mutation_rejected(self):
        original=b'synthetic evidence'
        a,b=hashes(original);entry={'path':'fixture','sha256':a,'git_blob':b}
        check_bytes(original,entry)
        with self.assertRaisesRegex(ValueError,'frozen hash mismatch'):
            check_bytes(original+b'!',entry)
