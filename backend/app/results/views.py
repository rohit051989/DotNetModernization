"""The repository page's views over its stored results (app.results): the Overview's figures and the lists of the
fingerprint, dependencies, unused code and work list, served from the database a page at a time. Read-only.

A list reads the stored artifact the view names by id, so an execution's own artifact can be shown the same way. The
items keep the artifact's own fields, so the views render them as they render the artifact; what the view used to
compute over the whole artifact (groups, counts, the order) is computed here, by the database.
"""
import csv
import datetime
import io
import re
import uuid
from typing import Literal

from fastapi import APIRouter, Depends, Query
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.orm import Session

from app import models
from app.db import get_db
from app.errors import ErrorResponse, error
from app.results import held, last_scan, store
from app.results.paging import PAGE, PageOut, PageParams, page

router = APIRouter(prefix="/api", tags=["Results"])

_NOT_STORED = {"model": ErrorResponse, "description": "No such artifact in the database."}


# ---------------------------------------------------------------- what the repository page reads

class ResultOut(BaseModel):
    artifact_id: uuid.UUID
    job_execution_id: uuid.UUID
    created_at: datetime.datetime
    head: dict = Field(description="The artifact's top-level fields other than lists: its summary, counts, versions.")


class WaitingScanOut(BaseModel):
    job_execution_id: uuid.UUID
    step: str | None = Field(description="The step it is paused at, by slug (path-category-llm).")
    message: str | None = Field(description="The step's message: what it waits for, and until when.")
    since: datetime.datetime


class FailedScanOut(BaseModel):
    job_execution_id: uuid.UUID
    status: str = Field(description="How the run ended: FAILED, STOPPED or ABANDONED (or still running with a failed step).")
    failed_step: str | None = Field(description="The step that failed, by slug.")
    message: str | None = Field(description="The first line of the step's message; the full text is on the Activity tab.")
    at: datetime.datetime
    results_from: dict[str, datetime.datetime | None] = Field(
        description="Each step that did not complete in that run, and when it last did: the date of the results its "
                    "views show instead (null: it never has).")
    kind: Literal["scan", "preparation"] = Field(
        default="scan", description="scan: the run failed at a step. preparation: the run completed, but its "
                                    "conversion-preparation did not prepare, so the Conversion tab shows an earlier "
                                    "conversion (app.results.last_scan.failed_preparation).")


class RepositoryResultsOut(BaseModel):
    repository_id: uuid.UUID
    results: dict[str, ResultOut] = Field(description="The newest stored artifact of each kind the page reads.")
    held_on: str | None = Field(description="Where the repository was scanned, when that is another machine: \"on Ann's "
                                            "machine (PC-17)\".")
    not_copied: int = Field(description="Kinds of result this repository has scans of whose results are not in the "
                                        "database: scans made before central results, never copied (python -m "
                                        "app.results copy-existing on the machine that made them).")
    not_copied_note: str | None = None
    failed_scan: FailedScanOut | None = Field(
        default=None, description="The latest discovery run, when it failed: the views of the steps it did not complete "
                                  "show older results (app.results.last_scan).")
    waiting_scan: WaitingScanOut | None = Field(
        default=None, description="The latest discovery run, when it is paused at a step that waits (the LLM category "
                                  "mapping): not completed, not failed (app.results.last_scan.waiting_scan).")


def _repository(db: Session, repository_id: uuid.UUID) -> models.Repository:
    repo = db.get(models.Repository, repository_id)
    if repo is None or repo.deleted_at is not None:
        raise error(404, f"Repository '{repository_id}' not found", code="NOT_FOUND")
    return repo


@router.get(
    "/repositories/{repository_id}/results",
    response_model=RepositoryResultsOut,
    summary="Get the newest stored result of each kind for a repository, without its lists",
    operation_id="get_repository_results",
    responses={404: {"model": ErrorResponse, "description": "No repository exists with this id."}},
)
def get_repository_results(repository_id: uuid.UUID, db: Session = Depends(get_db)):
    """What the Overview's figures, the tab labels and each view's header read: each kind's summary and counts. The
    lists come a page at a time from the views' own endpoints."""
    repo = _repository(db, repository_id)
    rows = db.execute(text("""
        select distinct on (a.artifact_type) a.artifact_type, a.artifact_id, a.job_execution_id, a.created_at, c.head
        from result_artifacts a join result_contents c on c.checksum = a.checksum
        where a.repository_id = :r
        order by a.artifact_type, a.created_at desc, a.artifact_id desc
    """), {"r": repository_id}).all()
    results = {r.artifact_type: ResultOut(artifact_id=r.artifact_id, job_execution_id=r.job_execution_id,
                                          created_at=r.created_at, head=r.head) for r in rows}
    # Kinds scanned before central results and never copied: named, so an empty tab is explained.
    scanned = set(db.execute(text("""
        select distinct w.artifact_type
        from wf_artifacts w join wf_job_executions j on j.id = w.job_execution_id
        join wf_job_instances i on i.id = j.job_instance_id
        where i.parameters->>'repository_id' = :r and w.artifact_type = any(:types)
    """), {"r": str(repository_id), "types": list(store.REPOSITORY_TYPES)}).scalars())
    missing = sorted(scanned - set(results))
    where = held.repository_where(db, repo)
    note = None
    if missing:
        note = (f"Results of scans made before they were kept in the database ({', '.join(missing)}) are only in the run "
                f"folder of the machine that made them, {where}. They appear after the repository's next scan, or once "
                "its owner runs python -m app.results copy-existing there.")
    return RepositoryResultsOut(repository_id=repository_id, results=results,
                                held_on=where if held.elsewhere(repo.registered_host) else None,
                                not_copied=len(missing), not_copied_note=note,
                                failed_scan=last_scan.failed_scan(db, repository_id)
                                or last_scan.failed_preparation(db, repository_id),
                                waiting_scan=last_scan.waiting_scan(db, repository_id))


def _stored(db: Session, artifact_id: uuid.UUID, artifact_type: str) -> models.ResultArtifact:
    row = db.get(models.ResultArtifact, artifact_id)
    if row is None or row.artifact_type != artifact_type:
        raise error(404, f"No {artifact_type} '{artifact_id}' in the database", code="NOT_FOUND")
    return row


# The stored content of one artifact, for the lists' sources.
_CONTENT = "select c.content from result_artifacts a join result_contents c on c.checksum = a.checksum where a.artifact_id = :a"


# ---------------------------------------------------------------- application-fingerprint

# The other tech stacks' fingerprints are not in the artifact: the .NET program writes it and a stack's own hook writes
# its rows straight to fingerprint_signals and project_fingerprints (steps/step-003-fingerprinting/dispatch.py). Those
# rows belong to the repository's latest scan, so they are read only with the repository's newest fingerprint, and only
# for projects of a stack that is still recorded (a switched-off stack's leftover rows are not shown).
# The extractors of every stack but .NET, from the extractors table, so a new pack's extractor needs no edit here.
_STACK_EXTRACTORS = "(select x.name from extractors x where x.tech_stack_id is not null and x.tech_stack_id <> 'dotnet')"
_IS_NEWEST_FINGERPRINT = """a.artifact_id = (
        select l.artifact_id from result_artifacts l
        where l.repository_id = a.repository_id and l.artifact_type = 'application-fingerprint'
        order by l.created_at desc, l.artifact_id desc limit 1)"""

_SIGNALS = f"""
    select coalesce(s->>'category', 'UNCATEGORISED') as category, project, s
    from (
        select p->>'projectPath' as project, s
        from ({_CONTENT}) d, jsonb_array_elements(coalesce(d.content->'projects', '[]')) p,
             jsonb_array_elements(coalesce(p->'signals', '[]')) s
        union all
        select '(repository)', s
        from ({_CONTENT}) d, jsonb_array_elements(coalesce(d.content->'repositorySignals', '[]')) s
        union all
        select pr.relative_path, jsonb_build_object(
                   'category', r.signal_category, 'name', r.signal_name, 'value', r.value,
                   'sourcePath', r.source_path, 'occurrenceCount', r.occurrence_count,
                   'extractionConfidence', r.extraction_confidence)
        from result_artifacts a
        join fingerprint_signals r on r.repository_id = a.repository_id and r.extractor in {_STACK_EXTRACTORS}
        join projects pr on pr.id = r.project_id and pr.tech_stack_id is not null and pr.tech_stack_id <> 'dotnet'
        where a.artifact_id = :a and {_IS_NEWEST_FINGERPRINT}
    ) x
"""

