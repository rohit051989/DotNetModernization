"""The npm pack's test-coverage hook (tests.py): test files and their type, mapping, buckets, coverage reports and CI
maturity, from the analyzer's modules. Pure, no database and no Node: the modules are written here as the analyzer gives
them (test_analyzer.py tests the analyzer itself)."""
import importlib.util
import json
import unittest
from pathlib import Path

PACK = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("npm_pack_tests", PACK / "tests.py")
hook = importlib.util.module_from_spec(spec)
spec.loader.exec_module(hook)

PROJECTS = [("p-root", "package.json")]
JEST = {"package.json": {"devDependencies": {"jest": "29.0.0", "@testing-library/react": "14.0.0"}}}


def module(path, imports=(), mocks=(), suites=(), tests=(), logic=0, urls=()):
    return {"source_path": path, "imports": [{"specifier": s, "kind": "import", "line_start": n + 1} for n, s in enumerate(imports)],
            "mocks": [{"specifier": s, "line_start": 1} for s in mocks],
            "suites": [{"name": s, "depth": 0, "line_start": 3} for s in suites],
            "tests": [{"name": t, "depth": 1, "line_start": 4} for t in tests], "logic_members": logic, "urls": list(urls)}


def by_path(rows, key="file_path"):
    return {r[key]: r for r in rows}


class FileKindTests(unittest.TestCase):
    def test_tests_helpers_sources_and_tooling(self):
        with_tests = module("x", tests=["works"])
        without = module("x")
        self.assertEqual(hook.file_kind("src/a.test.js", with_tests, True), "test")
        self.assertEqual(hook.file_kind("src/__tests__/a.js", with_tests, True), "test")
        self.assertEqual(hook.file_kind("src/__tests__/styleMock.js", without, True), "helper")
        self.assertEqual(hook.file_kind("src/setupTests.js", with_tests, True), "helper")
        self.assertEqual(hook.file_kind("src/Button.stories.jsx", without, True), "other")
        self.assertEqual(hook.file_kind("src/App.js", without, True), "source")
        self.assertEqual(hook.file_kind("webpack.config.js", without, True), "other")  # outside src/
        # A project with no src/ folder: everything but config files and tooling folders.
        self.assertEqual(hook.file_kind("lib/index.js", without, False), "source")
        self.assertEqual(hook.file_kind("webpack.config.js", without, False), "other")
        self.assertEqual(hook.file_kind(".eslintrc.js", without, False), "other")
        self.assertEqual(hook.file_kind("scripts/build.js", without, False), "other")


class ResolveTests(unittest.TestCase):
    KNOWN = {"src/store/todos.js", "src/components/List/index.tsx", "src/auth/isam.ts"}

    def test_relative_paths_with_and_without_extensions_and_index_files(self):
        self.assertEqual(hook.resolve("../store/todos", "src/__tests__/t.test.js", self.KNOWN), "src/store/todos.js")
        self.assertEqual(hook.resolve("./components/List", "src/App.test.js", self.KNOWN), "src/components/List/index.tsx")
        self.assertIsNone(hook.resolve("react", "src/App.test.js", self.KNOWN))
        self.assertIsNone(hook.resolve("../../outside", "src/App.test.js", self.KNOWN))

    def test_a_base_url_import(self):
        self.assertEqual(hook.resolve("auth/isam", "src/App.test.js", self.KNOWN, "src"), "src/auth/isam.ts")
        self.assertIsNone(hook.resolve("auth/isam", "src/App.test.js", self.KNOWN))


class ClassifyTests(unittest.TestCase):
    def test_a_jest_file_rendering_a_component_is_unit(self):
        test_type, reason, evidence = hook.classify("src/a.test.js", module("x", imports=["@testing-library/react"]), ["jest"])
        self.assertEqual(test_type, "unit")
        self.assertIn("@testing-library/react", reason)
        self.assertEqual({e["strength"] for e in evidence}, {"supporting"})

    def test_cypress_playwright_and_e2e_folders_are_functional(self):
        self.assertEqual(hook.classify("cypress/e2e/login.cy.js", module("x"), ["jest"])[0], "functional")
        self.assertEqual(hook.classify("tests/login.spec.ts", module("x", imports=["@playwright/test"]), [])[0], "functional")

    def test_integration_by_name_or_by_a_real_host(self):
        self.assertEqual(hook.classify("src/api.integration.test.js", module("x"), ["jest"])[0], "integration")
        self.assertEqual(hook.classify("src/api.test.js", module("x", urls=["https://api.client-a.com/v1"]), ["jest"])[0],
                         "integration")
        # A local or example host is not infrastructure.
        self.assertEqual(hook.classify("src/api.test.js", module("x", urls=["http://localhost:3000"]), ["jest"])[0], "unit")

    def test_disagreeing_strong_evidence_and_no_evidence_are_unclassified(self):
        self.assertEqual(hook.classify("e2e/orders.integration.test.js", module("x"), [])[0], "unclassified")
        test_type, reason, _ = hook.classify("src/a.test.js", module("x"), [])
        self.assertEqual(test_type, "unclassified")
        self.assertIn("no evidence", reason)


