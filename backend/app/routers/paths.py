"""Hardcoded paths (docs/38-PATH-CLASSIFICATION.md Part G): the path types, categories and statuses, and each
repository's hardcoded paths with the seven agreed fields and the LLM's answer, for the Surface tab; path-classification
writes them. And the LLM category mapping (Part F): where it stands, checking for the agent's answers, and preparing
its pack again."""
import uuid

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from app import models
from app.db import get_db
from app.errors import ErrorResponse, error
from app.paths import decisions, llm, types
from app.results.paging import PageOut, PageParams

router = APIRouter(prefix="/api", tags=["Hardcoded paths"])
_NOT_FOUND = {404: {"model": ErrorResponse, "description": "No repository exists with this id."}}


class LlmSuggestionOut(BaseModel):
    finding: str
    explanation: str
    recommendedAction: str
    recommendedTargetDecision: str | None = Field(None, description="The target decision the LLM recommends (a "
                                                                    "resolution of the decision item); a recommendation "
                                                                    "only. Null for an answer made before it was asked.")
    recommendedTargetDecisionName: str | None = None
    targetDecisionReason: str | None = None
    categoryReason: str | None = Field(None, description="Why the LLM chose the path's category.")
    at: str


class TargetDecisionOut(BaseModel):
    resolutionId: str | None = Field(description="The resolution of the decision item; null when not decided yet.")
    name: str | None
    source: str = Field(description="path (the path's own decision), category (its category's), default (its "
                                    "category's decision by default), or none (not decided yet).")
    status: str | None = Field(None, description="The decision's status: pending, in_review or approved.")
    decisionId: str | None = None


class CodeLocationOut(BaseModel):
    file: str
    line: int | None
    inClass: str | None = Field(None, description="The class the code at this location is in.")
    inMethod: str | None = Field(None, description="The method (or constructor) the code at this location is in; null "
                                                   "at class level.")
    usedBy: str | None = Field(None, description="The host or library using the path where the C# code does not name "
                                                 "it: IIS, or a library call.")


class HardcodedPathOut(BaseModel):
    id: str
    sourceFile: str
    line: int | None = Field(None, description="Where the path is written, for the link to the code.")
    detectedPath: str = Field(description="As written, without any user name, password or query string.")
    pathType: str
    pathTypeName: str
    category: str = Field(description="The LLM's category id, or PENDING until the LLM step has run.")
    categoryName: str = Field(description="The category's name, or \"Not categorised yet\".")
    actualUsage: str
    status: str = Field(description="PASS, FAIL or REVIEW.")
    recommendation: str
    method: str = Field(description="llm when the LLM has categorised the path, pending until then.")
    codeLocations: list[CodeLocationOut] = Field(
        default_factory=list, description="Where the code uses the path: the locations the LLM step is given to read "
                                          "(with the path's own file and line).")
    targetDecision: TargetDecisionOut = Field(description="The engagement's decision for the path's category (one "
                                                          "item plus one category is one decision), or none yet.")
    llmSuggestion: LlmSuggestionOut | None = Field(
        None, description="GitHub Copilot's finding, explanation and recommended action for this path "
                          "(app.paths.llm), or null if the LLM step has not run.")


class HardcodedPathSummaryOut(BaseModel):
    scanned: bool = Field(description="False until path-classification has run for this repository: rescan it.")
    engagementId: str = Field(description="The repository's engagement, whose decisions per category apply.")
    scannedAt: str | None = None
    total: int
    byCategory: dict[str, int]
    byStatus: dict[str, int]


def _repository(db: Session, repository_id: uuid.UUID) -> models.Repository:
    repo = db.get(models.Repository, repository_id)
    if repo is None or repo.deleted_at is not None:
        raise error(404, f"Repository '{repository_id}' not found", code="NOT_FOUND")
    return repo


def _used_in_code():
    """Only the paths the code uses (reviewer, 27 Nov): a path with no use in the code is not shown or counted."""
    return func.jsonb_array_length(models.HardcodedPath.uses) > 0


