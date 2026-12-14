"""Lifecycle step 7 — item-detection. 17-LIFECYCLE-STEPS.md step 7;
28-ITEM-AND-CONVERSION-MODEL.md Parts C to G.

Matches every READY catalog item against every project of one repository,
using the signals recorded in fingerprint_signals — step 3's, and the
PACKAGE_* signals step 6 (dependency-assessment) adds under its own
extractor name, read the same way — and writes the result to
`item_occurrences`: the work list's raw rows. Produces occurrences, not a
classification. There is no election and no score: an item applies to a
project or it does not, and many items can apply to one project.

Per item per project, exactly one detection_state:

- `found`: the detection holds. Application scope writes one row with no
  file; occurrence scope writes one row per distinct location projected
  from the occurrence_source signal's evidence, or one unlocated row if the
  item holds but nothing locates it.
- `checked_absent`: evaluated, and the detection does not hold. Genuinely
  clean.
- `not_checked`: the scan could not have seen what the item needs — the
  repository's fingerprint was produced under a signal registry older than a
  referenced signal's `signal_introduced_in_version`, step 3 failed on the
  project or never reached it, or a project metadata field the item's
  conditions read (frameworkFamily, outputType, projectSdk, ...) is unknown
  for the project. Never reported as checked_absent: that would silently call
  unknown code clean.

A signal another step produces is only as complete as that step's view of the
project. unused-code-and-vulnerability-analysis (38-UNUSED-CODE-AND-VULNERABILITY-ANALYSIS.md) records which projects it
checked; where it did not check one (restore failed, the project did not
load, it is turned off, it has not run), an item on its signals is
`not_checked` with that reason rather than `checked_absent`. Its security
pass is judged on its own: an item on the security signals is `not_checked`
for a project the pass did not finish, or when the pass is turned off.

A project step 3 deliberately skipped as out of scope (a .dcproj, a .sfproj,
a Node.js project) is not a rescan case: no rescan will ever fingerprint it.
Items that need its signals do not apply and write no row; items detected
purely by step 2 metadata are still evaluated. The artifact records the
project as skipped.

An item whose `excluded_roles` contains the project's computed role (Part D,
app/items/roles.py) does not apply and writes no row. Items that are not
ready are inert (Part C) and write nothing.

Repository-level signals (step 3's `repositorySignals`, project_id null) are
part of every project's signal set when evaluating, per Part E, so a root
k8s/ folder counts for every project in the repository. They never locate
an occurrence.

Replaced wholesale per repository on each run, like steps 2 and 3. Reads
and writes the database directly (its inputs are step 2 and 3 rows); the
wired application-fingerprint artifact is recorded, not re-parsed.
"""

import datetime
import json
import sys
from pathlib import Path
from types import SimpleNamespace

from sqlalchemy import text
from sqlalchemy.orm import Session, sessionmaker

from app import models
from app.db import make_engine
from app.items import evaluation, roles
from app.items.detection import referenced_signal_names
from app.items.registry import version_key
from app.techstacks import applicability
from app.techstacks.filters import dotnet_only
from app.results import store as results_store
from app.workflow import progress
from app.workflow.adapters.base import compute_checksum
from app.workflow.contract import StepContext, StepOutput, StepResult

STEP_NAME = "item-detection"
# The signal registry's producer name for unused-code-and-vulnerability-analysis's signals (registry 1.15.0). The extractor keeps the
# name it writes on every stored signal row.
CODE_ANALYSIS_PRODUCER = "UnusedCodeAndVulnerabilityAnalysis"
# code-analysis's security pass emits these (registry 1.16.0, 38-UNUSED-CODE-AND-VULNERABILITY-ANALYSIS.md Part F); its unused-code pass the rest.
CODE_ANALYSIS_SECURITY_SIGNALS = frozenset({
    "SQL_INJECTION", "CROSS_SITE_SCRIPTING", "PATH_TRAVERSAL", "UNSAFE_XML", "ERROR_DETAILS_EXPOSED", "WEAK_RANDOM",
    "WEBFORMS_CSRF", "REQUEST_VALIDATION_DISABLED", "VIEWSTATE_UNPROTECTED", "DEBUG_ENABLED", "HARDCODED_CREDENTIAL_IN_CODE",
})
SECURITY_PASS_OFF = ("unused-code-and-vulnerability-analysis's security pass is turned off "
                     "(UNUSED_CODE_AND_VULNERABILITY_ANALYSIS_SECURITY=false)")
