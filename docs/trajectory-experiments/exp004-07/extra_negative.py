"""Supplementary post-hoc checks; not counted in the 49 preregistered gates."""
import tempfile,json
from pathlib import Path
from datetime import timedelta
from probe import start,stop,post,START,GOOD,payload,rows
def main():
    with tempfile.TemporaryDirectory() as td:
        db=Path(td)/'extra.db';p,port=start(db)
        t=START+timedelta(seconds=10);checks=[]
        def check(name,b,expected=400):
            status=post(port,b)[0];checks.append(dict(name=name,status=status,expected=expected,passed=status==expected))
        def fresh():return payload('channel-1',t,GOOD)
        def metric(b):return b['resourceMetrics'][0]['scopeMetrics'][0]['metrics'][0]
        try:
            b=fresh();metric(b)['name']='arkhe.channel.unregistered';check('unknown_metric_name',b)
            b=fresh();m=metric(b);m['sum']=m.pop('gauge');check('sum_not_supported',b)
            b=fresh();metric(b)['gauge']['dataPoints'][0]['flags']=1;check('no_recorded_value_flag',b)
            b=fresh();metric(b)['gauge']['dataPoints'][0]['timeUnixNano']=str(int(metric(b)['gauge']['dataPoints'][0]['timeUnixNano'])+10_000_000_000);check('mixed_bucket_times',b)
            b=fresh();b['resourceMetrics'][0]['resource']['attributes'][0]['value']['stringValue']='foreign-service';check('unadmitted_service',b)
            b=fresh();check('valid_after_rejections',b,200)
        finally:stop(p)
        checks.append(dict(name='rejections_no_rows',passed=len(rows(db))==1,rows=len(rows(db))))
        print(json.dumps(checks,indent=2))
if __name__=='__main__':main()
