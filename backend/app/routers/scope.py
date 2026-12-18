"""A repository's conversion scope (36-COPILOT-ENHANCED-CONVERSION.md Part O; app.scope): which of its projects its
conversions cover, read by everyone and saved by its owner or an admin, from the machine it was registered on.

Saving a changed scope always prepares the repository's next conversion (app.scope.change): the next number, its own
branch and worktree, whether or not the current conversion has been run, which is kept and marked superseded. It runs
only the step that reads the scope, as the short job conversion-rescope, on the latest completed discovery results; it
is refused, offering a full rescan, when those results are not about the code as it is now. A save identical to the
current scope saves nothing and creates nothing. A rescan is unchanged.
"""
import uuid
from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Depends, Header
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.db import get_db
from app.errors import ErrorResponse, error
from app.scope import service

router = APIRouter(prefix="/api", tags=["Conversion scope"])

_NOT_FOUND = {"model": ErrorResponse, "description": "No repository exists with this id."}


class ScopeProjectOut(BaseModel):
    path: str = Field(description="Relative to the repository: the project's identity in the scope.")
    name: str
    solutions: list[str] = Field(description="The solutions that contain it.")
    dependsOn: list[str] = Field(description="The projects it references (solution-discovery's project references).")
    workItems: int = Field(description="Work items found in it, counted as the work list counts them.")
    excluded: bool
    new: bool = Field(description="Discovered after the scope was saved: in scope by default.")
    isTest: bool = Field(False, description="A test project, recognised by what it references (a test framework).")


class ScopeSolutionOut(BaseModel):
    path: str
    name: str
    projects: list[str]


class ScopeSavedOut(BaseModel):
    by: str
    on: str | None = None
    at: str
    reason: str | None = None


class ScopeTotalsOut(BaseModel):
    projects: int
    kept: int
    excluded: int
    workItemsOutOfScope: int
    new: int


class NextConversionScopeOut(BaseModel):
    """What saving a changed scope now does to the conversions."""
    prepares: int = Field(description="The conversion a changed scope prepares: the next number, its own branch and worktree.")
    supersedes: int | None = Field(None, description="The latest conversion, kept and marked superseded by it; None when "
                                                     "there is none yet.")
    refused: str | None = Field(None, description="Why a changed scope cannot be saved now (the latest discovery failed, "
                                                  "the repository moved since it ran, a job is running), with the offer "
                                                  "of a rescan; None when it can.")
    note: str


class ScopeOut(BaseModel):
    owner: dict | None = Field(None, description="Whose scope this is ({userId, name}): each owner has their own; the "
                                                 "person's own when they own the repository, else its first owner's.")
    version: int = Field(description="0 when no scope was ever saved: every project is in scope.")
    saved: ScopeSavedOut | None = None
    treatment: str
    solutions: list[ScopeSolutionOut]
    projects: list[ScopeProjectOut]
    gone: list[str] = Field(description="Excluded at the last save, no longer in the repository: dropped out.")
    totals: ScopeTotalsOut
    on_save: NextConversionScopeOut


class ScopeIn(BaseModel):
    excluded: list[str] = Field(description="Every project left out, by path. Everything else is kept.")
    reason: str | None = Field(None, max_length=2000)
    mode: str | None = Field(None, description="The conversion mode the next conversion is prepared in (app.engine.modes): "
                                               "one id from GET /api/conversion-modes, required when several are "
                                               "configured and the repository has no last choice (422 MODE).")


class ScopeWarningOut(BaseModel):
    code: str
    message: str
    projects: list[str] = []


class ScopeSavedResultOut(BaseModel):
    version: int
    newlyExcluded: list[str]
    reIncluded: list[str]
    unchanged: bool = Field(False, description="The same projects as the current scope: nothing saved, nothing created.")
    conversion: int | None = Field(None, description="The conversion being prepared with this scope.")
    supersedes: int | None = Field(None, description="The conversion it supersedes, kept as it is.")
    prepare_job_execution_id: str | None = Field(None, description="The conversion-rescope job preparing it.")
    note: str
    warnings: list[ScopeWarningOut] = Field(
        [], description="Saved, with a consequence to know: test projects of kept projects left out (TESTS_LEFT_OUT), "
                        "whose tests verification cannot run.")


def _acting(db: Session, repository):
    """(owner, their clone here or None, whether they have a conversion on this machine) for the person acting
    (app.repositories.owners)."""
    from app.auth import actor as actors
    from app.repositories import owners

    person = actors.current()
    owner = owners.acting(db, repository, person)
    try:
        checkout = owners.checkout_here(db, repository, person)
    except owners.NoCheckout:
        checkout = None
    return owner, checkout, owners.has_conversion_here(repository, owner)


