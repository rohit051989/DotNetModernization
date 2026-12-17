import uuid

from fastapi import APIRouter, BackgroundTasks, Body, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy import func
from sqlalchemy.orm import Session

from app import models
from app.auth import activity, machine, policy
from app.auth import actor as actors
from app.auth.service import Refused
from app.repositories import clones
from app.db import get_db
from app.engine import modes
from app.routers.conversion import ModeIn, choose_mode, discover_from_own_clone
from app.errors import ErrorResponse, error, errors
from app.repositories import service as repositories_service
from app.repositories.schemas import (
    DEFAULT_CURRENT_HOSTING_OS,
    DEFAULT_TARGET_HOSTING_OS,
    InspectPathRequest,
    InspectPathResponse,
    InspectUrlRequest,
    InspectUrlResponse,
    RegisterGitCloneRequest,
    RegisterLocalPathRequest,
    RegisterRepositoryRequest,
    RegisterRepositoryResponse,
    RepositoryDetail,
    RepositorySoftDeleteResponse,
    RepositorySummary,
    RepositoryUpdate,
    RescanResponse,
    VerifyPathResponse,
)
from app.repositories.service import RegistrationError
from app.workflow.runtime import service as runtime_service
from app.workflow.runtime.schemas import JobExecutionOut

router = APIRouter(prefix="/api", tags=["Repositories"])

_DISCOVERY_JOB = "phase0-repository-discovery"

_REPOSITORY_NOT_FOUND = {
    "model": ErrorResponse,
    "description": "No repository exists with this id (or it is soft-deleted and `include_deleted` was not set).",
}


def _get_engagement(db: Session, engagement_id: str) -> models.Engagement:
    engagement = db.get(models.Engagement, engagement_id)
    if engagement is None or engagement.deleted_at is not None:
        raise error(404, f"Engagement '{engagement_id}' not found", code="NOT_FOUND")
    return engagement


def _require_admin_to_set_hosting(current: str | None, target: str | None, was_current: str, was_target: str) -> None:
    """The hosting OS pair decides whether the Linux compatibility list is shown, so only an admin sets or changes it
    (the register form and the policy table cannot say so per field). Sending what is already there is not a change:
    a developer registering with the defaults, or saving other edits, is never refused. The UI hides the fields from
    everyone else, this is the rule."""
    changed = (current is not None and current != was_current) or (target is not None and target != was_target)
    person = actors.current()
    if changed and (person is None or not person.is_admin):
        raise error(403, "Only an admin sets where a repository is hosted now and where it is going.", code="NOT_ALLOWED")


def _get_repository(db: Session, repository_id: uuid.UUID, include_deleted: bool = False) -> models.Repository:
    repo = db.get(models.Repository, repository_id)
    if repo is None or (repo.deleted_at is not None and not include_deleted):
        raise error(404, f"Repository '{repository_id}' not found", code="NOT_FOUND")
    return repo


def _launch_discovery(
    db: Session, background_tasks: BackgroundTasks, engagement_id: str, repository_id: uuid.UUID, ingest_token: str
) -> models.WfJobExecution:
    """Synchronous creation, asynchronous execution — 15-REPOSITORY-INGEST-UI.md
    Part E: the job instance and this first execution are created (and, along
    with the repositories row, committed) before returning, so the response
    carries a trackable job_execution_id. The actual run happens after the
    response is sent, via BackgroundTasks."""
    try:
        job_execution, instance, definition = runtime_service.create_execution(
            db,
            _DISCOVERY_JOB,
            {
                "engagement_id": engagement_id,
                "repository_id": str(repository_id),
                "ingest_token": ingest_token,
            },
            triggered_by="api",
        )
    except LookupError as exc:
        raise error(500, str(exc), code="JOB_DEFINITION_NOT_ACTIVE") from exc
    except (runtime_service.PreconditionError,) as exc:
        raise errors(422, exc.failures) from exc

    db.commit()
    db.refresh(job_execution)

    background_tasks.add_task(
        runtime_service.run_execution_in_background,
        job_execution.id,
        instance.id,
        definition.model_dump(mode="json"),
    )
    return job_execution


