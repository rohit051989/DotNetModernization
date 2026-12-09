"""The npm tech stack's dependency assessment written to the database (techstacks/npm/dependency.py): its rows replace only
the npm projects' own, never touch a .NET row, and a registry that cannot be reached gives `unknown`, never `current`.

Runs in this test run's own schema (tests/__init__.py). The registry is a small local server named by the repository's
.npmrc, the way a real configured registry would be; nothing reaches the network.
"""
import http.server
import importlib.util
import json
import tempfile
import threading
import unittest
import uuid
from pathlib import Path

from sqlalchemy import text

from app import models
from app.config import settings
from app.db import SessionLocal
from tests.support import TEST_ENGAGEMENT_ID, CommittedTestEngagement

PACK = Path(settings.platform_root) / "techstacks" / "npm"
spec = importlib.util.spec_from_file_location("npm_pack_dependency", PACK / "dependency.py")
dependency = importlib.util.module_from_spec(spec)
spec.loader.exec_module(dependency)

DOCUMENTS = {
    "/react": {"dist-tags": {"latest": "18.2.0"}, "versions": {"16.14.0": {}, "18.2.0": {}}},
    "/node-sass": {"dist-tags": {"latest": "9.0.0"}, "versions": {"7.0.0": {"deprecated": "no longer supported"}, "9.0.0": {}}},
    "/lodash": {"dist-tags": {"latest": "4.17.21"}, "versions": {"4.17.21": {}}},
}


