"""The npm tech stack's impact analysis written to the database (techstacks/npm/impact.py) and read back through the Impact
API a .NET repository's uses (app/routers/impact.py), with the catalog's React rules on the resolution variants.

Runs in this test run's own schema (tests/__init__.py). Needs Node and the `typescript` package, as the analyzer's own tests
do (the frontend's installed copy stands in for the pack's); skipped, saying why, without them. Nothing reaches the network.

Also holds the pack's rollup to the backend's (app/impact/rollup.py): two copies of one rule, one test.
"""
import importlib.util
import shutil
import tempfile
import unittest
import uuid
from pathlib import Path

import yaml
from sqlalchemy import text

from app import models
from app.config import settings
from app.db import SessionLocal
from app.impact import rollup as backend_rollup
from app.items import impact_rules
from app.routers import impact as impact_router
from tests.support import TEST_ENGAGEMENT_ID, CommittedTestEngagement

PACK = Path(settings.platform_root) / "techstacks" / "npm"
spec = importlib.util.spec_from_file_location("npm_pack_impact", PACK / "impact.py")
hook = importlib.util.module_from_spec(spec)
spec.loader.exec_module(hook)

OWN = PACK / "analyzer" / "node_modules"
FRONTEND = PACK.parents[1] / "frontend" / "node_modules"
ANALYZER_ENV = {} if (OWN / "typescript").is_dir() else {"NODE_PATH": str(FRONTEND)}
AVAILABLE = shutil.which("node") is not None and ((OWN / "typescript").is_dir() or (FRONTEND / "typescript").is_dir())

FILES = {
    "package.json": '{"name": "shop", "dependencies": {"react": "16.2.0", "react-dom": "16.2.0"}}',
    "package-lock.json": "{}",
    "src/index.js": "import ReactDOM from 'react-dom'\nimport App from './App'\nReactDOM.render(App, document.body)\n",
    "src/App.js": "import Counter from './Counter'\nexport default function App() { return Counter }\n",
    "src/Counter.js": "import React from 'react'\nexport default class Counter extends React.Component { render() { return null } }\n",
    "src/Counter.test.js": "import Counter from './Counter'\ndescribe('Counter', () => { it('renders', () => {}) })\n",
}
ITEM, FUNCTION, KEEP = "t-react-impact-item", "t-react-impact-fn", "t-react-impact-keep"
FUNCTION_RULES = [
    {"id": "component", "from": "seed", "select": "self", "action": "rewrite", "reason": "Class becomes a function component"},
    {"id": "users", "from": "component", "traverse": "importing_files", "action": "review", "reason": "Importers may change"},
    {"id": "tests", "from": "component", "traverse": "referencing_tests", "action": "update", "reason": "Tests follow"},
    {"id": "manifest", "from": "seed", "traverse": "package_manifest", "action": "update", "reason": "Dependencies"},
    {"id": "lock", "from": "manifest", "traverse": "lock_file", "action": "update", "reason": "Regenerated"},
    {"id": "config", "create": "A config", "for_each": "manifest", "proposed_path": "{project.dir}/vite.config.js", "action": "create"},
]
KEEP_RULES = [{"id": "kept", "from": "seed", "select": "self", "action": "update", "reason": "Fix in place"}]