_STACK_STATUSES = f"""
    select upper(f.fingerprint_status) as status
    from result_artifacts a
    join project_fingerprints f on f.repository_id = a.repository_id
    join projects pr on pr.id = f.project_id and pr.tech_stack_id is not null and pr.tech_stack_id <> 'dotnet'
    where a.artifact_id = :a and {_IS_NEWEST_FINGERPRINT}
"""


class SignalCategoryOut(BaseModel):
    category: str
    signals: int
    distinct: int


class FingerprintOverviewOut(BaseModel):
    status_counts: dict[str, int] = Field(description="Projects by fingerprintStatus.")
    categories: list[SignalCategoryOut] = Field(description="Every signal category, most signals first: bounded by the "
                                                            "signal registry.")


@router.get(
    "/results/{artifact_id}/fingerprint",
    response_model=FingerprintOverviewOut,
    summary="Get a stored application fingerprint's categories and project statuses",
    operation_id="get_fingerprint_overview",
    responses={404: _NOT_STORED},
)
def get_fingerprint_overview(artifact_id: uuid.UUID, db: Session = Depends(get_db)):
    _stored(db, artifact_id, "application-fingerprint")
    categories = db.execute(text(f"""
        select category, count(*) as signals, count(distinct coalesce(s->>'name', '')) as distinct
        from ({_SIGNALS}) x group by category order by count(*) desc, category
    """), {"a": artifact_id}).all()
    statuses = db.execute(text(f"""
        select status, count(*) as n from (
            select coalesce(p->>'fingerprintStatus', 'UNKNOWN') as status
            from ({_CONTENT}) d, jsonb_array_elements(coalesce(d.content->'projects', '[]')) p
            union all
            {_STACK_STATUSES}
        ) x group by status order by status
    """), {"a": artifact_id}).all()
    return FingerprintOverviewOut(status_counts={s.status: s.n for s in statuses},
                                  categories=[SignalCategoryOut(category=c.category, signals=c.signals, distinct=c.distinct)
                                              for c in categories])


@router.get(
    "/results/{artifact_id}/fingerprint/signals",
    response_model=PageOut,
    summary="Get a page of one signal category of a stored application fingerprint",
    operation_id="list_fingerprint_signals",
    responses={404: _NOT_STORED},
)
def list_fingerprint_signals(artifact_id: uuid.UUID, category: str = Query(...), paging: PageParams = Depends(),
                             db: Session = Depends(get_db)):
    """Items: name, value, project ("(repository)" for a repository-wide signal), sourcePath, occurrences and
    confidence; by name, then project. The filter matches name, value and project."""
    _stored(db, artifact_id, "application-fingerprint")
    source = f"""
        select jsonb_build_object('name', coalesce(s->>'name', ''), 'value', s->>'value', 'project', project,
                                  'sourcePath', s->>'sourcePath',
                                  'occurrences', coalesce((s->>'occurrenceCount')::numeric, 1),
                                  'confidence', coalesce((s->>'extractionConfidence')::numeric, 1)) as item,
               lower(concat_ws(' ', s->>'name', s->>'value', project)) as search,
               lower(coalesce(s->>'name', '')) as k_name, lower(project) as k_project
        from ({_SIGNALS}) x where category = :category
    """
    return page(db, source, {"a": artifact_id, "category": category}, paging, order="k_name, k_project")


# ---------------------------------------------------------------- dependency-assessment

# Part G's order: no compatible version first, then vulnerable, then breaking, unknown, safe and current.
_RANK = """case when pk->>'outcome' = 'no_compatible_version' then 0
                when jsonb_typeof(pk->'vulnerable') = 'object' then 1
                else 2 + coalesce(array_position(array['no_compatible_version', 'upgrade_breaking', 'framework_provided',
                                                       'unknown', 'upgrade_safe', 'current'], pk->>'outcome') - 1, 0) end"""

_USES = f"""
    select p->>'projectPath' as project, pk, lower(coalesce(pk->>'packageId', '')) as pid,
           coalesce(pk->>'currentVersion', '—') as ver, {_RANK} as rank
    from ({_CONTENT}) d, jsonb_array_elements(coalesce(d.content->'projects', '[]')) p,
         jsonb_array_elements(coalesce(p->'packages', '[]')) pk
"""


def _version_key(version: str):
    """The order of versions as the view shows them: numbers compared as numbers."""
    return [(0, int(part), "") if part.isdigit() else (1, 0, part.lower()) for part in re.split(r"(\d+)", version) if part]


@router.get(
    "/results/{artifact_id}/dependencies/feeds",
    response_model=list[dict],
    summary="Get the feeds a stored dependency assessment was answered from",
    operation_id="list_dependency_feeds",
    responses={404: _NOT_STORED},
)
def list_dependency_feeds(artifact_id: uuid.UUID, db: Session = Depends(get_db)):
    """Each feed once (by url and role), by role: a handful, so not paged."""
    _stored(db, artifact_id, "dependency-assessment")
    feeds = db.execute(text(f"""
        select distinct on (f->>'url', f->>'role') f
        from ({_CONTENT}) d, jsonb_array_elements(coalesce(d.content->'projects', '[]')) p,
             jsonb_array_elements(coalesce(p->'feeds', '[]')) f
        order by f->>'url', f->>'role'
    """), {"a": artifact_id}).scalars().all()
    return sorted(feeds, key=lambda f: f.get("role") or "")


# Where each package came from, as the dependency-hierarchy step decided (the Dependency graph tab shows the same).
# One row per package id: internal if any version is, else external if any is, else unknown. A package id the graph
# does not hold has no row here: it is "not classified" (the graph caps its packages, and may be from another run).
_ORIGINS = """
    select lower(n.detail->'package'->>'packageId') as opid,
           case when bool_or(n.detail->'package'->>'origin' = 'internal') then 'internal'
                when bool_or(n.detail->'package'->>'origin' = 'external') then 'external'
                else 'unknown' end as origin,
           (array_agg(n.detail->'package'->>'originBasis' order by n.node_id))[1] as basis,
           (array_agg(n.detail->'package'->'producer' order by n.node_id)
                filter (where jsonb_typeof(n.detail->'package'->'producer') = 'object'))[1] as producer
    from hierarchy_nodes n
    where n.repository_id = :rid and n.node_type = 'package'
    group by 1
"""

# The part a package belongs to: the unknown and the not classified are with the internal ones, flagged.
_PART = "case when origin = 'external' then 'external' else 'internal' end"


def _hierarchy_scanned(db: Session, repository_id: uuid.UUID | None) -> bool:
    return repository_id is not None and db.execute(text(
        "select 1 from hierarchy_nodes where repository_id = :rid limit 1"), {"rid": repository_id}).first() is not None


class OriginCountsOut(BaseModel):
    internal: int = Field(description="Package ids in the Internal part: internal, unresolved and not classified.")
    external: int
    unresolved: int = Field(description="Of internal: no feed could say where the package comes from.")
    not_classified: int = Field(description="Of internal: not in the dependency graph (it caps its packages, or is from "
                                            "another run).")


class DependencyOriginsOut(BaseModel):
    hierarchy_scanned: bool = Field(description="False until dependency-hierarchy has run: the packages are not split.")
    origin_counts: OriginCountsOut


@router.get(
    "/results/{artifact_id}/dependencies/origins",
    response_model=DependencyOriginsOut,
    summary="Get how many packages of a stored dependency assessment are internal and external",
    operation_id="get_dependency_origins",
    responses={404: _NOT_STORED},
)
def get_dependency_origins(artifact_id: uuid.UUID, db: Session = Depends(get_db)):
    """Distinct package ids over the whole assessment, whatever the list's filters: the switch's labels."""
    artifact = _stored(db, artifact_id, "dependency-assessment")
    rid = artifact.repository_id
    scanned = _hierarchy_scanned(db, rid)
    counts = {r.origin: r.n for r in db.execute(text(f"""
        select coalesce(o.origin, 'not_classified') as origin, count(*) as n
        from (select distinct pid from ({_USES}) u) p left join ({_ORIGINS}) o on o.opid = p.pid
        group by 1
    """), {"a": artifact_id, "rid": rid}).all()} if scanned else {}
    unresolved, not_classified = counts.get("unknown", 0), counts.get("not_classified", 0)
    return DependencyOriginsOut(hierarchy_scanned=scanned, origin_counts=OriginCountsOut(
        internal=counts.get("internal", 0) + unresolved + not_classified, external=counts.get("external", 0),
        unresolved=unresolved, not_classified=not_classified))


