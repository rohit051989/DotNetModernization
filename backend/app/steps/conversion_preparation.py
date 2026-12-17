"""conversion-preparation (17-LIFECYCLE-STEPS.md; 36-COPILOT-ENHANCED-CONVERSION.md Part N): the last step of the
per-repository discovery job. It prepares the repository's conversion for an engine with no command run by hand:
the branch and worktree, the package step, the engine's inputs under .github, and the runbook (app.engine.convert).

- A conversion starts from the commit this discovery run scanned.
- A rescan refreshes a conversion that has not been run yet (app.engine.convert.not_run_because: only the
  platform's commits beyond the baseline, and no tracked file modified or staged; an untracked file does not count),
  in place, onto that commit, with both engines' inputs. A conversion that has been run is left as it is; a person
  starts the next one from the UI, which runs this job with `new_conversion`: always a new conversion, no existing
  one changed. A kept conversion's real cause is recorded (`keptBecause`, `message`, the files in `details`).
- First, whether this machine has the runtimes and build tools the repository's baseline needs (app.toolchain,
  36-COPILOT-ENHANCED-CONVERSION.md Part P), recorded for its page.
- A baseline that does not build or pass its tests still gets a conversion: the package step is skipped, the reason
  recorded, and the package changes go to the engine as instructions. A machine that cannot run the baseline skips
  it at once, saying what is missing.
- Package lookups were answered by this run's dependency-assessment, so their age is not checked again.
- It never fails the discovery run. Whatever happens is recorded in `<RUNS_DIR>/<engagement>/<repository>/
  conversions/last-prepare.json`, which the Conversion section shows, and the step completes. A problem is recorded
  as a short `message` (what was refused, in how many files) with the full list in `details`.
- A secret value the inputs would quote is named by its file, key and line instead (app.engine.inputs.secrets): the
  preparation completes, and `warnings` says which generated files do so.
- A change whose approach has no engine guidance, and a default answer that would keep what cannot work on the target
  (packages.config on .NET 5 and later), are not instructions the engine follows: it is told not to make them. The
  preparation completes, and `incomplete` names each one, for the Conversion tab.

- It prepares in the repository's target conversion mode (app.engine.modes), when modes are configured: only that
  mode's inputs. A conversion is only refreshed in its own mode: when the target differs from the latest conversion's
  ("mixed" for one prepared with every input set), the next is prepared, and the latest is kept, marked superseded with
  both modes named (app.engine.convert.supersede). With modes configured, "Start the next conversion" marks the one
  before it superseded too ("new conversion started").

- After a scope change it is the only step of its own short job, conversion-rescope (app.scope.change): it prepares the
  next conversion from the latest completed discovery results, always a new one, records in it the scope change that
  created it, marks the conversion before it superseded, and records the change on the Activity tab. It first checks
  again that those results are still about the code as it is now; if not, it prepares nothing and says why.

Parameters: `prepare_conversion` (default true; the verifier's isolated re-discovery sets false), `new_conversion`
(default false), `scope_version` (set by conversion-rescope only: the saved scope's version).
"""
import datetime
import json
import sys
import traceback

from sqlalchemy.orm import sessionmaker

from app import models
from app.db import make_engine
from app.results import conversions as shared_conversions
from app.workflow.contract import StepContext, StepResult

LAST_PREPARE = "last-prepare.json"


def _now() -> str:
    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")


def record_attempt(engagement_id: str, slug: str, attempt: dict) -> None:
    from app.engine import convert

    home = convert.conversions_dir(engagement_id, slug)
    home.mkdir(parents=True, exist_ok=True)
    (home / LAST_PREPARE).write_text(json.dumps(attempt, indent=2, sort_keys=True) + "\n", encoding="utf-8", newline="\n")


def problem(error: Exception) -> tuple[str, list[str]]:
    """(a short summary: what was refused, and in how many files; the full list)."""
    from app.engine.inputs import NotSelfContained, SecretFound

    findings = getattr(error, "findings", None)
    if isinstance(error, (SecretFound, NotSelfContained)) and findings:
        files = sorted({f["file"] for f in findings})
        if isinstance(error, SecretFound):
            what = "a generated input would still contain a secret value"
            details = [f"{f['file']}: {f['check']} ({f['detail']})" for f in findings]
        else:
            what = "a generated input is not self-contained"
            details = [f"{f['file']}:{f['line']}: {f['check']} ({f['match']})" for f in findings]
        return (f"Refused, {what}: {len(findings)} finding(s) in {len(files)} file(s). Nothing was written.", details)
    from app.engine.convert import ResultsMixed
    from app.engine.modes import Unavailable

    if isinstance(error, (ResultsMixed, scope_change_refused, Unavailable)):      # already a sentence that says what to do
        return str(error), []
    lines = [line for line in str(error).splitlines() if line.strip()] or [""]
    return f"{type(error).__name__}: {lines[0]}"[:300], [line.strip() for line in lines[1:]]


