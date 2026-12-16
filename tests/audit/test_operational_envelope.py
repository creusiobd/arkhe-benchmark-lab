"""Verify recorded loss and independent paced smoke; never require stable timings."""
import gzip,hashlib,json,os,subprocess,sys,tempfile,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
LAB=ROOT/'docs/trajectory-experiments/exp004-09-06c'

class OperationalEnvelopeAudit(unittest.TestCase):
    def test_checksums(self):
        for base,name in ((LAB,'freeze.sha256'),(LAB/'evidence','artifacts.sha256'),
                          (LAB,'correction.sha256')):
            for line in (base/name).read_text().splitlines():
                digest,path=line.split()
                # Original pre-run freeze is immutable; preserve source bytes separately.
                source=base/('frozen/run_envelope.py.txt' if name=='freeze.sha256' and path=='run_envelope.py' else path)
                self.assertEqual(hashlib.sha256(source.read_bytes()).hexdigest(),digest,path)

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

    def test_zero_admissions_are_explicit_not_false_health(self):
        # Reproduce a fully rejected window without OS timing assumptions.
        # Real journal receipts and seal; synthetic timestamps solely for checker.
        code="""import sys,tempfile
from pathlib import Path
sys.path.insert(0,sys.argv[1])
from run_envelope import inputs,references,plan,call,sha,DurableAdmission,window_check,HEALTHY
fixture=inputs('nominal');tick_ns=100000000
slots,groups=plan(fixture,tick_ns)
end=fixture[1][0][0];attempts=[];ticks=[]
with tempfile.TemporaryDirectory() as tmp:
    path=Path(tmp)/'zero.sqlite'
    with DurableAdmission(path,windows=16) as j:
        call(j,'bootstrap',fixture[0]);call(j,'begin',end)
        for t in range(6):
            call(j,'open_tick',end+t)
            for k in groups[t]:
                _,_,due,p=slots[k]
                receipt=call(j,'offer',None,end,b'')
                attempts.append(dict(id=k,tick=t,due_ns=due,arrived_ns=due,taken_ns=due+1,
                    committed_ns=due+2,depth=2,outer_overflow=True,payload_sha256=sha(p[2]),receipt=receipt))
            seal=call(j,'finish_tick',2)
            ticks.append(dict(tick=t,due_ns=t*tick_ns,open_ns=t*tick_ns,sealed_ns=(t+1)*tick_ns))
        anchor=j.anchor()
    with DurableAdmission(path,windows=16,expected_anchor=anchor) as j:
        assert j.envelopes()==[seal]
    counts=seal['result']['counts']
    assert 'accepted' not in counts and counts['offered']==counts['rejected']==12
    assert seal['result']['visibility']=='DEGRADED' and seal['result']['delivery_verdict'] not in HEALTHY
    row=dict(index=0,phase='baseline',seal=seal,attempts=attempts,ticks=ticks)
    ref=references()['nominal',end]
    window_check(row,slots,groups,ref,tick_ns)
    # A missing or forged accepted count must not pass as an acceptance.
    counts['accepted']=1;counts['rejected']=11;counts['forwarded']=1
    try:window_check(row,slots,groups,ref,tick_ns)
    except AssertionError:pass
    else:raise AssertionError('forged acceptance passed')
"""
        subprocess.run([sys.executable,'-c',code,str(LAB)],cwd=ROOT,
                       env=dict(os.environ,PYTHONPATH=str(ROOT)),check=True)
