"""EXP-004.09.01: bounded, synthetic canonical admission; not production OTLP."""
from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import json
import math
from pathlib import Path

from adapter import MAX_BYTES, UNITS, canonical, event, nano, parse
from arkhe_trajectory import JourneyConfig, TemporalPolicy

ROOT = Path(__file__).resolve().parent
VERSION = "1.0"
SOURCE = "synthetic-window-lab"
COUNTS = ("terminal_count", "resolved_attempt_count", "timeout_count",
          "technical_failure_count", "queue_lag", "attempt_count", "retry_count", "arrival_count")
RATIOS = {
    "timeout_rate": ("timeout_count", "resolved_attempt_count"),
    "technical_decline_rate": ("technical_failure_count", "terminal_count"),
    "retry_rate": ("retry_count", "attempt_count"),
    "internal_work_per_arrival": ("attempt_count", "arrival_count"),
}
FRACTIONS = ("timeout_rate", "technical_decline_rate", "retry_rate", "worker_occupancy", "occupancy_coverage")

def sha(raw):
    return hashlib.sha256(raw).hexdigest()

def unique(pairs):
    result = {}
    for k, v in pairs:
        if k in result:
            raise ValueError("duplicate")
        result[k] = v
    return result

def no_constant(value):
    raise ValueError("nonfinite")

@dataclass(frozen=True)
class Admission:
    quality: str
    reasons: tuple
    provenance: dict
    event: object = None

    def to_dict(self):
        return dict(quality=self.quality, reasons=list(self.reasons), provenance=self.provenance,
                    event_id=None if self.event is None else self.event.event_id)

class CanonicalContract:
    """A host supplies the source binding and trusted receipt; payload cannot supply them."""
    def __init__(self):
        cfg = (ROOT / "cards-channel-present.json").read_bytes()
        pol = (ROOT / "cards-temporal-policy.json").read_bytes()
        self.cfg = JourneyConfig.from_dict(json.loads(cfg))
        self.policy = TemporalPolicy.from_dict(json.loads(pol))
        self.config_sha = sha(cfg)
        self.policy_sha = sha(pol)

    def admit(self, raw: bytes, *, source: str, receipt: datetime):
        # These are caller-contract errors, not malformed telemetry.
        if type(raw) is not bytes or not isinstance(receipt, datetime) or receipt.utcoffset() is None:
            raise TypeError("bytes and timezone-aware host receipt required")
        receipt = receipt.astimezone(timezone.utc)
        p = dict(contract_version=VERSION, raw_sha256=sha(raw), raw_size=len(raw),
                 receipt=receipt.isoformat(), source=source, source_authenticated=False,
                 config_sha256=self.config_sha, policy_sha256=self.policy_sha)
        def reject(reason):
            return Admission("REJECTED", (reason,), p)
        if source != SOURCE:
            return reject("unbound_source")
        if not 0 < len(raw) <= MAX_BYTES:
            return reject("payload_size")
        try:
            data = json.loads(raw.decode("utf-8"), object_pairs_hook=unique, parse_constant=no_constant)
        except (ValueError, RecursionError):
            return reject("invalid_json")
        try:
            channel, t, m = parse(data)
            # The previous adapter compared flags by equality; a bool is not a flag integer.
            for metric in data["resourceMetrics"][0]["scopeMetrics"][0]["metrics"]:
                dp = metric["gauge"]["dataPoints"][0]
                if "flags" in dp and type(dp["flags"]) is not int:
                    return reject("invalid_flags")
        except (ValueError, KeyError, TypeError, OverflowError, RecursionError):
            return reject("invalid_wire_contract")
        p.update(channel=channel, window_end=t.isoformat(),
                 semantic_sha256=sha(canonical([VERSION, source, self.config_sha, self.policy_sha, channel, nano(t), m])))
        lag = (receipt - t).total_seconds()
        if lag < 0:
            return reject("future_timestamp")
        if lag > self.cfg.max_lateness_seconds:
            return reject("late_beyond_policy")
        for k in COUNTS:
            if k in m and int(m[k]) != m[k]:
                return reject("fractional_count:" + k)
        for k in FRACTIONS:
            if k in m and m[k] > 1:
                return reject("fraction_out_of_range:" + k)
        reasons = []
        if lag:
            reasons.append("late_within_policy")
        if m["bucket_complete"] != 1:
            reasons.append("incomplete_bucket")
        for k in sorted(set(UNITS) - set(m)):
            reasons.append("missing:" + k)
        for k, (num, den) in RATIOS.items():
            if num in m and den in m:
                if k != "internal_work_per_arrival" and m[num] > m[den]:
                    return reject("numerator_exceeds_denominator:" + k)
                if k in m and (m[den] == 0 or not math.isclose(m[k], m[num] / m[den], rel_tol=1e-9, abs_tol=1e-12)):
                    return reject("ratio_inconsistent:" + k)
            elif k in m:
                reasons.append("missing_support:" + k)
        for rule in self.policy.present.rules:
            if rule.support_metric and rule.support_metric in m and m[rule.support_metric] < rule.minimum_samples:
                reasons.append("insufficient_samples:" + rule.metric)
        if m.get("occupancy_coverage") != 1:
            reasons.append("incomplete_occupancy_coverage")
        if m.get("arrival_count", 0) < self.policy.recovery.minimum_load:
            reasons.append("insufficient_recovery_load")
        # Never fill, round, repair or silently remove a metric. Core handles partial evidence.
        return Admission("PARTIAL" if reasons else "COMPLETE", tuple(sorted(set(reasons))), p,
                         event(self.cfg, channel, t, m, receipt))
