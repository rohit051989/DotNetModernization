"""Projects of another tech stack (npm) in the `projects` table, and the .NET code that must never see them.

Two kinds of test: a static guard that every enumeration of `projects` in the backend is limited to .NET projects
(app.techstacks.filters), and a database test that runs the real discovery step on a repository with a .NET project and
a React project. Runs in this test run's own schema (tests/__init__.py).
"""
import importlib.util
import os
import re
import sys
import tempfile
import unittest
import uuid
from pathlib import Path
from unittest import mock

from sqlalchemy import text

from app import models
from app.config import settings
from app.db import SessionLocal
from app.scope import service as scope_service
from app.structure import service as structure_service
from tests.support import TEST_ENGAGEMENT_ID, CommittedTestEngagement

APP = Path(__file__).resolve().parents[1] / "app"
STEP = Path(__file__).resolve().parents[2] / "steps" / "step-002-solution-discovery"

# Where `projects` is named but nothing is enumerated for .NET: the repository's hard delete removes every project.
NOT_AN_ENUMERATION = {"deletion/service.py"}


# Readers of item_occurrences that join projects and are meant to see every tech stack, or are limited to .NET by what
# they select (an item id or a project id that only .NET produces). Anything else that joins projects must say
# tech_stack_id, so a React occurrence never reaches a .NET conversion or compatibility view.
OCCURRENCE_READERS_OF_ANY_STACK = {
    "conversion/planner.py": "selects package-* items only, which only the .NET dependency step produces",
    "hierarchy/service.py": "by a hierarchy project id or package-* items: the .NET dependency hierarchy",
    "routers/impact.py": "pairs (item, project) it then looks up among a .NET repository's own occurrences",
    "items/coupling.py": "joins occurrences by the project ids of integration edges, which are .NET projects",
}


def _limited(window: str) -> bool:
    """The window names its stacks: a tech_stack_id condition of its own, a constant named after it (SCOPED_TECH_STACK_ID),
    or app.techstacks.filters.dotnet_sql()."""
    return "tech_stack_id" in window.lower() or "dotnet_sql(" in window


class EveryOccurrenceReaderIsLimitedToDotnet(unittest.TestCase):
    def test_every_reader_that_joins_occurrences_to_projects_says_which_stacks(self):
        problems = []
        for path in sorted(APP.rglob("*.py")):
            relative = path.relative_to(APP).as_posix()
            if relative in OCCURRENCE_READERS_OF_ANY_STACK or relative == "models.py" or relative.startswith("techstacks/"):
                continue
            lines = path.read_text(encoding="utf-8").split("\n")
            for number, line in enumerate(lines):
                if not re.search(r"\bitem_occurrences\b", line):
                    continue
                window = "\n".join(lines[number:number + 8])
                if re.search(r"\bjoin projects\b", window, re.IGNORECASE) and not _limited(window):
                    problems.append(f"{relative}:{number + 1}: item_occurrences joined to projects without a tech_stack_id condition")
        self.assertEqual(problems, [], "a reader of occurrences that joins projects must be limited to .NET "
                                       "(or be listed in OCCURRENCE_READERS_OF_ANY_STACK with its reason)")


class EveryAssessmentReaderIsLimitedToDotnet(unittest.TestCase):
    """package_assessments holds the rows of every tech stack. An npm row says `upgrade_breaking` for a major release of a
    React library: read by the .NET planner it would become a work item of a .NET conversion. Every reader says which
    stacks it wants."""

    def test_every_reader_of_package_assessments_asks_for_dotnet_only(self):
        problems = []
        for path in sorted(APP.rglob("*.py")):
            relative = path.relative_to(APP).as_posix()
            if relative in ("models.py", "seed/reset_demo.py", "estate/analysis.py") or relative.startswith("techstacks/"):
                continue
            lines = path.read_text(encoding="utf-8").split("\n")
            for number, line in enumerate(lines):
                if re.search(r"\bfrom package_assessments\b", line, re.IGNORECASE) or re.search(
                        r"query\(models\.PackageAssessment\)", line):
                    window = "\n".join(lines[number:number + 6])
                    if not _limited(window):
                        problems.append(f"{relative}:{number + 1}: package_assessments read without a tech_stack_id condition")
        self.assertEqual(problems, [], "a reader of package assessments must be limited to .NET "
                                       "(tech_stack_id IS NULL OR 'dotnet'); a stack's own code asks for its own")


