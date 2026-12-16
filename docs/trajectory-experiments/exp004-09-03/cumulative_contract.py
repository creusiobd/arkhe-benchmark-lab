"""EXP-004.09.03: bounded in-memory CUMULATIVE -> DELTA for a synthetic sidecar."""
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
import json
import sys

ROOT=Path(__file__).resolve().parent
PREV=ROOT.parent/"exp004-09-02"
if not PREV.exists(): PREV=ROOT.parent/"trajectory_sdk_exp004_09_02"
sys.path.insert(0,str(PREV))
from histogram_contract import (HistogramContract,HistogramError,MAX_BYTES,MAX_COUNT,MAX_BOUND_MS,
                                UNIT_FACTOR,SHARDS,METRIC,integer,ms,parse,require,canonical,sha,nano,unique,no_constant)
from adapter import CHANNELS,payload
from contract import SOURCE,RATIOS

COUNTER_KEYS=("arrival_count","attempt_count","resolved_attempt_count","retry_count","timeout_count","terminal_count","technical_failure_count")
COUNTER_SOURCE="channel-counters"
WINDOW=timedelta(seconds=10)
GAUGE_KEYS={"bucket_duration_s","bucket_complete","queue_lag","worker_occupancy","occupancy_coverage"}

@dataclass(frozen=True)
class Point:
    epoch: datetime
    end: datetime
    values: tuple
    bounds: tuple
    total: int | None
    raw_sha: str

@dataclass(frozen=True)
class Result:
    status: str
    reason: str
    raw_sha256: str | None
    previous_sha256: str | None = None
    values: tuple | None = None
    bounds: tuple = ()
    sum_ms: int | None = None

    def to_dict(self):
        # Keep full deltas available to projection; evidence uses digest rather than 2501 bins per row.
        return dict(status=self.status,reason=self.reason,raw_sha256=self.raw_sha256,
                    previous_sha256=self.previous_sha256,
                    delta_sha256=sha(canonical([self.values,self.bounds,self.sum_ms])) if self.values is not None else None)

def load(raw):
    require(type(raw) is bytes and 0<len(raw)<=MAX_BYTES,"cumulative_size")
    try:
        return json.loads(raw.decode("utf-8"),object_pairs_hook=unique,parse_constant=no_constant,parse_float=Decimal)
    except (ValueError,RecursionError):
        raise HistogramError("invalid_cumulative_json") from None

def valid_time(t):
    return isinstance(t,datetime) and t.tzinfo is not None and t.utcoffset()==timedelta(0) and t.microsecond==0 and t.second%10==0

def counter_point(raw,channel,epoch,end):
    p=load(raw)
    require(type(p) is dict and set(p)=={"channel","aggregationTemporality","isMonotonic","startTimeUnixNano","timeUnixNano","counts"},"counter_schema")
    require(p["channel"]==channel and type(p["aggregationTemporality"]) is int and p["aggregationTemporality"]==2 and p["isMonotonic"] is True,"cumulative_monotonic_required")
    require(p["startTimeUnixNano"]==nano(epoch) and p["timeUnixNano"]==nano(end),"counter_time")
    c=p["counts"]
    require(type(c) is dict and set(c)==set(COUNTER_KEYS),"counter_fields")
    return Point(epoch,end,tuple(integer(c[k],MAX_COUNT,"counter_value") for k in COUNTER_KEYS),(),None,sha(raw))

def histogram_point(raw,source,channel,epoch,end):
    p=load(raw)
    require(type(p) is dict and type(p.get("aggregationTemporality")) is int and p["aggregationTemporality"]==2,"cumulative_histogram_required")
    unit=p.get("unit")
    require(type(unit) is str and unit in UNIT_FACTOR,"histogram_unit")
    d=p.get("dataPoint")
    require(type(d) is dict and type(d.get("explicitBounds")) is list,"histogram_shape")
    # Normalize exact decimal fields before reuse of .09.02 validation. All other wire fields preserved.
    d["explicitBounds"]=[ms(v,unit,MAX_BOUND_MS,"histogram_bound") for v in d["explicitBounds"]]
    if "sum" in d: d["sum"]=ms(d["sum"],unit,MAX_COUNT*MAX_BOUND_MS,"histogram_sum")
    p["unit"]="ms";p["aggregationTemporality"]=1
    dist=parse(canonical(p),source=source,channel=channel,start=epoch,end=end)
    return Point(epoch,end,dist.counts,dist.bounds,dist.sum_ms,sha(raw))

def delta_wire(channel,start,end,bounds,counts,total):
    dp=dict(startTimeUnixNano=nano(start),timeUnixNano=nano(end),count=str(sum(counts)),explicitBounds=list(bounds),bucketCounts=list(map(str,counts)))
    if total is not None:dp["sum"]=total
    return canonical(dict(metric=METRIC,channel=channel,unit="ms",aggregationTemporality=1,dataPoint=dp))

