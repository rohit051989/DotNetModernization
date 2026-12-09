"""Lifecycle step path-classification (docs/38-PATH-CLASSIFICATION.md; 17-LIFECYCLE-STEPS.md).

Every hardcoded path in the repository's C# code and configuration files: where it is, its path type (how it is
written: Windows absolute, UNC, FTP URI, named pipe...) by Regex rules, and where the code uses it. Its category is
the LLM's: every path is "Not categorised yet" until the step path-category-llm (app.steps.path_category_llm) has
run. The rules' own category is recorded for comparison only.

Deterministic: no LLM, no network. Reads the repository's files and the database's projects; writes hardcoded_paths
and the path-classification artifact.
"""
import datetime
import json
import sys
from pathlib import Path

from sqlalchemy.orm import sessionmaker

from app import models
from app.db import make_engine
from app.paths import service
from app.workflow.adapters.base import compute_checksum
from app.workflow.contract import StepContext, StepOutput, StepResult

STEP_NAME = "path-classification"
ARTIFACT_TYPE = "path-classification"
ARTIFACT_VERSION = "1.0.0"


def run(context: StepContext) -> StepResult:
    repository_id = context.parameters.get("repository_id")
    if not repository_id:
        return StepResult(exit_status="FAILED", exit_message="parameters.repository_id is required for path-classification")
    if not context.database_url:
        return StepResult(exit_status="FAILED", exit_message="database_url is required")

    engine = make_engine(context.database_url)
    db = sessionmaker(bind=engine)()
    try:
        repository = db.get(models.Repository, repository_id)
        if repository is None:
            return StepResult(exit_status="FAILED", exit_message=f"repository '{repository_id}' does not exist")
        artifact = {"artifactVersion": ARTIFACT_VERSION,
                    **service.classify_repository(db, repository, step_execution_id=context.step_execution_id)}
        db.commit()

        output_dir = Path(context.output_dir)
        output_dir.mkdir(parents=True, exist_ok=True)
        output_path = output_dir / "path-classification.json"
        output_path.write_text(json.dumps(artifact, sort_keys=True, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

        s = artifact["summary"]
        return StepResult(
            exit_status="COMPLETED",
            exit_message=exit_message(s),
            metrics={"read_count": s["paths"], "write_count": s["paths"], "skip_count": 0, "commit_count": 1},
            outputs=[StepOutput(
                artifact_type=ARTIFACT_TYPE, artifact_version=ARTIFACT_VERSION, uri=output_path.as_uri(),
                checksum=compute_checksum(output_path.as_uri()),
                metadata={"generated_at": datetime.datetime.now(datetime.timezone.utc).isoformat()})],
        )
    finally:
        db.close()
        engine.dispose()


def exit_message(summary: dict) -> str:
    """The step's one-line result, from the artifact's summary (service.artifact)."""
    by_category = ", ".join(f"{n} {c}" for c, n in summary["byCategory"].items()) or "none"
    return (f"Found {summary['paths']} hardcoded path(s): {by_category}. "
            f"{summary['byMethod'].get('pending', 0)} not categorised yet: the step path-category-llm decides their category.")


if __name__ == "__main__":
    _context = StepContext.model_validate(json.load(sys.stdin))
    try:
        _result = run(_context)
    except Exception as exc:  # a "process"-style invocation must still emit valid JSON
        _result = StepResult(exit_status="FAILED", exit_message=f"{type(exc).__name__}: {exc}")
    sys.stdout.write(_result.model_dump_json())
