"""One conversion option per repository (app.engine.options; 36-COPILOT-ENHANCED-CONVERSION Part Q, "One conversion
option per repository"), with GitHub Copilot and Claude Code. An installation-specific extension's option is proved by
that extension's own tests.

A two-project repository with its own .github/workflows and CLAUDE.md is registered through the API, as the Register
drawer does, by a developer on a simulated machine (tests.conversion_option_harness); every job is the real one, run
before the call returns. The tests run in order:

- registered with Claude Code: conversion 1 holds only Claude Code's inputs, runbook section and review stage; the
  repository's own .github/workflows and CLAUDE.md stay; Verify offers only Claude Code;
- a rescan, Start the next conversion and a scope change take no option and use the saved one;
- choosing the same option again changes nothing;
- a change is version-checked, refused while a discovery runs, for someone who is not the owner, for an admin on another
  machine, and for an option this machine does not offer;
- a change on an unrun conversion, and on a run one, each runs the full discovery and prepares the next number with
  only the new option's inputs; the previous one is kept exactly as it was (its files, branch, worktree and stages),
  with its own option's inputs, and marked superseded naming both options; the Activity tab records the change;
- without an extension, the options are GitHub Copilot and Claude Code;
- a repository registered with no option behaves as before (every input set) until a person chooses: the first choice
  prepares nothing, and the next rescan refreshes its unrun conversion in place with only the chosen option's inputs.

Uses stdlib unittest. About eight minutes: eight discovery runs.
"""
import unittest
from pathlib import Path
from unittest import mock

from app import models
from app.engine import convert, engines, stages
from tests.conversion_option_harness import LIB, OptionRepositories
from tests.test_scope_change import DISCOVERY, git
from tests.tiers import slow

ENGAGEMENT = "t-engagement-conversion-option"


