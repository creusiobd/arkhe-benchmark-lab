"""Read-only E2E evidence view from exported lab ledgers (no operational authority)."""
import json
from pathlib import Path
from datetime import datetime,timedelta,timezone
from bridge import ROOT
from correlation import correlate
from sli import evaluate,advisory
E=ROOT/'evidence'
def load(name):
    return [json.loads(l) for l in (E/name).read_text().splitlines()]
def view(record,contexts,cutoff):
    p=record['payload'];t=datetime.fromisoformat(p['event_time']);epoch=datetime(1970,1,1,tzinfo=timezone.utc);end=(t-epoch)//timedelta(microseconds=1)*1000
    a=record['assessment']['temporal']
    c=correlate(contexts,p['trajectory_id'],end-10**10,end,cutoff)
    return dict(channel=p['trajectory_id'],metric_event_id=p['event_id'],event_time=p['event_time'],verdict=a['operational_verdict']['status'],verdict_evidence_ids=a['operational_verdict']['evidence_event_ids'],context=c,relation='same_channel_and_window_context_not_causal',authority='read_only')
def main():
    ms=load('metric-records.jsonl')[:62];cs=load('context-records.jsonl')[:5]
    v=view(ms[0],cs,5);before=view(ms[0],cs,1)
    proof=json.loads((E/'proof.json').read_text())
    print(json.dumps(dict(nominal_analysis_before_span=before,nominal_analysis_after_span=v,technical_reliability=proof['sli']),indent=2))
if __name__=='__main__':main()
