"""Conversion modes (app.engine.modes; 36-COPILOT-ENHANCED-CONVERSION Part Q, "Conversion modes"), with ai-assistant and a
neutral stand-in extension as the second mode (tests.conversion_mode_harness): the shared tests never name a real
extension. A real extension's mode is proved by that extension's own tests.

A two-project repository with its own .github/workflows and CLAUDE.md is registered through the API, as the Register
drawer does, by a developer on a simulated machine; every job is the real one, run before the call returns.

`SeveralModes`, CONVERSION_MODES = "ai-assistant,extension-x", in order:

1. Register requires a mode; conversion 1 is prepared in it (ai-assistant: both engines' inputs, no extension's), and
   the repository's last choice records who chose it, on the Activity tab;
2. a rescan in the same mode refreshes the unrun conversion in place: given, or taken from the last choice;
3. a rescan in another mode runs the full discovery and prepares the next number with only that mode's inputs (no
   generated .claude/ or Copilot files; the repository's own .github/workflows and CLAUDE.md stay); the previous one is
   untouched and marked superseded with both modes named;
4. a scope change always prepares the next number with the short job and no discovery: in the same mode ("scope
   changed"), and in another ("scope and mode changed");
5. Start the next conversion always runs the full discovery and prepares a new number ("new conversion started");
6. a rescan in the same mode keeps a run conversion; in another mode it prepares the next and keeps the run one's work;
7. an unknown mode is refused, and so is an action with no mode for a repository with no last choice.

`OneModeOrNone`: with the feature off, nothing asks and everything is as before (every input set, no mode recorded,
Start the next conversion supersedes nothing); with one mode configured nothing asks either, and a rescan of a "mixed"
conversion prepares the next number in that mode, the "mixed" one kept and superseded.

`ModeChecks` (quick): CONVERSION_MODES values preflight and the backend refuse, and choices that are not modes.

Uses stdlib unittest. About fifteen minutes: eleven discovery runs.
"""
import unittest
from pathlib import Path
from unittest import mock

from app import models
from app.engine import convert, engines, modes, stages
from tests.conversion_mode_harness import (FILES, LIB, OWN, STAND_IN, STAND_IN_DIR, ModeRepositories, configured,
                                           stand_in_extension)
from tests.test_scope_change import DISCOVERY, git
from tests.tiers import slow

AI = modes.AI
AI_NAME = modes.AI_NAME
RESCOPE = "conversion-rescope"


class _Base(ModeRepositories, unittest.TestCase):
    ENGAGEMENT = ""
    MODES = ""

    @classmethod
    def setUpClass(cls):
        cls.context = [stand_in_extension(), configured(cls.MODES)]
        for c in cls.context:
            c.__enter__()
        cls.start(cls.ENGAGEMENT)

    @classmethod
    def tearDownClass(cls):
        cls.stop()
        for c in reversed(cls.context):
            c.__exit__(None, None, None)

    def tab(self, repo) -> dict:
        answer = self.request(self.ann, "GET", f"/api/repositories/{repo.id}/conversions")
        self.assertEqual(answer.status, 200, answer.body)
        return answer.json()

    def assert_untouched(self, repo, rec: dict, kept: dict) -> None:
        """Exactly as it was, but its record, which now says it was superseded."""
        after = self.fingerprint(repo, rec)
        self.assertEqual({k: v for k, v in after["files"].items() if k != convert.RECORD},
                         {k: v for k, v in kept["files"].items() if k != convert.RECORD})
        self.assertEqual({k: after[k] for k in ("branch", "status", "stages")}, {k: kept[k] for k in ("branch", "status", "stages")})

    def assert_ai(self, rec: dict) -> None:
        self.assertEqual((rec["mode"], rec["modeName"]), (AI, AI_NAME))
        self.assert_only(rec, copilot=True, claude=True)
        self.assertEqual(self.committed(Path(rec["worktree"]), (STAND_IN_DIR,)), [])
        self.assertEqual(rec["extensions"], {})
        self.assertEqual(rec["ownClaudeContext"], [])

    def assert_stand_in(self, rec: dict) -> None:
        self.assertEqual((rec["mode"], rec["modeName"]), (STAND_IN, "Extension X"))
        self.assert_only(rec, copilot=False, claude=False, extension=STAND_IN)
        self.assertEqual(rec["ownClaudeContext"], ["CLAUDE.md"])
        self.assertFalse(rec["engines"][engines.COPILOT]["prepared"])
        self.assertFalse(rec["engines"][engines.CLAUDE]["prepared"])
        runbook = Path(rec["runbook"]).read_text(encoding="utf-8")
        self.assertIn("**Conversion mode: Extension X. Follow section C.**", runbook)
        self.assertIn("## C. Extension X", runbook)
        for other in ("## A. GitHub Copilot", "## B. Claude Code", "## Review, with"):
            self.assertNotIn(other, runbook)


