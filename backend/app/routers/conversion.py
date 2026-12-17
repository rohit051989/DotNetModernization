"""The repository page's Conversion section — 34-CONVERSION-ARCHITECTURE.md C4
and Part E: a plan, its units in order with status, commit, failure reason
and evidence links, and the unit tests before (the baseline) and after (the
latest committed unit).

Evidence is files under the plan's directory, each recorded with its sha256
(app/conversion/evidence.py). The evidence endpoint serves only a path the
plan records, and only while the file still has the recorded hash — a link is
never more than the evidence it points at.

Conversions live on the machine their repository was registered on. Every
other machine reads them from the database (app.results.conversions), as that
machine last published them, and is told where the evidence is instead of being
given links that cannot work.
"""

import mimetypes
import uuid
from pathlib import Path
from urllib.parse import quote

from fastapi import APIRouter, BackgroundTasks, Body, Depends, Header, Query
from fastapi.responses import FileResponse
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app import models
from app.conversion import evidence as evidence_files
from app.db import get_db
from app.auth import machine
from app.engine import modes
from app.errors import ErrorResponse, error
from app.results import conversions as shared, held

router = APIRouter(prefix="/api", tags=["Conversion"])


class EvidenceLinkOut(BaseModel):
    kind: str
    path: str
    sha256: str
    url: str
    project: str | None = None
    held_on: str | None = None          # the file is on another machine: where, instead of a link that cannot work


class TestTotalsOut(BaseModel):
    total: int
    passed: int
    failed: int
    skipped: int
    failed_tests: list[str]


class TestRunOut(BaseModel):
    commit: str | None
    sequence: int | None
    framework: str | None
    tests: dict[str, TestTotalsOut]
    total: int
    passed: int
    evidence: list[EvidenceLinkOut]


class BaselineOut(TestRunOut):
    passed_baseline: bool
    failure: str | None


class UnitDependencyOut(BaseModel):
    sequence: int
    reason: str


class ConversionUnitOut(BaseModel):
    sequence: int
    unit_id: str
    recipe_id: str
    step_id: str
    approach_id: str
    approach_version: str
    automation_class: str
    title: str
    # For packages that move as one unit: why they only resolve together.
    together_because: str | None
    status: str
    status_reason: str | None
    order_reason: str
    depends_on: list[UnitDependencyOut]
    commit_sha: str | None
    tests: dict[str, str] | None
    evidence: list[EvidenceLinkOut]


class PlanOut(BaseModel):
    id: uuid.UUID
    status: str
    status_reason: str | None
    branch: str
    worktree_path: str
    legacy_commit: str
    from_framework: str | None
    target_framework: str
    tip_framework: str | None
    tip_commit: str | None
    created_at: str
    completed_at: str | None
    exclusions: list[dict]


class PlanSummaryOut(BaseModel):
    id: uuid.UUID
    status: str
    created_at: str


class RepositoryConversionOut(BaseModel):
    plan: PlanOut
    counts: dict[str, int]
    automation: dict[str, int]
    baseline: BaselineOut | None
    latest: TestRunOut | None
    units: list[ConversionUnitOut]
    plans: list[PlanSummaryOut]


def _links(plan: models.ConversionPlan, records: list[dict], held_on: str | None = None) -> list[EvidenceLinkOut]:
    return [EvidenceLinkOut(kind=r["kind"], path=r["path"], sha256=r["sha256"], project=r.get("project"),
                            url=f"/api/conversion/plans/{plan.id}/evidence?path={quote(r['path'])}", held_on=held_on)
            for r in records if r.get("path") and r.get("sha256")]


def _held_on(db: Session, repo: models.Repository) -> str | None:
    """Where the repository's conversion files are, when that is another machine."""
    return held.repository_where(db, repo) if held.elsewhere(repo.registered_host) else None


def _tests(records: list[dict]) -> dict[str, TestTotalsOut]:
    return {r["project"]: TestTotalsOut(total=r["total"], passed=r["passed"], failed=r["failed"], skipped=r["skipped"],
                                        failed_tests=r.get("failed_tests") or [])
            for r in records if r.get("kind") == "test_results"}


def _title(unit: models.ConversionUnit) -> str:
    """The target's title (plans from this change on), or one built from it."""
    t = unit.target or {}
    if t.get("title"):
        return t["title"]
    if unit.approach_id == "retarget-tfm":
        return f"Retarget {t.get('from')} -> {t.get('to')}"
    return f"{t.get('package_id')} {t.get('from')} -> {t.get('to')} ({t.get('project')})"


def _repository(db: Session, repository_id: uuid.UUID) -> models.Repository:
    repo = db.get(models.Repository, repository_id)
    if repo is None or repo.deleted_at is not None:
        raise error(404, f"Repository '{repository_id}' not found", code="NOT_FOUND")
    return repo