ARTIFACT_TYPE = "item-occurrences"
ARTIFACT_VERSION = "1.1.0"


def _open_session(database_url: str):
    engine = make_engine(database_url)
    return sessionmaker(bind=engine)(), engine


# ---------- loading ----------


def _signal_row(signal: models.FingerprintSignal) -> dict:
    return {
        "signal_category": signal.signal_category,
        "signal_type": signal.signal_type,
        "value": signal.value,
        "source_type": signal.source_type,
        "source_path": signal.source_path,
        "occurrence_count": signal.occurrence_count,
        "extraction_confidence": float(signal.extraction_confidence),
        "evidence": signal.evidence,
        "repository_level": signal.project_id is None,
    }


# A classic ASP.NET project (System.Web: .svc, .asmx, MVC, Web API 2, Web Forms) has no supported SDK-style form on
# .NET Framework: it becomes SDK-style only in its move to ASP.NET Core (legacy-project-format, 2026-11-25).
CLASSIC_WEB_FILES = ("SVC_FILE", "ASMX_FILE", "ASPX_FILE", "GLOBAL_ASAX_FILE")
CLASSIC_WEB_CONFIG = ("SYSTEM_WEB_CONFIG", "SYSTEM_SERVICE_MODEL_CONFIG", "SERVICE_HOSTING_ENVIRONMENT_CONFIG")


def legacy_web_project_types(db: Session, repository_id) -> dict:
    """{project id: the legacy web project type its ProjectTypeGuids name ("ASP.NET web application", "ASP.NET MVC 4",
    "WCF service application", ...)}, from dependency-hierarchy's kind basis. Empty without a hierarchy."""
    out = {}
    for project_id, basis in db.execute(text("""
            SELECT project_id, detail->'project'->>'kindBasis' FROM hierarchy_nodes
            WHERE repository_id = :r AND node_type = 'project' AND project_id IS NOT NULL
              AND detail->'project'->>'kindBasis' LIKE 'the legacy % project type'"""), {"r": repository_id}):
        kind = basis[len("the legacy "):-len(" project type")]
        if kind.startswith("ASP.NET") or kind in ("WCF service application", "web site"):
            out[project_id] = kind
    return out


def classic_web_project(own_signals: dict, legacy_web_type: str | None) -> str:
    """Why the project is a classic ASP.NET web project, or "" when it is not: its project type GUID, a web.config
    with system.web or system.serviceModel hosting, or a .svc, .asmx, .aspx or Global.asax file of its own."""
    if legacy_web_type:
        return f"the {legacy_web_type} project type"
    for name in CLASSIC_WEB_CONFIG:
        if any((r["source_path"] or "").replace("\\", "/").rsplit("/", 1)[-1].lower() == "web.config"
               for r in own_signals.get(name, [])):
            return f"web.config ({name})"
    for name in CLASSIC_WEB_FILES:
        if own_signals.get(name):
            return name
    return ""


def classic_web_projects(db: Session, repository_id) -> dict[str, str]:
    """{project's relative path: why it is a classic ASP.NET web project}, by the rule legacy-project-format skips such
    a project with (classic_web_project), for every project that is one. Read by the conversion's inputs, which name
    each such project as never converted to SDK style (render.frameworks_section)."""
    legacy_web = legacy_web_project_types(db, repository_id)
    own: dict = {}
    for signal in db.query(models.FingerprintSignal).filter(
            models.FingerprintSignal.repository_id == repository_id, models.FingerprintSignal.project_id.isnot(None),
            models.FingerprintSignal.signal_name.in_(CLASSIC_WEB_FILES + CLASSIC_WEB_CONFIG)):
        own.setdefault(signal.project_id, {}).setdefault(signal.signal_name, []).append(_signal_row(signal))
    out = {}
    for project in dotnet_only(db.query(models.Project)).filter(models.Project.repository_id == repository_id):
        why = classic_web_project(own.get(project.id, {}), legacy_web.get(project.id))
        if why:
            out[project.relative_path] = _in_words(why)
    return out