def _on_save(db: Session, repository) -> NextConversionScopeOut:
    """What saving the acting owner's changed scope would do: their next conversion, superseding their latest one on
    this machine, from the latest discovery results; or, with no conversion of theirs here, a full discovery first."""
    from app.engine import convert, numbers
    from app.scope import change

    owner, checkout, here = _acting(db, repository)
    local = max((r["number"] for r in convert.records(repository.engagement_id, repository.slug)), default=0)
    number = numbers.next_number(db, repository.id, local)
    # The same records `here` was told from: with no owner, the conversions from before owners (an ownerless
    # repository's Scope tab failed on them, 2026-12-19).
    latest = (convert.owner_records(repository, owner) or [None])[-1]
    if checkout is None:
        refused = ("Not saved: you have no clone of this repository recorded on this machine. Record your clone's folder "
                   "on the repository's page (Your clone) first.")
    elif here:
        refused = change.refusal(db, repository, checkout=checkout)
    else:
        refused = (f"Not saved: Discovery of this repository is running. Save the scope once it ends."
                   if change._running(db, repository.id) else None)
    if not here:
        note = (f"You have no conversion of this repository on this machine: saving a changed scope runs the full "
                f"discovery on your clone, then prepares conversion {number} with it.")
    else:
        note = (f"Saving a changed scope prepares conversion {number}, on its own branch and worktree, from the latest "
                f"discovery results; your conversion {latest['number']} is kept as it is, marked superseded.")
    return NextConversionScopeOut(prepares=number, supersedes=latest["number"] if latest else None, refused=refused,
                                  note=note + (f" {refused}" if refused else ""))


@router.get(
    "/repositories/{repository_id}/scope",
    response_model=ScopeOut,
    summary="The repository's conversion scope: its solutions and projects, which are excluded, and the totals",
    operation_id="get_conversion_scope",
    responses={404: _NOT_FOUND},
)
def get_scope(repository_id: uuid.UUID, db: Session = Depends(get_db)):
    repository = service.repository_or_404(db, repository_id)
    return ScopeOut(**service.tree(db, repository), on_save=_on_save(db, repository))


class PickedStatusOut(BaseModel):
    key: str = Field(description="prepared, in_progress, converted, verified, superseded, removed or unpublished.")
    label: str = Field(description="In plain words: 'prepared (not run)', 'verified: pass', 'superseded by conversion 4'.")
    detail: str | None = Field(None, description="Why: the commits beyond its inputs, the reason it was superseded, ...")
    by: int | None = Field(None, description="Superseded: the conversion that superseded it.")


class PickedStageOut(BaseModel):
    stage: str
    name: str
    status: str


class PickedConversionOut(BaseModel):
    number: int
    owner_user_id: str | None = None
    owner_name: str | None = None
    machine: str | None = None
    mode: str | None = None
    mode_name: str | None = None
    status: PickedStatusOut
    stages: list[PickedStageOut] = Field(description="An ai-assistant (or mixed) conversion's stages; [] for an "
                                                     "extension's mode, whose card status is `card_status`.")
    card_status: str | None = None
    verdict: str | None = None
    projects: list[str] = Field(description="The projects in its scope, by path; its excluded projects are not listed.")
    created_at: str | None = None
    as_of: str | None = Field(None, description="When the platform last learned its status from its owner's machine.")


class PickedGroupOut(BaseModel):
    owner_user_id: str | None = None
    owner_name: str | None = None
    machine: str | None = None
    conversions: list[PickedConversionOut]


class PickedCurrentOut(BaseModel):
    owner_user_id: str
    owner_name: str | None = None
    number: int
    projects: list[str]


class PickedOut(BaseModel):
    owners: list[PickedGroupOut]
    current: list[PickedCurrentOut] = Field(description="Each owner's current conversion (newest, neither superseded "
                                                        "nor removed) and its projects: the scope tree's 'picked by'.")
    viewer_user_id: str | None = Field(None, description="The signed-in person: the tree marks other owners' picks.")


@router.get(
    "/repositories/{repository_id}/scope/picked",
    response_model=PickedOut,
    summary="What each owner has picked: every conversion of the repository by owner and machine, from the database",
    operation_id="get_picked_by_owners",
    responses={404: _NOT_FOUND},
)
def get_picked(repository_id: uuid.UUID, db: Session = Depends(get_db)):
    """Reads only the database (app.results.picked): readable by every signed-in person, on any machine."""
    from app.auth import actor as actors
    from app.results import picked

    repository = service.repository_or_404(db, repository_id)
    person = actors.current()
    return PickedOut(**picked.picked(db, repository),
                     viewer_user_id=str(person.user_id) if person is not None and person.user_id else None)