class CumulativeNormalizer:
    """Fixed identity space (4 channels x 3 streams). No persistence, no concurrency guarantee."""
    def __init__(self):
        self._state={}

    def accept(self,raw,*,source,channel,epoch,end,receipt):
        raw_sha=sha(raw) if type(raw) is bytes else None
        previous=None
        try:
            require(channel in CHANNELS and source in (COUNTER_SOURCE,*SHARDS),"unbound_stream")
            require(valid_time(epoch) and valid_time(end) and epoch<=end,"cumulative_time")
            require(isinstance(receipt,datetime) and receipt.utcoffset() is not None and timedelta(0)<=receipt-end<=timedelta(seconds=5),"receipt_time")
            key=(channel,source)
            previous=self._state.get(key)
            p=counter_point(raw,channel,epoch,end) if source==COUNTER_SOURCE else histogram_point(raw,source,channel,epoch,end)
            def result(status,reason,values=None,bounds=(),total=None):
                return Result(status,reason,raw_sha,previous.raw_sha if previous else None,values,bounds,total)
            if previous is None:
                self._state[key]=p
                return result("BASELINE","first_observation")
            if p.end<previous.end:
                return result("REJECTED","out_of_order")
            if p.end==previous.end:
                same=(p.epoch,p.values,p.bounds,p.total)==(previous.epoch,previous.values,previous.bounds,previous.total)
                return result("DUPLICATE" if same else "REJECTED","same_point" if same else "conflicting_point")
            if p.epoch!=previous.epoch:
                require(p.epoch>=previous.end,"overlapping_epoch")
                self._state[key]=p
                return result("BASELINE","epoch_reset")
            require(p.bounds==previous.bounds,"schema_changed_within_epoch")
            require(len(p.values)==len(previous.values),"shape_changed")
            values=tuple(a-b for a,b in zip(p.values,previous.values))
            require(all(x>=0 for x in values),"counter_or_bucket_regression")
            total=p.total-previous.total if p.total is not None and previous.total is not None else None
            require(total is None or total>=0,"sum_regression")
            # Validate the observed increment even across gaps; never deliver a gap aggregate as 10s.
            if source!=COUNTER_SOURCE:
                raw_delta=delta_wire(channel,previous.end,p.end,p.bounds,values,total)
                parse(raw_delta,source=source,channel=channel,start=previous.end,end=p.end)
            self._state[key]=p
            if p.end-previous.end!=WINDOW:
                return result("BASELINE","observation_gap")
            return result("DELTA","contiguous",values,p.bounds,total)
        except (ValueError,TypeError,KeyError,OverflowError,RecursionError) as e:
            return Result("REJECTED",str(e) if isinstance(e,HistogramError) else "invalid_cumulative_point",raw_sha,
                          previous.raw_sha if previous else None)

class WindowProjection:
    def __init__(self):
        self.normalizer=CumulativeNormalizer()
        self.histogram=HistogramContract()

    def ingest(self,gauges,*,channel,end,receipt,points):
        # Points are a host-owned mapping source -> (epoch, raw); absence means no observation.
        require(type(gauges) is dict and set(gauges)<=GAUGE_KEYS,"gauge_authority")
        require(type(points) is dict and set(points)<={COUNTER_SOURCE,*SHARDS},"projection_sources")
        results={}
        for source in (COUNTER_SOURCE,*SHARDS):
            if source not in points:
                results[source]=Result("MISSING","no_observation",None)
            else:
                epoch,raw=points[source]
                results[source]=self.normalizer.accept(raw,source=source,channel=channel,epoch=epoch,end=end,receipt=receipt)
        m=dict(gauges)
        counter=results[COUNTER_SOURCE]
        if counter.status=="DELTA":
            m.update(zip(COUNTER_KEYS,counter.values))
            for k,(num,den) in RATIOS.items():
                if m[den]:m[k]=m[num]/m[den]
        all_delta=all(r.status=="DELTA" for r in results.values())
        if all_delta:
            shards=[(s,delta_wire(channel,end-WINDOW,end,results[s].bounds,results[s].values,results[s].sum_ms)) for s in SHARDS]
            admission,event=self.histogram.admit(m,channel=channel,start=end-WINDOW,end=end,receipt=receipt,shards=shards)
        else:
            a=self.histogram.core.admit(canonical(payload(channel,end,m)),source=SOURCE,receipt=receipt)
            admission=a.to_dict()
            # No histogram scalar or fabricated count from discontinuities.
            if admission["quality"]!="REJECTED":admission["quality"]="PARTIAL"
            event=a.event
        return dict(streams={k:r.to_dict() for k,r in results.items()},admission=admission),event