@router.get(
    "/results/{artifact_id}/dependencies/packages",
    response_model=PageOut,
    summary="Get a page of the packages of a stored dependency assessment",
    operation_id="list_dependency_packages",
    responses={404: _NOT_STORED},
)
def list_dependency_packages(artifact_id: uuid.UUID, show_current: bool = Query(False), paging: PageParams = Depends(),
                             db: Session = Depends(get_db),
                             part: Literal["all", "internal", "external"] = Query("all", description=(
                                 "Internal: internal, unresolved and not classified packages; external: the public ones. "
                                 "Ignored until dependency-hierarchy has run."))):
    """One item per package id: packageId, drift, projectCount and its versions, each with the projects referencing
    it there (useCount, the first 20 as `projects`), the outcomes they have, the worst project's assessment (`worst`)
    and where the first declares it. What blocks first comes first. Without show_current, a package current
    everywhere is left out unless it drifts. The filter matches the package id and the projects' paths.
    Once dependency-hierarchy has run, each item also has `origin` (internal, external, unknown; null when the graph
    does not hold the package), `originBasis` and `producer`; before, all three are null."""
    artifact = _stored(db, artifact_id, "dependency-assessment")
    rid = artifact.repository_id
    scanned = _hierarchy_scanned(db, rid)
    source = f"""
        select jsonb_build_object('pid', u.pid, 'origin', min(o.origin), 'originBasis', min(o.basis),
                                  'producer', (array_agg(o.producer))[1]) as item,
               u.pid as k_pid, min(u.rank) as rank, min(u.pk->>'packageId') as display,
               count(distinct u.ver) as versions, bool_and(u.pk->>'outcome' = 'current') as all_current,
               lower(min(u.pk->>'packageId') || ' ' || string_agg(u.project, ' ')) as search,
               coalesce(min(o.origin), 'not_classified') as origin
        from ({_USES}) u left join ({_ORIGINS}) o on o.opid = u.pid group by u.pid
    """
    where = "true" if show_current else "(versions > 1 or not all_current)"
    if scanned and part != "all":
        where += f" and {_PART} = :part"
    result = page(db, source, {"a": artifact_id, "rid": rid if scanned else None, "part": part}, paging,
                  order="rank, lower(display), k_pid", where=where)
    pids = [i["pid"] for i in result.items]
    if not pids:
        return result
    origins = {i["pid"]: i for i in result.items}
    versions = db.execute(text(f"""
        select pid, ver, count(*) as use_count,
               (array_agg(pk->>'packageId' order by project))[1] as package_id,
               array_agg(distinct coalesce(pk->>'outcome', '')) as outcomes,
               (array_agg(jsonb_build_object('project', project, 'pkg', pk) order by rank, project))[1] as worst,
               (array_agg(jsonb_build_object('project', project, 'declaredAt', pk->'declaredAt') order by project))[1] as first,
               (array_agg(project order by project))[1:{PAGE}] as projects
        from ({_USES}) u where pid = any(:pids) group by pid, ver
    """), {"a": artifact_id, "pids": pids}).all()
    by_pid: dict[str, list] = {}
    for v in versions:
        by_pid.setdefault(v.pid, []).append(v)
    distinct_projects = dict(db.execute(text(f"""
        select pid, count(distinct project) from ({_USES}) u where pid = any(:pids) group by pid
    """), {"a": artifact_id, "pids": pids}).all())
    items = []
    for pid in pids:
        rows = sorted(by_pid.get(pid, []), key=lambda v: _version_key(v.ver))
        found = origins[pid]
        items.append({
            "origin": found.get("origin"), "originBasis": found.get("originBasis"), "producer": found.get("producer"),
            "packageId": rows[0].package_id if rows else pid,
            "drift": len(rows) > 1,
            "projectCount": distinct_projects.get(pid, 0),
            "versions": [{"version": v.ver, "useCount": v.use_count, "outcomes": sorted(v.outcomes), "worst": v.worst,
                          "first": v.first, "projects": v.projects} for v in rows],
        })
    return PageOut(total=result.total, matching=result.matching, offset=result.offset, items=items)


@router.get(
    "/results/{artifact_id}/dependencies/uses",
    response_model=PageOut,
    summary="Get a page of the projects referencing one package at one version, with their assessments",
    operation_id="list_dependency_uses",
    responses={404: _NOT_STORED},
)
def list_dependency_uses(artifact_id: uuid.UUID, package_id: str = Query(...),
                         version: str | None = Query(None, description="One version; none: every version in use."),
                         paging: PageParams = Depends(), db: Session = Depends(get_db)):
    """Items: project and pkg, the project's own assessment of the package; by project (then version). The filter
    matches the project's path."""
    _stored(db, artifact_id, "dependency-assessment")
    source = f"""
        select jsonb_build_object('project', project, 'pkg', pk) as item, lower(project) as search, project as k, ver
        from ({_USES}) u where pid = lower(:package_id) and (cast(:version as text) is null or ver = :version)
    """
    return page(db, source, {"a": artifact_id, "package_id": package_id, "version": version}, paging, order="k, ver")


@router.get(
    "/results/{artifact_id}/dependencies/project",
    response_model=dict | None,
    summary="Get one project's entry in a stored dependency assessment",
    operation_id="get_dependency_project",
    responses={404: _NOT_STORED},
)
def get_dependency_project(artifact_id: uuid.UUID, path: str = Query(...), db: Session = Depends(get_db)):
    """The project's status, reason and packages, for the dependency graph's details panel; null when the project is
    not in the assessment."""
    _stored(db, artifact_id, "dependency-assessment")
    return db.execute(text(f"""
        select p from ({_CONTENT}) d, jsonb_array_elements(coalesce(d.content->'projects', '[]')) p
        where lower(p->>'projectPath') = lower(:path) limit 1
    """), {"a": artifact_id, "path": path}).scalar()


# ---------------------------------------------------------------- item-occurrences: the work list

# One row per item in a project, with what the list sorts and counts by. A found item's files are its located
# occurrences; `possible` those whose every piece of evidence is ambiguous.
_GROUPS = f"""
    select p->>'projectPath' as project, p->>'projectId' as project_id, i as item,
           coalesce(i->>'itemId', '') as item_id, coalesce(i->>'detectionState', '') as state,
           coalesce(o.files, 0) as files, coalesce(o.possible, 0) as possible
    from ({_CONTENT}) d, jsonb_array_elements(coalesce(d.content->'projects', '[]')) p,
         jsonb_array_elements(coalesce(p->'items', '[]')) i
         left join lateral (
             select count(*) filter (where coalesce(e->>'filePath', '') <> '') as files,
                    count(*) filter (where coalesce(e->>'filePath', '') <> '' and e->>'certainty' = 'possible') as possible
             from jsonb_array_elements(coalesce(i->'occurrences', '[]')) e
             where i->>'detectionState' = 'found'
         ) o on true
"""
_STATE_RANK = """case g.state when 'found' then 0 when 'not_checked' then 1 when 'excluded' then 2
                            when 'checked_absent' then 3 when 'skipped' then 4 else 9 end"""


class WorkItemTotalsOut(BaseModel):
    occurrence_rows: int = Field(description="Found occurrences, one per file; an unlocated found item counts one.")
    possible_rows: int = Field(description="Of those, the ones whose every piece of evidence is ambiguous.")
    out_of_scope_items: int = Field(0, description="Found work items in projects left out of the conversion's scope "
                                                   "(app.scope): kept in the list, marked, never deleted.")
    out_of_scope_projects: int = Field(0, description="Projects left out of the conversion's scope.")
    not_applicable_items: int = Field(0, description="Found work items of items the engagement decided are not applicable "
                                                     "(app.items.applicability): kept in the list, marked, never open work.")


def _left_out(db: Session, repository_id) -> list[str]:
    """The projects left out of the repository's conversion scope now (app.scope), by path."""
    from app.scope import service as scope_service

    return sorted(scope_service.excluded_paths(db, repository_id)) if repository_id else []


