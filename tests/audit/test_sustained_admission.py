"""Audit short sustained admission without claiming repeatable measured timing."""
import hashlib,json,os,subprocess,sys,tempfile,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
LAB=ROOT/'docs/trajectory-experiments/exp004-09-06b'

class SustainedAdmissionAudit(unittest.TestCase):
    def test_frozen_protocol_and_artifacts(self):
        for base,name in ((LAB,'freeze.sha256'),(LAB/'evidence','artifacts.sha256')):
            for line in (base/name).read_text().splitlines():
                digest,path=line.split()
                self.assertEqual(hashlib.sha256((base/path).read_bytes()).hexdigest(),digest,path)

    def test_failure_and_pace_accounting(self):
        code="""import sys
from concurrent.futures import ThreadPoolExecutor
from time import monotonic_ns
sys.path.insert(0,sys.argv[1])
from paced_ingress import paced_burst,LATE_NS,TICK_NS
from run_sustained import summarize_case
class Owner:
    seq=0
    def offer(self,*args,**kw):raise RuntimeError('writer failed')
with ThreadPoolExecutor(max_workers=1) as pool:
    try:paced_burst(Owner(),pool,[('gauge',None,b'{}')],10,10,monotonic_ns(),0)
    except RuntimeError as e:assert str(e)=='writer failed'
    else:raise AssertionError('false ACK')
import gzip,json
from pathlib import Path
rows=[r for r in map(json.loads,gzip.decompress((Path(sys.argv[1])/'evidence/records.jsonl.gz').read_bytes()).splitlines()) if r['scenario']=='nominal' and r['profile']=='baseline']
# Perturb only observed scheduling delay, then assert honest reporting.
a=rows[0]['attempts'][0];a['offered_ns']=a['due_ns']+LATE_NS+1;a['ack_ns']=a['offered_ns']+1
rows[0]['ticks'][0]['sealed_ns']=rows[0]['ticks'][0]['due_ns']+TICK_NS+1
s=summarize_case(rows);assert s['late_offers']>=1 and s['late_ticks']>=1 and s['pace_met'] is False
assert s['delivery_contract']=='VIRTUAL_TIME_ONLY' and s['physical_deadline_verified'] is False
"""
        subprocess.run([sys.executable,'-c',code,str(LAB)],cwd=ROOT,env=dict(os.environ,PYTHONPATH=str(ROOT)),check=True)

    def test_archive_exact_replay_and_fresh_pacing(self):
        env=dict(os.environ,PYTHONPATH=str(ROOT))
        code="""import gzip,json,sys
from pathlib import Path
sys.path.insert(0,sys.argv[1])
from run_sustained import verify_archive
p=Path(sys.argv[1])/'evidence'
verify_archive(list(map(json.loads,gzip.decompress((p/'records.jsonl.gz').read_bytes()).splitlines())),json.loads((p/'summary.json').read_text()))
"""
        subprocess.run([sys.executable,'-c',code,str(LAB)],cwd=ROOT,env=env,check=True)
        with tempfile.TemporaryDirectory() as tmp:
            subprocess.run([sys.executable,str(LAB/'run_sustained.py'),'--output',tmp,'--smoke'],cwd=ROOT,env=env,check=True)
            s=json.loads((Path(tmp)/'summary.json').read_text());self.assertTrue(s['passed'])
            self.assertEqual(s['records'],48)
            self.assertEqual([c['planned_offers'] for c in s['cases']],[64,192,768])
            self.assertTrue(all(c['offered']==c['planned_offers'] and c['duration_ns']>=c['planned_duration_ns'] for c in s['cases']))
            self.assertTrue(all(c['physical_deadline_verified'] is False for c in s['cases']))
