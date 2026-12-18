"""Runs the backend test suite split across several processes ("shards"): scripts\\run-suites.ps1 runs the backend lane
this way.

    python scripts\\backend_shards.py [--shards N] [--tier quick|full] [--modules tests.test_a tests.test_b ...]
                                      [--timings FILE] [--report N] [--log-dir DIR] [--skip "MODULE: why" ...]

Each shard is its own Python process running some of the backend test modules with the standard library's unittest.
Each one imports backend\\tests first, which gives it a database schema and folders of its own (backend\\tests\\
__init__.py), so shards never share data. The modules are spread over the shards by how long each took last time
(backend\\tests\\durations.json), longest first, onto the shard with the least so far; a module not listed there
counts as the median.

--skip "tests.test_x: why" leaves a module out (run-suites.ps1 -Full: the delivery-tooling tests nothing they test
changed for, scripts\\select_suites.py); the summary lists each, with why.

--tier quick leaves out the tests marked slow (backend\\tests\\tiers.py); --tier full (the default) runs them all.
Each test has a time limit (--time-limit-minutes, else PLATFORM_TEST_TIME_LIMIT_MINUTES, else 10; backend\\tests\\
limits.py), counted in awake time: past it the test fails, naming itself, its shard and what it was waiting on.
--timings FILE writes each module's and each test's duration (seconds) as JSON; --record also rewrites
backend\\tests\\durations.json from this run, when every module ran. --report N prints the N slowest modules and tests.

Exit code 0 only when every shard passed. At the end it prints how many tests ran in how many shards, how long it
took, and any failure, with the log of the shard it was in. Standard library only (CLAUDE.md rule 19).

    python scripts\\backend_shards.py --worker --out FILE MODULE ...    (one shard; run by the above)
"""
import argparse
import json
import os
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / "backend"
DURATIONS = BACKEND / "tests" / "durations.json"
DEFAULT_SHARDS = 6


def modules_of_suite() -> list[str]:
    """Every backend test module, as unittest discover -s tests -t . finds them: tests\\test*.py."""
    return sorted(f"tests.{p.stem}" for p in (BACKEND / "tests").glob("test*.py"))