@router.get("/path-categories", summary="The path types, categories and statuses of hardcoded path analysis",
            operation_id="get_path_categories")
def get_path_categories(db: Session = Depends(get_db)):
    """The path types, statuses and pending marker (backend/app/paths/path_categories.json) and the categories (the
    decision item's, from the catalog)."""
    return {**types.catalogue(), "categories": types.refresh(db)}


# ---------- the LLM category mapping (Part F) ----------


class LlmImportOut(BaseModel):
    packId: str | None = None
    engine: str | None = None
    model: str | None = None
    at: str | None = None
    paths: int | None = None
    outputTokens: int | None = None


class LlmCheckOut(BaseModel):
    ok: bool
    message: str | None = None
    at: str | None = None


class LlmStatusOut(BaseModel):
    state: str = Field(description="not-allowed (no engine allowed for the engagement), all-mapped (no path waiting), "
                                   "not-prepared (paths waiting, no pack for them yet), waiting (the pack is ready, "
                                   "no answers yet), answers-new (an answers file not checked yet), refused (the "
                                   "answers file was checked and refused).")
    waiting: int = Field(description="Paths used in the code and not answered by the LLM yet.")
    mapped: int = Field(description="Paths used in the code that the LLM has answered.")
    packId: str | None
    engines: list[str] = Field(description="The engines the engagement allows: github-copilot, claude-code.")
    folder: str = Field(description="The pack's folder, in RUNS_DIR on the machine the repository was registered on.")
    codeFolder: str | None = Field(None, description="The copy of the repository's code the LLM works in, the one folder "
                                                     "the person opens (RUNS_DIR/hardcoded-path-testing/...); null "
                                                     "before the step has copied it.")
    answersFile: str
    answersPresent: bool
    runbooks: dict[str, str] = Field(description="The runbook per engine, while there is something to run.")
    prompt: str | None
    lastImport: LlmImportOut | None
    lastCheck: LlmCheckOut | None
    registeredHost: str | None
    waitingExecutionId: str | None = Field(None, description="The discovery execution paused at the LLM step "
                                                             "(path-category-llm) for this repository, if any.")


class LlmSyncOut(BaseModel):
    result: str = Field(description="no-answers, unchanged, imported or refused.")
    message: str | None
    counts: dict[str, int] | None = None
    status: LlmStatusOut


@router.get("/repositories/{repository_id}/hardcoded-paths/llm", response_model=LlmStatusOut,
            summary="Where the repository's LLM category mapping stands, with its runbooks and prompt",
            operation_id="get_hardcoded_path_llm_status", responses=_NOT_FOUND)
def get_llm_status(repository_id: uuid.UUID, db: Session = Depends(get_db)):
    return llm.status(db, _repository(db, repository_id))


@router.post("/repositories/{repository_id}/hardcoded-paths/llm/sync", response_model=LlmSyncOut,
             summary="Check for answers: read the agent's answers.json when it is new",
             operation_id="sync_hardcoded_path_llm", responses=_NOT_FOUND)
def sync_llm(repository_id: uuid.UUID, db: Session = Depends(get_db)):
    """Imports answers.json from the pack's folder when it was not read before; refuses the whole file on any
    problem, recording nothing. Called when the repository's Hardcoded paths open, and by Check for answers."""
    repo = _repository(db, repository_id)
    outcome = llm.sync(db, repo)
    return {**outcome, "status": llm.status(db, repo)}


@router.post("/repositories/{repository_id}/hardcoded-paths/llm/prepare", response_model=LlmStatusOut,
             summary="Prepare the LLM pack again, for the paths waiting now",
             operation_id="prepare_hardcoded_path_llm", responses=_NOT_FOUND)
def prepare_llm(repository_id: uuid.UUID, db: Session = Depends(get_db)):
    """Writes the pack (prompt, runbooks, evidence) again for the paths waiting now, in the existing copy of the code
    (a copy is made only when there is none). Never fails for the pack: its problem is in the status."""
    repo = _repository(db, repository_id)
    llm.prepare(db, repo, force=True, fresh_copy=False)
    return llm.status(db, repo)