@router.get(
    "/results/{artifact_id}/work-items/totals",
    response_model=WorkItemTotalsOut,
    summary="Get the occurrence totals of a stored work list",
    operation_id="get_work_item_totals",
    responses={404: _NOT_STORED},
)
def get_work_item_totals(artifact_id: uuid.UUID, db: Session = Depends(get_db)):
    stored = _stored(db, artifact_id, "item-occurrences")
    left_out = _left_out(db, stored.repository_id)
    na = sorted(_not_applicable(db, stored.repository_id))
    row = db.execute(text(f"""
        select coalesce(sum(greatest(files, 1)), 0) as occurrences, coalesce(sum(possible), 0) as possible,
               count(*) filter (where project = any(cast(:left as text[])) and not (files > 0 and possible = files)
                                and not item_id = any(cast(:na as text[]))) as out_of_scope,
               count(*) filter (where item_id = any(cast(:na as text[])) and not (files > 0 and possible = files)) as not_applicable
        from ({_GROUPS}) g where state = 'found'
    """), {"a": artifact_id, "left": left_out, "na": na}).one()
    return WorkItemTotalsOut(occurrence_rows=row.occurrences, possible_rows=row.possible,
                             out_of_scope_items=row.out_of_scope, out_of_scope_projects=len(left_out),
                             not_applicable_items=row.not_applicable)


def _not_applicable(db: Session, repository_id) -> dict[str, dict]:
    """Items the repository's engagement decided are not applicable (app.items.applicability)."""
    from app.items import applicability

    repository = db.get(models.Repository, repository_id) if repository_id else None
    return applicability.not_applicable(db, repository.engagement_id) if repository else {}


def _work_file(occurrence: dict) -> dict:
    evidence = occurrence.get("evidence") or []
    line = (evidence[0] or {}).get("line_start") if evidence and isinstance(evidence[0], dict) else None
    return {"filePath": occurrence.get("filePath") or "", "line": line or None, "value": occurrence.get("value"),
            "certainty": occurrence.get("certainty") or "confirmed"}


def _sorted_files(item: dict) -> list[dict]:
    files = [_work_file(o) for o in item.get("occurrences") or [] if o.get("filePath")]
    return sorted(files, key=lambda f: (f["certainty"] == "possible", f["filePath"].lower(), (f["value"] or "").lower()))


def _by_file(files: list[dict]) -> list[dict]:
    grouped: dict[str, list[dict]] = {}
    for f in files:
        grouped.setdefault(f["filePath"], []).append({k: v for k, v in f.items() if k != "filePath"})
    return [{"filePath": path, "values": values} for path, values in grouped.items()]


def elements(row) -> list[str]:
    """The code elements using a hardcoded path, `Class.Method()` (or `Class` at class level), each once."""
    out: list[str] = []
    for u in row.uses or []:
        name = u.get("inClass") or ""
        if u.get("inMethod"):
            name = f"{name}.{u['inMethod']}()" if name else f"{u['inMethod']}()"
        if name and name not in out:
            out.append(name)
    return out


def code_locations(row) -> list[dict]:
    """Where the code uses a hardcoded path: file, line and the element (`Class.Method()`) at each place, each place
    once, so the work list links them like Discovery does (a config value used in code is one entry, with both).
    The path's own place is kept only for the element it is in (a C# line's method); a config line's is the path."""
    seen, out = set(), []
    for u in row.uses or []:
        place = (u.get("file"), u.get("line"))
        if not u.get("file") or place in seen:
            continue
        seen.add(place)
        name = u.get("inClass") or ""
        if u.get("inMethod"):
            name = f"{name}.{u['inMethod']}()" if name else f"{u['inMethod']}()"
        if place == (row.file_path, row.line) and not name:
            continue
        out.append({"file": u["file"], "line": u.get("line"), "element": name or None})
    return out


def _path_categories(db: Session, repository_id, item_id: str):
    """For the hardcoded path item (docs/38-PATH-CLASSIFICATION.md Part I): a function adding to an occurrence its
    path's category (the LLM's, live from hardcoded_paths) and that category's decision for the repository's
    engagement; None for every other item."""
    from app.paths import decisions, types

    if not repository_id or item_id != types.decision_item():
        return None
    types.refresh(db)
    repo = db.get(models.Repository, repository_id)
    by_category, by_path = decisions.for_engagement(db, repo.engagement_id if repo else None)
    option_names = {o.id: o.name for o in decisions.options(db)}
    names = types.display_names()
    by_place = {(r.file_path, r.original_value): r
                for r in db.query(models.HardcodedPath).filter(models.HardcodedPath.repository_id == repository_id)}

    def add(f: dict) -> dict:
        row = by_place.get((f["filePath"], f["value"]))
        if row is None:
            return f
        d = decisions.target(by_category, by_path, row.file_path, row.original_value, row.category)
        return {**f, "category": row.category, "categoryName": names.get(row.category, row.category),
                "decision": d.resolution_name, "decisionSource": d.source, "decisionStatus": d.status,
                "recommendedDecision": option_names.get(row.llm_target_decision, row.llm_target_decision),
                "elements": elements(row), "codeLocations": code_locations(row)}
    return add


def _first_page(entries: list[dict]) -> dict:
    """A row's nested list, its first page sent with the row so opening the list costs no request."""
    return PageOut(total=len(entries), matching=len(entries), offset=0, items=entries[:PAGE]).model_dump()


@router.get(
    "/results/{artifact_id}/work-items",
    response_model=PageOut,
    summary="Get a page of a stored work list, with each row's decision",
    operation_id="list_work_items",
    responses={404: _NOT_STORED},
)
def list_work_items(artifact_id: uuid.UUID, show_all: bool = Query(False), paging: PageParams = Depends(),
                    db: Session = Depends(get_db)):
    """One item per item in a project: itemId, name (the catalog's), groupBy, scope, project, projectId, attribute,
    state, reason, fileCount, possibleCount, distinctFiles, the first page of its files (`files`: occurrences, or
    files with their values for a value-grouped item), evidencePaths, and `decision` (the engagement's decision for
    the item, and what another item's decision means for it on this project). Found first, then not checked; without
    show_all, only those two. The filter matches the item's name and id, the project's path, and the methods and
    types the item was found in. `outOfScope`: the
    project is left out of the repository's conversion scope (app.scope); the row stays, marked. `notApplicable`: the
    engagement decided the item is not applicable (app.items.applicability); the row stays, marked, and is no work."""
    stored = _stored(db, artifact_id, "item-occurrences")
    # A filter also reaches the methods and types the item was found in (each occurrence's evidence); built only then,
    # as it reads every occurrence.
    methods = """, (select string_agg(concat_ws(' ', ev->>'member', ev->>'declaring_type'), ' ')
                    from jsonb_array_elements(coalesce(g.item->'occurrences', '[]'::jsonb)) o,
                         jsonb_array_elements(coalesce(o->'evidence', '[]'::jsonb)) ev)""" if paging.q else ""
    source = f"""
        select jsonb_build_object('project', g.project, 'projectId', g.project_id, 'item', g.item,
                                  'name', ci.name, 'groupBy', coalesce(ci.detection->'occurrence_source'->>'group_by', 'source_path'),
                                  'fileCount', g.files, 'possibleCount', g.possible) as item,
               lower(concat_ws(' ', ci.name, g.item_id, g.project{methods})) as search,
               {_STATE_RANK} as k_state, g.item_id as k_item, (g.files > 0 and g.possible = g.files) as k_possible,
               g.project as k_project, g.state
        from ({_GROUPS}) g left join catalog_items ci on ci.id = g.item_id
    """
    where = "true" if show_all else "state in ('found', 'not_checked')"
    result = page(db, source, {"a": artifact_id}, paging, order="k_state, k_item, k_possible, k_project", where=where)

    from app.routers import item_decisions

    projects = {r["projectId"] for r in result.items if r.get("projectId")}
    decisions = item_decisions.work_list_decisions(db, stored.repository_id, project_ids=projects) if stored.repository_id else None
    # Part O: a row of a project left out of the conversion's scope stays in the list, marked out of scope.
    left_out = set(_left_out(db, stored.repository_id))
    # A row of an item the engagement decided is not applicable stays in the list, marked; it is no open work.
    not_applicable = _not_applicable(db, stored.repository_id)
    items = []
    for row in result.items:
        item = row["item"]
        state = item.get("detectionState") or ""
        files = _sorted_files(item) if state == "found" else []
        enrich = _path_categories(db, stored.repository_id, item.get("itemId") or "") if files else None
        if enrich is not None:
            files = [enrich(f) for f in files]
        occurrences = item.get("occurrences") or []
        evidence_paths = [] if files else sorted({e.get("source_path") for o in occurrences for e in (o.get("evidence") or [])
                                                  if isinstance(e, dict) and e.get("source_path")})
        by_value = row["groupBy"] == "source_path_and_value"
        item_id = item.get("itemId") or ""
        note = None
        if decisions is not None:
            for p in decisions.projects:
                if p.project_id == row["projectId"]:
                    note = p.items.get(item_id)
        decision = decisions.decisions.get(item_id) if decisions is not None else None
        items.append({
            "itemId": item_id, "name": row.get("name"), "groupBy": row["groupBy"], "scope": item.get("scope") or "",
            "project": row["project"] or "", "projectId": row["projectId"] or "",
            "attribute": next((o.get("value") for o in occurrences if o.get("value")), None) if item.get("scope") == "application" else None,
            "state": state, "reason": item.get("reason"),
            "fileCount": len(files), "possibleCount": sum(1 for f in files if f["certainty"] == "possible"),
            "distinctFiles": len({f["filePath"] for f in files}),
            "files": _first_page(_by_file(files) if by_value else files),
            "evidencePaths": evidence_paths,
            "decision": decision.model_dump(mode="json") if decision is not None else None,
            "note": note.model_dump(mode="json") if note is not None else None,
            "outOfScope": (row["project"] or "") in left_out,
            "notApplicable": item_id in not_applicable,
        })
    return PageOut(total=result.total, matching=result.matching, offset=result.offset, items=items)