@slow
class OneOptionPerRepository(OptionRepositories, unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.start(ENGAGEMENT)
        cls.repo = cls.register(cls.make_repository("Options"), engines.CLAUDE)

    @classmethod
    def tearDownClass(cls):
        cls.stop()

    def tab(self, repo=None) -> dict:
        answer = self.request(self.ann, "GET", f"/api/repositories/{(repo or self.repo).id}/conversions")
        self.assertEqual(answer.status, 200, answer.body)
        return answer.json()

    def test_1_registered_with_claude_code_its_first_conversion_has_only_claude_codes_inputs(self):
        self.db.refresh(self.repo)
        self.assertEqual((self.repo.conversion_engine, self.repo.conversion_engine_version), (engines.CLAUDE, 1))
        self.assertEqual((self.repo.conversion_engine_by, self.repo.conversion_engine_on), (f"Ann ({self.ann[2]})", self.ann[1]))
        rec = self.records(self.repo)[1]
        self.assertEqual((rec["option"], rec["optionName"]), (engines.CLAUDE, "Claude Code"))
        self.assert_only(rec, copilot=False, claude=True)
        self.assertFalse(rec["engines"][engines.COPILOT]["prepared"])
        self.assertTrue(rec["engines"][engines.CLAUDE]["prepared"])
        runbook = Path(rec["runbook"]).read_text(encoding="utf-8")
        self.assertIn("## B. Claude Code", runbook)
        self.assertIn("## Review, with Claude Code", runbook)
        self.assertNotIn("## A. GitHub Copilot", runbook)
        self.assertNotIn("Review, with GitHub Copilot", runbook)
        self.assertIn("**Conversion option: Claude Code. Follow section B.**", runbook)
        self.assertNotIn("prepared for both assistants", runbook)
        self.assertEqual(git(Path(rec["worktree"]), "log", "-1", "--format=%s", rec["head"]),
                         "Add generated conversion inputs for Claude Code (do not edit)")
        tab = self.tab()
        self.assertEqual(tab["option"]["option"], engines.CLAUDE)
        entry = tab["conversions"][0]
        self.assertEqual((entry["option"], entry["option_name"], entry["assistants"]),
                         (engines.CLAUDE, "Claude Code", {engines.CLAUDE: "Claude Code"}))
        self.assertEqual(entry["stages"][0]["stage"], stages.REVIEW)
        self.assertEqual(entry["stages"][0]["status"], stages.WAITING)          # its review stage, Claude Code's skill
        self.assertEqual(set(entry["stage_runbooks"]["review"]), {engines.CLAUDE})
        chosen = [r.summary for r in self.db.query(models.ActivityRecord).filter_by(
            subject_type="repository", subject_id=str(self.repo.id), action="choose conversion option")]
        self.assertEqual(chosen, ["conversion option chosen at registration: Claude Code"])
        # Verify offers only its option's assistant.
        self.run_conversion(rec)
        refused = self.request(self.ann, "POST", f"/api/repositories/{self.repo.id}/conversions/1/verify",
                               {"assistant": engines.COPILOT})
        self.assertEqual((refused.status, refused.code), (422, "UNKNOWN_ENGINE"), refused.body)
        git(Path(rec["worktree"]), "reset", "-q", "--hard", "HEAD~1")             # not run again, for the rescan next

    def test_2_a_rescan_the_next_conversion_and_a_scope_change_use_the_saved_option_without_asking(self):
        url = f"/api/repositories/{self.repo.id}"
        before = self.records(self.repo)[1]["preparedAt"]
        rescan = self.request(self.ann, "POST", url + "/rescan")
        self.assertEqual(rescan.status, 202, rescan.body)
        self.completed(rescan.json()["job_execution_id"])
        self.assertEqual(sorted(self.records(self.repo)), [1])                      # refreshed in place
        one = self.records(self.repo)[1]
        self.assertNotEqual(one["preparedAt"], before)
        self.assertEqual(one["option"], engines.CLAUDE)
        self.assert_only(one, copilot=False, claude=True)

        nxt = self.request(self.ann, "POST", url + "/conversions")
        self.assertEqual(nxt.status, 202, nxt.body)
        self.completed(nxt.json()["job_execution_id"])
        two = self.records(self.repo)[2]
        self.assertEqual(two["option"], engines.CLAUDE)
        self.assert_only(two, copilot=False, claude=True)

        saved = self.request(self.ann, "PUT", url + "/scope", {"excluded": [LIB], "reason": "App first"}, 0)
        self.assertEqual(saved.status, 200, saved.body)
        self.completed(saved.json()["prepare_job_execution_id"])
        three = self.records(self.repo)[3]
        self.assertEqual((three["option"], three["scope"]["excluded"]), (engines.CLAUDE, [LIB]))
        self.assert_only(three, copilot=False, claude=True)
        self.db.refresh(self.repo)
        self.assertEqual(self.repo.conversion_engine_version, 1)                     # none of them changed the choice

    def test_3_choosing_the_same_option_again_changes_nothing(self):
        discoveries = len(self.executions(self.repo))
        answer = self.change_option(self.repo, engines.CLAUDE, 1)
        self.assertEqual(answer.status, 200, answer.body)
        said = answer.json()
        self.assertEqual((said["unchanged"], said["version"], said["job_execution_id"]), (True, 1, None))
        self.assertIn("Nothing changed", said["note"])
        self.assertEqual(len(self.executions(self.repo)), discoveries)
        self.assertEqual(max(self.records(self.repo)), 3)

    def test_4_a_change_is_version_checked_and_refused_while_a_job_runs_or_for_anyone_else(self):
        self.assertEqual(self.change_option(self.repo, engines.COPILOT, None).status, 428)
        stale = self.change_option(self.repo, engines.COPILOT, 0)
        self.assertEqual((stale.status, stale.code), (409, "STALE_COPY"), stale.body)
        unknown = self.change_option(self.repo, "extension-x", 1)
        self.assertEqual((unknown.status, unknown.code), (422, "OPTION"), unknown.body)
        self.assertIn("one of github-copilot, claude-code", unknown.message)
        running = mock.MagicMock(batch_status="STARTED")
        from app.workflow.runtime import service as runtime

        with mock.patch.object(runtime, "list_executions", return_value=[running]):
            busy = self.change_option(self.repo, engines.COPILOT, 1)
        self.assertEqual((busy.status, busy.code), (409, "JOB_RUNNING"), busy.body)
        self.assertIn("Discovery of this repository is running", busy.message)
        other = self.change_option(self.repo, engines.COPILOT, 1, who=self.other)
        self.assertEqual(other.status, 403, other.body)
        self.assertIn("Only this repository's owner", other.message)
        away = self.change_option(self.repo, engines.COPILOT, 1, who=self.admin)
        self.assertEqual(away.status, 403, away.body)
        self.assertIn("registered on", away.message)
        self.db.refresh(self.repo)
        self.assertEqual((self.repo.conversion_engine, self.repo.conversion_engine_version), (engines.CLAUDE, 1))
        self.assertEqual(max(self.records(self.repo)), 3)

    def test_5_a_change_on_an_unrun_conversion_prepares_the_next_with_the_new_option_and_keeps_it(self):
        three = self.records(self.repo)[3]
        self.assertEqual(convert.status(three)["state"], "prepared")
        kept = self.fingerprint(self.repo, three)
        discoveries = len(self.executions(self.repo))
        answer = self.change_option(self.repo, engines.COPILOT, 1)
        self.assertEqual(answer.status, 200, answer.body)
        said = answer.json()
        self.assertEqual((said["previous"], said["option"], said["version"], said["conversion"], said["supersedes"]),
                         (engines.CLAUDE, engines.COPILOT, 2, 4, 3))
        self.completed(said["job_execution_id"])
        self.assertEqual(len(self.executions(self.repo)), discoveries + 1)          # the full discovery
        self.assert_changed(4, 3, kept, "Claude Code", "GitHub Copilot", copilot=True, claude=False)
        changes = [r.summary for r in self.db.query(models.ActivityRecord).filter_by(
            subject_type="repository", subject_id=str(self.repo.id), action="change conversion option")]
        self.assertEqual(changes, ["conversion option changed from Claude Code to GitHub Copilot: discovery runs and "
                                   "prepares conversion 4, superseding conversion 3"])

    def test_6_a_change_on_a_run_conversion_prepares_the_next_and_keeps_its_work(self):
        four = self.records(self.repo)[4]
        converted = self.run_conversion(four)
        kept = self.fingerprint(self.repo, four)
        answer = self.change_option(self.repo, engines.CLAUDE, 2)
        self.assertEqual(answer.status, 200, answer.body)
        self.completed(answer.json()["job_execution_id"])
        old = self.assert_changed(5, 4, kept, "GitHub Copilot", "Claude Code", copilot=False, claude=True)
        self.assertEqual(git(Path(old["worktree"]), "rev-parse", "HEAD"), converted)
        self.assertEqual(convert.status(old)["state"], "run")
        tab = self.tab()
        self.assertEqual([c["number"] for c in tab["conversions"]], [5, 4, 3, 2, 1])
        self.assertEqual(tab["superseded"]["count"], 3)                  # 2 by the scope change, 3 and 4 by the changes
        reasons = {c["number"]: c["superseded_by"]["reason"] for c in tab["conversions"] if c["superseded_by"]}
        self.assertEqual(reasons, {2: "scope changed", 3: "option changed", 4: "option changed"})
        self.assertEqual(tab["conversions"][1]["assistants"], {engines.COPILOT: "GitHub Copilot"})   # its own option's

    def assert_changed(self, number: int, previous: int, kept: dict, old_name: str, new_name: str, *, copilot: bool,
                       claude: bool) -> dict:
        records = self.records(self.repo)
        self.assertEqual(max(records), number)
        new, old = records[number], records[previous]
        self.assertEqual(new["optionName"], new_name)
        self.assert_only(new, copilot=copilot, claude=claude)
        self.assertEqual(old["optionName"], old_name)
        self.assert_only(old, copilot=not copilot, claude=not claude)              # its own option's inputs, kept
        by = old["supersededBy"]
        self.assertEqual((by["number"], by["reason"], by["fromName"], by["toName"], by["by"], by["on"]),
                         (number, "option changed", old_name, new_name, f"Ann ({self.ann[2]})", self.ann[1]))
        self.assertEqual((new["optionChange"]["supersedes"], new["optionChange"]["fromName"]), (previous, old_name))
        # Exactly as it was, but its record, which now says it was superseded.
        after = self.fingerprint(self.repo, old)
        self.assertEqual({k: v for k, v in after["files"].items() if k != convert.RECORD},
                         {k: v for k, v in kept["files"].items() if k != convert.RECORD})
        self.assertEqual({k: after[k] for k in ("branch", "status", "stages")}, {k: kept[k] for k in ("branch", "status", "stages")})
        last = convert.conversions_dir(ENGAGEMENT, self.repo.slug) / "last-prepare.json"
        message = last.read_text(encoding="utf-8")
        self.assertIn(f"conversion {previous} superseded (option changed from {old_name} to {new_name}", message)
        tab = self.tab()
        entry = next(c for c in tab["conversions"] if c["number"] == previous)
        self.assertEqual(entry["superseded_by"]["reason"], "option changed")
        self.assertEqual(entry["option_name"], old_name)
        return old

    def test_7_without_an_extension_the_options_are_both_engines(self):
        from app import extensions

        with mock.patch.object(extensions, "enabled", return_value=[]):
            answer = self.request(self.ann, "GET", "/api/conversion-options")
            self.assertEqual(answer.status, 200, answer.body)
            self.assertEqual(answer.json(), [{"id": engines.COPILOT, "name": "GitHub Copilot"},
                                             {"id": engines.CLAUDE, "name": "Claude Code"}])
            self.assertEqual(self.tab()["options"], answer.json())

    def test_8_a_repository_with_no_option_is_unchanged_until_a_person_chooses(self):
        legacy = self.register(self.make_repository("NoOption"), None)
        self.assertIsNone(legacy.conversion_engine)
        one = self.records(legacy)[1]
        self.assertIsNone(one["option"])
        self.assert_only(one, copilot=True, claude=True)                           # every input set, as before
        runbook = Path(one["runbook"]).read_text(encoding="utf-8")
        self.assertIn("## A. GitHub Copilot", runbook)
        self.assertIn("## B. Claude Code", runbook)
        self.assertIn("**GitHub Copilot users: follow section A. Claude Code users: follow section B.**", runbook)
        tab = self.tab(legacy)
        self.assertIsNone(tab["option"])
        self.assertEqual(set(tab["conversions"][0]["assistants"]), {engines.COPILOT, engines.CLAUDE})
        rescan = self.request(self.ann, "POST", f"/api/repositories/{legacy.id}/rescan")
        self.completed(rescan.json()["job_execution_id"])
        self.assertIsNone(self.records(legacy)[1]["option"])
        self.assert_only(self.records(legacy)[1], copilot=True, claude=True)

        discoveries = len(self.executions(legacy))
        first = self.change_option(legacy, engines.COPILOT, 0)
        self.assertEqual(first.status, 200, first.body)
        self.assertEqual((first.json()["version"], first.json()["previous"], first.json()["job_execution_id"]),
                         (1, None, None))
        self.assertEqual(len(self.executions(legacy)), discoveries)              # the first choice prepares nothing
        self.assertIsNone(self.records(legacy)[1]["option"])
        rescan = self.request(self.ann, "POST", f"/api/repositories/{legacy.id}/rescan")
        self.completed(rescan.json()["job_execution_id"])
        self.assertEqual(sorted(self.records(legacy)), [1])                        # refreshed in place, not superseded
        one = self.records(legacy)[1]
        self.assertEqual(one["option"], engines.COPILOT)
        self.assertIsNone(one.get("supersededBy"))
        self.assert_only(one, copilot=True, claude=False)


class AnEngineChoiceFromBeforeIsNotAnOption(unittest.TestCase):
    """The column held an engine choice before 2026-11-23, set by routes since removed. An installation that kept one
    upgrades with it unchanged in the database and unused: its repository behaves as having no option until a person
    chooses (CLAUDE.md rule 15). Only a choice made since has a version."""

    def test_only_a_choice_with_a_version_counts(self):
        import datetime
        from types import SimpleNamespace

        from app.engine import options

        old = SimpleNamespace(conversion_engine=engines.CLAUDE, conversion_engine_version=0, conversion_engine_by=None,
                              conversion_engine_on=None, conversion_engine_at=None)
        self.assertIsNone(options.chosen(old))
        self.assertIsNone(options.of_repository(old))
        made = SimpleNamespace(conversion_engine=engines.CLAUDE, conversion_engine_version=1, conversion_engine_by="Ann",
                               conversion_engine_on="HOST-A",
                               conversion_engine_at=datetime.datetime(2026, 12, 16, tzinfo=datetime.timezone.utc))
        self.assertEqual(options.chosen(made), engines.CLAUDE)
        self.assertEqual(options.of_repository(made)["name"], "Claude Code")


if __name__ == "__main__":
    unittest.main()
