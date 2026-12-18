"""Immutable stochastic primary offers; absolute monotonic replay, no runtime authority."""
from __future__ import annotations
import asyncio
from dataclasses import dataclass, asdict
import hashlib
import json
import random
from time import monotonic_ns
from typing import Any

TPS = 120.0
NOMINAL_NS = 2_000_000_000
DRIFT_NS = 5_000_000_000
MAX_SLIP_NS = 50_000_000  # preregistered validity bound, not an SLA
MAX_BOUNDARY_NS = 50_000_000


def canonical(obj: Any) -> bytes:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def sha(obj: Any) -> str:
    return hashlib.sha256(canonical(obj)).hexdigest()


@dataclass(frozen=True)
class Offer:
    index: int
    offset_ns: int
    phase: str
    token: str
    amount_cents: int

    def payload(self):
        return {"card_token": self.token, "amount_cents": self.amount_cents}


@dataclass(frozen=True)
class WorkloadManifest:
    seed: int
    offers: tuple[Offer, ...]

    def body(self):
        return {"schema": 1, "seed": self.seed, "target_tps": TPS,
                "nominal_ns": NOMINAL_NS, "drift_ns": DRIFT_NS,
                "offers": [asdict(o) for o in self.offers]}

    def document(self):
        body = self.body()
        return {"body": body, "sha256": sha(body)}


def generate(seed: int) -> WorkloadManifest:
    arrivals, payloads = random.Random(seed), random.Random(seed ^ 0xA51)
    result = []
    offset = 0
    while offset < NOMINAL_NS + DRIFT_NS:
        gap = arrivals.expovariate(TPS)
        result.append(Offer(len(result), offset, "nominal" if offset < NOMINAL_NS else "drift",
                            f"tok_{payloads.randint(1000,9999)}_4242",
                            payloads.choice([4900, 12000, 18900, 35000])))
        offset += max(1, round(gap * 1e9))
    return WorkloadManifest(seed, tuple(result))


def validate_document(doc):
    body = doc["body"]
    if sha(body) != doc["sha256"]:
        raise ValueError("manifest_digest_mismatch")
    generated = generate(body["seed"])
    if generated.document() != doc:
        raise ValueError("manifest_not_canonical_or_wrong_protocol")
    return generated


async def sleep_until(target_ns):
    remaining = (target_ns - monotonic_ns()) / 1e9
    if remaining > 0:
        await asyncio.sleep(remaining)


class AttemptObserver:
    """Records actual HTTP dispatches, not just producer intent."""
    def __init__(self, client, records):
        self.client, self.records = client, records

    async def post(self, url, *, json, headers):
        row = {"transaction_id": headers["x-transaction-id"], "attempt_id": headers["x-attempt-id"],
               "payload": dict(json), "sent_ns": monotonic_ns()}
        self.records.append(row)
        try:
            response = await self.client.post(url, json=json, headers=headers)
            row["status"] = response.status_code
            return response
        except BaseException as exc:
            row["exception"] = type(exc).__name__
            raise
        finally:
            row["finished_ns"] = monotonic_ns()


def exposure(manifest, records, nominal_start, drift_start, drift_requested, end_ns):
    """Recompute manifest match from actual first HTTP dispatches; retry outcomes are not forced."""
    expected = {f"gate_{manifest.seed}_{o.index}_1": o for o in manifest.offers}
    actual = {}
    ids = set()
    attempts_by_tx = {}
    expected_tx = {key[:-2]: offer for key, offer in expected.items()}
    failures = []
    for row in records:
        ident = row["attempt_id"]
        if ident in ids:
            failures.append("duplicate_attempt")
        ids.add(ident)
        tx = row["transaction_id"]
        offer = expected_tx.get(tx)
        if offer is None or ident not in {f"{tx}_{i}" for i in (1, 2, 3)}:
            failures.append("unexpected_attempt_identity")
        else:
            attempts_by_tx.setdefault(tx, []).append(int(ident[-1]))
            if row["payload"] != offer.payload():
                failures.append("attempt_payload_mismatch")
        if ident.endswith("_1"):
            actual[ident] = row
    if any(sorted(numbers) != list(range(1, len(numbers)+1)) for numbers in attempts_by_tx.values()):
        failures.append("attempt_sequence_gap")
    if set(actual) != set(expected):
        failures.append("primary_identity_mismatch")
    slips, primary = [], []
    for ident, offer in expected.items():
        row = actual.get(ident)
        if row is None:
            continue
        if row["payload"] != offer.payload() or row["transaction_id"] != ident[:-2]:
            failures.append("primary_payload_mismatch")
        phase_start = nominal_start if offer.phase == "nominal" else drift_start
        phase_offset = offer.offset_ns if offer.phase == "nominal" else offer.offset_ns - NOMINAL_NS
        if phase_start is None:
            failures.append("missing_phase_start")
            continue
        slip = row["sent_ns"] - phase_start - phase_offset
        slips.append(slip)
        phase_end = drift_requested if offer.phase == "nominal" else end_ns
        if phase_end is None or not phase_start <= row["sent_ns"] <= phase_end:
            failures.append("primary_outside_phase")
        if not 0 <= slip <= MAX_SLIP_NS:
            failures.append("primary_dispatch_slip")
        primary.append({**asdict(offer), "token": row["payload"].get("card_token"),
                        "amount_cents": row["payload"].get("amount_cents")})
    boundary = None if drift_start is None else drift_start - nominal_start - NOMINAL_NS
    if boundary is None or not 0 <= boundary <= MAX_BOUNDARY_NS:
        failures.append("drift_boundary_slip")
    if end_ns is None or drift_start is None or not 0 <= end_ns - drift_start - DRIFT_NS <= MAX_SLIP_NS:
        failures.append("drift_horizon_slip")
    return {"failures": sorted(set(failures)), "expected": len(expected), "observed": len(actual),
            "nominal_expected": sum(o.phase == "nominal" for o in manifest.offers),
            "nominal_observed": sum(expected[k].phase == "nominal" for k in actual if k in expected),
            "observed_sha256": sha({**manifest.body(), "offers": primary}),
            "max_dispatch_slip_ms": max(slips, default=0)/1e6,
            "boundary_slip_ms": boundary/1e6 if boundary is not None else None,
            "horizon_slip_ms": (end_ns-drift_start-DRIFT_NS)/1e6 if end_ns is not None and drift_start is not None else None}