@router.get(
    "/results/{artifact_id}/work-items/files",
    response_model=PageOut,
    summary="Get a page of one work-list row's files",
    operation_id="list_work_item_files",
    responses={404: _NOT_STORED},
)
def list_work_item_files(artifact_id: uuid.UUID, project_id: str = Query(...), item_id: str = Query(...),
                         by_file: bool = Query(False, description="Files with their values (a value-grouped item), "
                                                                  "rather than one item per occurrence."),
                         paging: PageParams = Depends(), db: Session = Depends(get_db)):
    """Occurrences (filePath, line, value, certainty), confirmed first, then by file and value; or, by_file, each
    file once with its values. The filter matches the file's path and the values."""
    stored = _stored(db, artifact_id, "item-occurrences")
    item = db.execute(text(f"""
        select i from ({_CONTENT}) d, jsonb_array_elements(coalesce(d.content->'projects', '[]')) p,
             jsonb_array_elements(coalesce(p->'items', '[]')) i
        where p->>'projectId' = :project and i->>'itemId' = :item limit 1
    """), {"a": artifact_id, "project": project_id, "item": item_id}).scalar()
    if item is None:
        raise error(404, f"No {item_id} on project {project_id} in this work list", code="NOT_FOUND")
    files = _sorted_files(item) if item.get("detectionState") == "found" else []
    enrich = _path_categories(db, stored.repository_id, item_id) if files else None
    if enrich is not None:
        files = [enrich(f) for f in files]
    entries = _by_file(files) if by_file else files
    term = paging.q.lower()
    # The methods and types each file's occurrences were found in, so a method name finds its files.
    members: dict[str, str] = {}
    for o in item.get("occurrences") or []:
        text_of = " ".join(f"{e.get('member') or ''} {e.get('declaring_type') or ''}" for e in o.get("evidence") or [] if isinstance(e, dict))
        members[o.get("filePath") or ""] = f"{members.get(o.get('filePath') or '', '')} {text_of}"
    if by_file:
        hit = [e for e in entries if not term or term in " ".join([e["filePath"], members.get(e["filePath"], ""), *[v["value"] or "" for v in e["values"]]]).lower()]
    else:
        hit = [e for e in entries if not term or term in f"{e['filePath']} {e['value'] or ''} {members.get(e['filePath'], '')}".lower()]
    # One row's occurrences, from one item of the stored content: sliced here.
    return PageOut(total=len(entries), matching=len(hit), offset=paging.offset,
                   items=hit[paging.offset:paging.offset + paging.limit])


# ---------------------------------------------------------------- baseline-verification


@router.get(
    "/results/{artifact_id}/baseline-verification/projects",
    response_model=PageOut,
    summary="Get a page of the projects of a stored baseline verification",
    operation_id="list_baseline_verification_projects",
    responses={404: _NOT_STORED},
)
def list_baseline_verification_projects(artifact_id: uuid.UUID, paging: PageParams = Depends(), db: Session = Depends(get_db)):
    """One item per project: path, status (passed, failed, blocked), the steps run with exit code, seconds and output tail,
    the test counts and the test runner. Failed and blocked come first. The filter matches the path."""
    _stored(db, artifact_id, "baseline-verification")
    source = f"""
        select p as item, p->>'path' as k, lower(p->>'path') as search,
               case p->>'status' when 'failed' then 0 when 'blocked' then 1 else 2 end as rank
        from ({_CONTENT}) d, jsonb_array_elements(coalesce(d.content->'projects', '[]')) p
    """
    return page(db, source, {"a": artifact_id}, paging, order='rank, k collate "C"')
# ---------------------------------------------------------------- unused code: the Unused code section

# 38-UNUSED-CODE-AND-VULNERABILITY-ANALYSIS.md Parts G and J. One row per project, per kept finding and per dropped finding of the stored
# artifact; the lists grow with the repository, so each is paged. The Unused code lists hold the unused-code pass only:
# a finding names its pass (a 1.0.0 result's have no security pass), and the security pass drops only what the
# platform already reports, never a false alarm.
_CA_UNUSED = "coalesce(f->>'pass', 'unused_code') = 'unused_code'"
# A dropped finding names its pass; one stored before that did not, and then only the security pass's "already
# reported" drops were security's.
_CA_DROPPED_PASS = "coalesce(x->>'pass', case when x->>'reason' = 'already_reported' then 'security' else 'unused_code' end)"
_CA_UNUSED_DROPPED = f"{_CA_DROPPED_PASS} = 'unused_code'"
# The security pass's rules (Part E2): Microsoft's, and the platform's own MPS checks. The run's rule list holds both
# passes'; each section names its own.
_SECURITY_RULES = frozenset({"CA2100", "CA3001", "CA3002", "CA3003", "CA3004", "CA3075", "CA5368", "CA5369", "CA5394"})


def _is_security_rule(rule: str) -> bool:
    return rule in _SECURITY_RULES or rule.startswith("MPS")
_CA_PROJECTS = f"""
    select p from ({_CONTENT}) d, jsonb_array_elements(coalesce(d.content->'projects', '[]')) p
"""
# Part N's signal: public code with no reference in the solution, inside the Unused code section.
_PUBLIC_SIGNAL = "UNREFERENCED_PUBLIC_CODE"
# A kept finding as the grouped lists and the report show it (Part O).
_CA_FINDING_ITEM = """jsonb_build_object('line', (f->>'line')::int, 'endLine', (f->>'endLine')::int, 'column', (f->>'column')::int,
                                     'member', f->>'member', 'ruleId', f->>'ruleId', 'signal', f->>'signal',
                                     'severity', f->>'severity', 'message', f->>'message',
                                     'library', coalesce((f->>'library')::boolean, false))"""
