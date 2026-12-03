"""The stages before a conversion (36-COPILOT-ENHANCED-CONVERSION "Stages before the conversion"), with a stand-in skill
(tests/fixtures/stand_in_skill, made up).

- The review's moves against the hard ordering rules: a valid move is applied in both engines' inputs and recorded in
  the decision sheet; one breaking each rule is rejected, naming it (fast, no database).
- The review's output form, the external preparation's settings, and what preflight reports of its plugins and skill.
- On a real prepared conversion (branch, worktree, record and stage rows real; the content model a fixed one, the
  package step stood in for): stages move waiting -> in progress -> completed from the marker and a valid output; an
  output failing a check is refused with the reason; findings appear on the tab; the conversion's runbook appears only
  after the review is completed or skipped; a rescan resets the stages; the external stage is absent when disabled, and
  when enabled its output is checked, kept on the branch and recorded; Verify offers it.

Run from backend/:  python -m unittest tests.test_conversion_stages -v
"""
import json
import shutil
import subprocess
import tempfile
import unittest
import uuid
from pathlib import Path
from unittest import mock

from app.conversion import gitops
from app.engine import convert, engines, external, paths, siblings, stages
from app.engine import inputs as engine_inputs
from app.engine.inputs import amend, claude, reorder, render
from tests import test_review_amendments as amended_model
from tests.fixtures import stand_in_skill as stand_in
from tests.tiers import slow

LIB, APP = "src/Lib/Lib.csproj", "src/App/App.csproj"


def _item(item_id: str, resolution_id: str, project: str, phase: int, file: str) -> dict:
    name = item_id.replace("-", " ").capitalize()
    return {
        "id": item_id, "name": name, "category": "framework", "scope": "occurrence",
        "guidance": f"Why {name.lower()} matters on the target.", "ordering": [], "decided": False,
        "resolution": {"id": resolution_id, "name": resolution_id.replace("-", " ").capitalize(), "guidance": "Do the thing.",
                       "consumer_impact": "low", "phase": phase},
        "alternatives": [],
        "occurrences": [{"project": project, "file": file, "value": None, "certainty": "confirmed",
                         "lines": [{"line": 3, "value": "x", "member": "M", "type": "T", "certainty": None}]}],
        "impact": [],
    }


def model() -> dict:
    """Two projects, the application referencing the library, and a work item in each phase that matters here."""
    items = [
        _item("legacy-project-format", "sdk-style-project", LIB, 1, LIB),
        _item("linq-to-sql-usage", "rewrite-to-dapper", LIB, 2, "src/Lib/Data.cs"),
        _item("fx47-class-library", "netstandard20-bridge", LIB, 3, LIB),
        _item("datetime-now-usage", "container-local-timezone", APP, 5, "src/App/Clock.cs"),
        _item("sensitive-config-key", "move-to-secret", APP, 5, "src/App/appsettings.json"),
    ]
    return {
        "engagement": {"id": "t-engagement", "target_framework": "net10.0", "target_platform": "Linux / OCP4",
                       "posture": "lift-and-shift"},
        "repository": {"slug": "fixture", "commit": "0123456789abcdef0123"},
        "projects": [{"path": LIB, "framework": "net472"}, {"path": APP, "framework": "net472"}],
        "current_frameworks": ["net472"], "references": {APP: [LIB]},
        "files": [LIB, APP, "src/Lib/Data.cs", "src/App/Clock.cs", "src/App/appsettings.json"],
        "items": items, "packages": [], "couplings": {"together": [], "depends": []}, "deltas": [], "outbound": [],
        "soap": [],
        "vocabulary": {"item_ids": [i["id"] for i in items], "resolution_ids": [i["resolution"]["id"] for i in items],
                       "signals": [], "steps": ["item-detection"]},
    }


VALID = {"move": "applying-move-to-secret", "before": "applying-container-local-timezone",
         "reason": "the clock reads its zone from the key the secret move renames"}
BREAKS_FRAMEWORK_ONLY = {"move": "applying-netstandard20-bridge", "before": "applying-rewrite-to-dapper",
                         "reason": "bridge first"}
BREAKS_REFERENCED = {"move": "applying-container-local-timezone.md", "before": "applying-netstandard20-bridge",
                     "reason": "the clock first"}
BREAKS_FORMAT = {"move": ".claude/skills/applying-rewrite-to-dapper/SKILL.md", "before": "applying-sdk-style-project",
                 "reason": "the data access first"}
UNKNOWN = {"move": "applying-nothing-like-it", "after": "applying-move-to-secret", "reason": "no such item"}


def plan_names(m: dict) -> list[str]:
    return [w["name"] for w in render.work_items(m)]