def warnings_of(result: dict) -> dict | None:
    """{summary, details} for the generated inputs that name a secret value by reference, or None."""
    named = result.get("secretReferences") or []
    if not named:
        return None
    total = sum(w["references"] for w in named)
    return {"summary": f"{total} secret value(s) named by file, key and line instead of quoted, in {len(named)} "
                       "generated file(s)",
            "details": [f"{w['file']}: {w['references']} reference(s)" for w in named]}


def _check_toolchain(db, repository) -> None:
    """Whether this machine has the runtimes and build tools the repository's baseline needs (app.toolchain, Part P),
    recorded for its page before any conversion. Never fails the step."""
    from app.toolchain import service as toolchain

    try:
        toolchain.record(db, repository)
        db.commit()
    except Exception:
        db.rollback()


class scope_change_refused(RuntimeError):     # noqa: N801 - read as a sentence where it is raised
    """The latest discovery results are not about the code as it is now: no conversion prepared after a scope change."""


def _record_scope_change(db, repository, number: int, previous: int | None, change: dict) -> None:
    """The new conversion's record says the scope change that created it; the one before it is marked superseded by
    it, with the change of mode too when there was one (app.engine.convert.record_scope_change); and the Activity tab
    records it, as the platform's own work."""
    from app.auth import activity
    from app.engine import convert
    from app.scope import change as scope_change

    convert.record_scope_change(repository, number, previous, change)
    activity.record(db, "prepare conversion after scope change", "conversion_scope", str(repository.id),
                    summary=f"conversion {number} prepared with scope version {change['version']} "
                            f"({scope_change.describe(change)})"
                            + (f"; conversion {previous} kept, superseded by it" if previous is not None else ""))
    db.commit()


def _superseded(repository, number: int) -> dict | None:
    """{number, reason, why} of the conversion `number` superseded (app.engine.convert.supersede), or None: `why` says it
    in words, as the Conversion tab does."""
    from app.engine import convert

    for rec in reversed(convert.records(repository.engagement_id, repository.slug)):
        by = rec.get("supersededBy") or {}
        if by.get("number") == number:
            return {"number": rec["number"], "reason": by.get("reason"), "why": convert.superseded_why(by)}
    return None


def acting_owner(db, repository, job_execution_id) -> str | None:
    """The owner the person who queued this job acts as (app.repositories.owners): themselves when they own the
    repository, an admin's the first owner; the repository's owner from before when the job names no one."""
    import uuid

    from app.auth import actor as actors
    from app.repositories import owners

    try:
        execution = db.get(models.WfJobExecution, uuid.UUID(str(job_execution_id))) if job_execution_id else None
    except ValueError:
        execution = None
    user = db.get(models.User, execution.queued_by_user_id) if execution is not None and execution.queued_by_user_id else None
    person = actors.Actor(user_id=user.id, login=user.login, name=user.name, role=user.role,
                          hostname=execution.queued_by_host) if user is not None else None
    owner = owners.acting(db, repository, person) if person is not None else None
    owner = owner or owners.legacy_owner(repository)
    return str(owner) if owner else None


