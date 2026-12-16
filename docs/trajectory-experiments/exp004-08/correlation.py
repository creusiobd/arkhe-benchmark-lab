"""Strict, bounded synthetic OTLP JSON context store. Not a general APM."""
import hashlib,json,re,sqlite3
from adapter import only,one,attributes,require,CHANNELS,canonical
SERVICE='synthetic-authorization'
SCOPE={'name':'arkhe.context-lab','version':'1'}
OPERATIONS={'authorization','fraud_check','limit_lookup','network'}
CODES={'request_started','dependency_timeout','request_completed','retry_scheduled'}
class Conflict(ValueError):pass
class Capacity(Exception):pass
def hexid(value,n):
    require(type(value) is str and re.fullmatch('[0-9a-f]{'+str(n)+'}',value) is not None and int(value,16)!=0,'invalid context id')
    return value
def timestamp(value):
    require(type(value) is str and value.isascii() and value.isdigit() and 0<len(value)<=19 and 0<int(value)<=2**63-1,'invalid timestamp')
    return int(value)
def decode(path,obj):
    span=path=='/v1/traces'; top='resourceSpans' if span else 'resourceLogs'
    scopes='scopeSpans' if span else 'scopeLogs'; items='spans' if span else 'logRecords'
    r=only(one(only(obj,(top,))[top]),('resource',scopes))
    resource=attributes(only(r['resource'],('attributes',))['attributes'])
    require(set(resource)=={'service.name','arkhe.channel'} and resource['service.name']==SERVICE and resource['arkhe.channel'] in CHANNELS,'resource not admitted')
    s=only(one(r[scopes]),('scope',items));require(s['scope']==SCOPE,'scope not admitted')
    it=one(s[items]);base={'kind':'span' if span else 'log','channel':resource['arkhe.channel'],'service':SERVICE,'trace_id':hexid(it['traceId'],32),'span_id':hexid(it['spanId'],16)}
    if span:
        only(it,('traceId','spanId','name','startTimeUnixNano','endTimeUnixNano','status','kind','parentSpanId'))
        require(it['name'] in OPERATIONS,'operation not admitted')
        start,end=timestamp(it['startTimeUnixNano']),timestamp(it['endTimeUnixNano']);require(start<=end,'invalid interval')
        status=only(it.get('status',{}),('code',)).get('code',0);require(type(status) is int and status in (0,1,2),'invalid status')
        if 'kind' in it:require(type(it['kind']) is int and it['kind'] in (0,1,2,3,4,5),'invalid kind')
        parent=hexid(it['parentSpanId'],16) if it.get('parentSpanId') else None
        require(parent!=base['span_id'],'self-parent')
        base.update(start_ns=start,end_ns=end,name=it['name'],status_code=status,parent_span_id=parent,span_kind=it.get('kind',0))
    else:
        only(it,('traceId','spanId','timeUnixNano','severityNumber','body'))
        body=only(it['body'],('stringValue',))['stringValue'];require(body in CODES,'log code not admitted')
        sev=it.get('severityNumber',0);require(type(sev) is int and 0<=sev<=24,'invalid severity')
        base.update(time_ns=timestamp(it['timeUnixNano']),code=body,severity=sev)
    return base
class ContextStore:
    def __init__(self,path,max_rows=1000):
        self.db=sqlite3.connect(path);self.db.execute('pragma synchronous=FULL');self.limit=max_rows
        self.db.execute('create table if not exists context(seq integer primary key, identity text unique not null, data text not null, digest text not null)')
        self.db.commit()
    def append(self,record):
        data=canonical(record);digest=hashlib.sha256(data).hexdigest()
        identity=canonical([record['channel'],record['service'],record['trace_id'],record['span_id'],record['kind'],None if record['kind']=='span' else digest]).decode()
        with self.db:
            found=self.db.execute('select digest from context where identity=?',(identity,)).fetchone()
            if found:
                if found[0]!=digest:raise Conflict('conflicting span')
                return False
            if self.db.execute('select count(*) from context').fetchone()[0]>=self.limit:raise Capacity()
            self.db.execute('insert into context(identity,data,digest) values (?,?,?)',(identity,data.decode(),digest))
        return True
    def close(self):self.db.close()
def read_context(path):
    with sqlite3.connect(path) as db:
        assert db.execute('pragma integrity_check').fetchone()==('ok',)
        rows=[]
        for seq,data,digest in db.execute('select seq,data,digest from context order by seq'):
            if hashlib.sha256(data.encode()).hexdigest()!=digest:raise ValueError('context digest mismatch')
            rows.append(dict(seq=seq,digest=digest,record=json.loads(data)))
        return rows
def correlate(rows,channel,begin_ns,end_ns,cutoff_seq):
    """Offline snapshot only; exact scoped join. Never infers causal relationship."""
    visible=[r for r in rows if r['seq']<=cutoff_seq and r['record']['channel']==channel]
    def key(r):
        d=r['record'];return (d['service'],d['channel'],d['trace_id'],d['span_id'])
    spans={key(r):r for r in visible if r['record']['kind']=='span' and begin_ns<r['record']['end_ns']<=end_ns}
    logs=[r for r in visible if r['record']['kind']=='log' and begin_ns<r['record']['time_ns']<=end_ns]
    linked=[];unmatched=[]
    for log in logs:
        s=spans.get(key(log)); t=log['record']['time_ns']
        if s and s['record']['start_ns']<=t<=s['record']['end_ns']:
            linked.append({'log_seq':log['seq'],'span_seq':s['seq'],'log_digest':log['digest'],'span_digest':s['digest']})
        else:unmatched.append(log['seq'])
    return {'channel':channel,'cutoff_seq':cutoff_seq,'span_count':len(spans),'log_count':len(logs),'links':linked,'unmatched_log_seq':unmatched,'interpretation':'context_only_not_causal'}
