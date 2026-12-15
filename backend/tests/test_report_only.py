"""Report-only resolutions (36-COPILOT-ENHANCED-CONVERSION "Report-only resolutions").

- A catalog resolution carries report_only, set on the factory resolutions seed/data/report_only.yaml lists, editable by
  admins in the resolution form with the version check, exported only where set, never changed by the seed once edited.
- A resolution marked report-only in the form (the API the form calls) reaches every input set from the one model:
  GitHub Copilot's and Claude Code's work item report on its places and change nothing, and the goal workflow lists
  them as reference. The React renderer says the same.

Run from backend/:  python -m unittest tests.test_report_only -v
"""
import datetime
import os
import unittest
import uuid
from unittest import mock

import yaml
from fastapi import HTTPException
from sqlalchemy.orm import Session

from app import models
from app.db import engine
from app.engine import engines, inputs, paths
from app.engine.inputs import claude, collect, render
from app.extensions import goal_workflow
from app.extensions.goal_workflow import render as goal_render
from app.items import baseline, catalog_export
from app.items import schemas as s
from app.routers import catalog_items
from tests.support import TEST_ENGAGEMENT_ID, ensure_test_engagement
from app.extensions.goal_workflow.tests.test_goal_workflow import ON as GOAL_WORKFLOW_ON
from tests.test_engine_stack import model as react_model

REPORT = "Report on these places, and change nothing at them:"
REPORT_DONE = "- [ ] Every listed place is in the report in the task's notes, and unchanged"
CHANGE = "Apply what to do above at these places, and only there:"


class RolledBack(unittest.TestCase):
    def setUp(self):
        self.connection = engine.connect()
        self.outer = self.connection.begin()
        self.db = Session(bind=self.connection, join_transaction_mode="create_savepoint")

    def tearDown(self):
        self.db.close()
        self.outer.rollback()
        self.connection.close()

    def mark(self, item_id: str, resolution_id: str, value: bool | None) -> s.ResolutionOut:
        """What the resolution form sends when an admin ticks or clears "Report only" and saves."""
        item = self.db.get(models.CatalogItem, item_id)
        self.db.refresh(item)
        r = self.db.get(models.ItemResolution, resolution_id)
        payload = s.ResolutionWrite(name=r.name, description=r.description, target_description=r.target_description,
                                    consumer_impact=r.consumer_impact, effort=r.effort, is_default=r.is_default,
                                    linux_compatible=r.linux_compatible, container_ready=r.container_ready,
                                    notes=r.notes, status=r.status, report_only=value)
        return catalog_items.update_resolution(item_id, resolution_id, payload, db=self.db, if_match=str(item.edit_version))


class Catalog(RolledBack):
    def test_the_factory_marks_exactly_the_listed_resolutions(self):
        listed = set(yaml.safe_load(baseline.REPORT_ONLY_FILE.read_text(encoding="utf-8"))["resolutions"])
        rows = {r.id: r.report_only for r in self.db.query(models.ItemResolution)}
        self.assertEqual(listed - set(rows), set(), "every listed resolution exists")
        self.assertEqual({rid for rid, flag in rows.items() if flag}, listed)
        self.assertIn("unused-code-and-vulnerabilities-report-only", listed)
        self.assertEqual(baseline.with_engine_guidance(models.ItemResolution, "unused-code-and-vulnerabilities-report-only",
                                                       {"item_id": "unused-code-and-vulnerabilities"})["report_only"], True)

    def test_the_export_carries_it_only_where_set(self):
        files = catalog_export.export_files(self.db)
        self.assertIn("report_only: true", files["unused-code-and-vulnerabilities.yaml"])
        self.assertEqual(files["unused-code-and-vulnerabilities.yaml"].count("report_only"), 1)
        self.assertNotIn("report_only", files["datetime-now-usage.yaml"])

    def test_an_admin_sets_and_clears_it_with_the_version_check(self):
        self.assertTrue(self.mark("datetime-now-usage", "utc-everywhere", True).report_only)
        self.assertIn("report_only: true", catalog_export.export_files(self.db)["datetime-now-usage.yaml"])
        stale = self.db.get(models.CatalogItem, "datetime-now-usage").edit_version - 1
        r = self.db.get(models.ItemResolution, "utc-everywhere")
        with self.assertRaises(HTTPException) as refused:
            catalog_items.update_resolution(
                "datetime-now-usage", "utc-everywhere",
                s.ResolutionWrite(name=r.name, consumer_impact=r.consumer_impact, effort=r.effort, is_default=r.is_default,
                                  report_only=False), db=self.db, if_match=str(stale))
        self.assertEqual(refused.exception.status_code, 409)
        self.assertTrue(self.mark("datetime-now-usage", "utc-everywhere", None).report_only)      # omitted: unchanged
        self.assertFalse(self.mark("datetime-now-usage", "utc-everywhere", False).report_only)

    def test_a_row_edited_in_the_ui_is_never_changed_by_the_seed(self):
        self.mark("datetime-now-usage", "utc-everywhere", True)
        self.assertEqual(baseline.edit_state(self.db.get(models.ItemResolution, "utc-everywhere")), "edited")