@unittest.skipUnless(AVAILABLE, "Node.js and the typescript package are needed (npm ci in techstacks/npm/analyzer)")
class NpmImpact(unittest.TestCase):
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
        self.repo = models.Repository(engagement_id=TEST_ENGAGEMENT_ID, name=f"Shop {tag}", slug=f"shop-{tag}", source_type="local_path",
                                      local_path=str(self.root), local_path_normalised=str(self.root).lower(), root_folder_name="shop",
                                      ingest_status="scanned")
        self.db.add(self.repo)
        self.db.flush()
        self.project = models.Project(
            repository_id=self.repo.id, name="package", relative_path="package.json", extension=".json", structural_type="npm_package",
            project_format="unknown", language="javascript", package_management_style="npm", parse_status="success", tech_stack_id="npm")
        self.db.add(self.project)
        self.db.add(models.CatalogItem(id=ITEM, name="Class components", scope="occurrence", category="framework", detection={}, status="active"))
        self.db.flush()
        for resolution_id, default, rules in ((FUNCTION, True, FUNCTION_RULES), (KEEP, False, KEEP_RULES)):
            self.db.add(models.ItemResolution(id=resolution_id, item_id=ITEM, name=f"{resolution_id} name", consumer_impact="low", effort="low",
                                              is_default=default, status="active", impact_rules=[]))
            self.db.flush()
            self.db.add(models.ResolutionTechStackVariant(resolution_id=resolution_id, tech_stack_id="npm", item_id=ITEM, is_default=default,
                                                          impact_rules=rules, status="active"))
        self.db.add(models.ItemOccurrence(
            repository_id=self.repo.id, project_id=self.project.id, item_id=ITEM, scope="occurrence", file_path="src/Counter.js",
            evidence=[{"value": "Counter", "signal_name": "REACT_CLASS_COMPONENT"}], signal_registry_version="t", detection_state="found"))
        self.db.add(models.TestMappingRow(
            repository_id=self.repo.id, source_file="src/Counter.js", production_type="Counter", test_file="src/Counter.test.js",
            test_class="Counter", test_type="unit", mapping_method="type_reference", confidence=0.95))
        self.db.commit()
        self.rid = self.repo.id

    def tearDown(self):
        self.db.rollback()
        self.db.execute(text("delete from engagement_decisions where item_id = :i"), {"i": ITEM})
        self.db.execute(text("delete from repositories where id = :r"), {"r": self.rid})
        self.db.execute(text("delete from resolution_tech_stack_variants where item_id = :i"), {"i": ITEM})
        self.db.execute(text("delete from item_resolutions where item_id = :i"), {"i": ITEM})
        self.db.execute(text("delete from catalog_items where id = :i"), {"i": ITEM})
        self.db.commit()
        self.engagement.remove()
        self.db.close()

    def run_hook(self):
        done = hook.run(settings.database_url, str(self.rid), None, analyzer_env=ANALYZER_ENV)
        self.db.rollback()
        return done

    def decide(self, resolution_id, **fields):
        self.db.add(models.EngagementDecision(engagement_id=TEST_ENGAGEMENT_ID, item_id=ITEM, resolution_id=resolution_id, **fields))
        self.db.commit()

    def files(self, resolution_id):
        return {(r.file_path or "create:" + r.proposed_path): r for r in self.db.query(models.WorkItemImpact).filter_by(
            repository_id=self.rid, resolution_id=resolution_id)}

    def test_with_no_decision_the_default_is_computed_and_effective_and_the_api_reads_it(self):
        done = self.run_hook()
        self.assertIn("1 work item(s)", done["summary"])
        summaries = {s.resolution_id: s for s in self.db.query(models.ImpactSummary).filter_by(repository_id=self.rid)}
        self.assertEqual(list(summaries), [FUNCTION])
        s = summaries[FUNCTION]
        self.assertEqual((s.roles, s.effective, s.rules_source, s.decision_resolution_id, s.stale), (["default"], True, "explicit", None, False))
        self.assertEqual((s.changed, s.created, s.to_review, s.confirmed, s.possible), (4, 1, 1, 6, 0))
        self.assertEqual(s.counts, {"update": 3, "rewrite": 1, "delete": 0, "create": 1, "review": 1})

        files = self.files(FUNCTION)
        self.assertEqual({k: v.action for k, v in files.items()}, {
            "src/Counter.js": "rewrite", "src/App.js": "review", "package.json": "update", "package-lock.json": "update",
            "src/Counter.test.js": "update",   # an importer (review) and a mapped test (update): the stronger action is kept
            "create:vite.config.js": "create"})
        self.assertEqual(sorted(r["ruleId"] for r in files["src/Counter.test.js"].reasons), ["tests", "users"])
        self.assertEqual(files["create:vite.config.js"].description, "A config")
        self.assertEqual(files["src/App.js"].traversal_paths, ["src/App.js ← imports src/Counter.js"])

        api = impact_router.get_repository_impact(self.rid, self.db)
        self.assertEqual((api.totals.work_items, api.totals.new_files), (1, 1))
        self.assertEqual([w.effective_resolution_id for w in api.work_items], [FUNCTION])
        detail = impact_router.get_work_item_impact(self.rid, item_id=ITEM, project_path="package.json", db=self.db)
        self.assertEqual([p.resolution_id for p in detail.pending], [KEEP])
        self.assertEqual([e.file_path for e in detail.resolutions[0].entries if e.action == "rewrite"], ["src/Counter.js"])

    def test_a_decision_adds_the_chosen_resolution_beside_the_default(self):
        self.decide(KEEP, status="pending")
        self.run_hook()
        summaries = {s.resolution_id: s for s in self.db.query(models.ImpactSummary).filter_by(repository_id=self.rid)}
        self.assertEqual(sorted(summaries), [FUNCTION, KEEP])
        self.assertEqual((summaries[FUNCTION].roles, summaries[FUNCTION].effective), (["default"], False))
        self.assertEqual((summaries[KEEP].roles, summaries[KEEP].effective, summaries[KEEP].decision_resolution_id), (["chosen"], True, KEEP))
        self.assertEqual(sorted(self.files(KEEP)), ["src/Counter.js"])
        rolled = {r.file_key: r for r in self.db.query(models.FileImpactRollup).filter_by(repository_id=self.rid)}
        self.assertEqual({i["resolutionId"] for r in rolled.values() for i in r.work_items}, {KEEP})   # the effective one only

    def test_an_item_the_engagement_decided_is_not_applicable_has_no_impact(self):
        self.decide(None, status="approved", outcome="not_applicable", rationale="r", approver_name="a")
        self.run_hook()
        self.assertEqual(self.db.query(models.ImpactSummary).filter_by(repository_id=self.rid).count(), 0)

    def test_without_variant_rules_the_resolutions_own_and_then_the_default_rule_apply(self):
        self.db.execute(text("update resolution_tech_stack_variants set impact_rules = '[]'::jsonb where item_id = :i"), {"i": ITEM})
        self.db.commit()
        self.run_hook()
        s = self.db.query(models.ImpactSummary).filter_by(repository_id=self.rid, resolution_id=FUNCTION).one()
        self.assertEqual(s.rules_source, "default")
        self.assertEqual(sorted(self.files(FUNCTION)), ["src/Counter.js"])
        self.assertEqual(self.files(FUNCTION)["src/Counter.js"].action, "update")

    def test_a_second_run_replaces_its_rows_and_leaves_the_net_ones(self):
        net = models.ImpactSummary(
            repository_id=self.rid, engagement_id=TEST_ENGAGEMENT_ID, item_id=ITEM, project_path="src/App.csproj", resolution_id=FUNCTION,
            roles=["default"], effective=True, counts={}, changed=0, created=0, to_review=0, confirmed=0, possible=0, rules_source="default",
            known_limits=[])
        self.db.add(net)
        self.db.commit()
        self.run_hook()
        first = self.db.query(models.WorkItemImpact).filter_by(repository_id=self.rid).count()
        self.run_hook()
        self.assertEqual(self.db.query(models.WorkItemImpact).filter_by(repository_id=self.rid).count(), first)
        self.assertEqual(self.db.query(models.ImpactSummary).filter_by(repository_id=self.rid, project_path="src/App.csproj").count(), 1)
        self.assertEqual(self.db.query(models.ImpactSummary).filter_by(repository_id=self.rid, project_path="package.json").count(), 1)