@router.put(
    "/repositories/{repository_id}/scope",
    response_model=ScopeSavedResultOut,
    summary="Save the repository's conversion scope; a changed one prepares the next conversion",
    operation_id="save_conversion_scope",
    responses={404: _NOT_FOUND,
               409: {"model": ErrorResponse, "description": "Someone else saved the scope first (STALE_COPY); or the latest "
                                                           "discovery results cannot be used for a new conversion, "
                                                           "saying why, with the offer of a rescan (RESCAN_FIRST)."},
               422: {"model": ErrorResponse, "description": "Every problem with the selection (SCOPE_INVALID), together."},
               428: {"model": ErrorResponse, "description": "The save names no version (VERSION_REQUIRED)."}},
)
def save_scope(
    repository_id: uuid.UUID, payload: ScopeIn, background_tasks: BackgroundTasks, db: Session = Depends(get_db),
    if_match: Annotated[str | None, Header(description="The scope's version the edit was made on (0 when none was "
                                                       "saved yet); a stale copy is refused (409 STALE_COPY).")] = None,
):
    from app.routers import conversion
    from app.scope import change

    from app.engine import modes

    repository = service.repository_or_404(db, repository_id)
    on_save = _on_save(db, repository)
    # The mode is checked before anything is saved; it is recorded as the repository's last choice only when the scope
    # changed and a conversion is prepared with it.
    try:
        mode = modes.resolve(repository, payload.mode)
    except modes.Unavailable as unavailable:
        raise error(422, f"Not saved: {unavailable}.", field="mode", code="MODE") from None

    owner, checkout, here = _acting(db, repository)
    if checkout is None:
        raise error(409, "Not saved: you have no clone of this repository recorded on this machine. Record your clone's "
                         "folder on the repository's page (Your clone), then save again: your conversions are prepared "
                         "from it.", code="CLONE_PATH")

    def guard():
        # Checked again under the save's lock, before anything is written: a changed scope is never saved without
        # the conversion it prepares. With no conversion of the owner's here, a full discovery runs first: only a
        # running job refuses.
        refused = change.refusal(db, repository, checkout=checkout) if here else (
            "Not saved: Discovery of this repository is running. Save the scope once it ends."
            if change._running(db, repository.id) else None)
        if refused:
            db.rollback()
            raise error(409, refused, code=change.REFUSED)

    then = f"conversion {on_save.prepares} to be prepared" + (
        f", superseding conversion {on_save.supersedes}" if on_save.supersedes is not None else "")
    saved = service.save(db, repository, payload.excluded, payload.reason, if_match, guard=guard, then=then,
                         owner_user_id=owner)
    if saved["unchanged"]:
        return ScopeSavedResultOut(**saved, note="Nothing saved: the same projects as the current scope, so no "
                                                 "conversion is created.")
    modes.remember(db, repository, mode, why="for a scope change")
    if not here:
        # No conversion of the owner's on this machine: the full discovery on their clone, then their next conversion.
        from app.repositories import service as repositories

        conversion.discover_from_own_clone(db, repository)
        token = repositories.start_rescan(repository)
        job = conversion._launch(db, background_tasks, conversion._DISCOVERY_JOB, {
            "engagement_id": repository.engagement_id, "repository_id": str(repository.id), "ingest_token": token,
            "prepare_conversion": True, "new_conversion": True})
        return ScopeSavedResultOut(**saved, conversion=on_save.prepares, supersedes=None, prepare_job_execution_id=job,
                                   note=f"Saved. Discovery runs on your clone, then conversion {on_save.prepares} is "
                                        "prepared with this scope.")
    job = conversion._launch(db, background_tasks, change.JOB, {
        "engagement_id": repository.engagement_id, "repository_id": str(repository.id),
        "scope_version": str(saved["version"]), "run_token": str(uuid.uuid4())})
    note = (f"Saved. Conversion {on_save.prepares} is being prepared with this scope, from the latest discovery results"
            + (f"; conversion {on_save.supersedes} is kept, superseded by it." if on_save.supersedes is not None else ".")
            + "".join(f" {w['message']}" for w in saved.get("warnings") or []))
    return ScopeSavedResultOut(**saved, conversion=on_save.prepares, supersedes=on_save.supersedes,
                               prepare_job_execution_id=job, note=note)
