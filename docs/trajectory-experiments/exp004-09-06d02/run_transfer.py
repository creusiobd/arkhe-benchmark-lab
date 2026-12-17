"""Replay the D reference across separately restored physical databases."""
import argparse,json,tempfile,platform
from pathlib import Path
from portable import export,restore,Lifecycle,snapshot,canonical,sha
from run_continuity import commands
ROOT=Path(__file__).resolve().parent

def run_case(root,*,limit=16,cuts=(240,480)):
    root=Path(root);root.mkdir(parents=True,exist_ok=True);path=root/'segment-0';transfers=[]
    owner=Lifecycle(path)
    try:
        for seq,(cmd,expected) in enumerate(commands(limit),1):
            r=owner.submit(cmd)
            if expected is not None:assert r==expected
            if seq in cuts:
                state=snapshot(owner.j);anchor=owner.anchor();entries=owner.evidence()
                archive=root/f'checkpoint-{seq}.json.gz';meta=export(owner,archive)
                owner.close()
                source=path;path=root/f'segment-{len(transfers)+1}'
                assert restore(archive,meta['pin'],path)==anchor
                assert source.exists() and source!=path
                owner=Lifecycle(path,expected_anchor=anchor)
                assert owner.evidence()==entries and snapshot(owner.j)==state
                transfers.append(dict(seq=seq,pending=state['pending']['packets'],last_loss_end=state['pending']['last_loss_end'],
                    state_sha256=sha(canonical(state)),source_bytes=sum(p.stat().st_size for p in source.glob('*.sqlite')),**meta))
        state=snapshot(owner.j);anchor=list(owner.anchor())
    finally:owner.close()
    if limit==16:
        ref=json.loads((ROOT.parent/'exp004-09-06d'/'evidence'/'summary.json').read_text())
        assert state==ref['state'] and anchor==ref['anchor']
    return dict(windows=limit,commands=anchor[0],anchor=anchor,state=state,transfers=transfers,
        physical_directories=len(transfers)+1,retained_sources=len(transfers),passed=True)

def run(out):
    with tempfile.TemporaryDirectory() as tmp:r=run_case(Path(tmp)/'transfer')
    r.update(schema=1,environment=dict(system=platform.system(),python=platform.python_version()),
        native_snapshot_verified=False,history_pruned=False,long_duration_verified=False)
    out.mkdir(parents=True,exist_ok=True);(out/'summary.json').write_bytes(canonical(r)+b'\n');print(json.dumps(r))

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--output',type=Path,required=True);run(p.parse_args().output)
