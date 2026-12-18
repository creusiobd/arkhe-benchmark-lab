"""Versioned benchmark evidence contract. No runtime mitigation authority."""
from __future__ import annotations

from dataclasses import asdict, dataclass
import json
from math import isfinite
from typing import Any, Literal, TypedDict

import numpy as np
from scipy import stats

from arkhe_detector import ArkheTrajectoryEngine
from traditional_monitor import TraditionalSREMonitor

SCIENTIFIC_CONTRACT = "decision-replay-v1"
TARGET_MINUTES = 5.0
ALPHA = 0.05


class Observation(TypedDict):
    round: int
    index: int
    elapsed_ns: int
    snapshot: dict[str, Any]


class Decisions(TypedDict):
    round: int
    index: int
    arkhe: dict[str, Any] | None
    traditional: dict[str, Any] | None


@dataclass(frozen=True)
class RoundResult:
    round: int
    observation_count: int
    missing_observations: int
    observation_end_ns: int
    arkhe_alert_ns: int | None
    traditional_alert_ns: int | None
    status: Literal["OBSERVED", "CENSORED", "INCOMPLETE"]
    delta_t_minutes: float | None
    technical_attempt_proxy: int
    modeled_attempt_floor: int
    direct_margin_loss_brl: float
    total_gmv_loss_brl: float


def integer(value: Any, name: str, minimum: int = 0) -> int:
    if type(value) is not int or value < minimum:
        raise ValueError(f"invalid_{name}")
    return value


def finite_number(value: Any, name: str) -> float:
    if type(value) not in (int, float) or not isfinite(value):
        raise ValueError(f"invalid_{name}")
    return float(value)


def normalize(value: Any) -> Any:
    """Only JSON domain, converting numpy scalars emitted by existing detectors."""
    if isinstance(value, np.generic):
        return normalize(value.item())
    if isinstance(value, dict):
        return {k: normalize(v) for k, v in value.items()}
    if isinstance(value, (tuple, list)):
        return [normalize(v) for v in value]
    if type(value) is float and not isfinite(value):
        raise ValueError("nonfinite_decision")
    if value is None or type(value) in (str, int, float, bool):
        return value
    raise ValueError("non_json_decision")


class DecisionReplay:
    """Fresh detector instances; first-alert semantics exactly match benchmark."""
    def __init__(self) -> None:
        self.arkhe = ArkheTrajectoryEngine()
        self.traditional = TraditionalSREMonitor(sustained_checks_required=2)
        self.arkhe_alert_ns: int | None = None
        self.traditional_alert_ns: int | None = None

    def evaluate(self, observation: Observation) -> Decisions:
        snapshot = observation["snapshot"]
        self.arkhe.add_snapshot(snapshot)
        arkhe = None
        traditional = None
        if self.arkhe_alert_ns is None:
            arkhe = normalize(asdict(self.arkhe.evaluate()))
            if arkhe["triggered"]:
                self.arkhe_alert_ns = observation["elapsed_ns"]
        if self.traditional_alert_ns is None:
            traditional = normalize(asdict(self.traditional.evaluate(snapshot)))
            if traditional["triggered"]:
                self.traditional_alert_ns = observation["elapsed_ns"]
        return {"round": observation["round"], "index": observation["index"],
                "arkhe": arkhe, "traditional": traditional}