@slow
class SeveralModes(_Base):
    ENGAGEMENT = "t-engagement-conversion-modes"
    MODES = f"{AI},{STAND_IN}"

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.root = cls.make_repository("Modes")

    def test_1_register_requires_a_mode_and_prepares_conversion_1_in_it(self):
        listed = self.request(self.ann, "GET", "/api/conversion-modes").json()
        self.assertEqual(listed, {"modes": [{"id": AI, "name": AI_NAME}, {"id": STAND_IN, "name": "Extension X"}],
                                  "asks": True, "last": None})
        none = self.register(self.root, None, expect=422)
        self.assertEqual(none.code, "MODE")
        self.assertIn("choose the conversion mode: one of ai-assistant, extension-x", none.message)
        unknown = self.register(self.root, "extension-y", expect=422)
        self.assertIn("'extension-y' is not a conversion mode here", unknown.message)
        type(self).repo = repo = self.register(self.root, AI)
        self.db.refresh(repo)
        self.assertEqual((repo.conversion_engine, repo.conversion_engine_by, repo.conversion_engine_on),
                         (AI, f"Ann ({self.ann[2]})", self.ann[1]))
        one = self.records(repo)[1]
        self.assert_ai(one)
        runbook = Path(one["runbook"]).read_text(encoding="utf-8")
        self.assertIn(f"**Conversion mode: {AI_NAME}. GitHub Copilot users: follow section A. Claude Code users: "
                      "follow section B.**", runbook)
        self.assertIn("## Review, with GitHub Copilot", runbook)
        tab = self.tab(repo)
        self.assertEqual(tab["mode_choice"]["mode"], AI)
        entry = tab["conversions"][0]
        self.assertEqual((entry["mode"], set(entry["assistants"])), (AI, {engines.COPILOT, engines.CLAUDE}))
        self.assertEqual(set(entry["stage_runbooks"]["review"]), {engines.COPILOT, engines.CLAUDE})
        chosen = [r.summary for r in self.db.query(models.ActivityRecord).filter_by(
            subject_type="repository", subject_id=str(repo.id), action="choose conversion mode")]
        self.assertEqual(chosen, [f"conversion mode {AI_NAME} chosen at registration"])
        last = self.request(self.ann, "GET", f"/api/conversion-modes?repository_id={repo.id}").json()["last"]
        self.assertEqual(last["mode"], AI)

    def test_2_a_rescan_in_the_same_mode_refreshes_the_unrun_conversion_in_place(self):
        before = self.records(self.repo)[1]["preparedAt"]
        self.launched(self.rescan(self.repo, AI))
        self.launched(self.rescan(self.repo))                  # no mode given: the last choice
        records = self.records(self.repo)
        self.assertEqual(sorted(records), [1])
        self.assertNotEqual(records[1]["preparedAt"], before)
        self.assertIsNone(records[1].get("supersededBy"))
        self.assert_ai(records[1])
        self.db.refresh(self.repo)
        self.assertEqual(self.repo.conversion_engine_version, 1)          # the same choice is not recorded again

    def test_3_a_rescan_in_another_mode_prepares_the_next_number_and_keeps_the_previous(self):
        one = self.records(self.repo)[1]
        kept = self.fingerprint(self.repo, one)
        discoveries = len(self.executions(self.repo))
        self.launched(self.rescan(self.repo, STAND_IN))
        self.assertEqual(len(self.executions(self.repo)), discoveries + 1)          # the full discovery
        records = self.records(self.repo)
        self.assertEqual(sorted(records), [1, 2])
        two, one = records[2], records[1]
        self.assert_stand_in(two)
        self.assertEqual(git(Path(two["worktree"]), "log", "-1", "--format=%s", two["head"]),
                         "Add generated conversion inputs for Extension X (do not edit)")
        self.assert_ai(one)                                                         # its own mode's inputs, kept
        self.assert_untouched(self.repo, one, kept)
        by = one["supersededBy"]
        self.assertEqual((by["number"], by["reason"], by["reasons"], by["mode"]["fromName"], by["mode"]["toName"], by["by"]),
                         (2, "mode changed", ["mode"], AI_NAME, "Extension X", f"Ann ({self.ann[2]})"))
        self.assertEqual((two["modeChange"]["supersedes"], two["modeChange"]["from"]), (1, AI))
        last = (convert.conversions_dir(self.ENGAGEMENT, self.repo.slug) / "last-prepare.json").read_text(encoding="utf-8")
        self.assertIn(f"conversion 1 superseded (mode changed from {AI_NAME} to Extension X)", last)
        entry = next(c for c in self.tab(self.repo)["conversions"] if c["number"] == 2)
        self.assertEqual((entry["own_claude_context"], entry["assistants"], entry["opening_message"]),
                         (["CLAUDE.md"], {STAND_IN: "Extension X"}, None))
        review = entry["stages"][0]
        self.assertEqual((review["stage"], review["status"]), (stages.REVIEW, stages.SKIPPED))
        self.db.refresh(self.repo)
        self.assertEqual(modes.last_choice(self.repo), STAND_IN)
        for own in OWN:
            self.assertEqual((Path(self.repo.local_path) / own).read_text(encoding="utf-8").replace("\r\n", "\n"), FILES[own])

    def test_4_a_scope_change_always_prepares_the_next_number_with_the_short_job(self):
        discoveries, rescopes = len(self.executions(self.repo)), len(self.executions(self.repo, RESCOPE))
        two = self.records(self.repo)[2]
        kept = self.fingerprint(self.repo, two)
        self.launched(self.change_scope(self.repo, [LIB], 0, STAND_IN), "prepare_job_execution_id")   # the same mode
        three = self.records(self.repo)[3]
        self.assert_stand_in(three)
        self.assertEqual(three["scope"]["excluded"], [LIB])
        self.assert_untouched(self.repo, two, kept)
        self.assertEqual((self.records(self.repo)[2]["supersededBy"]["reason"],
                          self.records(self.repo)[2]["supersededBy"]["reasons"]), ("scope changed", ["scope"]))

        kept = self.fingerprint(self.repo, three)
        self.launched(self.change_scope(self.repo, [], 1, AI), "prepare_job_execution_id")             # another mode
        four = self.records(self.repo)[4]
        self.assert_ai(four)
        self.assertEqual(four["scope"]["excluded"], [])
        self.assert_untouched(self.repo, three, kept)
        by = self.records(self.repo)[3]["supersededBy"]
        self.assertEqual((by["reason"], by["reasons"], by["scopeVersion"], by["mode"]["toName"]),
                         ("scope and mode changed", ["scope", "mode"], 2, AI_NAME))
        self.assertEqual((four["scopeChange"]["supersedes"], four["modeChange"]["supersedes"]), (3, 3))
        self.assertEqual(len(self.executions(self.repo)), discoveries)                 # no discovery, either time
        self.assertEqual(len(self.executions(self.repo, RESCOPE)), rescopes + 2)

    def test_5_start_the_next_conversion_always_runs_discovery_and_makes_a_new_number(self):
        four = self.records(self.repo)[4]
        self.assertEqual(convert.status(four)["state"], "prepared")
        kept = self.fingerprint(self.repo, four)
        discoveries = len(self.executions(self.repo))
        self.launched(self.start_next(self.repo, AI))
        self.assertEqual(len(self.executions(self.repo)), discoveries + 1)
        five = self.records(self.repo)[5]
        self.assert_ai(five)
        self.assertNotIn("modeChange", five)
        self.assert_untouched(self.repo, four, kept)
        by = self.records(self.repo)[4]["supersededBy"]
        self.assertEqual((by["number"], by["reason"], by["reasons"]), (5, "new conversion started", ["started"]))

    def test_6_a_rescan_keeps_a_run_conversion_in_its_mode_and_starts_the_next_in_another(self):
        five = self.records(self.repo)[5]
        converted = self.run_conversion(five)
        self.launched(self.rescan(self.repo, AI))
        self.assertEqual(max(self.records(self.repo)), 5)                              # kept: it has been run
        kept = self.fingerprint(self.repo, five)
        self.launched(self.rescan(self.repo, STAND_IN))
        records = self.records(self.repo)
        self.assert_stand_in(records[6])
        self.assert_untouched(self.repo, records[5], kept)
        self.assertEqual(git(Path(records[5]["worktree"]), "rev-parse", "HEAD"), converted)
        self.assertEqual(convert.status(records[5])["state"], "run")
        self.assertEqual(records[5]["supersededBy"]["reason"], "mode changed")
        tab = self.tab(self.repo)
        self.assertEqual([c["number"] for c in tab["conversions"]], [6, 5, 4, 3, 2, 1])
        self.assertEqual(tab["superseded"]["count"], 5)
        self.assertEqual({c["number"]: c["mode"] for c in tab["conversions"]},
                         {6: STAND_IN, 5: AI, 4: AI, 3: STAND_IN, 2: STAND_IN, 1: AI})

    def test_7_an_unknown_mode_and_a_missing_one_are_refused(self):
        for action in (lambda: self.rescan(self.repo, "extension-y"), lambda: self.start_next(self.repo, "extension-y"),
                       lambda: self.change_scope(self.repo, [LIB], 2, "extension-y")):
            refused = action()
            self.assertEqual((refused.status, refused.code), (422, "MODE"), refused.body)
        self.assertEqual(max(self.records(self.repo)), 6)
        with mock.patch.object(modes, "last_choice", return_value=None):
            refused = self.rescan(self.repo)
        self.assertEqual((refused.status, refused.code), (422, "MODE"), refused.body)
        self.assertIn("choose the conversion mode", refused.message)