@router.get(
    "/repositories/{repository_id}/conversion",
    response_model=RepositoryConversionOut,
    summary="A repository's conversion plan, its units and the tests before and after",
    operation_id="get_repository_conversion",
    responses={404: {"model": ErrorResponse, "description": "Repository or plan not found."},
               409: {"model": ErrorResponse, "description": "No conversion plan for this repository yet."}},
)
def get_repository_conversion(repository_id: uuid.UUID, plan_id: uuid.UUID | None = Query(None), db: Session = Depends(get_db)):
    repo = _repository(db, repository_id)
    where = _held_on(db, repo)
    plans = (db.query(models.ConversionPlan).filter_by(repository_id=repository_id)
             .order_by(models.ConversionPlan.created_at.desc()).all())
    if not plans:
        raise error(409, "No conversion plan for this repository yet.", code="NO_PLAN")
    plan = next((p for p in plans if p.id == plan_id), None) if plan_id else plans[0]
    if plan is None:
        raise error(404, f"Plan '{plan_id}' is not a plan of this repository", code="NOT_FOUND")

    units = db.query(models.ConversionUnit).filter_by(plan_id=plan.id).order_by(models.ConversionUnit.sequence).all()
    ordering = plan.ordering or {}
    counts: dict[str, int] = {}
    automation: dict[str, int] = {}
    out_units = []
    for u in units:
        counts[u.status] = counts.get(u.status, 0) + 1
        automation[u.automation_class] = automation.get(u.automation_class, 0) + 1
        tests = _tests(u.evidence or [])
        out_units.append(ConversionUnitOut(
            sequence=u.sequence, unit_id=u.unit_id, recipe_id=u.recipe_id, step_id=u.step_id, approach_id=u.approach_id,
            approach_version=u.approach_version, automation_class=u.automation_class, title=_title(u),
            together_because=(u.target or {}).get("group_reason"), status=u.status,
            status_reason=u.status_reason, order_reason=u.order_reason,
            depends_on=[UnitDependencyOut(**d) for d in (u.depends_on or [])], commit_sha=u.commit_sha,
            tests={p: f"{t.passed}/{t.total}" for p, t in tests.items()} or None, evidence=_links(plan, u.evidence or [], where)))

    baseline = None
    if plan.baseline:
        b = plan.baseline
        tests = _tests(b.get("evidence") or [])
        baseline = BaselineOut(
            commit=b.get("commit"), sequence=None, framework=ordering.get("from"), tests=tests,
            total=sum(t.total for t in tests.values()), passed=sum(t.passed for t in tests.values()),
            evidence=_links(plan, b.get("evidence") or [], where), passed_baseline=bool(b.get("passed")), failure=b.get("failure"))

    committed = [u for u in units if u.status == "committed"]
    retargeted = any(u.approach_id == "retarget-tfm" and u.status == "committed" for u in units)
    tip_framework = ordering.get("to") if retargeted else ordering.get("from")
    latest = None
    if committed:
        last = committed[-1]
        tests = _tests(last.evidence or [])
        latest = TestRunOut(commit=last.commit_sha, sequence=last.sequence, framework=tip_framework, tests=tests,
                            total=sum(t.total for t in tests.values()), passed=sum(t.passed for t in tests.values()),
                            evidence=_links(plan, [r for r in last.evidence or [] if r.get("kind") in ("test_results", "test_log")], where))

    return RepositoryConversionOut(
        plan=PlanOut(id=plan.id, status=plan.status, status_reason=plan.status_reason, branch=plan.branch,
                     worktree_path=plan.worktree_path, legacy_commit=plan.legacy_commit, from_framework=ordering.get("from"),
                     target_framework=plan.target_framework, tip_framework=tip_framework if committed else None,
                     tip_commit=committed[-1].commit_sha if committed else None, created_at=plan.created_at.isoformat(),
                     completed_at=plan.completed_at.isoformat() if plan.completed_at else None, exclusions=plan.exclusions or []),
        counts=counts, automation=automation, baseline=baseline, latest=latest, units=out_units,
        plans=[PlanSummaryOut(id=p.id, status=p.status, created_at=p.created_at.isoformat()) for p in plans])


@router.get(
    "/conversion/plans/{plan_id}/evidence",
    summary="One evidence file of a conversion plan, if it still has its recorded sha256",
    operation_id="get_conversion_evidence",
    responses={404: {"model": ErrorResponse, "description": "No such plan, or the path is not evidence it records, or the file is gone."},
               409: {"model": ErrorResponse, "description": "The file no longer has the recorded sha256."}},
)
def get_conversion_evidence(plan_id: uuid.UUID, path: str = Query(..., min_length=1), db: Session = Depends(get_db)):
    plan = db.get(models.ConversionPlan, plan_id)
    if plan is None:
        raise error(404, f"Plan '{plan_id}' not found", code="NOT_FOUND")
    records = list((plan.baseline or {}).get("evidence") or [])
    for unit in db.query(models.ConversionUnit).filter_by(plan_id=plan.id):
        records.extend(unit.evidence or [])
    record = next((r for r in records if r.get("path") == path), None)
    if record is None:
        raise error(404, f"'{path}' is not evidence this plan records", code="NOT_EVIDENCE")
    plan_dir = Path(plan.worktree_path).parent
    file = (plan_dir / record["path"]).resolve()
    if plan_dir.resolve() not in file.parents or not file.is_file():
        repo = db.get(models.Repository, plan.repository_id)
        where = _held_on(db, repo) if repo is not None else None
        if where:
            raise error(404, f"{record['path']} is {where}: evidence stays with the conversion it proves.",
                        code=held.LOCAL_ONLY)
        raise error(404, f"Evidence file is missing: {record['path']}", code="EVIDENCE_FILE_MISSING")
    if not evidence_files.verify(record, plan_dir):
        raise error(409, f"{record['path']} no longer has the recorded sha256 {record['sha256']}", code="CHECKSUM_MISMATCH")
    media = {".log": "text/plain", ".diff": "text/plain", ".trx": "application/xml", ".json": "application/json"}.get(
        file.suffix.lower()) or mimetypes.guess_type(file.name)[0] or "application/octet-stream"
    return FileResponse(file, media_type=f"{media}; charset=utf-8" if media.startswith("text/") else media,
                        headers={"Content-Disposition": f'inline; filename="{file.name}"'})


# ---------------------------------------------------------------- the current conversion (36-COPILOT Part N)

_DISCOVERY_JOB = "phase0-repository-discovery"
_VERIFICATION_JOB = "conversion-verification"
_BASELINE_JOB = "baseline-verification"
_RESCOPE_JOB = "conversion-rescope"         # a scope change's preparation, without discovery (app.scope.change)


class PrepareWarningsOut(BaseModel):
    summary: str
    details: list[str] = []


class PrepareAttemptOut(BaseModel):
    at: str | None = None
    status: str | None = None          # prepared, refreshed, kept, failed
    message: str | None = None         # a short summary: what was refused, and in how many files
    details: list[str] = []            # the full list behind it
    warnings: PrepareWarningsOut | None = None      # prepared, with secret values named by reference
    # Prepared, with changes (or a default answer) that have no instruction yet: told not to change them, each named.
    incomplete: PrepareWarningsOut | None = None
    number: int | None = None
    jobExecutionId: str | None = None
    # A kept conversion's cause: "run" (commits beyond its inputs), "tracked changes" or "collision" (details names
    # the files).
    keptBecause: str | None = None
    # A preparation after a scope change (app.scope.change): the scope change it was asked for.
    scopeChange: dict | None = None