class ReorderRules(unittest.TestCase):
    """Each move against the hard ordering rules, applied in order; the same order for both engines."""

    def test_the_default_order(self):
        self.assertEqual(plan_names(model()), ["applying-sdk-style-project", "applying-rewrite-to-dapper",
                                               "applying-netstandard20-bridge", "applying-container-local-timezone",
                                               "applying-move-to-secret"])

    def test_a_valid_move_is_accepted_and_each_rule_breaking_one_rejected_naming_the_rule(self):
        m = model()
        m["reorders"] = [VALID, BREAKS_FRAMEWORK_ONLY, BREAKS_REFERENCED, BREAKS_FORMAT, UNKNOWN]
        outcomes = render.reorder_outcomes(m)
        self.assertEqual([(o["outcome"], o["rule"]) for o in outcomes], [
            ("accepted", None), ("rejected", reorder.RULE_FRAMEWORK_ONLY), ("rejected", reorder.RULE_REFERENCED),
            ("rejected", reorder.RULE_FORMAT), ("rejected", f"{reorder.UNKNOWN}: `applying-nothing-like-it`")])
        # A name however the review wrote it: a file name, a path to Claude Code's skill.
        self.assertEqual(outcomes[2]["move"], "applying-container-local-timezone")
        self.assertEqual(outcomes[3]["move"], "applying-rewrite-to-dapper")
        self.assertEqual(plan_names(m)[3:], ["applying-move-to-secret", "applying-container-local-timezone"])
        self.assertEqual(plan_names(m)[:3], plan_names(model())[:3])

    def test_both_engines_carry_the_new_order_and_the_decision_sheet_records_every_move(self):
        m = model()
        m["reorders"] = [VALID, BREAKS_REFERENCED]
        copilot = engine_inputs.build(m, None, engine=engines.COPILOT)       # self-contained, free of secrets
        claude_files = engine_inputs.build(m, None, engine=engines.CLAUDE)
        sheet = copilot[f"{paths.PLATFORM_INPUTS_DIR}/decision-sheet.md"]
        ordering = sheet.split("## Ordering", 1)[1]
        self.assertLess(ordering.index("`applying-move-to-secret`"), ordering.index("`applying-container-local-timezone`"))
        self.assertIn("### Changes to this order from the review", sheet)
        self.assertIn("Move `applying-move-to-secret` before `applying-container-local-timezone`: accepted. The review's "
                      "reason: the clock reads its zone from the key the secret move renames.", sheet)
        self.assertIn(f"rejected, {reorder.RULE_REFERENCED}", sheet)
        self.assertEqual(claude.neutral(claude_files[f"{claude.INPUTS_DIR}/decision-sheet.md"]), sheet)
        plan = claude_files[claude.INSTRUCTIONS].split("## How to run this conversion", 1)[1]
        self.assertLess(plan.index("`applying-move-to-secret`"), plan.index("`applying-container-local-timezone`"))

    def test_work_items_applied_together_move_as_one(self):
        m = model()
        m["items"].append(_item("linq-to-sql-usage-2", "rewrite-to-ef-core", LIB, 3, "src/Lib/Data2.cs"))
        m["items"][2]["resolution"]["id"] = "net10-class-library"                 # with EF Core: one task
        m["vocabulary"]["item_ids"].append("linq-to-sql-usage-2")
        m["vocabulary"]["resolution_ids"] += ["rewrite-to-ef-core", "net10-class-library"]
        m["reorders"] = [{"move": "applying-rewrite-to-ef-core", "after": "applying-net10-class-library", "reason": "x"}]
        self.assertEqual(render.reorder_outcomes(m)[0]["rule"], reorder.TOGETHER)

    def test_no_move_no_section(self):
        self.assertNotIn("Changes to this order", render.decision_sheet(model()))


class ReviewSkillFollowsTheGuide(unittest.TestCase):
    """The review skill is driven by docs/REVIEWING-A-PREPARATION.md: every check the guide names in "What a correct
    preparation contains" and "What is absent by design" is in the skill, under the same words. A check added to the
    guide fails this until the skill carries it too (rule 22)."""

    def test_every_check_of_the_guide_is_in_the_skill(self):
        import re

        guide = (Path(__file__).resolve().parents[2] / "docs" / "REVIEWING-A-PREPARATION.md").read_text(encoding="utf-8")
        skill = " ".join(render.review_skill(engines.COPILOT).split())
        checked = []
        for heading in ("## What a correct preparation contains", "## What is absent by design, and not a gap"):
            section = guide.split(heading, 1)[1].split("\n## ", 1)[0]
            for lead in re.findall(r"(?:^|\n\n)\*\*(.+?)\*\*", section.strip("\n"), re.DOTALL):     # a paragraph's lead
                lead = " ".join(lead.split()).rstrip(".")
                checked.append(lead)
                self.assertIn(f"**{lead}", skill, lead)
        self.assertGreater(len(checked), 15)

    def test_the_skill_is_self_contained_and_names_its_output(self):
        from app.engine.inputs import selfcontained

        for engine in engines.ENGINES:
            text = render.review_skill(engine)
            self.assertEqual(selfcontained.check({"skill": text}, model()["vocabulary"]), [], engine)
            self.assertIn(stages.REVIEW_OUTPUT, text)
            self.assertIn(stages.marker_path(stages.REVIEW), text)