class EveryReaderIsLimitedToDotnet(unittest.TestCase):
    def test_every_enumeration_of_projects_asks_for_dotnet_only(self):
        problems = []
        for path in sorted(APP.rglob("*.py")):
            relative = path.relative_to(APP).as_posix()
            if relative in NOT_AN_ENUMERATION or relative.startswith("techstacks/") or relative == "models.py":
                continue
            lines = path.read_text(encoding="utf-8").split("\n")
            for number, line in enumerate(lines):
                window = "\n".join(lines[number:number + 3])
                if re.search(r"\bFROM projects\b", line) and not _limited(window):
                    problems.append(f"{relative}:{number + 1}: FROM projects without a tech_stack_id condition")
                # A lookup by project id (ids that came from a child row) is not an enumeration; listing a repository's
                # projects is.
                # Packages are child rows of a project: a reader that reaches them through their project must keep to .NET.
                if re.search(r"\b(FROM|JOIN) project_packages\b", line) and not _limited("\n".join(
                        lines[number:number + 5])):
                    problems.append(f"{relative}:{number + 1}: project_packages without a tech_stack_id condition")
                if re.search(r"query\(models\.ProjectPackage\)\.join\(models\.Project\)", line) and "dotnet_only" not in line:
                    problems.append(f"{relative}:{number + 1}: ProjectPackage joined to Project without dotnet_only")
                if (re.search(r"query\(models\.Project\)", line) and "Project.repository_id" in window
                        and "dotnet_only" not in line and "dotnet_only" not in window and not _limited(window)):
                    problems.append(f"{relative}:{number + 1}: query(models.Project) without dotnet_only")
        self.assertEqual(problems, [], "a reader of `projects` must be limited to .NET projects "
                                       "(app.techstacks.filters); a stack's own code asks for its own")