class VerificationOut(BaseModel):
    verdict: str
    reasons: list[str]
    verifiedAt: str
    tip: str
    markdown: str
    current: bool                       # made of the branch's current head


class JobRefOut(BaseModel):
    job_execution_id: str
    batch_status: str
    exit_status: str | None = None
    exit_message: str | None = None


class CurrentConversionOut(BaseModel):
    number: int | None = None
    state: str | None = None            # prepared, run or verified
    branch: str | None = None
    worktree: str | None = None
    baseline: str | None = None
    head: str | None = None
    commits_beyond_inputs: int = 0
    uncommitted: list[str] = []
    runbook_path: str | None = None
    runbook: str | None = None
    opening_message: str | None = None
    prepared_at: str | None = None
    package_step: dict = {}
    left_for_agent: dict = {}
    verify_refusal: str | None = None
    verification: VerificationOut | None = None
    verification_job: JobRefOut | None = None
    last_prepare: PrepareAttemptOut | None = None
    discovery_job: JobRefOut | None = None
    preparation_job: JobRefOut | None = None    # the latest preparation after a scope change (conversion-rescope)
    held: "ConversionsHeldOut | None" = None


class LaunchedOut(BaseModel):
    job_execution_id: str


class PlanRefOut(BaseModel):
    id: str
    status: str
    created_at: str


class ConversionEntryOut(BaseModel):
    """One conversion of the repository, as the Conversion section lists it."""
    number: int
    branch: str
    state: str                          # prepared, run, verified or removed (a superseded one nobody ran)
    baseline: str                       # the commit it starts from
    baseline_from: str | None = None    # "the commit discovery scanned", "the --baseline given", ...
    scanned_at: str | None = None
    head: str | None = None
    commits_beyond_inputs: int = 0
    uncommitted: list[str] = []
    untracked: list[str] = []           # untracked files a person left: listed, never a reason it counts as run
    run_because: str | None = None      # why it counts as run (app.engine.convert.not_run_because); None: not run
    # Prepared before both engines: {engine it has, missing, how to add the missing one}; None when it has both.
    one_engine: dict | None = None
    worktree: str
    prepared_at: str | None = None
    runbook_path: str
    runbook: str | None = None
    opening_message: str | None = None
    package_step: dict = {}
    left_for_agent: dict = {}
    verify_refusal: str | None = None
    verification: VerificationOut | None = None
    verifying: bool = False             # a verification job of this conversion is running
    plan: PlanRefOut | None = None      # the package step's plan whose units this conversion reports
    superseded_plans: list[PlanRefOut] = []   # plans of earlier preparations of this conversion, since refreshed
    scope: dict = {}                    # the scope it was prepared with: {left_out, projects, build, not_converted}
    # Both engines (Part Q): {engine: {prepared, usable, unsafe, notPrepared, opening, runbook}}, each one's own first
    # message and runbook (the shared header and its section). A conversion from before has one engine prepared.
    engines: dict = {}
    assistant: str | None = None        # which assistant did the conversion, as Verify recorded it
    assistant_name: str | None = None   # its name: an engine's, or the external tool's display name
    # The stages (app.engine.stages): review, external preparation (when the repository's machine enables it) and
    # conversion, each {stage, name, status, reason, details, evidence, result, version, updatedBy, updatedAt}; the
    # first not completed or skipped is current. Only the current stage's runbook is sent: the conversion's (`engines`'
    # runbooks and first messages, `runbook`, `opening_message`) once the stages before it are completed or skipped.
    stages: list[dict] = []
    current_stage: str | None = None
    stage_runbooks: dict = {}           # {review: {engine: text}} or {external: text}, for the current stage only
    external_conversion: dict | None = None   # {name, runbook}: the external tool's conversion section, when current
    # An installation-specific extension's path (app.extensions), when one is enabled: [{id, name, prepared, notPrepared,
    # needsDecision, runbook, check}], offered straight after preparation, whatever the stage. [] without one.
    extensions: list[dict] = []
    # A scope change (app.scope.change): the one that created this conversion ({version, by, on, at, reason, excluded,
    # supersedes}), and the later conversion that superseded this one ({number, reason, reasons, scopeVersion, mode, by,
    # on, at}; app.engine.convert.supersede).
    scope_change: dict | None = None
    superseded_by: dict | None = None
    # Removed from the Conversion tab (app.engine.convert.remove_superseded): {by, on, at, worktree, branch}. Its
    # worktree and branch are gone; its record, runbook and stages stay.
    removed: dict | None = None
    # The conversion mode it was prepared with (app.engine.modes): only its inputs, runbook sections and review stage;
    # "mixed" for one prepared with every input set. `mode_change`: the change of mode that created it ({from,
    # fromName, to, toName, by, on, at, supersedes}).
    mode: str = "mixed"
    mode_name: str | None = None
    mode_change: dict | None = None
    # The repository's own CLAUDE.md, CLAUDE.local.md or .claude/, when its mode is an extension's that runs in Claude
    # Code: Claude Code reads them during the run, and the tab warns.
    own_claude_context: list[str] = []
    # {assistant: name} Verify offers for this conversion: its mode's (and the external tool's while enabled).
    assistants: dict = {}
    # Whose it is and the machine its files are on (app.repositories.owners). `held_on`: set for a conversion on
    # another machine, shown as that machine last published it, read-only here.
    owner_user_id: str | None = None
    owner_name: str | None = None
    machine: str | None = None
    held_on: str | None = None
    published_at: str | None = None


class InstructionOut(BaseModel):
    name: str                           # its path in the worktree, e.g. .github/upgrades/skills/applying-x.md
    # Its full path in the conversion's worktree, on this machine; None for a conversion on another machine, whose
    # files are there (held_on): its text is still sent, as that machine last published it.
    path: str | None = None
    title: str                          # its first heading: "<resolution> — <change>"
    text: str
    held_on: str | None = None          # whose machine has the file, when it is another machine


class NextConversionOut(BaseModel):
    """What "Start the next conversion" would do: discovery scans the repository's current commit, and the new
    conversion starts from that commit."""
    number: int
    branch: str
    starts_from: str | None = None      # the checkout's HEAD now: what discovery will scan
    starts_from_subject: str | None = None
    last_scanned: str | None = None     # the commit the last discovery scanned
    last_scanned_at: str | None = None


