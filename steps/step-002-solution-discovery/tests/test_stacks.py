"""The per-stack project discovery (discovery/stacks.py): .NET behind the interface, packs loaded only when enabled."""

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from discovery import project_parser, stacks

GOOD_PACK = """
from pathlib import Path


class NpmDiscovery:
    stack_id = "npm"

    def find_project_files(self, repo_root):
        return sorted(repo_root.rglob("package.json"))

    def parse(self, path, repo_root):
        return {"relative_path": path.relative_to(repo_root).as_posix()}


DISCOVERY = NpmDiscovery()
"""


def make_pack(root: Path, stack_id: str, source: str) -> None:
    folder = root / stack_id
    folder.mkdir(parents=True)
    (folder / "discovery.py").write_text(source, encoding="utf-8")


class EnabledIdsTests(unittest.TestCase):
    """The same cases as the backend's EnabledSettingTests: both read the one setting the same way."""

    def parse(self, value):
        return stacks.enabled_ids({stacks.ENV_NAME: value})

    def test_empty_by_default(self):
        self.assertEqual(stacks.enabled_ids({}), [])
        self.assertEqual(self.parse(""), [])

    def test_ids_are_trimmed_lowercased_and_sorted(self):
        self.assertEqual(self.parse(" NPM , java,npm "), ["java", "npm"])

    def test_dotnet_is_never_listed(self):
        self.assertEqual(self.parse("dotnet,npm"), ["npm"])


class DotnetDiscoveryTests(unittest.TestCase):
    def test_it_is_the_steps_own_parser(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "App").mkdir()
            project = root / "App" / "App.csproj"
            project.write_text('<Project Sdk="Microsoft.NET.Sdk"><PropertyGroup><TargetFramework>net8.0</TargetFramework>'
                               "</PropertyGroup></Project>", encoding="utf-8")
            (root / "package.json").write_text("{}", encoding="utf-8")
            discovery = stacks.dotnet()
            self.assertEqual(discovery.stack_id, "dotnet")
            self.assertEqual(discovery.find_project_files(root), project_parser.find_project_files(root))
            self.assertEqual(discovery.parse(project, root), project_parser.parse(project, root))
            self.assertEqual([p.name for p in discovery.find_project_files(root)], ["App.csproj"])


class PackLoadingTests(unittest.TestCase):
    def load(self, tmp, enabled):
        return stacks.load_packs({stacks.ENV_NAME: enabled}, Path(tmp))

    def test_nothing_is_loaded_when_nothing_is_enabled_even_with_a_pack_on_disk(self):
        with tempfile.TemporaryDirectory() as tmp:
            make_pack(Path(tmp), "npm", GOOD_PACK)
            self.assertEqual(self.load(tmp, ""), ([], []))

    def test_an_enabled_pack_is_loaded(self):
        with tempfile.TemporaryDirectory() as tmp:
            make_pack(Path(tmp), "npm", GOOD_PACK)
            found, problems = self.load(tmp, "npm")
        self.assertEqual([d.stack_id for d in found], ["npm"])
        self.assertEqual(problems, [])

    def test_the_real_npm_pack_loads_when_enabled_and_not_otherwise(self):
        found, problems = stacks.load_packs({stacks.ENV_NAME: "npm"})
        self.assertEqual(problems, [])
        self.assertEqual([d.stack_id for d in found], ["npm"])
        self.assertEqual(stacks.load_packs({}), ([], []))

    def test_an_enabled_stack_without_a_pack_is_reported(self):
        with tempfile.TemporaryDirectory() as tmp:
            found, problems = self.load(tmp, "npm")
        self.assertEqual(found, [])
        self.assertIn("does not exist", problems[0])

    def test_a_pack_that_fails_to_load_is_reported_not_raised(self):
        with tempfile.TemporaryDirectory() as tmp:
            make_pack(Path(tmp), "npm", "raise RuntimeError('boom')")
            found, problems = self.load(tmp, "npm")
        self.assertEqual(found, [])
        self.assertIn("boom", problems[0])

    def test_a_pack_whose_id_differs_from_its_folder_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            make_pack(Path(tmp), "npm", GOOD_PACK.replace('stack_id = "npm"', 'stack_id = "other"'))
            found, problems = self.load(tmp, "npm")
        self.assertEqual(found, [])
        self.assertIn("must equal the folder name", problems[0])


if __name__ == "__main__":
    unittest.main()
