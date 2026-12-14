"""Lifecycle step 6, item-detection — 28-ITEM-AND-CONVERSION-MODEL.md Parts
C to G, 17-LIFECYCLE-STEPS.md step 6.

Three layers:
- the pure evaluation and role functions, on hand-built signal rows;
- detect_repository() against the database, inside one rolled-back
  transaction, for detection_state and repository-level visibility;
- end to end: the REAL published step 3 binary fingerprints a fixture
  repository on disk, its signals are loaded, and step 6 runs on them. This
  closes the wcf-nettcp-client case deferred from the catalog work.

Uses stdlib unittest, like the other backend tests. Needs the database
migrated and seeded (`python -m app.seed`), and the step 3 binary published
(steps/step-003-fingerprinting/publish) for the end-to-end class.

Run from backend/:  python -m unittest tests.test_item_detection -v
"""

import json
import subprocess
import tempfile
import unittest
import uuid
from pathlib import Path

from sqlalchemy.orm import Session

from app import models
from app.config import settings
from app.db import engine
from tests.support import TEST_ENGAGEMENT_ID, ensure_test_engagement
from app.items import evaluation, roles
from app.steps.item_detection import detect_repository

STEP3_EXE = Path(settings.platform_root) / "steps" / "step-003-fingerprinting" / "publish" / "Fingerprinting.Cli.exe"


def row(value=None, source_path="a.cs", occurrences=1, repository_level=False, category="SOURCE_CONSTRUCT", evidence=None):
    return {
        "signal_category": category,
        "signal_type": "API_INVOCATION",
        "value": value,
        "source_type": "SOURCE_CODE",
        "source_path": source_path,
        "occurrence_count": occurrences,
        "extraction_confidence": 0.9,
        "evidence": evidence if evidence is not None else [{"lineStart": 3, "lineEnd": 3}],
        "repository_level": repository_level,
    }


def cond(rule_id, name, **signal):
    return {"id": rule_id, "signal": {"name": name, **signal}}


