"""Independent reproduction of the EXP-004.09.04.A candidate."""
import gzip,hashlib,json,os,subprocess,sys,tempfile,unittest
from pathlib import Path

ROOT=Path(__file__).resolve().parents[2]
LAB=ROOT/'docs/trajectory-experiments/exp004-09-04a'

class SealedTemporalAudit(unittest.TestCase):
    def test_frozen_protocol(self):
        for line in (LAB/'freeze.sha256').read_text().splitlines():
            digest,name=line.split();self.assertEqual(hashlib.sha256((LAB/name).read_bytes()).hexdigest(),digest,name)
    def test_candidate_replay(self):
        evidence=LAB/'evidence'
        for line in (evidence/'artifacts.sha256').read_text().splitlines():
            digest,name=line.split();self.assertEqual(hashlib.sha256((evidence/name).read_bytes()).hexdigest(),digest,name)
        env=dict(os.environ,PYTHONPATH=str(ROOT))
        subprocess.run([sys.executable,str(LAB/'test_sealed.py')],cwd=ROOT,env=env,check=True)
        with tempfile.TemporaryDirectory() as tmp:
            subprocess.run([sys.executable,str(LAB/'run_sealed.py'),'--output',tmp],cwd=ROOT,env=env,check=True)
            self.assertTrue(json.loads((Path(tmp)/'summary.json').read_text())['passed'])
            self.assertEqual((Path(tmp)/'summary.json').read_bytes(),(evidence/'summary.json').read_bytes())
            for name in ('records.jsonl','host-records.jsonl'):
                self.assertEqual((Path(tmp)/name).read_bytes(),gzip.decompress((evidence/(name+'.gz')).read_bytes()),name)
