"""The goal workflow as a conversion mode (app.engine.modes): its conversions hold only its own input set, and a change to
or from it prepares the next conversion.

A two-project repository with its own .github/workflows and CLAUDE.md (tests.conversion_mode_harness) is registered
through the API by a developer on a simulated machine, with the goal workflow switched on and CONVERSION_MODES naming
both modes, as an installation's backend/.env would set them. Every job is the real one, run before the call returns.
In order:

- it is offered, under its display name, only while switched on; preflight refuses it when it is not, and when the
  extension is not present;
- registered in its mode, conversion 1 has only its inputs: no generated .claude/ and no generated GitHub Copilot files
  under .github/; the repository's own .github/workflows and CLAUDE.md stay, and the Conversion tab warns that Claude
  Code reads that CLAUDE.md during the run; its review stage is skipped by the platform, the runbook and Verify offer
  only it, and the verifier reads its work items from the branch;
- from ai-assistant to it, on an unrun conversion and on a run one, a rescan in its mode runs the full discovery and
  prepares the next number with only its files; the previous conversion keeps its .claude/ and Copilot inputs, exactly
  as it was, and is marked superseded with both modes named.

Run: python -m unittest tests.test_extensions. About six minutes: five discovery runs.
"""
import importlib.util
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from app.engine import convert, engines, modes, stages
from app.extensions import goal_workflow
from tests.conversion_mode_harness import ModeRepositories, configured
from tests.test_scope_change import git
from tests.tiers import slow

ON = {"GOAL_WORKFLOW_ENABLED": "true", "GOAL_WORKFLOW_NAME": "Goal flow", "GOAL_WORKFLOW_COMMAND": "plugin:create-goal",
      "GOAL_WORKFLOW_GOALS_DIR": "docs/implementation"}
ID = goal_workflow.ID
ENGAGEMENT = "t-engagement-goal-mode"
OWN_COMMAND = ".claude/commands/build.md"
PREFLIGHT = Path(__file__).resolve().parents[5] / "scripts" / "preflight.py"


