"""React items detected on npm projects through their bindings (steps/item_detection.py, techstacks/applicability.py;
docs/DATA-MODEL-MULTI-TECH-STACK.html, section 4).

Runs in this test run's own schema (tests/__init__.py), inside a rolled-back transaction. The npm stack is switched on
for the test, its extractors are made implemented, and two items get bindings through the catalog import.
"""
import copy
from unittest import mock

from app import models
from app.config import settings
from app.items import catalog_export, readiness
from app.steps.item_detection import detect_repository
from app.techstacks import registry as stack_registry
from tests.test_item_detection import DetectionTestCase

CLASSES = "react-test-class-components"   # occurrence scope: needs ReactCodeExtractor's signal
VERSIONED = "react-test-old-version"      # application scope: needs NpmProjectExtractor's signal


def match(signal):
    return {"all": [{"id": "x", "signal": {"name": signal}}], "any": [], "atLeast": [], "none": [], "metadata": []}


def document(item_id, scope, signal, extractor, **extra):
    detection = {"match": match(signal)}
    if scope == "occurrence":
        detection["occurrence_source"] = {"signal": signal, "group_by": "source_path"}
    resolution = f"{item_id}-fix"
    return {
        "id": item_id, "name": item_id, "description": "t", "scope": scope, "category": "framework",
        "detection": detection, "excluded_roles": [], "owner_team": None, "status": "active", "deleted": False,
        "resolutions": [{"id": resolution, "name": "Fix", "description": "d", "target_description": "t",
                         "consumer_impact": "low", "effort": "low", "is_default": True, "linux_compatible": True,
                         "container_ready": True, "notes": None, "status": "active", "deleted": False, "derivations": []}],
        "tech_stacks": {"npm": {
            "detection": copy.deepcopy(detection), "status": "active", "deleted": False,
            "variants": {resolution: {"is_default": True, "linux_compatible": True, "container_ready": True,
                                      "status": "active", "deleted": False}},
            "signal_support": {signal: {"extractor_name": extractor, "introduced_in_version": "1.0.0"}}, **extra}},
    }


class ReactDetection(DetectionTestCase):
    def setUp(self):
        super().setUp()
        stack_registry.reset_registry()
        patcher = mock.patch.object(settings, "enabled_tech_stacks", "npm")
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(stack_registry.reset_registry)
        files = {f"{d['id']}.yaml": catalog_export.render(d) for d in (
            document(CLASSES, "occurrence", "REACT_CLASS_COMPONENT", "ReactCodeExtractor"),
            document(VERSIONED, "application", "REACT_VERSION", "NpmProjectExtractor"))}
        catalog_export.import_files(self.db, files)
        for name in ("ReactCodeExtractor", "NpmProjectExtractor"):
            self.db.get(models.Extractor, name).status = "implemented"
        readiness.refresh_readiness(self.db)
        self.scan("1.17.0")  # the repository's .NET scan

    def add_npm_project(self, path="web/package.json", fingerprint="complete", analyzer=True):
        project = models.Project(
            repository_id=self.repo.id, name="web", relative_path=path, extension=".json", structural_type="npm_package",
            project_format="unknown", language="javascript", package_management_style="npm", parse_status="success",
            framework_family="react", framework_version="16.14.0", tech_stack_id="npm")
        self.db.add(project)
        self.db.flush()
        if fingerprint:
            self.db.add(models.ProjectFingerprint(
                project_id=project.id, repository_id=self.repo.id, fingerprint_status=fingerprint, scanner_version="npm-1.0.0",
                analysis_capabilities={"packageJson": True, "typescriptCompilerApi": analyzer}))
        return project

    def npm_signal(self, project, name, source_path, value, extractor):
        self.db.add(models.FingerprintSignal(
            project_id=project.id, repository_id=self.repo.id, signal_name=name, signal_category="SOURCE_CONSTRUCT",
            signal_type="BASE_CLASS", value=value, source_type="SOURCE_CODE", source_path=source_path,
            evidence_kind="FILE", occurrence_count=1, evidence=[{"lineStart": 2, "lineEnd": 9}], extractor=extractor,
            extraction_confidence=1))

    def result(self):
        self.db.flush()
        artifact = detect_repository(self.db, self.repo)
        rows = self.db.query(models.ItemOccurrence).filter_by(repository_id=self.repo.id)
        return artifact, sorted((o.project_id, o.item_id, o.detection_state, o.file_path) for o in rows)

    def test_the_bindings_are_ready_once_the_extractors_ship(self):
        for item_id in (CLASSES, VERSIONED):
            self.assertEqual(self.db.get(models.ItemTechStackBinding, (item_id, "npm")).state, "ready")

    def test_a_class_component_is_found_at_its_file_and_the_other_item_is_checked_absent(self):
        project = self.add_npm_project()
        self.npm_signal(project, "REACT_CLASS_COMPONENT", "web/src/Counter.jsx", "Counter", "ReactCodeExtractor")
        _artifact, rows = self.result()
        self.assertIn((project.id, CLASSES, "found", "web/src/Counter.jsx"), rows)
        self.assertIn((project.id, VERSIONED, "checked_absent", None), rows)

    def test_an_item_for_another_stack_is_never_evaluated_on_a_dotnet_project_and_vice_versa(self):
        dotnet = self.add_project("src/Api/Api.csproj")
        self.add_npm_project()
        _artifact, rows = self.result()
        self.assertNotIn(dotnet.id, [pid for pid, item, _s, _f in rows if item in (CLASSES, VERSIONED)])

    def test_without_the_analyzer_the_code_signals_were_not_looked_for_so_the_item_is_not_checked(self):
        project = self.add_npm_project(fingerprint="partial", analyzer=False)
        _artifact, rows = self.result()
        self.assertIn((project.id, CLASSES, "not_checked", None), rows)  # never checked_absent on code never read
        self.assertIn((project.id, VERSIONED, "checked_absent", None), rows)  # package.json facts were read

    def test_a_project_that_was_never_fingerprinted_is_not_checked(self):
        project = self.add_npm_project(fingerprint=None)
        _artifact, rows = self.result()
        self.assertEqual({s for pid, _i, s, _f in rows if pid == project.id}, {"not_checked"})

    def test_with_the_switch_off_an_npm_project_is_not_evaluated_at_all(self):
        project = self.add_npm_project()
        with mock.patch.object(settings, "enabled_tech_stacks", ""):
            stack_registry.reset_registry()
            _artifact, rows = self.result()
        self.assertEqual([r for r in rows if r[0] == project.id], [])

    def test_an_item_whose_binding_is_not_ready_is_inert(self):
        project = self.add_npm_project()
        self.db.get(models.Extractor, "ReactCodeExtractor").status = "planned"
        readiness.refresh_readiness(self.db)
        _artifact, rows = self.result()
        self.assertNotIn(CLASSES, [item for pid, item, _s, _f in rows if pid == project.id])

    def test_the_artifact_names_the_tech_stack_of_each_npm_result(self):
        project = self.add_npm_project()
        artifact, _rows = self.result()
        entry = next(p for p in artifact["projects"] if p["projectId"] == str(project.id))
        self.assertEqual(({i["techStack"] for i in entry["items"]}, entry["role"]), ({"npm"}, "APPLICATION"))
