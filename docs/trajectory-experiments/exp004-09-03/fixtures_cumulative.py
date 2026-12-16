"""Synthetic cumulative producer for the fixed experimental sidecar."""
from cumulative_contract import COUNTER_KEYS,canonical,nano
from fixtures import wire,FINE
import json

def counters(values,channel,epoch,end):
    return canonical(dict(channel=channel,aggregationTemporality=2,isMonotonic=True,
                          startTimeUnixNano=nano(epoch),timeUnixNano=nano(end),
                          counts={k:str(values[k]) for k in COUNTER_KEYS}))

def histogram(samples,channel,epoch,end,unit="ms",bounds=FINE):
    p=json.loads(wire(samples,bounds,channel,epoch,end,unit))
    p["aggregationTemporality"]=2
    return canonical(p)
