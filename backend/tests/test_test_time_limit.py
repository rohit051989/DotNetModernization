"""Each backend test's time limit (tests/limits.py, scripts/backend_shards.py; 2026-12-04): a test past it fails, named,
with its shard and what it was waiting on, instead of stalling the run.

Runs the real shard worker on tests/fixtures/time_limit_cases.py with a limit of a few seconds.
"""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from tests import limits

ROOT = Path(__file__).resolve().parents[2]
SHARDS = ROOT / "scripts" / "backend_shards.py"
CASES = "tests.fixtures.time_limit_cases"


class TimeLimit(unittest.TestCase):
    def test_a_test_past_its_limit_fails_named_and_a_stuck_one_stops_its_shard(self):
        out = Path(tempfile.mkdtemp(prefix="time-limit-")) / "shard.json"
        env = {**os.environ, "PLATFORM_TEST_TIME_LIMIT_MINUTES": "0.05", "PLATFORM_TEST_TIME_LIMIT_TICK_SECONDS": "1",
               "PLATFORM_TEST_TIME_LIMIT_GRACE_SECONDS": "5", "PLATFORM_TEST_SHARD": "7"}
        done = subprocess.run([sys.executable, str(SHARDS), "--worker", "--out", str(out), CASES], cwd=ROOT / "backend",
                              env=env, capture_output=True, text=True, timeout=300)
        log = done.stdout + done.stderr
        self.assertEqual(done.returncode, 1, log)
        data = json.loads(out.read_text(encoding="utf-8"))
        child = f"{CASES}.Stuck.test_2_waits_on_a_child_process"
        own = f"{CASES}.Stuck.test_3_waits_in_its_own_thread"
        self.assertEqual(sorted(data["failures"]), sorted([child, own]), log)
        self.assertEqual(data["stopped"], own)
        self.assertNotIn(f"{CASES}.Stuck.test_4_never_reached", data["tests"])
        self.assertIn(f"TIME LIMIT: {child} ran past its time limit of 3 s of awake time, in shard 7", log)
        self.assertIn("child processes, ended now:", log)
        self.assertIn("time.sleep(600)", log)                  # the child's command line: what it was waiting on
        self.assertIn("waiting in:", log)
        self.assertIn(f"TIME LIMIT: {own} ran past its time limit", log)
        self.assertIn("tests/fixtures/time_limit_cases.py", log)  # the test's own frame

    def test_a_test_may_set_its_own_limit(self):
        class Case(unittest.TestCase):
            @limits.time_limit(minutes=45)
            def test_long(self):
                pass

            def test_default(self):
                pass

        self.assertEqual(limits.seconds_for(Case("test_long")), 45 * 60)
        self.assertEqual(limits.seconds_for(Case("test_default")), limits.default_seconds())