class SupersededOut(BaseModel):
    """The conversions a scope change superseded: kept as they are, listed below the current ones."""
    count: int = 0
    never_run: int = 0                      # of them, the ones nobody ran (still prepared), removed ones excluded
    removed: int = 0                        # of them, the ones removed (their worktree and branch deleted)


class ConversionsOut(BaseModel):
    conversions: list[ConversionEntryOut]   # newest first, superseded ones included (each says so)
    superseded: SupersededOut = SupersededOut()
    next: NextConversionOut
    last_prepare: PrepareAttemptOut | None = None
    discovery_job: JobRefOut | None = None
    preparation_job: JobRefOut | None = None     # the latest preparation after a scope change (conversion-rescope)
    verification_job: JobRefOut | None = None
    other_plans: list[PlanRefOut] = []       # package-step plans not tied to a conversion (experiments)
    held: "ConversionsHeldOut | None" = None  # on another machine: as it last published them
    # {assistant: name} Verify offers here: both engines, and the external tool while this machine enables it.
    assistants: dict = {}
    # Conversion modes (app.engine.modes): [{id, name}] configured, [] with the feature off; and the repository's last
    # choice, {mode, name, by, on, at}, or None. Start the next conversion asks only with several modes.
    modes: list[dict] = []
    mode_choice: dict | None = None
    # The owner the person reading acts as (app.repositories.owners), this machine, and whether that owner has a
    # conversion on it: without one, a rescan, a scope change and Start the next conversion all run discovery and
    # prepare the next number.
    acting_owner: str | None = None
    here: str | None = None
    has_conversion_here: bool = False


def _job_ref(db: Session, job_name: str, repository_id: uuid.UUID) -> JobRefOut | None:
    from app.workflow.runtime import service as runtime_service

    latest = runtime_service.list_executions(db, job_name=job_name, repository_id=str(repository_id), limit=1)
    if not latest:
        return None
    e = latest[0]
    return JobRefOut(job_execution_id=str(e.id), batch_status=e.batch_status, exit_status=e.exit_status,
                     exit_message=e.exit_message)


def _launch(db: Session, background_tasks: BackgroundTasks, job_name: str, parameters: dict) -> str:
    """Synchronous creation, asynchronous execution (15-REPOSITORY-INGEST-UI.md Part E): the execution is created and
    committed before the response, and runs after it, in the background."""
    from app.workflow.runtime import service as runtime_service

    try:
        job_execution, instance, definition = runtime_service.create_execution(db, job_name, parameters, triggered_by="api")
    except LookupError as exc:
        raise error(500, str(exc), code="JOB_DEFINITION_NOT_ACTIVE") from exc
    except runtime_service.PreconditionError as exc:
        raise error(422, str(exc), code="PRECONDITION_FAILED") from exc
    db.commit()
    background_tasks.add_task(runtime_service.run_execution_in_background, job_execution.id, instance.id,
                              definition.model_dump(mode="json"))
    return str(job_execution.id)


class ConversionsHeldOut(BaseModel):
    """Set when the conversions are on another machine: what is shown is what that machine last published."""
    held_on: str
    as_of: str | None = None


CurrentConversionOut.model_rebuild()
ConversionsOut.model_rebuild()


def _snapshot(db: Session, repo: models.Repository) -> tuple[dict, ConversionsHeldOut | None]:
    """The repository's conversions (app.repositories.owners): this machine's from its files (published for everyone
    else as they are read), and every other machine's as that machine last published them, each marked with the
    machine it is on (`held_on`): read-only here. Newest number first. `held` is set when there is nothing on this
    machine and the repository's latest scan was on another: whose machine has its files."""
    from app.repositories import owners

    here = machine.hostname()
    shared.check_stages(db, repo)
    local = shared.publish(db, repo)
    db.commit()
    others, rows = shared.stored_snapshot(db, repo, except_host=here)
    names: dict[str, str | None] = {}
    entries = []
    for entry, elsewhere in [(e, False) for e in local["entries"]] + [(e, True) for e in others["entries"]]:
        who = entry.get("owner_user_id") or owners.owner_of(repo, None)     # before several owners: the owner then
        if who and who not in names:
            names[who] = owners.name_of(db, who)
        owner_name = entry.get("owner_name") or names.get(who)
        where = None
        if elsewhere:
            where = f"on {owner_name + chr(39) + 's' if owner_name else 'another'} machine ({entry.get('machine') or 'unknown'})"
        entries.append({**entry, "owner_name": owner_name, "held_on": where})
    entries.sort(key=lambda e: e["number"], reverse=True)
    held_out = None
    if not local["entries"] and held.elsewhere(repo.registered_host):
        # Nothing of it on this machine, and its latest scan was on another: whose machine has its files.
        held_out = ConversionsHeldOut(held_on=held.repository_where(db, repo),
                                      as_of=rows[0].published_at.isoformat() if rows else None)
    return {"entries": entries, "next": local["next"], "last_prepare": local["last_prepare"]}, held_out


def _prepare_attempt(snapshot: dict) -> PrepareAttemptOut | None:
    last = snapshot.get("last_prepare")
    return PrepareAttemptOut(**{k: v for k, v in last.items() if k in PrepareAttemptOut.model_fields}) if last else None


@router.get(
    "/repositories/{repository_id}/conversions/current",
    response_model=CurrentConversionOut,
    summary="The repository's current conversion: status, worktree, branch, runbook, opening message and verification",
    operation_id="get_current_conversion",
    responses={404: {"model": ErrorResponse, "description": "Repository not found."}},
)
def get_current_conversion(repository_id: uuid.UUID, db: Session = Depends(get_db)):
    repo = _repository(db, repository_id)
    snapshot, held_out = _snapshot(db, repo)
    out = CurrentConversionOut(
        last_prepare=_prepare_attempt(snapshot),
        discovery_job=_job_ref(db, _DISCOVERY_JOB, repository_id),
        preparation_job=_job_ref(db, _RESCOPE_JOB, repository_id),
        verification_job=_job_ref(db, _VERIFICATION_JOB, repository_id),
        held=held_out)
    if not snapshot["entries"]:
        return out
    e = snapshot["entries"][0]
    out.number, out.state, out.branch = e["number"], e["state"], e["branch"]
    out.worktree, out.baseline, out.head = e["worktree"], e["baseline"], e["head"]
    out.commits_beyond_inputs, out.uncommitted = e["commits_beyond_inputs"], e["uncommitted"]
    out.runbook_path, out.runbook = e["runbook_path"], e["runbook"]
    out.opening_message, out.prepared_at = e["opening_message"], e["prepared_at"]
    out.package_step, out.left_for_agent = e["package_step"], e["left_for_agent"]
    out.verify_refusal = e["verify_refusal"]
    out.verification = VerificationOut(**e["verification"]) if e["verification"] else None
    return out


