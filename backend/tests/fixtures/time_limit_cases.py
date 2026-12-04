"""Tests that never end on their own, for tests/test_test_time_limit.py: the shard worker runs them with a time limit
of a few seconds. Not a test module of the suite (tests/fixtures is not discovered)."""
import subprocess
import sys
import time
import unittest


class Stuck(unittest.TestCase):
    def test_1_quick(self):
        self.assertTrue(True)

    def test_2_waits_on_a_child_process(self):
        # Ended by the watchdog with its child process: it returns, and is failed for its time limit.
        subprocess.run([sys.executable, "-c", "import time; time.sleep(600)"], check=False)

    def test_3_waits_in_its_own_thread(self):
        # Nothing to end: the shard reports it and stops.
        time.sleep(600)

    def test_4_never_reached(self):
        self.assertTrue(True)
