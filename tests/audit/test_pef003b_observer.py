"""Run the lab's private import graph and profile in a fresh process."""
import os
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
LAB = ROOT / "docs/performance/pef003b"


class AdmissionObserverIntegrationAudit(unittest.TestCase):
    def test_focused_observer_contract(self):
        env = dict(os.environ, PYTHONPATH=str(ROOT))
        subprocess.run([sys.executable, str(LAB / "test_admission_observer.py"), "-v"],
                       cwd=ROOT, env=env, check=True, timeout=60)
