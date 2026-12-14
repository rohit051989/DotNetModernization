"""The goal workflow extension, on a made-up fixture (tests.test_engine_inputs's model, with a change that has no
instruction yet).

- Off by default; with its setting on, preparation builds its input set beside both engines', checked the same way.
- The set is deterministic (built twice, byte-identical) and in parity with GitHub Copilot's and Claude Code's: each
  work item's instruction, the decision sheet, the addendum and the rules say the same, through MECHANICS.
- A change that needs a design decision keeps its task, is marked so, and is unresolved in its goal's Clarification
  Record.
- The post-check passes a stand-in of the goals the plugin creates, and reports a missing task, a changed Key files row
  and an unmarked default of another stack; the answers given for an unresolved row are read back.
- Both it and the external preparation enabled: refused, naming both settings, by the backend and by preflight.
- The runbook offers its section straight after preparation, and Verify offers it as an assistant.

Run: python -m unittest tests.test_extensions
"""
import json
import os
import re
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from app.engine import engines, inputs, paths
from app.engine.inputs import claude, render
from app.extensions import NotPrepared
from app.extensions import goal_workflow
from app.extensions.goal_workflow import check, preflight_check, texts
from app.extensions.goal_workflow import render as goal_render
from tests.test_engine_claude import sections
from tests.test_engine_inputs import _item, model

ON = {"GOAL_WORKFLOW_ENABLED": "true", "GOAL_WORKFLOW_NAME": "Goal flow", "GOAL_WORKFLOW_COMMAND": "plugin:create-goal",
      "GOAL_WORKFLOW_GOALS_DIR": "docs/implementation"}
ID = goal_workflow.ID


def fixture():
    m = model([*model()["items"], _item("undecided-thing", "undecided-way", steps=False, file="src/A/B.cs", line=3)])
    m["vocabulary"]["item_ids"].append("undecided-thing")
    m["vocabulary"]["resolution_ids"].append("undecided-way")
    return m


class Switched(unittest.TestCase):
    """Runs each test with the goal workflow on and the external preparation off, unless a test says otherwise."""
    env = ON
    external = False

    def setUp(self):
        patches = [mock.patch.dict(os.environ, self.env),
                   mock.patch("app.config.settings.external_preparation_enabled", self.external)]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)


class OffByDefault(unittest.TestCase):
    def test_no_set_and_no_assistant_unless_enabled(self):
        with mock.patch.dict(os.environ, {"GOAL_WORKFLOW_ENABLED": "false"}):
            files, missing = inputs.build_both(fixture(), None)
            from app.engine import convert

            self.assertNotIn(ID, files)
            self.assertNotIn(ID, missing)
            self.assertNotIn(ID, convert.assistants())