class FromTheFormToEveryInputSet(RolledBack):
    """A repository where DateTime.Now is found; its default resolution, container-local-timezone, changes code until
    an admin marks it report-only in the form."""

    def setUp(self):
        super().setUp()
        ensure_test_engagement(self.db)                  # inside the rolled-back transaction
        tag = uuid.uuid4().hex[:6]
        self.repo = models.Repository(engagement_id=TEST_ENGAGEMENT_ID, name=f"Report {tag}", slug=f"report-{tag}",
                                      source_type="local_path", local_path=f"C:/nowhere/report-{tag}",
                                      local_path_normalised=f"c:/nowhere/report-{tag}", root_folder_name=f"report-{tag}",
                                      ingest_status="scanned")
        self.db.add(self.repo)
        self.db.flush()
        project = models.Project(repository_id=self.repo.id, name="Jobs", relative_path="Jobs/Jobs.csproj",
                                 extension=".csproj", structural_type="class_library", project_format="legacy_msbuild",
                                 language="csharp", package_management_style="none", parse_status="success",
                                 target_framework_raw="v4.8")
        self.db.add(project)
        self.db.flush()
        self.db.add(models.ItemOccurrence(
            repository_id=self.repo.id, project_id=project.id, item_id="datetime-now-usage",
            scope=self.db.get(models.CatalogItem, "datetime-now-usage").scope,
            file_path="Jobs/Clock.cs", value="System.DateTime.Now", signal_registry_version="test",
            detection_state="found", evidence=[{"line_start": 1, "value": "System.DateTime.Now"}],
            detected_at=datetime.datetime.now(datetime.timezone.utc)))
        self.db.flush()

    def build(self) -> dict[str, dict[str, str]]:
        with mock.patch.dict(os.environ, GOAL_WORKFLOW_ON), \
                mock.patch("app.config.settings.external_preparation_enabled", False):
            files, missing = inputs.build_both(collect.collect(self.db, self.repo), None)
        self.assertEqual(missing, {})
        return files

    def work_items(self, files: dict[str, dict[str, str]]) -> dict[str, str]:
        name = "applying-container-local-timezone.md"
        goal = next(t for p, t in files[goal_workflow.ID].items()
                    if p.startswith(goal_render.WORK_ITEMS_DIR + "/") and p.endswith(name))
        return {engines.COPILOT: files[engines.COPILOT][f"{paths.UPGRADE_SKILLS_DIR}/{name}"],
                engines.CLAUDE: claude.neutral(files[engines.CLAUDE][f".claude/skills/{name[:-3]}/SKILL.md"]),
                goal_workflow.ID: goal}

    def test_unmarked_it_changes_its_places(self):
        texts = self.work_items(self.build())
        for engine in (engines.COPILOT, engines.CLAUDE):
            self.assertIn(CHANGE, texts[engine])
            self.assertNotIn(REPORT, texts[engine])
        key_files = texts[goal_workflow.ID].partition(goal_render.KEY_FILES_HEADING)[2].partition("\n### ")[0]
        self.assertIn("| `Jobs/Clock.cs` |", key_files)
        self.assertNotIn("a place to report on", key_files)

    def test_marked_in_the_form_it_reports_on_its_places_in_every_input_set(self):
        self.assertTrue(self.mark("datetime-now-usage", "container-local-timezone", True).report_only)
        texts = self.work_items(self.build())
        for engine in (engines.COPILOT, engines.CLAUDE):
            with self.subTest(engine=engine):
                self.assertIn(REPORT, texts[engine])
                self.assertIn(REPORT_DONE, texts[engine])
                self.assertNotIn(CHANGE, texts[engine])
                self.assertNotIn("Every listed place is changed", texts[engine])
        key_files = texts[goal_workflow.ID].partition(goal_render.KEY_FILES_HEADING)[2].partition("\n### ")[0]
        self.assertIn("| `Jobs/Clock.cs` | a place to report on: read it, never change it", key_files)
        self.assertIn("| reference |", key_files)
        self.assertNotIn("| modify |", key_files)


class ReactRenderer(unittest.TestCase):
    def paths_of(self, m: dict) -> dict[str, str]:
        return {engines.COPILOT: render.render(m, engines.COPILOT)[f"{paths.UPGRADE_SKILLS_DIR}/applying-class-to-function.md"],
                engines.CLAUDE: claude.neutral(
                    render.render(m, engines.CLAUDE)[".claude/skills/applying-class-to-function/SKILL.md"])}

    def test_a_report_only_resolution_reports_on_its_places_for_both_engines(self):
        m = react_model()
        m["items"][0]["resolution"]["report_only"] = True
        for engine, text in self.paths_of(m).items():
            with self.subTest(engine=engine):
                self.assertIn(REPORT, text)
                self.assertIn(REPORT_DONE, text)
                self.assertNotIn(CHANGE, text)
        for engine, text in self.paths_of(react_model()).items():
            with self.subTest(engine=engine, marked=False):
                self.assertIn(CHANGE, text)
                self.assertNotIn(REPORT, text)


if __name__ == "__main__":
    unittest.main()
