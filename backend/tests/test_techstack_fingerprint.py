"""The npm tech stack's fingerprint (techstacks/npm/fingerprint.py), against the database: its signals and per project
fingerprints are written under its own extractors, replaced on a rerun, and never touch a .NET row.

Runs in this test run's own schema (tests/__init__.py). Uses the real TypeScript analyzer when Node and the `typescript`
package are available (the analyzer folder's own install, or the frontend's), and the facts-only path otherwise.
"""
import importlib.util
import json
import shutil
import tempfile
import unittest
import uuid
from pathlib import Path

from sqlalchemy import text

from app import models
from app.config import settings
from app.db import SessionLocal
from tests.support import TEST_ENGAGEMENT_ID, CommittedTestEngagement

PLATFORM = Path(settings.platform_root)
PACK = PLATFORM / "techstacks" / "npm"
spec = importlib.util.spec_from_file_location("npm_pack_fingerprint", PACK / "fingerprint.py")
fingerprint = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fingerprint)

OWN = PACK / "analyzer" / "node_modules"
FRONTEND = PLATFORM / "frontend" / "node_modules"
HAS_TYPESCRIPT = shutil.which("node") is not None and ((OWN / "typescript").is_dir() or (FRONTEND / "typescript").is_dir())
ENV = {} if (OWN / "typescript").is_dir() else {"NODE_PATH": str(FRONTEND)}

CLASS_COMPONENT = ("import React from 'react'\nexport class Counter extends React.Component {\n"
                   "  componentWillMount() {}\n  render() { return null }\n}\n")