class ReviewOutputForm(unittest.TestCase):
    def test_a_valid_output(self):
        data, problems = stages.parse_review(json.dumps({"reorders": [VALID], "findings": [
            {"summary": "s", "evidence": "e", "files": ["a.cs"]}]}))
        self.assertEqual(problems, [])
        self.assertEqual(data["findings"], [{"summary": "s", "evidence": "e", "files": ["a.cs"]}])

    def test_what_is_refused(self):
        self.assertIn("is not JSON", stages.parse_review("{not json")[1][0])
        _, problems = stages.parse_review(json.dumps({"reorders": [{"move": "applying-a", "before": "applying-b",
                                                                    "after": "applying-c"}],
                                                      "findings": [{"summary": "no evidence"}]}))
        self.assertEqual(problems, ["move 1 must name exactly one of `before` or `after`", "move 1 gives no `reason`",
                                    "finding 1 has no `evidence`"])


class Settings:
    """A stand-in for app.config's settings: only what the external preparation reads."""

    def __init__(self, **values):
        self.external_preparation_enabled = values.get("enabled", True)
        self.external_preparation_name = values.get("name", stand_in.NAME)
        self.external_preparation_plugins = values.get("plugins", stand_in.PLUGIN)
        self.external_preparation_skill = values.get("skill", stand_in.SKILL)
        self.external_preparation_prompt_file = values.get("preparation", "")
        self.external_conversion_prompt_file = values.get("conversion", "")


class ExternalSettings(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.prompts = stand_in.install_prompts(self.tmp / "prompts")

    def config(self, **values):
        values.setdefault("preparation", str(self.prompts["preparation"]))
        values.setdefault("conversion", str(self.prompts["conversion"]))
        return external.configuration(Settings(**values))

    def test_a_usable_configuration(self):
        c = self.config()
        self.assertEqual((c.enabled, c.problems, c.label, c.plugins), (True, [], stand_in.NAME, [stand_in.PLUGIN]))
        message = external.preparation_message(c)
        self.assertTrue(message.startswith("Use the skill `tidy-prep`"))
        self.assertIn(external.DONE_FILE, message)                      # where to write, after the prompt

    def test_disabled_is_off_and_has_no_problems(self):
        self.assertEqual(external.configuration(Settings(enabled=False)).problems, [])

    def test_a_prompt_file_inside_a_repository_or_missing_is_refused(self):
        inside = self.tmp / "repo"
        inside.mkdir()
        subprocess.run(["git", "-C", str(inside), "init", "-q"], check=True)
        (inside / "p.md").write_text("x", encoding="utf-8")
        c = self.config(preparation=str(inside / "p.md"), conversion=str(self.tmp / "nowhere.md"), name="")
        self.assertEqual(len(c.problems), 3, c.problems)
        self.assertIn("is inside the git repository", c.problems[1])
        self.assertIn("does not exist", c.problems[2])

    def test_installed_found_not_found_and_cannot_tell(self):
        home = stand_in.install_home(self.tmp)
        found = external.installed(self.config(), home)
        self.assertEqual([(x["what"], x["name"], x["state"]) for x in found],
                         [("plugin", stand_in.PLUGIN, "found"), ("skill", stand_in.SKILL, "found")])
        missing = external.installed(self.config(plugins="tidy-tools, absent-plugin", skill="absent-skill"), home)
        self.assertEqual([x["state"] for x in missing], ["found", "not found", "not found"])
        self.assertTrue(any(".claude" in c for c in missing[1]["checked"]))   # says what it checked
        nothing = external.installed(self.config(), self.tmp / "empty-home")
        self.assertEqual({x["state"] for x in nothing}, {"cannot tell"})

    def test_preflight_reports_a_missing_plugin_as_a_warning_never_a_failure(self):
        import importlib.util
        import io
        from contextlib import redirect_stdout

        home = stand_in.install_home(self.tmp)
        with mock.patch.object(external, "configuration", return_value=self.config(plugins="absent-plugin")), \
                mock.patch.object(Path, "home", return_value=home), redirect_stdout(io.StringIO()) as out:
            self.assertEqual(external.main(["check"]), 0)
        lines = out.getvalue().splitlines()
        self.assertTrue(any(line.startswith("  WARNING  external preparation: plugin absent-plugin: not found (checked ")
                            for line in lines), lines)
        # Preflight turns that line into a warning, and its exit status does not change.
        spec = importlib.util.spec_from_file_location("preflight_under_test",
                                                      Path(__file__).resolve().parents[2] / "scripts" / "preflight.py")
        preflight = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(preflight)
        done = subprocess.CompletedProcess([], 0, stdout=out.getvalue(), stderr="")
        with mock.patch.object(preflight.subprocess, "run", return_value=done), redirect_stdout(io.StringIO()):
            preflight.external_preparation()
        self.assertTrue(any("absent-plugin: not found" in detail for _, detail in preflight.warnings))
        self.assertEqual([r for r in preflight.results if not r[0]], [])


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@client-a.example", *args],
                          capture_output=True, text=True, check=True).stdout.strip()


