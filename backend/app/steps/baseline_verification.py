"""baseline-verification (17-LIFECYCLE-STEPS.md): builds a repository's projects and runs their tests, before any change, to
establish what passes today. Implemented here for the React / npm tech stack (`tech_stack` = "npm"); the .NET baseline is
run by the conversion's own runner (app.conversion.runner) and is not this step's.

The only step of the job `baseline-verification`. A person (the repository's owner) starts it, on the machine the repository
is registered on: it runs the repository's own `npm ci`, `npm run build` and `npm test` in each npm project's folder
(techstacks/npm/build.py), so it is never part of a scan.

Writes `baseline-verification.json`, which the repository page reads from the database (app.results): the toolchain check, and
per project each command's exit code, time and the tail of its output, with the test counts when the runner printed them. The
step completes whatever the verdict: it fails only when a run could not be made (an unknown repository, a stack that is not
switched on). A machine without the Node a project needs is a recorded `blocked`, not a failure.

Parameters: `repository_id`, `tech_stack` (default "npm"), `install_scripts` ("true" lets `npm ci` run install scripts).
"""
import json
import sys
from pathlib import Path

from sqlalchemy import text
from sqlalchemy.orm import sessionmaker

from app import models
from app.db import make_engine
from app.workflow.adapters.base import compute_checksum
from app.workflow.contract import StepContext, StepOutput, StepResult

ARTIFACT_TYPE = "baseline-verification"
ARTIFACT_VERSION = "1.0.0"


def _projects(db, build, repository, stack_id: str, root: Path) -> list[dict]:
    paths = db.execute(text("SELECT relative_path FROM projects WHERE repository_id = :r AND tech_stack_id = :s "
                            "ORDER BY relative_path"), {"r": repository.id, "s": stack_id}).scalars().all()
    return build.projects_engines(root, paths)


def verify(build, root: Path, projects: list[dict], install_scripts: bool, machine: dict | None = None,
           stack_id: str = "npm") -> dict:
    """The artifact body. Pure of the database: `projects` is [{path, enginesNode}] and `root` the checkout."""
    toolchain = build.check(machine if machine is not None else build.facts(), projects)
    blocked_paths = {p for need in toolchain["needs"] for p in need["projects"]}
    results = []
    for project in projects:
        if project["path"] in blocked_paths:
            results.append({"path": project["path"], "status": "blocked", "steps": [], "tests": None, "testRunner": None})
            continue
        run = build.run_project((root / project["path"]).parent, ignore_scripts=not install_scripts, repo_root=root)
        results.append({"path": project["path"], "status": "passed" if run["ok"] else "failed", "steps": run["steps"],
                        "tests": run["tests"], "testRunner": run["testRunner"]})
    totals = {"passed": 0, "failed": 0, "skipped": 0, "total": 0}
    for result in results:
        for key in totals:
            totals[key] += (result["tests"] or {}).get(key, 0)
    count = lambda status: sum(1 for r in results if r["status"] == status)
    return {"artifactType": ARTIFACT_TYPE, "artifactVersion": ARTIFACT_VERSION, "techStack": stack_id,
            "installScripts": install_scripts, "toolchain": {"ready": toolchain["ready"], "summary": toolchain["summary"],
                                                              "machine": toolchain["machine"]},
            "summary": {"projects": len(results), "passed": count("passed"), "failed": count("failed"),
                        "blocked": count("blocked"), "tests": totals},
            "projects": results}


def run(context: StepContext) -> StepResult:
    from app.techstacks import registry as stack_registry

    params = context.parameters
    repository_id, stack_id = params.get("repository_id"), params.get("tech_stack") or "npm"
    if not repository_id or not context.database_url:
        return StepResult(exit_status="FAILED", exit_message="repository_id is required")
    stack = stack_registry.pack(stack_id, needs="build.py")
    if stack is None:
        return StepResult(exit_status="FAILED", exit_message=f"'{stack_id}' is not a tech stack that is switched on and has a build")
    engine = make_engine(context.database_url)
    db = sessionmaker(bind=engine)()
    try:
        repository = db.get(models.Repository, repository_id)
        if repository is None:
            return StepResult(exit_status="FAILED", exit_message=f"repository '{repository_id}' does not exist")
        if not repository.local_path or not Path(repository.local_path).is_dir():
            return StepResult(exit_status="FAILED", exit_message="the repository's folder is not on this machine")
        root = Path(repository.local_path)
        build = stack_registry.pack_module(stack, "build")
        projects = _projects(db, build, repository, stack.id, root)
        if not projects:
            return StepResult(exit_status="FAILED", exit_message=f"the repository has no {stack.display_name} projects (run a scan first)")
        artifact = verify(build, root, projects, str(params.get("install_scripts", "")).lower() == "true", stack_id=stack.id)
        output_dir = Path(context.output_dir)
        output_dir.mkdir(parents=True, exist_ok=True)
        path = output_dir / "baseline-verification.json"
        path.write_text(json.dumps(artifact, sort_keys=True, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        s = artifact["summary"]
        return StepResult(
            exit_status="COMPLETED",
            exit_message=f"{s['projects']} project(s): {s['passed']} passed, {s['failed']} failed, {s['blocked']} blocked; "
                         f"tests {s['tests']['passed']} passed, {s['tests']['failed']} failed.",
            metrics={"read_count": s["projects"], "write_count": 1},
            outputs=[StepOutput(artifact_type=ARTIFACT_TYPE, artifact_version=ARTIFACT_VERSION, uri=path.as_uri(),
                                checksum=compute_checksum(path.as_uri()), metadata={})])
    except Exception as error:
        return StepResult(exit_status="FAILED", exit_message=f"baseline verification could not be made: {type(error).__name__}: {error}"[:2000])
    finally:
        db.close()
        engine.dispose()


if __name__ == "__main__":
    _context = StepContext.model_validate(json.load(sys.stdin))
    try:
        _result = run(_context)
    except Exception as exc:  # a "process"-style invocation must still emit valid JSON
        _result = StepResult(exit_status="FAILED", exit_message=f"{type(exc).__name__}: {exc}")
    sys.stdout.write(_result.model_dump_json())