class LlmOpenOut(BaseModel):
    opened: bool
    message: str


@router.post("/repositories/{repository_id}/hardcoded-paths/llm/open-vscode", response_model=LlmOpenOut,
             summary="Open the copy of the repository's code, where the LLM runs, in VS Code",
             operation_id="open_hardcoded_path_llm_workspace",
             responses={**_NOT_FOUND, 409: {"model": ErrorResponse, "description": "VS Code is not installed on this "
                                                                                 "machine, or the pack is not prepared."}})
def open_llm_workspace(repository_id: uuid.UUID, db: Session = Depends(get_db)):
    """Opens the copy of the repository's code in the run folder (the one folder the LLM works in) in VS Code on this
    machine. Only the platform's own copy is opened, never the repository itself."""
    from app import editors

    copy = llm.copied_root(llm.folder(_repository(db, repository_id)))
    if copy is None:
        raise error(409, "The pack is not prepared yet: rescan, or prepare the prompt again.", code="NOT_PREPARED")
    try:
        return editors.open_in_vscode(copy)
    except editors.EditorNotAvailable as exc:
        raise error(409, str(exc), code="EDITOR_NOT_AVAILABLE") from exc


@router.get("/repositories/{repository_id}/hardcoded-paths/summary", response_model=HardcodedPathSummaryOut,
            summary="How many hardcoded paths the repository holds, per category and per status",
            operation_id="get_hardcoded_path_summary", responses=_NOT_FOUND)
def get_summary(repository_id: uuid.UUID, db: Session = Depends(get_db)):
    repo = _repository(db, repository_id)
    scan = db.get(models.HardcodedPathScan, repository_id)
    rows = (db.query(models.HardcodedPath.category, models.HardcodedPath.status)
            .filter_by(repository_id=repository_id).filter(_used_in_code()).all())
    by_category: dict[str, int] = {}
    by_status: dict[str, int] = {}
    for category, status in rows:
        by_category[category] = by_category.get(category, 0) + 1
        by_status[status] = by_status.get(status, 0) + 1
    return HardcodedPathSummaryOut(scanned=scan is not None, engagementId=repo.engagement_id, scannedAt=scan.scanned_at.isoformat() if scan else None,
                                   total=len(rows), byCategory=by_category, byStatus=by_status)


@router.get("/repositories/{repository_id}/hardcoded-paths", response_model=PageOut,
            summary="The repository's hardcoded paths, with the seven agreed fields, a page at a time",
            operation_id="list_hardcoded_paths", responses=_NOT_FOUND)
def list_hardcoded_paths(repository_id: uuid.UUID, paging: PageParams = Depends(),
                         category: str | None = Query(None, description="Only this category id."),
                         status: str | None = Query(None, description="Only this status: PASS, FAIL or REVIEW."),
                         db: Session = Depends(get_db)):
    """Ordered by file and line; only the paths the code uses. The filter box matches the file, the path, the category's
    name or the status."""
    repo = _repository(db, repository_id)
    by_category, by_path = decisions.for_engagement(db, repo.engagement_id)
    option_names = {o.id: o.name for o in decisions.options(db)}
    names, type_names = types.display_names(), types.path_type_names()
    query = db.query(models.HardcodedPath).filter_by(repository_id=repository_id).filter(_used_in_code())
    if category:
        query = query.filter_by(category=category)
    if status:
        query = query.filter_by(status=status)
    total = query.count()
    if paging.q:
        like = f"%{paging.q.lower()}%"
        matching_categories = [c for c, n in names.items() if paging.q.lower() in n.lower()]
        query = query.filter(or_(models.HardcodedPath.file_path.ilike(like),
                                 models.HardcodedPath.original_value.ilike(like),
                                 models.HardcodedPath.status.ilike(like),
                                 models.HardcodedPath.category.in_(matching_categories)))
    matching = query.count()
    rows = (query.order_by(models.HardcodedPath.file_path, models.HardcodedPath.line, models.HardcodedPath.original_value)
            .offset(paging.offset).limit(paging.limit).all())
    return PageOut(total=total, matching=matching, offset=paging.offset, items=[HardcodedPathOut(
        id=str(r.id), sourceFile=r.file_path, line=r.line, detectedPath=r.original_value, pathType=r.path_type,
        pathTypeName=type_names.get(r.path_type, r.path_type), category=r.category,
        categoryName=names.get(r.category, r.category), actualUsage=r.actual_usage, status=r.status,
        recommendation=r.recommendation, method=r.method, codeLocations=_locations(r),
        targetDecision=_target(decisions.target(by_category, by_path, r.file_path, r.original_value, r.category)),
        llmSuggestion=_suggestion(r, option_names)).model_dump() for r in rows])


