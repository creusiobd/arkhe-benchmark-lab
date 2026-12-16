"""Post-hoc probes: distinct from frozen 34 gates."""
import copy,json
from datetime import datetime,timedelta
from evidence_view import view,load
from sli import evaluate,advisory
def main():
    rows=load('metric-records.jsonl')[:62];context=load('context-records.jsonl')[:5];checks=[]
    def gate(name,ok):checks.append(dict(name=name,passed=bool(ok)))
    before=view(rows[0],context,1);after=view(rows[0],context,5)
    gate('context_changes_not_verdict',before['verdict']==after['verdict'] and before['metric_event_id']==after['metric_event_id'] and len(before['context']['links'])==0 and len(after['context']['links'])==1)
    gate('metric_id_in_original_verdict_evidence',after['metric_event_id'] in after['verdict_evidence_ids'])
    end=datetime.fromisoformat(rows[0]['payload']['event_time'])+timedelta(seconds=10)
    a,b=copy.deepcopy(rows[0]),copy.deepcopy(rows[1]);a['payload']['metrics'].update(terminal_count=100,technical_failure_count=10);b['payload']['metrics'].update(terminal_count=900,technical_failure_count=0)
    v=evaluate([a,b],'channel-1',end,20)
    gate('weighted_unequal_denominator',v.get('technical_success')==.99 and v.get('burn_rate')==10)
    c=copy.deepcopy(b);c['payload']['metrics']['bucket_complete']=0
    gate('incomplete_bucket_unknown',evaluate([a,c],'channel-1',end,20)['status']=='UNKNOWN')
    d=copy.deepcopy(b);d['payload']['metrics']['technical_failure_count']=901
    gate('invalid_count_unknown',evaluate([a,d],'channel-1',end,20)['status']=='UNKNOWN')
    for r in (a,b):r['payload']['metrics'].update(terminal_count=0,technical_failure_count=0)
    gate('zero_volume_unknown',evaluate([a,b],'channel-1',end,20)['status']=='UNKNOWN')
    print(json.dumps(checks,indent=2))
if __name__=='__main__':main()
