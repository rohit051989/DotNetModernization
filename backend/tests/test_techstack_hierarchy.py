"""The npm tech stack's dependency graph written to the database (techstacks/npm/hierarchy.py) and read back through the
same service a .NET repository's graph uses (app/hierarchy/service.py).

Runs in this test run's own schema (tests/__init__.py). Nothing reaches the network.
"""
import importlib.util
import json
import tempfile
import unittest
import uuid
from pathlib import Path

from sqlalchemy import text

from app import models
from app.config import settings
from app.db import SessionLocal
from app.hierarchy import service
from tests.support import TEST_ENGAGEMENT_ID, CommittedTestEngagement

PACK = Path(settings.platform_root) / "techstacks" / "npm"
spec = importlib.util.spec_from_file_location("npm_pack_hierarchy", PACK / "hierarchy.py")
hierarchy = importlib.util.module_from_spec(spec)
spec.loader.exec_module(hierarchy)


class NpmHierarchy(unittest.TestCase):
    def setUp(self):
        self.db = SessionLocal()
        self.engagement = CommittedTestEngagement(self.db)
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / "shop"
        (self.root / "web").mkdir(parents=True)
        (self.root / "web" / "package.json").write_text(json.dumps({
            "name": "shop-web", "scripts": {"start": "x"},
            "dependencies": {"react": "17.0.2"}}, indent=2), encoding="utf-8")
        (self.root / "web" / "package-lock.json").write_text(json.dumps({"lockfileVersion": 3, "packages": {
            "": {}, "node_modules/react": {"version": "17.0.2", "dependencies": {"scheduler": "^0.20.2"}},
            "node_modules/scheduler": {"version": "0.20.2"}}}), encoding="utf-8")
        tag = uuid.uuid4().hex[:6]
        self.repo = models.Repository(engagement_id=TEST_ENGAGEMENT_ID, name=f"Shop {tag}", slug=f"shop-{tag}",
                                      source_type="local_path", local_path=str(self.root),
                                      local_path_normalised=str(self.root).lower(), root_folder_name="shop",
                                      ingest_status="scanned")
        self.db.add(self.repo)
        self.db.flush()
        self.project = models.Project(
            repository_id=self.repo.id, name="package", relative_path="web/package.json", extension=".json",
            structural_type="npm_package", project_format="unknown", language="javascript",
            package_management_style="npm", parse_status="success", tech_stack_id="npm")
        self.db.add(self.project)
        self.db.commit()
        self.rid = self.repo.id

    def tearDown(self):
        self.db.rollback()
        for table in ("hierarchy_edges", "hierarchy_nodes", "package_assessments", "projects"):
            self.db.execute(text(f"delete from {table} where repository_id = :r"), {"r": self.rid})
        self.db.execute(text("delete from repositories where id = :r"), {"r": self.rid})
        self.db.commit()
        self.engagement.remove()
        self.db.close()

    def run_hook(self):
        done = hierarchy.run(settings.database_url, str(self.rid), None)
        self.db.rollback()
        return done

    def test_the_hook_writes_the_graph_and_the_service_reads_it(self):
        done = self.run_hook()
        self.assertEqual((done["nodes"], done["edges"]), (3, 2))

        out = service.overview(self.db, self.rid, service.View())
        self.assertEqual([r.name for r in out.roots], ["shop-web"])
        self.assertEqual((out.summary.project_count, out.summary.package_count), (1, 2))
        children = service.children(self.db, self.rid, "project:web/package.json", service.View())
        self.assertEqual([i.node.name for i in children.items], ["react"])
        self.assertEqual(children.items[0].edge.kind, "package_reference")
        deeper = service.children(self.db, self.rid, "package:react@17.0.2", service.View(transitive=True))
        self.assertEqual([i.node.name for i in deeper.items], ["scheduler"])

    def test_a_second_run_replaces_the_first(self):
        self.run_hook()
        again = self.run_hook()
        count = self.db.execute(text("select count(*) from hierarchy_nodes where repository_id = :r"), {"r": self.rid}).scalar()
        self.assertEqual(count, again["nodes"])


if __name__ == "__main__":
    unittest.main()
