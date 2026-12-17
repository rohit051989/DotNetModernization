"""A changed conversion scope prepares a new conversion (36-COPILOT-ENHANCED-CONVERSION.md Part O, "A scope change").

Saving a scope that differs from the one saved before always prepares the repository's next conversion: the next
number, its own branch and worktree, whether or not the current conversion has been run. The current one is kept,
marked superseded by the new one, and never deleted. A rescan is unchanged: the full discovery job, which refreshes an
unrun conversion in place and keeps its number.

The new conversion does not rerun discovery. It runs only the steps that read the scope, as their own short job
(`conversion-rescope`, backend/app/jobs/conversion-rescope.yaml), on the latest completed discovery results. One step
reads it: conversion-preparation. Within it, the toolchain check (the projects in scope, app.toolchain), the package
step's plan (the kept projects' packages), the inputs of both engines and of an enabled extension (app.engine.inputs:
a project left out is not in the model), the conversion's own solution and out-of-scope notes (app.scope.files), the
record, and the stages that start at waiting (app.engine.stages). The steps of discovery do not read it: impact
analysis, item detection and risk scoring cover every project, and the work list marks a finding out of scope when it
is read (app.results.views), never stored.

Those results are only used when they are about the code as it is now. The save is refused, saying why and offering
a full rescan, when the latest discovery run failed (some steps' results would be older than others, app.results.
last_scan), when no discovery run has completed, when the repository's checkout has moved to another commit since
discovery scanned it, or while a discovery or a preparation of the repository is running.
"""
import datetime
from pathlib import Path

from sqlalchemy.orm import Session

from app import models

JOB = "conversion-rescope"
DISCOVERY = "phase0-repository-discovery"
RUNNING = ("STARTING", "STARTED", "WAITING")
REFUSED = "RESCAN_FIRST"
OFFER = " Rescan the repository (the full discovery), then save the scope again."


def _running(db: Session, repository_id) -> str | None:
    """The job of the repository that is running now (discovery or a preparation after a scope change), or None."""
    from app.workflow.runtime import service as runtime

    for job in (DISCOVERY, JOB):
        latest = runtime.list_executions(db, job_name=job, repository_id=str(repository_id), limit=1)
        if latest and latest[0].batch_status in RUNNING:
            return job
    return None


def refusal(db: Session, repository: models.Repository, *, running_ok: bool = False, checkout: str | None = None,
            host: str | None = None) -> str | None:
    """Why a new conversion must not be prepared from the latest discovery results now, ending with the offer of a
    rescan; None when it may. `running_ok`: the caller is the preparation job itself. `checkout` and `host`: the acting
    owner's clone and machine (app.repositories.owners): discovery results are shared per repository, so results that
    came from another clone or machine are refused too."""
    from app.conversion import gitops
    from app.results import last_scan

    if (failed := last_scan.failed_scan(db, repository.id)) is not None:
        where = f"at {failed['failed_step']}" if failed["failed_step"] else f"({failed['status'].lower()})"
        at = failed["at"].astimezone(datetime.timezone.utc) if failed["at"].tzinfo else failed["at"]
        return (f"Not saved: the latest discovery run failed {where} on {at:%Y-%m-%d %H:%M} UTC, so its results are a "
                "mix of new ones and an earlier run's, and a conversion is not prepared from them." + OFFER)
    if not running_ok and (job := _running(db, repository.id)):
        what = "Discovery" if job == DISCOVERY else "A conversion's preparation"
        return f"Not saved: {what} of this repository is running. Save the scope once it ends."
    if not repository.ingest_commit_sha or repository.last_scanned_at is None:
        return "Not saved: no discovery of this repository has completed, so there are no results to prepare from." + OFFER
    if checkout is not None:
        from app.auth import machine

        here = host or machine.hostname()
        same_host = bool(repository.registered_host) and machine.same(repository.registered_host, here)
        if not same_host or Path(repository.local_path or "").resolve() != Path(checkout).resolve():
            return (f"Not saved: the latest discovery scanned another clone ({repository.local_path} on "
                    f"{repository.registered_host or 'another machine'}), not yours ({checkout} on {here}), so its results "
                    "are not about the code your next conversion would start from." + OFFER)
    root = Path(repository.local_path or "")
    if not root.is_dir():
        return f"Not saved: the repository's folder {root} is not on this machine." + OFFER
    head = gitops.git(root, "rev-parse", "HEAD", check=False).strip()
    if head != repository.ingest_commit_sha:
        return (f"Not saved: the repository has moved since discovery scanned it (discovery scanned "
                f"{repository.ingest_commit_sha[:8]}, the checkout is at {head[:8] or 'no commit'}), so the latest "
                "results are not about the code a new conversion would start from." + OFFER)
    return None


def describe(change: dict) -> str:
    """'scope changed on <date> by <person>', as the Conversion tab and the records word it."""
    at = change.get("at") or ""
    try:
        day = datetime.datetime.fromisoformat(at).astimezone(datetime.timezone.utc).strftime("%Y-%m-%d")
    except ValueError:
        day = at[:10]
    return f"scope changed on {day} by {change.get('by') or 'someone'}"


def of_scope(db: Session, repository: models.Repository, owner_user_id=None) -> dict:
    """The scope change a new conversion records: the saved scope's version, who saved it, from which machine, when
    and why, and how many projects it leaves out."""
    from app.scope import service

    scope = service.row(db, repository, owner_user_id)
    if scope is None:
        return {"version": 0, "by": None, "on": None, "at": None, "reason": None, "excluded": 0}
    return {"version": scope.version, "by": scope.saved_by_name, "on": scope.saved_on,
            "at": scope.saved_at.isoformat(timespec="seconds") if scope.saved_at else None,
            "reason": scope.reason, "excluded": len(scope.excluded_projects or [])}