class CodeAnalysisGapTests(unittest.TestCase):
    """An item on unused-code-and-vulnerability-analysis's signals is not_checked, never checked_absent, for a project it did not
    check (38-UNUSED-CODE-AND-VULNERABILITY-ANALYSIS.md Part A)."""

    producers = {"UNUSED_PRIVATE_MEMBER": "UnusedCodeAndVulnerabilityAnalysis", "WINDOWS_PATH_LITERAL": "PathLiteralExtractor"}
    coverage = {"src/App/App.csproj": ("checked", None), "src/Old/Old.csproj": ("not_checked", "restore failed: NU1101"),
                "src/Lib/Lib.vbproj": ("checked_with_errors", None)}

    def gap(self, referenced, path, coverage=coverage):
        from app.steps.item_detection import _code_analysis_gap
        return _code_analysis_gap(referenced, self.producers, coverage, path)

    def test_items_on_other_signals_are_untouched(self):
        self.assertIsNone(self.gap({"WINDOWS_PATH_LITERAL"}, "src/Old/Old.csproj"))

    def test_a_checked_project_can_be_absent(self):
        self.assertIsNone(self.gap({"UNUSED_PRIVATE_MEMBER"}, "src/App/App.csproj"))
        self.assertIsNone(self.gap({"UNUSED_PRIVATE_MEMBER"}, "src/Lib/Lib.vbproj"))

    def test_a_project_not_checked_says_why(self):
        self.assertEqual(self.gap({"UNUSED_PRIVATE_MEMBER"}, "src/Old/Old.csproj"),
                         "unused-code-and-vulnerability-analysis did not check this project: restore failed: NU1101")
        self.assertEqual(self.gap({"UNUSED_PRIVATE_MEMBER"}, "src/New/New.csproj"), "unused-code-and-vulnerability-analysis did not list this project")

    def test_a_repository_code_analysis_never_ran_on(self):
        self.assertEqual(self.gap({"UNUSED_PRIVATE_MEMBER", "WINDOWS_PATH_LITERAL"}, "src/App/App.csproj", coverage=None),
                         "unused-code-and-vulnerability-analysis has not run on this repository")

    def test_the_security_pass_is_judged_on_its_own(self):
        """Registry 1.16.0: an item on the security signals is not_checked where the security pass did not finish or
        is turned off, while the unused-code item on the same project can still be absent."""
        from app.steps.item_detection import SECURITY_PASS_OFF
        producers = {**self.producers, "SQL_INJECTION": "UnusedCodeAndVulnerabilityAnalysis"}
        coverage = {"src/App/App.csproj": ("checked", None, None),
                    "src/Slow/Slow.csproj": ("checked", None, "Microsoft's security rules took longer than 250 s"),
                    "src/Off/Off.csproj": ("checked", None, SECURITY_PASS_OFF),
                    "src/Old/Old.csproj": ("not_checked", "restore failed: NU1101", None)}

        def gap(referenced, path):
            from app.steps.item_detection import _code_analysis_gap
            return _code_analysis_gap(referenced, producers, coverage, path)

        self.assertIsNone(gap({"SQL_INJECTION"}, "src/App/App.csproj"))
        self.assertEqual(gap({"SQL_INJECTION"}, "src/Slow/Slow.csproj"),
                         "unused-code-and-vulnerability-analysis's security pass did not finish for this project: Microsoft's security rules took longer than 250 s")
        self.assertEqual(gap({"SQL_INJECTION"}, "src/Off/Off.csproj"), SECURITY_PASS_OFF)
        self.assertIsNone(gap({"UNUSED_PRIVATE_MEMBER"}, "src/Slow/Slow.csproj"))
        self.assertIsNone(gap({"UNUSED_PRIVATE_MEMBER"}, "src/Off/Off.csproj"))
        self.assertEqual(gap({"SQL_INJECTION"}, "src/Old/Old.csproj"), "unused-code-and-vulnerability-analysis did not check this project: restore failed: NU1101")