# classic_web_project's reasons, as a conversion's inputs say them: no signal name reaches a generated file.
CLASSIC_WEB_WORDS = {
    "SVC_FILE": "a .svc file of its own", "ASMX_FILE": "an .asmx file of its own", "ASPX_FILE": "an .aspx page of its own",
    "GLOBAL_ASAX_FILE": "a Global.asax of its own", "SYSTEM_WEB_CONFIG": "system.web in its web.config",
    "SYSTEM_SERVICE_MODEL_CONFIG": "system.serviceModel in its web.config",
    "SERVICE_HOSTING_ENVIRONMENT_CONFIG": "WCF service hosting in its web.config",
}


def _in_words(why: str) -> str:
    """A classic web project's reason (classic_web_project) without the signal name it may carry."""
    for name, words in CLASSIC_WEB_WORDS.items():
        if why == name or why == f"web.config ({name})":
            return words
    return why


def _metadata(project: models.Project, fingerprint: models.ProjectFingerprint | None,
              windows_only: dict | None = None, classic_web: str = "") -> dict:
    """Part E metadata-condition fields, as the old engine named them. `windowsOnlyAssemblies`: the assemblies the
    project references by path that only load on Windows (app.compatibility.assemblies), from dependency-hierarchy's
    assembly references, "; "-joined; "" when it references none; None (unknown, so not checked) when the repository
    has no dependency hierarchy."""
    return {
        "windowsOnlyAssemblies": None if windows_only is None else "; ".join(windows_only.get(project.id, [])),
        # "" or why the project is a classic ASP.NET web project (classic_web_project).
        "classicWebProject": classic_web,
        "outputType": project.output_type,
        "projectFormat": project.project_format,
        # solution-discovery's packagereference / packages_config / mixed / none (packages-config, 2026-11-24).
        "packageManagement": project.package_management_style,
        "frameworkFamily": project.framework_family,
        "frameworkVersion": project.framework_version,
        # Step 2's declared SDK; step 3's evaluated value when it ever exists.
        "projectSdk": project.project_sdk or (fingerprint.project_sdk if fingerprint else None),
        "structuralType": project.structural_type,
        "extension": project.extension,
        "fingerprintStatus": (fingerprint.fingerprint_status.upper() if fingerprint else "SKIPPED"),
    }


def _other_stack_projects(db: Session, repository_id) -> dict[str, list[models.Project]]:
    """{tech stack id: its projects in the repository}, for the stacks other than .NET that are switched on."""
    from app.techstacks import registry as stack_registry
    enabled = {s for s in stack_registry.registry().ids() if s != applicability.DOTNET}
    if not enabled:
        return {}
    found: dict[str, list[models.Project]] = {}
    for project in (db.query(models.Project).filter(models.Project.repository_id == repository_id,
                                                    models.Project.tech_stack_id.in_(enabled))
                    .order_by(models.Project.relative_path)):
        found.setdefault(project.tech_stack_id, []).append(project)
    return found


def _bound_items(db: Session, stack_id: str) -> list[tuple[models.CatalogItem, models.ItemTechStackBinding]]:
    """The live, active items with a live, active, ready binding on `stack_id`: what that stack evaluates."""
    rows = (db.query(models.CatalogItem, models.ItemTechStackBinding)
            .join(models.ItemTechStackBinding, models.ItemTechStackBinding.item_id == models.CatalogItem.id)
            .filter(models.ItemTechStackBinding.tech_stack_id == stack_id,
                    models.ItemTechStackBinding.state == "ready", models.ItemTechStackBinding.status == "active",
                    models.ItemTechStackBinding.deleted_at.is_(None),
                    models.CatalogItem.status == "active", models.CatalogItem.deleted_at.is_(None))
            .order_by(models.CatalogItem.id))
    return list(rows)