def _ownership(db: Session, repo: models.Repository, *, clone_paths: dict[uuid.UUID, str] | None = None,
               owner_rows: dict | None = None) -> dict:
    """The owners, and whether the signed-in person may act on it here (app.auth.policy), for the UI to show.
    `owner_rows`: every listed repository's owner rows, loaded at once (owners.by_repository)."""
    from app.repositories import owners

    person = actors.current()
    listed = owners.listing(db, repo, preloaded=owner_rows.get(repo.id) if owner_rows is not None else None)
    # An owner acts from their own clone on their own machine: a rescan without one recorded here says so.
    edit_reason = reason = owners.refusal_of(listed, person)
    from app.results import held

    acting = owners.acting_of(listed, person)
    return {"owner_user_id": uuid.UUID(listed[0]["user_id"]) if listed else None,
            "owner_name": ", ".join(o["name"] or o["login"] or o["user_id"] for o in listed) or None,
            "owners": listed, "owners_version": repo.owners_version or 0,
            "acting_owner_id": acting,
            "registered_host": repo.registered_host, "can_act": reason is None, "cannot_act_reason": reason,
            "cannot_edit_reason": edit_reason,
            "files_held_on": held.repository_where(db, repo, (owner_rows or {}).get(("clones", repo.id)))
            if held.elsewhere(repo.registered_host) else None,
            "my_clone_path": clones.path_for(db, repo, person, machine.hostname(), paths=clone_paths),
            "clone_command": clones.clone_command(repo)}


def _repository_out(db: Session, repo: models.Repository, detail: bool = False, *,
                    clone_paths: dict[uuid.UUID, str] | None = None, owner_rows: dict | None = None):
    summary = RepositorySummary.model_validate(repo).model_copy(
        update=_ownership(db, repo, clone_paths=clone_paths, owner_rows=owner_rows))
    if not detail:
        return summary

    latest = runtime_service.list_executions(
        db, job_name=_DISCOVERY_JOB, repository_id=str(repo.id), limit=1
    )
    latest_execution = runtime_service.to_execution_out(db, latest[0]) if latest else None
    return RepositoryDetail(
        **summary.model_dump(),
        local_path=repo.local_path,
        clone_url=repo.clone_url,
        source_control_status=repo.source_control_status,
        detected_clone_url=repo.detected_clone_url,
        default_branch=repo.default_branch,
        description=repo.description,
        technical_owner=repo.technical_owner,
        tags=repo.tags,
        notes=repo.notes,
        ingest_commit_sha=repo.ingest_commit_sha,
        ingest_token=repo.ingest_token,
        first_registered_at=repo.first_registered_at,
        created_at=repo.created_at,
        updated_at=repo.updated_at,
        deleted_by=repo.deleted_by,
        organization=repo.organization,
        last_commit_date=repo.last_commit_date,
        primary_languages=repo.primary_languages,
        source_status=repo.source_status,
        latest_execution=latest_execution,
        warnings=_existing_data_warnings(db, repo),
    )


def _existing_data_warnings(db: Session, repo: models.Repository) -> list[str]:
    """Data from before a rule existed, reported rather than refused or changed (CLAUDE.md rule 15)."""
    if repo.deleted_at is not None:
        return []
    other = repositories_service.find_checkout_in_other_engagement(db, repo.engagement_id, repo.local_path)
    if other is None:
        return []
    return [f"This checkout is also registered in engagement '{other.engagement_id}' as \"{other.slug}\", from before "
            "release 2 refused that. Both keep working, but conversions of the two share branch names in the "
            "checkout's git: run conversions in one engagement only, or clone the repository again for one of them "
            "(docs/VDI-SETUP.md: More than one person)."]


