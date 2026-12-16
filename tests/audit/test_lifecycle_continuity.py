"""Bounded continuity experiment: verify historical evidence and fail closed."""
import hashlib,json,os,subprocess,sys,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
LAB=ROOT/'docs/trajectory-experiments/exp004-09-06d'

class LifecycleAudit(unittest.TestCase):
    def python(self,code):
        subprocess.run([sys.executable,'-c',code,str(LAB)],cwd=ROOT,env=dict(os.environ,PYTHONPATH=str(ROOT)),check=True)

    def test_frozen_evidence(self):
        for base,name in ((LAB,'freeze.sha256'),(LAB/'evidence','artifacts.sha256')):
            for line in (base/name).read_text().splitlines():
                digest,path=line.split()
                self.assertEqual(hashlib.sha256((base/path).read_bytes()).hexdigest(),digest,path)
        s=json.loads((LAB/'evidence/summary.json').read_text())
        self.assertTrue(s['passed']);self.assertEqual(s['windows'],16)
        self.assertEqual(s['counts']['offered'],408)
        self.assertEqual(s['counts']['outer_loss'],6)
        self.assertEqual(s['counts']['degraded'],12)
        self.assertEqual(s['counts']['critical'],4)
        self.assertFalse(s['physical_rotation_verified'])
        self.assertFalse(s['long_duration_verified'])
        self.assertEqual(s['completed_checkpoints'],s['commands']//s['segment_size'])
        self.assertTrue(any(c['pending']>0 for c in s['checkpoints']))
        self.assertTrue(any(r['kind']=='outer_loss' for r in s['recoveries']))

    def test_recovery_and_checkpoints(self):
        self.python("""import sys,tempfile
from pathlib import Path
sys.path.insert(0,sys.argv[1])
from run_continuity import run_case
with tempfile.TemporaryDirectory() as tmp:
    s=run_case(Path(tmp)/'live',limit=2)
    assert s['passed'] and len(s['recoveries'])==2 and s['completed_checkpoints']==2
    assert s['counts']['offered']==24 and s['counts']['accepted']==24
""")

    def test_fail_closed(self):
        self.python("""import sys,tempfile,sqlite3,shutil
from contextlib import closing
from pathlib import Path
sys.path.insert(0,sys.argv[1])
from lifecycle import Lifecycle,LifecycleError
from run_continuity import commands
def must_fail(path,**kw):
    try:
        with Lifecycle(path,**kw):pass
    except (LifecycleError,ValueError):return
    raise AssertionError('unsafe reopen')
with tempfile.TemporaryDirectory() as tmp:
    root=Path(tmp);base=root/'base'
    with Lifecycle(base) as owner:
        for cmd,_ in commands(1)[:3]:owner.submit(cmd)
        anchor=owner.anchor()
    must_fail(base,expected_anchor=(anchor[0],'0'*64))
    for name in ('missing','tamper','truncated','advanced','malformed'):
        path=root/name;shutil.copytree(base,path)
        if name=='missing':(path/'catalog.sqlite').unlink()
        elif name in ('tamper','truncated'):
            # Connection.__exit__ only commits/rolls back; it does not close.
            # Close explicitly before reopening or deleting files on Windows.
            with closing(sqlite3.connect(path/'catalog.sqlite')) as db:
                with db:
                    if name=='tamper':db.execute("UPDATE entries SET digest=? WHERE seq=2",('0'*64,))
                    else:db.execute("DELETE FROM entries WHERE seq=3")
            try:db.execute("SELECT 1")
            except sqlite3.ProgrammingError:pass
            else:raise AssertionError('fixture connection left open')
        elif name=='advanced':
            from lifecycle import DurableAdmission,invoke
            with DurableAdmission(path/'journal.sqlite',windows=16) as j:invoke(j,4,commands(1)[3][0])
        else:
            from lifecycle import LifecycleError
            with Lifecycle(path) as owner:
                try:owner.submit(dict(kind='unknown'))
                except LifecycleError:pass
                else:raise AssertionError('invalid command accepted')
        must_fail(path,expected_anchor=anchor)
""")
