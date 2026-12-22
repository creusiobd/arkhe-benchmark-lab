"""Portable replay transfer integrity; separate from engine state serialization."""
import hashlib,json,os,subprocess,sys,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
LAB=ROOT/'docs/trajectory-experiments/exp004-09-06d02'

class PortableCheckpointAudit(unittest.TestCase):
    def python(self,code):
        subprocess.run([sys.executable,'-c',code,str(LAB)],cwd=ROOT,env=dict(os.environ,PYTHONPATH=str(ROOT)),check=True)

    def test_frozen_summary(self):
        for base,name in ((LAB,'freeze.sha256'),(LAB/'evidence','artifacts.sha256')):
            for line in (base/name).read_text().splitlines():
                digest,path=line.split()
                self.assertEqual(hashlib.sha256((base/path).read_bytes()).hexdigest(),digest,path)
        s=json.loads((LAB/'evidence/summary.json').read_text())
        ref=json.loads((LAB.parent/'exp004-09-06d/evidence/summary.json').read_text())
        self.assertEqual(s['anchor'],ref['anchor']);self.assertEqual(s['state'],ref['state'])
        self.assertEqual([t['seq'] for t in s['transfers']],[240,480])
        self.assertEqual(s['physical_directories'],3)
        self.assertEqual(s['retained_sources'],2)
        self.assertTrue(any(t['pending']>0 and t['last_loss_end'] is not None for t in s['transfers']))
        self.assertTrue(all(t['compressed_bytes']<t['raw_bytes'] for t in s['transfers']))
        self.assertFalse(s['native_snapshot_verified']);self.assertFalse(s['history_pruned'])

    def test_fresh_physical_transfer(self):
        self.python("""import sys,tempfile
from pathlib import Path
sys.path.insert(0,sys.argv[1])
from run_transfer import run_case
with tempfile.TemporaryDirectory() as tmp:
    s=run_case(Path(tmp)/'case',limit=2,cuts=(24,48))
    assert s['passed'] and s['physical_directories']==3 and s['commands']==51 and s['retained_sources']==2
    assert any(t['pending']>0 for t in s['transfers'])
""")

    def test_invalid_checkpoint_no_publication(self):
        self.python("""import sys,tempfile,gzip
from pathlib import Path
sys.path.insert(0,sys.argv[1])
from portable import export,restore,read_package,Lifecycle,canonical,sha
from run_continuity import commands
from lifecycle import LifecycleError
with tempfile.TemporaryDirectory() as tmp:
    root=Path(tmp);source=root/'source'
    with Lifecycle(source) as owner:
        for cmd,_ in commands(1)[:3]:owner.submit(cmd)
        a=export(owner,root/'p.gz');b=export(owner,root/'p2.gz')
        assert a==b and (root/'p.gz').read_bytes()==(root/'p2.gz').read_bytes()
    p=root/'p.gz'
    def no_publish(package,pin,label):
        dest=root/label
        try:restore(package,pin,dest)
        except (LifecycleError,ValueError,EOFError,OSError):pass
        else:raise AssertionError('invalid package restored')
        assert not dest.exists() and source.exists()
    no_publish(p,'0'*64,'bad_pin')
    bad=root/'truncated.gz';bad.write_bytes(p.read_bytes()[:-8])
    no_publish(bad,sha(bad.read_bytes()),'truncated')
    for mode in ('schema','receipt'):
        obj=read_package(p,a['pin'])
        if mode=='schema':obj['schema']=99
        else:obj['entries'][0]['receipt']['result']='forged'
        file=root/(mode+'.gz');file.write_bytes(gzip.compress(canonical(obj),mtime=0))
        no_publish(file,sha(file.read_bytes()),mode)
    dest=root/'existing';dest.mkdir()
    marker=dest/'keep';marker.write_text('unchanged')
    try:restore(p,a['pin'],dest)
    except LifecycleError:pass
    else:raise AssertionError('overwrote target')
    assert marker.read_text()=='unchanged'
""")
