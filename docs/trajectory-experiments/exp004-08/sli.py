"""Pure request-based technical success SLI over committed metric windows."""
from collections import defaultdict
from fractions import Fraction
from datetime import datetime,timedelta
from adapter import canonical
TARGET=Fraction(999,1000)
ERROR=1-TARGET
def evaluate(records,channel,end,seconds,min_terminals=100):
    if seconds<=0 or seconds%10:raise ValueError('window')
    points=defaultdict(dict)
    for r in records:
        p=r['payload']
        if r['kind']!='ingest_temporal' or p['trajectory_id']!=channel:continue
        t=datetime.fromisoformat(p['event_time'])
        if end-timedelta(seconds=seconds)<t<=end:
            m=p['metrics'];points[t][canonical(m)]=m
    total=bad=0;errors=[]
    for i in range(seconds//10):
        t=end-timedelta(seconds=10*i);ms=points[t]
        if len(ms)!=1:
            errors.append({'time':t.isoformat(),'reason':'missing' if not ms else 'conflict'});continue
        m=next(iter(ms.values()));n=m.get('terminal_count');f=m.get('technical_failure_count')
        if m.get('bucket_complete')!=1 or m.get('bucket_duration_s')!=10 or type(n) not in (int,float) or type(f) not in (int,float) or n<0 or f<0 or n!=int(n) or f!=int(f) or f>n:
            errors.append({'time':t.isoformat(),'reason':'invalid_or_incomplete'});continue
        total+=int(n);bad+=int(f)
    out=dict(seconds=seconds,terminal_count=total,technical_failures=bad,target=float(TARGET),issues=errors,status='UNKNOWN')
    if errors or total<min_terminals:return dict(out,reason='incomplete_evidence' if errors else 'insufficient_volume')
    burn=Fraction(bad,total)/ERROR
    return dict(out,status='OBSERVED',technical_success=float(Fraction(total-bad,total)),burn_rate=float(burn),observed_allowed_failures=float(total*ERROR),observed_budget_fraction_consumed=float(burn))
def advisory(short,long):
    if short['status']!='OBSERVED' or long['status']!='OBSERVED':return 'UNKNOWN'
    # Lab threshold only. Not a production page policy or 30-day compliance claim.
    return 'BURN_ADVISORY' if short['burn_rate']>=5 and long['burn_rate']>=5 else 'NO_BURN_ADVISORY'
