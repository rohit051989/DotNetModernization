"""Central results (app.results): what is stored, for how long, how existing scans are copied, how a list is paged, and
what someone on another machine is given for what only the owner's machine has. With hand-made artifacts; the
end-to-end proof with real scans is tests/test_shared_results.py.

Runs in this test run's own schema (tests/__init__.py). Uses stdlib unittest, same rationale as test_repository_ingest.py.
"""
import datetime
import hashlib
import io
import json
import tempfile
import unittest
import uuid
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

from fastapi import HTTPException
from sqlalchemy import text

from app import models
from app.auth import machine, service
from app.config import settings
from app.db import SessionLocal
from app.results import __main__ as copy_command
from app.results import conversions, store, views
from app.results.paging import PageParams, page
from app.routers import conversion as conversion_router
from app.routers import structure as structure_router
from app.routers import workflow_artifacts
from app.workflow.runtime import artifacts as artifacts_service
from tests.support import TEST_ENGAGEMENT_ID, CommittedTestEngagement

HOST_A, HOST_B = "DEVBOX-A", "DEVBOX-B"


def on(host: str):
    return mock.patch.object(machine, "hostname", return_value=host)


def pages(**kw) -> PageParams:
    return PageParams(q=kw.get("q", ""), offset=kw.get("offset", 0), limit=kw.get("limit", 20))