class TheInputSet(Switched):
    def setUp(self):
        super().setUp()
        self.files, self.missing = inputs.build_both(fixture(), None)
        self.set = self.files[ID]

    def test_built_beside_both_engines_and_deterministic(self):
        self.assertIn(engines.COPILOT, self.files)
        self.assertIn(engines.CLAUDE, self.files)
        again, _ = inputs.build_both(fixture(), None)
        self.assertEqual(json.dumps(again[ID], sort_keys=True).encode(), json.dumps(self.set, sort_keys=True).encode())
        manifest = json.loads(self.set[goal_render.MANIFEST])
        self.assertEqual([f["path"] for f in manifest["files"]], sorted(p for p in self.set if p != goal_render.MANIFEST))
        for path in self.set:
            self.assertFalse(path.startswith((".claude/", ".github/")), path)

    def test_in_parity_with_the_other_two_engines(self):
        copilot = self.files[engines.COPILOT]
        theirs = self.files[engines.CLAUDE]
        items = {p.rsplit("/", 1)[1].split("-", 2)[2][:-3]: t for p, t in self.set.items()
                 if p.startswith(goal_render.WORK_ITEMS_DIR + "/") and goal_render.BEGIN in t}
        self.assertEqual(len(items), 4)
        for name, text in items.items():
            mine = claude._strip_frontmatter(copilot[f"{paths.UPGRADE_SKILLS_DIR}/{name}.md"])
            self.assertEqual(goal_render.neutral(goal_render.instruction_of(text)), mine.rstrip("\n"), name)
            self.assertEqual(claude.neutral(claude._strip_frontmatter(theirs[claude.skill_path(name)])), mine, name)
        for name in ("decision-sheet.md", "assessment-addendum.md"):
            self.assertEqual(goal_render.neutral(self.set[f"{goal_render.REQUIREMENTS_DIR}/{name}"]),
                             copilot[f"{paths.PLATFORM_INPUTS_DIR}/{name}"], name)
        rules = {k: goal_render.neutral(v) for k, v in sections(self.set[goal_render.README]).items()}
        for title, body in sections(copilot[paths.COPILOT_INSTRUCTIONS]).items():
            self.assertEqual(rules.get(title), body, title)

    def test_a_change_without_an_instruction_needs_a_design_decision(self):
        path = f"{goal_render.WORK_ITEMS_DIR}/WI-05-applying-undecided-way.md"
        text = self.set[path]
        self.assertIn(f"> Status: {goal_render.NEEDS_DECISION}.", text)
        self.assertIn("`src/A/B.cs:3`", text)
        self.assertIn("## The open question", text)
        self.assertNotIn(goal_render.BEGIN, text)
        goal = next(t for p, t in self.set.items() if p.endswith(".create-goal.md"))
        row = next(line for line in goal.split("\n") if "(WI-05)" in line)
        self.assertIn(goal_render.UNRESOLVED, row)
        self.assertIn("(needs a design decision)", goal)
        self.assertEqual(goal_workflow.EXTENSION.record_entry(self.set), {"needsDecision": ["WI-05-applying-undecided-way"]})

    def test_each_task_has_its_key_files_projects_and_order(self):
        text = self.set[f"{goal_render.WORK_ITEMS_DIR}/WI-01-applying-container-local-timezone.md"]
        self.assertIn("| `src/A/A.cs` | changed by this work item [SOURCED: WI-01, Files this changes] | modify |", text)
        self.assertIn("### Projects, bottom-up\n\n- `src/A/A.csproj`", text)
        self.assertNotIn("decides", self.set[goal_render.GOAL_PLAN].lower())
        self.assertIn("1. WI-01 `applying-container-local-timezone`", self.set[goal_render.GOAL_PLAN])
        self.assertIn("before_task", self.set[goal_render.CONFIG])
        self.assertNotIn("rebase origin", self.set[goal_render.CONFIG])

    def test_projects_are_listed_bottom_up(self):
        m = fixture()
        m["projects"] = [{"path": "src/A/A.csproj", "framework": "net8.0"}, {"path": "src/L/L.csproj", "framework": "net8.0"}]
        m["references"] = {"src/A/A.csproj": ["src/L/L.csproj"]}
        m["items"][0]["occurrences"].append({"project": "src/L/L.csproj", "file": "src/L/L.cs", "value": None,
                                             "certainty": "confirmed", "lines": [{"line": 2, "value": "x", "member": "M",
                                                                                  "type": "T", "certainty": None}]})
        self.assertEqual(goal_render._projects(m, m["items"][0]), ["src/L/L.csproj", "src/A/A.csproj"])

    def test_a_goal_holds_at_most_eight_tasks_of_one_phase(self):
        m = fixture()
        m["items"] = [_item(f"thing-{n}", f"way-{n}", file=f"src/A/F{n}.cs") for n in range(10)]
        m["vocabulary"]["item_ids"] += [f"thing-{n}" for n in range(10)]
        m["vocabulary"]["resolution_ids"] += [f"way-{n}" for n in range(10)]
        goals = goal_render.plan(m, render.work_items(m))
        self.assertEqual([len(g["tasks"]) for g in goals], [8, 2])
        self.assertTrue(goals[0]["title"].endswith("part 1 of 2"))

    def test_never_over_a_file_the_repository_has(self):
        m = fixture()
        m["files"] = [".goal-workflow.md", "src/A/A.cs", "src/A/appsettings.json", "src/A/B.cs"]
        files, missing = inputs.build_both(m, None)
        self.assertNotIn(ID, files)
        self.assertIn(".goal-workflow.md", missing[ID])
        self.assertIn(engines.COPILOT, files)