def _durations_file() -> dict:
    try:
        return json.loads(DURATIONS.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def known_durations() -> dict[str, float]:
    return {k: float(v) for k, v in (_durations_file().get("modules") or {}).items()}


def splittable() -> set[str]:
    """Modules whose tests each set up for themselves (setUp, no setUpClass or ordered tests): their tests may run in
    several shards (durations.json `split`)."""
    return set(_durations_file().get("split") or [])


def plan(modules: list[str], shards: int, durations: dict[str, float], split: set[str] | None = None) -> list[list[str]]:
    """Longest first, each onto the shard with the least time so far. A splittable module longer than a shard's share
    becomes parts, `module#k/n` (part k of n), each run in its own shard (worker: _part). Never more shards than units."""
    if not modules:
        return []
    default = statistics.median(durations.values()) if durations else 1.0
    cost = {m: durations.get(m, default) for m in modules}
    share = sum(cost.values()) / max(1, shards)
    units: dict[str, float] = {}
    for m in modules:
        parts = min(shards, int(-(-cost[m] // share))) if m in (split or set()) and share > 0 else 1
        if parts > 1:
            units.update({f"{m}#{k}/{parts}": cost[m] / parts for k in range(1, parts + 1)})
        else:
            units[m] = cost[m]
    count = max(1, min(shards, len(units)))
    bins: list[tuple[float, list[str]]] = [(0.0, []) for _ in range(count)]
    for u in sorted(units, key=lambda u: (-units[u], u)):
        i = min(range(count), key=lambda k: (bins[k][0], k))
        bins[i] = (bins[i][0] + units[u], bins[i][1] + [u])
    return [sorted(b[1]) for b in bins if b[1]]


def _part(tests: list, k: int, n: int) -> list:
    """Part k of n of a module's tests: longest first onto the lightest part, by durations.json's `tests` (a test not
    listed counts as the median), so every worker computes the same parts and each test runs in exactly one."""
    known = {t: float(s) for t, s in (_durations_file().get("tests") or {}).items()}
    ids = sorted(t.id() for t in tests)
    listed = [known[i] for i in ids if i in known]
    default = statistics.median(listed) if listed else 1.0
    loads = [0.0] * n
    owner = {}
    for i in sorted(ids, key=lambda i: (-known.get(i, default), i)):
        j = min(range(n), key=lambda x: (loads[x], x))
        loads[j] += known.get(i, default)
        owner[i] = j + 1
    return [t for t in sorted(tests, key=lambda t: t.id()) if owner[t.id()] == k]


# ---------------------------------------------------------------- one shard


class TestTimeLimit(AssertionError):
    """A test ran past its time limit (backend\\tests\\limits.py)."""


# The watchdog's tick, and the gap between two ticks taken as the machine asleep rather than the test running.
TICK = 5.0
ASLEEP_AFTER = 60.0
# After the limit and the child processes are ended: how long the test has to return (PLATFORM_TEST_TIME_LIMIT_GRACE_SECONDS).
GRACE = float(os.environ.get("PLATFORM_TEST_TIME_LIMIT_GRACE_SECONDS") or 60)
TICK = float(os.environ.get("PLATFORM_TEST_TIME_LIMIT_TICK_SECONDS") or TICK)


def _children(pid: int) -> list[dict]:
    """The process tree under `pid`, each {pid, name, command}: what a test waits on is most often a child process."""
    try:
        if os.name == "nt":
            listed = subprocess.run(["powershell", "-NoProfile", "-Command",
                                     "Get-CimInstance Win32_Process | Select-Object ProcessId,ParentProcessId,Name,CommandLine"
                                     " | ConvertTo-Json -Compress"], capture_output=True, text=True, timeout=60).stdout
            rows = [{"pid": r["ProcessId"], "ppid": r["ParentProcessId"], "name": r["Name"],
                     "command": r.get("CommandLine") or ""} for r in json.loads(listed or "[]")]
        else:
            listed = subprocess.run(["ps", "-eo", "pid=,ppid=,comm=,args="], capture_output=True, text=True, timeout=60).stdout
            rows = []
            for line in listed.splitlines():
                parts = line.split(None, 3)
                if len(parts) >= 3:
                    rows.append({"pid": int(parts[0]), "ppid": int(parts[1]), "name": parts[2],
                                 "command": parts[3] if len(parts) > 3 else ""})
    except (OSError, ValueError, subprocess.SubprocessError):
        return []
    rows = [r for r in rows if "Get-CimInstance Win32_Process" not in r["command"] and "ps -eo" not in r["command"]]
    found, todo = [], [pid]
    while todo:
        parent = todo.pop()
        for r in rows:
            if r["ppid"] == parent and r["pid"] != pid and r not in found:
                found.append(r)
                todo.append(r["pid"])
    return found


def _lock_waits(schema: str | None) -> list[str]:
    """This shard's database sessions waiting on a lock, and who holds it."""
    if not schema:
        return []
    try:
        from sqlalchemy import create_engine, text

        from app.config import settings

        engine = create_engine(settings.database_url, connect_args={"application_name": "platform-test-watchdog"})
        with engine.connect() as connection:
            rows = connection.execute(text("""
                SELECT a.pid, a.wait_event_type, a.wait_event, left(a.query, 160), pg_blocking_pids(a.pid)
                FROM pg_stat_activity a WHERE a.application_name = :schema AND a.wait_event_type = 'Lock'"""),
                {"schema": schema}).all()
        engine.dispose()
        return [f"session {pid} waits on a {kind} {event} lock held by {', '.join(map(str, holders)) or 'nobody known'}: {query}"
                for pid, kind, event, query, holders in rows]
    except Exception as error:                              # the report never fails for want of a database
        return [f"lock waits not read: {error}"]


def _stack(thread_id: int) -> list[str]:
    """Where the test's thread is now: its innermost frames in the platform's own code, last first."""
    import traceback

    frame = sys._current_frames().get(thread_id)
    if frame is None:
        return []
    frames = [f for f in traceback.extract_stack(frame) if str(BACKEND) in f.filename or str(ROOT / "scripts") in f.filename]
    return [f"{Path(f.filename).relative_to(ROOT).as_posix()}:{f.lineno} in {f.name}: {f.line}" for f in frames[-6:]][::-1]


def _end(processes: list[dict]) -> None:
    for p in processes:
        try:
            if os.name == "nt":
                subprocess.run(["taskkill", "/T", "/F", "/PID", str(p["pid"])], capture_output=True, timeout=60)
            else:
                os.kill(p["pid"], 9)
        except (OSError, subprocess.SubprocessError):
            pass


class Watchdog:
    """One test's time limit, counted in awake time. Past it: the test is failed with a report of what it was waiting on
    (its stack, its child processes, its shard's lock waits), its child processes are ended so it can return, and if it
    still has not after GRACE, the shard writes what it has and stops, naming the test."""

    def __init__(self, test, limit: float, shard: str, on_stuck):
        import threading

        self.test, self.limit, self.shard, self.on_stuck = test, limit, shard, on_stuck
        self.awake, self.asleep, self.report = 0.0, 0.0, None
        self.done = threading.Event()
        self.main = threading.get_ident()
        self.thread = threading.Thread(target=self._watch, daemon=True)
        self.thread.start()

    def stop(self) -> None:
        self.done.set()

    def _watch(self) -> None:
        last = time.monotonic()
        while not self.done.wait(TICK):
            now = time.monotonic()
            gap, last = now - last, now
            if gap > ASLEEP_AFTER:
                self.asleep += gap                 # the machine slept: not the test's time
                continue
            self.awake += gap
            if self.awake >= self.limit:
                self._expire()
                return

    def _expire(self) -> None:
        children = _children(os.getpid())
        said = f"{self.limit / 60:.0f} min" if self.limit >= 60 else f"{self.limit:.0f} s"
        lines = [f"{self.test.id()} ran past its time limit of {said} of awake time, in shard "
                 f"{self.shard}" + (f" (the machine also slept {self.asleep / 60:.0f} min, not counted)" if self.asleep else "")]
        stack = _stack(self.main)
        lines += ["waiting in:"] + [f"  {s}" for s in stack] if stack else ["waiting in: not known"]
        lines += ["child processes, ended now:"] + [f"  {c['pid']} {c['name']}: {c['command'][:200]}" for c in children] \
            if children else ["child processes: none"]
        waits = _lock_waits(os.environ.get("PLATFORM_TEST_SCHEMA"))
        lines += ["database lock waits:"] + [f"  {w}" for w in waits] if waits else ["database lock waits: none"]
        self.report = "\n".join(lines)
        print("\nTIME LIMIT: " + self.report, file=sys.stderr, flush=True)
        _end(children)
        if not self.done.wait(GRACE):
            self.on_stuck(self)


def worker(out: Path, modules: list[str]) -> int:
    sys.path.insert(0, str(BACKEND))
    os.chdir(BACKEND)
    import unittest

    from tests import limits

    tests: dict[str, float] = {}
    module_times: dict[str, float] = {}
    shard = os.environ.get("PLATFORM_TEST_SHARD", "?")

    def stuck(dog: Watchdog) -> None:
        """The test never returned, even with its child processes ended: record it failed and stop this shard."""
        result.failures.append((dog.test, dog.report + f"\nit did not return within {GRACE:.0f} s after that: shard "
                                                       f"{shard} stopped here; its remaining tests did not run."))
        write(stopped=dog.test.id())
        sys.stderr.flush()
        os._exit(1)

    class Timed(unittest.TextTestResult):
        def startTest(self, test):
            self._began = time.perf_counter()
            self._dog = Watchdog(test, limits.seconds_for(test), shard, stuck)
            super().startTest(test)

        def stopTest(self, test):
            self._dog.stop()
            if self._dog.report is not None:
                try:
                    raise TestTimeLimit(self._dog.report)
                except TestTimeLimit:
                    self.addFailure(test, sys.exc_info())
            tests[test.id()] = round(time.perf_counter() - self._began, 3)
            super().stopTest(test)

    loader = unittest.TestLoader()
    result = Timed(unittest.runner._WritelnDecorator(sys.stderr), descriptions=True, verbosity=1)

    def write(stopped: str | None = None) -> None:
        out.write_text(json.dumps({
            "schema": os.environ.get("PLATFORM_TEST_SCHEMA"),   # this shard's own, set by importing backend\tests
            "modules": module_times, "tests": tests, "ran": result.testsRun, "skipped": len(result.skipped),
            "failures": sorted(t.id() for t, _ in result.failures), "errors": sorted(t.id() for t, _ in result.errors),
            "unexpected_successes": len(result.unexpectedSuccesses), "stopped": stopped,
        }, indent=1, sort_keys=True), encoding="utf-8")
    began = time.perf_counter()
    def flat(suite):
        for t in suite:
            if isinstance(t, unittest.TestSuite):
                yield from flat(t)
            else:
                yield t

    for unit in modules:
        module, _, part = unit.partition("#")
        start = time.perf_counter()
        try:
            suite = loader.loadTestsFromName(module)
            if part:
                k, n = (int(x) for x in part.split("/"))
                suite = unittest.TestSuite(_part(list(flat(suite)), k, n))
        except Exception as error:                          # a module that cannot be imported is a failure
            def cannot_import(error=error):
                raise error
            suite = unittest.TestSuite([unittest.FunctionTestCase(cannot_import, description=f"import {module}")])
        suite.run(result)
        module_times[module] = round(module_times.get(module, 0) + time.perf_counter() - start, 3)
    result.printErrors()
    taken = time.perf_counter() - began
    stream = result.stream
    stream.writeln(unittest.TextTestResult.separator2)
    stream.writeln(f"Ran {result.testsRun} tests in {taken:.3f}s")
    stream.writeln("")
    ok = result.wasSuccessful()
    details = [f"{name}={n}" for name, n in (("failures", len(result.failures)), ("errors", len(result.errors)),
                                             ("skipped", len(result.skipped))) if n]
    stream.writeln(("OK" if ok else "FAILED") + (f" ({', '.join(details)})" if details else ""))
    write()
    sys.stderr.flush()
    return 0 if ok else 1


# ---------------------------------------------------------------- the run


def run(shards: int, tier: str, modules: list[str], log_dir: Path) -> tuple[int, dict]:
    groups = plan(modules, shards, known_durations(), splittable())
    env = {k: v for k, v in os.environ.items() if k != "PLATFORM_TEST_SCHEMA"}   # each shard makes its own schema
    env["PLATFORM_TESTS_TIER"] = tier
    env["PYTHONUNBUFFERED"] = "1"
    env["PYTHONIOENCODING"] = "utf-8:backslashreplace"     # the log is read back as UTF-8, whatever the console uses
    print(f"Backend: {len(modules)} module(s) in {len(groups)} shard(s), tier {tier}.", flush=True)
    running = []
    for n, group in enumerate(groups, 1):
        out = log_dir / f"shard-{n}.json"
        log = log_dir / f"shard-{n}.log"
        handle = log.open("w", encoding="utf-8")
        process = subprocess.Popen([sys.executable, str(Path(__file__).resolve()), "--worker", "--out", str(out), *group],
                                   cwd=BACKEND, env={**env, "PLATFORM_TEST_SHARD": str(n)}, stdout=handle,
                                   stderr=subprocess.STDOUT)
        running.append({"n": n, "process": process, "handle": handle, "out": out, "log": log, "modules": group,
                        "began": time.monotonic()})
    merged = {"modules": {}, "tests": {}, "ran": 0, "skipped": 0, "failures": [], "errors": []}
    failed = []
    # Each shard's own time is when it ended, not when this loop got to it: watched together.
    waiting = list(running)
    while waiting:
        for shard in list(waiting):
            if shard["process"].poll() is not None:
                shard["ended"] = time.monotonic()
                waiting.remove(shard)
        if waiting:
            time.sleep(1)
    for shard in running:
        code = shard["process"].wait()
        shard["handle"].close()
        minutes = (shard["ended"] - shard["began"]) / 60
        try:
            data = json.loads(shard["out"].read_text(encoding="utf-8"))
        except (OSError, ValueError):
            data = None
        if data:
            merged["tests"].update(data["tests"])
            for module, seconds in data["modules"].items():        # a split module's parts add up
                merged["modules"][module] = round(merged["modules"].get(module, 0) + seconds, 3)
            for key in ("ran", "skipped"):
                merged[key] += data[key]
            merged["failures"] += data["failures"]
            merged["errors"] += data["errors"]
        state = "passed" if code == 0 else f"FAILED (exit {code})"
        ran = f"{data['ran']} tests" if data else "no result written"
        if data and data.get("stopped"):
            ran += f"; stopped at {data['stopped']}, past its time limit: the shard's remaining tests did not run"
        print(f"   shard {shard['n']}: {state}, {ran}, {minutes:.1f} min ({len(shard['modules'])} modules)", flush=True)
        if code != 0:
            failed.append(shard)
            tail = shard["log"].read_text(encoding="utf-8", errors="replace").splitlines()[-15:]
            for line in tail:
                print(f"      {line}")
            print(f"      log: {shard['log']}")
    return (1 if failed else 0), merged


def record(data: dict, kept: set[str] = frozenset()) -> None:
    """Rewrites durations.json from a full run: every module's seconds, the splittable modules (kept as they were) and
    their tests' seconds, which a split module's parts are assigned by. Stable key order, so it diffs well. `kept`:
    modules the run left out (--skip), whose times and tests' times stay as last measured."""
    split = sorted(splittable())
    before = _durations_file()
    tests = {t: round(s, 1) for t, s in sorted(data["tests"].items()) if t.rsplit(".", 2)[0] in split}
    tests.update({t: s for t, s in (before.get("tests") or {}).items() if t.rsplit(".", 2)[0] in kept})
    data = {**data, "modules": {**{m: s for m, s in (before.get("modules") or {}).items() if m in kept},
                                **data["modules"]}}
    DURATIONS.write_text(json.dumps({"modules": {m: round(s, 1) for m, s in sorted(data["modules"].items())},
                                     "split": split, "tests": tests}, indent=1, sort_keys=True) + "\n", encoding="utf-8")


def report(data: dict, count: int, lane_seconds: float | None = None) -> None:
    total = lane_seconds or sum(data["modules"].values()) or 1.0
    print(f"\nSlowest {count} modules (share of {total / 60:.1f} min):")
    for m, s in sorted(data["modules"].items(), key=lambda kv: -kv[1])[:count]:
        print(f"  {s / 60:6.1f} min  {100 * s / total:5.1f}%  {m}")
    print(f"\nSlowest {count} tests (share of {total / 60:.1f} min):")
    for t, s in sorted(data["tests"].items(), key=lambda kv: -kv[1])[:count]:
        print(f"  {s / 60:6.1f} min  {100 * s / total:5.1f}%  {t}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python scripts\\backend_shards.py", description=__doc__.split("\n\n")[0])
    parser.add_argument("--shards", type=int, default=DEFAULT_SHARDS)
    parser.add_argument("--tier", choices=("quick", "full"), default="full")
    parser.add_argument("--modules", nargs="*", help="these backend test modules only (default: every one)")
    parser.add_argument("--timings", help="write each module's and test's duration here (JSON)")
    parser.add_argument("--record", action="store_true", help="rewrite backend\\tests\\durations.json from this run")
    parser.add_argument("--report", type=int, default=0, help="print the N slowest modules and tests")
    parser.add_argument("--log-dir", help="where each shard's log goes (default: a new temporary folder)")
    parser.add_argument("--time-limit-minutes", type=float,
                        help="each test's time limit, in minutes of awake time (default PLATFORM_TEST_TIME_LIMIT_MINUTES, "
                             "else 10; backend/tests/limits.py)")
    parser.add_argument("--skip", action="append", default=[], metavar="MODULE: why",
                        help="leave this module out, saying why (repeatable)")
    parser.add_argument("--worker", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--out", help=argparse.SUPPRESS)
    parser.add_argument("names", nargs="*", help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    for stream in (sys.stdout, sys.stderr):       # a console that cannot show a character gets \uXXXX, never a crash
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="backslashreplace")
    if args.worker:
        return worker(Path(args.out), args.names)

    if args.time_limit_minutes:
        os.environ["PLATFORM_TEST_TIME_LIMIT_MINUTES"] = str(args.time_limit_minutes)
    every = modules_of_suite()
    skipped = dict(entry.split(": ", 1) if ": " in entry else (entry, "skipped") for entry in args.skip)
    modules = [m for m in (args.modules or every) if m not in skipped]
    log_dir = Path(args.log_dir) if args.log_dir else Path(tempfile.mkdtemp(prefix="mp-backend-shards-"))
    log_dir.mkdir(parents=True, exist_ok=True)
    began = time.monotonic()
    code, data = run(args.shards, args.tier, modules, log_dir)
    seconds = time.monotonic() - began
    if args.timings:
        Path(args.timings).write_text(json.dumps(data, indent=1, sort_keys=True), encoding="utf-8")
    shard_count = len(plan(modules, args.shards, known_durations(), splittable()))
    if args.record and sorted(set(modules) | set(skipped)) == every and args.tier == "full":
        record(data, set(skipped))
    if args.report:
        report(data, args.report)
    problems = data["failures"] + data["errors"]
    print(f"\nRan {data['ran']} tests ({data['skipped']} skipped) in {shard_count} "
          f"shard(s), {seconds / 60:.1f} min: {'OK' if code == 0 and not problems else 'FAILED'}")
    for name in problems[:30]:
        print(f"  failed: {name}")
    for module, why in sorted(skipped.items()):
        print(f"  skipped: {module}: {why}")
    if code != 0 or problems:
        print(f"Shard logs: {log_dir}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
