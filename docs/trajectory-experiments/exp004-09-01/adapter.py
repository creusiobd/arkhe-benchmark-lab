"""Experimental, bounded OTLP/HTTP JSON gauge subset; NOT a general Collector."""
import hashlib,json,math
from datetime import datetime,timezone,timedelta
from arkhe_trajectory import TrajectoryEvent

CHANNELS=('channel-1','channel-2','channel-3','channel-4')
UNITS={'bucket_duration_s':'s','bucket_complete':'1','p95_latency_ms':'ms','terminal_count':'{transaction}',
       'timeout_rate':'1','resolved_attempt_count':'{attempt}','timeout_count':'{attempt}',
       'technical_decline_rate':'1','technical_failure_count':'{transaction}','queue_lag':'{attempt}',
       'worker_occupancy':'1','occupancy_coverage':'1','retry_rate':'1','attempt_count':'{attempt}',
       'retry_count':'{attempt}','arrival_count':'{transaction}','internal_work_per_arrival':'1'}
PREFIX='arkhe.channel.'
MAX_BYTES=32768
EPOCH=datetime(1970,1,1,tzinfo=timezone.utc)
def canonical(x):return json.dumps(x,sort_keys=True,separators=(',',':'),allow_nan=False).encode()
def require(ok,msg):
    if not ok:raise ValueError(msg)
def attrs(d):return [{'key':k,'value':{'stringValue':v}} for k,v in d.items()]
def only(d,keys):
    require(type(d) is dict and set(d)<=set(keys),'unexpected fields')
    return d
def one(x):
    require(type(x) is list and len(x)==1,'exactly one element required')
    return x[0]
def attributes(a):
    require(type(a) is list and len(a)==2,'resource attributes')
    result={}
    for x in a:
        only(x,('key','value')); k=x['key'];v=x['value']
        require(type(k) is str and k not in result and type(v) is dict and set(v)=={'stringValue'} and type(v['stringValue']) is str,'resource attribute invalid')
        result[k]=v['stringValue']
    return result
def nano(t):return str((t-EPOCH)//timedelta(seconds=1)*1_000_000_000)
def payload(channel,t,metrics):
    return {'resourceMetrics':[{'resource':{'attributes':attrs({'service.name':'synthetic-authorization','arkhe.channel':channel})},
        'scopeMetrics':[{'scope':{'name':'arkhe.window-lab','version':'1'},'metrics':[
         {'name':PREFIX+k,'unit':UNITS[k],'gauge':{'dataPoints':[{'timeUnixNano':nano(t),'asInt':str(v)} if type(v) is int else {'timeUnixNano':nano(t),'asDouble':v}]}}
         for k,v in sorted(metrics.items())]}]}]}
def parse(data):
    only(data,('resourceMetrics',)); rm=only(one(data['resourceMetrics']),('resource','scopeMetrics'))
    resource=attributes(only(rm['resource'],('attributes',))['attributes'])
    require(set(resource)=={'service.name','arkhe.channel'} and resource['service.name']=='synthetic-authorization' and resource['arkhe.channel'] in CHANNELS,'resource not admitted')
    sc=only(one(rm['scopeMetrics']),('scope','metrics'))
    require(sc['scope']=={'name':'arkhe.window-lab','version':'1'},'scope not admitted')
    ms=sc['metrics'];require(type(ms) is list and 1<=len(ms)<=len(UNITS),'metric count')
    result={};ts=None
    for m in ms:
        only(m,('name','unit','gauge')); name=m['name']
        require(type(name) is str and name.startswith(PREFIX),'metric name')
        k=name[len(PREFIX):]
        require(k in UNITS and k not in result and m['unit']==UNITS[k],'metric identity/unit')
        p=only(one(only(m['gauge'],('dataPoints',))['dataPoints']),('timeUnixNano','asInt','asDouble','attributes','flags'))
        require(p.get('attributes',[])==[] and p.get('flags',0)==0,'data point attributes/flags prohibited')
        n=p['timeUnixNano'];require(type(n) is str and n.isascii() and n.isdigit() and len(n)<=19,'timestamp representation')
        t=int(n);require(t%10_000_000_000==0 and t>0,'bucket alignment')
        require(ts is None or ts==t,'mixed bucket times');ts=t
        require(('asInt' in p)!=('asDouble' in p),'one numeric value')
        if 'asInt' in p:
            i=p['asInt'];require(type(i) is str and i.isascii() and i.isdigit() and len(i)<=16,'integer representation');v=int(i)
        else:v=p['asDouble']
        require(type(v) in (float,int) and math.isfinite(v) and 0<=v<=1e15,'nonnegative bounded numeric')
        result[k]=v
    require(result.get('bucket_duration_s')==10 and result.get('bucket_complete') in (0,1),'bucket contract')
    t=EPOCH+timedelta(seconds=ts//1_000_000_000)
    return resource['arkhe.channel'],t,result
def event(cfg,channel,t,metrics,receipt):
    # Same bucket + same evidence => same ID; conflicting content => distinct ID
    # (the SDK detects conflicting buckets); no user/transaction-ID metric dimension.
    digest=hashlib.sha256(canonical([channel,nano(t),metrics])).hexdigest()
    return TrajectoryEvent(cfg.tenant_id,cfg.journey_id,cfg.version,channel,'otlp-'+digest,'channel_window',t,receipt,metrics)
