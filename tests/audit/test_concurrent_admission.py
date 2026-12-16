"""Independent archive replay and fresh real-concurrency execution."""
import gzip,hashlib,json,os,subprocess,sys,tempfile,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
LAB=ROOT/'docs/trajectory-experiments/exp004-09-06a'

class ConcurrentAdmissionAudit(unittest.TestCase):
    def test_frozen_protocol_and_archive(self):
        for base,manifest in ((LAB,'freeze.sha256'),(LAB/'evidence','artifacts.sha256')):
            for line in (base/manifest).read_text().splitlines():
                digest,name=line.split()
                self.assertEqual(hashlib.sha256((base/name).read_bytes()).hexdigest(),digest,name)

    def test_failed_writer_does_not_return_receipt(self):
        code="""import sys
from concurrent.futures import ThreadPoolExecutor
from time import monotonic_ns
sys.path.insert(0,sys.argv[1])
from concurrent_ingress import burst
class Owner:
    seq=0
    def offer(self,*a,**kw):raise RuntimeError('writer failed')
with ThreadPoolExecutor(max_workers=1) as pool:
    try:burst(Owner(),pool,[('gauge',None,b'{}')],10,10,monotonic_ns())
    except RuntimeError as e:assert str(e)=='writer failed'
    else:raise AssertionError('false acknowledgement')
    try:burst(Owner(),pool,[],10,10,monotonic_ns())
    except ValueError as e:assert str(e)=='producer_bound'
    else:raise AssertionError('invalid burst accepted')
"""
        subprocess.run([sys.executable,'-c',code,str(LAB)],cwd=ROOT,env=dict(os.environ,PYTHONPATH=str(ROOT)),check=True)

    def test_recorded_order_and_fresh_concurrency(self):
        # Import in subprocesses to avoid prev experiment modules colliding in pytest.
        env=dict(os.environ,PYTHONPATH=str(ROOT))
        with tempfile.TemporaryDirectory() as tmp:
            code="""import sys,gzip,json
from pathlib import Path
sys.path.insert(0,sys.argv[1])
from run_concurrency import verify_archive
p=Path(sys.argv[2])
rows=list(map(json.loads,gzip.decompress((p/'records.jsonl.gz').read_bytes()).splitlines()))
summary=json.loads((p/'summary.json').read_text())
assert summary['passed'] is True and summary['records']==len(rows)
verify_archive(rows,summary)
"""
            subprocess.run([sys.executable,'-c',code,str(LAB),str(LAB/'evidence')],cwd=ROOT,env=env,check=True)
            subprocess.run([sys.executable,str(LAB/'run_concurrency.py'),'--output',tmp],cwd=ROOT,env=env,check=True)
            generated=json.loads((Path(tmp)/'summary.json').read_text())
            self.assertTrue(generated['passed'])
            self.assertEqual(generated['records'],144)
            self.assertEqual([generated['profiles'][k]['max_participants'] for k in ('serial','paired','burst8')],[1,2,8])
            # Timing, arrival order, rejection split and assessment hashes can legitimately differ.
