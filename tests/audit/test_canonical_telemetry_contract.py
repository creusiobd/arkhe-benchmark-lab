"""Run the bounded experiment in CI, without writing to the checkout."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
LAB = ROOT / "docs/trajectory-experiments/exp004-09-01"

class CanonicalTelemetryAudit(unittest.TestCase):
    def test_frozen_contract(self):
        for line in (LAB / "freeze.sha256").read_text().splitlines():
            digest, name = line.split()
            self.assertEqual(hashlib.sha256((LAB / name).read_bytes()).hexdigest(), digest, name)

    def test_contract_and_replay(self):
        evidence = LAB / "evidence"
        for line in (evidence / "artifacts.sha256").read_text().splitlines():
            digest, name = line.split()
            self.assertEqual(hashlib.sha256((evidence / name).read_bytes()).hexdigest(), digest, name)
        env = dict(os.environ, PYTHONPATH=str(ROOT))
        subprocess.run([sys.executable, str(LAB / "test_contract.py")], cwd=ROOT, env=env, check=True)
        with tempfile.TemporaryDirectory() as tmp:
            subprocess.run([sys.executable, str(LAB / "run_contract.py"), "--output", tmp], cwd=ROOT, env=env, check=True)
            self.assertTrue(json.loads((Path(tmp) / "summary.json").read_text())["passed"])
            for name in ("summary.json", "records.jsonl"):
                self.assertEqual((Path(tmp) / name).read_bytes(), (evidence / name).read_bytes(), name)