def derive_round(number: int, trace: list[dict[str, Any]], time_scale: float) -> RoundResult:
    """Verify complete observation/decision pairs and independently replay decisions."""
    replay = DecisionReplay()
    index = good = missing = 0
    last_elapsed = -1
    last_snapshot: dict[str, Any] | None = None
    pending: Decisions | None = None
    end = None
    controls: list[str] = []
    for record in trace:
        event, payload = record["event"], record["payload"]
        if payload["round"] != number or end is not None:
            raise ValueError("invalid_trace_round_or_end")
        if pending is not None and event != "DECISION_EVALUATED":
            raise ValueError("missing_decision")
        if event in ("OBSERVATION_CAPTURED", "OBSERVATION_FAILED"):
            index += 1
            elapsed = integer(payload["elapsed_ns"], "elapsed")
            if payload["index"] != index or elapsed < last_elapsed:
                raise ValueError("observation_order_mismatch")
            if replay.traditional_alert_ns is not None:
                raise ValueError("observation_after_stop")
            last_elapsed = elapsed
            if event == "OBSERVATION_FAILED":
                if not isinstance(payload.get("error_type"), str) or not payload["error_type"]:
                    raise ValueError("invalid_observation_failure")
                missing += 1
                continue
            snap = payload["snapshot"]
            finite_number(snap["timestamp"], "snapshot_timestamp")
            # Evidence is exactly the input accepted by the detectors.
            last_snapshot = snap
            good += 1
            pending = replay.evaluate(payload)
        elif event == "CONTROL_APPLIED":
            phase = payload["phase"]
            elapsed = integer(payload["elapsed_ns"], "control_elapsed")
            expected = {"drift": (255, 20, 120), "rupture": (420, 30, 360)}.get(phase)
            if (expected is None or phase in controls or (phase == "rupture" and controls != ["drift"])
                    or (payload["latency_ms"], payload["jitter_ms"]) != expected[:2]
                    or elapsed < last_elapsed or elapsed < expected[2] / time_scale * 1e9):
                raise ValueError("invalid_control_provenance")
            controls.append(phase)
            last_elapsed = elapsed
        elif event == "DECISION_EVALUATED":
            if pending is None or json.dumps(normalize(payload), sort_keys=True, allow_nan=False) != json.dumps(pending, sort_keys=True, allow_nan=False):
                raise ValueError("decision_replay_mismatch")
            pending = None
        elif event == "OBSERVATION_ENDED":
            end = integer(payload["elapsed_ns"], "end")
            if end < last_elapsed or payload["observation_count"] != index:
                raise ValueError("observation_end_mismatch")
            reason = payload["reason"]
            if reason not in ("traditional_alert", "time_limit"):
                raise ValueError("invalid_end_reason")
            if (reason == "traditional_alert") != (replay.traditional_alert_ns is not None):
                raise ValueError("end_reason_mismatch")
            if reason == "time_limit":
                limit = 360.0 / time_scale + 90.0 / max(0.5, time_scale / 10.0)
                if end <= limit * 1e9:
                    raise ValueError("premature_time_limit")
        else:
            raise ValueError("unexpected_trace_event")
    if end is None or pending is not None or good == 0 or last_snapshot is None:
        raise ValueError("incomplete_decision_trace")
    a, b = replay.arkhe_alert_ns, replay.traditional_alert_ns
    status = "INCOMPLETE" if missing else ("OBSERVED" if a is not None and b is not None else "CENSORED")
    delta = (b-a)/1e9*time_scale/60 if status == "OBSERVED" else None
    outcomes = last_snapshot["outcomes"]
    proxy = integer(outcomes["technical_timeouts"], "timeouts") + integer(outcomes["pool_exhaustion_errors"], "exhaustions")
    # Preserve historical COI assumptions, explicitly label proxy and floor.
    # This is not observed unique lost sales or counterfactual protection.
    modeled = max(10, proxy)
    return RoundResult(number, good, missing, end, a, b, status, delta, proxy,
                       modeled, round(modeled * 180.0 * .025, 2), round(modeled * 180.0, 2))


def derive_summary(records: list[dict[str, Any]]) -> dict[str, Any]:
    metadata = records[0]["payload"]
    if metadata.get("scientific_contract") != SCIENTIFIC_CONTRACT:
        raise ValueError("missing_scientific_contract")
    scale = finite_number(metadata["time_scale"], "time_scale")
    if scale <= 0:
        raise ValueError("invalid_time_scale")
    expected = integer(metadata["expected_rounds"], "round_count", 1)
    results = []
    for number in range(1, expected+1):
        trace = [r for r in records if r["event"] in TRACE_EVENTS and r["payload"]["round"] == number]
        results.append(derive_round(number, trace, scale))
    values = [r.delta_t_minutes for r in results if r.delta_t_minutes is not None]
    complete = len(values) == expected
    p = None
    if complete and len(values) >= 2 and float(np.std(values)) > 0:
        test = stats.ttest_1samp(values, popmean=TARGET_MINUTES, alternative="greater")
        if isfinite(float(test.pvalue)):
            p = float(format(float(test.pvalue), ".14g"))
    status = "INCONCLUSIVE" if p is None else ("SUPPORTED" if p < ALPHA else "NOT_SUPPORTED")
    return {
        "scientific_contract": SCIENTIFIC_CONTRACT, "rounds_count": expected,
        "observed_rounds": len(values), "censored_rounds": sum(r.status == "CENSORED" for r in results),
        "incomplete_rounds": sum(r.status == "INCOMPLETE" for r in results),
        "hypothesis_status": status, "hypothesis_confirmed": status == "SUPPORTED",
        "p_value": p, "target_minutes": TARGET_MINUTES, "alpha": ALPHA,
        "mean_delta_t_minutes": round(float(np.mean(values)), 2) if values else None,
        "median_delta_t_minutes": round(float(np.median(values)), 2) if values else None,
        "std_delta_t_minutes": round(float(np.std(values)), 2) if values else None,
        "min_delta_t_minutes": round(min(values), 2) if values else None,
        "max_delta_t_minutes": round(max(values), 2) if values else None,
        "coi_basis": "synthetic_attempt_proxy_at_last_observation_with_floor_10_not_unique_or_avoided_loss",
        "rounds": [asdict(r) | {"delta_t_minutes": round(r.delta_t_minutes, 2) if r.delta_t_minutes is not None else None}
                   for r in results],
    }


TRACE_EVENTS = {"OBSERVATION_CAPTURED", "OBSERVATION_FAILED", "DECISION_EVALUATED", "OBSERVATION_ENDED", "CONTROL_APPLIED"}