def _stack_signal_facts(db: Session, stack_id: str) -> tuple[dict[str, str], str | None, dict[str, str]]:
    """(introduced-in version by signal, the stack's registry version, extractor by signal) from the stack's own
    support rows. The version a scan of this stack covers is the newest one its extractors ship, so no supported signal
    is ever newer than the scan: introduced_in_version is informational for a stack, and the only signals `_detect`
    treats as unseen are the ones applicability.unchecked_signals marks NEVER_SEEN (the analyzer could not run). A
    stack that records the version each scan covered would make the comparison real."""
    rows = db.query(models.SignalTechStackSupport).filter_by(tech_stack_id=stack_id).all()
    introduced = {r.signal_name: r.introduced_in_version for r in rows}
    newest = max(introduced.values(), key=version_key) if introduced else None
    return introduced, newest, {r.signal_name: r.extractor_name for r in rows}


# ---------- detection ----------


def detect_repository(db: Session, repository: models.Repository, step_execution_id=None,
                      report: progress.Reporter | None = None) -> dict:
    """Evaluates every ready item against every project of `repository`,
    replaces its item_occurrences, and returns the artifact body. Flushes;
    the caller commits."""
    scan = db.get(models.FingerprintScan, repository.id)
    scan_version = scan.signal_registry_version if scan else None

    items = (
        db.query(models.CatalogItem)
        .filter(
            models.CatalogItem.state == "ready",
            models.CatalogItem.status == "active",
            models.CatalogItem.deleted_at.is_(None),
        )
        .order_by(models.CatalogItem.id)
        .all()
    )
    registry_entries = db.query(models.SignalRegistryEntry).all()
    introduced = {s.name: s.signal_introduced_in_version for s in registry_entries}
    producers = {s.name: s.expected_extractor for s in registry_entries}
    other_stack_items = applicability.items_not_for_dotnet(db)
    code_analysis = _code_analysis_coverage(db, repository.id)

    projects = (
        dotnet_only(db.query(models.Project))
        .filter(models.Project.repository_id == repository.id)
        .order_by(models.Project.relative_path)
        .all()
    )
    fingerprints = {
        f.project_id: f
        for f in db.query(models.ProjectFingerprint).filter(models.ProjectFingerprint.repository_id == repository.id)
    }
    packages: dict = {}
    for package in dotnet_only(db.query(models.ProjectPackage).join(models.Project)).filter(models.Project.repository_id == repository.id):
        packages.setdefault(package.project_id, []).append(package.package_name)

    project_signals: dict = {}
    repository_signals: dict[str, list[dict]] = {}
    for signal in db.query(models.FingerprintSignal).filter(models.FingerprintSignal.repository_id == repository.id):
        target = repository_signals if signal.project_id is None else project_signals.setdefault(signal.project_id, {})
        target.setdefault(signal.signal_name, []).append(_signal_row(signal))

    paths = hardcoded_paths_by_project(db, repository.id)

    db.query(models.ItemOccurrence).filter(models.ItemOccurrence.repository_id == repository.id).delete(
        synchronize_session=False
    )

    now = datetime.datetime.now(datetime.timezone.utc)
    results = []
    # possible_occurrence_rows (1.1.0): found rows resting only on ambiguous
    # evidence. Counted apart, and left out of work totals by default.
    counts = {"found": 0, "checked_absent": 0, "not_checked": 0, "excluded": 0, "skipped": 0, "occurrence_rows": 0,
              "possible_occurrence_rows": 0, "possible_only_found": 0}

    from app.compatibility import assemblies
    windows_only = assemblies.windows_only_by_project(db, repository.id)
    legacy_web = legacy_web_project_types(db, repository.id)

    report = report or progress.Reporter(None)
    report.phase("detect", len(projects))
    for project in projects:
        report.begin(project.relative_path, "project")
        fingerprint = fingerprints.get(project.id)
        fingerprinted = fingerprint is not None and fingerprint.fingerprint_status in ("complete", "partial")
        skipped_by_step3 = fingerprint is not None and fingerprint.fingerprint_status in ("skipped", "not_supported")
        own = project_signals.get(project.id, {})
        role, role_reason = roles.derive_role(
            {"structural_type": project.structural_type, "extension": project.extension,
             "output_type": project.output_type, "fingerprinted": fingerprinted},
            sorted(packages.get(project.id, [])),
            set(own),
            {name for name, rows in own.items() if any(r["signal_category"] == "ENTRY_POINT" for r in rows)},
        )

        # Own rows plus the repository's, per Part E.
        visible: dict[str, list[dict]] = {name: list(rows) for name, rows in own.items()}
        for name, rows in repository_signals.items():
            visible.setdefault(name, []).extend(rows)
        metadata = _metadata(project, fingerprint, windows_only, classic_web_project(own, legacy_web.get(project.id)))

        item_results = []
        for item in items:
            # An item written for another tech stack does not apply to a .NET project (techstacks.applicability);
            # the same path as an excluded role. With no bindings, which is every item today, this never fires.
            if role in item.excluded_roles or item.id in other_stack_items:
                counts["excluded"] += 1
                continue

            referenced = referenced_signal_names(item.detection)
            if referenced and skipped_by_step3:
                counts["skipped"] += 1
                continue
            state, reason, rows = _detect(item, referenced, fingerprinted, scan_version, introduced, visible, metadata,
                                          None if paths is None else paths.get(project.id, []))
            if state == "checked_absent":
                gap = _code_analysis_gap(referenced, producers, code_analysis, project.relative_path)
                if gap:
                    state, reason = "not_checked", gap
            counts[state] += 1
            if state == "found" and all(r.get("certainty") == "possible" for r in rows):
                # Found only on ambiguous evidence: still found, but not work
                # a total should count by default.
                counts["possible_only_found"] += 1

            for row in rows:
                db.add(models.ItemOccurrence(
                    repository_id=repository.id,
                    project_id=project.id,
                    item_id=item.id,
                    scope=item.scope,
                    file_path=row.get("file_path"),
                    value=row.get("value"),
                    evidence=row.get("evidence"),
                    signal_registry_version=scan_version or "none",
                    detection_state=state,
                    certainty=row.get("certainty", "confirmed"),
                    step_execution_id=step_execution_id,
                    detected_at=now,
                ))
                counts["occurrence_rows"] += 1
                if state == "found" and row.get("certainty") == "possible":
                    counts["possible_occurrence_rows"] += 1

            item_results.append({
                "itemId": item.id,
                "itemVersion": item.version,
                "scope": item.scope,
                "detectionState": state,
                "reason": reason,
                "occurrences": [
                    {"filePath": r.get("file_path"), "value": r.get("value"), "evidence": r.get("evidence") or [],
                     "certainty": r.get("certainty", "confirmed")}
                    for r in rows if state == "found"
                ],
            })

        results.append({
            "projectId": str(project.id),
            "projectPath": project.relative_path,
            "role": role,
            "roleReason": role_reason,
            "fingerprintStatus": fingerprint.fingerprint_status if fingerprint else None,
            "items": item_results,
        })

    # ---- Projects of another tech stack (docs/DATA-MODEL-MULTI-TECH-STACK.html, section 4). Kept apart from the .NET
    # loop above, which is untouched: an npm project is evaluated only against the items that have a ready binding for
    # its stack, with that binding's detection, and an item with no binding for the stack is simply not applicable. With
    # no other stack switched on there is no such project here and nothing in this block runs.
    for stack_id, stack_projects in _other_stack_projects(db, repository.id).items():
        # Each binding's view and the signals it reads, once per stack rather than once per project.
        bound = [(item, binding, SimpleNamespace(id=item.id, version=item.version, scope=item.scope,
                                                 detection=binding.detection), referenced_signal_names(binding.detection))
                 for item, binding in _bound_items(db, stack_id)]
        if not bound:
            continue
        stack_introduced, stack_scan_version, stack_checks = _stack_signal_facts(db, stack_id)
        for project in stack_projects:
            report.begin(project.relative_path, "project")
            fingerprint = fingerprints.get(project.id)
            fingerprinted = fingerprint is not None and fingerprint.fingerprint_status in ("complete", "partial")
            skipped_by_step3 = fingerprint is not None and fingerprint.fingerprint_status in ("skipped", "not_supported")
            own = project_signals.get(project.id, {})
            visible: dict[str, list[dict]] = {name: list(rows) for name, rows in own.items()}
            for name, rows in repository_signals.items():
                visible.setdefault(name, []).extend(rows)
            metadata = applicability.stack_project_metadata(project, fingerprint)
            # A signal whose extractor could not run on this project (the analyzer was missing) was not looked for:
            # `not_checked`, never `checked_absent`.
            introduced_here = {**stack_introduced, **applicability.unchecked_signals(fingerprint, stack_checks)}
            item_results = []
            for item, binding, view, referenced in bound:
                if applicability.STACK_ROLE in binding.excluded_roles:
                    counts["excluded"] += 1
                    continue
                if referenced and skipped_by_step3:
                    counts["skipped"] += 1
                    continue
                state, reason, rows = _detect(view, referenced, fingerprinted, stack_scan_version, introduced_here,
                                              visible, metadata)
                counts[state] += 1
                for row in rows:
                    db.add(models.ItemOccurrence(
                        repository_id=repository.id, project_id=project.id, item_id=item.id, scope=item.scope,
                        file_path=row.get("file_path"), value=row.get("value"), evidence=row.get("evidence"),
                        signal_registry_version=stack_scan_version or "none", detection_state=state,
                        certainty=row.get("certainty", "confirmed"), step_execution_id=step_execution_id, detected_at=now,
                    ))
                    counts["occurrence_rows"] += 1
                item_results.append({
                    "itemId": item.id, "itemVersion": item.version, "scope": item.scope, "detectionState": state,
                    "reason": reason, "techStack": stack_id,
                    "occurrences": [
                        {"filePath": r.get("file_path"), "value": r.get("value"), "evidence": r.get("evidence") or [],
                         "certainty": r.get("certainty", "confirmed")}
                        for r in rows if state == "found"
                    ],
                })
            results.append({
                "projectId": str(project.id), "projectPath": project.relative_path, "role": applicability.STACK_ROLE,
                "roleReason": f"a {stack_id} project", "fingerprintStatus": fingerprint.fingerprint_status if fingerprint else None,
                "items": item_results,
            })

    db.flush()
    return {
        "artifactType": ARTIFACT_TYPE,
        "artifactVersion": ARTIFACT_VERSION,
        "repositoryId": str(repository.id),
        "repositorySlug": repository.slug,
        "signalRegistryVersion": scan_version,
        "catalog": [{"itemId": i.id, "version": i.version, "scope": i.scope} for i in items],
        "summary": counts,
        "projects": results,
    }