def run(context: StepContext) -> StepResult:
    params = context.parameters
    if params.get("prepare_conversion", True) in (False, "false", "False", 0):
        return StepResult(exit_status="NOOP", exit_message="not asked to prepare a conversion (prepare_conversion=false)")
    repository_id = params.get("repository_id")
    if not repository_id or not context.database_url:
        return StepResult(exit_status="NOOP", exit_message="no repository or database: nothing to prepare")

    from app.engine import convert

    engine = make_engine(context.database_url)
    db = sessionmaker(bind=engine)()
    rescope = params.get("scope_version") not in (None, "")
    attempt = {"at": _now(), "jobExecutionId": context.job_execution_id,
               "newConversion": rescope or params.get("new_conversion") in (True, "true", "True", 1)}
    repository = None
    try:
        repository = db.get(models.Repository, repository_id)
        if repository is None:
            return StepResult(exit_status="NOOP", exit_message=f"repository '{repository_id}' does not exist")
        change, previous = None, None
        owner = acting_owner(db, repository, context.job_execution_id)
        attempt["owner"] = owner
        if rescope:
            from app.scope import change as scope_change

            # The save checked this; the checkout may have moved since. Prepared from results about other code, never.
            if refused := scope_change.refusal(db, repository, running_ok=True):
                raise scope_change_refused(refused.replace("Not saved: ", "Not prepared: ", 1))
            change = scope_change.of_scope(db, repository, owner)
            attempt["scopeChange"] = change
            # The owner's own latest conversion on this machine: a scope change never supersedes another owner's.
            previous = (convert.owner_records(repository, owner) or [{}])[-1].get("number")
        _check_toolchain(db, repository)
        # A rescan's preparation refreshes an unrun conversion (keep); "Start the next conversion" and a scope change
        # always make a new one (next). A scope change reuses the latest discovery's package lookups, as it reuses the
        # rest of its results: their age is not checked again (a rescan answers them afresh); advisories still are.
        result = convert.prepare(db, repository.engagement_id, repository.slug,
                                 when_run="next" if attempt["newConversion"] else "keep",
                                 lookups_from_discovery=True,
                                 cause="scope" if rescope else "next" if attempt["newConversion"] else "rescan",
                                 owner_user_id=owner)
        step = result.get("packageStep") or {}
        attempt.update(status=result["action"], number=result.get("number"), branch=result.get("branch"),
                       message=result.get("reason") or (
                           f"conversion {result['number']} {result['action']}: {result['branch']} from "
                           f"{result['baseline'][:8]} ({result['baselineFrom']}) at {result['head'][:8]}"
                           + (f"; package step skipped: {step['skipped']}" if step.get("skipped") else
                              f"; package step {step.get('cycles', 0)} cycle(s)" if result["action"] != "kept" else "")))
        if result["action"] == "kept":
            # Its real cause (app.engine.convert.prepare): commits beyond the inputs, uncommitted changes to tracked
            # files, or untracked files where the new inputs would go; the files named in `details`.
            attempt.update(keptBecause=result.get("keptBecause"), details=result.get("reasonDetails") or [])
        if warned := warnings_of(result):
            attempt["warnings"] = warned
        if result["action"] != "kept" and result.get("incompleteInputs"):
            # Changes the engine is told not to make for want of an instruction, each named: the person preparing the
            # conversion sees the inputs are incomplete before running it.
            attempt["incomplete"] = result["incompleteInputs"]
        if change is not None and result["action"] == "prepared":
            _record_scope_change(db, repository, result["number"], previous, change)
        # The conversion mode it was prepared with (app.engine.modes), and what superseded the one before it.
        if result.get("action") != "kept":
            from app.engine import modes

            attempt["mode"] = modes.of_record(result)
        if result["action"] == "prepared" and (superseded := _superseded(repository, result["number"])):
            attempt["superseded"] = superseded
            attempt["message"] += f"; conversion {superseded['number']} superseded ({superseded['why']})"
        record_attempt(repository.engagement_id, repository.slug, attempt)
        shared_conversions.publish_after_step(db, repository)
        return StepResult(exit_status="COMPLETED", exit_message=attempt["message"])
    except Exception as error:   # never fails the discovery run: recorded, and the step completes
        db.rollback()
        summary, details = problem(error)
        attempt.update(status="failed", message=summary, details=details, detail=traceback.format_exc(limit=8))
        if repository is not None:
            try:
                record_attempt(repository.engagement_id, repository.slug, attempt)
            except OSError:
                pass
            shared_conversions.publish_after_step(db, repository)
        return StepResult(exit_status="COMPLETED", exit_message=f"conversion not prepared: {attempt['message']}"[:2000])
    finally:
        db.close()
        engine.dispose()


if __name__ == "__main__":
    _context = StepContext.model_validate(json.load(sys.stdin))
    try:
        _result = run(_context)
    except Exception as exc:  # a "process"-style invocation must still emit valid JSON
        _result = StepResult(exit_status="COMPLETED", exit_message=f"conversion not prepared: {type(exc).__name__}: {exc}")
    sys.stdout.write(_result.model_dump_json())