class BuildTests(unittest.TestCase):
    MODULES = [
        module("src/App.js", imports=["react"], logic=1),
        module("src/store/todos.js", logic=2),
        module("src/api/client.js", logic=3),
        module("src/config/env.js", logic=0),
        module("src/__tests__/todos.test.js", imports=["../store/todos", "../api/client"], mocks=["../api/client"],
               suites=["todosReducer"], tests=["adds", "removes"]),
        module("src/__tests__/client.test.js", suites=[], tests=["calls"]),  # named after client.js, imports nothing
        module("src/__tests__/styleMock.js"),
        module("webpack.config.js", logic=1),
    ]

    def test_test_files_mapping_and_buckets(self):
        built = hook.build(PROJECTS, JEST, self.MODULES)
        tests = by_path(built["test_classes"])
        self.assertEqual(set(tests), {"src/__tests__/todos.test.js", "src/__tests__/client.test.js"})
        self.assertEqual((tests["src/__tests__/todos.test.js"]["class_name"], tests["src/__tests__/todos.test.js"]["test_count"]),
                         ("todosReducer", 2))
        self.assertEqual(tests["src/__tests__/client.test.js"]["class_name"], "client.test.js")

        mappings = {(m["source_file"], m["test_file"]): m for m in built["mappings"]}
        # Imported and named after it; a mocked module is not tested; a name alone maps at low confidence.
        self.assertEqual(mappings[("src/store/todos.js", "src/__tests__/todos.test.js")]["method"], "type_reference+naming")
        self.assertEqual(mappings[("src/store/todos.js", "src/__tests__/todos.test.js")]["confidence"], 0.95)
        self.assertNotIn(("src/api/client.js", "src/__tests__/todos.test.js"), mappings)
        self.assertEqual(mappings[("src/api/client.js", "src/__tests__/client.test.js")]["method"], "naming_only")
        self.assertEqual(mappings[("src/store/todos.js", "src/__tests__/todos.test.js")]["test_methods"], ["adds", "removes"])

        files = by_path(built["source_files"])
        self.assertEqual(set(files), {"src/App.js", "src/store/todos.js", "src/api/client.js", "src/config/env.js"})
        self.assertEqual({p: f["bucket"] for p, f in files.items()}, {
            "src/App.js": "missing_tests", "src/store/todos.js": "has_tests", "src/api/client.js": "has_tests",
            "src/config/env.js": "no_testable_logic"})
        # Not measured is never 0, and always says why.
        self.assertEqual(files["src/App.js"]["line_pct"], None)
        self.assertEqual(files["src/App.js"]["not_measured_reason"], hook.NO_REPORT_REASON)
        self.assertEqual(files["src/config/env.js"]["not_measured_reason"], hook.NOTHING_TO_TEST_REASON)

        summary = built["result"]["summary"]
        self.assertEqual((summary["testClasses"], summary["testMethods"], summary["sourceFiles"], summary["mappings"]), (2, 3, 4, 2))
        self.assertEqual(summary["sourceFilesByBucket"], {"has_tests": 2, "missing_tests": 1, "no_testable_logic": 1})
        self.assertEqual(built["result"]["testProjects"][0]["testClassesByType"]["unit"], 2)

    def test_files_belong_to_the_deepest_project(self):
        projects = [("p-root", "package.json"), ("p-web", "apps/web/package.json")]
        modules = [module("apps/web/src/App.js", logic=1), module("apps/web/src/App.test.js", imports=["./App"], tests=["renders"]),
                   module("src/index.js", logic=1)]
        built = hook.build(projects, {"apps/web/package.json": {"devDependencies": {"vitest": "1"}}}, modules)
        files = by_path(built["source_files"])
        self.assertEqual(files["apps/web/src/App.js"]["project_path"], "apps/web/package.json")
        self.assertEqual(files["apps/web/src/App.js"]["bucket"], "has_tests")
        self.assertEqual(files["src/index.js"]["project_path"], "package.json")

    def test_an_lcov_report_gives_line_and_branch_figures_attributed_to_unit(self):
        lcov = "\n".join(["TN:", "SF:C:\\work\\repo\\src\\store\\todos.js", "DA:1,1", "DA:2,0", "DA:3,4", "DA:4,1",
                          "BRDA:2,0,0,1", "BRDA:2,0,1,-", "end_of_record",
                          "SF:src/App.js", "DA:1,0", "end_of_record", "SF:/elsewhere/unknown.js", "DA:1,1", "end_of_record"])
        reports = [{"path": "coverage/lcov.info", "format": "lcov", "files": hook.parse_lcov(lcov)}]
        built = hook.build(PROJECTS, JEST, self.MODULES, reports)
        files = by_path(built["source_files"])
        todos = files["src/store/todos.js"]
        self.assertEqual((todos["coverage_source"], todos["line_pct"], todos["branch_pct"], todos["unit_line_pct"]),
                         ("existing_report", 75.0, 50.0, 75.0))
        self.assertEqual((files["src/App.js"]["line_pct"], files["src/App.js"]["coverage_source"]), (0.0, "existing_report"))
        self.assertEqual(files["src/api/client.js"]["not_measured_reason"], hook.NOT_IN_REPORT_REASON)
        self.assertEqual(todos["integration_not_measured_reason"], hook.INTEGRATION_REASON)
        report = built["result"]["coverageReports"][0]
        self.assertEqual((report["attribution"], report["filesInReport"], report["filesMatched"], report["unmatchedPaths"]),
                         ("unit", 3, 2, ["/elsewhere/unknown.js"]))
        project = built["result"]["projects"][0]
        self.assertEqual(project["unitLinePct"], 60.0)  # 3 of 5 instrumented lines across the project's files

    def test_an_istanbul_report(self):
        report = {"/repo/src/store/todos.js": {
            "path": "/repo/src/store/todos.js",
            "statementMap": {"0": {"start": {"line": 1}}, "1": {"start": {"line": 2}}, "2": {"start": {"line": 2}}},
            "s": {"0": 1, "1": 0, "2": 3}, "b": {"0": [1, 0, 0]}}}
        files = hook.parse_istanbul(json.dumps(report))
        self.assertEqual(hook.figures(files["/repo/src/store/todos.js"])[:2], (100.0, 33.3))