# Each file's size, as the step measured it (Part O); none in a result before 1.2.0.
_CA_FILE_SIZES = f"""
    select p->>'path' as project, s->>'path' as path, (s->>'codeLines')::int as code_lines,
           (s->>'unusedLines')::int as unused_lines
    from ({_CA_PROJECTS}) x, jsonb_array_elements(coalesce(p->'files', '[]')) s
"""
_CA_FINDINGS = f"""
    select p->>'path' as project, f
    from ({_CONTENT}) d, jsonb_array_elements(coalesce(d.content->'projects', '[]')) p,
         jsonb_array_elements(coalesce(p->'findings', '[]')) f
    where {_CA_UNUSED}
"""
_CA_DROPPED = f"""
    select p->>'path' as project, x
    from ({_CONTENT}) d, jsonb_array_elements(coalesce(d.content->'projects', '[]')) p,
         jsonb_array_elements(coalesce(p->'dropped', '[]')) x
    where {_CA_UNUSED_DROPPED}
"""
# Why a finding was dropped, as the filter's rules say it (FalseAlarmFilter), from the start of its detail. The
# wording was made plainer on 2026-11-22; results stored before that keep the first wording, so both are matched.
_DROP_KIND = """case when x->>'detail' like 'Generated %' or x->>'detail' like 'in a generated file%' then 'generated file'
                     when x->>'detail' like 'In a designer class%' or x->>'detail' like 'in a designer class%'
                          then 'designer class'
                     when x->>'detail' like 'Called by the designer''s serialization%'
                          or x->>'detail' like 'designer serialization method%' then 'designer serialization method'
                     when x->>'detail' like 'Read by a serializer%' or x->>'detail' like 'carries [%'
                          then 'serialization attribute'
                     when x->>'detail' like 'Its name appears as a string%' or x->>'detail' like 'named in a string%'
                          then 'named in a string'
                     when x->>'detail' like 'Used by name in %' or x->>'detail' like 'named in %'
                          then 'named in markup or configuration'
                     when x->>'reason' = 'already_reported' then 'already reported by the platform'
                     else 'other' end"""
# Projects needing attention first: not checked, then checked with errors, then checked.
_CA_STATUS_RANK = "case p->>'status' when 'not_checked' then 0 when 'checked_with_errors' then 1 else 2 end"


class CountOut(BaseModel):
    key: str
    count: int


class UnusedCodeOverviewOut(BaseModel):
    by_rule: list[CountOut] = Field(description="Kept findings per rule (IDE0051, CS0169, ...), most first.")
    by_signal: list[CountOut] = Field(description="Kept findings per signal: UNUSED_PRIVATE_MEMBER and "
                                                  "SERIALIZATION_METHOD_WITHOUT_PROPERTY.")
    dropped_by_kind: list[CountOut] = Field(description="Dropped findings per reason kind (generated file, named in "
                                                        "markup or configuration, ...), most first.")
    projects_by_status: dict[str, int] = Field(description="Projects by status: checked, checked_with_errors, "
                                                           "not_checked.")
    public: int = Field(0, description="Kept findings of public code with no reference in the solution (Part N).")
    library: int = Field(0, description="Of those, findings in a library, whose public code may be called from outside "
                                        "the repository.")
    rules: list[str] = Field(description="The unused-code rules the run checked; empty when it was turned off.")
    analyzers: list[dict] = Field(description="The .NET SDK analyzer assemblies it ran, with their versions.")
    warnings: list[dict] = Field(description="Run-wide warnings: analyzers not loaded, packages not found, files "
                                             "not copied.")


@router.get(
    "/results/{artifact_id}/unused-code",
    response_model=UnusedCodeOverviewOut,
    summary="Get a stored code analysis's totals per rule, per drop reason and per project status",
    operation_id="get_unused_code_overview",
    responses={404: _NOT_STORED},
)
def get_unused_code_overview(artifact_id: uuid.UUID, db: Session = Depends(get_db)):
    """The Unused code tab's header: bounded counts, whatever the repository's size, and the run's rules, analyzers
    and warnings (lists, so not in the artifact's head). Its summary and passes are in the head
    (GET /repositories/{id}/results)."""
    _stored(db, artifact_id, "unused-code-and-vulnerability-analysis")
    params = {"a": artifact_id}
    run = db.execute(text(f"""
        select coalesce(d.content->'rules', '[]') as rules, coalesce(d.content->'analyzers', '[]') as analyzers,
               coalesce(d.content->'warnings', '[]') as warnings
        from ({_CONTENT}) d
    """), params).one()
    by_rule = db.execute(text(f"""
        select coalesce(f->>'ruleId', '') as key, count(*) as n from ({_CA_FINDINGS}) x group by 1 order by 2 desc, 1
    """), params).all()
    by_signal = db.execute(text(f"""
        select coalesce(f->>'signal', '') as key, count(*) as n from ({_CA_FINDINGS}) x group by 1 order by 2 desc, 1
    """), params).all()
    dropped = db.execute(text(f"""
        select {_DROP_KIND} as key, count(*) as n from ({_CA_DROPPED}) y group by 1 order by 2 desc, 1
    """), params).all()
    statuses = db.execute(text(f"""
        select coalesce(p->>'status', 'unknown') as key, count(*) as n from ({_CA_PROJECTS}) x group by 1 order by 1
    """), params).all()
    public = db.execute(text(f"""
        select count(*) filter (where f->>'signal' = '{_PUBLIC_SIGNAL}') as public,
               count(*) filter (where (f->>'library')::boolean) as library
        from ({_CA_FINDINGS}) x
    """), params).one()
    return UnusedCodeOverviewOut(
        public=public.public, library=public.library,
        by_rule=[CountOut(key=r.key, count=r.n) for r in by_rule],
        by_signal=[CountOut(key=r.key, count=r.n) for r in by_signal],
        dropped_by_kind=[CountOut(key=r.key, count=r.n) for r in dropped],
        projects_by_status={r.key: r.n for r in statuses},
        rules=[r for r in run.rules if not _is_security_rule(r)], analyzers=list(run.analyzers), warnings=list(run.warnings))


@router.get(
    "/results/{artifact_id}/unused-code/projects",
    response_model=PageOut,
    summary="Get a page of the projects of a stored code analysis, with their status",
    operation_id="list_unused_code_projects",
    responses={404: _NOT_STORED},
)
def list_unused_code_projects(artifact_id: uuid.UUID, paging: PageParams = Depends(), db: Session = Depends(get_db),
                              status: Literal["all", "checked", "checked_with_errors", "not_checked"] = Query("all")):
    """Items: path, language, status, notCheckedReason, compileErrorCount, compileErrors (the most frequent, with an
    example), findings (unused code), publicFindings, securityFindings and dropped (counts), the size of the code
    (codeFileCount, codeLineCount, unusedLineCount: null in a result before 1.2.0, Part O), the passes' own reasons for
    not finishing, timedOutFiles. Not checked first, then checked with errors, then by
    path. The filter matches the path and the reason."""
    _stored(db, artifact_id, "unused-code-and-vulnerability-analysis")
    source = f"""
        select jsonb_build_object('path', p->>'path', 'language', p->>'language', 'status', p->>'status',
                                  'notCheckedReason', p->>'notCheckedReason',
                                  'compileErrorCount', coalesce((p->>'compileErrorCount')::int, 0),
                                  'compileErrors', coalesce(p->'compileErrors', '[]'),
                                  'findings', (select count(*) from jsonb_array_elements(coalesce(p->'findings', '[]')) f
                                               where {_CA_UNUSED}),
                                  'publicFindings', (select count(*) from jsonb_array_elements(coalesce(p->'findings', '[]')) f
                                                     where f->>'signal' = '{_PUBLIC_SIGNAL}'),
                                  'securityFindings', (select count(*) from jsonb_array_elements(coalesce(p->'findings', '[]')) f
                                                       where f->>'pass' = 'security'),
                                  'codeFileCount', (p->>'codeFileCount')::int,
                                  'codeLineCount', (p->>'codeLineCount')::int,
                                  'unusedLineCount', (p->>'unusedLineCount')::int,
                                  'securityNotCheckedReason', p->>'securityNotCheckedReason',
                                  'publicNotCheckedReason', p->>'publicNotCheckedReason',
                                  'dropped', (select count(*) from jsonb_array_elements(coalesce(p->'dropped', '[]')) x
                                              where {_CA_UNUSED_DROPPED}),
                                  'timedOutFiles', coalesce(p->'timedOutFiles', '[]')) as item,
               lower(concat_ws(' ', p->>'path', p->>'notCheckedReason')) as search,
               {_CA_STATUS_RANK} as rank, lower(p->>'path') as k, p->>'status' as status
        from ({_CA_PROJECTS}) x
    """
    return page(db, source, {"a": artifact_id, "status": status}, paging, order="rank, k",
                where="true" if status == "all" else "status = :status")