@slow
class OneModeOrNone(_Base):
    ENGAGEMENT = "t-engagement-conversion-one-mode"
    MODES = ""

    def test_feature_off_then_one_mode(self):
        listed = self.request(self.ann, "GET", "/api/conversion-modes").json()
        self.assertEqual(listed, {"modes": [], "asks": False, "last": None})
        repo = self.register(self.make_repository("NoModes"), None)
        self.db.refresh(repo)
        self.assertIsNone(repo.conversion_engine)
        one = self.records(repo)[1]
        self.assertNotIn("mode", one)                                     # as before modes: no mode recorded
        self.assert_only(one, copilot=True, claude=True, extension=STAND_IN)          # every input set
        runbook = Path(one["runbook"]).read_text(encoding="utf-8")
        self.assertIn("**GitHub Copilot users: follow section A. Claude Code users: follow section B.**", runbook)
        self.assertEqual(self.tab(repo)["conversions"][0]["mode"], modes.MIXED)
        self.run_conversion(one)
        self.launched(self.start_next(repo, AI))                          # a mode given with the feature off: ignored
        two = self.records(repo)[2]
        self.assertNotIn("mode", two)
        self.assertIsNone(self.records(repo)[1].get("supersededBy"))     # as before: Start next supersedes nothing

        with configured(AI):
            self.assertEqual(self.request(self.ann, "GET", "/api/conversion-modes").json()["asks"], False)
            kept = self.fingerprint(repo, two)
            self.launched(self.rescan(repo))                               # nothing asks: the one mode
            records = self.records(repo)
            self.assertEqual(sorted(records), [1, 2, 3])                   # "mixed" is another mode: the next number
            self.assert_ai(records[3])
            self.assert_untouched(repo, records[2], kept)
            self.assertEqual(records[2]["supersededBy"]["mode"]["from"], modes.MIXED)
            self.db.refresh(repo)
            self.assertIsNone(repo.conversion_engine)                      # one mode: no choice is recorded
            self.launched(self.rescan(repo))
            self.assertEqual(sorted(self.records(repo)), [1, 2, 3])        # the same mode now: refreshed in place
            registered = self.register(self.make_repository("OneMode"), None)
            self.assert_ai(self.records(registered)[1])