@slow
class StagesOnAPreparedConversion(unittest.TestCase):
    """A real prepared conversion: branch, worktree, record, both engines' inputs (from a fixed model) and stage rows."""

    def setUp(self):
        from app import models
        from app.db import SessionLocal
        from tests.support import TEST_ENGAGEMENT_ID, CommittedTestEngagement

        self.db = SessionLocal()
        self.addCleanup(self.db.close)
        self.engagement = CommittedTestEngagement(self.db)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.root = self.tmp / "App"
        (self.root / "src" / "App").mkdir(parents=True)
        (self.root / "src" / "App" / "Web.config").write_text(amended_model.WEB_CONFIG, encoding="utf-8")
        for path in sorted(set(model()["files"]) | set(amended_model.model()["files"])):
            (self.root / path).parent.mkdir(parents=True, exist_ok=True)
            (self.root / path).write_text("// made up\n" if path.endswith(".cs") else "<Project />\n"
                                          if path.endswith("proj") else "{}\n", encoding="utf-8")
        _git(self.root, "init", "-q", "-b", "main")
        _git(self.root, "add", "-A")
        _git(self.root, "commit", "-qm", "base")
        name = f"Stages-{uuid.uuid4().hex[:6]}"
        self.repo = models.Repository(engagement_id=TEST_ENGAGEMENT_ID, name=name, slug=name.lower(), source_type="local_path",
                                      local_path=str(self.root), local_path_normalised=str(self.root).lower(),
                                      root_folder_name=name, ingest_status="scanned",
                                      ingest_commit_sha=_git(self.root, "rev-parse", "HEAD"))
        self.db.add(self.repo)
        self.db.commit()
        self.home = convert.conversions_dir(TEST_ENGAGEMENT_ID, self.repo.slug)
        self.addCleanup(self.engagement.remove)
        self.addCleanup(lambda: (self.db.rollback(),
                                 self.db.query(models.ConversionStage).filter_by(repository_id=self.repo.id).delete(),
                                 self.db.query(models.ConversionResult).filter_by(repository_id=self.repo.id).delete(),
                                 self.db.query(models.ConversionPlan).filter_by(repository_id=self.repo.id).delete(),
                                 self.db.query(models.ActivityRecord).filter_by(subject_type="repository",
                                                                                subject_id=str(self.repo.id)).delete(),
                                 self.db.query(models.Repository).filter_by(id=self.repo.id).delete(), self.db.commit()))
        self.addCleanup(lambda: [gitops.remove(self.root, Path(r["worktree"]))
                                 for r in convert.records(TEST_ENGAGEMENT_ID, self.repo.slug)])
        self.addCleanup(lambda: shutil.rmtree(self.home, ignore_errors=True))
        self.settings = Settings(enabled=False)
        self.model = model

        def model_for(db, engagement_id, slug, applied=None, reorders=None, amendments=None):
            m = self.model()
            if reorders:
                m["reorders"] = reorders
            if amendments:
                m = amend.apply(m, amendments, amended_model.lookup)
            return m, self.repo

        def planned(db, engagement_id, slug, base, branch, worktree, scope=None):
            plan = models.ConversionPlan(repository_id=self.repo.id, engagement_id=engagement_id, legacy_commit=base,
                                         target_layout="in_place", target_framework="net10.0", recipes=[], branch=branch,
                                         worktree_path=str(worktree))
            db.add(plan)
            db.commit()
            return plan, []

        stand_ins = ((convert, {"plan_packages": planned, "check_advisories": lambda *a, **k: [],
                                "run_packages": lambda *a: ([], {"seconds": 0, "cycles": 0, "flaky": []}),
                                "left_for_agent": lambda *a: {}, "generate": lambda *a, **k: {}}),
                     (siblings, {"detect": lambda root: []}),
                     (engine_inputs, {"model_for": model_for}),
                     (amend, {"catalog_lookup": lambda db, engagement_id: amended_model.lookup}),
                     (external, {"current": lambda db=None: external.configuration(self.settings)}))
        for target, kwargs in stand_ins:
            for attr, stand_in_ in kwargs.items():
                patcher = mock.patch.object(target, attr, side_effect=stand_in_)
                patcher.start()
                self.addCleanup(patcher.stop)

    # ---------------------------------------------------------------- helpers

    def prepare(self, when_run: str = "keep") -> dict:
        return convert.prepare(self.db, self.repo.engagement_id, self.repo.slug, when_run=when_run, lookups_from_discovery=True)

    def record(self) -> dict:
        return convert.records(self.repo.engagement_id, self.repo.slug)[-1]

    def check(self) -> dict[str, dict]:
        return {s["stage"]: s for s in stages.check(self.db, self.repo)}

    def tab(self):
        """The Conversion tab's listing, as the API serves it."""
        from app.routers import conversion as routes

        return routes.list_conversions(self.repo.id, self.db).conversions[0]

    def enable_external(self) -> None:
        prompts = stand_in.install_prompts(self.tmp / "prompts")
        self.settings = Settings(preparation=str(prompts["preparation"]), conversion=str(prompts["conversion"]))

    # ---------------------------------------------------------------- the review

    def test_the_review_from_marker_to_applied_moves_with_findings_on_the_tab(self):
        done = self.prepare("new")
        wt = Path(done["worktree"])
        self.assertTrue((wt / stages.IGNORE_FILE).is_file())                   # the stage folder, ignored by git
        self.assertEqual({k: s["status"] for k, s in self.check().items()},
                         {stages.REVIEW: "waiting", stages.CONVERSION: "waiting"})
        self.assertIn(f"{paths.SKILLS_DIR}/{paths.REVIEW_SKILL}.md", _git(wt, "ls-files"))   # the skill, both engines
        self.assertIn(claude.skill_path(paths.REVIEW_SKILL), _git(wt, "ls-files"))

        # While the review is current, only its runbook is on the tab: not the conversion's.
        entry = self.tab()
        self.assertEqual(entry.current_stage, stages.REVIEW)
        self.assertIn("## Review, with Claude Code", entry.stage_runbooks["review"][engines.CLAUDE])
        self.assertIn(stages.marker_command(self.record(), stages.REVIEW), entry.stage_runbooks["review"][engines.COPILOT])
        self.assertIsNone(entry.runbook)
        self.assertIsNone(entry.opening_message)
        self.assertTrue(all("runbook" not in s and "opening" not in s for s in entry.engines.values()))

        stand_in.mark_started(wt, stages.REVIEW)
        self.assertEqual(self.check()[stages.REVIEW]["status"], "in_progress")
        self.assertEqual(_git(wt, "status", "--porcelain"), "")                # the marker is not a change

        head = self.record()["head"]
        stand_in.write_review(wt, [VALID, BREAKS_FRAMEWORK_ONLY],
                              [{"summary": "The library's bridge names no test project",
                                "evidence": "src/Lib/Lib.csproj line 1 references no test project", "files": [LIB]}])
        review = self.check()[stages.REVIEW]
        self.assertEqual(review["status"], "completed", review)
        self.assertEqual([(o["outcome"], o["rule"]) for o in review["result"]["reorders"]],
                         [("accepted", None), ("rejected", reorder.RULE_FRAMEWORK_ONLY)])
        self.assertTrue(review["result"]["applied"])
        # Applied in both engines, by the platform, and recorded in the decision sheet.
        rec = self.record()
        self.assertNotEqual(rec["head"], head)
        self.assertEqual(_git(wt, "log", "-1", "--format=%s"), stages.REVIEW_COMMIT)
        self.assertEqual(convert.status(rec)["state"], "prepared")             # still not run
        sheet = (wt / paths.PLATFORM_INPUTS_DIR / "decision-sheet.md").read_text(encoding="utf-8")
        claude_sheet = (wt / claude.INPUTS_DIR / "decision-sheet.md").read_text(encoding="utf-8")
        for text in (sheet, claude_sheet):
            self.assertIn("Move `applying-move-to-secret` before `applying-container-local-timezone`: accepted", text)
            self.assertIn(f"rejected, {reorder.RULE_FRAMEWORK_ONLY}", text)
        plan = (wt / claude.INSTRUCTIONS).read_text(encoding="utf-8")
        self.assertLess(plan.index("`applying-move-to-secret`"), plan.index("`applying-container-local-timezone`"))

        # The findings, on the tab; the conversion is current now, so its runbook is there, with its marker step.
        entry = self.tab()
        self.assertEqual(entry.stages[0]["result"]["findings"][0]["summary"], "The library's bridge names no test project")
        self.assertEqual(entry.current_stage, stages.CONVERSION)
        self.assertIn("## B. Claude Code", entry.engines[engines.CLAUDE]["runbook"])
        self.assertIn(stages.marker_command(rec, stages.CONVERSION), entry.engines[engines.COPILOT]["runbook"])
        self.assertTrue(entry.opening_message)

        # The conversion starts: in progress from its marker.
        stand_in.mark_started(wt, stages.CONVERSION)
        self.assertEqual(self.check()[stages.CONVERSION]["status"], "in_progress")

    def test_an_output_failing_a_check_is_refused_with_the_reason(self):
        wt = Path(self.prepare("new")["worktree"])
        stand_in.write_review(wt, [], [], raw="{ not json")
        review = self.check()[stages.REVIEW]
        self.assertEqual(review["status"], "refused")
        self.assertIn("does not have the form it needs", review["reason"])
        self.assertIn("is not JSON", review["details"][0])
        # Fixed, but the review also changed a project file: refused, naming it.
        (wt / "src" / "App" / "Clock.cs").write_text("// changed by the review\n", encoding="utf-8")
        stand_in.write_review(wt, [VALID], [])
        review = self.check()[stages.REVIEW]
        self.assertEqual(review["status"], "refused")
        self.assertIn("besides its output", review["reason"])
        self.assertEqual(review["details"], ["src/App/Clock.cs"])
        _git(wt, "checkout", "--", "src/App/Clock.cs")
        # A reason that would put a catalog id into the inputs: the inputs would not be self-contained.
        stand_in.write_review(wt, [{**VALID, "reason": "datetime-now-usage reads the key"}], [])
        review = self.check()[stages.REVIEW]
        self.assertEqual(review["status"], "refused")
        self.assertIn("would not pass the platform's checks", review["reason"])
        self.assertTrue(any("platform vocabulary" in d for d in review["details"]))
        stand_in.write_review(wt, [VALID], [])
        self.assertEqual(self.check()[stages.REVIEW]["status"], "completed")

    def test_a_skip_needs_a_reason_and_a_current_version_and_opens_the_conversion(self):
        from fastapi import HTTPException

        self.prepare("new")
        listed = self.check()
        with self.assertRaises(HTTPException):                                     # no version: refused
            stages.skip(self.db, self.repo, 1, stages.REVIEW, "not needed", None)
        self.db.rollback()
        with self.assertRaises(ValueError):
            stages.skip(self.db, self.repo, 1, stages.REVIEW, "  ", str(listed[stages.REVIEW]["version"]))
        skipped = stages.skip(self.db, self.repo, 1, stages.REVIEW, "a small repository",
                              str(listed[stages.REVIEW]["version"]))
        self.db.commit()
        self.assertEqual((skipped["status"], skipped["reason"]), ("skipped", "a small repository"))
        with self.assertRaises(HTTPException):                                     # a stale copy: refused
            stages.skip(self.db, self.repo, 1, stages.CONVERSION, "x", str(listed[stages.CONVERSION]["version"] + 5))
        self.db.rollback()
        entry = self.tab()
        self.assertEqual(entry.current_stage, stages.CONVERSION)
        self.assertTrue(entry.engines[engines.COPILOT]["runbook"])

    def test_a_rescan_resets_every_stage_and_clears_the_stage_folder(self):
        wt = Path(self.prepare("new")["worktree"])
        stand_in.mark_started(wt, stages.REVIEW)
        stand_in.write_review(wt, [VALID], [])
        self.assertEqual(self.check()[stages.REVIEW]["status"], "completed")
        done = self.prepare("keep")                                            # a rescan: refreshed in place
        self.assertEqual(done["action"], "refreshed")
        self.assertEqual({k: s["status"] for k, s in self.check().items()},
                         {stages.REVIEW: "waiting", stages.CONVERSION: "waiting"})
        self.assertFalse((wt / stages.REVIEW_OUTPUT).exists())
        self.assertFalse((wt / stages.marker_path(stages.REVIEW)).exists())
        self.assertNotIn("Changes to this order", (wt / paths.PLATFORM_INPUTS_DIR / "decision-sheet.md").read_text(encoding="utf-8"))

    def test_a_conversion_from_before_the_stages_keeps_working_as_it_did(self):
        from app import models

        wt = Path(self.prepare("new")["worktree"])
        # As one prepared before this change: no review skill in its inputs, and no stage rows.
        _git(wt, "rm", "-q", f"{paths.SKILLS_DIR}/{paths.REVIEW_SKILL}.md")
        _git(wt, *gitops.PLATFORM_IDENTITY, "commit", "-qm", "inputs before the stages")
        rec = {**self.record(), "head": _git(wt, "rev-parse", "HEAD")}
        convert._write_record(rec)
        self.db.query(models.ConversionStage).filter_by(repository_id=self.repo.id).delete()
        self.db.commit()
        listed = self.check()
        self.assertEqual(listed[stages.REVIEW]["status"], "skipped")
        self.assertIn("prepared before the review stage existed", listed[stages.REVIEW]["reason"])
        entry = self.tab()
        self.assertEqual(entry.current_stage, stages.CONVERSION)               # its runbook, as before
        self.assertTrue(entry.engines[engines.COPILOT]["runbook"])

    # ---------------------------------------------------------------- the external preparation

    def test_the_external_stage_is_absent_when_disabled(self):
        self.prepare("new")
        self.assertEqual(list(self.check()), [stages.REVIEW, stages.CONVERSION])
        self.assertNotIn(stand_in.NAME, Path(self.record()["runbook"]).read_text(encoding="utf-8"))
        self.assertNotIn(external.ASSISTANT, convert.assistants())

    def test_the_external_stage_checked_kept_recorded_and_offered_to_verify(self):
        self.enable_external()
        wt = Path(self.prepare("new")["worktree"])
        listed = self.check()
        self.assertEqual(list(listed), [stages.REVIEW, stages.EXTERNAL, stages.CONVERSION])
        runbook = Path(self.record()["runbook"]).read_text(encoding="utf-8")
        self.assertIn(f"## {stand_in.NAME}", runbook)
        self.assertIn("Use the skill `tidy-prep` to prepare this repository", runbook)     # from the prompt file
        self.assertIn("Use the skill `tidy-prep` in its conversion mode", runbook)         # its conversion section
        stages.skip(self.db, self.repo, 1, stages.REVIEW, "reviewed by hand", str(listed[stages.REVIEW]["version"]))
        self.db.commit()
        entry = self.tab()
        self.assertEqual(entry.current_stage, stages.EXTERNAL)
        self.assertIn("Use the skill `tidy-prep`", entry.stage_runbooks["external"])
        self.assertIsNone(entry.runbook)

        stand_in.mark_started(wt, stages.EXTERNAL)
        self.assertEqual(self.check()[stages.EXTERNAL]["status"], "in_progress")
        # An output quoting a secret-shaped value: refused by the secret check.
        stand_in.write_external(wt, {"project-notes.md": "The key is AKIAABCDEFGHIJKLMNOP for the feed.\n"})
        refused = self.check()[stages.EXTERNAL]
        self.assertEqual(refused["status"], "refused")
        self.assertIn("secret check", refused["reason"])
        # Fixed: kept in the worktree, never committed, and recorded.
        shutil.rmtree(wt / external.OUTPUT_DIR)
        head = self.record()["head"]
        stand_in.write_external(wt, {"project-notes.md": "src/App references src/Lib; the library's project format "
                                                         "changes first.\n"})
        kept = self.check()[stages.EXTERNAL]
        self.assertEqual(kept["status"], "completed", kept)
        self.assertEqual(kept["result"]["skill"], stand_in.SKILL)
        self.assertEqual(set(kept["result"]["promptChecksums"]), {"preparation", "conversion"})
        self.assertTrue(all(kept["result"]["promptChecksums"].values()))
        self.assertTrue(kept["result"]["at"])
        self.assertEqual(_git(wt, "rev-parse", "HEAD"), head)                       # nothing committed
        self.assertNotIn(external.OUTPUT_DIR, _git(wt, "ls-files"))
        self.assertEqual(_git(wt, "status", "--porcelain"), "")                     # nor staged: git ignores it
        self.assertTrue((wt / external.OUTPUT_DIR / "project-notes.md").is_file())
        self.assertEqual([f["path"] for f in self.record()["externalOutput"]], [external.DONE_FILE,
                                                                                 f"{external.OUTPUT_DIR}/project-notes.md"])
        self.assertEqual(convert.status(self.record())["state"], "prepared")
        # The conversion is current: the external tool's section is there, and Verify offers it.
        entry = self.tab()
        self.assertEqual(entry.current_stage, stages.CONVERSION)
        self.assertEqual(entry.external_conversion["name"], stand_in.NAME)
        self.assertEqual(convert.assistants()[external.ASSISTANT], stand_in.NAME)
        rec = convert.record_assistant(self.record(), external.ASSISTANT)
        self.assertEqual(convert.assistant_name(rec), stand_in.NAME)


    # ---------------------------------------------------------------- the proof of 2026-12-03

    def test_a_stand_in_review_with_valid_and_invalid_amendments(self):
        """The valid amendments change both engines' inputs identically and are recorded; one touching an excluded
        project is refused, and the rest still apply; each accepted one suggests a platform fix, on the tab and in the
        export."""
        from app.routers import conversion as routes

        self.model = amended_model.model
        wt = Path(self.prepare("new")["worktree"])
        stand_in.mark_started(wt, stages.REVIEW)
        excluded = {"kind": "add-work-item", "resolution": "applying-identity-provider-claims",
                    "places": [{"file": amended_model.OLD_TEST_FILE, "line": 5}], **amended_model.AGREED}
        stand_in.write_review(wt, [], [], amendments=[*amended_model.VALID, excluded])
        review = self.check()[stages.REVIEW]
        self.assertEqual(review["status"], "completed", review)
        outcomes = review["result"]["amendments"]
        self.assertEqual([o["outcome"] for o in outcomes], ["accepted"] * len(amended_model.VALID) + ["refused"])
        self.assertEqual(outcomes[-1]["why"], f"`{amended_model.OLD_TEST_FILE}` is outside the conversion's scope")
        self.assertEqual((review["result"]["amendmentsAccepted"], review["result"]["amendmentsRefused"]), (5, 1))
        self.assertEqual(_git(wt, "log", "-1", "--format=%s"), stages.REVIEW_COMMIT)
        self.assertEqual(convert.status(self.record())["state"], "prepared")
        # Both engines, the same text: the correction, the work item added for an uncovered place, the record.
        for name in ("applying-container-local-timezone", "applying-identity-provider-claims"):
            copilot = (wt / paths.UPGRADE_SKILLS_DIR / f"{name}.md").read_text(encoding="utf-8")
            claude_text = (wt / claude.skill_path(name)).read_text(encoding="utf-8")
            self.assertEqual(claude.neutral(claude_text.split("\n---\n", 1)[1]).strip(),
                             copilot.split("\n---\n", 1)[1].strip(), name)
        self.assertIn("**From this conversion's review:**",
                      (wt / paths.UPGRADE_SKILLS_DIR / "applying-container-local-timezone.md").read_text(encoding="utf-8"))
        sheet = (wt / paths.PLATFORM_INPUTS_DIR / "decision-sheet.md").read_text(encoding="utf-8")
        self.assertEqual(claude.neutral((wt / claude.INPUTS_DIR / "decision-sheet.md").read_text(encoding="utf-8")), sheet)
        self.assertIn("Add `applying-identity-provider-claims` at `src/App/Group.cs:12`: accepted. Agreed with A Developer.",
                      sheet)
        self.assertIn(f"refused, `{amended_model.OLD_TEST_FILE}` is outside the conversion's scope", sheet)
        # On the tab, and in the export an admin reads.
        entry = self.tab()
        self.assertEqual(len(entry.stages[0]["result"]["amendments"]), 6)
        rows = [r for r in routes.export_review_amendments("json", self.db)["amendments"]
                if r["repository"] == self.repo.name]
        self.assertEqual(len(rows), 6)
        self.assertEqual({r["fixKind"] for r in rows if r["outcome"] == "accepted"},
                         {amend.FIX_GUIDANCE, amend.FIX_GENERATOR, amend.FIX_CATALOG})
        csv_text = routes.export_review_amendments("csv", self.db).body.decode("utf-8")
        self.assertIn("applying-container-local-timezone", csv_text)

    def test_a_stand_in_external_output_refused_only_for_its_connection_string_then_redacted_and_kept(self):
        from fastapi import HTTPException

        self.enable_external()
        wt = Path(self.prepare("new")["worktree"])
        listed = self.check()
        stages.skip(self.db, self.repo, 1, stages.REVIEW, "reviewed by hand", str(listed[stages.REVIEW]["version"]))
        self.db.commit()
        stand_in.mark_started(wt, stages.EXTERNAL)
        stand_in.write_external(wt, amended_model.ExternalOutputSecrets.OUTPUT)
        refused = self.check()[stages.EXTERNAL]
        self.assertEqual(refused["status"], "refused")
        self.assertEqual(refused["evidence"]["refusedBy"], stages.SECRET_CHECK)
        self.assertTrue(refused["details"])
        self.assertTrue(all("providerName" not in d and "Timeout" not in d for d in refused["details"]), refused["details"])
        self.assertTrue(any("connection string" in d for d in refused["details"]))
        with self.assertRaises(HTTPException):                                     # a stale copy: refused
            stages.redact_external(self.db, self.repo, 1, str(refused["version"] + 3))
        self.db.rollback()
        kept = stages.redact_external(self.db, self.repo, 1, str(refused["version"]))
        self.db.commit()
        self.assertEqual(kept["status"], "completed", kept)
        text = (wt / external.OUTPUT_DIR / "notes.md").read_text(encoding="utf-8")
        self.assertIn("System.Data.SqlClient with a timeout of 120000", text)
        self.assertIn("[not copied: src/App/Web.config, OrdersConnectionString@connectionString, line 4]", text)
        self.assertNotIn("Sup3rS3cret", text)
        self.assertEqual([(r["file"], r["line"], r["check"]) for r in kept["result"]["redacted"]],
                         [(f"{external.OUTPUT_DIR}/notes.md", 2, "repository value")])
        self.assertNotIn(external.OUTPUT_DIR, _git(wt, "ls-files"))                # kept, never committed
        self.assertEqual(self.tab().current_stage, stages.CONVERSION)

    def test_a_skipped_external_preparation_leaves_no_output(self):
        self.enable_external()
        wt = Path(self.prepare("new")["worktree"])
        listed = self.check()
        stages.skip(self.db, self.repo, 1, stages.REVIEW, "reviewed by hand", str(listed[stages.REVIEW]["version"]))
        self.db.commit()
        stand_in.write_external(wt, amended_model.ExternalOutputSecrets.OUTPUT)
        refused = self.check()[stages.EXTERNAL]
        self.assertEqual(refused["status"], "refused")
        stages.skip(self.db, self.repo, 1, stages.EXTERNAL, "not this time", str(refused["version"]))
        self.db.commit()
        self.assertFalse((wt / external.OUTPUT_DIR).exists())


if __name__ == "__main__":
    unittest.main()
