"""Lab-only, opt-in wall-time observer over unchanged cognitive functions.

CPython current-thread profiling; not an SDK API, exporter, or authority.
Only code identities, call/return and monotonic readings are retained.
"""
from dataclasses import dataclass
import sys
from time import perf_counter_ns

from arkhe_trajectory.present import evaluate_present
from arkhe_trajectory.history import evaluate_history
from arkhe_trajectory.recovery import evaluate_recovery
from arkhe_trajectory.temporal import compose, evaluate_temporal

MAX_SAMPLES = 4096
MAX_DEPTH = 8


@dataclass(frozen=True)
class Sample:
    stage: str
    scope: str
    outcome: str
    duration_ns: int


@dataclass(frozen=True)
class Observation:
    route: str
    status: str
    roots_started: int
    stages_started: int
    dropped: int
    samples: tuple
    # Counts only callbacks observed, not work after a failed observer.


class CognitiveObserver:
    """One-shot, synchronous observer. Do not share across threads or await.

    root is the original entry function (evaluate_temporal or assess_sealed).
    run may enclose an engine/journal call that invokes the root.
    Candidate outputs/exceptions are never wrapped or replaced.
    """

    def __init__(self, *, route="direct", root=evaluate_temporal, enabled=False,
                 max_samples=MAX_SAMPLES):
        if route not in ("direct", "sealed"):
            raise ValueError("unknown observation route")
        if type(enabled) is not bool or type(max_samples) is not int or not 1 <= max_samples <= MAX_SAMPLES:
            raise ValueError("invalid observation configuration")
        if route == "direct" and root is not evaluate_temporal:
            raise ValueError("invalid direct root")
        if route == "sealed" and (getattr(root, "__name__", None) != "assess_sealed"
                                  or getattr(root, "__module__", None) != "sealed_temporal"):
            raise ValueError("invalid sealed root")
        self._route = route
        self._enabled = enabled
        self._limit = max_samples
        self._codes = {f.__code__: name for f, name in (
            (root, "diagnostic"),
            (evaluate_present, "present"), (evaluate_history, "history"),
            (evaluate_recovery, "recovery"), (compose, "compose"),
        )}
        self._root = root.__code__
        self._stack = []
        self._samples = []
        self._started = self._roots = 0
        self._status = "not_run"
        self._used = False
        self._hook = self._observe

    def _fail(self, status):
        self._status = status
        self._stack.clear()

    def _observe(self, frame, event, arg):
        if self._status not in ("collecting", "overflow"):
            return
        try:
            code = frame.f_code
            stage = self._codes.get(code)
            if stage is None:
                return
            if event == "call":
                if code is self._root:
                    self._roots += 1
                elif not self._stack:
                    return
                self._started += 1
                if len(self._stack) >= MAX_DEPTH:
                    self._fail("depth_limit")
                    return
                scope = "root" if len(self._stack) <= 1 else "nested"
                self._stack.append((id(frame), stage, scope, perf_counter_ns()))
            elif event == "return" and self._stack:
                fid, expected, scope, start = self._stack[-1]
                if fid != id(frame) or expected != stage:
                    self._fail("unbalanced")
                    return
                self._stack.pop()
                finish = perf_counter_ns()
                if finish < start:
                    self._fail("clock_invalid")
                    return
                if len(self._samples) < self._limit:
                    # These cognitive functions return typed objects, never None
                    # on success. Profile return(None) can mean an exceptional exit.
                    outcome = "no_result" if arg is None else "ok"
                    self._samples.append(Sample(stage, scope, outcome, finish - start))
                else:
                    self._status = "overflow"
        except Exception:
            # A telemetry failure must not escape into the domain call. No
            # exception text, frames, input data or result content are retained.
            self._fail("observer_error")

    def run(self, call, /, *args, **kwargs):
        if self._used:
            raise RuntimeError("observer instances are one-shot")
        self._used = True
        if not self._enabled:
            self._status = "disabled"
            return call(*args, **kwargs)
        if sys.getprofile() is not None:
            self._status = "blocked_existing_profiler"
            return call(*args, **kwargs)
        self._status = "collecting"
        try:
            sys.setprofile(self._hook)
        except Exception:
            # The standard CPython setter may be denied by an audit hook. If
            # installation failed, don't execute the call twice.
            self._status = "install_failed"
            return call(*args, **kwargs)
        try:
            return call(*args, **kwargs)
        finally:
            # Don't overwrite a hook installed by somebody else.
            if sys.getprofile() is self._hook:
                # Removal is expected to succeed in the approved offline host.
                # If the host denies it, disable our callback and report loss.
                try:
                    sys.setprofile(None)
                except Exception:
                    self._fail("detach_failed")
            else:
                self._fail("hook_displaced")
            if self._stack:
                self._fail("unbalanced")
            if self._status == "collecting":
                self._status = "complete" if self._roots else "no_root"

    def report(self):
        # Not a runtime series or a domain object. Missing samples remain
        # explicit; no percentile is emitted from an incomplete population.
        return Observation(self._route, self._status, self._roots,
                           self._started, self._started - len(self._samples),
                           tuple(self._samples))
