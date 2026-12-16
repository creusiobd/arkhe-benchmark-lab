"""Verify frozen historical lab artifacts; not independent scientific validation."""
from pathlib import Path
import gzip
import hashlib
import json
import re

ROOT=Path(__file__).resolve().parents[1]
BASE=Path('docs/trajectory-experiments')
LOCK=BASE/'evidence-lock.json'
GROUPS={
    'exp004-06/evidence':('records.jsonl.gz','arkhe_trajectory_sdk-0.3.0a5-py3-none-any.whl'),
    'exp004-07/evidence':('records.jsonl.gz',),
    'exp004-07/evidence/initial':('records.jsonl.gz',),
    'exp004-08/evidence':('metric-records.jsonl.gz','context-records.jsonl.gz'),
}
def require(ok,msg):
    if not ok:raise ValueError(msg)
def hashes(data):
    return hashlib.sha256(data).hexdigest(),hashlib.sha1(f'blob {len(data)}\0'.encode()+data).hexdigest()
def canonical(x):return json.dumps(x,sort_keys=True,separators=(',',':'),allow_nan=False).encode()
def check_bytes(data,entry):
    require(hashes(data)==(entry['sha256'],entry['git_blob']),'frozen hash mismatch: '+entry['path'])
def records(path):
    with gzip.open(path,'rt',encoding='utf-8') as f:return [json.loads(line) for line in f]
def verify(root=ROOT):
    root=Path(root)
    lock=json.loads((root/LOCK).read_text(encoding='utf-8'))
    require(lock['checkpoint']=='7e3e343a62dc25ed2a8e2d0dd414cad55e6c042e','unexpected checkpoint')
    expected={str((BASE/g/f).as_posix()) for g,fs in GROUPS.items() for f in ('proof.json','artifacts.sha256',*fs)}
    entries={x['path']:x for x in lock['files']}
    require(len(entries)==len(lock['files']) and set(entries)==expected,'lock inventory mismatch')
    for path,entry in entries.items():check_bytes((root/path).read_bytes(),entry)
    outcomes={}
    for group,files in GROUPS.items():
        d=root/BASE/group
        prefix=group.split('/evidence')[0]
        manifest={}
        for line in (d/'artifacts.sha256').read_text(encoding='utf-8').splitlines():
            h,p=line.split('  ',1)
            require(re.fullmatch('[a-f0-9]{64}',h) and p not in manifest,'invalid artifact manifest')
            manifest[p]=h
        expected_paths={group[len(prefix)+1:]+'/'+f for f in files}
        require(set(manifest)==expected_paths,'artifact manifest inventory mismatch: '+group)
        for p,h in manifest.items():
            require(hashes((root/BASE/prefix/p).read_bytes())[0]==h,'artifact manifest mismatch: '+p)
        proof=json.loads((d/'proof.json').read_text(encoding='utf-8'))
        require(proof['policy_hash']=='4bcba905d52fabf89c2cd93d821d21ad6148a1be8bfe6155a1a3092aa9f7bfb0','unexpected policy')
        require(proof['config_hash']=='02dcd9e67cf6c04fcd9fd66250e6b703bc761f4d46fe43d9c3a9ef55fc60a21f','unexpected config')
        if 'records.jsonl.gz' in files:
            rows=records(d/'records.jsonl.gz')
            require(len(rows)==proof['records'],'record count mismatch')
            require(hashes(canonical(rows))[0]==proof['records_sha256'],'canonical replay hash mismatch')
            outcomes[group]={'records':len(rows)}
        else:
            metric,context=records(d/'metric-records.jsonl.gz'),records(d/'context-records.jsonl.gz')
            require(len(metric)==proof['metric_rows'] and len(context)==proof['context_rows'],'multisignal count mismatch')
            for row in context:require(hashes(canonical(row['record']))[0]==row['digest'],'context record digest mismatch')
            outcomes[group]={'metric_rows':len(metric),'context_rows':len(context)}
        if 'passed' in proof:
            require(sum(bool(x['pass'] if 'pass' in x else x['passed']) for x in proof['gates'])==proof['passed'] and len(proof['gates'])==proof['total'],'gate counts inconsistent')
            outcomes[group].update(passed=proof['passed'],total=proof['total'])
    require(outcomes['exp004-07/evidence/initial']['passed']==48 and outcomes['exp004-07/evidence/initial']['total']==49,'initial failure not preserved')
    return {'verified':True,'checkpoint':lock['checkpoint'],'locked_files':len(entries),'experiments':outcomes}
if __name__=='__main__':
    try:print(json.dumps(verify(),indent=2))
    except (ValueError,KeyError,OSError,TypeError) as exc:
        print(json.dumps({'verified':False,'error':str(exc)}));raise SystemExit(1)
