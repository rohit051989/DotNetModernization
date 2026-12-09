"""The npm tech stack's toolchain check and its build and test run (docs/REACT-SUPPORT-IMPACT.html, "Build, test and verify").

Two parts, both of this machine and both standard library only:

- `facts` and `check`: which Node and npm the machine has, and whether a repository's projects can be built with them.
  Read-only: it runs `node --version` and `npm --version`, nothing of the repository's.
- `plan` and `run_project`: the repository's own `npm ci`, `npm run build` and `npm test`, run in a project's folder when
  its owner starts a run (never by a scan). Each command has a time limit; output is kept as a tail, and the test counts
  are read from Jest's or Vitest's summary line when there is one.

The package manager is the one whose lock file governs the project (lockfile.find: the project's own, else a workspace's
above it): npm, yarn (classic or berry) or pnpm, each with its own frozen install, and the install runs in the lock
file's folder, where the workspace's dependencies are installed together.

The install runs without the repository's install scripts unless the caller says otherwise: they are its own code, and
the owner turns them on for a project that cannot build without them. Nothing here reads a token or writes outside the
repository's own folder (the package manager's own `node_modules` and build output).
"""
import importlib.util
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

_PACK = importlib.util.spec_from_file_location("npm_pack__pack", Path(__file__).with_name("_pack.py"))
pack = sys.modules.setdefault(_PACK.name, importlib.util.module_from_spec(_PACK))
if not hasattr(pack, "load"):
    _PACK.loader.exec_module(pack)

TAIL_LINES = 60
DEFAULT_TIMEOUT = 1800
_JEST = re.compile(r"^Tests:\s+(?P<body>.+)$", re.M)
_VITEST = re.compile(r"^\s*Tests\s+(?P<body>.+)$", re.M)
_COUNT = re.compile(r"(\d+)\s+(passed|failed|skipped|todo|total)")
_MAJOR = re.compile(r"(\d+)")


def _version(command: list[str], runner=subprocess.run) -> str | None:
    try:
        done = runner(command, capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.SubprocessError):
        return None
    text = (done.stdout or "").strip()
    return text.lstrip("v") if done.returncode == 0 and text else None


def facts(which=shutil.which, runner=subprocess.run) -> dict:
    """{node, npm, nodePath, npmPath}: the versions of the first `node` and `npm` on PATH, None for one that is missing.
    `which` and `runner` are test seams; the toolchain check passes neither."""
    node, npm = which("node"), which("npm")
    return {"node": _version([node, "--version"], runner) if node else None,
            "npm": _version([npm, "--version"], runner) if npm else None,
            "nodePath": node, "npmPath": npm}


def lowest_major(engine_range: str | None) -> int | None:
    """The first major version a package.json `engines.node` range names (">=18", "^20.11.0", "18 || 20"): 18, 20, 18."""
    match = _MAJOR.search(engine_range or "")
    return int(match.group(1)) if match else None


def _package(project_dir: Path) -> dict:
    return pack.read_json(project_dir / "package.json") or {}


def projects_engines(repo_root: Path | None, package_jsons: list[str]) -> list[dict]:
    """[{path, enginesNode}] for check(): each project's package.json path and its `engines.node`, None when it names
    none or the repository's folder is not on this machine (`repo_root` None)."""
    found = []
    for relative in package_jsons:
        engines = ((pack.read_json(repo_root / relative) or {}).get("engines") if repo_root is not None else None)
        node = engines.get("node") if isinstance(engines, dict) else None
        found.append({"path": relative, "enginesNode": node if isinstance(node, str) else None})
    return found


def _yarn_berry(lock: Path) -> bool:
    """Whether a yarn.lock is yarn 2 or later's (a YAML file that starts with __metadata), not yarn classic's."""
    try:
        with lock.open(encoding="utf-8-sig") as text:
            return any(line.startswith("__metadata:") for line, _ in zip(text, range(20)))
    except OSError:
        return False


# Per package manager: (frozen install, install without a lock file, run a script, the flag that skips install scripts).
COMMANDS = {
    "npm": (["npm", "ci"], ["npm", "install"], ["npm", "run"], "--ignore-scripts"),
    "pnpm": (["pnpm", "install", "--frozen-lockfile"], ["pnpm", "install"], ["pnpm", "run"], "--ignore-scripts"),
    "yarn": (["yarn", "install", "--frozen-lockfile"], ["yarn", "install"], ["yarn", "run"], "--ignore-scripts"),
    "yarn-berry": (["yarn", "install", "--immutable"], ["yarn", "install"], ["yarn", "run"], "--mode=skip-build"),
}


def check(machine: dict, projects: list[dict]) -> dict:
    """Whether this machine can build `projects` ([{path, enginesNode}]): {ready, summary, needs: [{key, kind, message,
    projects}]}. A missing Node or npm blocks every project; a project whose `engines.node` names a newer major than the
    machine's blocks that project."""
    needs: list[dict] = []
    paths = [p["path"] for p in projects]
    for tool in ("node", "npm"):
        if not machine.get(tool):
            needs.append({"key": tool, "kind": "missing", "message": f"{tool} is not installed or not on PATH.", "projects": paths})
    have = lowest_major(machine.get("node"))
    if have is not None:
        wanted: dict[int, list[str]] = {}
        for project in projects:
            major = lowest_major(project.get("enginesNode"))
            if major is not None and major > have:
                wanted.setdefault(major, []).append(project["path"])
        for major, owners in sorted(wanted.items()):
            needs.append({"key": f"node>={major}", "kind": "version",
                          "message": f"Node {major} or later is needed (this machine has {machine['node']}).", "projects": owners})
    ready = not needs
    return {"ready": ready, "needs": needs, "machine": machine,
            "summary": "Node and npm are ready for every project." if ready else "; ".join(n["message"] for n in needs)}


