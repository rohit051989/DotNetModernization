"""The npm pack's project discovery: package.json files, with React and TypeScript recognised."""
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

PACK = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("npm_pack_discovery", PACK / "discovery.py")
discovery = importlib.util.module_from_spec(spec)
spec.loader.exec_module(discovery)


def write(root: Path, relative: str, text: str) -> None:
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


class NpmDiscoveryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / "repo"
        self.root.mkdir()
        self.npm = discovery.DISCOVERY

    def test_the_manifest_matches_the_folder(self):
        import yaml
        manifest = yaml.safe_load((PACK / "techstack.yaml").read_text(encoding="utf-8"))
        self.assertEqual(manifest["id"], PACK.name)
        self.assertEqual(manifest["id"], self.npm.stack_id)

    def test_finds_every_package_json_except_installed_and_built_output(self):
        write(self.root, "package.json", "{}")
        write(self.root, "web/package.json", "{}")
        write(self.root, "node_modules/left-pad/package.json", "{}")
        write(self.root, "web/dist/package.json", "{}")
        found = [p.relative_to(self.root).as_posix() for p in self.npm.find_project_files(self.root)]
        self.assertEqual(found, ["package.json", "web/package.json"])

    def test_a_react_typescript_app(self):
        write(self.root, "app/package.json", json.dumps({
            "name": "shop-web", "workspaces": ["packages/*"],
            "scripts": {"test": "jest", "build": "vite build"},
            "dependencies": {"react": "^17.0.2", "react-dom": "^17.0.2"},
            "devDependencies": {"typescript": "^5.4.0", "enzyme": "3.11.0"}}))
        project = self.npm.parse(self.root / "app" / "package.json", self.root)
        self.assertEqual((project["tech_stack_id"], project["name"], project["relative_path"]),
                         ("npm", "shop-web", "app/package.json"))
        self.assertEqual((project["framework"], project["framework_version"], project["language"]),
                         ("react", "^17.0.2", "typescript"))
        self.assertTrue(project["is_workspace_root"])
        self.assertEqual(project["scripts"], ["build", "test"])
        self.assertEqual([(p["package_name"], p["declaration_source"]) for p in project["packages"]],
                         [("react", "dependencies"), ("react-dom", "dependencies"),
                          ("enzyme", "devDependencies"), ("typescript", "devDependencies")])

    def test_a_plain_javascript_project_is_not_react(self):
        write(self.root, "package.json", json.dumps({"dependencies": {"express": "4.19.2"}}))
        project = self.npm.parse(self.root / "package.json", self.root)
        self.assertEqual((project["framework"], project["language"]), (None, "javascript"))
        self.assertEqual(project["name"], "repo")

    def test_react_only_in_devdependencies_is_not_the_framework(self):
        write(self.root, "package.json", json.dumps({"devDependencies": {"react": "18.2.0"}}))
        self.assertIsNone(self.npm.parse(self.root / "package.json", self.root)["framework"])

    def test_tsconfig_marks_typescript(self):
        write(self.root, "package.json", "{}")
        write(self.root, "tsconfig.json", "{}")
        self.assertEqual(self.npm.parse(self.root / "package.json", self.root)["language"], "typescript")

    def test_a_broken_package_json_is_a_failed_project_not_an_exception(self):
        write(self.root, "package.json", "{ not json")
        project = self.npm.parse(self.root / "package.json", self.root)
        self.assertEqual(project["parse_status"], "failed")
        self.assertTrue(project["parse_warnings"][0].startswith("parse failed"))

    def test_a_non_string_version_is_malformed_not_fatal(self):
        write(self.root, "package.json", json.dumps({"dependencies": {"left-pad": 1}}))
        package = self.npm.parse(self.root / "package.json", self.root)["packages"][0]
        self.assertTrue(package["is_malformed"])


if __name__ == "__main__":
    unittest.main()