class BothEnabledIsRefused(Switched):
    external = True

    def test_the_backend_and_preflight_name_both_settings(self):
        files, missing = inputs.build_both(fixture(), None)
        self.assertNotIn(ID, files)
        self.assertIn("GOAL_WORKFLOW_ENABLED", missing[ID])
        self.assertIn("EXTERNAL_PREPARATION_ENABLED", missing[ID])
        found = preflight_check.check({**ON, "EXTERNAL_PREPARATION_ENABLED": "true"})
        fail = [x for x in found if x[0] == "FAIL"]
        self.assertEqual(len(fail), 1)
        self.assertIn("GOAL_WORKFLOW_ENABLED", fail[0][2])
        self.assertIn("EXTERNAL_PREPARATION_ENABLED", fail[0][2])
        self.assertFalse([x for x in preflight_check.check(ON) if x[0] == "FAIL"])

    def test_input_set_raises_not_prepared(self):
        with self.assertRaises(NotPrepared):
            goal_workflow.EXTENSION.input_set(fixture(), None, render.render(fixture()), render.work_items(fixture()))


# ---------------------------------------------------------------- the post-check, on a stand-in of the plugin's output

def stand_in(worktree: Path, files: dict[str, str], answer: str | None = "Use the adapter (Pat Example)") -> None:
    """The inputs written into `worktree`, then goals and tasks as a create-goal step would write them from each goal
    text: the title, the Clarification Record (the unresolved row answered), and one task per entry, its Key files
    copied from its work item file; then created.json."""
    for rel, text in files.items():
        (worktree / rel).parent.mkdir(parents=True, exist_ok=True)
        (worktree / rel).write_text(text, encoding="utf-8")
    for rel in ("src/A/A.cs", "src/A/B.cs", "src/A/appsettings.json"):
        (worktree / rel).parent.mkdir(parents=True, exist_ok=True)
        (worktree / rel).write_text("x", encoding="utf-8")
    created = []
    for goal in check.planned(worktree):
        text = (worktree / goal["file"]).read_text(encoding="utf-8")
        folder = f"docs/implementation/PENDING/{Path(goal['file']).name.split('.')[0]}"
        target = worktree / folder
        target.mkdir(parents=True)
        record = text.partition("## Clarification Record")[2]
        if answer:
            record = record.replace(goal_render.UNRESOLVED, answer)
        (target / "goal.md").write_text(f"# {text.split(chr(10), 1)[0]}\n\nintegration_verified: false\n"
                                        f"test_matrix_verified: false\n\n## Clarification Record{record}", encoding="utf-8")
        for n, wi_files in enumerate(goal["tasks"], 1):
            lead = (worktree / wi_files[0]).read_text(encoding="utf-8")
            wi_id = re.search(r"WI-\d{2}", wi_files[0]).group(0)
            table = goal_render.KEY_FILES_HEADING + lead.partition(goal_render.KEY_FILES_HEADING)[2].partition("\n### ")[0]
            (target / f"task{n}.md").write_text(f"# {wi_id}: task\n\n## Spring profiles\n\nN/A: a .NET conversion\n\n"
                                                f"{table}\n", encoding="utf-8")
        (target / f"task{len(goal['tasks']) + 1}.md").write_text("# Integration task\n", encoding="utf-8")
        created.append({"goalFile": goal["file"], "directory": folder})
    (worktree / check.CREATED).parent.mkdir(parents=True, exist_ok=True)
    (worktree / check.CREATED).write_text(json.dumps({"goals": created}), encoding="utf-8")