@router.post(
    "/engagements/{engagement_id}/repositories/inspect-path",
    response_model=InspectPathResponse,
    summary="Inspect a local folder path before registering it",
    response_description="Detected git metadata, shallow solution/project counts, sampled size estimates, and any duplicate conflict or warnings.",
    operation_id="inspect_repository_path",
    responses={404: {"model": ErrorResponse, "description": "No engagement exists with this id."}},
)
def inspect_path(engagement_id: str, payload: InspectPathRequest, db: Session = Depends(get_db)):
    """
    Read-only — does not register anything. Drives the registration form:
    called on blur as the operator pastes a path. `estimated_file_count` and
    `estimated_size_bytes` are sampled and capped, not exhaustive; label them
    as estimates in the UI. `duplicate_conflict` is populated from the
    detected git remote and the path alone, before the operator has typed a
    clone URL or anything else.
    """
    _get_engagement(db, engagement_id)
    return repositories_service.inspect_path(db, engagement_id, payload.local_path)


@router.post(
    "/engagements/{engagement_id}/repositories/inspect-url",
    response_model=InspectUrlResponse,
    summary="Inspect a git URL and its target folder before registering it",
    operation_id="inspect_repository_url",
    responses={404: {"model": ErrorResponse, "description": "No engagement exists with this id."}},
)
def inspect_url(engagement_id: str, payload: InspectUrlRequest, db: Session = Depends(get_db)):
    """Read-only, and contacts no git host: where the repository would be cloned, whether that folder is new, empty
    or already a clone of this URL, and any duplicate in this engagement."""
    _get_engagement(db, engagement_id)
    return repositories_service.inspect_url(db, engagement_id, payload.clone_url, payload.target_folder)


@router.post(
    "/engagements/{engagement_id}/repositories/register",
    response_model=RegisterRepositoryResponse,
    status_code=202,
    summary="Register a repository and launch discovery",
    response_description="Accepted. Discovery has been launched; track it via job_execution_id.",
    operation_id="register_repository",
    responses={
        404: {"model": ErrorResponse, "description": "No engagement exists with this id."},
        409: {
            "model": ErrorResponse,
            "description": "Duplicate clone URL, root folder name, or local path; or the path nests inside an already-registered path.",
        },
        422: {
            "model": ErrorResponse,
            "description": "The path is relative, doesn't exist, is a system location, or is empty; or the clone URL is malformed or embeds credentials.",
        },
    },
)
def register_repository(
    engagement_id: str,
    payload: RegisterRepositoryRequest,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
):
    """
    Registers a repository and immediately launches
    `phase0-repository-discovery` for it. Two sources:

    - `git_clone` (the main one): the repository's git URL. Its discovery job
      clones it — into `target_folder`, or `<REPOS_DIR>/<engagement>/<repository>`
      — with the person's own git credentials, then scans it. An existing clone
      of the same URL in that folder is used as it is (docs/VDI-SETUP.md
      Registering a client repository).
    - `local_path`: an existing folder, read **in place** and never copied or
      modified. The clone URL you supply is verified against the folder's git
      remote where present; a mismatch is reported but does not block
      registration.

    Returns 202 rather than 201 because discovery runs asynchronously — the
    repository row and the first job execution are created and committed
    before this responds, but the execution itself runs after the response
    is sent. Poll `GET /api/repositories/{id}` or
    `GET /api/workflow/executions/{job_execution_id}` to follow progress.
    """
    engagement = _get_engagement(db, engagement_id)
    _require_admin_to_set_hosting(payload.current_hosting_os, payload.target_hosting_os,
                                  DEFAULT_CURRENT_HOSTING_OS, DEFAULT_TARGET_HOSTING_OS)
    # With several conversion modes configured (app.engine.modes), Register asks and requires one; with one, or none,
    # nothing is asked and a value given is ignored.
    mode = None
    if modes.asks():
        try:
            mode = modes.resolve_new(payload.conversion_mode)
        except modes.Unavailable as unavailable:
            raise error(422, f"Not registered: {unavailable}.", field="conversion_mode", code="MODE") from None

    try:
        if isinstance(payload, RegisterGitCloneRequest):
            repo = repositories_service.register_git_clone(db, engagement, payload)
        else:
            assert isinstance(payload, RegisterLocalPathRequest)
            repo = repositories_service.register_local_path(db, engagement, payload)
    except RegistrationError as exc:
        raise errors(exc.status_code, exc.errors) from exc

    activity.record(db, "register_repository", "repository", str(repo.id), f"Registered {repo.name}")
    # Its first discovery prepares conversion 1 in this mode; later actions ask again, pre-selected with it.
    modes.remember(db, repo, mode, why="at registration")
    job_execution = _launch_discovery(db, background_tasks, engagement_id, repo.id, repo.ingest_token)
    db.refresh(repo)

    return RegisterRepositoryResponse(
        repository_id=str(repo.id),
        slug=repo.slug,
        ingest_token=repo.ingest_token,
        job_execution_id=str(job_execution.id),
        clone_url_verification=repo.clone_url_verification,
        status="processing",
    )