class ModeChecks(unittest.TestCase):
    """What CONVERSION_MODES may say, and which repository values are choices (quick)."""

    def test_the_backend_and_preflight_refuse_an_unknown_mode_or_an_extension_not_present(self):
        import importlib.util

        with stand_in_extension(), configured(f"{AI}, extension-y ,{AI}"):
            self.assertEqual(modes.setting(), [AI, "extension-y"])
            self.assertEqual(modes.configured(), [AI])
            self.assertEqual(modes.problems(), ["CONVERSION_MODES names 'extension-y', which is not a conversion mode "
                                                "here: use ai-assistant, extension-x"])
        spec = importlib.util.spec_from_file_location("preflight_under_test",
                                                      Path(__file__).resolve().parents[2] / "scripts" / "preflight.py")
        preflight = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(preflight)
        for value, ok in (("", None), (AI, True), ("extension-y", False), (f"{AI},extension-y", False)):
            preflight.results.clear()
            with mock.patch("builtins.print"):
                preflight.conversion_modes({"CONVERSION_MODES": value})
            if ok is None:
                self.assertEqual(preflight.results, [], value)            # unset: a note, never missing
            else:
                self.assertEqual([r[0] for r in preflight.results], [ok], (value, preflight.results))
                if not ok:
                    self.assertIn("'extension-y' is not a conversion mode here", preflight.results[0][2])

    def test_the_repositorys_own_claude_files_are_named_its_claude_folder_too(self):
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            worktree = Path(tmp)
            self.assertEqual(convert.own_claude_context(worktree), [])
            (worktree / ".claude" / "commands").mkdir(parents=True)
            (worktree / ".claude" / "commands" / "build.md").write_text("x\n", encoding="utf-8")
            self.assertEqual(convert.own_claude_context(worktree), [".claude/"])
            (worktree / "CLAUDE.md").write_text("x\n", encoding="utf-8")
            self.assertEqual(convert.own_claude_context(worktree), ["CLAUDE.md", ".claude/"])

    def test_a_value_that_is_not_a_mode_is_no_choice(self):
        import datetime
        from types import SimpleNamespace

        def repo(value, version):
            return SimpleNamespace(conversion_engine=value, conversion_engine_version=version, conversion_engine_by="Ann",
                                   conversion_engine_on="HOST-A",
                                   conversion_engine_at=datetime.datetime(2026, 12, 16, tzinfo=datetime.timezone.utc))

        self.assertIsNone(modes.last_choice(repo(engines.CLAUDE, 0)))     # an engine kept from before 2026-11-23
        self.assertIsNone(modes.last_choice(repo(engines.CLAUDE, 1)))     # an engine is not a mode
        self.assertIsNone(modes.last_choice(repo(AI, 0)))
        self.assertEqual(modes.last_choice(repo(AI, 1)), AI)
        with configured(f"{AI},{STAND_IN}"), stand_in_extension():
            self.assertEqual(modes.target(repo(engines.CLAUDE, 1)), AI)   # no choice: the first configured
            self.assertEqual(modes.target(repo(STAND_IN, 2)), STAND_IN)
            with self.assertRaises(modes.Unavailable):
                modes.resolve(repo(engines.CLAUDE, 1), None)
        with configured(""):
            self.assertIsNone(modes.target(repo(AI, 1)))                   # the feature off: every input set
            self.assertIsNone(modes.resolve(repo(AI, 1), STAND_IN))


if __name__ == "__main__":
    unittest.main()
