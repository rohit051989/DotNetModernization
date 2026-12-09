"""Tech stacks as packs behind one switch (app.techstacks): the .NET path is the default and is bypassed to unchanged."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from pydantic import ValidationError

from app.config import Settings, TechStackId, parse_tech_stacks, settings
from app.techstacks import registry as registry_module
from app.techstacks.registry import BUILT_IN, load_registry


def make_pack(root: Path, pack_id: str, body: str | None = None) -> None:
    folder = root / pack_id
    folder.mkdir(parents=True)
    (folder / "techstack.yaml").write_text(
        body if body is not None else
        f"id: {pack_id}\ndisplay_name: Sample {pack_id}\nproject_languages: [typescript]\npackage_manager: npm\n"
        "markers: [package.json]\n", encoding="utf-8")


class EnabledSettingTests(unittest.TestCase):
    """ENABLED_TECH_STACKS accepts only TechStackId's names, and .NET is always among them."""

    def settings(self, value: str | None = None) -> Settings:
        extra = {} if value is None else {"enabled_tech_stacks": value}
        with mock.patch.dict(os.environ, {}, clear=False):  # neither this machine's environment nor its backend/.env
            os.environ.pop("ENABLED_TECH_STACKS", None)
            return Settings(_env_file=None, db_name="x", runs_dir="C:/outside", **extra)

    def test_the_default_is_dotnet_alone(self):
        s = self.settings()
        self.assertEqual(s.enabled_tech_stacks, "dotnet")
        self.assertEqual(s.tech_stacks, (TechStackId.DOTNET,))
        self.assertEqual(s.enabled_tech_stacks_list, [])

    def test_an_existing_value_keeps_working_without_an_edit(self):
        # Rule 15: what an installation's backend/.env says today, empty or "npm", reads as before, with .NET added.
        self.assertEqual(self.settings("").tech_stacks, (TechStackId.DOTNET,))
        self.assertEqual(self.settings("npm").tech_stacks, (TechStackId.DOTNET, TechStackId.NPM))

    def test_names_are_trimmed_lowercased_and_stored_normalised(self):
        s = self.settings(" NPM , npm,DotNet ")
        self.assertEqual(s.enabled_tech_stacks, "dotnet,npm")
        self.assertEqual(s.enabled_tech_stacks_list, ["npm"])

    def test_a_name_that_is_not_a_tech_stack_is_refused_naming_the_accepted_ones(self):
        for wrong in ("react", "nmp", ".net", "dotnet,java"):
            with self.subTest(wrong), self.assertRaises(ValidationError) as caught:
                self.settings(wrong)
            self.assertIn("use dotnet, npm", str(caught.exception))

    def test_parse_puts_dotnet_first_and_lists_each_once(self):
        self.assertEqual(parse_tech_stacks("npm,dotnet,npm"), (TechStackId.DOTNET, TechStackId.NPM))


class EnumMatchesPacksTests(unittest.TestCase):
    """Every member but .NET is a pack on disk, and every pack on disk is a member: the names cannot drift apart."""

    def test_members_and_pack_folders_agree(self):
        packs = Path(settings.platform_root) / "techstacks"
        on_disk = {p.name for p in packs.iterdir() if (p / "techstack.yaml").is_file()}
        self.assertEqual({m.value for m in TechStackId} - {TechStackId.DOTNET.value}, on_disk)


class StepEnvironmentTests(unittest.TestCase):
    """The step programs cannot read backend/.env, so the backend puts the setting in their environment."""

    def test_the_setting_is_exported_normalised(self):
        from app import config
        with mock.patch.dict(os.environ, {}, clear=False):
            config.apply_tech_stacks(Settings(db_name="x", runs_dir="C:/outside", enabled_tech_stacks=" NPM,dotnet "))
            self.assertEqual(os.environ["ENABLED_TECH_STACKS"], "npm")
            config.apply_tech_stacks(Settings(db_name="x", runs_dir="C:/outside", enabled_tech_stacks=""))
            self.assertEqual(os.environ["ENABLED_TECH_STACKS"], "")


