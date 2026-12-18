"""Lab-only experiment invariants; independent of HTTP and the detector."""
import asyncio
import hashlib
import random
from collections import Counter
from dataclasses import dataclass

MAX_ERROR_RECORDS = 4096


class AdaptivePoolSemaphore:
    """Every acquisition is released into the exact semaphore generation."""
    def __init__(self, initial_capacity=30):
        self._capacity = initial_capacity
        self._sem = asyncio.Semaphore(initial_capacity)
        self.generation = 0

    @property
    def capacity(self):
        return self._capacity

    @property
    def available_slots(self):
        return max(0, self._sem._value)

    async def acquire(self):
        sem = self._sem
        await sem.acquire()
        return sem

    def release(self, lease):
        lease.release()

    def scale_to(self, new_capacity):
        diff = new_capacity - self._capacity
        if diff > 0:
            for _ in range(diff):
                self._sem.release()
            self._capacity = new_capacity

    def reset_capacity(self, capacity=30):
        self._capacity = capacity
        self._sem = asyncio.Semaphore(capacity)
        self.generation += 1


@dataclass(frozen=True)
class Attempt:
    generation: int
    ordinal: int
    phase: str
    identity_digest: str


class ExperimentLedger:
    def __init__(self):
        self.generation = 0
        self.reset(None)

    def reset(self, seed):
        if getattr(self, "active", {}):
            raise RuntimeError("active_attempts")
        self.generation += 1
        self.seed = seed
        self.admitted = 0
        self.active = {}
        self.results = Counter()
        self.phases = Counter()
        self.errors = []
        self.error_records_dropped = 0

    def begin(self, phase, identity):
        self.admitted += 1
        ticket = Attempt(self.generation, self.admitted, phase,
                         hashlib.sha256(identity.encode()).hexdigest())
        self.active[ticket.ordinal] = ticket
        return ticket

    def end(self, ticket, outcome, reason, phase):
        if self.active.get(ticket.ordinal) is not ticket:
            raise RuntimeError("invalid_or_duplicate_terminal")
        del self.active[ticket.ordinal]
        self.results[outcome] += 1
        self.phases[(ticket.phase, outcome)] += 1
        if outcome in ("technical_error", "unknown"):
            if len(self.errors) < MAX_ERROR_RECORDS:
                self.errors.append(dict(generation=ticket.generation, ordinal=ticket.ordinal,
                                        attempt_digest=ticket.identity_digest,
                                        admitted_phase=ticket.phase, terminal_phase=phase,
                                        outcome=outcome, reason=reason))
            else:
                self.error_records_dropped += 1

    def snapshot(self):
        return dict(generation=self.generation, seed=self.seed, admitted=self.admitted,
                    active=len(self.active), terminal=sum(self.results.values()),
                    outcomes={k: self.results[k] for k in
                              ("approved", "business_declined", "technical_error", "unknown")},
                    by_admission_phase={phase: {k: self.phases[(phase, k)] for k in
                        ("approved", "business_declined", "technical_error", "unknown")}
                        for phase in sorted({p for p, _ in self.phases})},
                    errors=list(self.errors), error_records_dropped=self.error_records_dropped)


def attempt_rng(seed, identity, stream):
    """Stable independent random stream per synthetic attempt and stage."""
    material = f"{seed}:{identity}:{stream}".encode()
    return random.Random(int.from_bytes(hashlib.sha256(material).digest(), "big"))
