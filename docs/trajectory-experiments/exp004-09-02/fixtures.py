"""Deterministic synthetic histogram producer; no production data."""
from bisect import bisect_left
from decimal import Decimal
from histogram_contract import METRIC, canonical, nano

COARSE = (0,50,100,150,200,250,450,600,1000,1500,2000,3000,5000)
FINE = tuple(range(0,2501))

def wire(samples,bounds,channel,start,end,unit="ms"):
    counts=[0]*(len(bounds)+1)
    for v in samples:
        counts[bisect_left(bounds,v)]+=1
    def conv(n):
        return n if unit=="ms" else n*1000 if unit=="us" else float(Decimal(n)/1000)
    return canonical(dict(metric=METRIC,channel=channel,unit=unit,aggregationTemporality=1,
        dataPoint=dict(startTimeUnixNano=nano(start),timeUnixNano=nano(end),count=str(len(samples)),
                       explicitBounds=[conv(x) for x in bounds],bucketCounts=list(map(str,counts)),sum=conv(sum(samples)))))
