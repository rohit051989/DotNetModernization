"""The goal workflow as a repository's conversion option (app.engine.options): chosen, its conversions hold only its own
input set, and a change to or from it prepares the next conversion.

A two-project repository with its own .github/workflows and CLAUDE.md (tests.conversion_option_harness) is registered
through the API by a developer on a simulated machine, with the goal workflow switched on (its settings, as an
installation's backend/.env would set them). Every job is the real one, run before the call returns. In order:

- it is offered, under its display name, only while switched on;
- chosen in the Register drawer, conversion 1 has only its inputs: no generated .claude/ and no generated GitHub Copilot
  files under .github/; the repository's own .github/workflows and CLAUDE.md stay, and the Conversion tab warns that
  Claude Code reads that CLAUDE.md during the run; its review stage is skipped by the platform, the runbook and Verify
  offer only it, and the verifier reads its work items from the branch;
- a change from Claude Code to it, on an unrun conversion and on a run one, each runs the full discovery and prepares
  the next number with only its files; the previous conversion keeps its .claude/ inputs, exactly as it was, and is
  marked superseded naming both options.

Run: python -m unittest tests.test_extensions. About six minutes: six discovery runs.
"""
import os
import unittest
from pathlib import Path
from unittest import mock

from app.engine import convert, engines, stages
from app.extensions import goal_workflow
from tests.conversion_option_harness import OptionRepositories
from tests.test_scope_change import git
from tests.tiers import slow

ON = {"GOAL_WORKFLOW_ENABLED": "true", "GOAL_WORKFLOW_NAME": "Goal flow", "GOAL_WORKFLOW_COMMAND": "plugin:create-goal",
      "GOAL_WORKFLOW_GOALS_DIR": "docs/implementation"}
ID = goal_workflow.ID
ENGAGEMENT = "t-engagement-goal-option"


