"""Verify recorded loss and independent paced smoke; never require stable timings."""
import gzip,hashlib,json,os,subprocess,sys,tempfile,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
LAB=ROOT/'docs/trajectory-experiments/exp004-09-06c'

class OperationalEnvelopeAudit(unittest.TestCase):
    def test_checksums(self):
        for base,name in ((LAB,'freeze.sha256'),(LAB/'evidence','artifacts.sha256')):
            for line in (base/name).read_text().splitlines():
                digest,path=line.split()
                self.assertEqual(hashlib.sha256((base/path).read_bytes()).hexdigest(),digest,path)

    def test_archive_replay(self):
        code="""import gzip,json,sys,tempfile
from pathlib import Path
sys.path.insert(0,sys.argv[1])
from run_envelope import replay,summarize
p=Path(sys.argv[1])/'evidence'
s=json.loads((p/'summary.json').read_text())
rows=list(map(json.loads,gzip.decompress((p/'records.jsonl.gz').read_bytes()).splitlines()))
assert s['passed'] and s['records']==len(rows)==16 and s['tick_ns']==625000000
assert s['scenario']=='progressive' and all(r['scenario']==s['scenario'] for r in rows)
assert all(s[k]==v for k,v in summarize(rows,s['tick_ns'],s['duration_ns'],s['peak_handoff']).items())
assert s['physical_deadline_verified'] is False
assert s['phases']['overload']['outer_overflow']>0
with tempfile.TemporaryDirectory() as tmp:replay(rows,s['tick_ns'],Path(tmp)/'replay.sqlite')
"""
        subprocess.run([sys.executable,'-c',code,str(LAB)],cwd=ROOT,env=dict(os.environ,PYTHONPATH=str(ROOT)),check=True)

    def test_fresh_smoke(self):
        with tempfile.TemporaryDirectory() as tmp:
            subprocess.run([sys.executable,str(LAB/'run_envelope.py'),'--output',tmp,'--seconds','9.6','--scenario','nominal'],
                           cwd=ROOT,env=dict(os.environ,PYTHONPATH=str(ROOT)),check=True)
            s=json.loads((Path(tmp)/'summary.json').read_text())
            self.assertTrue(s['passed'])
            self.assertEqual(s['records'],16)
            self.assertEqual([s['phases'][p]['offered'] for p in ('baseline','overload','reduced')],[48,288,72])
            self.assertGreaterEqual(s['duration_ns'],s['planned_ns'])
            self.assertLessEqual(s['peak_handoff'],2)
            self.assertFalse(s['physical_deadline_verified'])