class EvaluationTests(unittest.TestCase):
    def test_groups_combine_all_any_none_and_metadata(self):
        match = {
            "all": [cond("a", "A")],
            "any": [cond("b", "B"), cond("c", "C")],
            "none": [cond("n", "N")],
            "metadata": [{"id": "m", "field": "frameworkFamily", "in": ["net"]}],
        }
        signals = {"A": [row()], "C": [row()]}
        self.assertTrue(evaluation.evaluate_match(match, signals, {"frameworkFamily": "net"})[0])
        self.assertFalse(evaluation.evaluate_match(match, {**signals, "N": [row()]}, {"frameworkFamily": "net"})[0])
        self.assertFalse(evaluation.evaluate_match(match, {"A": [row()]}, {"frameworkFamily": "net"})[0])
        self.assertFalse(evaluation.evaluate_match(match, signals, {"frameworkFamily": "net-framework"})[0])

    def test_value_predicates_and_quantities(self):
        c = cond("x", "X", value={"equals": "netTcpBinding"})
        self.assertFalse(evaluation.evaluate_signal_condition(c, {"X": [row("basicHttpBinding")]})[0])
        self.assertTrue(evaluation.evaluate_signal_condition(c, {"X": [row("netTcpBinding")]})[0])
        many = cond("y", "Y", minimumOccurrences=3)
        self.assertFalse(evaluation.evaluate_signal_condition(many, {"Y": [row(occurrences=2)]})[0])
        self.assertTrue(evaluation.evaluate_signal_condition(many, {"Y": [row(occurrences=2), row(source_path="b.cs")]})[0])

    def test_projection_keeps_only_rows_the_condition_accepts(self):
        """A Serilog sink whose path is not a Windows path is not an
        occurrence of an item that requires one."""
        detection = {
            "match": {"all": [cond("sink", "SINK", value={"regex": r"^[A-Za-z]:\\"})]},
            "occurrence_source": {"signal": "SINK", "group_by": "source_path"},
        }
        signals = {"SINK": [
            row(r"G:\Logs", "appsettings.json", evidence=[{"lineStart": 6, "lineEnd": 6}]),
            row("/var/log/app", "appsettings.Linux.json"),
            row(r"C:\logs", "appsettings.Dev.json"),
        ]}
        located = evaluation.project_occurrences(detection, signals)
        self.assertEqual([o["file_path"] for o in located], ["appsettings.Dev.json", "appsettings.json"])
        self.assertEqual(located[1]["evidence"][0]["line_start"], 6)

    def test_repository_level_rows_never_locate(self):
        detection = {"match": {"all": [cond("f", "F")]}, "occurrence_source": {"signal": "F"}}
        located = evaluation.project_occurrences(detection, {"F": [row(source_path="k8s/deploy.yaml", repository_level=True)]})
        self.assertEqual(located, [])

    def test_context_signals_describe_an_occurrence_and_never_locate_one(self):
        """occurrence_source.context: rows in the occurrence's own file join its evidence and its value says
        present or missing; a file with only a context row is no occurrence, and a located value is kept."""
        detection = {
            "match": {"all": [cond("k", "K")]},
            "occurrence_source": {"signal": "K", "group_by": "source_path_and_value",
                                  "context": {"label": "Console sink", "signals": ["C"]}},
        }
        located = evaluation.project_occurrences(detection, {
            "K": [row("ApiKey", "a.json", evidence=[{"lineStart": 4, "lineEnd": 4}]), row("Token", "b.json")],
            "C": [row("Console", "a.json", evidence=[{"lineStart": 2, "lineEnd": 2}]), row("Console", "only-context.json"),
                  row("Console", "b.json", repository_level=True)],
        })
        self.assertEqual([(o["file_path"], o["value"]) for o in located],
                         [("a.json", "ApiKey; Console sink: present"), ("b.json", "Token; Console sink: missing")])
        self.assertEqual([(e["signal_name"], e["line_start"]) for e in located[0]["evidence"]], [("C", 2), ("K", 4)])

    def test_context_is_referenced_and_validated(self):
        from fastapi import HTTPException

        from app.items.detection import referenced_signal_names, validate_detection

        detection = {"match": {"all": [cond("k", "K")]},
                     "occurrence_source": {"signal": "K", "context": {"label": "Console sink", "signals": ["C", "D"]}}}
        normalised, warnings = validate_detection("occurrence", detection, {"K": "FILE"})
        self.assertEqual(referenced_signal_names(normalised), {"K", "C", "D"})
        self.assertTrue(any("C, D" in w for w in warnings))   # not registered yet: the item stays not_ready
        with self.assertRaises(HTTPException):
            validate_detection("occurrence", {**detection, "occurrence_source": {"signal": "K", "context": {"label": "x", "signals": []}}}, {})

    def test_source_path_and_value_splits_one_file(self):
        detection = {"match": {"all": [cond("k", "K")]}, "occurrence_source": {"signal": "K", "group_by": "source_path_and_value"}}
        located = evaluation.project_occurrences(detection, {"K": [row("ApiKey", "web.config"), row("Password", "web.config")]})
        self.assertEqual([(o["file_path"], o["value"]) for o in located], [("web.config", "ApiKey"), ("web.config", "Password")])