def _locations(r: models.HardcodedPath) -> list[CodeLocationOut]:
    seen, out = set(), []
    for u in r.uses or []:
        place = (u.get("file"), u.get("line"))
        if not u.get("file") or place in seen:
            continue
        seen.add(place)
        out.append(CodeLocationOut(file=u["file"], line=u.get("line"), inClass=u.get("inClass"),
                                   inMethod=u.get("inMethod"), usedBy=u.get("usedBy")))
    return out


def _target(d: decisions.Decision) -> TargetDecisionOut:
    return TargetDecisionOut(resolutionId=d.resolution_id, name=d.resolution_name, source=d.source, status=d.status,
                             decisionId=d.decision_id)


def _suggestion(r: models.HardcodedPath, option_names: dict[str, str]) -> LlmSuggestionOut | None:
    if r.llm_at is None:
        return None
    target = r.llm_target_decision
    return LlmSuggestionOut(finding=r.llm_finding or "", explanation=r.llm_explanation or "",
                            recommendedAction=r.llm_action or "", recommendedTargetDecision=target,
                            recommendedTargetDecisionName=option_names.get(target, target) if target else None,
                            targetDecisionReason=r.llm_target_decision_reason, categoryReason=r.llm_category_reason,
                            at=r.llm_at.isoformat())


# ---------- the decision per category (Part I) ----------


class DecisionOptionOut(BaseModel):
    id: str
    name: str
    description: str | None
    targetDescription: str | None


class LlmRecommendationOut(BaseModel):
    resolutionId: str
    name: str
    paths: int = Field(description="How many of the engagement's paths of this category the LLM recommends it for.")


class CategoryDecisionOut(BaseModel):
    category: str
    categoryName: str
    description: str
    resolutionId: str | None = Field(description="The engagement's decision, or null: not decided yet.")
    resolutionName: str | None
    source: str = Field(description="category (the engagement has a decision), default (the catalog's decision by "
                                    "default for the category, its one right answer), or none (not decided yet).")
    status: str | None = Field(None, description="pending, in_review or approved.")
    decisionId: str | None = Field(None, description="The usual item decision (engagement_decisions) holding it.")
    rationale: str | None = None
    approverName: str | None = None
    approverRole: str | None = None
    decisionDate: str | None = None
    version: int = Field(description="The decision's version, 0 when it has none: send it in If-Match when recording "
                                     "it (PUT /api/engagements/{id}/items/{item}/decision?category=...).")
    paths: int = Field(0, description="How many of the engagement's paths have this category.")
    pathExceptions: int = Field(0, description="How many of them have their own decision.")
    allowed: list[str] = Field(default_factory=list, description="The options (resolution ids) a decision for this "
                                                                 "category may choose, in display order.")
    decisionNeeded: bool = Field(True, description="False: no choice to make, the paths stay as they are; no "
                                                   "decision is recorded for the category.")
    defaultResolution: str | None = Field(None, description="The decision the category takes by default (its one "
                                                            "right answer), with no one to choose; null: a person decides.")
    llmRecommendations: list[LlmRecommendationOut] = Field(
        default_factory=list, description="The target decisions the LLM recommends for this category's paths across "
                                          "the engagement's repositories, most paths first. Recommendations only.")