@router.get(
    "/repositories/{repository_id}/conversions/{number}/instructions",
    response_model=list[InstructionOut],
    summary="The conversion's instruction files for the engine (.github/upgrades/skills/applying-*.md), with their text",
    operation_id="list_conversion_instructions",
    responses={404: {"model": ErrorResponse, "description": "Repository or conversion not found."},
               409: {"model": ErrorResponse, "description": "The conversion is on another machine, which has not "
                                                                     "published its instruction files yet."}},
)
def list_conversion_instructions(repository_id: uuid.UUID, number: int,
                                 engine: str = Query("github-copilot", description="github-copilot or claude-code"),
                                 db: Session = Depends(get_db)):
    """One per change the engine applies, as the conversion's worktree holds them for `engine`: GitHub Copilot's in
    .github/upgrades/skills, Claude Code's in .claude/skills (e.g. the hardcoded paths' instruction, each path under its
    category's decision). From the conversions as published (app.results.conversions.instructions): read and published
    on the repository's machine, and on every other machine as that machine last published them."""
    if engine not in shared.INSTRUCTION_FILES:
        raise error(422, f"engine must be one of {', '.join(shared.INSTRUCTION_FILES)}", field="engine", code="ENGINE")
    repo = _repository(db, repository_id)
    snapshot, held_out = _snapshot(db, repo)
    entry = next((e for e in snapshot["entries"] if e["number"] == number), None)
    if entry is None:
        raise error(404, f"Conversion {number} not found", code="NOT_FOUND")
    if "instructions" not in entry:
        # Published by a platform from before the instruction files were published; its owner's next look at the
        # Conversion tab publishes them.
        raise error(409, f"This conversion is on {held_out.held_on if held_out else 'another machine'}, which has not "
                         "published its instruction files yet: they appear once its owner opens the Conversion tab.",
                    code="HELD")
    held_on = held_out.held_on if held_out else None
    return [InstructionOut(name=f["name"], title=f["title"], text=f["text"], held_on=held_on,
                           path=None if held_on else str(Path(entry["worktree"]) / f["name"]))
            for f in entry["instructions"].get(engine) or []]


@router.get(
    "/repositories/{repository_id}/conversions",
    response_model=ConversionsOut,
    summary="Every conversion of the repository, newest first, and where the next one would start",
    operation_id="list_conversions",
    responses={404: {"model": ErrorResponse, "description": "Repository not found."}},
)
def list_conversions(repository_id: uuid.UUID, db: Session = Depends(get_db)):
    """From this machine's conversion records, runbooks and VERIFICATION.md, or, for a repository registered on
    another machine, as that machine last published them (`held` says whose and when)."""
    from app.workflow.runtime import service as runtime_service

    repo = _repository(db, repository_id)
    snapshot, held_out = _snapshot(db, repo)
    plans = (db.query(models.ConversionPlan).filter_by(repository_id=repository_id)
             .order_by(models.ConversionPlan.created_at.desc()).all())
    ref = lambda p: PlanRefOut(id=str(p.id), status=p.status, created_at=p.created_at.isoformat())  # noqa: E731
    verifying = None
    latest_verification = runtime_service.list_executions(db, job_name=_VERIFICATION_JOB,
                                                          repository_id=str(repository_id), limit=1)
    if latest_verification and latest_verification[0].batch_status in ("STARTING", "STARTED"):
        verifying = str((db.get(models.WfJobInstance, latest_verification[0].job_instance_id).parameters or {})
                        .get("conversion"))

    entries, tied = [], set()
    for e in snapshot["entries"]:
        mine = [p for p in plans if p.branch == e["branch"]]
        current = next((p for p in mine if str(p.id) == e.get("plan_id")), None) if e.get("plan_id") else (mine[0] if mine else None)
        tied.update(str(p.id) for p in mine)
        staged = _staged(db, repo, e)
        entries.append(ConversionEntryOut(
            **{k: v for k, v in {**e, **staged}.items()
               if k in ConversionEntryOut.model_fields and k not in ("verification", "plan")},
            verification=VerificationOut(**e["verification"]) if e["verification"] else None,
            verifying=verifying == str(e["number"]),
            plan=ref(current) if current else None,
            superseded_plans=[ref(p) for p in mine if p is not current]))

    from app.auth import actor as actors
    from app.engine import convert, numbers
    from app.repositories import owners

    # The next number from the database (app.engine.numbers): unique across every owner and machine.
    local = max((r["number"] for r in convert.records(repo.engagement_id, repo.slug)), default=0)
    number = numbers.next_number(db, repo.id, local)
    acting = owners.acting(db, repo, actors.current())
    superseded = [e for e in entries if e.superseded_by]
    return ConversionsOut(
        conversions=entries,
        superseded=SupersededOut(count=len(superseded), never_run=sum(1 for e in superseded if e.state == "prepared"),
                                 removed=sum(1 for e in superseded if e.state == "removed")),
        next=NextConversionOut(number=number, branch=f"conversion/{number}", starts_from=snapshot["next"]["starts_from"],
                               starts_from_subject=snapshot["next"]["starts_from_subject"], last_scanned=repo.ingest_commit_sha,
                               last_scanned_at=repo.last_scanned_at.isoformat() if repo.last_scanned_at else None),
        last_prepare=_prepare_attempt(snapshot),
        discovery_job=_job_ref(db, _DISCOVERY_JOB, repository_id),
        preparation_job=_job_ref(db, _RESCOPE_JOB, repository_id),
        verification_job=_job_ref(db, _VERIFICATION_JOB, repository_id),
        other_plans=[ref(p) for p in plans if str(p.id) not in tied],
        held=held_out, assistants=_assistants(),
        modes=modes.offered(), mode_choice=modes.choice_of(repo),
        acting_owner=str(acting) if acting else None,
        here=machine.hostname(),
        has_conversion_here=any(e.owner_user_id == (str(acting) if acting else None) and not e.held_on for e in entries))


