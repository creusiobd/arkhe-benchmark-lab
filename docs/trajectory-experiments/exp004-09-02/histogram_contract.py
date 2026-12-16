"""EXP-004.09.02: bounded explicit DELTA histogram sidecar, integer-ms domain."""
import json
from dataclasses import dataclass
from decimal import Decimal
from fractions import Fraction
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parent
PREV = ROOT.parent / "exp004-09-01"
if not PREV.exists():
    PREV = ROOT.parent / "trajectory_sdk_exp004_09_01"
sys.path.insert(0, str(PREV))
from contract import CanonicalContract, SOURCE, sha, unique, no_constant
from adapter import canonical, nano, payload

METRIC = "arkhe.channel.authorization_duration"
SHARDS = ("shard-a", "shard-b")
MAX_BYTES = 65536
MAX_BOUNDS = 4096
MAX_COUNT = 1_000_000
MAX_BOUND_MS = 100_000
UNIT_FACTOR = {"s": 1000, "ms": 1, "us": Fraction(1, 1000)}

class HistogramError(ValueError):
    pass

def require(ok, reason):
    if not ok:
        raise HistogramError(reason)

def integer(v, maximum, reason):
    # OTLP-style unsigned integer strings, no bools or fractional counts.
    require(type(v) is str and 0 < len(v) <= 16 and v.isascii() and v.isdigit(), reason)
    n = int(v)
    require(n <= maximum, reason)
    return n

def ms(value, unit, maximum, reason):
    require(type(value) in (int, Decimal), reason)
    d = Decimal(value)
    require(d.is_finite() and -12 <= d.as_tuple().exponent <= 12 and 0 <= d <= 10**14, reason)
    f = Fraction(d) * UNIT_FACTOR[unit]
    require(f.denominator == 1 and 0 <= f <= maximum, reason)
    return int(f)

@dataclass(frozen=True)
class Distribution:
    source: str
    bounds: tuple
    counts: tuple
    count: int
    raw_sha256: str
    sum_ms: int | None

def parse(raw, *, source, channel, start, end):
    require(source in SHARDS, "unbound_shard")
    require(type(raw) is bytes and 0 < len(raw) <= MAX_BYTES, "histogram_size")
    try:
        p = json.loads(raw.decode("utf-8"), object_pairs_hook=unique, parse_constant=no_constant, parse_float=Decimal)
    except (ValueError, RecursionError):
        raise HistogramError("invalid_histogram_json") from None
    require(type(p) is dict and set(p) == {"metric","channel","unit","aggregationTemporality","dataPoint"}, "histogram_schema")
    require(p["metric"] == METRIC and p["channel"] == channel, "histogram_identity")
    require(type(p["aggregationTemporality"]) is int and p["aggregationTemporality"] == 1, "delta_required")
    unit = p["unit"]
    require(type(unit) is str and unit in UNIT_FACTOR, "histogram_unit")
    d = p["dataPoint"]
    fields = {"startTimeUnixNano","timeUnixNano","count","explicitBounds","bucketCounts"}
    require(type(d) is dict and fields <= set(d) <= fields | {"sum"}, "histogram_point_schema")
    require(d["startTimeUnixNano"] == nano(start) and d["timeUnixNano"] == nano(end), "histogram_window")
    b, c = d["explicitBounds"], d["bucketCounts"]
    require(type(b) is list and 1 <= len(b) <= MAX_BOUNDS and type(c) is list and len(c) == len(b)+1, "histogram_shape")
    bounds = tuple(ms(x, unit, MAX_BOUND_MS, "histogram_bound") for x in b)
    require(all(x < y for x, y in zip(bounds, bounds[1:])), "histogram_bounds_order")
    counts = tuple(integer(x, MAX_COUNT, "histogram_bucket_count") for x in c)
    n = integer(d["count"], MAX_COUNT, "histogram_count")
    require(sum(counts) == n, "histogram_count_mismatch")
    total = None
    if "sum" in d:
        total = ms(d["sum"], unit, MAX_COUNT * MAX_BOUND_MS, "histogram_sum")
        lower = (0,) + tuple(x+1 for x in bounds)
        require(total >= sum(a*v for a,v in zip(lower,counts)), "histogram_sum_inconsistent")
        if counts[-1] == 0:
            require(total <= sum(a*v for a,v in zip(bounds,counts)), "histogram_sum_inconsistent")
    return Distribution(source, bounds, counts, n, sha(raw), total)

