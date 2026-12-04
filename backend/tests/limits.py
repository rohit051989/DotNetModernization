"""Each backend test's time limit (scripts\\backend_shards.py). A test that runs longer fails, naming the test, its shard
and what it was waiting on, instead of stalling the run (2026-12-04: two tests waited 41 minutes each while the machine
was in standby, and one waited 14 hours overnight).

The limit is PLATFORM_TEST_TIME_LIMIT_MINUTES, 10 by default (run-suites.ps1 -TestTimeLimitMinutes sets it). Only time
the machine is awake counts: the watchdog ticks every few seconds, and a gap between two ticks is the machine asleep,
reported, never held against the test. A test that truly needs longer says so, on its method or class:

    from tests.limits import time_limit

    @time_limit(minutes=45)
    def test_every_resolution_in_turn(self): ...

Plain `python -m unittest` runs have no watchdog: the limit applies in the shard runner the suites use.
"""
import os

ATTRIBUTE = "_platform_time_limit_seconds"


def default_seconds() -> float:
    try:
        minutes = float(os.environ.get("PLATFORM_TEST_TIME_LIMIT_MINUTES", "") or 10)
    except ValueError:
        minutes = 10.0
    return max(minutes, 0.01) * 60


def time_limit(minutes: float):
    """This test (or every test of this class) may run `minutes` of awake time, instead of the default."""
    def mark(target):
        setattr(target, ATTRIBUTE, minutes * 60)
        return target
    return mark


def seconds_for(test) -> float:
    """The limit of one test: its method's, else its class's, else the default."""
    method = getattr(test, getattr(test, "_testMethodName", ""), None)
    for owner in (method, type(test)):
        value = getattr(owner, ATTRIBUTE, None)
        if value:
            return float(value)
    return default_seconds()