def _assistants() -> dict:
    from app.engine import convert

    return convert.assistants()


def _staged(db: Session, repo: models.Repository, entry: dict) -> dict:
    """The entry's stages from the database, and only the current stage's runbook (app.engine.stages): the
    conversion's own runbook and first messages are held back until the stages before it are completed or skipped."""
    from app.engine import stages

    present = entry.get("stages_present") or [stages.REVIEW, stages.CONVERSION]
    listed = stages.listing(db, repo, entry["number"], present)
    now = stages.current_stage(listed)
    runbooks = entry.get("stage_runbooks") or {}
    out: dict = {"stages": listed, "current_stage": now, "stage_runbooks": {}, "external_conversion": None}
    if now == stages.REVIEW:
        out["stage_runbooks"] = {"review": runbooks.get("review") or {}}
    elif now == stages.EXTERNAL:
        out["stage_runbooks"] = {"external": runbooks.get("external")}
    if now in (stages.REVIEW, stages.EXTERNAL):
        out.update(runbook=None, opening_message=None,
                   engines={e: {k: v for k, v in (s or {}).items() if k not in ("runbook", "opening")}
                            for e, s in (entry.get("engines") or {}).items()})
    elif runbooks.get("externalConversion"):
        out["external_conversion"] = {"name": runbooks.get("externalName"), "runbook": runbooks["externalConversion"]}
    return out


class StageSkipIn(BaseModel):
    reason: str


class StagesOut(BaseModel):
    stages: list[dict]
    current_stage: str | None = None


def _record_or_404(repo: models.Repository, number: int) -> dict:
    from app.engine import convert

    rec = convert.record(repo.engagement_id, repo.slug, number)
    if rec is None:
        raise error(404, f"{repo.slug} has no conversion {number}", code="NOT_FOUND")
    if rec.get("removed"):
        # Every caller acts on the worktree, which a removal deleted.
        raise error(409, f"Conversion {number} was removed: its worktree and branch were deleted.", code="REMOVED")
    return rec


@router.post(
    "/repositories/{repository_id}/conversions/{number}/stages/check",
    response_model=StagesOut,
    summary="Check result: read each stage's evidence in the conversion's worktree and move its status",
    operation_id="check_conversion_stages",
    responses={404: {"model": ErrorResponse, "description": "Repository or conversion not found."}},
)
def check_conversion_stages(repository_id: uuid.UUID, number: int, db: Session = Depends(get_db)):
    from app.engine import stages

    repo = _repository(db, repository_id)
    rec = _record_or_404(repo, number)
    listed = stages.check(db, repo, rec)
    shared.publish(db, repo)
    db.commit()
    return StagesOut(stages=listed, current_stage=stages.current_stage(listed))


@router.post(
    "/repositories/{repository_id}/conversions/{number}/stages/{stage}/skip",
    response_model=StagesOut,
    summary="Skip a stage of a conversion, with a reason (version-checked: If-Match)",
    operation_id="skip_conversion_stage",
    responses={404: {"model": ErrorResponse, "description": "Repository, conversion or stage not found."},
               409: {"model": ErrorResponse, "description": "Stale copy, or the stage is completed."},
               422: {"model": ErrorResponse, "description": "No reason given."},
               428: {"model": ErrorResponse, "description": "No If-Match version."}},
)
def skip_conversion_stage(repository_id: uuid.UUID, number: int, stage: str, payload: StageSkipIn,
                          if_match: str | None = Header(None), db: Session = Depends(get_db)):
    from app.engine import external, stages

    repo = _repository(db, repository_id)
    _record_or_404(repo, number)
    if not payload.reason.strip():
        raise error(422, "A skip needs a reason.", field="reason", code="REASON_REQUIRED")
    try:
        stages.skip(db, repo, number, stage, payload.reason, if_match)
    except stages.StageNotFound as missing:
        raise error(404, str(missing), code="NOT_FOUND") from None
    except ValueError as refused:
        raise error(409, f"Not skipped: {refused}.", code="SKIP_REFUSED") from None
    db.commit()
    listed = stages.listing(db, repo, number, stages.present(external.current(db).enabled))
    return StagesOut(stages=listed, current_stage=stages.current_stage(listed))


@router.post(
    "/repositories/{repository_id}/conversions/{number}/stages/external/redact",
    response_model=StagesOut,
    summary="Redact and keep: replace every secret in a refused external preparation output by where it is, check "
            "it again and keep it (version-checked: If-Match)",
    operation_id="redact_external_output",
    responses={404: {"model": ErrorResponse, "description": "Repository, conversion or stage not found."},
               409: {"model": ErrorResponse, "description": "Stale copy, or the output was not refused by the secret check."},
               428: {"model": ErrorResponse, "description": "No If-Match version."}},
)
def redact_external_output(repository_id: uuid.UUID, number: int, if_match: str | None = Header(None),
                           db: Session = Depends(get_db)):
    from app.engine import external, stages

    repo = _repository(db, repository_id)
    _record_or_404(repo, number)
    try:
        stages.redact_external(db, repo, number, if_match)
    except stages.StageNotFound as missing:
        raise error(404, str(missing), code="NOT_FOUND") from None
    except ValueError as refused:
        raise error(409, f"Not redacted: {refused}.", code="REDACT_REFUSED") from None
    shared.publish(db, repo)
    db.commit()
    listed = stages.listing(db, repo, number, stages.present(external.current(db).enabled))
    return StagesOut(stages=listed, current_stage=stages.current_stage(listed))