def load_step_main():
    sys.path.insert(0, str(STEP))
    try:
        spec = importlib.util.spec_from_file_location("solution_discovery_main", STEP / "main.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module
    finally:
        sys.path.remove(str(STEP))


class OtherStackProjectsInTheDatabase(unittest.TestCase):
    def setUp(self):
        self.db = SessionLocal()
        self.engagement = CommittedTestEngagement(self.db)
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / "shop"
        (self.root / "src" / "App").mkdir(parents=True)
        (self.root / "src" / "App" / "App.csproj").write_text(
            '<Project Sdk="Microsoft.NET.Sdk"><PropertyGroup><TargetFramework>net8.0</TargetFramework>'
            "</PropertyGroup></Project>", encoding="utf-8")
        (self.root / "web").mkdir()
        self.package_json = self.root / "web" / "package.json"
        self.package_json.write_text('{"name": "shop-web", "dependencies": {"react": "17.0.2"}, '
                                     '"devDependencies": {"react": "17.0.2", "enzyme": "3.11.0"}}', encoding="utf-8")
        tag = uuid.uuid4().hex[:6]
        self.repo = models.Repository(engagement_id=TEST_ENGAGEMENT_ID, name=f"Shop {tag}", slug=f"shop-{tag}",
                                      source_type="local_path", local_path=str(self.root),
                                      local_path_normalised=str(self.root).lower(), root_folder_name="shop",
                                      ingest_status="scanned")
        self.db.add(self.repo)
        self.db.commit()
        self.step = load_step_main()

    def tearDown(self):
        self.db.rollback()
        self.db.execute(text("delete from repository_structure where repository_id = :r"), {"r": self.repo.id})
        self.db.execute(text("delete from repository_artifacts where repository_id = :r"), {"r": self.repo.id})
        self.db.execute(text("delete from projects where repository_id = :r"), {"r": self.repo.id})
        self.db.execute(text("delete from repositories where id = :r"), {"r": self.repo.id})
        self.db.commit()
        self.engagement.remove()
        self.db.close()

    def scan(self, enabled: str):
        inventory = Path(self.tmp.name) / "repository-inventory.json"
        inventory.write_text('{"local_path": %s, "slug": "s"}' % __import__("json").dumps(str(self.root)), encoding="utf-8")
        context = {
            "envelope_version": "1.0", "step_name": "solution-discovery", "step_version": "2.2.0",
            "job_name": "phase0-repository-discovery", "job_execution_id": str(uuid.uuid4()),
            "step_execution_id": None,
            "parameters": {"engagement_id": TEST_ENGAGEMENT_ID, "repository_id": str(self.repo.id)},
            "inputs": {"repository-inventory": {"artifact_type": "repository-inventory", "artifact_version": "1.1.0",
                                                "uri": inventory.as_uri(), "checksum": "sha256:0"}},
            "working_dir": str(Path(self.tmp.name) / "work"), "output_dir": str(Path(self.tmp.name) / "out"),
            "database_url": settings.database_url,
        }
        with mock.patch.dict(os.environ, {"ENABLED_TECH_STACKS": enabled}):
            result = self.step.run(context)
        self.assertEqual(result["exit_status"], "COMPLETED", result)
        self.db.rollback()

    def rows(self):
        return {(r.relative_path): r for r in self.db.query(models.Project).filter_by(repository_id=self.repo.id)}

    def react_only(self):
        """The fixture without its .NET project: a React repository (one tech stack per repository)."""
        (self.root / "src" / "App" / "App.csproj").unlink()

    def test_a_repository_with_dotnet_and_react_projects_keeps_only_the_dotnet_ones(self):
        self.scan("npm")
        rows = self.rows()
        self.assertEqual(sorted(rows), ["src/App/App.csproj"])
        self.assertIsNone(rows["src/App/App.csproj"].tech_stack_id)  # the .NET row is exactly as it was
        self.assertEqual(self.packages(), [])
        self.assertEqual(self.stacks_of_repository(), ["dotnet"])  # one tech stack per repository

    def test_a_react_project_is_stored_with_its_tech_stack_and_dotnet_readers_do_not_see_it(self):
        self.react_only()
        self.scan("npm")
        rows = self.rows()
        self.assertEqual(sorted(rows), ["web/package.json"])
        react = rows["web/package.json"]
        self.assertEqual((react.tech_stack_id, react.language, react.framework_family, react.framework_version,
                          react.package_management_style, react.project_format, react.structural_type),
                         ("npm", "javascript", "react", "17.0.2", "npm", "unknown", "npm_package"))
        self.assertEqual([p.relative_path for p in structure_service.list_projects(self.db, self.repo.id)], [])
        # The conversion scope is not a .NET reader: it covers the projects of every stack that has a scope, npm included.
        self.assertEqual([p["path"] for p in scope_service._projects(self.db, self.repo.id)], ["web/package.json"])

    def packages(self):
        return sorted((p.package_name, p.version_raw, p.declaration_source, p.tech_stack_id) for p in
                      self.db.query(models.ProjectPackage).join(models.Project).filter(
                          models.Project.repository_id == self.repo.id))

    def test_the_react_projects_dependencies_are_stored_once_each_from_package_json(self):
        self.react_only()
        self.scan("npm")
        # react is in dependencies and devDependencies: one row. The section has no column, so it is not stored.
        self.assertEqual(self.packages(), [("enzyme", "3.11.0", "package_json", "npm"),
                                           ("react", "17.0.2", "package_json", "npm")])

    def test_dotnet_package_readers_do_not_see_npm_packages(self):
        from app.techstacks.filters import dotnet_only
        self.react_only()
        self.scan("npm")
        found = dotnet_only(self.db.query(models.ProjectPackage).join(models.Project)).filter(
            models.Project.repository_id == self.repo.id).all()
        self.assertEqual(found, [])

    def stacks_of_repository(self):
        self.db.expire_all()
        return self.db.get(models.Repository, self.repo.id).tech_stacks

    def test_the_repository_records_its_tech_stacks_only_once_a_pack_has_been_scanned(self):
        from app.repositories import service as repositories_service
        self.scan("")
        self.assertIsNone(self.stacks_of_repository())  # never touched while only .NET is used
        self.react_only()
        self.scan("npm")
        self.assertEqual(self.stacks_of_repository(), ["npm"])
        self.scan("")  # switched off again: what was recorded stays
        self.assertEqual(self.stacks_of_repository(), ["npm"])

        def found(stack):
            # The list hides a repository of a stack that is switched off: switch npm on here, whatever this machine's
            # ENABLED_TECH_STACKS says, as the scan above did.
            from app.techstacks import registry as stack_registry
            on = stack_registry.load_registry(enabled_ids=["npm"])
            with mock.patch.object(stack_registry, "registry", lambda: on):
                return [r.id for r in repositories_service.list_repositories(
                    self.db, TEST_ENGAGEMENT_ID, tech_stack=stack)]
        self.assertIn(self.repo.id, found("npm"))
        self.assertNotIn(self.repo.id, found("dotnet"))
        self.assertNotIn(self.repo.id, found("java"))

    def test_a_repository_with_no_recorded_stacks_counts_as_dotnet_and_not_as_npm(self):
        from app.repositories import service as repositories_service
        self.scan("")
        self.assertIn(self.repo.id, [r.id for r in repositories_service.list_repositories(
            self.db, TEST_ENGAGEMENT_ID, tech_stack="dotnet")])
        self.assertNotIn(self.repo.id, [r.id for r in repositories_service.list_repositories(
            self.db, TEST_ENGAGEMENT_ID, tech_stack="npm")])

    def test_switching_react_off_keeps_its_packages(self):
        self.react_only()
        self.scan("npm")
        self.scan("")
        self.assertEqual([name for name, *_ in self.packages()], ["enzyme", "react"])

    def test_switching_react_off_neither_deletes_nor_rewrites_its_projects(self):
        self.react_only()
        self.scan("npm")
        before = self.rows()["web/package.json"].id
        self.scan("")  # switch off, rescan
        rows = self.rows()
        self.assertEqual(sorted(rows), ["web/package.json"])
        self.assertEqual(rows["web/package.json"].id, before)

    def test_a_project_no_longer_on_disk_is_removed_when_its_stack_is_scanned(self):
        self.react_only()
        self.scan("npm")
        self.package_json.unlink()
        self.scan("npm")
        self.assertEqual(sorted(self.rows()), [])

    def test_a_dotnet_only_scan_with_the_switch_off_leaves_no_tech_stack_value(self):
        self.package_json.unlink()
        self.scan("")
        self.assertEqual([(r.relative_path, r.tech_stack_id) for r in self.rows().values()],
                         [("src/App/App.csproj", None)])


if __name__ == "__main__":
    unittest.main()
