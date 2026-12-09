"""Steps that wait for something outside the platform (docs/38-PATH-CLASSIFICATION.md Part F).

A step may return exit status WAITING: the engine records the step and its execution as WAITING and the run pauses
there, in the same execution (app.workflow.runtime.executor). This module continues it. Every WAITING execution queued
on this machine is checked: its waiting step's own `poll(session, job_execution, step_execution)`, beside the step's
entrypoint, returns None while it still waits, or the step's StepResult once it is resolved (its answers arrived, or
its waiting time ran out). The step is then ended with that result, its outputs recorded like any step's, and the same
execution continues from the next step. A result that fails ends the execution as a failed step would.

Checked every `waiting_poll_seconds` by a thread the backend starts (app.main), and on request (Check now). One check
at a time: a lock keeps two from continuing the same execution.
"""
import datetime
import importlib
import logging
import threading

from sqlalchemy.orm import Session

from app import models
from app.config import settings
from app.workflow.contract import StepResult
from app.workflow.definition.model import JobDefinitionFile
from app.workflow.runtime import executor

log = logging.getLogger("app.workflow.waiting")
_LOCK = threading.Lock()


def _poll_function(db: Session, step: models.WfStepExecution):
    registration = db.get(models.WfStepRegistration, step.step_name)
    entrypoint = ((registration.adapter_config or {}) if registration else {}).get("entrypoint") or ""
    if ":" not in entrypoint:
        return None
    return getattr(importlib.import_module(entrypoint.split(":", 1)[0]), "poll", None)


def waiting_step(db: Session, job: models.WfJobExecution) -> models.WfStepExecution | None:
    return (db.query(models.WfStepExecution).filter_by(job_execution_id=job.id, batch_status="WAITING")
            .order_by(models.WfStepExecution.started_at.desc()).first())


def finish(db: Session, job: models.WfJobExecution, step: models.WfStepExecution, result: StepResult) -> bool:
    """Ends the waiting step with its result; True when the execution goes on, False when the result failed it."""
    now = datetime.datetime.now(datetime.timezone.utc)
    ok = result.exit_status in ("COMPLETED", "NOOP")
    step.batch_status = "COMPLETED" if ok else "FAILED"
    step.exit_status = result.exit_status
    step.exit_message = result.exit_message
    step.read_count, step.write_count = result.metrics.read_count, result.metrics.write_count
    step.skip_count, step.commit_count = result.metrics.skip_count, result.metrics.commit_count
    step.ended_at = now
    if result.outputs:
        executor._register_artifacts(db, step, job, result.outputs)
    if not ok:
        job.batch_status, job.exit_status, job.exit_message, job.ended_at = "FAILED", "FAILED", result.exit_message, now
    db.flush()
    return ok


def continue_execution(db: Session, job: models.WfJobExecution) -> models.WfJobExecution:
    """Runs the same execution on from the first step not completed in it."""
    instance = db.get(models.WfJobInstance, job.job_instance_id)
    definition = JobDefinitionFile.model_validate(db.get(models.WfJobDefinition, job.job_definition_id).definition)
    return executor.run_execution(db, job, instance, definition, checkpoint=db.commit)


def check(db: Session, execution_id=None) -> list[str]:
    """Checks every WAITING execution queued on this machine (or only `execution_id`); continues each one resolved.
    Returns the ids of the executions it continued."""
    continued = []
    with _LOCK:
        query = db.query(models.WfJobExecution).filter_by(batch_status="WAITING")
        if execution_id is not None:
            query = query.filter(models.WfJobExecution.id == execution_id)
        for job in query.all():
            try:
                executor.ensure_local(job)
            except executor.ForeignJob:
                continue                                 # another machine's: its own backend checks it
            step = waiting_step(db, job)
            poll = _poll_function(db, step) if step is not None else None
            if poll is None:
                continue
            result = poll(db, job, step)
            if result is None:
                db.rollback()                            # still waiting: nothing recorded
                continue
            if finish(db, job, step, result):
                db.commit()
                continue_execution(db, job)
            db.commit()
            continued.append(str(job.id))
    return continued


class Watcher:
    """Checks the waiting executions every `waiting_poll_seconds`, in a daemon thread the backend starts."""

    def __init__(self, seconds: float | None = None) -> None:
        self.seconds = seconds or settings.waiting_poll_seconds
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        self._thread = threading.Thread(target=self._run, name="waiting-steps", daemon=True)
        self._thread.start()

    def _run(self) -> None:
        from app.db import SessionLocal

        while not self._stop.wait(self.seconds):
            db = SessionLocal()
            try:
                check(db)
            except Exception:                            # a failed check must not stop the platform; the next one retries
                db.rollback()
                log.exception("checking the waiting steps failed")
            finally:
                db.close()

    def stop(self) -> None:
        self._stop.set()