class NpmFingerprint(unittest.TestCase):
    def setUp(self):
        self.db = SessionLocal()
        self.engagement = CommittedTestEngagement(self.db)
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / "shop"
        (self.root / "web" / "src").mkdir(parents=True)
        (self.root / "web" / "package.json").write_text(json.dumps({
            "name": "shop-web", "dependencies": {"react": "16.14.0", "react-scripts": "4.0.3"},
            "devDependencies": {"enzyme": "3.11.0"}}), encoding="utf-8")
        (self.root / "web" / "src" / "Counter.jsx").write_text(CLASS_COMPONENT, encoding="utf-8")
        tag = uuid.uuid4().hex[:6]
        self.repo = models.Repository(engagement_id=TEST_ENGAGEMENT_ID, name=f"Shop {tag}", slug=f"shop-{tag}",
                                      source_type="local_path", local_path=str(self.root),
                                      local_path_normalised=str(self.root).lower(), root_folder_name="shop",
                                      ingest_status="scanned")
        self.db.add(self.repo)
        self.db.flush()
        self.npm_project = self.add_project("web/package.json", tech_stack_id="npm", language="javascript",
                                            extension=".json", style="npm")
        self.net_project = self.add_project("src/Api/Api.csproj", tech_stack_id=None, language="csharp",
                                            extension=".csproj", style="packagereference")
        self.db.add(models.ProjectFingerprint(
            project_id=self.net_project.id, repository_id=self.repo.id, fingerprint_status="complete",
            scanner_version="dotnet-test", analysis_capabilities={}))
        self.db.add(models.FingerprintSignal(
            project_id=self.net_project.id, repository_id=self.repo.id, signal_name="DOCKERFILE_FILE",
            signal_category="FILE_INDICATOR", signal_type="FILE_PRESENCE", source_type="FILE_STRUCTURE",
            source_path="Dockerfile", evidence_kind="FILE", occurrence_count=1, evidence=[], extractor="FileIndicatorExtractor",
            extraction_confidence=1))
        self.db.commit()

    def tearDown(self):
        self.db.rollback()
        for table in ("fingerprint_signals", "project_fingerprints", "projects"):
            self.db.execute(text(f"delete from {table} where repository_id = :r"), {"r": self.repo.id})
        self.db.execute(text("delete from repositories where id = :r"), {"r": self.repo.id})
        self.db.commit()
        self.engagement.remove()
        self.db.close()

    def add_project(self, path, tech_stack_id, language, extension, style):
        project = models.Project(
            repository_id=self.repo.id, name=Path(path).stem, relative_path=path, extension=extension,
            structural_type="npm_package" if tech_stack_id else "csharp_project", project_format="unknown",
            language=language, package_management_style=style, parse_status="success", tech_stack_id=tech_stack_id)
        self.db.add(project)
        self.db.flush()
        return project

    def run_fingerprint(self, env=None):
        done = fingerprint.run(settings.database_url, str(self.repo.id), None, analyzer_env=env if env is not None else ENV)
        self.db.rollback()
        return done

    def npm_signals(self):
        return sorted((s.signal_name, s.value, s.source_path, s.extractor) for s in self.db.query(models.FingerprintSignal)
                      .filter(models.FingerprintSignal.project_id == self.npm_project.id))

    @unittest.skipUnless(HAS_TYPESCRIPT, "Node.js and the typescript package are needed")
    def test_signals_and_a_fingerprint_row_are_written_under_the_npm_extractors(self):
        done = self.run_fingerprint()
        self.assertEqual((done["projects"], done["warnings"]), (1, []))
        self.assertEqual(self.npm_signals(), [
            ("REACT_CLASS_COMPONENT", "Counter", "web/src/Counter.jsx", "ReactCodeExtractor"),
            ("REACT_CRA_SCRIPTS", "4.0.3", "web/package.json", "NpmProjectExtractor"),
            ("REACT_JAVASCRIPT_PROJECT", "javascript", "web/package.json", "NpmProjectExtractor"),
            ("REACT_LEGACY_LIFECYCLE", "componentWillMount", "web/src/Counter.jsx", "ReactCodeExtractor"),
            # A repository moves from Windows to Linux unless it says otherwise, and the project has no Dockerfile.
            ("REACT_LINUX_DEPLOYMENT", "dockerfile-missing", "web/package.json", "NpmProjectExtractor"),
            ("REACT_NPM_PACKAGE_DEPRECATED", "enzyme", "web/package.json", "NpmProjectExtractor"),
            ("REACT_NPM_PACKAGE_DEPRECATED", "react-scripts", "web/package.json", "NpmProjectExtractor"),
            ("REACT_VERSION", "16.14.0", "web/package.json", "NpmProjectExtractor"),
        ])
        fingerprint_row = self.db.get(models.ProjectFingerprint, self.npm_project.id)
        self.assertEqual((fingerprint_row.fingerprint_status, fingerprint_row.signal_count, fingerprint_row.scanner_version),
                         ("complete", 8, "npm-1.0.0"))
        self.assertTrue(fingerprint_row.analysis_capabilities["typescriptCompilerApi"])

    @unittest.skipUnless(HAS_TYPESCRIPT, "Node.js and the typescript package are needed")
    def test_a_rerun_replaces_its_rows_and_never_touches_a_dotnet_row(self):
        self.run_fingerprint()
        before = self.npm_signals()
        self.run_fingerprint()
        self.assertEqual(self.npm_signals(), before)
        dotnet = self.db.query(models.FingerprintSignal).filter_by(project_id=self.net_project.id).all()
        self.assertEqual([(s.signal_name, s.extractor) for s in dotnet], [("DOCKERFILE_FILE", "FileIndicatorExtractor")])
        net_fingerprint = self.db.get(models.ProjectFingerprint, self.net_project.id)
        self.assertEqual((net_fingerprint.fingerprint_status, net_fingerprint.scanner_version), ("complete", "dotnet-test"))

    def test_without_the_analyzer_the_facts_are_still_written_and_the_project_is_partial(self):
        if (OWN / "typescript").is_dir():
            self.skipTest("typescript is installed for the analyzer, so it cannot be missing here")
        done = self.run_fingerprint(env={"NODE_PATH": ""})
        self.assertEqual(len(done["warnings"]), 1)
        self.assertIn("React code constructs were not checked", done["warnings"][0])
        names = {name for name, _v, _p, _e in self.npm_signals()}
        self.assertEqual(names, {"REACT_CRA_SCRIPTS", "REACT_JAVASCRIPT_PROJECT", "REACT_LINUX_DEPLOYMENT",
                                 "REACT_NPM_PACKAGE_DEPRECATED", "REACT_VERSION"})
        self.assertEqual(self.db.get(models.ProjectFingerprint, self.npm_project.id).fingerprint_status, "partial")

    def test_a_repository_that_is_not_there_is_an_error_not_a_silent_success(self):
        with self.assertRaises(ValueError):
            fingerprint.run(settings.database_url, str(uuid.uuid4()))


if __name__ == "__main__":
    unittest.main()