def preflight_module():
    spec = importlib.util.spec_from_file_location("preflight_goal_mode", PREFLIGHT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class PreflightRefusesTheGoalWorkflowMode(unittest.TestCase):
    """CONVERSION_MODES naming it where it is switched off, or where the extension is not present, stops bootstrap."""

    def check(self, preflight, cfg: dict) -> list:
        preflight.results.clear()
        with mock.patch("builtins.print"):
            preflight.conversion_modes(cfg)
        return list(preflight.results)

    def test_switched_off_or_absent_it_is_missing(self):
        preflight = preflight_module()
        on = self.check(preflight, {"CONVERSION_MODES": f"{modes.AI},{ID}", **ON})
        self.assertEqual([r[0] for r in on], [True], on)
        off = self.check(preflight, {"CONVERSION_MODES": f"{modes.AI},{ID}", **ON, "GOAL_WORKFLOW_ENABLED": "false"})
        self.assertEqual([r[0] for r in off], [False], off)
        self.assertIn(f"'{ID}' names an extension that is not enabled", off[0][2])
        with tempfile.TemporaryDirectory() as empty:                  # an installation without the extension
            (Path(empty) / "app" / "extensions").mkdir(parents=True)
            with mock.patch.object(preflight, "BACKEND", Path(empty)):
                absent = self.check(preflight, {"CONVERSION_MODES": f"{modes.AI},{ID}", **ON})
        self.assertEqual([r[0] for r in absent], [False], absent)
        self.assertIn(f"'{ID}' is not a conversion mode here: use ai-assistant", absent[0][2])


@slow
class TheGoalWorkflowAsAMode(ModeRepositories, unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.switched = [mock.patch.dict(os.environ, ON), mock.patch("app.config.settings.external_preparation_enabled", False),
                        configured(f"{modes.AI},{ID}")]
        for p in cls.switched:
            p.start()
        cls.start(ENGAGEMENT)
        # Its own .claude/ folder too: Claude Code reads it during the run, as it reads CLAUDE.md.
        cls.goal = cls.register(cls.make_repository("GoalFirst", extra={OWN_COMMAND: "Build with dotnet build.\n"}), ID)
        cls.repo = cls.register(cls.make_repository("AssistantFirst"), modes.AI)

    @classmethod
    def tearDownClass(cls):
        cls.stop()
        for p in reversed(cls.switched):
            p.stop()

    def tab(self, repo) -> dict:
        answer = self.request(self.ann, "GET", f"/api/repositories/{repo.id}/conversions")
        self.assertEqual(answer.status, 200, answer.body)
        return answer.json()

    def assert_goal_only(self, rec: dict, own: tuple = ("CLAUDE.md",)) -> None:
        self.assertEqual((rec["mode"], rec["modeName"]), (ID, "Goal flow"))
        self.assert_only(rec, copilot=False, claude=False, extension=ID)
        self.assertTrue(rec["extensions"][ID]["prepared"])
        self.assertEqual(rec["ownClaudeContext"], list(own))
        runbook = Path(rec["runbook"]).read_text(encoding="utf-8")
        self.assertIn("## C. Goal flow", runbook)
        self.assertIn("**Conversion mode: Goal flow. Follow section C.**", runbook)
        for other in ("## A. GitHub Copilot", "## B. Claude Code", "## Review, with"):
            self.assertNotIn(other, runbook)
        self.assertIn("None: this conversion's mode has no stage before the conversion.", runbook)

    def test_1_it_is_offered_under_its_display_name_only_while_switched_on(self):
        offered = self.request(self.ann, "GET", "/api/conversion-modes").json()
        self.assertEqual(offered["modes"], [{"id": modes.AI, "name": modes.AI_NAME}, {"id": ID, "name": "Goal flow"}])
        with mock.patch.dict(os.environ, {"GOAL_WORKFLOW_ENABLED": "false"}):
            off = self.request(self.ann, "GET", "/api/conversion-modes").json()
            self.assertEqual((off["modes"], off["asks"]), ([{"id": modes.AI, "name": modes.AI_NAME}], False))
            refused = self.rescan(self.repo, ID)
            self.assertEqual((refused.status, refused.code), (422, "MODE"), refused.body)

    def test_2_registered_in_its_mode_conversion_1_has_only_its_inputs_and_the_repositorys_own_files(self):
        rec = self.records(self.goal)[1]
        self.assert_goal_only(rec, ("CLAUDE.md", ".claude/"))
        # The repository's own .claude/ file is as committed, and no generated one sits beside it.
        self.assertEqual(self.committed(Path(rec["worktree"]), (".claude",)), [OWN_COMMAND])
        self.assertEqual(git(Path(rec["worktree"]), "log", "-1", "--format=%s", rec["head"]),
                         "Add generated conversion inputs for Goal flow (do not edit)")
        entry = self.tab(self.goal)["conversions"][0]
        self.assertEqual(entry["own_claude_context"], ["CLAUDE.md", ".claude/"])
        self.assertEqual(entry["assistants"], {ID: "Goal flow"})
        self.assertIsNone(entry["opening_message"])
        self.assertEqual([x["id"] for x in entry["extensions"]], [ID])
        self.assertEqual(entry["stage_runbooks"], {})                         # no review stage: the conversion is current
        review = entry["stages"][0]
        self.assertEqual((review["stage"], review["status"]), (stages.REVIEW, stages.SKIPPED))
        self.assertIn("Goal flow, this conversion's mode, has no stage before the conversion", review["reason"])
        self.assertEqual(entry["current_stage"], stages.CONVERSION)
        # The verifier reads its work items from the branch, as GitHub Copilot's rendering has them.
        from app import extensions
        from app.engine import verifier
        from app.engine.verifier import packages

        root = Path(self.goal.local_path)
        items = extensions.work_items_at(root, rec["head"], ID)
        self.assertTrue(items)
        self.assertTrue(all(name.startswith("applying-") for name in items), sorted(items))
        self.assertEqual(sorted(verifier.instruction_files(root, rec["head"], ID)), sorted(f"{n}.md" for n in items))
        self.assertEqual(packages.inputs_commit(root, rec["baseline"], rec["head"]), rec["head"])
        # Verify offers only its assistant.
        self.run_conversion(rec)
        refused = self.request(self.ann, "POST", f"/api/repositories/{self.goal.id}/conversions/1/verify",
                               {"assistant": engines.CLAUDE})
        self.assertEqual((refused.status, refused.code), (422, "UNKNOWN_ENGINE"), refused.body)

    def test_3_from_ai_assistant_on_an_unrun_conversion_a_rescan_in_its_mode_prepares_the_next(self):
        one = self.records(self.repo)[1]
        self.assert_only(one, copilot=True, claude=True)
        kept = self.fingerprint(self.repo, one)
        discoveries = len(self.executions(self.repo))
        self.launched(self.rescan(self.repo, ID))
        self.assertEqual(len(self.executions(self.repo)), discoveries + 1)          # the full discovery
        self.assert_superseded(2, 1, kept)

    def test_4_from_ai_assistant_on_a_run_conversion_it_prepares_the_next_and_keeps_its_work(self):
        self.launched(self.start_next(self.repo, modes.AI))
        three = self.records(self.repo)[3]
        self.assert_only(three, copilot=True, claude=True)
        self.assertIsNone(three.get("supersededBy"))
        converted = self.run_conversion(three)
        kept = self.fingerprint(self.repo, three)
        self.launched(self.rescan(self.repo, ID))
        old = self.assert_superseded(4, 3, kept)
        self.assertEqual(git(Path(old["worktree"]), "rev-parse", "HEAD"), converted)
        self.assertEqual(convert.status(old)["state"], "run")

    def assert_superseded(self, number: int, previous: int, kept: dict) -> dict:
        records = self.records(self.repo)
        self.assertEqual(max(records), number)
        new, old = records[number], records[previous]
        self.assert_goal_only(new)
        self.assert_only(old, copilot=True, claude=True)                           # keeps its .claude/ and Copilot inputs
        by = old["supersededBy"]
        self.assertEqual((by["number"], by["reason"], by["mode"]["fromName"], by["mode"]["toName"]),
                         (number, "mode changed", modes.AI_NAME, "Goal flow"))
        after = self.fingerprint(self.repo, old)
        self.assertEqual({k: v for k, v in after["files"].items() if k != convert.RECORD},
                         {k: v for k, v in kept["files"].items() if k != convert.RECORD})
        self.assertEqual({k: after[k] for k in ("branch", "status", "stages")}, {k: kept[k] for k in ("branch", "status", "stages")})
        entry = next(c for c in self.tab(self.repo)["conversions"] if c["number"] == previous)
        self.assertEqual((entry["superseded_by"]["mode"]["fromName"], entry["superseded_by"]["mode"]["toName"]),
                         (modes.AI_NAME, "Goal flow"))
        self.assertEqual(entry["assistants"], {engines.COPILOT: "GitHub Copilot", engines.CLAUDE: "Claude Code"})
        return old


if __name__ == "__main__":
    unittest.main()