class CiTests(unittest.TestCase):
    SCRIPTS = {"test": "jest", "test:coverage": "jest --coverage", "client:test": "scripts\\client-test.bat",
               "build": "webpack"}

    def test_comment_lines_are_skipped_and_scripts_are_followed(self):
        pipeline = "\n".join([
            "steps:",
            "  - run: npm install",
            "  - run: npm run build",
            "  # TODO: add npm test",
            "  - run: npm run test:coverage",
            "  - run: npx vitest run --coverage",
        ])
        evidence = hook.ci_evidence({".github/workflows/ci.yml": pipeline}, self.SCRIPTS)
        self.assertEqual(sorted({(e["fact"], e["line"]) for e in evidence}),
                         [("collects_coverage", 5), ("collects_coverage", 6), ("runs_tests", 5), ("runs_tests", 6)])

    def test_a_threshold_is_a_gate_only_where_coverage_is_collected(self):
        thresholds = hook.threshold_evidence({"package.json": '{\n  "jest": {\n    "coverageThreshold": { "global": {} }\n  }\n}'})
        self.assertEqual(thresholds[0]["line"], 3)
        dotnet = {"has_pipeline": True, "pipelines": [{"path": "ci.yml", "system": "github_actions"}], "evidence": [],
                  "runs_tests": False, "collects_coverage": False, "publishes_coverage": False, "enforces_coverage_gate": False}
        self.assertFalse(hook.merge_ci(dotnet, [], thresholds)["enforces_coverage_gate"])
        collects = [{"fact": "collects_coverage", "path": "ci.yml", "line": 4, "text": "npm test -- --coverage"}]
        merged = hook.merge_ci(dotnet, collects, thresholds)
        self.assertEqual((merged["collects_coverage"], merged["enforces_coverage_gate"], merged["has_pipeline"]), (True, True, True))

    def test_the_dotnet_scanners_facts_are_kept(self):
        dotnet = {"has_pipeline": True, "pipelines": [], "runs_tests": True, "collects_coverage": False,
                  "publishes_coverage": True, "enforces_coverage_gate": False,
                  "evidence": [{"fact": "publishes_coverage", "path": "ci.yml", "line": 9, "text": "codecov"}]}
        merged = hook.merge_ci(dotnet, [], [])
        self.assertEqual((merged["runs_tests"], merged["publishes_coverage"], len(merged["evidence"])), (True, True, 1))


if __name__ == "__main__":
    unittest.main()