class FakeRegistry(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        body = DOCUMENTS.get(self.path)
        self.send_response(200 if body else 404)
        self.end_headers()
        self.wfile.write(json.dumps(body or {}).encode("utf-8"))

    def log_message(self, *args):
        pass


class NpmDependency(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = http.server.HTTPServer(("127.0.0.1", 0), FakeRegistry)
        cls.url = f"http://127.0.0.1:{cls.server.server_address[1]}/"
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self):
        self.db = SessionLocal()
        self.engagement = CommittedTestEngagement(self.db)
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = Path(self.tmp.name) / "home"
        self.home.mkdir()
        self.root = Path(self.tmp.name) / "shop"
        (self.root / "web").mkdir(parents=True)
        (self.root / ".npmrc").write_text(f"registry={self.url}\n", encoding="utf-8")
        (self.root / "web" / "package.json").write_text(json.dumps({
            "name": "shop-web", "dependencies": {"react": "^16.14.0", "lodash": "4.17.21"},
            "devDependencies": {"node-sass": "7.0.0", "request": "2.88.2"}}), encoding="utf-8")
        (self.root / "web" / "package-lock.json").write_text(json.dumps({"lockfileVersion": 3, "packages": {
            "": {}, "node_modules/react": {"version": "16.14.0"}, "node_modules/lodash": {"version": "4.17.21"},
            "node_modules/node-sass": {"version": "7.0.0"}, "node_modules/request": {"version": "2.88.2"}}}), encoding="utf-8")
        tag = uuid.uuid4().hex[:6]
        self.repo = models.Repository(engagement_id=TEST_ENGAGEMENT_ID, name=f"Shop {tag}", slug=f"shop-{tag}",
                                      source_type="local_path", local_path=str(self.root),
                                      local_path_normalised=str(self.root).lower(), root_folder_name="shop",
                                      ingest_status="scanned")
        self.db.add(self.repo)
        self.db.flush()
        self.npm_project = self.add_project("web/package.json", "npm", "javascript", ".json", "npm")
        self.net_project = self.add_project("src/Api/Api.csproj", None, "csharp", ".csproj", "packagereference")
        self.db.add(models.PackageAssessment(
            id="dotnet-" + tag, repository_id=self.repo.id, project_id=self.net_project.id, package_id="Serilog",
            outcome="upgrade_safe", confidence=0.9, feed_source="client_feed"))
        self.db.commit()

    def tearDown(self):
        self.db.rollback()
        for table in ("package_assessments", "project_packages", "projects"):
            col = "repository_id" if table != "project_packages" else None
            if col:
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

    def run_dependency(self):
        done = dependency.run(settings.database_url, str(self.repo.id), None, environ={}, home=self.home)
        self.db.rollback()
        return done

    def assessments(self):
        return {a.package_id: a for a in self.db.query(models.PackageAssessment).filter_by(
            repository_id=self.repo.id, tech_stack_id="npm")}

    def test_each_direct_package_is_assessed_against_the_configured_registry(self):
        done = self.run_dependency()
        rows = self.assessments()
        self.assertEqual((done["projects"], done["assessments"], sorted(rows)), (1, 4, ["lodash", "node-sass", "react", "request"]))
        react = rows["react"]
        self.assertEqual((react.outcome, react.current_version, react.recommended_version, react.latest_public_version,
                          react.feed_source, react.classification_method, react.package_kind),
                         ("upgrade_breaking", "16.14.0", "18.2.0", "18.2.0", "npm_registry", "semver_heuristic", "runtime"))
        self.assertEqual(react.feed_url, self.url.rstrip("/"))
        self.assertEqual((rows["lodash"].outcome, rows["lodash"].recommended_version), ("current", None))
        sass = rows["node-sass"]
        self.assertEqual((sass.deprecated, sass.deprecation_scope, sass.deprecation_replacement, sass.package_kind),
                         (True, "version", "sass", "build"))

    def test_the_lock_files_installed_versions_are_recorded_as_lockfile_packages(self):
        self.run_dependency()
        rows = sorted((p.package_name, p.version_raw, p.declaration_source, p.tech_stack_id) for p in
                      self.db.query(models.ProjectPackage).filter_by(project_id=self.npm_project.id)
                      if p.declaration_source == "lockfile")
        self.assertEqual(rows, [("lodash", "4.17.21", "lockfile", "npm"), ("node-sass", "7.0.0", "lockfile", "npm"),
                                ("react", "16.14.0", "lockfile", "npm"), ("request", "2.88.2", "lockfile", "npm")])

    def test_a_rerun_replaces_its_rows_and_never_touches_a_dotnet_row(self):
        self.run_dependency()
        first = {k: v.id for k, v in self.assessments().items()}
        self.run_dependency()
        self.assertEqual({k: v.id for k, v in self.assessments().items()}, first)
        net = self.db.query(models.PackageAssessment).filter_by(project_id=self.net_project.id).all()
        self.assertEqual([(a.package_id, a.outcome, a.feed_source, a.tech_stack_id) for a in net],
                         [("Serilog", "upgrade_safe", "client_feed", None)])

    def test_an_unreachable_registry_gives_unknown_with_the_reason_never_current(self):
        (self.root / ".npmrc").write_text("registry=http://127.0.0.1:1/\n", encoding="utf-8")
        done = self.run_dependency()
        rows = self.assessments()
        self.assertEqual({r.outcome for r in rows.values()}, {"unknown"})
        self.assertIn("could not be asked", rows["react"].outcome_reason)
        self.assertTrue(done["warnings"])
        self.assertTrue(rows["request"].deprecated)  # the shipped list still knows it

    def test_without_a_lock_file_the_declared_range_is_used_and_said_so(self):
        (self.root / "web" / "package-lock.json").unlink()
        done = self.run_dependency()
        react = self.assessments()["react"]
        self.assertEqual(react.current_version, "16.14.0")
        self.assertIn("the range declared in package.json", react.outcome_reason)
        self.assertTrue(any("no lock file" in w for w in done["warnings"]))

    def test_a_repository_that_is_not_there_is_an_error(self):
        with self.assertRaises(ValueError):
            dependency.run(settings.database_url, str(uuid.uuid4()), None, environ={}, home=self.home)


if __name__ == "__main__":
    unittest.main()
