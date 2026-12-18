"""Preparing an npm conversion (app.engine.convert_stack) in a real throwaway git repository, with no database: the branch and
worktree, both engines' inputs committed, the record, the runbook and both openings. The model is built by hand."""
import subprocess
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from app.conversion import gitops
from app.engine import convert, convert_stack, engines
from app.engine.inputs import selfcontained
try:
    from tests.test_engine_stack import model      # as the suite runs it
except (ImportError, AssertionError):                                     # run as a file, without the test schema
    from test_engine_stack import model


def git(root, *args):
    return subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, check=True).stdout.strip()


class Prepare(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.root = self.tmp / "checkout"
        (self.root / "web" / "src").mkdir(parents=True)
        (self.root / "web" / "package.json").write_text('{"name":"web","scripts":{"build":"vite build","test":"vitest run"}}', encoding="utf-8")
        (self.root / "web" / "src" / "App.tsx").write_text("export class App {}\n", encoding="utf-8")
        subprocess.run(["git", "init", "-q", str(self.root)], check=True)
        git(self.root, "config", "user.email", "t@example.com")
        git(self.root, "config", "user.name", "T")
        git(self.root, "add", ".")
        git(self.root, "commit", "-q", "-m", "start")
        self.commit = git(self.root, "rev-parse", "HEAD")
        self.repository = SimpleNamespace(engagement_id="client-a", slug="shop", local_path=str(self.root), ingest_commit_sha=self.commit,
                                          last_scanned_at=None)
        self.model = model()
        # Patched, so later tests in the same process see the real runs folder again (as the verifier's own RUNS does).
        self.patches = [mock.patch.object(convert.planner, "RUNS", self.tmp / "runs"),
                        mock.patch.object(selfcontained, "vocabulary", lambda db: self.model["vocabulary"]),
                        mock.patch.object(convert.siblings, "detect", lambda root: [])]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in self.patches:
            p.stop()

    def prepare(self, refresh=False, latest=None, number=1):
        folder = convert.conversions_dir("client-a", "shop") / str(number)
        return convert_stack._prepare_on(None, self.repository, self.model, self.root, latest, self.commit, "Upgrade it.", None,
                                         refresh, number, folder, folder / "wt", f"conversion/{number}", [])

    def test_prepares_a_branch_with_both_engines_inputs_committed(self):
        record = self.prepare()
        worktree = Path(record["worktree"])
        self.assertEqual(record["action"], "prepared")
        self.assertEqual(record["techStack"], "npm")
        self.assertEqual(git(worktree, "branch", "--show-current"), "conversion/1")
        committed = git(worktree, "ls-tree", "-r", "--name-only", "HEAD").splitlines()
        self.assertIn(".github/copilot-instructions.md", committed)
        self.assertIn(".claude/CLAUDE.md", committed)
        self.assertIn(".claude/skills/applying-class-to-function/SKILL.md", committed)
        self.assertEqual(git(worktree, "status", "--porcelain"), "")
        self.assertEqual(convert.work_item_names(record), ["applying-class-to-function"])
        self.assertTrue(all(record["engines"][e]["prepared"] for e in engines.ENGINES))

    def test_runbook_and_openings_are_npm_and_never_dotnet(self):
        record = self.prepare()
        self.assertEqual(convert.record("client-a", "shop", 1)["techStack"], "npm")
        runbook = Path(record["runbook"]).read_text(encoding="utf-8")
        self.assertIn("npm --prefix web run build", runbook)
        self.assertIn("VS Code", runbook)
        self.assertNotIn("Visual Studio", runbook)
        for engine in engines.ENGINES:
            opening = convert.opening_for(record, engine)
            self.assertIn("npm --prefix web test", opening)
            self.assertNotIn("dotnet", opening.lower())
        self.assertIn(".claude/CLAUDE.md", convert.opening_for(record, engines.CLAUDE))
        self.assertIn(".github/upgrades/skills", convert.opening_for(record, engines.COPILOT))

    def test_status_is_prepared_then_verification_is_refused_for_now(self):
        record = self.prepare()
        self.assertEqual(convert.status(record)["state"], "prepared")
        self.assertIn("React / npm", convert.verify_refusal(record))

    def test_refresh_moves_back_onto_the_baseline_and_keeps_the_number(self):
        first = self.prepare()
        again = self.prepare(refresh=True, latest=first)
        self.assertEqual((again["action"], again["number"]), ("refreshed", 1))
        self.assertEqual(git(Path(again["worktree"]), "status", "--porcelain"), "")

    def test_a_failed_creation_leaves_nothing(self):
        with mock.patch.object(convert_stack, "build_both", side_effect=RuntimeError("boom")):
            folder = convert.conversions_dir("client-a", "shop") / "1"
            with self.assertRaises(RuntimeError):
                try:
                    self.prepare()
                except BaseException:
                    convert._undo_creation(None, self.root, folder, folder / "wt", "conversion/1", None)
                    raise
        self.assertFalse((convert.conversions_dir("client-a", "shop") / "1").exists())
        self.assertEqual(git(self.root, "branch", "--list", "conversion/1"), "")


if __name__ == "__main__":
    unittest.main()
