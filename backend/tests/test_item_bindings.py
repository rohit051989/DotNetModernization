"""Per tech stack bindings (docs/DATA-MODEL-MULTI-TECH-STACK.html, section 4): an item written for another tech stack
does not apply to a .NET project, and an item with no binding is detected exactly as before.

Runs in this test run's own schema (tests/__init__.py), inside a rolled-back transaction.
"""
import datetime
import unittest

from app import models
from app.techstacks import applicability
from tests.test_item_detection import DetectionTestCase

ITEM = "missing-dockerfile"
DETECTION = {"match": {"all": [{"id": "x", "signal": {"name": "REACT_VERSION"}}]}}


class BindingsAndDetection(DetectionTestCase):
    def project_with_dockerfile_gap(self):
        self.scan("1.5.0")
        api = self.add_project("src/Api/Api.csproj")
        self.signal("WEB_APPLICATION_CREATE_BUILDER_ENTRY_POINT", api)
        return api

    def bind(self, tech_stack_id, deleted=False):
        self.db.add(models.ItemTechStackBinding(
            item_id=ITEM, tech_stack_id=tech_stack_id, detection=DETECTION,
            deleted_at=datetime.datetime.now(datetime.timezone.utc) if deleted else None))
        self.db.flush()

    def state(self, project):
        return self.states().get((project.id, ITEM))

    def test_the_new_tables_start_empty_and_an_item_without_a_binding_is_detected_as_before(self):
        # The item has no binding; only the React items do (catalog/items).
        self.assertEqual(self.db.query(models.ItemTechStackBinding).filter_by(item_id=ITEM).count(), 0)
        self.assertEqual(self.db.query(models.ResolutionTechStackVariant).filter_by(item_id=ITEM).count(), 0)
        self.assertEqual(self.state(self.project_with_dockerfile_gap()), "found")

    def test_an_item_bound_only_to_npm_is_not_applied_to_a_dotnet_project(self):
        api = self.project_with_dockerfile_gap()
        self.bind("npm")
        self.assertIn(ITEM, applicability.items_not_for_dotnet(self.db))
        self.assertIsNone(self.state(api))  # no occurrence row, and not checked_absent either

    def test_an_item_bound_to_dotnet_as_well_keeps_its_detection(self):
        api = self.project_with_dockerfile_gap()
        self.bind("npm")
        self.bind("dotnet")
        self.assertNotIn(ITEM, applicability.items_not_for_dotnet(self.db))
        self.assertEqual(self.state(api), "found")

    def test_a_soft_deleted_binding_counts_for_nothing(self):
        api = self.project_with_dockerfile_gap()
        self.bind("npm", deleted=True)
        self.assertEqual(self.state(api), "found")

    def test_the_skip_is_counted_as_excluded(self):
        from app.steps.item_detection import detect_repository
        self.project_with_dockerfile_gap()
        self.db.flush()
        before = detect_repository(self.db, self.repo)["summary"]["excluded"]
        self.bind("npm")
        after = detect_repository(self.db, self.repo)["summary"]["excluded"]
        self.assertEqual(after, before + 1)


if __name__ == "__main__":
    unittest.main()
