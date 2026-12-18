"""One-shot, serial lab observer for a command and its explicit SQLite commit.

No receipt inspection, no writes or journal modification. Never use in production.
"""
from dataclasses import dataclass
import sqlite3
import sys
from time import perf_counter_ns
from types import BuiltinMethodType, FunctionType, MethodType


@dataclass(frozen=True)
class AdmissionReport:
    status: str
    command_outcome: str
    command_ns: int | None
    commit_calls: int
    commit_outcome: str | None
    commit_ns: int | None


class AdmissionObserver:
    """Call the supplied target once; observe just the designated connection.

    A complete zero-commit observation is not proof of replay or of no writes.
    Only explicit Connection.commit is measured, not autocommit or fsync.
    Supported targets: Python functions/methods using the frozen explicit
    commit path, or the exact connection's no-argument commit method.
    """
    def __init__(self, *, enabled=False, clock=perf_counter_ns):
        self._enabled = enabled
        self._clock = clock
        self._used = False
        self._report = AdmissionReport("not_run", "not_run", None, 0, None, None)

    def report(self):
        return self._report

    def run(self, call, /, *args, journal_db=None, **kwargs):
        if self._used:
            raise RuntimeError("observer_one_shot")
        self._used = True
        status = "disabled"
        outcome = "raised"
        starts = 0
        command_start = command_end = commit_start = commit_end = None
        commit_outcome = None
        last = None
        installed = False
        direct_commit = False

        def now():
            nonlocal last, status
            try:
                n = self._clock()
                if type(n) is not int or n < 0 or (last is not None and n < last):
                    status = "clock_invalid"
                    return None
                last = n
                return n
            except Exception:
                status = "observer_error"
                return None

        def profile(frame, event, arg):
            nonlocal status, starts, commit_start, commit_end, commit_outcome
            if status != "complete" or event not in ("c_call", "c_return", "c_exception"):
                return
            try:
                if getattr(arg, "__self__", None) is not journal_db or getattr(arg, "__name__", None) != "commit":
                    return
                if event == "c_call":
                    starts += 1
                    if starts != 1:
                        status = "multiple_commits"
                        return
                    commit_start = now()
                elif starts != 1 or commit_start is None or commit_end is not None:
                    status = "unbalanced"
                else:
                    commit_end = now()
                    commit_outcome = "returned" if event == "c_return" else "raised"
            except Exception:
                status = "observer_error"

        def invoke():
            # Enter a Python frame AFTER installing the profile hook.
            # CPython 3.10 CI did not emit the expected C events for a direct
            # bound commit invoked in the same frame that installed the hook.
            # A plain no-argument call here avoids the unpacked-call path too.
            return call(*args, **kwargs) if args or kwargs else call()

        if self._enabled:
            direct_commit = (
                type(call) is BuiltinMethodType
                and call.__self__ is journal_db and call.__name__ == "commit"
                and not args and not kwargs
            )
            if sys.implementation.name != "cpython" or type(journal_db) is not sqlite3.Connection:
                status = "unsupported_target"
            elif type(call) not in (FunctionType, MethodType) and not direct_commit:
                # Do not claim observations for arbitrary native callables.
                status = "unsupported_target"
            elif sys.getprofile() is not None:
                status = "blocked_existing_profiler"
            else:
                status = "complete"
                try:
                    sys.setprofile(profile)
                    installed = sys.getprofile() is profile
                    if not installed:
                        status = "install_failed"
                except Exception:
                    status = "install_failed"
                    installed = sys.getprofile() is profile
                if status == "complete":
                    command_start = now()
        try:
            value = invoke()
            outcome = "returned"
            return value
        finally:
            if installed:
                if status == "complete":
                    command_end = now()
                    if status == "complete":
                        if direct_commit and starts == 0:
                            status = "missing_commit_events"
                        elif starts and commit_end is None:
                            status = "unbalanced"
                if sys.getprofile() is not profile:
                    status = "hook_displaced"
                else:
                    try:
                        sys.setprofile(None)
                        if sys.getprofile() is not None:
                            status = "detach_failed"
                    except Exception:
                        status = "detach_failed"
            complete = status == "complete"
            self._report = AdmissionReport(
                status, outcome,
                command_end - command_start if complete else None,
                starts,
                commit_outcome if complete else None,
                commit_end - commit_start if complete and starts == 1 else None,
            )
