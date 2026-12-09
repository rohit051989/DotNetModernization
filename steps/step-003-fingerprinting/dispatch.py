"""A step's command: the .NET program, and the same stage of every other tech stack that is switched on.

Used by application-fingerprinting (the default) and by dependency-assessment:

    dispatch.py                                              the fingerprinting program, hook `fingerprint`
    dispatch.py --hook dependency --original <program>       another step: its program, and `techstacks/<id>/dependency.py`
    dispatch.py --hook impact --original <program> --original-needs entry-point-inventory
                                                             the program runs only where that input exists (.NET code)

docs/REACT-SUPPORT-IMPACT.html, "Packaging, isolation and the kill switch": one step per stage, with what is specific to a
tech stack plugged in behind it. This is that plug point for application-fingerprinting.

- **Bypass** (the default, and always for a repository with no project of an enabled stack): the original program runs with
  the original input and its output and exit code are returned as they are, byte for byte. Nothing is merged or re-shared.
- **Otherwise**: the original program runs first (it replaces every row of the repository, so it must), and then
  each enabled stack's own hook (`techstacks/<id>/<hook>.py`, a `run(database_url, repository_id, step_execution_id)`)
  adds its rows. A stack that fails is reported as a
  diagnostic and never fails the step: the .NET result is the step's result.

Standard library only. The process adapter passes the StepContext on stdin and reads the StepResult on stdout; progress
lines on stderr are the original program's own and pass through untouched.
"""
import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path
from urllib.parse import unquote, urlparse

ROOT = Path(__file__).resolve().parents[2]
ORIGINAL = ROOT / "steps" / "step-003-fingerprinting" / "publish" / "Fingerprinting.Cli.exe"
BUILT_IN = "dotnet"
ENV_NAME = "ENABLED_TECH_STACKS"
INVENTORY = "solution-project-inventory"


def enabled_stacks(environ) -> list[str]:
    """The switched-on stacks other than .NET: the same rules as the backend's `enabled_tech_stacks_list`. The backend
    has already refused a name that is not a `TechStackId` member; one with no hook file here is a bypass for it."""
    ids = {part.strip().lower() for part in environ.get(ENV_NAME, "").split(",") if part.strip()}
    return sorted(ids - {BUILT_IN})


def _local_path(uri: str) -> Path:
    parsed = urlparse(uri)
    raw = unquote(parsed.path) if parsed.scheme == "file" else uri
    if len(raw) > 2 and raw[0] == "/" and raw[2] == ":":
        raw = raw[1:]  # file:///D:/... leaves a leading slash a Windows path does not take
    return Path(raw)


def stacks_to_run(context: dict, environ) -> list[str]:
    """The enabled stacks that have a project in the repository, from the discovery artifact's `stack_projects`.
    Empty when nothing is enabled, when the artifact cannot be read, or when it has no such project: then the step is a
    bypass."""
    enabled = enabled_stacks(environ)
    if not enabled:
        return []
    try:
        reference = (context.get("inputs") or {})[INVENTORY]
        inventory = json.loads(_local_path(reference["uri"]).read_text(encoding="utf-8-sig"))
    except (KeyError, OSError, ValueError, TypeError):
        return []
    present = {p.get("tech_stack_id") for p in inventory.get("stack_projects") or []}
    return [stack for stack in enabled if stack in present]


def run_original(stdin: bytes, program: Path | None = None) -> tuple[int, bytes]:
    """The .NET program with the original input. Its stderr (the progress lines) goes straight to ours."""
    program = program or ORIGINAL
    if not program.is_file():
        # What the process adapter said for a missing program, so the step fails exactly as it did before.
        message = f"Step executable not found: '{program}' (resolved against PLATFORM_ROOT='{ROOT}')"
        return 0, json.dumps({"envelope_version": "1.0", "exit_status": "FAILED", "exit_message": message}).encode("utf-8")
    completed = subprocess.run([str(program)], input=stdin, stdout=subprocess.PIPE, cwd=str(ROOT), check=False)
    return completed.returncode, completed.stdout