def plan(project_dir: Path, repo_root: Path | None = None) -> dict:
    """What a run of this project would do: {manager, install, installIn, ignoreScripts, build, test, testRunner}. A
    command is a list, or None when the project has no such script. `repo_root` is the repository's folder, so a
    workspace package finds the lock file at the workspace's root; without it only the project's own folder is looked
    in. No lock file means no frozen install (it refuses without one), so the install is a plain one, with npm."""
    lockfile = pack.load("lockfile")
    package = _package(project_dir)
    scripts = package.get("scripts") if isinstance(package.get("scripts"), dict) else {}
    if repo_root is not None:
        relative = project_dir.relative_to(repo_root).as_posix()
        lock = lockfile.find(repo_root, "" if relative == "." else relative)
    else:
        lock = lockfile.find(project_dir, "")
    manager = lockfile.MANAGER_OF[lock.name] if lock is not None else "npm"
    if manager == "yarn" and _yarn_berry(lock):
        manager = "yarn-berry"
    frozen, plain, run_script, skip_scripts = COMMANDS[manager]
    test_script = str(scripts.get("test") or "")
    runner = "vitest" if "vitest" in test_script else "jest" if "jest" in test_script or "react-scripts" in test_script else None
    return {"manager": manager.split("-")[0],
            "install": list(frozen if lock is not None else plain),
            "installIn": lock.parent if lock is not None else project_dir,
            "ignoreScripts": skip_scripts,
            "build": [*run_script, "build"] if "build" in scripts else None,
            "test": [run_script[0], "test"] if "test" in scripts else None,
            "testRunner": runner}


def parse_test_counts(output: str) -> dict | None:
    """{passed, failed, skipped, total} from Jest's "Tests: 1 failed, 4 passed, 5 total" or Vitest's "Tests  1 failed | 4
    passed (5)" line; None when the output has neither."""
    match = _JEST.search(output) or _VITEST.search(output)
    if not match:
        return None
    counts = {name: int(n) for n, name in _COUNT.findall(match.group("body"))}
    passed, failed = counts.get("passed", 0), counts.get("failed", 0)
    skipped = counts.get("skipped", 0) + counts.get("todo", 0)
    total = counts.get("total") or passed + failed + skipped
    return {"passed": passed, "failed": failed, "skipped": skipped, "total": total}


def _tail(text: str) -> str:
    return "\n".join(text.splitlines()[-TAIL_LINES:])


def run_command(command: list[str], cwd: Path, timeout: int = DEFAULT_TIMEOUT, which=shutil.which, runner=subprocess.run) -> dict:
    """Runs one command: {command, exitCode, seconds, timedOut, outputTail}. exitCode is None when it could not start or
    timed out."""
    started = time.monotonic()
    resolved = which(command[0])
    result = {"command": " ".join(command), "exitCode": None, "seconds": 0.0, "timedOut": False, "outputTail": ""}
    if resolved is None:
        result["outputTail"] = f"{command[0]} was not found on PATH."
        return result
    try:
        done = runner([resolved, *command[1:]], cwd=str(cwd), capture_output=True, text=True, timeout=timeout,
                      encoding="utf-8", errors="replace")
        result["exitCode"] = done.returncode
        result["outputTail"] = _tail((done.stdout or "") + (done.stderr or ""))
    except subprocess.TimeoutExpired as ended:
        result["timedOut"] = True
        partial = ended.stdout.decode("utf-8", "replace") if isinstance(ended.stdout, bytes) else (ended.stdout or "")
        result["outputTail"] = _tail(partial) + f"\nStopped after {timeout} seconds."
    except OSError as problem:
        result["outputTail"] = str(problem)
    result["seconds"] = round(time.monotonic() - started, 1)
    return result


def run_project(project_dir: Path, steps: tuple[str, ...] = ("install", "build", "test"), ignore_scripts: bool = True,
                timeout: int = DEFAULT_TIMEOUT, run=run_command, repo_root: Path | None = None) -> dict:
    """Runs the steps asked for, in order, stopping at the first that fails: {steps: [...], ok, tests, testRunner}. A step
    the project has no script for is recorded `skipped`. `tests` is the counts from the test step's output, when it
    printed them. `timeout` and `run` are test seams; the baseline verification passes neither."""
    the_plan = plan(project_dir, repo_root)
    results: list[dict] = []
    tests = None
    ok = True
    for name in steps:
        command = the_plan.get(name)
        if command is None:
            results.append({"step": name, "skipped": True, "reason": f"the project has no {name} script"})
            continue
        if name == "install" and ignore_scripts:
            command = [*command, the_plan["ignoreScripts"]]
        outcome = run(command, the_plan["installIn"] if name == "install" else project_dir, timeout)
        results.append({"step": name, "skipped": False, **outcome})
        if name == "test":
            tests = parse_test_counts(outcome["outputTail"])
        if outcome["exitCode"] != 0:
            ok = False
            break
    return {"steps": results, "ok": ok, "tests": tests, "testRunner": the_plan["testRunner"]}