class RulesAreTheBackendsTests(unittest.TestCase):
    def test_the_packs_rollup_is_the_backends(self):
        def item(i, action, project="p"):
            return {"itemId": i, "projectPath": project, "resolutionId": "r", "action": action, "source": "structural", "ruleIds": ["x"]}
        entries = [("a", item("one", "delete")), ("a", item("two", "update")), ("b", item("one", "update")), ("b", item("two", "review")),
                   ("b", item("three", "rewrite")), ("create:c", item("one", "create")), ("create:c", item("two", "create")),
                   ("a", item("one", "delete"))]
        self.assertEqual(hook.rollup(entries), backend_rollup.compute(entries))

    def test_the_packs_defaults_and_primitives_are_the_validators(self):
        self.assertEqual(hook.DEFAULT_RULES, impact_rules.DEFAULT_RULES)
        react = {"importing_files", "package_importers", "package_manifest", "lock_file", "project_files", "referencing_tests"}
        self.assertTrue(react <= set(impact_rules.PRIMITIVES))
        # Every primitive the validator accepts is either evaluated by the pack, left to the estate step, or named as not evaluated.
        handled = react | {"client_call_sites"} | set(hook.NOT_EVALUATED)
        self.assertEqual(set(impact_rules.PRIMITIVES), handled)

    def test_the_fixture_rules_are_valid(self):
        self.assertEqual([], impact_rules.validate(FUNCTION_RULES))
        self.assertEqual([], impact_rules.validate(KEEP_RULES))

    def test_package_importers_needs_a_package(self):
        problems = impact_rules.validate([{"id": "p", "from": "seed", "traverse": "package_importers", "action": "update"}])
        self.assertTrue(any("needs package" in p for p in problems), problems)
        self.assertEqual([], impact_rules.validate([{"id": "p", "from": "seed", "traverse": "package_importers", "action": "update",
                                                     "package": ["react-dom", "{value}"]}]))

    def test_file_placeholders_are_known_to_the_validator(self):
        rules = [{"id": "c", "from": "seed", "select": "self", "action": "update"},
                 {"id": "s", "create": "x", "for_each": "c", "proposed_path": "{file.dir}/{file.stem}.stories.js", "action": "create"}]
        self.assertEqual([], impact_rules.validate(rules))

    def test_every_react_rule_in_the_catalog_export_is_valid(self):
        """The rules authored in catalog/items/react-*.yaml (tech_stacks.npm.variants.*.impact_rules): valid, and each rule set
        names primitives the React analysis evaluates."""
        items = Path(settings.platform_root) / "catalog" / "items"
        evaluated = {"importing_files", "package_importers", "package_manifest", "lock_file", "project_files", "referencing_tests"}
        for path in sorted(items.glob("react-*.yaml")):
            document = yaml.safe_load(path.read_text(encoding="utf-8"))
            for resolution_id, variant in document["tech_stacks"]["npm"]["variants"].items():
                rules = variant.get("impact_rules") or []
                self.assertEqual([], impact_rules.validate(rules), f"{path.name} {resolution_id}")
                self.assertTrue({r["traverse"] for r in rules if "traverse" in r} <= evaluated, f"{path.name} {resolution_id}")


if __name__ == "__main__":
    unittest.main()