@router.post(
    "/repositories/{repository_id}/conversions/{number}/extensions/{extension_id}/check",
    summary="Check result of an installation-specific extension's path: its post-check of the conversion's worktree, "
            "recorded with the conversion",
    operation_id="check_conversion_extension",
    responses={404: {"model": ErrorResponse, "description": "Repository, conversion or extension not found."},
               409: {"model": ErrorResponse, "description": "The conversion's worktree is not on this machine."}},
)
def check_conversion_extension(repository_id: uuid.UUID, number: int, extension_id: str, db: Session = Depends(get_db)):
    from app import extensions

    repo = _repository(db, repository_id)
    rec = _record_or_404(repo, number)
    hooks = next((e for e in extensions.enabled() if e.id == extension_id), None)
    if hooks is None or not callable(getattr(hooks, "check", None)):
        raise error(404, f"'{extension_id}' is not an extension enabled here", code="NOT_FOUND")
    try:
        result = hooks.check(db, repo, rec)
    except LookupError as missing:
        raise error(409, f"Not checked: {missing}.", code="CHECK_REFUSED") from None
    shared.publish(db, repo)
    db.commit()
    return result


@router.get(
    "/review-amendments",
    summary="Every amendment the reviews of prepared conversions made, with the platform fix each suggests "
            "(catalog, engine guidance or generator): JSON, or CSV with format=csv",
    operation_id="export_review_amendments",
)
def export_review_amendments(format: str = "json", db: Session = Depends(get_db)):
    from fastapi.responses import Response

    from app.engine.inputs import amend

    rows = amend.export_rows(db)
    if format == "csv":
        return Response(amend.to_csv(rows), media_type="text/csv; charset=utf-8",
                        headers={"Content-Disposition": 'attachment; filename="review-amendments.csv"'})
    return {"amendments": rows}


class ModeIn(BaseModel):
    """The conversion mode an action asks for (app.engine.modes): one id from GET /api/conversion-modes. Optional with
    one mode configured, or with the feature off (then ignored)."""
    mode: str | None = None


@router.post(
    "/repositories/{repository_id}/conversions",
    response_model=LaunchedOut,
    status_code=202,
    summary="Start the repository's next conversion: discovery, then a new conversion prepared",
    operation_id="start_next_conversion",
    responses={404: {"model": ErrorResponse, "description": "Repository not found."}},
)
def start_next_conversion(repository_id: uuid.UUID, background_tasks: BackgroundTasks,
                          payload: ModeIn | None = Body(None), db: Session = Depends(get_db)):
    """Always discovery, then a new conversion in the target mode (app.engine.modes): the one `mode` names, required
    when several are configured and the repository has no last choice (422 MODE); with the feature on, the conversion
    before it is kept, superseded by it."""
    from app.repositories import service as repositories

    repo = _repository(db, repository_id)
    choose_mode(db, repo, payload.mode if payload else None, why="for the next conversion")
    discover_from_own_clone(db, repo)
    token = repositories.start_rescan(repo)
    return LaunchedOut(job_execution_id=_launch(db, background_tasks, _DISCOVERY_JOB, {
        "engagement_id": repo.engagement_id, "repository_id": str(repo.id), "ingest_token": token,
        "prepare_conversion": True, "new_conversion": True}))


class VerifyIn(BaseModel):
    """Which assistant did the conversion: recorded in conversion.json and VERIFICATION.md (Part Q). An engine, or
    `external` for the external preparation's tool while it is enabled (app.engine.external)."""
    assistant: str


# The route decorates the function, not the payload class above it: from 2026-11-23 until this change it decorated
# VerifyIn, so the endpoint built the payload and launched nothing.
@router.post(
    "/repositories/{repository_id}/conversions/{number}/verify",
    response_model=LaunchedOut,
    status_code=202,
    summary="Verify a conversion that has been run, as a workflow job",
    operation_id="verify_conversion",
    responses={404: {"model": ErrorResponse, "description": "Repository or conversion not found."},
               409: {"model": ErrorResponse,
                     "description": "Refused: the worktree has uncommitted changes, or the branch has nothing beyond its inputs."}},
)
def verify_conversion(repository_id: uuid.UUID, number: int, payload: VerifyIn, background_tasks: BackgroundTasks,
                      db: Session = Depends(get_db)):
    from app.engine import convert

    repo = _repository(db, repository_id)
    rec = convert.record(repo.engagement_id, repo.slug, number)
    if rec is None:
        raise error(404, f"{repo.slug} has no conversion {number}", code="NOT_FOUND")
    # The conversion's own mode's assistants (app.engine.modes), and the external tool's while enabled.
    offered = convert.assistants_for(rec)
    if payload.assistant not in offered:
        raise error(422, f"'{payload.assistant}' is not an assistant of this conversion: one of {', '.join(offered)}.",
                    field="assistant", code="UNKNOWN_ENGINE")
    refusal = convert.verify_refusal(rec)
    if refusal:
        raise error(409, f"Not verified: {refusal}.", code="VERIFY_REFUSED")
    return LaunchedOut(job_execution_id=_launch(db, background_tasks, _VERIFICATION_JOB, {
        "engagement_id": repo.engagement_id, "repository_id": str(repo.id), "conversion": str(number),
        "assistant": payload.assistant, "run_token": str(uuid.uuid4())}))


class RemovalIn(BaseModel):
    confirm: int                        # the conversion's number again: the confirmation the Conversion tab asks for


class RemovedOut(BaseModel):
    number: int
    branch: str
    worktree: str
    removed: dict                       # {by, on, at, worktree, branch, branchKept?}


# Jobs that read or write a repository's conversions: a removal waits for them (app.engine.convert.remove_superseded).
_CONVERSION_JOBS = (_DISCOVERY_JOB, _RESCOPE_JOB, _VERIFICATION_JOB)