class RoleTests(unittest.TestCase):
    def role(self, structural="csharp_project", output=None, fingerprinted=True, packages=(), signals=(), entry=()):
        return roles.derive_role(
            {"structural_type": structural, "output_type": output, "fingerprinted": fingerprinted},
            list(packages), set(signals), set(entry),
        )[0]

    def test_part_d_roles(self):
        self.assertEqual(self.role("docker_compose_project"), "DEPLOYMENT")
        self.assertEqual(roles.derive_role(
            {"structural_type": "unknown_project", "extension": ".sfproj", "output_type": None, "fingerprinted": False},
            [], set(), set())[0], "DEPLOYMENT")
        self.assertEqual(self.role("sql_database_project"), "DATABASE")
        self.assertEqual(self.role(entry=["WEB_APPLICATION_CREATE_BUILDER_ENTRY_POINT"]), "APPLICATION")
        self.assertEqual(self.role(output="WinExe"), "APPLICATION")
        self.assertEqual(self.role(signals=["SVC_FILE"]), "APPLICATION")
        self.assertEqual(self.role(output="Library"), "LIBRARY")
        self.assertEqual(self.role(fingerprinted=False), "UNKNOWN")
        self.assertEqual(self.role("nodejs_project"), "UNKNOWN")

    def test_test_project_is_not_an_application(self):
        """Microsoft.NET.Test.Sdk makes a test project's OutputType Exe."""
        self.assertEqual(self.role(output="Exe", packages=["Microsoft.NET.Test.Sdk", "xunit"]), "TEST")
        self.assertEqual(self.role(signals=["FACT_ATTRIBUTE"], entry=["MAIN_METHOD_ENTRY_POINT"]), "TEST")


class DetectionTestCase(unittest.TestCase):
    """Fixture repository rows inside one rolled-back transaction."""

    def setUp(self):
        self.connection = engine.connect()
        self.outer = self.connection.begin()
        self.db = Session(bind=self.connection, join_transaction_mode="create_savepoint")
        tag = uuid.uuid4().hex[:8]
        ensure_test_engagement(self.db)
        self.repo = models.Repository(
            engagement_id=TEST_ENGAGEMENT_ID, name=f"t-{tag}", root_folder_name=f"t-{tag}", slug=f"t-{tag}",
            local_path=f"C:/t-{tag}", local_path_normalised=f"c:/t-{tag}", source_type="local_path", ingest_status="scanned",
        )
        self.db.add(self.repo)
        self.db.flush()

    def tearDown(self):
        self.db.close()
        self.outer.rollback()
        self.connection.close()

    def add_project(self, relative_path, output_type="Library", framework_family="net", fingerprinted=True, project_sdk="Microsoft.NET.Sdk"):
        # Step 2 records a value for output type and SDK on every .NET project
        # (MSBuild's default when undeclared), so a fixture does too: a null
        # here means "unknown" and makes metadata conditions not_checked.
        project = models.Project(
            repository_id=self.repo.id, name=Path(relative_path).stem, relative_path=relative_path, extension=".csproj",
            structural_type="csharp_project", project_format="sdk_style", language="csharp",
            package_management_style="packagereference", parse_status="success",
            output_type=output_type, framework_family=framework_family, project_sdk=project_sdk,
        )
        self.db.add(project)
        self.db.flush()
        if fingerprinted:
            self.db.add(models.ProjectFingerprint(
                project_id=project.id, repository_id=self.repo.id, fingerprint_status="partial",
                scanner_version="test", analysis_capabilities={},
            ))
        return project

    def scan(self, registry_version):
        self.db.add(models.FingerprintScan(
            repository_id=self.repo.id, scan_status="partial", scanner_version="test",
            signal_registry_version=registry_version, semantic_analysis_enabled=False,
        ))

    def signal(self, name, project=None, source_path="Program.cs", value=None, category="ENTRY_POINT", type_="ENTRY_POINT", evidence=None):
        self.db.add(models.FingerprintSignal(
            project_id=project.id if project else None, repository_id=self.repo.id, signal_name=name,
            signal_category=category, signal_type=type_, value=value, source_type="SOURCE_CODE",
            source_path=source_path, evidence_kind="FILE", occurrence_count=1,
            evidence=evidence or [{"lineStart": 1, "lineEnd": 1}], extractor="test", extraction_confidence=1,
        ))

    def states(self):
        self.db.flush()
        detect_repository(self.db, self.repo)
        return {
            (o.project_id, o.item_id): o.detection_state
            for o in self.db.query(models.ItemOccurrence).filter_by(repository_id=self.repo.id)
        }


