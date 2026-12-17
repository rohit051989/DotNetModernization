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


def _on_save(db: Session, repository) -> NextConversionScopeOut:
    from app.routers import conversion
    from app.scope import change

    snapshot, _ = conversion._snapshot(db, repository)
    latest = (snapshot.get("entries") or [None])[0]
    number = latest["number"] + 1 if latest else 1
    # Only the repository's machine can tell (its checkout, its jobs); elsewhere nobody can save it anyway.
    refused = change.refusal(db, repository) if conversion._held_on(db, repository) is None else None
    if latest is None:
        note = f"Saving a changed scope prepares conversion {number}, the first, with it."
    else:
        note = (f"Saving a changed scope prepares conversion {number}, on its own branch and worktree, from the latest "
                f"discovery results; conversion {latest['number']} is kept as it is, marked superseded.")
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

    def guard():
        # Checked again under the save's lock, before anything is written: a changed scope is never saved without
        # the conversion it prepares.
        if refused := change.refusal(db, repository):
            db.rollback()
            raise error(409, refused, code=change.REFUSED)

    then = f"conversion {on_save.prepares} to be prepared" + (
        f", superseding conversion {on_save.supersedes}" if on_save.supersedes is not None else "")
    saved = service.save(db, repository, payload.excluded, payload.reason, if_match, guard=guard, then=then)
    if saved["unchanged"]:
        return ScopeSavedResultOut(**saved, note="Nothing saved: the same projects as the current scope, so no "
                                                 "conversion is created.")
    modes.remember(db, repository, mode, why="for a scope change")
    job = conversion._launch(db, background_tasks, change.JOB, {
        "engagement_id": repository.engagement_id, "repository_id": str(repository.id),
        "scope_version": str(saved["version"]), "run_token": str(uuid.uuid4())})
    note = (f"Saved. Conversion {on_save.prepares} is being prepared with this scope, from the latest discovery results"
            + (f"; conversion {on_save.supersedes} is kept, superseded by it." if on_save.supersedes is not None else ".")
            + "".join(f" {w['message']}" for w in saved.get("warnings") or []))
    return ScopeSavedResultOut(**saved, conversion=on_save.prepares, supersedes=on_save.supersedes,
                               prepare_job_execution_id=job, note=note)