class PostCheck(Switched):
    def setUp(self):
        super().setUp()
        files, _ = inputs.build_both(fixture(), None)
        self.files = files[ID]
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.worktree = Path(self.tmp.name)

    def run_check(self, changed=()):
        return check.check(self.worktree, list(changed), "docs/implementation", None, fixture()["vocabulary"])

    def folder(self):
        return next((self.worktree / "docs/implementation/PENDING").iterdir())

    def test_a_faithful_stand_in_passes_and_the_answer_is_read_back(self):
        stand_in(self.worktree, self.files)
        result = self.run_check(["docs/implementation/PENDING/x/goal.md"])
        self.assertEqual(result["problems"], [])
        self.assertTrue(result["passed"])
        self.assertEqual(result["answers"], [{"workItem": "WI-05", "change": "Undecided thing",
                                              "answer": "Use the adapter (Pat Example)",
                                              "how": "unresolved: ask the developer before writing WI-05's task, and "
                                                     "write the answer here, with their name"}])
        self.assertEqual(result["goals"][0]["tasks"], 6)

    def test_an_unanswered_decision_is_reported(self):
        stand_in(self.worktree, self.files, answer=None)
        self.assertTrue(any("WI-05: needs a design decision, and no answer" in p for p in self.run_check()["problems"]))

    def test_a_missing_task_is_reported(self):
        stand_in(self.worktree, self.files)
        (self.folder() / "task3.md").unlink()
        self.assertIn("WI-03 is in no task: goal 1 is missing its task", self.run_check()["problems"])

    def test_a_changed_key_files_row_is_reported(self):
        stand_in(self.worktree, self.files)
        task = self.folder() / "task1.md"
        task.write_text(task.read_text(encoding="utf-8").replace("| modify |", "| create |"), encoding="utf-8")
        self.assertIn("goal 1, WI-01: Key files row changed: `src/A/A.cs` is create, its work item says modify",
                      self.run_check()["problems"])

    def test_an_unmarked_default_of_another_stack_is_reported(self):
        stand_in(self.worktree, self.files)
        task = self.folder() / "task2.md"
        task.write_text(task.read_text(encoding="utf-8") + "\nBuild with Gradle.\n", encoding="utf-8")
        problems = self.run_check()["problems"]
        self.assertTrue(any("task2.md" in p and "`Gradle`" in p for p in problems), problems)
        self.assertFalse(any("Spring" in p for p in problems), problems)    # marked N/A: not reported

    def test_a_changed_decision_and_a_change_outside_the_goals_are_reported(self):
        stand_in(self.worktree, self.files)
        goal = self.folder() / "goal.md"
        goal.write_text(goal.read_text(encoding="utf-8").replace("| Container local timezone | auto",
                                                                 "| Something else | auto"), encoding="utf-8")
        problems = self.run_check(["src/A/A.cs"])["problems"]
        self.assertTrue(any("row 1 (Approach for Datetime now usage (WI-01)) was changed" in p for p in problems), problems)
        self.assertTrue(any("changed outside `docs/implementation/`: src/A/A.cs" in p for p in problems), problems)

    def test_no_created_list_is_reported(self):
        for rel, text in self.files.items():
            (self.worktree / rel).parent.mkdir(parents=True, exist_ok=True)
            (self.worktree / rel).write_text(text, encoding="utf-8")
        result = self.run_check()
        self.assertFalse(result["passed"])
        self.assertIn(check.CREATED, result["problems"][0])