@slow
class TheGoalWorkflowAsTheOption(OptionRepositories, unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.switched = [mock.patch.dict(os.environ, ON), mock.patch("app.config.settings.external_preparation_enabled", False)]
        for p in cls.switched:
            p.start()
        cls.start(ENGAGEMENT)
        cls.goal = cls.register(cls.make_repository("GoalChosen"), ID)
        cls.repo = cls.register(cls.make_repository("ClaudeFirst"), engines.CLAUDE)

    @classmethod
    def tearDownClass(cls):
        cls.stop()
        for p in cls.switched:
            p.stop()

    def tab(self, repo) -> dict:
        answer = self.request(self.ann, "GET", f"/api/repositories/{repo.id}/conversions")
        self.assertEqual(answer.status, 200, answer.body)
        return answer.json()

    def assert_goal_only(self, rec: dict) -> None:
        self.assertEqual((rec["option"], rec["optionName"]), (ID, "Goal flow"))
        self.assert_only(rec, copilot=False, claude=False, extension=ID)
        self.assertTrue(rec["extensions"][ID]["prepared"])
        self.assertEqual(rec["ownClaudeContext"], ["CLAUDE.md"])
        runbook = Path(rec["runbook"]).read_text(encoding="utf-8")
        self.assertIn("## C. Goal flow", runbook)
        self.assertIn("**Conversion option: Goal flow. Follow section C.**", runbook)
        for other in ("## A. GitHub Copilot", "## B. Claude Code", "## Review, with"):
            self.assertNotIn(other, runbook)
        self.assertIn("None: this conversion's option has no stage before the conversion.", runbook)

    def test_1_it_is_offered_under_its_display_name_only_while_switched_on(self):
        offered = self.request(self.ann, "GET", "/api/conversion-options").json()
        self.assertEqual(offered[-1], {"id": ID, "name": "Goal flow"})
        with mock.patch.dict(os.environ, {"GOAL_WORKFLOW_ENABLED": "false"}):
            off = self.request(self.ann, "GET", "/api/conversion-options").json()
            self.assertEqual([o["id"] for o in off], [engines.COPILOT, engines.CLAUDE])
            refused = self.change_option(self.repo, ID, 1)
            self.assertEqual((refused.status, refused.code), (422, "OPTION"), refused.body)

    def test_2_chosen_at_registration_conversion_1_has_only_its_inputs_and_the_repositorys_own_files(self):
        rec = self.records(self.goal)[1]
        self.assert_goal_only(rec)
        self.assertEqual(git(Path(rec["worktree"]), "log", "-1", "--format=%s", rec["head"]),
                         "Add generated conversion inputs for Goal flow (do not edit)")
        entry = self.tab(self.goal)["conversions"][0]
        self.assertEqual(entry["own_claude_context"], ["CLAUDE.md"])
        self.assertEqual(entry["assistants"], {ID: "Goal flow"})
        self.assertIsNone(entry["opening_message"])
        self.assertEqual([x["id"] for x in entry["extensions"]], [ID])
        self.assertEqual(entry["stage_runbooks"], {})                         # no review stage: the conversion is current
        review = entry["stages"][0]
        self.assertEqual((review["stage"], review["status"]), (stages.REVIEW, stages.SKIPPED))
        self.assertIn("Goal flow, this conversion's option, has no stage before the conversion", review["reason"])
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

    def test_3_a_change_from_claude_code_on_an_unrun_conversion_prepares_the_next_with_only_its_files(self):
        one = self.records(self.repo)[1]
        self.assert_only(one, copilot=False, claude=True)
        kept = self.fingerprint(self.repo, one)
        discoveries = len(self.executions(self.repo))
        answer = self.change_option(self.repo, ID, 1)
        self.assertEqual(answer.status, 200, answer.body)
        self.assertEqual((answer.json()["conversion"], answer.json()["supersedes"]), (2, 1))
        self.completed(answer.json()["job_execution_id"])
        self.assertEqual(len(self.executions(self.repo)), discoveries + 1)          # the full discovery
        self.assert_superseded(2, 1, kept)

    def test_4_a_change_from_claude_code_on_a_run_conversion_prepares_the_next_and_keeps_its_work(self):
        back = self.change_option(self.repo, engines.CLAUDE, 2)
        self.assertEqual(back.status, 200, back.body)
        self.completed(back.json()["job_execution_id"])
        three = self.records(self.repo)[3]
        self.assert_only(three, copilot=False, claude=True)
        self.assertEqual(three["supersededBy"] if "supersededBy" in three else None, None)
        converted = self.run_conversion(three)
        kept = self.fingerprint(self.repo, three)
        answer = self.change_option(self.repo, ID, 3)
        self.assertEqual(answer.status, 200, answer.body)
        self.completed(answer.json()["job_execution_id"])
        old = self.assert_superseded(4, 3, kept)
        self.assertEqual(git(Path(old["worktree"]), "rev-parse", "HEAD"), converted)
        self.assertEqual(convert.status(old)["state"], "run")

    def assert_superseded(self, number: int, previous: int, kept: dict) -> dict:
        records = self.records(self.repo)
        self.assertEqual(max(records), number)
        new, old = records[number], records[previous]
        self.assert_goal_only(new)
        self.assert_only(old, copilot=False, claude=True)                          # keeps its .claude/ inputs
        by = old["supersededBy"]
        self.assertEqual((by["number"], by["reason"], by["fromName"], by["toName"]), (number, "option changed", "Claude Code", "Goal flow"))
        after = self.fingerprint(self.repo, old)
        self.assertEqual({k: v for k, v in after["files"].items() if k != convert.RECORD},
                         {k: v for k, v in kept["files"].items() if k != convert.RECORD})
        self.assertEqual({k: after[k] for k in ("branch", "status", "stages")}, {k: kept[k] for k in ("branch", "status", "stages")})
        entry = next(c for c in self.tab(self.repo)["conversions"] if c["number"] == previous)
        self.assertEqual((entry["superseded_by"]["fromName"], entry["superseded_by"]["toName"]), ("Claude Code", "Goal flow"))
        self.assertEqual(entry["assistants"], {engines.CLAUDE: "Claude Code"})
        return old


if __name__ == "__main__":
    unittest.main()