@router.post(
    "/repositories/{repository_id}/conversions/{number}/removal",
    response_model=RemovedOut,
    summary="Remove a superseded conversion that was never run: its worktree and branch go, its record stays",
    operation_id="remove_superseded_conversion",
    responses={404: {"model": ErrorResponse, "description": "Repository or conversion not found."},
               409: {"model": ErrorResponse, "description": "Refused: not superseded, run, already removed, untracked "
                                                            "files in its worktree, or a job of the repository is running."},
               422: {"model": ErrorResponse, "description": "The confirmation does not name this conversion."}},
)
def remove_superseded_conversion(repository_id: uuid.UUID, number: int, payload: RemovalIn, db: Session = Depends(get_db)):
    """Owner or admin, on the repository's machine (app.auth.policy). Only a conversion a scope change superseded and
    that nobody ran (app.engine.convert.removal_refusal); recorded in the Activity tab, with who and from which machine,
    and published for every other machine."""
    from app.auth import activity, actor as actors
    from app.engine import convert
    from app.workflow.runtime import service as runtime_service

    repo = _repository(db, repository_id)
    if payload.confirm != number:
        raise error(422, f"Not removed: the confirmation names conversion {payload.confirm}, not {number}.",
                    field="confirm", code="CONFIRMATION")
    if convert.record(repo.engagement_id, repo.slug, number) is None:
        raise error(404, f"{repo.slug} has no conversion {number}", code="NOT_FOUND")
    for job in _CONVERSION_JOBS:
        latest = runtime_service.list_executions(db, job_name=job, repository_id=str(repository_id), limit=1)
        if latest and latest[0].batch_status in ("STARTING", "STARTED", "WAITING"):
            raise error(409, f"Not removed: a {job} job of this repository is running. Remove it once the job ends.",
                        code="JOB_RUNNING")
    who = actors.current()
    try:
        rec = convert.remove_superseded(repo, number, by=who.label() if who else None, host=who.hostname if who else None)
    except convert.RemovalRefused as refused:
        raise error(409, f"Not removed: {refused}.", code="REMOVAL_REFUSED") from refused
    activity.record(db, "remove superseded conversion", "repository", str(repo.id),
                    summary=f"conversion {number} removed: worktree {rec['worktree']} and branch {rec['branch']} "
                            "deleted; its record kept" + (f" ({rec['removed']['branchKept']})"
                                                          if rec["removed"].get("branchKept") else ""))
    shared.publish(db, repo)
    db.commit()
    return RemovedOut(number=number, branch=rec["branch"], worktree=rec["worktree"], removed=rec["removed"])


class ConversionModeOut(BaseModel):
    id: str
    name: str


class ConversionModesOut(BaseModel):
    modes: list[ConversionModeOut]          # configured, in order; [] with the feature off
    asks: bool                              # several configured: Register, rescan, scope change and next ask
    # Given a repository: its last chosen mode ({mode, name, by, on, at}), which an action that asks offers first.
    last: dict | None = None


@router.get(
    "/conversion-modes",
    response_model=ConversionModesOut,
    summary="The conversion modes this installation offers (CONVERSION_MODES), and a repository's last choice",
    operation_id="list_conversion_modes",
    responses={404: {"model": ErrorResponse, "description": "Repository not found."}},
)
def list_conversion_modes(repository_id: uuid.UUID | None = None, db: Session = Depends(get_db)):
    """For the Register drawer, which asks for a new repository's mode before it exists, and every action that asks,
    pre-selected with the repository's last choice."""
    last = modes.choice_of(_repository(db, repository_id)) if repository_id is not None else None
    return ConversionModesOut(modes=[ConversionModeOut(**m) for m in modes.offered()], asks=modes.asks(), last=last)


CLONE_PATH = "CLONE_PATH"


def discover_from_own_clone(db: Session, repo) -> None:
    """Points the repository's checkout at the acting person's own clone on this machine before a discovery
    (app.repositories.owners.ready_to_discover), or 409 CLONE_PATH, saying how to record it, before anything changes."""
    from app.auth import actor as actors
    from app.repositories import owners

    from app.scope import change as scope_change

    person = actors.current()
    try:
        path = owners.checkout_here(db, repo, person)
    except owners.NoCheckout as missing:
        db.rollback()
        raise error(409, f"Not started: {missing}", code=CLONE_PATH) from None
    moves = repo.local_path != path or not repo.registered_host or not machine.same(repo.registered_host, machine.hostname())
    if moves and (job := scope_change._running(db, repo.id)):
        # A running job reads the checkout the repository names: it is never pointed elsewhere under it.
        db.rollback()
        what = "Discovery" if job == scope_change.DISCOVERY else "A conversion's preparation"
        raise error(409, f"Not started: {what} of this repository is running, from another clone. Start this once it "
                         "ends.", code="JOB_RUNNING")
    owners.ready_to_discover(db, repo, person)


def choose_mode(db: Session, repo, requested: str | None, *, why: str) -> str | None:
    """The mode an action asked for, checked (modes.resolve; 422 MODE), and recorded as the repository's last choice
    when it changed (modes.remember, on the Activity tab). Flushed with the action's own transaction."""
    try:
        mode = modes.resolve(repo, requested)
    except modes.Unavailable as unavailable:
        db.rollback()
        raise error(422, f"Not started: {unavailable}.", field="mode", code="MODE") from None
    if modes.remember(db, repo, mode, why=why):
        db.flush()
    return mode


class BaselineRunIn(BaseModel):
    tech_stack: str = "npm"
    install_scripts: bool = False


@router.post(
    "/repositories/{repository_id}/baseline-verification",
    response_model=LaunchedOut,
    status_code=202,
    summary="Build a repository's projects of one tech stack and run their tests, as a workflow job",
    operation_id="start_baseline_verification",
    responses={404: {"model": ErrorResponse, "description": "Repository not found."},
               422: {"model": ErrorResponse, "description": "The tech stack is not one that is switched on and builds."}},
)
def start_baseline_verification(repository_id: uuid.UUID, payload: BaselineRunIn, background_tasks: BackgroundTasks,
                                db: Session = Depends(get_db)):
    """Runs the repository's own npm ci, build and test in each project's folder (lifecycle step baseline-verification), on
    the machine it is registered on. Install scripts are skipped unless `install_scripts` is true."""
    from app.techstacks import registry as stack_registry

    repo = _repository(db, repository_id)
    stack = stack_registry.pack(payload.tech_stack, needs="build.py")
    if stack is None:
        raise error(422, f"'{payload.tech_stack}' is not a tech stack that is switched on and has a build.",
                    field="tech_stack", code="NO_STACK_BUILD")
    return LaunchedOut(job_execution_id=_launch(db, background_tasks, _BASELINE_JOB, {
        "engagement_id": repo.engagement_id, "repository_id": str(repo.id), "tech_stack": stack.id,
        "install_scripts": "true" if payload.install_scripts else "false", "run_token": str(uuid.uuid4())}))