def _code_analysis_coverage(db: Session, repository_id) -> dict | None:
    """Which projects unused-code-and-vulnerability-analysis checked, from its newest result in the database: {path: (status, reason,
    security_reason)}, or None when it has never run on the repository. security_reason says why its security pass
    did not check a project (turned off, or it did not finish there); None when it did. A 1.0.0 result had no
    security pass."""
    row = results_store.latest(db, repository_id, "unused-code-and-vulnerability-analysis")
    if row is None:
        return None
    content = results_store.content(db, row.artifact_id) or {}
    security_on = bool((content.get("passes") or {}).get("security"))
    return {
        p.get("path"): (p.get("status"), p.get("notCheckedReason"),
                        p.get("securityNotCheckedReason") if security_on else SECURITY_PASS_OFF)
        for p in content.get("projects") or []
    }


def _code_analysis_gap(referenced, producers: dict, coverage: dict | None, project_path: str) -> str | None:
    """Why an absence of unused-code-and-vulnerability-analysis's signals says nothing about this project, or None when it does."""
    if not any(producers.get(name) == CODE_ANALYSIS_PRODUCER for name in referenced):
        return None
    if coverage is None:
        return "unused-code-and-vulnerability-analysis has not run on this repository"
    status, reason, *rest = coverage.get(project_path, (None, None))
    if status is None:
        return "unused-code-and-vulnerability-analysis did not list this project"
    if status == "not_checked":
        return f"unused-code-and-vulnerability-analysis did not check this project: {reason}"
    security_reason = rest[0] if rest else None
    if security_reason and any(name in CODE_ANALYSIS_SECURITY_SIGNALS for name in referenced):
        if security_reason == SECURITY_PASS_OFF:
            return SECURITY_PASS_OFF
        return f"unused-code-and-vulnerability-analysis's security pass did not finish for this project: {security_reason}"
    return None