class DetectionTests(DetectionTestCase):
    def test_repository_level_manifest_counts_for_every_project(self):
        self.scan("1.5.0")
        api = self.add_project("src/Api/Api.csproj")
        worker = self.add_project("src/Worker/Worker.csproj")
        for project in (api, worker):
            self.signal("WEB_APPLICATION_CREATE_BUILDER_ENTRY_POINT", project, f"{project.relative_path}/../Program.cs")
        self.signal("OCP4_MANIFEST_FILE", None, "k8s/deployment.yaml", category="DEPLOYMENT_INDICATOR", type_="FILE_PRESENCE")

        states = self.states()
        for project in (api, worker):
            self.assertEqual(states[(project.id, "missing-ocp4-manifests")], "checked_absent")
            self.assertEqual(states[(project.id, "missing-dockerfile")], "found")

    def test_older_registry_is_not_checked_never_checked_absent(self):
        """Scanned under 1.3.0: DOCKERFILE_FILE (1.4.0) did not exist yet, so
        'no Dockerfile' cannot be concluded."""
        self.scan("1.3.0")
        api = self.add_project("src/Api/Api.csproj")
        self.signal("WEB_APPLICATION_CREATE_BUILDER_ENTRY_POINT", api)
        states = self.states()
        self.assertEqual(states[(api.id, "missing-dockerfile")], "not_checked")
        self.assertNotIn("checked_absent", {s for (p, i), s in states.items() if i == "missing-dockerfile"})

    def test_unfingerprinted_project_is_not_checked(self):
        """Step 3 never reached it: a rescan can fix that, so not_checked."""
        self.scan("1.5.0")
        project = self.add_project("src/Legacy/Legacy.csproj", output_type="Exe", fingerprinted=False)
        states = self.states()
        # Items matched on solution-discovery's metadata alone are checked without fingerprinting.
        metadata_only = {"ssis-package", "netstandard-class-library", "legacy-project-format", "packages-config"}
        signal_based = {s for (p, i), s in states.items() if p == project.id and i not in metadata_only}
        self.assertEqual(signal_based, {"not_checked"})

    def test_project_step3_skipped_as_out_of_scope_writes_no_signal_rows(self):
        """A .dcproj is never fingerprinted; not_checked would flag it for a
        rescan forever. Only metadata-only items (ssis-package) apply."""
        self.scan("1.5.0")
        compose = self.add_project("docker-compose.dcproj", fingerprinted=False)
        compose.structural_type, compose.extension = "docker_compose_project", ".dcproj"
        self.db.add(models.ProjectFingerprint(
            project_id=compose.id, repository_id=self.repo.id, fingerprint_status="skipped",
            scanner_version="test", analysis_capabilities={},
        ))
        states = self.states()
        self.assertEqual({i for (p, i) in states if p == compose.id}, {"ssis-package"})
        self.assertNotIn("not_checked", {s for (p, i), s in states.items() if p == compose.id})

    def test_role_exclusion_writes_no_row(self):
        self.scan("1.5.0")
        tests = self.add_project("tests/Unit/Unit.csproj", output_type="Exe")
        self.db.add(models.ProjectPackage(project_id=tests.id, package_name="xunit", declaration_source="packagereference"))
        self.signal("WEB_APPLICATION_CREATE_BUILDER_ENTRY_POINT", tests)
        states = self.states()
        # missing-dockerfile excludes TEST.
        self.assertNotIn((tests.id, "missing-dockerfile"), states)

    def test_occurrence_rows_and_rescan_replaces(self):
        self.scan("1.5.0")
        api = self.add_project("src/Api/Api.csproj")
        for path in ("src/Api/A.cs", "src/Api/B.cs"):
            self.signal("DATETIME_NOW_USAGE", api, path, value="System.DateTime.Now", category="SOURCE_CONSTRUCT", type_="API_INVOCATION")
        self.states()
        self.states()  # a second run replaces, never duplicates
        rows = self.db.query(models.ItemOccurrence).filter_by(repository_id=self.repo.id, item_id="datetime-now-usage").all()
        self.assertEqual(sorted(r.file_path for r in rows), ["src/Api/A.cs", "src/Api/B.cs"])
        self.assertTrue(all(r.detection_state == "found" and r.evidence for r in rows))