class RunbookAndVerify(Switched):
    def record(self):
        return {"number": 3, "engagement": "t-engagement", "repository": "fixture", "worktree": "C:\\wt\\conversion-3",
                "branch": "conversion/3", "baseline": "0" * 40, "solution": "in-scope.sln",
                "extensions": {ID: {"prepared": True, "needsDecision": ["WI-05-applying-undecided-way"]}}}

    def test_its_section_is_offered_straight_after_preparation(self):
        from app import extensions

        listed = extensions.runbook_sections(self.record())
        self.assertEqual([x["id"] for x in listed], [ID])
        text = listed[0]["runbook"]
        self.assertTrue(text.startswith("## C. Goal flow"))
        self.assertIn("no review stage", text)
        self.assertIn("`plugin:create-goal`", text)
        self.assertIn(".conversion-stages\\goal-workflow\\STARTED", text)
        self.assertIn("python -m app.extensions.goal_workflow check --engagement t-engagement", text)
        self.assertIn("`WI-05-applying-undecided-way`", text)
        self.assertIn("--assistant goal-workflow", text)

    def test_not_prepared_says_why(self):
        rec = {**self.record(), "extensions": {ID: {"prepared": False, "notPrepared": "the repository already has x"}}}
        self.assertIn("Not prepared for Goal flow: the repository already has x.", goal_workflow.runbook_section(rec))

    def test_verify_offers_it(self):
        from app.engine import convert

        self.assertEqual(convert.assistants()[ID], "Goal flow")

    def test_its_inputs_are_excluded_from_the_verifiers_comparison(self):
        for p in (".conversion-goals/", ".goal-workflow.md", "docs/requirements/modernization/"):
            self.assertIn(p, paths.EXCLUDED_FROM_COMPARISON)


