"""The npm tech stack's test coverage written to the database (techstacks/npm/tests.py) and read back through the Tests
API a .NET repository's uses (app/routers/test_coverage.py).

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
from app.results.paging import PageParams
from app.routers import test_coverage
from tests.support import TEST_ENGAGEMENT_ID, CommittedTestEngagement

PACK = Path(settings.platform_root) / "techstacks" / "npm"
spec = importlib.util.spec_from_file_location("npm_pack_tests", PACK / "tests.py")
hook = importlib.util.module_from_spec(spec)
spec.loader.exec_module(hook)

OWN = PACK / "analyzer" / "node_modules"
FRONTEND = PACK.parents[1] / "frontend" / "node_modules"
ANALYZER_ENV = {} if (OWN / "typescript").is_dir() else {"NODE_PATH": str(FRONTEND)}
AVAILABLE = shutil.which("node") is not None and ((OWN / "typescript").is_dir() or (FRONTEND / "typescript").is_dir())

FILES = {
    "web/package.json": '{"name": "shop-web", "scripts": {"test": "jest --coverage"}, '
                        '"devDependencies": {"jest": "29.0.0", "@testing-library/react": "14.0.0"}}',
    "web/src/cart.js": "export function total(items) { return items.reduce((s, i) => s + i.price, 0) }\n",
    "web/src/Cart.jsx": "export default function Cart({ items }) { return <ul>{items.length}</ul> }\n",
    "web/src/constants.js": "export const CURRENCY = 'EUR'\n",
    "web/src/cart.test.js": "import { total } from './cart'\ndescribe('cart', () => {\n  it('adds', () => {})\n  it('is 0 when empty', () => {})\n})\n",
    "web/coverage/lcov.info": "SF:src/cart.js\nDA:1,3\nend_of_record\n",
    ".github/workflows/ci.yml": "steps:\n  - run: npm ci\n  # npm run lint\n  - run: npm test\n",
}


@unittest.skipUnless(AVAILABLE, "Node.js and the typescript package are needed (npm ci in techstacks/npm/analyzer)")
class NpmTestCoverage(unittest.TestCase):
    def setUp(self):
        self.db = SessionLocal()
        self.engagement = CommittedTestEngagement(self.db)
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / "shop"
        for relative, content in FILES.items():
            (self.root / relative).parent.mkdir(parents=True, exist_ok=True)
            (self.root / relative).write_text(content, encoding="utf-8")
        tag = uuid.uuid4().hex[:6]
        self.repo = models.Repository(engagement_id=TEST_ENGAGEMENT_ID, name=f"Shop {tag}", slug=f"shop-{tag}",
                                      source_type="local_path", local_path=str(self.root),
                                      local_path_normalised=str(self.root).lower(), root_folder_name="shop",
                                      ingest_status="scanned")
        self.db.add(self.repo)
        self.db.flush()
        self.db.add(models.Project(
            repository_id=self.repo.id, name="package", relative_path="web/package.json", extension=".json",
            structural_type="npm_package", project_format="unknown", language="javascript",
            package_management_style="npm", parse_status="success", tech_stack_id="npm"))
        # What the .NET program leaves on a React repository: no rows of its own, its CI maturity, an empty scan.
        self.db.add(models.CiMaturity(
            repository_id=self.repo.id, has_pipeline=True, runs_tests=False, collects_coverage=False, publishes_coverage=False,
            enforces_coverage_gate=False, pipelines=[{"path": ".github/workflows/ci.yml", "system": "github_actions"}], evidence=[]))
        self.db.add(models.CoverageScan(repository_id=self.repo.id, commit_sha=None, cache_key="dotnet", cache_state="no_commit",
                                        report_sources=[], result={"summary": {"testClasses": 0}, "projects": []},
                                        result_checksum="x"))
        self.db.commit()
        self.rid = self.repo.id

    def tearDown(self):
        self.db.rollback()
        for table in ("test_classes", "test_mappings", "source_file_coverage", "ci_maturity", "coverage_scans", "projects"):
            self.db.execute(text(f"delete from {table} where repository_id = :r"), {"r": self.rid})
        self.db.execute(text("delete from repositories where id = :r"), {"r": self.rid})
        self.db.commit()
        self.engagement.remove()
        self.db.close()

    def run_hook(self):
        done = hook.run(settings.database_url, str(self.rid), None, analyzer_env=ANALYZER_ENV)
        self.db.rollback()
        return done

    def test_the_hook_writes_the_tests_and_the_tests_api_reads_them(self):
        done = self.run_hook()
        self.assertIn("1 test file(s) with 2 test(s)", done["summary"])

        summary = test_coverage.get_repository_tests_summary(self.rid, self.db)
        self.assertEqual(summary.summary["testClasses"], 1)
        self.assertEqual(summary.summary["sourceFilesByBucket"], {"has_tests": 1, "missing_tests": 1, "no_testable_logic": 1})
        self.assertEqual(summary.counts, {"test_projects": 1, "test_classes": 1, "projects": 1, "source_files": 3})
        # npm's facts added to the .NET scanner's: the commented line is not a step; `npm test` runs `jest --coverage`.
        self.assertEqual((summary.ci_maturity.has_pipeline, summary.ci_maturity.runs_tests, summary.ci_maturity.collects_coverage),
                         (True, True, True))
        self.assertEqual({e["line"] for e in summary.ci_maturity.evidence}, {4})

        tests = test_coverage.get_repository_tests(self.rid, self.db)
        self.assertEqual([(c.class_name, c.test_type, c.test_count) for c in tests.test_classes], [("cart", "unit", 2)])
        files = {f.file_path: f for f in tests.source_files}
        cart = files["web/src/cart.js"]
        self.assertEqual((cart.bucket, cart.coverage_source, cart.line_pct, cart.unit_line_pct), ("has_tests", "existing_report", 100.0, 100.0))
        self.assertEqual([(t.test_file, t.method) for t in cart.tests], [("web/src/cart.test.js", "type_reference+naming")])
        self.assertEqual((files["web/src/Cart.jsx"].bucket, files["web/src/Cart.jsx"].not_measured_reason),
                         ("missing_tests", hook.NOT_IN_REPORT_REASON))
        self.assertEqual(files["web/src/constants.js"].bucket, "no_testable_logic")
        self.assertEqual(tests.coverage_reports[0]["path"], "web/coverage/lcov.info")

        page = test_coverage.list_test_source_files(self.rid, bucket="missing_tests", paging=PageParams(q="", offset=0, limit=20), db=self.db)
        self.assertEqual([i["file_path"] for i in page.items], ["web/src/Cart.jsx"])

    def test_a_second_run_replaces_the_rows_and_the_latest_scan_is_read(self):
        self.run_hook()
        self.run_hook()
        count = self.db.execute(text("select count(*) from test_classes where repository_id = :r"), {"r": self.rid}).scalar()
        self.assertEqual(count, 1)
        evidence = self.db.get(models.CiMaturity, self.rid).evidence
        self.assertEqual(len(evidence), len({(e["fact"], e["path"], e["line"]) for e in evidence}))  # not added twice
        self.assertEqual(test_coverage.get_repository_tests_summary(self.rid, self.db).summary["testClasses"], 1)


if __name__ == "__main__":
    unittest.main()
