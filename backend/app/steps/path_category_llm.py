"""Lifecycle step path-category-llm: the LLM category mapping of the hardcoded paths (docs/38-PATH-CLASSIFICATION.md
Part F).

run: copies the repository's code to the run folder (RUNS_DIR/hardcoded-path-testing/<repository>/; the repository
itself is never touched), prepares the pack in that copy for every path used in the code (app.paths.llm: evidence,
prompt, a runbook per engine, the skill) and returns WAITING: the execution pauses here, in the same execution. A person runs the runbook in GitHub
Copilot or Claude Code, which writes answers.json in the pack folder.

poll (app.workflow.waiting, every minute): imports answers.json once it is there and valid, and the step completes
with the categories; the execution continues. When the wait (config wait_days, default settings.llm_mapping_wait_days)
runs out first, the step completes with an empty output and the execution continues without the categories.

Every scan asks about every path again: an earlier run's answers file is moved aside, never read again.
"""
import datetime
import json
import sys
from pathlib import Path

from sqlalchemy.orm import Session, sessionmaker

from app import models
from app.config import settings
from app.db import make_engine
from app.paths import llm
from app.workflow.adapters.base import compute_checksum
from app.workflow.contract import StepContext, StepOutput, StepResult

STEP_NAME = "path-category-llm"
ARTIFACT_TYPE = "path-category-mapping"
ARTIFACT_VERSION = "1.0.0"
WAIT_FILE = "waiting.json"                 # in the step's working folder: when the wait ends


def _now() -> datetime.datetime:
    return datetime.datetime.now(datetime.timezone.utc)


def _archive_answers(out: Path, previous: Path) -> None:
    """An earlier run's answers are not used again (rescan from scratch): moved to previous/<time>-answers.json, in the
    work folder, outside the copy of the code that every scan replaces."""
    stamp = _now().strftime("%Y%m%dT%H%M%S")
    for name in (llm.ANSWERS, llm.LAST_CHECK):
        f = out / name
        if f.is_file():
            previous.mkdir(parents=True, exist_ok=True)
            f.replace(previous / f"{stamp}-{name}")


def run(context: StepContext) -> StepResult:
    repository_id = context.parameters.get("repository_id")
    if not repository_id:
        return StepResult(exit_status="FAILED", exit_message=f"parameters.repository_id is required for {STEP_NAME}")
    if not context.database_url:
        return StepResult(exit_status="FAILED", exit_message="database_url is required")
    engine = make_engine(context.database_url)
    db = sessionmaker(bind=engine)()
    try:
        repository = db.get(models.Repository, repository_id)
        if repository is None:
            return StepResult(exit_status="FAILED", exit_message=f"repository '{repository_id}' does not exist")
        _archive_answers(llm.folder(repository), llm.work_folder(repository) / "previous")
        pack = llm.prepare(db, repository, force=True)
        if pack["state"] != "prepared":
            # Nothing to ask, or the pack could not be made: the execution goes on without the LLM.
            message = ("No path used in the code: nothing to ask the LLM." if pack["state"] == "nothing-waiting"
                       else f"LLM category mapping not prepared: {pack.get('message')}. Continued without it.")
            return _done(Path(context.output_dir), repository, pack["state"], message, {})
        days = float((context.config or {}).get("wait_days") or settings.llm_mapping_wait_days)
        until = _now() + datetime.timedelta(days=days)
        Path(context.working_dir, WAIT_FILE).write_text(json.dumps(
            {"until": until.isoformat(), "waitDays": days, "folder": pack["folder"], "packId": pack["packId"],
             "paths": pack["paths"]}, indent=2) + "\n", encoding="utf-8")
        return StepResult(
            exit_status="WAITING",
            exit_message=(f"Waiting for the LLM category mapping of {pack['paths']} path(s) until "
                          f"{until:%d %b %Y %H:%M} UTC: open {Path(pack['folder']).parent} (a copy of the code in the run "
                          "folder) and run the runbook there."),
            metrics={"read_count": pack["paths"], "write_count": 0, "skip_count": 0, "commit_count": 0})
    finally:
        db.close()
        engine.dispose()


def poll(db: Session, job: models.WfJobExecution, step: models.WfStepExecution) -> StepResult | None:
    """None while it still waits; the step's result once the answers are imported or the wait has run out."""
    instance = db.get(models.WfJobInstance, job.job_instance_id)
    repository = db.get(models.Repository, (instance.parameters or {}).get("repository_id"))
    if repository is None:
        return StepResult(exit_status="FAILED", exit_message="The repository no longer exists.")
    out = Path(step.working_dir) / "out"
    checked = llm.sync(db, repository)
    if not llm.waiting(db, repository.id):                     # every path answered (here, or by Check for answers)
        counts: dict = {}
        for row in llm.all_paths(db, repository.id):
            if row.method == "llm":
                counts[row.category] = counts.get(row.category, 0) + 1
        message = "LLM category mapping imported: " + ", ".join(f"{n} {c}" for c, n in sorted(counts.items()))
        return _done(out, repository, "answered", message + ".", dict(sorted(counts.items())))
    wait = json.loads(Path(step.working_dir, WAIT_FILE).read_text(encoding="utf-8"))
    if _now() >= datetime.datetime.fromisoformat(wait["until"]):
        return _done(out, repository, "timed-out",
                     f"No LLM answers within {wait['waitDays']:g} day(s): continued without the categories.", {})
    if checked["result"] == "imported":
        db.commit()                                            # part answered: kept, and the rest still waits
    return None


def _done(out: Path, repository: models.Repository, state: str, message: str, counts: dict) -> StepResult:
    """The step's output: what happened and the count per category (empty when no answers came)."""
    out.mkdir(parents=True, exist_ok=True)
    path = out / "path-category-mapping.json"
    path.write_text(json.dumps({"artifactVersion": ARTIFACT_VERSION, "repositoryId": str(repository.id),
                                "state": state, "byCategory": counts, "message": message}, indent=2) + "\n",
                    encoding="utf-8")
    total = sum(counts.values())
    return StepResult(
        exit_status="COMPLETED", exit_message=message,
        metrics={"read_count": total, "write_count": total, "skip_count": 0, "commit_count": 1 if total else 0},
        outputs=[StepOutput(artifact_type=ARTIFACT_TYPE, artifact_version=ARTIFACT_VERSION, uri=path.as_uri(),
                            checksum=compute_checksum(path.as_uri()),
                            metadata={"generated_at": _now().isoformat(), "state": state})])


if __name__ == "__main__":
    _context = StepContext.model_validate(json.load(sys.stdin))
    try:
        _result = run(_context)
    except Exception as exc:  # a "process"-style invocation must still emit valid JSON
        _result = StepResult(exit_status="FAILED", exit_message=f"{type(exc).__name__}: {exc}")
    sys.stdout.write(_result.model_dump_json())
