"""The npm pack's signals in the shape of fingerprint_signals rows (techstacks/npm/signals.py)."""
import importlib.util
import json
import shutil
import tempfile
import unittest
from pathlib import Path

PACK = Path(__file__).resolve().parents[1]
REPO = PACK.parents[1]


def load(name: str):
    spec = importlib.util.spec_from_file_location(f"npm_pack_{name}", PACK / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


discovery = load("discovery")
signals = load("signals")
analyzer = load("analyzer")


def write(root: Path, relative: str, text: str) -> None:
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def package(**sections) -> str:
    return json.dumps(sections)


class SignalTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / "repo"
        self.root.mkdir()
        self.npm = discovery.DISCOVERY

    def projects(self) -> list[dict]:
        return [self.npm.parse(p, self.root) for p in self.npm.find_project_files(self.root)]

    def collect(self, analyzer_result=None) -> list[tuple]:
        rows = signals.collect(self.root, self.projects(), analyzer_result)
        return [(r["project"], r["signal_name"], r["source_path"], r["value"]) for r in rows]

    def test_a_create_react_app_javascript_project(self):
        write(self.root, "package.json", package(dependencies={"react": "17.0.2", "react-scripts": "4.0.3"}))
        self.assertEqual(self.collect(), [
            ("package.json", "REACT_CRA_SCRIPTS", "package.json", "4.0.3"),
            ("package.json", "REACT_JAVASCRIPT_PROJECT", "package.json", "javascript"),
            ("package.json", "REACT_NPM_PACKAGE_DEPRECATED", "package.json", "react-scripts"),
            ("package.json", "REACT_VERSION", "package.json", "17.0.2"),
        ])

    def test_a_typescript_react_project_is_not_a_javascript_project(self):
        write(self.root, "package.json", package(dependencies={"react": "^18.2.0"}, devDependencies={"typescript": "5.4.0"}))
        self.assertEqual(self.collect(), [("package.json", "REACT_VERSION", "package.json", "^18.2.0")])

    def test_a_project_that_is_not_react_gives_no_react_signals(self):
        write(self.root, "package.json", package(dependencies={"express": "4.19.2"}))
        write(self.root, "web.config", "<configuration><system.webServer><rewrite/></system.webServer></configuration>")
        self.assertEqual(self.collect(), [])

    def test_the_package_manager_is_the_lock_file_that_governs_the_project(self):
        write(self.root, "package.json", package(workspaces=["packages/*"]))
        write(self.root, "yarn.lock", "# yarn lockfile v1")
        write(self.root, "packages/web/package.json", package(dependencies={"react": "18.2.0"}))
        write(self.root, "packages/api/package.json", package(dependencies={"express": "4"}))
        write(self.root, "packages/api/pnpm-lock.yaml", "lockfileVersion: '6.0'")
        found = {(p, v, f) for p, s, f, v in self.collect() if s == "REACT_PACKAGE_MANAGER"}
        self.assertEqual(found, {("package.json", "yarn", "yarn.lock"), ("packages/web/package.json", "yarn", "yarn.lock"),
                                 ("packages/api/package.json", "pnpm", "packages/api/pnpm-lock.yaml")})

    def linux(self) -> list[tuple]:
        rows = signals.collect(self.root, self.projects(), None, to_linux=True)
        return [(r["project"], r["source_path"], r["value"]) for r in rows if r["signal_name"] == "REACT_LINUX_DEPLOYMENT"]

    def test_a_windows_to_linux_repository_says_a_react_project_has_no_dockerfile(self):
        write(self.root, "package.json", package(dependencies={"react": "18.2.0"}))
        self.assertEqual(self.linux(), [("package.json", "package.json", "dockerfile-missing")])

    def test_a_dockerfile_of_the_project_or_the_repository_is_found(self):
        write(self.root, "web/package.json", package(dependencies={"react": "18.2.0"}))
        write(self.root, "web/Dockerfile", "FROM node:20")
        self.assertEqual(self.linux(), [("web/package.json", "web/Dockerfile", "dockerfile-present")])
        (self.root / "web" / "Dockerfile").unlink()
        write(self.root, "Dockerfile", "FROM node:20")
        self.assertEqual(self.linux(), [("web/package.json", "Dockerfile", "dockerfile-present")])

    def test_no_deployment_signal_unless_the_repository_moves_from_windows_to_linux(self):
        write(self.root, "package.json", package(dependencies={"react": "18.2.0"}))
        self.assertNotIn("REACT_LINUX_DEPLOYMENT", [s for _p, s, _f, _v in self.collect()])

    def test_a_project_that_is_not_react_gets_no_deployment_signal(self):
        write(self.root, "package.json", package(dependencies={"express": "4.19.2"}))
        self.assertEqual(self.linux(), [])

    def test_a_project_without_a_lock_file_has_no_package_manager_signal(self):
        write(self.root, "package.json", package(dependencies={"react": "18.2.0"}))
        self.assertNotIn("REACT_PACKAGE_MANAGER", [s for _p, s, _f, _v in self.collect()])

    def test_the_node_version_is_engines_node_else_nvmrc_in_the_folder_or_at_the_root(self):
        write(self.root, "package.json", package(dependencies={"react": "18.2.0"}, engines={"node": ">=16 <19"}))
        write(self.root, ".nvmrc", "v20.1.0")
        self.assertEqual([(f, v) for _p, s, f, v in self.collect() if s == "REACT_NODE_ENGINE"],
                         [("package.json", ">=16 <19")])

    def test_the_node_version_falls_back_to_nvmrc_without_a_v(self):
        write(self.root, "app/package.json", package(dependencies={"react": "18.2.0"}))
        write(self.root, ".nvmrc", "v20.1.0")
        self.assertEqual([(p, f, v) for p, s, f, v in self.collect() if s == "REACT_NODE_ENGINE"],
                         [("app/package.json", ".nvmrc", "20.1.0")])

    def test_every_deprecated_package_gets_its_own_row_in_name_order(self):
        write(self.root, "package.json", package(
            dependencies={"react": "18.2.0", "request": "2.88.2"},
            devDependencies={"node-sass": "7.0.0", "enzyme": "3.11.0", "typescript": "5.4.0"}))
        found = [(s, v) for _p, s, _f, v in self.collect() if s == "REACT_NPM_PACKAGE_DEPRECATED"]
        self.assertEqual(found, [("REACT_NPM_PACKAGE_DEPRECATED", n) for n in ("enzyme", "node-sass", "request")])

    def test_iis_hosting_is_a_web_config_with_rewrite_rules_beside_the_project_or_its_public_folder(self):
        write(self.root, "app/package.json", package(dependencies={"react": "18.2.0"}, devDependencies={"typescript": "5"}))
        write(self.root, "app/public/web.config",
              "<configuration>\n <system.webServer>\n  <rewrite>\n   <rules/>\n  </rewrite>\n </system.webServer>\n</configuration>\n")
        rows = signals.collect(self.root, self.projects())
        iis = [r for r in rows if r["signal_name"] == "REACT_SPA_IIS_HOSTING"]
        self.assertEqual([(r["source_path"], r["value"], r["evidence"]) for r in iis],
                         [("app/public/web.config", "iis-web-config", [{"lineStart": 3, "lineEnd": 3}])])

    def test_a_web_config_without_rewrite_rules_is_not_spa_hosting(self):
        write(self.root, "package.json", package(dependencies={"react": "18.2.0"}))
        write(self.root, "web.config", "<configuration><appSettings/></configuration>")
        self.assertNotIn("REACT_SPA_IIS_HOSTING", [s for _p, s, _f, _v in self.collect()])

    def test_code_signals_go_to_the_project_that_owns_the_file(self):
        write(self.root, "package.json", package(workspaces=["packages/*"]))
        write(self.root, "packages/web/package.json", package(dependencies={"react": "18.2.0"}, devDependencies={"typescript": "5"}))
        write(self.root, "packages/api/package.json", package(dependencies={"express": "4"}))
        result = {"signals": [
            {"signal_name": "REACT_CLASS_COMPONENT", "source_path": "packages/web/src/App.tsx", "value": "App", "line_start": 4, "line_end": 20},
            {"signal_name": "REACT_ENZYME_IMPORT", "source_path": "scripts/legacy.test.js", "value": "enzyme", "line_start": 1, "line_end": 1},
        ]}
        found = [(p, s, f) for p, s, f, _v in self.collect(result) if s == "REACT_CLASS_COMPONENT"]
        self.assertEqual(found, [("packages/web/package.json", "REACT_CLASS_COMPONENT", "packages/web/src/App.tsx")])
        # the script under the workspace root belongs to the root package.json, which is no React project but still owns it
        self.assertIn(("package.json", "REACT_ENZYME_IMPORT", "scripts/legacy.test.js"),
                      [(p, s, f) for p, s, f, _v in self.collect(result)])

    def test_a_file_under_no_package_json_owns_nothing(self):
        write(self.root, "web/package.json", package(dependencies={"react": "18.2.0"}))
        result = {"signals": [{"signal_name": "REACT_CLASS_COMPONENT", "source_path": "elsewhere/App.js", "value": "A",
                               "line_start": 1, "line_end": 2}]}
        self.assertNotIn("REACT_CLASS_COMPONENT", [s for _p, s, _f, _v in self.collect(result)])

    def test_repeats_are_counted_and_evidence_is_capped(self):
        row = {"project": "p", "signal_name": "REACT_LEGACY_LIFECYCLE", "signal_category": "SOURCE_CONSTRUCT",
               "signal_type": "API_INVOCATION", "value": "componentWillMount", "source_type": "SOURCE_CODE",
               "source_path": "a.js", "evidence_kind": "FILE", "occurrence_count": 1,
               "evidence": [{"lineStart": 1, "lineEnd": 1}], "extractor": "ReactCodeExtractor", "extraction_confidence": 0.95}
        merged = signals.aggregate([dict(row) for _ in range(25)])
        self.assertEqual((len(merged), merged[0]["occurrence_count"], len(merged[0]["evidence"])), (1, 25, 20))

    def test_a_package_json_that_did_not_parse_gives_no_rows(self):
        write(self.root, "package.json", "{ not json")
        self.assertEqual(self.collect(), [])

    def test_the_rows_are_the_same_every_time(self):
        write(self.root, "package.json", package(dependencies={"react": "17.0.2", "react-scripts": "4.0.3"},
                                                 devDependencies={"enzyme": "3.11.0", "node-sass": "7.0.0"}))
        self.assertEqual(self.collect(), self.collect())

    def test_every_signal_has_the_category_and_type_the_registry_declares(self):
        import yaml
        declared = {s["name"]: (s["category"], s["type"], s["extractor"]) for s in yaml.safe_load(
            (REPO / "backend" / "app" / "seed" / "data" / "anticipated_signals.yaml").read_text(encoding="utf-8"))["signals"]}
        self.assertEqual(set(signals.SPEC), set(declared))
        for name, (category, type_, _source, _confidence) in signals.SPEC.items():
            expected_extractor = signals.REACT_CODE_EXTRACTOR if name in signals.CODE_SIGNALS else signals.NPM_PROJECT_EXTRACTOR
            self.assertEqual((category, type_, expected_extractor), declared[name], name)

    def test_the_shipped_deprecated_list_says_why_and_what_replaces_each_package(self):
        for name, entry in signals.deprecated_packages().items():
            self.assertTrue(entry["reason"] and entry["replacement"], name)


OWN = PACK / "analyzer" / "node_modules"
FRONTEND = REPO / "frontend" / "node_modules"
AVAILABLE = shutil.which("node") is not None and ((OWN / "typescript").is_dir() or (FRONTEND / "typescript").is_dir())


@unittest.skipUnless(AVAILABLE, "Node.js and the typescript package are needed (npm ci in techstacks/npm/analyzer)")
class WithTheRealAnalyzer(unittest.TestCase):
    def test_a_class_component_found_by_the_analyzer_becomes_a_row_of_its_project(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "repo"
            write(root, "package.json", package(dependencies={"react": "16.14.0"}))
            write(root, "src/Counter.jsx",
                  "import React from 'react'\nexport class Counter extends React.Component {\n  componentWillMount() {}\n  render() { return null }\n}\n")
            env = {} if (OWN / "typescript").is_dir() else {"NODE_PATH": str(FRONTEND)}
            result = analyzer.analyze(root, extra_env=env)
            npm = discovery.DISCOVERY
            projects = [npm.parse(p, root) for p in npm.find_project_files(root)]
            rows = signals.collect(root, projects, result)
        found = {(r["project"], r["signal_name"], r["value"], r["source_path"]) for r in rows}
        self.assertIn(("package.json", "REACT_CLASS_COMPONENT", "Counter", "src/Counter.jsx"), found)
        self.assertIn(("package.json", "REACT_LEGACY_LIFECYCLE", "componentWillMount", "src/Counter.jsx"), found)
        self.assertIn(("package.json", "REACT_VERSION", "16.14.0", "package.json"), found)


if __name__ == "__main__":
    unittest.main()
