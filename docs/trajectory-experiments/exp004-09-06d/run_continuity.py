"""Replay C's fixed progressive input, preserving original source evidence."""
import argparse,gzip,json,tempfile,platform
from pathlib import Path
from collections import Counter
from lifecycle import Lifecycle,InjectedStop,SEGMENT,canonical,sha,snapshot,b64,HEALTHY
from run_envelope import inputs,plan
ROOT=Path(__file__).resolve().parent

def commands(limit=16):
    source=ROOT.parent/'exp004-09-06c'/'evidence'/'records.jsonl.gz'
    rows=list(map(json.loads,gzip.decompress(source.read_bytes()).splitlines()))[:limit]
    fixture=inputs('progressive');slots,groups=plan(fixture,625000000)
    output=[(dict(kind='bootstrap',points={s:[ep,b64(raw)] for s,(ep,raw) in fixture[0].items()}),None)]
    for row in rows:
        end=row['end'];i=row['index']
        output.append((dict(kind='begin',end=end),None))
        for off in range(6):
            t=i*6+off;output.append((dict(kind='open_tick',now=end+off),None))
            for a in (a for a in row['attempts'] if a['tick']==t):
                p=slots[a['id']][3]
                cmd=dict(kind='outer_loss',end=end,reason='OUTER_OVERFLOW') if a['outer_overflow'] else dict(kind='offer',source=p[0],end=end,raw=b64(p[2]),epoch=p[1])
                output.append((cmd,a['receipt']))
            output.append((dict(kind='finish_tick',budget=2),row['seal'] if off==5 else None))
    return output

def run_case(path,*,limit=16):
    stream=commands(limit);faults={24:'after_intent',49:'after_journal'}
    if limit==16:
        first_loss=next(i for i,(cmd,_) in enumerate(stream,1) if cmd['kind']=='outer_loss')
        faults[first_loss]='after_intent';faults[first_loss+1]='after_journal'
    recovery=[];checkpoints=[];totals=Counter()
    owner=Lifecycle(path)
    try:
        for i,(cmd,reference) in enumerate(stream,1):
            if i in faults:
                prior=owner.anchor()
                try:owner.submit(cmd,stop=faults[i])
                except InjectedStop:pass
                else:raise AssertionError('fault_not_injected')
                owner.close();owner=Lifecycle(path,expected_anchor=prior)
                e=owner.evidence()[-1];assert e['seq']==i
                receipt=e['receipt'];recovery.append(dict(seq=i,stage=faults[i],kind=cmd['kind']))
            else:receipt=owner.submit(cmd)
            if reference is not None:assert receipt==reference
            if i%SEGMENT==0:
                checkpoint=owner.evidence()[-1]['checkpoint'];assert checkpoint==snapshot(owner.j)
                checkpoints.append(dict(seq=i,digest=sha(canonical(checkpoint)),pending=checkpoint['pending']['packets'],
                    last_loss_end=checkpoint['pending']['last_loss_end']))
            if cmd['kind']=='outer_loss':assert receipt['result']=='INVALID';totals['outer_loss']+=1
            if cmd['kind']=='finish_tick' and receipt['result'] is not None:
                s=receipt['result']
                for k in ('offered','accepted','rejected','forwarded','expired'):totals[k]+=s['counts'].get(k,0)
                totals['degraded']+=s['visibility']=='DEGRADED';totals['critical']+=s['delivery_verdict']=='CRITICAL'
                if s['visibility']=='DEGRADED':assert s['delivery_verdict'] not in HEALTHY
        anchor=owner.anchor();state=snapshot(owner.j);entries=owner.evidence()
    finally:owner.close()
    with Lifecycle(path,expected_anchor=anchor) as re:
        assert re.anchor()==anchor and re.evidence()==entries and snapshot(re.j)==state
    # Compare checkpoints against independent uninterrupted replay at each boundary.
    with tempfile.TemporaryDirectory() as tmp:
        from lifecycle import invoke,DurableAdmission
        with DurableAdmission(Path(tmp)/'reference.sqlite',windows=16) as j:
            for i,(cmd,_) in enumerate(stream,1):
                assert invoke(j,i,cmd)==entries[i-1]['receipt']
                if i%SEGMENT==0:assert snapshot(j)==entries[i-1]['checkpoint']
            assert snapshot(j)==state
    sizes={p.name:p.stat().st_size for p in Path(path).glob('*.sqlite')}
    return dict(windows=limit,commands=len(stream),segments=(len(stream)+SEGMENT-1)//SEGMENT,
        completed_checkpoints=len(checkpoints),checkpoints=checkpoints,anchor=list(anchor),state=state,
        recoveries=recovery,counts=dict(totals),database_bytes=sizes,passed=True)

def run(out):
    with tempfile.TemporaryDirectory() as tmp:result=run_case(Path(tmp)/'live')
    result.update(schema=1,segment_size=SEGMENT,environment=dict(system=platform.system(),python=platform.python_version()),
                  physical_rotation_verified=False,long_duration_verified=False)
    out.mkdir(parents=True,exist_ok=True);(out/'summary.json').write_bytes(canonical(result)+b'\n');print(json.dumps(result))

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--output',type=Path,required=True);run(p.parse_args().output)