@router.get(
    "/engagements/{engagement_id}/repositories",
    response_model=list[RepositorySummary],
    summary="List repositories for an engagement",
    response_description="Repositories matching the filters, ordered by name.",
    operation_id="list_repositories",
    responses={404: {"model": ErrorResponse, "description": "No engagement exists with this id."}},
)
def list_repositories(
    engagement_id: str,
    include_deleted: bool = Query(False, description="Include soft-deleted repositories."),
    ingest_status: str | None = Query(None, description="Filter by 'registered', 'scanned', 'scan_failed', or 'path_missing'."),
    criticality: str | None = Query(None, description="Filter by 'low', 'medium', 'high', or 'critical'."),
    retirement_status: str | None = Query(None, description="Filter by 'active', 'slated_for_retirement', or 'decommissioned'."),
    q: str | None = Query(None, description="Case-insensitive substring match against name, root folder, and technical owner."),
    tech_stack: str | None = Query(None, description="Filter by a tech stack the repository holds, e.g. 'dotnet' or 'npm'. A repository with none recorded counts as 'dotnet'."),
    db: Session = Depends(get_db),
):
    _get_engagement(db, engagement_id)
    repos = repositories_service.list_repositories(
        db,
        engagement_id,
        include_deleted=include_deleted,
        ingest_status=ingest_status,
        criticality=criticality,
        retirement_status=retirement_status,
        q=q,
        tech_stack=tech_stack,
    )
    owner_ids = {repo.owner_user_id for repo in repos if repo.owner_user_id is not None}
    owners = db.query(models.User).filter(models.User.id.in_(owner_ids)).all() if owner_ids else []
    person = actors.current()
    # Keep owners in the identity map for policy and file-location descriptions.
    from app.repositories import owners as repo_owners

    owner_rows = repo_owners.by_repository(db, [r.id for r in repos])
    clone_paths = {}
    here = machine.hostname().strip().lower()
    if repos:   # every listed repository's clone rows, at once: the person's own here, and whose checkout was scanned
        for r in repos:
            owner_rows[("clones", r.id)] = []
        for row in db.query(models.RepositoryClone).filter(models.RepositoryClone.repository_id.in_([r.id for r in repos])):
            owner_rows[("clones", row.repository_id)].append(row)
            if person is not None and person.user_id is not None and row.user_id == person.user_id \
                    and row.hostname.strip().lower() == here:
                clone_paths[row.repository_id] = row.local_path
    result = [_repository_out(db, r, clone_paths=clone_paths, owner_rows=owner_rows) for r in repos]
    return result


@router.get(
    "/repositories/{repository_id}",
    response_model=RepositoryDetail,
    summary="Get a repository, including its latest discovery execution",
    response_description="The repository detail, with latest_execution populated if discovery has ever run.",
    operation_id="get_repository",
    responses={404: _REPOSITORY_NOT_FOUND},
)
def get_repository(
    repository_id: uuid.UUID,
    include_deleted: bool = Query(False, description="Return the repository even if it is soft-deleted."),
    db: Session = Depends(get_db),
):
    repo = _get_repository(db, repository_id, include_deleted)
    return _repository_out(db, repo, detail=True)