def hardcoded_paths_by_project(db: Session, repository_id) -> dict | None:
    """The repository's hardcoded paths (path-classification, docs/38-PATH-CLASSIFICATION.md) as occurrences, one per
    file and path, by project; None when the repository has not been scanned for them (an item whose occurrences
    come from them then falls back to its signals). A path in no project is not a project's occurrence."""
    if db.get(models.HardcodedPathScan, repository_id) is None:
        return None
    groups: dict = {}
    for r in (db.query(models.HardcodedPath).filter(models.HardcodedPath.repository_id == repository_id,
                                                    models.HardcodedPath.project_id.isnot(None))
              .order_by(models.HardcodedPath.file_path, models.HardcodedPath.line, models.HardcodedPath.original_value)):
        groups.setdefault(r.project_id, {}).setdefault((r.file_path, r.original_value), []).append(r)
    return {project_id: [{
        "file_path": file_path, "value": value, "certainty": "confirmed",
        "evidence": [{"signal_name": "HARDCODED_PATH", "value": value, "line_start": r.line, "line_end": r.line,
                      "path_type": r.path_type, "detected_by": r.detected_by} for r in rows],
    } for (file_path, value), rows in by_place.items()] for project_id, by_place in groups.items()}


def _detect(item, referenced, fingerprinted, scan_version, introduced, visible, metadata,
            paths: list[dict] | None = None) -> tuple[str, str | None, list[dict]]:
    """(detection_state, reason, rows to write). Every state writes at least
    one row, so each (item, project) pair has a recorded answer. `paths`: the
    project's hardcoded paths as occurrences, for an item whose occurrences
    come from them (occurrence_source.paths); None when not scanned."""
    project_row = [{"file_path": None, "value": None, "evidence": None}]

    if referenced and not fingerprinted:
        return "not_checked", "step 3 failed on this project or has not reached it", project_row

    # A condition on a metadata field the project has no value for cannot be
    # evaluated honestly — an exclusion (`notEquals`) would pass and a positive
    # condition would fail, either way claiming knowledge the scan lacks.
    unknown = sorted({c["field"] for c in item.detection["match"].get("metadata", []) if metadata.get(c["field"]) is None})
    if unknown:
        return "not_checked", "project metadata unknown: " + ", ".join(unknown), project_row

    unseen = sorted(
        name for name in referenced
        if name in introduced and (scan_version is None or version_key(introduced[name]) > version_key(scan_version))
    )
    unavailable = [n for n in unseen if introduced[n] == applicability.NEVER_SEEN]
    if unavailable:
        # Not a registry that is too old: the analyzer that looks for these signals could not run when the project was
        # fingerprinted (it needs Node and the TypeScript package, techstacks/npm/analyzer).
        return (
            "not_checked",
            "the code analyzer could not run when this project was scanned, so it did not look for: "
            + ", ".join(unavailable) + ". Install it (npm ci in techstacks/npm/analyzer) and rescan.",
            project_row,
        )
    if unseen:
        return (
            "not_checked",
            f"fingerprint registry {scan_version} predates: " + ", ".join(f"{n} ({introduced[n]})" for n in unseen),
            project_row,
        )

    if (item.detection.get("occurrence_source") or {}).get("paths") == "hardcoded-paths" and paths is not None:
        # The hardcoded path analysis decides: the item applies exactly where it found a path.
        return ("found", None, paths) if paths else ("checked_absent", None, project_row)

    holds, held = evaluation.evaluate_match(item.detection["match"], visible, metadata)
    if not holds:
        return "checked_absent", None, project_row

    if item.scope == "application":
        # An attribute (wcf-service's hosting) is the occurrence's value.
        attribute = item.detection.get("attribute")
        value = None
        if attribute:
            values = sorted({row["value"] for row in visible.get(attribute["signal"], []) if row["value"]})
            value = f"{attribute['label']}: " + "; ".join(values) if values else None
        return "found", None, [{"file_path": None, "value": value, "evidence": evaluation.application_evidence(held)}]

    located = evaluation.project_occurrences(item.detection, visible)
    if not located:
        # Holds, but nothing it holds on has a location (e.g. a package).
        return "found", "no located occurrence", [{"file_path": None, "value": None, "evidence": evaluation.application_evidence(held)}]
    return "found", None, located