@router.get(
    "/results/{artifact_id}/unused-code/findings",
    response_model=PageOut,
    summary="Get a page of the findings a stored code analysis kept",
    operation_id="list_unused_code_findings",
    responses={404: _NOT_STORED},
)
def list_unused_code_findings(artifact_id: uuid.UUID, paging: PageParams = Depends(), db: Session = Depends(get_db),
                              rule: str | None = Query(None, description="One rule (IDE0051, CS0169, ...); none: all.")):
    """Items: project, path, line, column, member, ruleId, signal and message; by file, then line. The filter
    matches the file, the member, the rule and the project."""
    _stored(db, artifact_id, "unused-code-and-vulnerability-analysis")
    source = f"""
        select jsonb_build_object('project', project, 'path', f->>'path', 'line', (f->>'line')::int,
                                  'column', (f->>'column')::int, 'member', f->>'member', 'ruleId', f->>'ruleId',
                                  'signal', f->>'signal', 'message', f->>'message') as item,
               lower(concat_ws(' ', f->>'path', f->>'member', f->>'ruleId', project)) as search,
               lower(f->>'path') as k_path, (f->>'line')::int as k_line, f->>'ruleId' as rule
        from ({_CA_FINDINGS}) x
    """
    return page(db, source, {"a": artifact_id, "rule": rule}, paging, order="k_path, k_line",
                where="true" if not rule else "rule = :rule")


@router.get(
    "/results/{artifact_id}/unused-code/dropped",
    response_model=PageOut,
    summary="Get a page of the findings a stored code analysis dropped, with the reason",
    operation_id="list_unused_code_dropped",
    responses={404: _NOT_STORED},
)
def list_unused_code_dropped(artifact_id: uuid.UUID, paging: PageParams = Depends(), db: Session = Depends(get_db)):
    """Items: project, path, line, member, ruleId, reason (false_alarm or already_reported), kind and detail; by
    file, then line. The filter matches the file, the member and the detail."""
    _stored(db, artifact_id, "unused-code-and-vulnerability-analysis")
    source = f"""
        select jsonb_build_object('project', project, 'path', x->>'path', 'line', (x->>'line')::int,
                                  'member', x->>'member', 'ruleId', x->>'ruleId', 'reason', x->>'reason',
                                  'kind', {_DROP_KIND}, 'detail', x->>'detail') as item,
               lower(concat_ws(' ', x->>'path', x->>'member', x->>'detail')) as search,
               lower(x->>'path') as k_path, (x->>'line')::int as k_line
        from ({_CA_DROPPED}) y
    """
    return page(db, source, {"a": artifact_id}, paging, order="k_path, k_line")


@router.get(
    "/results/{artifact_id}/unused-code/files",
    response_model=PageOut,
    summary="Get a page of the files with unused code in a stored code analysis, each with its findings and size",
    operation_id="list_unused_code_files",
    responses={404: _NOT_STORED},
)
def list_unused_code_files(artifact_id: uuid.UUID, paging: PageParams = Depends(), db: Session = Depends(get_db),
                           hide_library: bool = Query(False, description="Leave out findings in a library (Part N): its "
                                                                          "public code may be called from outside.")):
    """38-UNUSED-CODE-AND-VULNERABILITY-ANALYSIS.md Part O: the Unused code section's findings grouped by file. Items: project, path,
    codeLines and unusedLines (the file's lines of code and, of them, unused; null in a result before 1.2.0), and its
    findings by line, each with line, endLine, member, ruleId, signal, message and library. Most unused lines first,
    then by path. The filter matches the file, its members, their rules and the project."""
    _stored(db, artifact_id, "unused-code-and-vulnerability-analysis")
    source = f"""
        select jsonb_build_object('project', g.project, 'path', g.path, 'codeLines', z.code_lines,
                                  'unusedLines', z.unused_lines, 'findings', g.findings) as item,
               lower(concat_ws(' ', g.path, g.names, g.project)) as search,
               coalesce(z.unused_lines, -1) as k_unused, lower(g.path) as k_path, g.project as k_project
        from (select project, f->>'path' as path,
                     jsonb_agg({_CA_FINDING_ITEM} order by (f->>'line')::int, f->>'ruleId', f->>'member') as findings,
                     string_agg(concat_ws(' ', f->>'member', f->>'ruleId'), ' ') as names
              from ({_CA_FINDINGS}) x
              where not cast(:hide_library as boolean) or not coalesce((f->>'library')::boolean, false)
              group by 1, 2) g
        left join ({_CA_FILE_SIZES}) z on z.project = g.project and z.path = g.path
    """
    return page(db, source, {"a": artifact_id, "hide_library": hide_library}, paging,
                order="k_unused desc, k_path, k_project")


# ---------------------------------------------------------------- vulnerabilities: the Vulnerabilities section

# 38-UNUSED-CODE-AND-VULNERABILITY-ANALYSIS.md Parts E and J: the security pass's findings, what it dropped as already reported by the platform,
# and the projects it did not finish, from the same stored result. A result without a security pass has none.
_CA_SECURITY_FINDINGS = f"""
    select p->>'path' as project, f
    from ({_CONTENT}) d, jsonb_array_elements(coalesce(d.content->'projects', '[]')) p,
         jsonb_array_elements(coalesce(p->'findings', '[]')) f
    where f->>'pass' = 'security'
"""
_CA_SECURITY_DROPPED = f"""
    select p->>'path' as project, x
    from ({_CONTENT}) d, jsonb_array_elements(coalesce(d.content->'projects', '[]')) p,
         jsonb_array_elements(coalesce(p->'dropped', '[]')) x
    where {_CA_DROPPED_PASS} = 'security'
"""


class SecurityOverviewOut(BaseModel):
    by_signal: list[CountOut] = Field(description="Kept findings per signal (SQL_INJECTION, DEBUG_ENABLED, ...), most first.")
    by_rule: list[CountOut] = Field(description="Kept findings per rule (CA2100, MPS006, ...), most first.")
    files: int = Field(description="Files with at least one finding: the security item's occurrences.")
    already_reported: int = Field(description="Findings dropped because another platform item reports the same place.")
    false_alarms: int = Field(description="Findings dropped as not the issue they name (input written to a control that "
                                          "HTML-encodes it).")
    not_finished: int = Field(description="Projects analysed whose security pass did not finish (each listed with its reason).")
    rules: list[str] = Field(description="The security rules the run checked; empty when the pass did not run.")


@router.get(
    "/results/{artifact_id}/security",
    response_model=SecurityOverviewOut,
    summary="Get a stored code analysis's security totals per signal and rule",
    operation_id="get_security_overview",
    responses={404: _NOT_STORED},
)
def get_security_overview(artifact_id: uuid.UUID, db: Session = Depends(get_db)):
    """The Security section's header: bounded counts, whatever the repository's size. Whether the pass ran is in the
    artifact's head (passes.security)."""
    _stored(db, artifact_id, "unused-code-and-vulnerability-analysis")
    params = {"a": artifact_id}
    rules = db.execute(text(f"select coalesce(d.content->'rules', '[]') as rules from ({_CONTENT}) d"), params).one().rules
    by_signal = db.execute(text(f"""
        select coalesce(f->>'signal', '') as key, count(*) as n from ({_CA_SECURITY_FINDINGS}) x group by 1 order by 2 desc, 1
    """), params).all()
    by_rule = db.execute(text(f"""
        select coalesce(f->>'ruleId', '') as key, count(*) as n from ({_CA_SECURITY_FINDINGS}) x group by 1 order by 2 desc, 1
    """), params).all()
    files = db.execute(text(f"select count(distinct f->>'path') from ({_CA_SECURITY_FINDINGS}) x"), params).scalar_one()
    drops = dict(db.execute(text(f"select x->>'reason', count(*) from ({_CA_SECURITY_DROPPED}) y group by 1"), params).all())
    not_finished = db.execute(text(f"""
        select count(*) from ({_CA_PROJECTS}) x where p->>'securityNotCheckedReason' is not null
    """), params).scalar_one()
    return SecurityOverviewOut(
        by_signal=[CountOut(key=r.key, count=r.n) for r in by_signal],
        by_rule=[CountOut(key=r.key, count=r.n) for r in by_rule],
        files=files, already_reported=drops.get("already_reported", 0), false_alarms=drops.get("false_alarm", 0), not_finished=not_finished,
        rules=[r for r in rules if _is_security_rule(r)])