@router.put(
    "/repositories/{repository_id}",
    response_model=RepositoryDetail,
    summary="Update a repository's editable metadata",
    response_description="The updated repository.",
    operation_id="update_repository",
    responses={404: _REPOSITORY_NOT_FOUND},
)
def update_repository(repository_id: uuid.UUID, payload: RepositoryUpdate, db: Session = Depends(get_db)):
    """
    May change only `name`, `description`, `technical_owner`, `criticality`,
    `retirement_status`, `tags`, `notes`, `default_branch` and, for an admin
    only, `current_hosting_os` and `target_hosting_os` (null leaves them as
    they are). Cannot change
    `local_path`, `clone_url` or `root_folder_name` — those are identity.
    Relocating a repository means delete and re-register.
    """
    repo = _get_repository(db, repository_id)
    _require_admin_to_set_hosting(payload.current_hosting_os, payload.target_hosting_os,
                                  repo.current_hosting_os, repo.target_hosting_os)
    repositories_service.update_repository(repo, payload)
    db.commit()
    db.refresh(repo)
    return _repository_out(db, repo, detail=True)


@router.delete(
    "/repositories/{repository_id}",
    response_model=RepositorySoftDeleteResponse,
    summary="Soft-delete a repository",
    response_description="When the soft delete took effect.",
    operation_id="delete_repository",
    responses={404: _REPOSITORY_NOT_FOUND},
)
def delete_repository(
    repository_id: uuid.UUID,
    deleted_by: str | None = Query(None, description="Free-text identity performing the delete — there is no auth system yet to source one from."),
    db: Session = Depends(get_db),
):
    from app.repositories import owners

    repo = _get_repository(db, repository_id)
    if why := owners.deletion_refusal(db, repo):
        raise error(409, why, code="HAS_OWNERS")
    repositories_service.soft_delete(repo, deleted_by)
    db.commit()
    return RepositorySoftDeleteResponse(id=repo.id, deleted_at=repo.deleted_at)


@router.post(
    "/repositories/{repository_id}/restore",
    response_model=RepositorySoftDeleteResponse,
    summary="Restore a soft-deleted repository",
    response_description="deleted_at is now null.",
    operation_id="restore_repository",
    responses={404: {"model": ErrorResponse, "description": "No repository exists with this id."}},
)
def restore_repository(repository_id: uuid.UUID, db: Session = Depends(get_db)):
    """Admins only (app.auth.policy; CLAUDE.md rule 7: restore is an admin's)."""
    repo = _get_repository(db, repository_id, include_deleted=True)
    repositories_service.restore(repo)
    db.commit()
    return RepositorySoftDeleteResponse(id=repo.id, deleted_at=None)


@router.post(
    "/repositories/{repository_id}/rescan",
    response_model=RescanResponse,
    status_code=202,
    summary="Re-run discovery for a repository",
    response_description="Accepted. A new job instance (not a restart) has been launched.",
    operation_id="rescan_repository",
    responses={404: _REPOSITORY_NOT_FOUND},
)
def rescan_repository(repository_id: uuid.UUID, background_tasks: BackgroundTasks,
                      payload: ModeIn | None = Body(None), db: Session = Depends(get_db)):
    """
    The conversion mode (app.engine.modes): `mode` names it, required when several are configured and the repository
    has no last choice (422 MODE). When the current conversion was prepared in it, an unrun one is refreshed in place
    and a run one kept, as before; otherwise discovery prepares the next conversion in it, and the current one is kept,
    superseded by it.

    Generates a new `ingest_token`, which makes this a distinct job instance
    rather than a restart of the previous one — see
    15-REPOSITORY-INGEST-UI.md Part A. Runs asynchronously, same as
    registration.
    """
    repo = _get_repository(db, repository_id)
    choose_mode(db, repo, payload.mode if payload else None, why="for a rescan")
    discover_from_own_clone(db, repo)        # the acting owner's own clone on this machine (app.repositories.owners)
    ingest_token = repositories_service.start_rescan(repo)
    job_execution = _launch_discovery(db, background_tasks, repo.engagement_id, repo.id, ingest_token)
    db.refresh(repo)
    return RescanResponse(
        repository_id=repo.id, ingest_token=ingest_token, job_execution_id=job_execution.id, status="processing"
    )


