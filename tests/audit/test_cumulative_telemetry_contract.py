"""Replay cumulative admission in isolation, without checkout mutation."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT=Path(__file__).resolve().parents[2]
LAB=ROOT/"docs/trajectory-experiments/exp004-09-03"

class CumulativeTelemetryAudit(unittest.TestCase):
    def test_frozen_protocol(self):
        for line in (LAB/"freeze.sha256").read_text().splitlines():
            digest,name=line.split()
            self.assertEqual(hashlib.sha256((LAB/name).read_bytes()).hexdigest(),digest,name)

    def test_cumulative_replay(self):
        env=dict(os.environ,PYTHONPATH=str(ROOT))
        subprocess.run([sys.executable,str(LAB/"test_cumulative.py")],cwd=ROOT,env=env,check=True)
        with tempfile.TemporaryDirectory() as tmp:
            subprocess.run([sys.executable,str(LAB/"run_cumulative.py"),"--output",tmp],cwd=ROOT,env=env,check=True)
            self.assertTrue(json.loads((Path(tmp)/"summary.json").read_text())["passed"])