@router.get(
    "/results/{artifact_id}/security/findings",
    response_model=PageOut,
    summary="Get a page of the security findings a stored code analysis kept",
    operation_id="list_security_findings",
    responses={404: _NOT_STORED},
)
def list_security_findings(artifact_id: uuid.UUID, paging: PageParams = Depends(), db: Session = Depends(get_db),
                           signal: str | None = Query(None, description="One signal (SQL_INJECTION, ...); none: all.")):
    """Items: project, path, line, column, member, ruleId, signal and message; by file, then line. The filter matches
    the file, the member, the rule, the message and the project."""
    _stored(db, artifact_id, "unused-code-and-vulnerability-analysis")
    source = f"""
        select jsonb_build_object('project', project, 'path', f->>'path', 'line', (f->>'line')::int,
                                  'column', (f->>'column')::int, 'member', f->>'member', 'ruleId', f->>'ruleId',
                                  'signal', f->>'signal', 'message', f->>'message') as item,
               lower(concat_ws(' ', f->>'path', f->>'member', f->>'ruleId', f->>'message', project)) as search,
               lower(f->>'path') as k_path, (f->>'line')::int as k_line, f->>'signal' as signal
        from ({_CA_SECURITY_FINDINGS}) x
    """
    return page(db, source, {"a": artifact_id, "signal": signal}, paging, order="k_path, k_line",
                where="true" if not signal else "signal = :signal")


@router.get(
    "/results/{artifact_id}/security/dropped",
    response_model=PageOut,
    summary="Get a page of the security findings a stored code analysis dropped, with the reason",
    operation_id="list_security_dropped",
    responses={404: _NOT_STORED},
)
def list_security_dropped(artifact_id: uuid.UUID, paging: PageParams = Depends(), db: Session = Depends(get_db)):
    """Items: project, path, line, member, ruleId, reason (already_reported or false_alarm) and detail (the platform item
    that already reports it, or why it is not the issue); by file, then line. The filter matches the file and the
    detail."""
    _stored(db, artifact_id, "unused-code-and-vulnerability-analysis")
    source = f"""
        select jsonb_build_object('project', project, 'path', x->>'path', 'line', (x->>'line')::int,
                                  'member', x->>'member', 'ruleId', x->>'ruleId', 'reason', x->>'reason',
                                  'detail', x->>'detail') as item,
               lower(concat_ws(' ', x->>'path', x->>'detail')) as search,
               lower(x->>'path') as k_path, (x->>'line')::int as k_line
        from ({_CA_SECURITY_DROPPED}) y
    """
    return page(db, source, {"a": artifact_id}, paging, order="k_path, k_line")


@router.get(
    "/results/{artifact_id}/security/not-finished",
    response_model=PageOut,
    summary="Get a page of the projects whose security pass did not finish",
    operation_id="list_security_not_finished",
    responses={404: _NOT_STORED},
)
def list_security_not_finished(artifact_id: uuid.UUID, paging: PageParams = Depends(), db: Session = Depends(get_db)):
    """Items: path and reason, by path: projects analysed for unused code whose security pass ran out of time or had
    no analyzer. Projects not analysed at all are listed with the Unused code section's projects."""
    _stored(db, artifact_id, "unused-code-and-vulnerability-analysis")
    source = f"""
        select jsonb_build_object('path', p->>'path', 'reason', p->>'securityNotCheckedReason') as item,
               lower(concat_ws(' ', p->>'path', p->>'securityNotCheckedReason')) as search, lower(p->>'path') as k
        from ({_CA_PROJECTS}) x
        where p->>'securityNotCheckedReason' is not null
    """
    return page(db, source, {"a": artifact_id}, paging, order="k")


@router.get(
    "/results/{artifact_id}/security/files",
    response_model=PageOut,
    summary="Get a page of the files with a security finding in a stored code analysis, each with its findings",
    operation_id="list_security_files",
    responses={404: _NOT_STORED},
)
def list_security_files(artifact_id: uuid.UUID, paging: PageParams = Depends(), db: Session = Depends(get_db),
                        signal: str | None = Query(None, description="One signal (SQL_INJECTION, ...); none: all.")):
    """38-UNUSED-CODE-AND-VULNERABILITY-ANALYSIS.md Part O: the Vulnerabilities section's findings grouped by file. Items: project, path and
    its findings by line, each with line, member, ruleId, signal, severity and message. Most findings first, then by
    path. The filter matches the file, its members, rules and messages, and the project."""
    _stored(db, artifact_id, "unused-code-and-vulnerability-analysis")
    source = f"""
        select jsonb_build_object('project', project, 'path', path, 'findings', findings) as item,
               lower(concat_ws(' ', path, names, project)) as search,
               jsonb_array_length(findings) as k_count, lower(path) as k_path, project as k_project
        from (select project, f->>'path' as path,
                     jsonb_agg({_CA_FINDING_ITEM} order by (f->>'line')::int, f->>'ruleId', f->>'member') as findings,
                     string_agg(concat_ws(' ', f->>'member', f->>'ruleId', f->>'message'), ' ') as names
              from ({_CA_SECURITY_FINDINGS}) x
              where cast(:signal as text) is null or f->>'signal' = cast(:signal as text)
              group by 1, 2) g
    """
    return page(db, source, {"a": artifact_id, "signal": signal}, paging, order="k_count desc, k_path, k_project")


# ---------------------------------------------------------------- the detailed report

_REPORT_COLUMNS = ("project", "file", "line", "end_line", "section", "kind", "rule", "signal", "member", "library",
                   "severity", "message", "file_lines_of_code", "file_unused_lines")


def _safe_name(slug: str | None) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "-", slug or "").strip("-") or "repository"


@router.get(
    "/results/{artifact_id}/unused-code-and-vulnerability-analysis.csv",
    response_class=Response,
    summary="Download every finding a stored code analysis kept, as CSV",
    operation_id="download_code_analysis_report",
    responses={200: {"content": {"text/csv": {}}, "description": "One row per finding."}, 404: _NOT_STORED},
)
def download_code_analysis_report(artifact_id: uuid.UUID, db: Session = Depends(get_db)):
    """38-UNUSED-CODE-AND-VULNERABILITY-ANALYSIS.md Part O: the detailed report for developers. One row per kept finding of both sections:
    project, file, line, end line, section (unused code or vulnerabilities), kind (unused private, public no
    reference, vulnerability), rule, signal, member, library, severity, message, and the file's lines of code and
    unused lines (empty before 1.2.0). By project, file, line and rule, so two downloads of one result are the same.
    Read from the database; UTF-8 with a byte order mark, so Excel opens it as such."""
    _stored(db, artifact_id, "unused-code-and-vulnerability-analysis")
    params = {"a": artifact_id}
    slug = db.execute(text(f"select d.content->>'repositorySlug' from ({_CONTENT}) d"), params).scalar_one_or_none()
    rows = db.execute(text(f"""
        select x.project, f->>'path' as file, (f->>'line')::int as line, (f->>'endLine')::int as end_line,
               case when f->>'pass' = 'security' then 'vulnerabilities' else 'unused code' end as section,
               case when f->>'pass' = 'security' then 'vulnerability'
                    when f->>'signal' = '{_PUBLIC_SIGNAL}' then 'public, no reference'
                    else 'unused private' end as kind,
               f->>'ruleId' as rule, f->>'signal' as signal, f->>'member' as member,
               case when (f->>'library')::boolean then 'yes' else '' end as library,
               f->>'severity' as severity, f->>'message' as message,
               z.code_lines as file_lines_of_code, z.unused_lines as file_unused_lines
        from (select p->>'path' as project, f
              from ({_CONTENT}) d, jsonb_array_elements(coalesce(d.content->'projects', '[]')) p,
                   jsonb_array_elements(coalesce(p->'findings', '[]')) f) x
        left join ({_CA_FILE_SIZES}) z on z.project = x.project and z.path = f->>'path'
        order by x.project, f->>'path', (f->>'line')::int, f->>'ruleId', f->>'member'
    """), params).all()
    out = io.StringIO()
    out.write("\ufeff")
    writer = csv.writer(out, lineterminator="\r\n")
    writer.writerow(_REPORT_COLUMNS)
    for row in rows:
        writer.writerow(["" if v is None else v for v in row])
    return Response(content=out.getvalue().encode("utf-8"), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="unused-code-and-vulnerability-analysis-{_safe_name(slug)}.csv"'})