def quantile(bounds, counts, percentile):
    """Nearest-rank interval, not interpolation. The final bucket has no finite upper bound."""
    require(type(percentile) is int and 1 <= percentile <= 100, "percentile")
    n = sum(counts)
    if not n:
        return None
    rank = (percentile*n+99)//100
    cumulative = 0
    for i,c in enumerate(counts):
        cumulative += c
        if cumulative >= rank:
            low = 0 if i == 0 else bounds[i-1]+1
            high = bounds[i] if i < len(bounds) else None
            return dict(rank=rank, lower_ms=low, upper_ms=high, exact_ms=low if low==high else None)
    raise AssertionError("unreachable")

def merge(parts):
    require(len(parts)==len(SHARDS) and {p.source for p in parts}==set(SHARDS), "shard_coverage")
    bounds = parts[0].bounds
    require(all(p.bounds==bounds for p in parts), "incompatible_bounds")
    counts = tuple(sum(x) for x in zip(*(p.counts for p in parts)))
    require(sum(counts)<=MAX_COUNT, "merged_count_limit")
    return bounds, counts

class HistogramContract:
    def __init__(self):
        self.core = CanonicalContract()

    def admit(self, gauge, *, channel, start, end, receipt, shards):
        """Host supplies binding, window and shard messages; this is not authenticated transport."""
        from datetime import timedelta
        try:
            require(end-start==timedelta(seconds=10), "window_duration")
            require(type(gauge) is dict and "p95_latency_ms" not in gauge and "p99_latency_ms" not in gauge, "dual_latency_authority")
            require(type(shards) is list and len(shards)==len(SHARDS), "shard_coverage")
            parts = [parse(raw,source=source,channel=channel,start=start,end=end) for source,raw in shards]
            bounds, counts = merge(parts)
            require(type(gauge.get("terminal_count")) is int and sum(counts)==gauge["terminal_count"], "terminal_histogram_mismatch")
            p95, p99 = (quantile(bounds,counts,p) for p in (95,99))
            m = dict(gauge)
            if p95 is not None and p95["exact_ms"] is not None:
                m["p95_latency_ms"] = p95["exact_ms"]
            a = self.core.admit(canonical(payload(channel,end,m)),source=SOURCE,receipt=receipt)
            reasons=list(a.reasons)
            if p95 is None: reasons.append("empty_distribution")
            elif p95["exact_ms"] is None: reasons.append("ambiguous_p95")
            quality=a.quality if a.quality=="REJECTED" else ("PARTIAL" if reasons else "COMPLETE")
            return dict(quality=quality,reasons=sorted(set(reasons)),p95=p95,p99=p99,
                        count=sum(counts),distribution_sha256=sha(canonical([bounds,counts])),
                        shards={p.source:p.raw_sha256 for p in parts},gauge_input_sha256=sha(canonical(gauge)),
                        core=a.to_dict()),a.event
        except (HistogramError, ValueError, TypeError, KeyError, OverflowError, RecursionError) as e:
            return dict(quality="REJECTED",reasons=[str(e) if isinstance(e,HistogramError) else "invalid_projection"],
                        raw_shard_sha256=[sha(item[1]) for item in shards
                            if type(item) in (tuple,list) and len(item)==2 and type(item[1]) is bytes]
                            if type(shards) is list else []),None