@router.post(
    "/repositories/{repository_id}/verify-path",
    response_model=VerifyPathResponse,
    summary="Re-check that a repository's local path still exists",
    response_description="Whether the path currently exists; ingest_status is updated to path_missing if not.",
    operation_id="verify_repository_path",
    responses={404: _REPOSITORY_NOT_FOUND},
)
def verify_repository_path(repository_id: uuid.UUID, db: Session = Depends(get_db)):
    """
    A lightweight existence check — not a rescan. So stale registrations are
    visible rather than failing mysteriously at the next scan.
    """
    repo = _get_repository(db, repository_id)
    exists = repositories_service.verify_path(repo)
    db.commit()
    return VerifyPathResponse(repository_id=repo.id, exists=exists, ingest_status=repo.ingest_status)


@router.get(
    "/repositories/{repository_id}/executions",
    response_model=list[JobExecutionOut],
    summary="List discovery executions for a repository",
    response_description="phase0-repository-discovery executions for this repository, newest first.",
    operation_id="list_repository_executions",
    responses={404: _REPOSITORY_NOT_FOUND},
)
def list_repository_executions(
    repository_id: uuid.UUID,
    limit: int = Query(50, ge=1, le=500, description="Maximum executions to return."),
    offset: int = Query(0, ge=0, description="Number of executions to skip, for paging."),
    db: Session = Depends(get_db),
):
    repo = _get_repository(db, repository_id, include_deleted=True)
    executions = runtime_service.list_executions(
        db, repository_id=str(repo.id), limit=limit, offset=offset
    )
    return runtime_service.to_execution_outs(db, executions)

class CloneIn(BaseModel):
    local_path: str = Field(min_length=1, description="The full path of your clone's folder on this machine: the top of "
                                                      "a git clone of this repository.")


@router.post(
    "/repositories/{repository_id}/clone",
    response_model=RepositoryDetail,
    summary="Record your own clone of a repository, on this machine",
    operation_id="record_repository_clone",
    responses={404: _REPOSITORY_NOT_FOUND,
               422: {"model": ErrorResponse, "description": "Not a folder, not the top of a git clone, or a clone of a "
                                                            "different repository (another remote URL)."}},
)
def record_repository_clone(repository_id: uuid.UUID, payload: CloneIn, db: Session = Depends(get_db)):
    """Anyone signed in, for themselves: file links then open from this folder. Checked first: the folder is the top
    of a git clone whose remote is this repository's own."""
    repo = _get_repository(db, repository_id)
    try:
        clones.record(db, repo, actors.current(), machine.hostname(), payload.local_path)
    except Refused as refused:
        db.rollback()
        raise error(422, refused.message, field="local_path", code=refused.code) from None
    db.commit()
    return _repository_out(db, repo, detail=True)


@router.delete(
    "/repositories/{repository_id}/clone",
    response_model=RepositoryDetail,
    summary="Forget your own clone of a repository, on this machine",
    operation_id="forget_repository_clone",
    responses={404: _REPOSITORY_NOT_FOUND},
)
def forget_repository_clone(repository_id: uuid.UUID, db: Session = Depends(get_db)):
    """Anyone signed in, for themselves. Nothing on disk changes."""
    repo = _get_repository(db, repository_id)
    clones.forget(db, repo, actors.current(), machine.hostname())
    db.commit()
    return _repository_out(db, repo, detail=True)