def _pack_hook(stack: str, hook: str):
    path = ROOT / "techstacks" / stack / f"{hook}.py"
    if not path.is_file():
        raise FileNotFoundError(f"techstacks/{stack}/{hook}.py does not exist")
    spec = importlib.util.spec_from_file_location(f"techstack_{stack}_{hook}", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def job_dir(context: dict) -> str | None:
    """The scan's run folder: a step writes to `<run folder>/<step>/out` (app/jobs/executor.py), so it is two levels up.
    The hooks keep what one step of the scan computes for a later one there (the npm analyzer's document)."""
    output_dir = context.get("output_dir")
    return str(Path(output_dir).parent.parent) if output_dir else None


def run_stack(stack: str, context: dict, hook: str = "fingerprint") -> dict:
    return _pack_hook(stack, hook).run(
        context["database_url"], str((context.get("parameters") or {})["repository_id"]),
        context.get("step_execution_id"), job_dir=job_dir(context))


def main(stdin: bytes, environ=None, original=run_original, stack_runner=run_stack, label: str = "FINGERPRINT",
         original_needs: str | None = None) -> tuple[int, bytes]:
    """(exit code, stdout bytes). `original` and `stack_runner` are injectable so the dispatch is testable without the
    .NET program or a database.

    `original_needs` names an input the .NET program cannot run without (impact-analysis: `entry-point-inventory`, which a
    repository with no .NET code does not have). Without it the .NET program is not run: an enabled stack that has projects
    in the repository does the step alone. With no such stack the step fails, as the engine fails a missing required input."""
    environ = os.environ if environ is None else environ
    try:
        context = json.loads(stdin.decode("utf-8-sig"))
        stacks = stacks_to_run(context, environ)
    except (ValueError, UnicodeDecodeError, AttributeError):
        context, stacks = {}, []
    if original_needs and original_needs not in (context.get("inputs") or {}):
        if not stacks:
            message = f"Required input '{original_needs}' was not produced by this execution."
            return 0, json.dumps({"envelope_version": "1.0", "exit_status": "FAILED", "exit_message": message}).encode("utf-8")
        skipped = {"envelope_version": "1.0", "exit_status": "COMPLETED",
                   "exit_message": f"No {original_needs}: the .NET program was not run, the repository has no .NET code to analyse."}
        code, stdout = 0, json.dumps(skipped).encode("utf-8")
    else:
        code, stdout = original(stdin)
    if not stacks or code != 0:
        return code, stdout  # the bypass, or a .NET failure that stands as the step's own
    try:
        result = json.loads(stdout.decode("utf-8-sig"))
    except (ValueError, UnicodeDecodeError):
        return code, stdout
    if result.get("exit_status") == "FAILED":
        return code, stdout
    diagnostics = list(result.get("diagnostics") or [])
    for stack in stacks:
        try:
            done = stack_runner(stack, context)
            diagnostics.append({"level": "info", "code": f"TECH_STACK_{label}", "message": f"{stack}: {done['summary']}",
                                "ref": None})
            for warning in done.get("warnings") or []:
                diagnostics.append({"level": "info", "code": f"TECH_STACK_{label}_WARNING",
                                    "message": f"{stack}: {warning}", "ref": None})
        except Exception as exc:  # noqa: BLE001 - another stack must never fail the .NET step
            diagnostics.append({"level": "info", "code": f"TECH_STACK_{label}_FAILED",
                                "message": f"{stack} was not processed: {type(exc).__name__}: {exc}", "ref": None})
    result["diagnostics"] = diagnostics
    return code, json.dumps(result).encode("utf-8")


if __name__ == "__main__":
    arguments = sys.argv[1:]
    hook = arguments[arguments.index("--hook") + 1] if "--hook" in arguments else "fingerprint"
    program = ROOT / arguments[arguments.index("--original") + 1] if "--original" in arguments else ORIGINAL
    needs = arguments[arguments.index("--original-needs") + 1] if "--original-needs" in arguments else None
    exit_code, output = main(
        sys.stdin.buffer.read(), original=lambda stdin: run_original(stdin, program),
        stack_runner=lambda stack, context: run_stack(stack, context, hook), label=hook.upper(), original_needs=needs)
    sys.stdout.buffer.write(output)
    sys.stdout.buffer.flush()
    sys.exit(exit_code)