class RegistryTests(unittest.TestCase):
    def test_only_dotnet_when_nothing_is_enabled_even_with_a_pack_on_disk(self):
        with tempfile.TemporaryDirectory() as tmp:
            make_pack(Path(tmp), "npm")
            reg = load_registry(Path(tmp), [])
        self.assertEqual(reg.ids(), [BUILT_IN])
        self.assertEqual(reg.problems, ())

    def test_a_pack_is_loaded_only_when_present_and_enabled(self):
        with tempfile.TemporaryDirectory() as tmp:
            make_pack(Path(tmp), "npm")
            reg = load_registry(Path(tmp), ["npm"])
        self.assertEqual(reg.ids(), [BUILT_IN, "npm"])
        self.assertEqual(reg.get("npm").display_name, "Sample npm")

    def test_enabled_without_a_pack_is_reported_and_dotnet_keeps_working(self):
        with tempfile.TemporaryDirectory() as tmp:
            reg = load_registry(Path(tmp), ["npm"])
        self.assertEqual(reg.ids(), [BUILT_IN])
        self.assertEqual(len(reg.problems), 1)
        self.assertIn("no pack", reg.problems[0])

    def test_a_broken_manifest_is_reported_not_raised(self):
        with tempfile.TemporaryDirectory() as tmp:
            make_pack(Path(tmp), "npm", "id: other\ndisplay_name: X\n")
            reg = load_registry(Path(tmp), ["npm"])
        self.assertEqual(reg.ids(), [BUILT_IN])
        self.assertIn("must equal the folder name", reg.problems[0])

    def test_a_legacy_project_is_dotnet(self):
        reg = load_registry(Path("nowhere"), [])
        self.assertTrue(reg.is_enabled(None))
        self.assertTrue(reg.is_enabled("dotnet"))
        self.assertFalse(reg.is_enabled("npm"))

    def test_the_process_registry_reads_the_setting_and_can_be_reset(self):
        registry_module.reset_registry()
        try:
            with mock.patch.object(settings, "enabled_tech_stacks", ""):
                self.assertEqual(registry_module.registry().ids(), [BUILT_IN])
        finally:
            registry_module.reset_registry()


class MigrationTests(unittest.TestCase):
    def test_the_migrations_form_one_chain_and_only_add(self):
        from alembic.config import Config
        from alembic.script import ScriptDirectory
        backend = Path(__file__).resolve().parents[1]
        config = Config(str(backend / "alembic.ini"))
        config.set_main_option("script_location", str(backend / "alembic"))
        script = ScriptDirectory.from_config(config)
        self.assertEqual(len(script.get_heads()), 1)
        for name in ("e1a7c3d9b5f2_tech_stacks_table", "f3b9d2e6a8c4_tech_stack_columns"):
            text = (backend / "alembic" / "versions" / f"{name}.py").read_text(encoding="utf-8")
            upgrade = text.split("def upgrade")[1].split("def downgrade")[0]
            self.assertNotIn("drop_", upgrade, f"{name} must only add (CLAUDE.md rules 4 and 15)")
            self.assertNotIn("alter_column", upgrade)


if __name__ == "__main__":
    unittest.main()


def _load(name: str, path: Path, package_folder: Path | None = None):
    import importlib.util
    import sys

    spec = importlib.util.spec_from_file_location(
        name, path, submodule_search_locations=[str(package_folder)] if package_folder else None)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


class ParsersAgreeTests(unittest.TestCase):
    """ENABLED_TECH_STACKS is read in three places: the backend, step-002's discovery and step-003's dispatcher (step
    programs cannot import the backend). One table of values holds the three to the same answer."""

    TABLE = ["", "npm", " NPM ", "npm,npm", "dotnet", "dotnet,npm", "DotNet , npm ,", ",,"]

    @classmethod
    def setUpClass(cls):
        root = Path(__file__).resolve().parents[2] / "steps"
        step2 = root / "step-002-solution-discovery" / "discovery"
        _load("parsers_agree_step2", step2 / "__init__.py", step2)
        cls.step2 = _load("parsers_agree_step2.stacks", step2 / "stacks.py")
        cls.step3 = _load("parsers_agree_step3_dispatch", root / "step-003-fingerprinting" / "dispatch.py")

    def test_the_three_parsers_give_the_same_stacks(self):
        for value in self.TABLE:
            with self.subTest(value=value):
                backend = [m.value for m in parse_tech_stacks(value) if m is not TechStackId.DOTNET]
                environ = {"ENABLED_TECH_STACKS": value}
                self.assertEqual(self.step2.enabled_ids(environ), backend)
                self.assertEqual(self.step3.enabled_stacks(environ), backend)