class TemplateOverrides(Switched):
    """GOAL_WORKFLOW_TEMPLATES_DIR: a file there replaces the built-in template of its name. Each override is used and
    preflight lists it; one naming a secret, not self-contained, with a placeholder its template lacks, or in a folder
    inside a repository is refused. An empty folder, or copies of the built-ins, change nothing."""

    MARK = "Installation's own wording"

    def setUp(self):
        super().setUp()
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        patch = mock.patch.dict(os.environ, {"GOAL_WORKFLOW_TEMPLATES_DIR": str(self.folder)})
        patch.start()
        self.addCleanup(patch.stop)

    def write(self, name: str, text: str) -> None:
        (self.folder / name).write_text(text, encoding="utf-8")

    def built_in(self, name: str) -> str:
        return (texts.BUILT_IN / name).read_text(encoding="utf-8")

    def runbook(self) -> str:
        return goal_workflow.runbook_section(RunbookAndVerify.record(self))

    def test_an_override_of_each_template_is_used_and_listed_by_preflight(self):
        with mock.patch.dict(os.environ, {"GOAL_WORKFLOW_TEMPLATES_DIR": ""}):
            plain, _ = inputs.build_both(fixture(), None)
        for name in texts.NAMES:
            self.write(name, f"{self.MARK} ({name})\n\n" + self.built_in(name))
        files, missing = inputs.build_both(fixture(), None)
        self.assertNotIn(ID, missing)
        for engine in (engines.COPILOT, engines.CLAUDE):                     # what both engines are told: unchanged
            self.assertEqual(files[engine], plain[engine], engine)
        self.assertIn(f"{self.MARK} (goal-workflow-config.md)", files[ID][goal_render.CONFIG])
        goals = [p for p in files[ID] if p.startswith(goal_render.GOAL_TEXTS_DIR + "/")]
        self.assertTrue(goals)
        for p in goals:
            self.assertTrue(files[ID][p].startswith(f"{self.MARK} (create-goal.md)"), p)
        self.assertTrue(goal_workflow.create_goals_message().startswith(f"{self.MARK} (create-goals-message.md)"))
        runbook = self.runbook()
        self.assertTrue(runbook.startswith(f"{self.MARK} (runbook.md)"))
        self.assertIn(f"{self.MARK} (create-goals-message.md)", runbook)          # the message, inside the runbook
        self.assertEqual(texts.overridden(), list(texts.NAMES))
        listed = preflight_check.check({**ON, "GOAL_WORKFLOW_TEMPLATES_DIR": str(self.folder)})
        self.assertIn(("NOTE", "goal workflow templates", f"overridden from {self.folder}: " + ", ".join(texts.NAMES)),
                      listed)

    def test_only_the_templates_with_a_file_are_overridden(self):
        self.write(texts.RUNBOOK, f"## C. $name\n\n{self.MARK}\n")
        self.assertEqual(texts.overridden(), [texts.RUNBOOK])
        self.assertEqual(self.runbook(), f"## C. Goal flow\n\n{self.MARK}\n")
        self.assertNotIn(self.MARK, goal_workflow.create_goals_message())
        listed = preflight_check.check({**ON, "GOAL_WORKFLOW_TEMPLATES_DIR": str(self.folder)})
        self.assertIn(("NOTE", "goal workflow templates", f"overridden from {self.folder}: runbook.md"), listed)

    def test_an_empty_folder_or_copies_of_the_built_ins_change_nothing(self):
        with mock.patch.dict(os.environ, {"GOAL_WORKFLOW_TEMPLATES_DIR": ""}):
            before, _ = inputs.build_both(fixture(), None)
            runbook, message = self.runbook(), goal_workflow.create_goals_message()
        for copies in (False, True):
            if copies:
                for name in texts.NAMES:
                    self.write(name, self.built_in(name))
            with self.subTest(copies=copies):
                after, _ = inputs.build_both(fixture(), None)
                self.assertEqual(json.dumps(after, sort_keys=True), json.dumps(before, sort_keys=True))
                self.assertEqual(self.runbook(), runbook)
                self.assertEqual(goal_workflow.create_goals_message(), message)

    def test_an_override_naming_a_secret_is_refused(self):
        for name in texts.NAMES:
            with self.subTest(name=name):
                for other in texts.NAMES:
                    (self.folder / other).unlink(missing_ok=True)
                self.write(name, self.built_in(name) + "\nFeed: https://builder:Pa55word99@feed.client-a.example/nuget\n")
                files, missing = inputs.build_both(fixture(), None)
                self.assertNotIn(ID, files)
                self.assertIn("names a secret", missing[ID])
                self.assertIn(str(self.folder / name), missing[ID])
                self.assertNotIn("Pa55word99", missing[ID])                    # the finding never quotes the value
                self.assertIn("Not available: the template override", self.runbook())
                self.assertNotIn("Pa55word99", self.runbook())
                self.assertIn(engines.COPILOT, files)                          # both engines' inputs stand
                self.assertIn(engines.CLAUDE, files)

    def test_an_override_that_is_not_self_contained_is_refused(self):
        self.write(texts.CREATE_GOAL, self.built_in(texts.CREATE_GOAL) + "\nSee docs/36-COPILOT-ENHANCED-CONVERSION.md.\n")
        _, missing = inputs.build_both(fixture(), None)
        self.assertIn("is not self-contained", missing[ID])
        self.assertIn("platform document", missing[ID])

    def test_a_placeholder_the_template_does_not_offer_is_refused(self):
        self.write(texts.CONFIG, "$note\n$no_such_value\n")
        _, missing = inputs.build_both(fixture(), None)
        self.assertIn("has a placeholder goal-workflow-config.md does not offer", missing[ID])
        self.assertIn("$build", missing[ID])

    def test_a_folder_inside_a_repository_is_refused_by_the_backend_and_preflight(self):
        repository = texts.in_a_repository(Path(__file__))
        if repository is None:
            self.skipTest("this copy of the platform is not inside a git repository")
        inside = Path(__file__).resolve().parent
        cfg = {**ON, "GOAL_WORKFLOW_TEMPLATES_DIR": str(inside)}
        with mock.patch.dict(os.environ, {"GOAL_WORKFLOW_TEMPLATES_DIR": str(inside)}):
            self.assertTrue(any("outside every repository" in p for p in goal_workflow.EXTENSION.problems()))
            _, missing = inputs.build_both(fixture(), None)
            self.assertIn("outside every repository", missing[ID])
        self.assertTrue(any(level == "FAIL" and "outside every repository" in detail
                            for level, _, detail in preflight_check.check(cfg)))

    def test_preflight_says_nothing_of_templates_without_the_setting_and_knows_every_template(self):
        self.assertFalse([x for x in preflight_check.check(dict(ON)) if x[1] == "goal workflow templates"])
        self.assertEqual(preflight_check.TEMPLATE_NAMES, texts.NAMES)
        self.assertEqual(sorted(p.name for p in texts.BUILT_IN.iterdir()), sorted(texts.NAMES))