class CentralResults(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tag = uuid.uuid4().hex[:6]
        with SessionLocal() as db:
            cls.ann = service.create_user(db, login=f"ann-{cls.tag}", name="Ann", windows_account=rf"CORP\ann{cls.tag}",
                                          role="developer", host_names=[HOST_A], password="ann-long-password",
                                          must_change_password=False)
            db.commit()
            cls.ann_id = cls.ann.id

    @classmethod
    def tearDownClass(cls):
        with SessionLocal() as db:
            ann = db.get(models.User, cls.ann_id)
            if ann is not None:             # already gone: nothing to remove, and never a session left open
                db.delete(ann)
            db.commit()

    def setUp(self):
        self.db = SessionLocal()
        self.engagement = CommittedTestEngagement(self.db)
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.repositories: list[models.Repository] = []
        self.repo = self.repository()
        self.definition = self.db.query(models.WfJobDefinition).filter_by(job_name="phase0-repository-discovery").first()

    def tearDown(self):
        self.db.rollback()
        for repo in self.repositories:
            executions = [e for (e,) in self.db.execute(text(
                "select j.id from wf_job_executions j join wf_job_instances i on i.id = j.job_instance_id "
                "where i.parameters->>'repository_id' = :r"), {"r": str(repo.id)})]
            for table in ("wf_artifacts", "wf_step_executions"):
                self.db.execute(text(f"delete from {table} where job_execution_id = any(:e)"), {"e": executions})
            self.db.execute(text("delete from wf_job_executions where id = any(:e)"), {"e": executions})
            self.db.execute(text("delete from wf_job_instances where parameters->>'repository_id' = :r"), {"r": str(repo.id)})
            self.db.execute(text("delete from repositories where id = :r"), {"r": repo.id})
        self.db.execute(text("delete from result_contents c where not exists "
                             "(select 1 from result_artifacts a where a.checksum = c.checksum)"))
        self.db.commit()
        self.engagement.remove()
        self.db.close()

    # ---- helpers

    def repository(self) -> models.Repository:
        repo = models.Repository(engagement_id=TEST_ENGAGEMENT_ID, name=f"Shop {self.tag} {len(self.repositories)}",
                                 slug=f"shop-{self.tag}-{len(self.repositories)}", source_type="local_path",
                                 local_path=str(Path(self.tmp.name) / f"shop{len(self.repositories)}"),
                                 local_path_normalised=str(Path(self.tmp.name) / f"shop{len(self.repositories)}").lower(),
                                 root_folder_name=f"shop{len(self.repositories)}", ingest_status="scanned",
                                 owner_user_id=self.ann_id, registered_host=HOST_A)
        self.db.add(repo)
        self.db.commit()
        self.repositories.append(repo)
        return repo

    def execution(self, repo: models.Repository | None = None, host: str = HOST_A):
        repo = repo or self.repo
        instance = models.WfJobInstance(job_name="phase0-repository-discovery", job_key=uuid.uuid4().hex,
                                        parameters={"engagement_id": TEST_ENGAGEMENT_ID, "repository_id": str(repo.id)})
        self.db.add(instance)
        self.db.flush()
        execution = models.WfJobExecution(job_instance_id=instance.id, job_definition_id=self.definition.id,
                                          execution_number=1, batch_status="COMPLETED", engine_version="test",
                                          queued_by_host=host)
        self.db.add(execution)
        self.db.flush()
        step = models.WfStepExecution(job_execution_id=execution.id, step_name="test-step", step_version="1.0.0",
                                      batch_status="COMPLETED")
        self.db.add(step)
        self.db.flush()
        return execution, step

    def artifact(self, execution, step, kind: str, content, minutes: int = 0, publish: bool = True) -> models.WfArtifact:
        raw = json.dumps(content).encode()
        path = Path(self.tmp.name) / f"{uuid.uuid4().hex}.json"
        path.write_bytes(raw)
        row = models.WfArtifact(step_execution_id=step.id, job_execution_id=execution.id, artifact_type=kind,
                                artifact_version="1.0.0", uri=path.as_uri(),
                                checksum="sha256:" + hashlib.sha256(raw).hexdigest(), size_bytes=len(raw),
                                created_at=datetime.datetime(2026, 10, 1, tzinfo=datetime.timezone.utc)
                                + datetime.timedelta(minutes=minutes))
        self.db.add(row)
        self.db.flush()
        if publish:
            store.publish(self.db, row)
        return row

    def stored_kinds(self, repo=None) -> list[tuple[str, uuid.UUID]]:
        return [(a.artifact_type, a.artifact_id) for a in self.db.query(models.ResultArtifact)
                .filter_by(repository_id=(repo or self.repo).id).order_by(models.ResultArtifact.created_at)]

    # ---- storage and retention

    def test_a_result_is_stored_once_per_checksum_and_a_raw_output_stays_local(self):
        execution, step = self.execution()
        content = {"summary": {"found": 1}, "projects": [{"projectPath": "a.csproj", "items": []}]}
        first = self.artifact(execution, step, "item-occurrences", content)
        again, again_step = self.execution()
        carried = self.artifact(again, again_step, "item-occurrences", content, minutes=1)
        sarif = self.artifact(execution, step, "fingerprint-sarif", {"runs": []})
        self.assertEqual(first.checksum, carried.checksum)
        self.assertEqual(self.db.query(models.ResultContent).filter_by(checksum=first.checksum).count(), 1)
        self.assertEqual({k for k, _ in self.stored_kinds()}, {"item-occurrences"})
        self.assertFalse(store.is_stored(self.db, sarif.id))
        stored = self.db.get(models.ResultContent, first.checksum)
        self.assertEqual(stored.head, {"summary": {"found": 1}})          # the lists are left out of the head
        self.assertEqual(stored.content, content)

    def test_the_newest_of_each_kind_are_kept_and_older_ones_pruned_with_the_run_folders_untouched(self):
        with mock.patch.object(settings, "results_keep", 2):
            rows = []
            for minute in range(4):
                execution, step = self.execution()
                rows.append(self.artifact(execution, step, "item-occurrences", {"summary": {"n": minute}}, minutes=minute))
                self.artifact(execution, step, "dependency-assessment", {"summary": {"n": minute}}, minutes=minute)
        kept = self.stored_kinds()
        self.assertEqual(sorted(k for k, _ in kept), ["dependency-assessment"] * 2 + ["item-occurrences"] * 2)
        self.assertEqual({i for k, i in kept if k == "item-occurrences"}, {rows[2].id, rows[3].id})
        self.assertIsNone(self.db.get(models.ResultContent, rows[0].checksum))      # no longer referenced
        self.assertTrue(all(Path(store.local_path_from_uri(r.uri)).exists() for r in rows))

    def test_copy_existing_copies_what_is_on_this_machine_once(self):
        execution, step = self.execution()
        here = self.artifact(execution, step, "entry-point-inventory", {"summary": {}}, publish=False)
        gone = self.artifact(execution, step, "outbound-invocation-inventory", {"summary": {}}, publish=False)
        store.local_path_from_uri(gone.uri).unlink()
        self.db.commit()
        with redirect_stdout(io.StringIO()):
            first = copy_command.copy_existing(self.db, self.repo)
            second = copy_command.copy_existing(self.db, self.repo)
        self.assertEqual((first["copied"], first["not_here"]), (1, 1))
        self.assertEqual((second["copied"], second["already"]), (0, 1))
        self.assertTrue(store.is_stored(self.db, here.id))

    # ---- what another machine is given

    def test_another_machine_reads_a_result_from_the_database_and_is_told_where_a_raw_output_is(self):
        execution, step = self.execution()
        work = self.artifact(execution, step, "item-occurrences", {"summary": {"found": 3}})
        sarif = self.artifact(execution, step, "fingerprint-sarif", {"runs": []})
        for row in (work, sarif):
            store.local_path_from_uri(row.uri).unlink()              # not on this machine
        self.db.commit()
        with on(HOST_B):
            served = workflow_artifacts.get_artifact_content(work.id, self.db)
            self.assertEqual(json.loads(served.body), {"summary": {"found": 3}})
            with self.assertRaises(HTTPException) as refused:
                workflow_artifacts.get_artifact_content(sarif.id, self.db)
            detail = artifacts_service.to_artifact_detail(self.db, sarif)
        self.assertEqual(refused.exception.status_code, 404)
        self.assertEqual(refused.exception.detail[0]["code"], "LOCAL_ONLY")
        self.assertIn("on Ann's machine (DEVBOX-A)", refused.exception.detail[0]["message"])
        self.assertEqual(detail.held_on, "on Ann's machine (DEVBOX-A)")
        with on(HOST_A), self.assertRaises(HTTPException) as missing:
            workflow_artifacts.get_artifact_content(sarif.id, self.db)    # on its own machine: simply missing
        self.assertEqual(missing.exception.detail[0]["code"], "ARTIFACT_FILE_MISSING")

    def test_conversions_are_shown_elsewhere_as_their_owners_machine_last_published_them(self):
        snapshot = {"entries": [{
            "number": 1, "branch": "conversion/1", "state": "verified", "baseline": "abc123", "baseline_from": None,
            "scanned_at": None, "head": "def456", "commits_beyond_inputs": 2, "uncommitted": [], "worktree": r"D:\runs\w",
            "prepared_at": None, "runbook_path": r"D:\runs\RUNBOOK.md", "runbook": "# Runbook", "opening_message": "Go.",
            "package_step": {}, "left_for_agent": {}, "verify_refusal": None, "plan_id": None,
            "verification": {"verdict": "PROVEN", "reasons": ["ok"], "verifiedAt": "2026-10-01", "tip": "def456",
                             "markdown": "# VERIFICATION", "current": True}}],
            "next": {"starts_from": "def456", "starts_from_subject": "work"}, "last_prepare": {"status": "prepared"}}
        nothing = {"entries": [], "next": {"starts_from": None, "starts_from_subject": None}, "last_prepare": None}
        with on(HOST_A), mock.patch.object(conversions, "local_snapshot", return_value=snapshot):
            here = conversion_router.list_conversions(self.repo.id, self.db)
        with on(HOST_B), mock.patch.object(conversions, "local_snapshot", return_value=nothing):   # none of its own
            there = conversion_router.list_conversions(self.repo.id, self.db)
            current = conversion_router.get_current_conversion(self.repo.id, self.db)
        self.assertIsNone(here.held)
        self.assertEqual(there.held.held_on, "on Ann's machine (DEVBOX-A)")
        # The same conversions, each marked with the machine it is on and when that machine published it: read-only there.
        self.assertEqual(there.conversions[0].held_on, "on Ann's machine (DEVBOX-A)")
        where = {"held_on", "machine", "published_at", "owner_name", "owner_user_id"}
        self.assertEqual([e.model_dump(exclude=where) for e in there.conversions],
                         [e.model_dump(exclude=where) for e in here.conversions])
        self.assertEqual(there.conversions[0].verification.markdown, "# VERIFICATION")
        self.assertEqual(current.runbook, "# Runbook")

    # ---- paging

    def test_a_page_counts_filters_and_escapes_the_filter(self):
        source = """select jsonb_build_object('n', n) as item, n as k, lower(s) as search
                    from (values (1, 'a_b'), (2, 'a%b'), (3, 'ab'), (4, 'xyz')) v(n, s)"""
        everything = page(self.db, source, {}, pages(limit=2), order="k")
        self.assertEqual((everything.total, everything.matching, [i["n"] for i in everything.items]), (4, 4, [1, 2]))
        self.assertEqual([i["n"] for i in page(self.db, source, {}, pages(offset=2), order="k").items], [3, 4])
        self.assertEqual([i["n"] for i in page(self.db, source, {}, pages(q="_"), order="k").items], [1])
        self.assertEqual([i["n"] for i in page(self.db, source, {}, pages(q="%"), order="k").items], [2])
        narrowed = page(self.db, source, {}, pages(q="a"), order="k", where="k < 3")
        self.assertEqual((narrowed.total, narrowed.matching), (2, 2))

    # ---- another tech stack's fingerprint (npm): read from its own rows, beside the artifact's

    def npm_project(self, relative_path="web/package.json", tech_stack_id="npm") -> models.Project:
        project = models.Project(repository_id=self.repo.id, tech_stack_id=tech_stack_id, name="web", relative_path=relative_path,
                                 extension=".json", structural_type="npm_package", project_format="unknown",
                                 language="typescript", framework_family="react", framework_version="17.0.2",
                                 package_management_style="npm", package_reference_count=2, parse_status="success")
        self.db.add(project)
        self.db.flush()
        return project

    def stack_signal(self, project, name, value, category="SOURCE_CONSTRUCT", extractor="ReactCodeExtractor"):
        self.db.add(models.FingerprintSignal(
            project_id=project.id, repository_id=self.repo.id, signal_name=name, signal_category=category,
            signal_type="FILE_PRESENCE", value=value, source_type="PROJECT_FILE", source_path=project.relative_path,
            evidence_kind="FILE", occurrence_count=1, evidence=[], extractor=extractor, extraction_confidence=1))
        self.db.flush()

    def fingerprint_artifact(self, minutes=0):
        execution, step = self.execution()
        content = {"projects": [], "repositorySignals": [{"name": "WINDOWS_BUILD_PIPELINE", "category": "DEPLOYMENT_INDICATOR",
                                                           "value": "ci.yml", "sourcePath": "ci.yml", "occurrenceCount": 1}]}
        return self.artifact(execution, step, "application-fingerprint", content, minutes=minutes)

    def fingerprint(self, artifact):
        overview = views.get_fingerprint_overview(artifact.id, self.db)
        categories = {c.category: c.signals for c in overview.categories}
        listed = {c: [(i["name"], i["value"], i["project"]) for i in
                      views.list_fingerprint_signals(artifact.id, c, pages(), self.db).items] for c in categories}
        return overview, categories, listed

    def test_the_fingerprint_views_add_the_npm_rows_to_the_artifacts_signals_for_the_newest_scan(self):
        project = self.npm_project()
        self.stack_signal(project, "REACT_CLASS_COMPONENT", "App")
        self.stack_signal(project, "REACT_PACKAGE_MANAGER", "npm", category="PROJECT_METADATA", extractor="NpmProjectExtractor")
        self.db.add(models.ProjectFingerprint(project_id=project.id, repository_id=self.repo.id, fingerprint_status="complete",
                                              scanner_version="npm-1.0.0", analysis_capabilities={}))
        newest = self.fingerprint_artifact()
        self.db.commit()

        overview, categories, listed = self.fingerprint(newest)

        self.assertEqual(categories, {"DEPLOYMENT_INDICATOR": 1, "SOURCE_CONSTRUCT": 1, "PROJECT_METADATA": 1})
        self.assertEqual(listed["SOURCE_CONSTRUCT"], [("REACT_CLASS_COMPONENT", "App", "web/package.json")])
        self.assertEqual(listed["PROJECT_METADATA"], [("REACT_PACKAGE_MANAGER", "npm", "web/package.json")])
        self.assertEqual(overview.status_counts, {"COMPLETE": 1})

    def test_an_older_fingerprint_never_claims_the_newest_scans_npm_rows(self):
        project = self.npm_project()
        self.stack_signal(project, "REACT_CLASS_COMPONENT", "App")
        older = self.fingerprint_artifact(minutes=0)
        newest = self.fingerprint_artifact(minutes=5)
        self.db.commit()

        self.assertEqual(self.fingerprint(older)[1], {"DEPLOYMENT_INDICATOR": 1})
        self.assertEqual(self.fingerprint(newest)[1], {"DEPLOYMENT_INDICATOR": 1, "SOURCE_CONSTRUCT": 1})

    def test_leftover_rows_of_a_project_that_is_no_longer_of_another_stack_are_not_shown(self):
        dotnet = self.npm_project("old/package.json", tech_stack_id=None)
        self.stack_signal(dotnet, "REACT_CLASS_COMPONENT", "Old")
        newest = self.fingerprint_artifact()
        self.db.commit()

        self.assertEqual(self.fingerprint(newest)[1], {"DEPLOYMENT_INDICATOR": 1})

    def test_an_npm_project_page_item_carries_its_build_tool_package_manager_and_node_version(self):
        project = self.npm_project()
        for package_id, version in (("webpack", "4.44.2"), ("react-scripts", "4.0.3"), ("react", "17.0.2")):
            self.db.add(models.PackageAssessment(
                id=f"{self.tag}:{package_id}", tech_stack_id="npm", repository_id=self.repo.id, project_id=project.id,
                package_id=package_id, current_version=version, outcome="current", confidence=1))
        self.stack_signal(project, "REACT_PACKAGE_MANAGER", "pnpm", category="PROJECT_METADATA", extractor="NpmProjectExtractor")
        self.stack_signal(project, "REACT_NODE_ENGINE", ">=16", category="PROJECT_METADATA", extractor="NpmProjectExtractor")
        bare = self.npm_project("tools/package.json")
        self.db.commit()

        items = {i["relative_path"]: i for i in
                 structure_router.list_repository_projects_page(self.repo.id, None, "npm", pages(), self.db).items}

        self.assertEqual(items["web/package.json"]["build_tool"], {"name": "react-scripts", "version": "4.0.3"})
        self.assertEqual((items["web/package.json"]["package_manager"], items["web/package.json"]["node_version"]), ("pnpm", ">=16"))
        self.assertEqual((items["tools/package.json"]["build_tool"], items["tools/package.json"]["package_manager"],
                          items["tools/package.json"]["node_version"]), (None, None, None))
        self.assertIsNotNone(bare)

    def test_the_work_list_is_paged_and_filtered_by_the_database_as_the_view_showed_it(self):
        projects = [{"projectPath": f"src/P{p:02d}/P{p:02d}.csproj", "projectId": str(uuid.uuid4()), "items": [
            {"itemId": "wcf-service", "scope": "occurrence", "detectionState": "found", "reason": None,
             "occurrences": [{"filePath": f"src/P{p:02d}/F{f}.cs", "value": None, "certainty": "possible" if f == 0 else "confirmed",
                              "evidence": [{"line_start": 10 + f}]} for f in range(3)]},
            {"itemId": "msmq-usage", "scope": "occurrence", "detectionState": "checked_absent", "reason": None, "occurrences": []},
        ]} for p in range(25)]
        execution, step = self.execution()
        work = self.artifact(execution, step, "item-occurrences", {"summary": {"found": 25}, "projects": projects})
        first = views.list_work_items(work.id, False, pages(), self.db)
        self.assertEqual((first.total, first.matching, len(first.items)), (25, 25, 20))
        self.assertEqual(first.items[0]["project"], "src/P00/P00.csproj")
        self.assertEqual((first.items[0]["fileCount"], first.items[0]["possibleCount"]), (3, 1))
        self.assertEqual(first.items[0]["files"]["items"][0]["certainty"], "confirmed")    # confirmed first
        self.assertEqual(views.list_work_items(work.id, True, pages(), self.db).total, 50)
        narrowed = views.list_work_items(work.id, False, pages(q="p07"), self.db)
        self.assertEqual([r["project"] for r in narrowed.items], ["src/P07/P07.csproj"])
        totals = views.get_work_item_totals(work.id, self.db)
        self.assertEqual((totals.occurrence_rows, totals.possible_rows), (75, 25))
        files = views.list_work_item_files(work.id, projects[3]["projectId"], "wcf-service", False, pages(limit=2), self.db)
        self.assertEqual((files.total, [f["filePath"] for f in files.items]), (3, ["src/P03/F1.cs", "src/P03/F2.cs"]))

    def test_unused_code_is_counted_and_paged_with_projects_needing_attention_first(self):
        """The Unused code tab (38-UNUSED-CODE-AND-VULNERABILITY-ANALYSIS.md Part J): totals per rule, signal, drop reason and project status;
        projects not checked first; findings and dropped findings by file and line, filtered by the database."""
        def finding(path, line, member, rule="IDE0051", signal="UNUSED_PRIVATE_MEMBER"):
            return {"ruleId": rule, "signal": signal, "pass": "unused_code", "severity": "info", "path": path, "line": line,
                    "column": 5, "member": member, "message": f"Private member '{member}' is unused"}

        def dropped(path, line, member, detail):
            return {"ruleId": "CS0169", "path": path, "line": line, "member": member, "reason": "false_alarm", "detail": detail}

        projects = [
            {"path": "src/Web/Web.csproj", "language": "csharp", "status": "checked", "notCheckedReason": None,
             "compileErrorCount": 0, "findings": [finding("src/Web/Orders.cs", 30, "Shop.Orders.Recalculate()"),
                                                  finding("src/Web/Orders.cs", 12, "Shop.Orders._total", "IDE0052")],
             "dropped": [dropped("src/Web/Default.aspx.cs", 8, "Shop.Default.Save_Click()",
                                 "Used by name in src/Web/Default.aspx, markup or configuration the compiler does not see. Not unused"),
                         # Stored before the wording changed: still grouped.
                         dropped("src/Web/Form.Designer.cs", 90, "Shop.Form.grid", "in a generated file (Form.Designer.cs)")],
             "timedOutFiles": []},
            {"path": "src/App/App.vbproj", "language": "visual_basic", "status": "checked_with_errors", "notCheckedReason": None,
             "compileErrorCount": 4, "compileErrors": [{"id": "BC30002", "count": 4, "example": "Type 'X' is not defined."}],
             "findings": [finding("src/App/Invoice.vb", 7, "Shop.Invoice.ShouldSerializeColour()",
                                  signal="SERIALIZATION_METHOD_WITHOUT_PROPERTY"),
                          # The security pass's findings and drops belong to the Security section, not here.
                          {**finding("src/App/Data.vb", 40, "Shop.Data.Find(String)", "CA2100", "SQL_INJECTION"), "pass": "security"}],
             "dropped": [{"ruleId": "MPS008", "path": "src/App/Data.vb", "line": 12, "member": None, "reason": "already_reported",
                          "detail": "Already reported by the platform as 'X' (Y), so not counted twice"}],
             "timedOutFiles": []},
            {"path": "src/Old/Old.csproj", "language": "csharp", "status": "not_checked",
             "notCheckedReason": "restore failed: NU1101", "compileErrorCount": 0, "findings": [], "dropped": [],
             "timedOutFiles": []},
        ]
        execution, step = self.execution()
        analysis = self.artifact(execution, step, "unused-code-and-vulnerability-analysis", {
            "summary": {"findingCount": 3}, "projects": projects, "rules": ["CA2100", "CS0169", "IDE0051", "MPS006"],
            "analyzers": [{"name": "Microsoft.CodeAnalysis.CSharp.CodeStyle", "version": "5.9.15.3019"}],
            "warnings": [{"code": "PACKAGES_NOT_FOUND", "message": "src/Old/Old.csproj: 1 package(s) ...", "severity": "warning"}]})

        overview = views.get_unused_code_overview(analysis.id, self.db)
        self.assertEqual([(c.key, c.count) for c in overview.by_rule], [("IDE0051", 2), ("IDE0052", 1)])
        self.assertEqual({c.key: c.count for c in overview.by_signal},
                         {"UNUSED_PRIVATE_MEMBER": 2, "SERIALIZATION_METHOD_WITHOUT_PROPERTY": 1})
        self.assertEqual({c.key: c.count for c in overview.dropped_by_kind},
                         {"generated file": 1, "named in markup or configuration": 1})
        self.assertEqual(overview.projects_by_status, {"checked": 1, "checked_with_errors": 1, "not_checked": 1})
        self.assertEqual((overview.rules, overview.analyzers[0]["version"], overview.warnings[0]["code"]),
                         (["CS0169", "IDE0051"], "5.9.15.3019", "PACKAGES_NOT_FOUND"))

        listed = views.list_unused_code_projects(analysis.id, paging=pages(), db=self.db, status="all")
        self.assertEqual([p["path"] for p in listed.items], ["src/Old/Old.csproj", "src/App/App.vbproj", "src/Web/Web.csproj"])
        self.assertEqual((listed.items[1]["findings"], listed.items[1]["compileErrors"][0]["id"]), (1, "BC30002"))
        not_checked = views.list_unused_code_projects(analysis.id, paging=pages(), db=self.db, status="not_checked")
        self.assertEqual((not_checked.total, not_checked.items[0]["notCheckedReason"]), (1, "restore failed: NU1101"))

        found = views.list_unused_code_findings(analysis.id, paging=pages(), db=self.db, rule=None)
        self.assertEqual([(f["path"], f["line"]) for f in found.items],
                         [("src/App/Invoice.vb", 7), ("src/Web/Orders.cs", 12), ("src/Web/Orders.cs", 30)])
        self.assertEqual(views.list_unused_code_findings(analysis.id, paging=pages(), db=self.db, rule="IDE0052").total, 1)
        self.assertEqual(views.list_unused_code_findings(analysis.id, paging=pages(q="recalc"), db=self.db, rule=None).matching, 1)

        gone = views.list_unused_code_dropped(analysis.id, paging=pages(), db=self.db)
        self.assertEqual([(d["path"], d["kind"]) for d in gone.items],
                         [("src/Web/Default.aspx.cs", "named in markup or configuration"),
                          ("src/Web/Form.Designer.cs", "generated file")])
        with self.assertRaises(HTTPException):
            views.get_unused_code_overview(uuid.uuid4(), self.db)

    def test_the_security_section_counts_and_pages_the_security_pass_alone(self):
        """The Code analysis tab's Security section (38-UNUSED-CODE-AND-VULNERABILITY-ANALYSIS.md Part J): totals per signal and rule, files,
        findings dropped as already reported and projects whose pass did not finish; each list paged."""
        def finding(path, line, rule, signal, pass_="security"):
            return {"ruleId": rule, "signal": signal, "pass": pass_, "severity": "warning", "path": path, "line": line,
                    "column": 1, "member": None, "message": f"{signal} here"}

        projects = [
            {"path": "src/Web/Web.csproj", "language": "csharp", "status": "checked", "notCheckedReason": None,
             "securityNotCheckedReason": None, "compileErrorCount": 0,
             "findings": [finding("src/Web/Web.config", 28, "MPS006", "DEBUG_ENABLED"),
                          finding("src/Web/Web.config", 30, "MPS005", "VIEWSTATE_UNPROTECTED"),
                          finding("src/Web/Edit.aspx", 1, "MPS006", "DEBUG_ENABLED"),
                          finding("src/Web/Orders.cs", 9, "IDE0051", "UNUSED_PRIVATE_MEMBER", "unused_code")],
             "dropped": [{"ruleId": "MPS008", "path": "src/Web/Data.cs", "line": 12, "member": None, "reason": "already_reported",
                          "detail": "Already reported by the platform as 'Secret in code' (X), so not counted twice"},
                         {"ruleId": "CS0169", "path": "src/Web/Form.Designer.cs", "line": 3, "member": "F.x", "reason": "false_alarm",
                          "detail": "Generated code"},
                         {"ruleId": "CA3002", "path": "src/Web/Edit.aspx.cs", "line": 40, "member": "Web.Edit.Load()", "reason": "false_alarm",
                          "pass": "security", "detail": "Written to TextBox.Text, which ASP.NET HTML-encodes when it renders the page. Not cross-site scripting"}],
             "timedOutFiles": []},
            {"path": "src/Big/Big.csproj", "language": "csharp", "status": "checked", "notCheckedReason": None,
             "securityNotCheckedReason": "Microsoft's security rules took longer than 500 s", "compileErrorCount": 0,
             "findings": [], "dropped": [], "timedOutFiles": []},
        ]
        execution, step = self.execution()
        analysis = self.artifact(execution, step, "unused-code-and-vulnerability-analysis", {
            "passes": {"unusedCode": True, "security": True}, "projects": projects,
            "rules": ["CA2100", "CS0169", "IDE0051", "MPS005", "MPS006"]})

        overview = views.get_security_overview(analysis.id, self.db)
        self.assertEqual([(c.key, c.count) for c in overview.by_signal], [("DEBUG_ENABLED", 2), ("VIEWSTATE_UNPROTECTED", 1)])
        self.assertEqual([(c.key, c.count) for c in overview.by_rule], [("MPS006", 2), ("MPS005", 1)])
        self.assertEqual((overview.files, overview.already_reported, overview.false_alarms, overview.not_finished), (2, 1, 1, 1))
        self.assertEqual(overview.rules, ["CA2100", "MPS005", "MPS006"])

        found = views.list_security_findings(analysis.id, paging=pages(), db=self.db, signal=None)
        self.assertEqual([(f["path"], f["line"]) for f in found.items],
                         [("src/Web/Edit.aspx", 1), ("src/Web/Web.config", 28), ("src/Web/Web.config", 30)])
        self.assertEqual(views.list_security_findings(analysis.id, paging=pages(), db=self.db, signal="VIEWSTATE_UNPROTECTED").total, 1)
        self.assertEqual(views.list_security_findings(analysis.id, paging=pages(q="viewstate"), db=self.db, signal=None).matching, 1)

        dropped = views.list_security_dropped(analysis.id, paging=pages(), db=self.db)
        self.assertEqual([(d["ruleId"], d["reason"]) for d in dropped.items], [("MPS008", "already_reported"), ("CA3002", "false_alarm")])
        # The unused-code pass's own false alarm stays in its section, the security pass's never.
        unused_dropped = views.list_unused_code_dropped(analysis.id, paging=pages(), db=self.db)
        self.assertEqual([d["ruleId"] for d in unused_dropped.items], ["CS0169"])
        not_finished = views.list_security_not_finished(analysis.id, paging=pages(), db=self.db)
        self.assertEqual(not_finished.items, [{"path": "src/Big/Big.csproj", "reason": "Microsoft's security rules took longer than 500 s"}])

        # The Unused code section names its own rules only.
        self.assertEqual(views.get_unused_code_overview(analysis.id, self.db).rules, ["CS0169", "IDE0051"])

    def test_findings_are_grouped_by_file_with_its_size_and_downloaded_as_a_report(self):
        """38-UNUSED-CODE-AND-VULNERABILITY-ANALYSIS.md Part O: each section's findings grouped by file, most unused lines (or findings) first,
        the file's lines of code beside them; library findings can be hidden; every kept finding of both sections in
        one CSV, in a stable order."""
        def finding(path, line, end, member, rule="IDE0051", signal="UNUSED_PRIVATE_MEMBER", pass_="unused_code", library=None):
            return {"ruleId": rule, "signal": signal, "pass": pass_, "severity": "info", "path": path, "line": line,
                    "endLine": end, "column": 5, "member": member, "message": f"{member}, a message", "library": library}

        projects = [
            {"path": "src/Lib/Lib.csproj", "language": "csharp", "status": "checked", "notCheckedReason": None,
             "compileErrorCount": 0, "codeFileCount": 3, "codeLineCount": 200, "unusedLineCount": 30,
             "files": [{"path": "src/Lib/Orders.cs", "codeLines": 80, "unusedLines": 10},
                       {"path": "src/Lib/Ghost.cs", "codeLines": 20, "unusedLines": 20}],
             "findings": [finding("src/Lib/Orders.cs", 5, 5, "Shop.Orders._spare"),
                          finding("src/Lib/Orders.cs", 40, 48, "Shop.Orders.NeverCalled()", "MPU001", "UNREFERENCED_PUBLIC_CODE", library=True),
                          finding("src/Lib/Ghost.cs", 1, 25, "Shop.Ghost", "MPU002", "UNREFERENCED_PUBLIC_CODE", library=True),
                          finding("src/Lib/Data.cs", 12, None, "Shop.Data.Find(String)", "CA2100", "SQL_INJECTION", "security"),
                          finding("src/Lib/Data.cs", 30, None, "Shop.Data.Pick()", "CA5394", "INSECURE_RANDOMNESS", "security")],
             "dropped": [], "timedOutFiles": []},
            {"path": "src/Web/Web.csproj", "language": "csharp", "status": "checked", "notCheckedReason": None,
             "compileErrorCount": 0, "findings": [finding("src/Web/Web.config", 28, None, None, "MPS006", "DEBUG_ENABLED", "security")],
             "dropped": [], "timedOutFiles": []},
        ]
        execution, step = self.execution()
        analysis = self.artifact(execution, step, "unused-code-and-vulnerability-analysis", {
            "repositorySlug": "shop app", "passes": {"unusedCode": True, "security": True, "unreferencedPublic": True},
            "projects": projects, "rules": []})

        overview = views.get_unused_code_overview(analysis.id, self.db)
        self.assertEqual((overview.public, overview.library), (2, 2))

        files = views.list_unused_code_files(analysis.id, paging=pages(), db=self.db, hide_library=False)
        self.assertEqual([(f["path"], f["codeLines"], f["unusedLines"], len(f["findings"])) for f in files.items],
                         [("src/Lib/Ghost.cs", 20, 20, 1), ("src/Lib/Orders.cs", 80, 10, 2)])
        orders = files.items[1]["findings"]
        self.assertEqual([(f["line"], f["endLine"], f["library"]) for f in orders], [(5, 5, False), (40, 48, True)])
        hidden = views.list_unused_code_files(analysis.id, paging=pages(), db=self.db, hide_library=True)
        self.assertEqual([(f["path"], len(f["findings"])) for f in hidden.items], [("src/Lib/Orders.cs", 1)])
        self.assertEqual(views.list_unused_code_files(analysis.id, paging=pages(q="nevercalled"), db=self.db, hide_library=False).matching, 1)

        listed = views.list_unused_code_projects(analysis.id, paging=pages(), db=self.db, status="all")
        lib = listed.items[0]
        self.assertEqual((lib["path"], lib["findings"], lib["publicFindings"], lib["securityFindings"], lib["codeLineCount"], lib["unusedLineCount"]),
                         ("src/Lib/Lib.csproj", 3, 2, 2, 200, 30))
        self.assertIsNone(listed.items[1]["codeLineCount"])

        security = views.list_security_files(analysis.id, paging=pages(), db=self.db, signal=None)
        self.assertEqual([(f["path"], len(f["findings"])) for f in security.items], [("src/Lib/Data.cs", 2), ("src/Web/Web.config", 1)])
        self.assertEqual(views.list_security_files(analysis.id, paging=pages(), db=self.db, signal="DEBUG_ENABLED").total, 1)

        report = views.download_code_analysis_report(analysis.id, self.db)
        self.assertEqual(report.headers["content-disposition"], 'attachment; filename="unused-code-and-vulnerability-analysis-shop-app.csv"')
        body = report.body.decode("utf-8")
        self.assertTrue(body.startswith("\ufeffproject,file,line,end_line,section,kind,"))
        lines = body.lstrip("\ufeff").splitlines()
        self.assertEqual(len(lines), 1 + 6)
        self.assertEqual([line.split(",")[1:3] for line in lines[1:]],
                         [["src/Lib/Data.cs", "12"], ["src/Lib/Data.cs", "30"], ["src/Lib/Ghost.cs", "1"],
                          ["src/Lib/Orders.cs", "5"], ["src/Lib/Orders.cs", "40"], ["src/Web/Web.config", "28"]])
        self.assertIn("public, no reference", lines[3])
        self.assertIn(",yes,", lines[3])
        self.assertTrue(lines[3].endswith(",20,20"))
        self.assertIn("vulnerabilities,vulnerability", lines[1])
        self.assertEqual(body, views.download_code_analysis_report(analysis.id, self.db).body.decode("utf-8"))

    def test_dependency_packages_are_grouped_by_id_and_version_with_what_blocks_first(self):
        def pkg(package_id, version, outcome, vulnerable=False):
            return {"packageId": package_id, "currentVersion": version, "outcome": outcome,
                    "vulnerable": {"maxSeverity": "high", "advisories": []} if vulnerable else None,
                    "declaredAt": {"filePath": "x.csproj", "line": 3}}
        content = {"summary": {"packageCount": 5}, "projects": [
            {"projectPath": "a/A.csproj", "packages": [pkg("Lib.Current", "1.0.0", "current"), pkg("Lib.Safe", "2.0.0", "upgrade_safe"),
                                                       pkg("Lib.Drift", "1.0.0", "current")]},
            {"projectPath": "b/B.csproj", "packages": [pkg("Lib.Drift", "2.0.0", "current"), pkg("lib.safe", "2.0.0", "upgrade_breaking", True)]},
        ]}
        execution, step = self.execution()
        assessment = self.artifact(execution, step, "dependency-assessment", content)
        shown = views.list_dependency_packages(assessment.id, False, pages(), self.db)
        self.assertEqual([g["packageId"] for g in shown.items], ["Lib.Safe", "Lib.Drift"])   # vulnerable first; current hidden unless drift
        safe = shown.items[0]["versions"][0]
        self.assertEqual((safe["useCount"], safe["outcomes"], safe["worst"]["project"]), (2, ["upgrade_breaking", "upgrade_safe"], "b/B.csproj"))
        self.assertEqual(views.list_dependency_packages(assessment.id, True, pages(), self.db).total, 3)
        uses = views.list_dependency_uses(assessment.id, "LIB.SAFE", "2.0.0", pages(), self.db)
        self.assertEqual([u["project"] for u in uses.items], ["a/A.csproj", "b/B.csproj"])

    def origin_assessment(self):
        def pkg(package_id, version):
            return {"packageId": package_id, "currentVersion": version, "outcome": "upgrade_safe",
                    "declaredAt": {"filePath": "x.csproj", "line": 3}}
        content = {"summary": {"packageCount": 5}, "projects": [
            {"projectPath": "a/A.csproj", "packages": [pkg("Corp.Core", "1.0.0"), pkg("Newtonsoft.Json", "13.0.1"),
                                                       pkg("Mixed.Lib", "1.0.0"), pkg("Offline.Lib", "1.0.0"),
                                                       pkg("Capped.Lib", "1.0.0")]},
            {"projectPath": "b/B.csproj", "packages": [pkg("Mixed.Lib", "2.0.0")]},
        ]}
        execution, step = self.execution()
        return self.artifact(execution, step, "dependency-assessment", content)

    def graph_package(self, package_id, version, origin, basis="because", producer=None):
        detail = {"package": {"packageId": package_id, "version": version, "origin": origin, "originBasis": basis}}
        if producer:
            detail["package"]["producer"] = producer
        self.db.add(models.HierarchyNode(repository_id=self.repo.id, node_id=f"package:{package_id.lower()}@{version}",
                                         node_type="package", name=package_id, status="checked", detail=detail))
        self.db.flush()

    def scan_graph(self):
        self.graph_package("Corp.Core", "1.0.0", "internal", "produced by repository Billing",
                           {"repositoryName": "Billing", "projectPath": "Core/Core.csproj"})
        self.graph_package("Newtonsoft.Json", "13.0.1", "external")
        self.graph_package("Mixed.Lib", "1.0.0", "external")
        self.graph_package("Mixed.Lib", "2.0.0", "internal")             # internal if any version is
        self.graph_package("Offline.Lib", "1.0.0", "unknown")            # Capped.Lib is not in the graph at all

    def test_dependency_packages_are_not_split_until_the_hierarchy_has_run(self):
        assessment = self.origin_assessment()
        everything = views.list_dependency_packages(assessment.id, True, pages(), self.db, "all")
        for part in ("internal", "external"):
            self.assertEqual(views.list_dependency_packages(assessment.id, True, pages(), self.db, part).total, 5)
        self.assertEqual({(i["origin"], i["originBasis"], i["producer"]) for i in everything.items}, {(None, None, None)})
        origins = views.get_dependency_origins(assessment.id, self.db)
        self.assertFalse(origins.hierarchy_scanned)
        self.assertEqual(origins.origin_counts.model_dump(), {"internal": 0, "external": 0, "unresolved": 0, "not_classified": 0})

    def test_dependency_packages_split_into_internal_with_the_unresolved_and_external(self):
        assessment = self.origin_assessment()
        self.scan_graph()
        names = lambda part: [i["packageId"] for i in views.list_dependency_packages(assessment.id, True, pages(), self.db, part).items]
        self.assertEqual(sorted(names("internal")), ["Capped.Lib", "Corp.Core", "Mixed.Lib", "Offline.Lib"])
        self.assertEqual(sorted(names("external")), ["Newtonsoft.Json"])
        self.assertEqual(len(names("all")), 5)

        by_name = {i["packageId"]: i for i in views.list_dependency_packages(assessment.id, True, pages(), self.db, "all").items}
        self.assertEqual((by_name["Corp.Core"]["origin"], by_name["Corp.Core"]["producer"]["repositoryName"]), ("internal", "Billing"))
        self.assertEqual(by_name["Corp.Core"]["originBasis"], "produced by repository Billing")
        self.assertEqual(by_name["Offline.Lib"]["origin"], "unknown")
        self.assertEqual(by_name["Mixed.Lib"]["origin"], "internal")
        self.assertIsNone(by_name["Capped.Lib"]["origin"])                # not classified: the graph does not hold it

        narrowed = views.list_dependency_packages(assessment.id, True, pages(q="json"), self.db, "internal")
        self.assertEqual((narrowed.total, narrowed.matching), (4, 0))     # the filter box narrows within the part

        origins = views.get_dependency_origins(assessment.id, self.db)
        self.assertTrue(origins.hierarchy_scanned)
        self.assertEqual(origins.origin_counts.model_dump(), {"internal": 4, "external": 1, "unresolved": 1, "not_classified": 1})

    def test_a_hard_deleted_repository_takes_its_results_but_not_a_content_another_shares(self):
        from app.deletion import service as deletion

        other = self.repository()
        content = {"summary": {"same": True}}
        execution, step = self.execution()
        mine = self.artifact(execution, step, "item-occurrences", content)
        other_execution, other_step = self.execution(other)
        self.artifact(other_execution, other_step, "item-occurrences", content)
        self.artifact(execution, step, "dependency-assessment", {"summary": {"only": "mine"}})
        self.db.commit()
        repo_id, shared = self.repo.id, mine.checksum
        with mock.patch.object(deletion, "_remove_files", return_value={"worktrees": [], "branches": [], "folders": []}):
            deletion.delete(self.db, deletion.repository_plan(self.db, self.repo), self.repo.name, via="test")
        self.repositories.remove(self.repo)
        self.assertEqual(self.db.query(models.ResultArtifact).filter_by(repository_id=repo_id).count(), 0)
        self.assertIsNotNone(self.db.get(models.ResultContent, shared))                  # the other repository's
        self.assertEqual(self.db.query(models.ResultContent).filter(
            models.ResultContent.head == {"summary": {"only": "mine"}}).count(), 0)