@unittest.skipUnless(STEP3_EXE.exists(), "step 3 binary not published")
class ClassicWebProjectsTests(DetectionTestCase):
    def test_the_inputs_get_each_classic_web_project_by_the_rule_legacy_project_format_skips_it_with(self):
        from app.steps.item_detection import classic_web_projects

        web = self.add_project("src/Web/Web.csproj")
        config = self.add_project("src/Site/Site.csproj")
        self.add_project("src/Lib/Lib.csproj")
        self.signal("SVC_FILE", web, source_path="src/Web/Catalog.svc")
        self.signal("SYSTEM_WEB_CONFIG", config, source_path="src/Site/Web.config")
        self.db.flush()
        self.assertEqual(classic_web_projects(self.db, self.repo.id),
                         {"src/Web/Web.csproj": "a .svc file of its own",
                          "src/Site/Site.csproj": "system.web in its web.config"})


class EndToEndNetTcpTests(DetectionTestCase):
    """The deferred test: a project hosting a NetTcp SERVICE while calling an
    HTTP client must not produce a wcf-nettcp-client occurrence — real step
    3 extraction, real step 6 detection."""

    SERVICE_NETTCP_CLIENT_HTTP = """<configuration>
  <system.serviceModel>
    <services><service name="Orders"><endpoint contract="IOrders" binding="netTcpBinding" /></service></services>
    <client><endpoint name="Ledger" contract="ILedger" binding="basicHttpBinding" address="https://ledger/svc" /></client>
  </system.serviceModel>
</configuration>
"""
    CLIENT_NETTCP = """<configuration>
  <system.serviceModel>
    <client><endpoint name="Ledger" contract="ILedger" binding="netTcpBinding" address="net.tcp://ledger/svc" /></client>
  </system.serviceModel>
</configuration>
"""

    def fingerprint_and_detect(self, web_config: str) -> dict:
        with tempfile.TemporaryDirectory(prefix="step6-e2e-") as tmp:
            root = Path(tmp) / "repo"
            (root / "Svc").mkdir(parents=True)
            (root / "Svc" / "Svc.csproj").write_text('<Project Sdk="Microsoft.NET.Sdk" />', encoding="utf-8")
            (root / "Svc" / "web.config").write_text(web_config, encoding="utf-8")
            inventory = Path(tmp) / "inventory.json"
            inventory.write_text(json.dumps({
                # Step 2's solution-project-inventory, snake_case as it writes it.
                "repository_id": str(self.repo.id), "repository_slug": self.repo.slug,
                "projects": [{"relative_path": "Svc/Svc.csproj", "parse_status": "success", "structural_type": "csharp_project"}],
            }), encoding="utf-8")
            out = Path(tmp) / "out"
            subprocess.run([str(STEP3_EXE), "--repo", str(root), "--inventory", str(inventory), "--out", str(out)],
                           check=True, capture_output=True, timeout=300)
            artifact = json.loads((out / "application-fingerprint.json").read_text(encoding="utf-8"))

        project = self.add_project("Svc/Svc.csproj")
        self.scan(artifact["signalRegistryVersion"])
        (fp,) = [p for p in artifact["projects"] if p["projectPath"] == "Svc/Svc.csproj"]
        for s in fp["signals"]:
            self.db.add(models.FingerprintSignal(
                project_id=project.id, repository_id=self.repo.id, signal_name=s["name"], signal_category=s["category"],
                signal_type=s["type"], value=s["value"], source_type=s["sourceType"], source_path=s["sourcePath"],
                evidence_kind=s["evidenceKind"], occurrence_count=s["occurrenceCount"], evidence=s["evidence"],
                extractor=s["extractor"], extraction_confidence=s["extractionConfidence"],
            ))
        return self.states(), project

    def test_nettcp_service_with_http_client_does_not_match(self):
        states, project = self.fingerprint_and_detect(self.SERVICE_NETTCP_CLIENT_HTTP)
        self.assertEqual(states[(project.id, "wcf-nettcp-client")], "checked_absent")

    def test_nettcp_client_matches(self):
        states, project = self.fingerprint_and_detect(self.CLIENT_NETTCP)
        self.assertEqual(states[(project.id, "wcf-nettcp-client")], "found")


