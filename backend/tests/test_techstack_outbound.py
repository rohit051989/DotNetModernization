"""The npm tech stack's outbound calls written to the database (techstacks/npm/outbound.py) and read back through the
Surface API a .NET repository's outbound list uses (app/routers/surface.py, surface_pages.py).

Runs in this test run's own schema (tests/__init__.py). Needs Node and the `typescript` package, as the analyzer's own tests
do (the frontend's installed copy stands in for the pack's); skipped, saying why, without them. Nothing reaches the network.
"""
import importlib.util
import shutil
import tempfile
import unittest
import uuid
from pathlib import Path

from sqlalchemy import text

from app import models
from app.config import settings
from app.db import SessionLocal
from app.routers import surface, surface_pages
from tests.support import TEST_ENGAGEMENT_ID, CommittedTestEngagement

PACK = Path(settings.platform_root) / "techstacks" / "npm"
spec = importlib.util.spec_from_file_location("npm_pack_outbound", PACK / "outbound.py")
outbound = importlib.util.module_from_spec(spec)
spec.loader.exec_module(outbound)

OWN = PACK / "analyzer" / "node_modules"
FRONTEND = PACK.parents[1] / "frontend" / "node_modules"
ANALYZER_ENV = {} if (OWN / "typescript").is_dir() else {"NODE_PATH": str(FRONTEND)}
AVAILABLE = shutil.which("node") is not None and ((OWN / "typescript").is_dir() or (FRONTEND / "typescript").is_dir())

API_TS = """import axios from 'axios'
export const orders = () => fetch('/api/orders')
export const create = () => axios.post('https://api.client-a.example/orders', {})
export const one = (id: string) => fetch(`/api/orders/${id}`)
"""


@unittest.skipUnless(AVAILABLE, "Node.js and the typescript package are needed (npm ci in techstacks/npm/analyzer)")
class NpmOutbound(unittest.TestCase):
    def setUp(self):
        self.db = SessionLocal()
        self.engagement = CommittedTestEngagement(self.db)
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / "shop"
        (self.root / "web" / "src").mkdir(parents=True)
        (self.root / "web" / "package.json").write_text('{"name": "shop-web", "dependencies": {"react": "18.2.0"}}', encoding="utf-8")
        (self.root / "web" / "src" / "api.ts").write_text(API_TS, encoding="utf-8")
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
        for table in ("outbound_invocations", "outbound_scans", "projects"):
            self.db.execute(text(f"delete from {table} where repository_id = :r"), {"r": self.rid})
        self.db.execute(text("delete from repositories where id = :r"), {"r": self.rid})
        self.db.commit()
        self.engagement.remove()
        self.db.close()

    def run_hook(self):
        done = outbound.run(settings.database_url, str(self.rid), None, analyzer_env=ANALYZER_ENV)
        self.db.rollback()
        return done

    def test_the_hook_writes_the_calls_and_the_surface_api_reads_them(self):
        done = self.run_hook()
        self.assertEqual((done["invocations"], done["calls"]), (3, 3))

        out = surface.get_repository_outbound_invocations(self.rid, self.db)
        self.assertEqual((out.invocation_count, out.count_by_mechanism, out.count_by_verdict),
                         (3, {"http_client": 3}, {"compatible": 3}))
        rows = {i.endpoint_path: i for i in out.projects[0].invocations}
        self.assertEqual(set(rows), {"/api/orders", "/orders", "/api/orders/{id}"})
        self.assertEqual((rows["/api/orders"].endpoint_host, rows["/api/orders"].resolution), (None, "resolved"))
        self.assertEqual((rows["/orders"].endpoint_host, rows["/orders"].endpoint_scheme), ("api.client-a.example", "https"))
        self.assertEqual(rows["/api/orders/{id}"].resolution, "partial")
        self.assertEqual(rows["/orders"].detail["block"]["verbs"], ["POST"])
        self.assertEqual(surface._endpoint_display(self.db.get(models.OutboundInvocation, rows["/api/orders"].id)), "/api/orders")

    def test_the_paged_list_reads_the_same_rows(self):
        self.run_hook()
        summary = surface_pages.get_outbound_summary(self.rid, self.db)
        self.assertEqual((summary.invocation_count, summary.projects_with_invocations), (3, 1))

    def test_a_second_run_replaces_the_first(self):
        self.run_hook()
        self.run_hook()
        count = self.db.execute(text("select count(*) from outbound_invocations where repository_id = :r"), {"r": self.rid}).scalar()
        self.assertEqual(count, 3)


if __name__ == "__main__":
    unittest.main()