class CategoryDecisionsOut(BaseModel):
    engagementId: str
    itemId: str = Field(description="The catalog item whose resolutions are the decisions.")
    options: list[DecisionOptionOut]
    categories: list[CategoryDecisionOut]


def _engagement(db: Session, engagement_id: str) -> models.Engagement:
    engagement = db.get(models.Engagement, engagement_id)
    if engagement is None:
        raise error(404, f"Engagement '{engagement_id}' not found", code="NOT_FOUND")
    return engagement


def _category_decisions(db: Session, engagement_id: str) -> CategoryDecisionsOut:
    types.refresh(db)
    opts = decisions.options(db)
    names = {r.id: r.name for r in db.query(models.ItemResolution).filter(          # a deprecated one keeps its name
        models.ItemResolution.item_id == types.decision_item())}
    live = [o.id for o in opts]
    by_category, by_path = decisions.for_engagement(db, engagement_id)
    recommended: dict[str, list[LlmRecommendationOut]] = {}
    counts: dict[str, int] = {}
    exceptions: dict[str, int] = {}
    for category, target, file_path, value in (
            db.query(models.HardcodedPath.category, models.HardcodedPath.llm_target_decision,
                     models.HardcodedPath.file_path, models.HardcodedPath.original_value)
            .join(models.Repository, models.Repository.id == models.HardcodedPath.repository_id)
            .filter(models.Repository.engagement_id == engagement_id, models.Repository.deleted_at.is_(None))):
        counts[category] = counts.get(category, 0) + 1
        if (file_path, value) in by_path:
            exceptions[category] = exceptions.get(category, 0) + 1
        if target:
            bucket = recommended.setdefault(category, [])
            hit = next((r for r in bucket if r.resolutionId == target), None)
            if hit is None:
                bucket.append(LlmRecommendationOut(resolutionId=target, name=names.get(target, target), paths=1))
            else:
                hit.paths += 1
    rows = []
    for c in types.categories():
        d = by_category.get(c["id"], decisions.NONE)
        rows.append(CategoryDecisionOut(
            category=c["id"], categoryName=c["name"], description=c["description"], resolutionId=d.resolution_id,
            resolutionName=d.resolution_name, source=d.source, status=d.status, decisionId=d.decision_id,
            rationale=d.rationale, approverName=d.approver_name, approverRole=d.approver_role,
            decisionDate=d.decision_date.isoformat() if d.decision_date else None, version=d.version,
            paths=counts.get(c["id"], 0), pathExceptions=exceptions.get(c["id"], 0),
            allowed=types.allowed_decisions(c["id"], live), decisionNeeded=types.decision_needed(c["id"]),
            defaultResolution=types.default_decision(c["id"]),
            llmRecommendations=sorted(recommended.get(c["id"], []), key=lambda r: (-r.paths, r.name))))
    return CategoryDecisionsOut(
        engagementId=engagement_id, itemId=types.decision_item(),
        options=[DecisionOptionOut(id=o.id, name=o.name, description=o.description,
                                   targetDescription=o.target_description) for o in opts],
        categories=rows)


@router.get("/engagements/{engagement_id}/path-category-decisions", response_model=CategoryDecisionsOut,
            summary="The decision for each category of hardcoded path in an engagement",
            operation_id="list_path_category_decisions",
            responses={404: {"model": ErrorResponse, "description": "No engagement exists with this id."}})
def list_path_category_decisions(engagement_id: str, db: Session = Depends(get_db)):
    """One catalog item plus one category is one decision: per category, the engagement's decision (none until it
    records one, through the usual item decision with ?category=), how many paths have the category and how many of
    them have their own decision, the LLM's recommendations, and the resolutions to choose from."""
    _engagement(db, engagement_id)
    return _category_decisions(db, engagement_id)