# ---------- step entry point ----------


def run(context: StepContext) -> StepResult:
    repository_id = context.parameters.get("repository_id")
    if not repository_id:
        return StepResult(exit_status="FAILED", exit_message="parameters.repository_id is required for item-detection")
    if not context.database_url:
        return StepResult(exit_status="FAILED", exit_message="database_url is required")

    db, engine = _open_session(context.database_url)
    report = None
    try:
        repository = db.get(models.Repository, repository_id)
        if repository is None:
            return StepResult(exit_status="FAILED", exit_message=f"repository '{repository_id}' does not exist")

        # release 5: progress per project, and a timing profile.
        report = progress.for_step(context)
        artifact = detect_repository(db, repository, step_execution_id=context.step_execution_id, report=report)
        report.phase("write")
        db.commit()

        output_dir = Path(context.output_dir)
        output_dir.mkdir(parents=True, exist_ok=True)
        output_path = output_dir / "item-occurrences.json"
        # Deterministic: sorted keys, sorted collections, no timestamps.
        output_path.write_text(json.dumps(artifact, sort_keys=True, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

        summary = artifact["summary"]
        return StepResult(
            exit_status="COMPLETED",
            exit_message=(
                f"Evaluated {len(artifact['catalog'])} ready item(s) over {len(artifact['projects'])} project(s): "
                f"{summary['found']} found, {summary['checked_absent']} checked absent, "
                f"{summary['not_checked']} not checked, {summary['occurrence_rows']} occurrence row(s), "
                f"{summary['possible_occurrence_rows']} of them possible (ambiguous evidence only)."
            ),
            metrics={
                "read_count": len(artifact["projects"]),
                "write_count": summary["occurrence_rows"],
                "skip_count": summary["excluded"] + summary["skipped"],
                "commit_count": 1,
            },
            outputs=[
                StepOutput(
                    artifact_type=ARTIFACT_TYPE,
                    artifact_version=ARTIFACT_VERSION,
                    uri=output_path.as_uri(),
                    checksum=compute_checksum(output_path.as_uri()),
                    metadata={"generated_at": datetime.datetime.now(datetime.timezone.utc).isoformat()},
                )
            ],
        )
    finally:
        if report is not None:
            report.finish("ended")  # on every path, a failure too: its heartbeat stops with the step
        db.close()
        engine.dispose()


if __name__ == "__main__":
    _context = StepContext.model_validate(json.load(sys.stdin))
    try:
        _result = run(_context)
    except Exception as exc:  # a "process"-style invocation must still emit valid JSON
        _result = StepResult(exit_status="FAILED", exit_message=f"{type(exc).__name__}: {exc}")
    sys.stdout.write(_result.model_dump_json())