class AttributeTests(unittest.TestCase):
    """28-ITEM Part R: an application-scope item's attribute (wcf-service's
    hosting) is recorded as the occurrence's value."""

    def test_an_attribute_is_the_found_occurrences_value(self):
        from types import SimpleNamespace

        from app.items.detection import referenced_signal_names, validate_detection
        from app.steps.item_detection import _detect

        detection, _ = validate_detection("application", {
            "match": {"any": [{"id": "svc", "signal": {"name": "EXPOSES_WCF_SERVICE"}}]},
            "attribute": {"signal": "WCF_SERVICE_HOSTING", "label": "hosting"},
        }, {})
        item = SimpleNamespace(id="t", scope="application", detection=detection)

        def row(value):
            return {"signal_category": "HOSTING_INDICATOR", "signal_type": "ENTRY_POINT", "value": value, "source_type": "SOURCE_CODE",
                    "source_path": "x.cs", "occurrence_count": 1, "extraction_confidence": 1.0, "evidence": [], "repository_level": False}

        visible = {"EXPOSES_WCF_SERVICE": [row("IAccountService")],
                   "WCF_SERVICE_HOSTING": [row("ServiceHost in src/Host/Host.csproj"), row("IIS .svc in src/Hosting.Iis (no project file)"),
                                           row("ServiceHost in src/Host/Host.csproj")]}
        state, _reason, rows = _detect(item, referenced_signal_names(detection), True, "9.9.9", {}, visible, {})
        self.assertEqual((state, rows[0]["value"]),
                         ("found", "hosting: IIS .svc in src/Hosting.Iis (no project file); ServiceHost in src/Host/Host.csproj"))

    def test_signals_of_an_analyzer_that_could_not_run_say_so_and_how_to_fix_it(self):
        from types import SimpleNamespace

        from app.items.detection import referenced_signal_names, validate_detection
        from app.steps.item_detection import _detect
        from app.techstacks.applicability import NEVER_SEEN

        detection, _ = validate_detection("application", {"match": {"all": [{"id": "c", "signal": {"name": "EXPOSES_WCF_SERVICE"}}]}}, {})
        item = SimpleNamespace(id="t", scope="application", detection=detection)
        state, reason, _rows = _detect(item, referenced_signal_names(detection), True, "1.0.0",
                                       {"EXPOSES_WCF_SERVICE": NEVER_SEEN}, {}, {})
        self.assertEqual(state, "not_checked")
        self.assertIn("analyzer could not run", reason)
        self.assertIn("npm ci in techstacks/npm/analyzer", reason)
        self.assertNotIn("predates", reason)

    def test_an_attribute_is_refused_on_an_occurrence_item(self):
        from fastapi import HTTPException

        from app.items.detection import validate_detection

        with self.assertRaises(HTTPException):
            validate_detection("occurrence", {
                "match": {"all": [{"id": "p", "signal": {"name": "WINDOWS_PATH_LITERAL"}}]},
                "occurrence_source": {"signal": "WINDOWS_PATH_LITERAL"},
                "attribute": {"signal": "WCF_SERVICE_HOSTING", "label": "hosting"},
            }, {})


if __name__ == "__main__":
    unittest.main()
