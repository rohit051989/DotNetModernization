"""The goal workflow's input set: the conversion as requirements a goal-based workflow plugin's create-goal step turns
into goals and tasks itself, rendered from the one content model (36-COPILOT-ENHANCED-CONVERSION Part Q, "A third input
set for a goal workflow").

The content is GitHub Copilot's, produced once by app.engine.inputs.render: each work item's instruction, the decision
sheet, the assessment addendum and the rules, through `MECHANICS` (where they are; nothing else differs). Around it, in
the form a task takes, what the plugin would otherwise infer: each task's Key files, projects bottom-up, dependencies and
acceptance criteria, the goal split, and each goal's create-goal text with its Clarification Record.

| Output | Where |
|---|---|
| The overview: rules, the template overrides for .NET, the work items in order | `docs/requirements/modernization/README.md` |
| One requirement file per work item | `docs/requirements/modernization/work-items/WI-<nn>-<name>.md` |
| Decision sheet, assessment addendum | `docs/requirements/modernization/` |
| The goal plan, each goal's create-goal text, the inputs manifest | `.conversion-goals/` |
| The plugin's configuration: no fetch or rebase before a task, the build and test after it | `.goal-workflow.md` |

A change with no instruction yet is not left out: it keeps its place in its phase's goal, its requirement file says it
needs a design decision, with its places and the open question, and its goal's Clarification Record lists it as
unresolved, for the developer to answer. No file the repository already has is ever written: when one of these paths is
taken, the set is not prepared (NotPrepared), and both engines' inputs stand.
"""
import re
import string
from pathlib import Path

from app.engine import paths
from app.engine.inputs import claude
from app.engine.inputs import render as rendering
from app.extensions import NotPrepared
from app.extensions.goal_workflow import texts

REQUIREMENTS_DIR = "docs/requirements/modernization"
WORK_ITEMS_DIR = f"{REQUIREMENTS_DIR}/work-items"
README = f"{REQUIREMENTS_DIR}/README.md"
GOALS_DIR = ".conversion-goals"
GOAL_PLAN = f"{GOALS_DIR}/goal-plan.md"
GOAL_TEXTS_DIR = f"{GOALS_DIR}/goals"
MANIFEST = f"{GOALS_DIR}/inputs-manifest.json"
CONFIG = ".goal-workflow.md"

MAX_TASKS = 8                      # the plugin's most tasks in one goal, besides the integration task it adds
BEGIN = "<!-- the work item's instruction, as every assistant of this conversion has it: begin -->"
END = "<!-- the work item's instruction: end -->"
READY, NEEDS_DECISION = "ready", "needs a design decision"
UNRESOLVED = "UNRESOLVED: ask the developer; never guess"
DESIGN_QUESTIONS = "Design questions for"   # a Clarification Record row's ambiguity: its work item's design questions
KEY_FILES_HEADING = "### Key files"
STATUS_OF = {"update": "modify", "create": "create", "reference": "reference"}

# The engine mechanics in the shared content: (GitHub Copilot's text, this set's text). Applied in this order to render,
# the other way round to compare (`neutral`). Nothing else differs.
# The folder of the work items comes after the folder holding it, so that comparing undoes it first.
MECHANICS = (
    (".github/platform-inputs/", f"{REQUIREMENTS_DIR}/"),
    ("`.github/upgrades/skills/`", f"`{WORK_ITEMS_DIR}/`"),
    ("custom upgrade instruction under", "work item file under"),
    ("the upgrade tool's own assessment", "a general assessment of the upgrade"),
    ("The answers to give at the upgrade tool's upgrade-options stage, and the approach for each change.",
     "The answers to the upgrade's options, and the approach for each change."),
    ("skill `writing-characterization-tests`", "task's testing strategy"),
    ("global instructions for GitHub Copilot upgrade;", "overview of this conversion's goals and tasks;"),
)


def to_goal(text: str) -> str:
    for copilot, goal in MECHANICS:
        text = text.replace(copilot, goal)
    return text


def neutral(text: str) -> str:
    """This set's text with its mechanics put back as GitHub Copilot's: for comparing the renderings."""
    for copilot, goal in reversed(MECHANICS):
        text = text.replace(goal, copilot)
    return text


def instruction_of(work_item_text: str) -> str:
    """The instruction a requirement file carries, between its markers: the same as GitHub Copilot's, through
    MECHANICS. "" for a change that needs a design decision, which has none."""
    _, found, rest = work_item_text.partition(BEGIN + "\n")
    return rest.partition("\n" + END)[0] if found else ""


# ---------------------------------------------------------------- the plan: tasks and goals

def needs_decision(model: dict) -> list[dict]:
    """The changes with places but no instruction yet (no approach, or an approach without engine-facing guidance), in
    the model's order. Both engines are told to leave them unchanged; here each keeps a task, for the developer to
    decide."""
    return [i for i in model["items"] if i["occurrences"]
            and (i["resolution"] is None or not i["resolution"].get("guidance"))]


def plan(model: dict, items: list[dict]) -> list[dict]:
    """The goals in order: [{number, title, file, phase, tasks: [{number, work_items: [wi]}]}], each wi {id, name, file,
    status, entry | item}. Tasks follow the conversion's plan (render.work_items: phases, references, ordering rules,
    the review's accepted moves); work items that are one unit (`together_with`) are one task. A change that needs a
    design decision is a task of its own, after the work items of its phase. A goal holds one phase's tasks, at most
    MAX_TASKS of them, so no goal spans a phase boundary."""
    tasks: list[dict] = []
    for entry in items:
        wi = {"status": READY, "entry": entry, "item": entry["item"], "phase": entry["phase"], "name": entry["name"]}
        if entry.get("together_with") and tasks:
            tasks[-1]["work_items"].append(wi)
        else:
            tasks.append({"phase": entry["phase"], "work_items": [wi]})
    for item in needs_decision(model):
        phase = rendering.phase_of(item)
        res = item["resolution"]
        wi = {"status": NEEDS_DECISION, "entry": None, "item": item, "phase": phase,
              "name": rendering.skill_name(res["id"]) if res else "needs-decision"}
        at = max((n + 1 for n, t in enumerate(tasks) if t["phase"] <= phase), default=0)
        tasks.insert(at, {"phase": phase, "work_items": [wi]})
    number = 0
    for task in tasks:
        for wi in task["work_items"]:
            number += 1
            wi["id"] = f"WI-{number:02d}"
            wi["file"] = f"{WORK_ITEMS_DIR}/{wi['id']}-{wi['name']}.md"
    goals: list[dict] = []
    for phase in sorted({t["phase"] for t in tasks}):
        mine = [t for t in tasks if t["phase"] == phase]
        chunks = [mine[k:k + MAX_TASKS] for k in range(0, len(mine), MAX_TASKS)]
        for part, chunk in enumerate(chunks, 1):
            title = (f"Upgrade to {model['engagement']['target_framework']}: phase {phase}, "
                     f"{rendering.PHASES[phase].lower()}" + (f", part {part} of {len(chunks)}" if len(chunks) > 1 else ""))
            goals.append({"number": len(goals) + 1, "title": title, "phase": phase, "tasks": chunk})
    for goal in goals:
        goal["file"] = f"{GOAL_TEXTS_DIR}/{goal['number']:02d}-{_slug(goal['title'])}.create-goal.md"
        for n, task in enumerate(goal["tasks"], 1):
            task["number"] = n
            for wi in task["work_items"]:
                wi["goal"], wi["task"] = goal["number"], n
    return goals


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:50].rstrip("-")


def work_items_of(goals: list[dict]) -> list[dict]:
    return [wi for g in goals for t in g["tasks"] for wi in t["work_items"]]


# ---------------------------------------------------------------- one work item's requirement file

def _projects(model: dict, item: dict) -> list[str]:
    """The item's projects in the conversion, bottom-up: a project before every project that references it."""
    left, _ = rendering._left_out(model)
    projects = {o["project"] for o in item["occurrences"] if o.get("project")}
    projects |= {e["project"] for e in rendering.impact_of(model, item) if e.get("project")}
    projects -= left
    depth = {p: len(rendering._referenced(model, {p}) & projects) for p in projects}
    return sorted(projects, key=lambda p: (depth[p], p.lower()))


def _exists(model: dict, path: str) -> bool:
    files = model.get("files")
    return not files or path in set(files)


def _paired_test(model: dict, project: str | None, path: str) -> str:
    """Where a new production file's test goes: beside the test of another file of its project, else in the project's
    own test project folder (`<folder>.Tests/`)."""
    stem = Path(path).name.rsplit(".", 1)[0].replace("*", "New")
    for m in model.get("test_mappings") or []:
        if project and rendering._owner(m["source_file"], [project]) == project:
            return f"{m['test_file'].rsplit('/', 1)[0]}/{stem}Tests.cs"
    folder = (project or path).rsplit("/", 1)[0] if "/" in (project or path) else "Tests"
    return f"{folder}.Tests/{stem}Tests.cs"


def key_files(model: dict, wi: dict) -> list[dict]:
    """The task's Key files, as the plugin's gates read them: [{file, purpose, status}] with status modify, create or
    reference. From the work item's own tables only: its impact rows (update is modify), the files of its places, the
    tests that use its code (reference: kept, never changed), and a paired test for each new production `.cs` file. A
    file to modify or read exists in the repository."""
    item, label = wi["item"], wi["id"]
    rows: dict[str, dict] = {}

    def add(path: str, purpose: str, status: str) -> None:
        if status != "create" and not _exists(model, path):
            return
        rows.setdefault(path, {"file": path, "purpose": purpose, "status": status})

    if wi["status"] == READY:
        for e in rendering.impact_of(model, item):
            status = STATUS_OF.get(e.get("action"), "modify")
            path = e.get("file") or e.get("proposed")
            if not path:
                continue
            what = {"modify": "changed by this work item", "create": "created by this work item",
                    "reference": "its specification: read it, never change it"}[status]
            add(path, f"{what} [SOURCED: {label}, Files this changes]", status)
        places = [o for o in rendering.plan_item(item)["apply"] if o.get("file")]
    else:
        places = [o for o in item["occurrences"] if o.get("file")]
    report = wi["status"] == READY and (item["resolution"] or {}).get("id") in rendering.REPORT_ONLY
    for occ in places:
        if report:                          # a report-only approach changes nothing: its places are read
            add(occ["file"], f"a place to report on: read it, never change it [SOURCED: {label}, Places]", "reference")
            continue
        purpose = ("a place of this change" if wi["status"] == READY
                   else "a place of this change; what changes there is the developer's decision")
        add(occ["file"], f"{purpose} [SOURCED: {label}, Places]", "modify")
    for m in (rendering.tests_of(model, item) if wi["status"] == READY else []):
        add(m["test_file"], f"a test that uses this code: keep it passing [SOURCED: {label}, Tests that use this code]",
            "reference")
    for row in list(rows.values()):
        path = row["file"]
        if row["status"] == "create" and path.lower().endswith(".cs") and "test" not in path.lower():
            owner = rendering._owner(path.replace("*", "x"), [p["path"] for p in model.get("projects") or []])
            test = _paired_test(model, owner, path)
            rows.setdefault(test, {"file": test, "purpose": f"the test of `{path}` [SOURCED: {label}, Files this changes]",
                                   "status": "create"})
    return sorted(rows.values(), key=lambda r: r["file"].lower())


def _key_files_table(rows: list[dict]) -> list[str]:
    out = [KEY_FILES_HEADING, "", "| File | Purpose | Status |", "|---|---|---|"]
    out += [f"| `{rendering._md(r['file'])}` | {rendering._md(r['purpose'])} | {r['status']} |" for r in rows]
    if not rows:
        out.append("| (none listed) | the work item names no file | |")
    return out


def _depends_on(wi: dict, by_name: dict[str, dict]) -> list[str]:
    entry = wi["entry"] or {}
    out = []
    if entry.get("together_with") and entry["together_with"] in by_name:
        lead = by_name[entry["together_with"]]
        out.append(f"- {lead['id']} (`{lead['name']}`): the same task and commit; it comes first "
                   f"[SOURCED: {wi['id']}, Prerequisites]")
    for follows in entry.get("follows") or []:
        other = by_name.get(follows["name"])
        if other and other["id"] != wi["id"]:
            out.append(f"- {other['id']} (`{other['name']}`): {follows['why']} [SOURCED: {wi['id']}, Prerequisites]")
    return out or ["- None among this conversion's work items."]


def _for_the_task(model: dict, wi: dict, by_name: dict[str, dict], done: list[str]) -> list[str]:
    out = ["", "## For the task", "",
           f"Copy these into task {wi['task']} of goal {wi['goal']} as they are: they come from this conversion's "
           "inputs, not from a reading of the code.", "",
           "### Projects, bottom-up", ""]
    projects = _projects(model, wi["item"])
    out += [f"- `{p}` [SOURCED: {wi['id']}, Places]" for p in projects] or ["- No project is recorded for its places."]
    out += [""] + _key_files_table(key_files(model, wi))
    out += ["", "### Depends on", ""] + _depends_on(wi, by_name)
    out += ["", "### Acceptance criteria", ""] + done
    return out


def _done_lines(copilot_text: str) -> list[str]:
    _, found, rest = copilot_text.partition("\n## Done when\n")
    return [line for line in rest.strip("\n").split("\n") if line.startswith("- [ ]")] if found else []


def needs_decision_places(wi: dict) -> str:
    """Where a needs-decision work item's full places list goes, when it is longer than its file lists."""
    return f"{REQUIREMENTS_DIR}/places/{wi['id']}-{wi['name']}.md"


def work_item_file(model: dict, wi: dict, copilot_text: str | None, by_name: dict[str, dict]) -> str:
    """One work item's requirement file: GitHub Copilot's instruction through MECHANICS, between markers, then what the
    task takes from it. A change that needs a design decision has its places and the open question instead."""
    item = wi["item"]
    res = item["resolution"]
    out = [f"# {wi['id']}: " + (f"{res['name']} — {item['name']}" if wi["status"] == READY
                               else f"{item['name']} — {NEEDS_DECISION}"), "",
           rendering.generated_note(model),
           f"> Status: {wi['status']}. Task {wi['task']} of goal {wi['goal']}. Work item `{wi['name']}`.", ""]
    if wi["status"] == READY:
        out += ["The instruction below is this work item's, the same as every assistant of this conversion has. The "
                "section after it gives what the task takes from it. Every statement in this file comes from this "
                f"conversion's inputs [SOURCED: {wi['id']}, decision-sheet.md].", "",
                BEGIN, to_goal(claude._strip_frontmatter(copilot_text)).rstrip("\n"), END]
        done = _done_lines(copilot_text)
    else:
        target = model["engagement"]["target_framework"]
        out += ["No instruction is written for this change yet. Do not guess an approach: ask the developer the question "
                "below before writing this task, record the answer in the goal's Clarification Record, and write the "
                f"task from that answer alone [SOURCED: decision-sheet.md, Unresolved].", "",
                "## The change", "", (item.get("guidance") or "No description is recorded for this change.").strip(), "",
                "## The approach on record", "",
                (f"The default approach is {res['name']}, but no instruction is written for it yet." if res
                 else "No approach is chosen for this change."), "",
                "## Places", ""] + rendering._place_lines(item["occurrences"], needs_decision_places(wi)) + [
                "", "## The open question", "",
                f"How should \"{item['name']}\" be changed at the places above, for the upgrade to {target}? Ask the "
                "developer for the approach, the files it changes and what stays unchanged, and record the answer, with "
                "their name, in the goal's Clarification Record."]
        done = ["- [ ] The developer's answer is recorded in the goal's Clarification Record",
                "- [ ] Every listed place is changed as the answer says, or recorded as left unchanged with a reason",
                f"- [ ] The solution builds, from a build actually run",
                "- [ ] Every test that passed before still passes; no test was edited, deleted or weakened"]
    out += _for_the_task(model, wi, by_name, done)
    return "\n".join(out) + "\n"


# ---------------------------------------------------------------- the overview, the plan and the goals

OVERRIDES = (
    ("Module", "the project names under the work item's \"Projects, bottom-up\""),
    ("Spring profiles", "omit the section (N/A: a .NET conversion)"),
    ("Database impact", "`none`, unless the work item says otherwise"),
    ("Technology requirements", "C#, `$target`, the `dotnet` SDK this repository builds with"),
    ("BigDecimal and java.time rules", "N/A: a .NET conversion"),
    ("Integration checklist: Gradle and Kafka items", "the .NET equivalents: the project in `$solution`, its project "
     "references and its configuration files; N/A, with the reason, otherwise"),
    ("The integration task's *Why*", "replace the template's service example (its pipeline map and message topics) with "
     "this conversion's: the project is in `$solution`, its project references and configuration files resolve, and the "
     "solution builds and its tests pass"),
    ("A coverage target", "none: keep every test that passed passing; add no threshold the repository does not have"),
    ("Behavioral test matrix", "keep it for a change to code; N/A rows, with the reason, for a task that changes only "
     "project files"),
)


def readme(model: dict, goals: list[dict], copilot_instructions: str) -> str:
    commands = rendering.commands(model)
    values = {"target": model["engagement"]["target_framework"], "solution": commands["solution"] or "the solution"}
    out = ["# This conversion, as requirements", "", rendering.generated_note(model), "",
           f"The upgrade of this repository to {values['target']}, as requirements for goals and tasks: this overview, one "
           f"file per work item under `{WORK_ITEMS_DIR}/`, `decision-sheet.md` and `assessment-addendum.md`. The goals to "
           f"create, in order, are in `{GOAL_PLAN}`, each with its create-goal text in `{GOAL_TEXTS_DIR}/`.", "",
           "## Work items, in order", "",
           "| Work item | Goal | Task | Status | Change |", "|---|---|---|---|---|"]
    for wi in work_items_of(goals):
        res = wi["item"]["resolution"]
        change = f"{res['name']} — {wi['item']['name']}" if wi["status"] == READY else wi["item"]["name"]
        out.append(f"| [`{wi['id']}`]({wi['file'][len(REQUIREMENTS_DIR) + 1:]}) | {wi['goal']} | {wi['task']} | "
                   f"{wi['status']} | {rendering._md(change)} |")
    if not goals:
        out.append("| (none) | | | | nothing in this repository needs a change |")
    out += ["", "## Binding for every task: the task template on this .NET conversion", "",
            "The task template's defaults are for another stack. For this conversion, in every goal and task:", "",
            "| The template's | For this conversion |", "|---|---|"]
    out += [f"| {what} | {string.Template(how).substitute(values)} |" for what, how in OVERRIDES]
    out += ["", f"Build with `{commands['build']}` and test with `{commands['test']}` after every task.", ""]
    rules = copilot_instructions.split("\n## ", 1)[1]
    out.append(to_goal("## " + rules).rstrip("\n"))
    return "\n".join(out) + "\n"


def goal_plan(model: dict, goals: list[dict]) -> str:
    out = ["# The goal plan", "", rendering.generated_note(model), "",
           "Create these goals in this order, each with the plugin's create-goal step and the full text of its file as "
           "the argument, unchanged. Each task is one work item (or one unit of them), in the order given.", ""]
    for goal in goals:
        out += [f"## Goal {goal['number']}: {goal['title']}", "", f"File: `{goal['file']}`", ""]
        for task in goal["tasks"]:
            names = " and ".join(f"{wi['id']} `{wi['name']}`" + (f" ({NEEDS_DECISION})" if wi["status"] != READY else "")
                                 for wi in task["work_items"])
            out.append(f"{task['number']}. {names}")
        out.append("")
    if not goals:
        out += ["There is no goal: nothing in this repository needs a change.", ""]
    return "\n".join(out)


def _record_rows(model: dict, goal: dict) -> list[str]:
    rows = []
    for wi in [wi for t in goal["tasks"] for wi in t["work_items"]]:
        item, res = wi["item"], wi["item"]["resolution"]
        n = len(rows) + 1
        if wi["status"] == READY:
            places = rendering.places_left(item) + len({rendering._site(o, ln) for o in rendering.plan_item(item)["apply"]
                                                        for ln in o["lines"] or [None]})
            how = ("decided for this repository" if item.get("decided") else "the default, unchanged")
            rows.append(f"| {n} | Approach for {rendering._md(item['name'])} ({wi['id']}) | decides what changes at "
                        f"{places} place(s) | {rendering._md(res['name']) if not item.get('decided') else 'see the decision sheet'} | "
                        f"{rendering._md(res['name'])} | auto-resolved: {how} [SOURCED: decision-sheet.md] |")
            if res.get("confirm_design"):
                # The design questions both engines ask before converting ("Design questions before converting" in the
                # README's rules): here, before the task is written, answered in this row.
                rows.append(f"| {len(rows) + 1} | {DESIGN_QUESTIONS} {rendering._md(item['name'])} ({wi['id']}) | this "
                            "change alters the design: how to implement it is the developer's choice | the default you "
                            f"name with each question | {UNRESOLVED} | unresolved: before writing {wi['id']}'s task, ask "
                            "the developer 3 to 5 questions on how to implement it, all in one message, each with the "
                            "default you would use; write each question and its answer here, with their name. The task "
                            f"records them in `{paths.DESIGN_DECISIONS}` under `## {wi['name']}` and commits it with "
                            "its work item [SOURCED: README, Design questions before converting] |")
        else:
            rows.append(f"| {n} | Approach for {rendering._md(item['name'])} ({wi['id']}) | no instruction is written for "
                        f"this change yet | {rendering._md(res['name']) if res else 'none'} | {UNRESOLVED} | unresolved: "
                        f"ask the developer before writing {wi['id']}'s task, and write the answer here, with their name |")
    return rows


def create_goal_text(model: dict, goal: dict, commands: dict) -> str:
    """One goal's create-goal argument, passed as written: its title first (it names the goal), its work items in
    order, what binds every task, and the Clarification Record from the decision sheet. From the template
    `create-goal.md` (texts.py), which an installation may override."""
    scope = model.get("scope") or {}
    kept = [p["path"] for p in model.get("projects") or []]
    # A path in both lists (a file that is not a project, left out too) is named once, in its first place.
    left = list(dict.fromkeys([p["path"] for p in scope.get("excluded") or []]
                              + [p["path"] for p in scope.get("notConverted") or []]))
    work_items = []
    for task in goal["tasks"]:
        work_items.append(f"  {task['number']}. " + " and ".join(f"`{wi['file']}`" for wi in task["work_items"])
                          + (" (one task and one commit)" if len(task["work_items"]) > 1 else "")
                          + "".join(f" ({NEEDS_DECISION})" for wi in task["work_items"] if wi["status"] != READY))
    rows = _record_rows(model, goal)
    return texts.fill(
        texts.CREATE_GOAL, title=goal["title"], phase=str(goal["phase"]),
        target_framework=model["engagement"]["target_framework"], phase_name=rendering.PHASES[goal["phase"]].lower(),
        task_count=str(len(goal["tasks"])), readme=README, work_items="\n".join(work_items),
        build=commands["build"], test=commands["test"], goal_plan=GOAL_PLAN,
        decision_sheet=f"{REQUIREMENTS_DIR}/decision-sheet.md", commit=(model["repository"]["commit"] or "unknown")[:12],
        record_rows="".join(row + "\n" for row in rows),
        in_scope=", ".join(f"`{p}`" for p in kept) or "every project",
        not_converted=", ".join(f"`{p}`" for p in left) or "none")


def config(model: dict, commands: dict) -> str:
    """The plugin's config file, from the template `goal-workflow-config.md` (texts.py)."""
    return texts.fill(texts.CONFIG, note=rendering.generated_note(model), build=commands["build"], test=commands["test"])


def _taken(model: dict) -> list[str]:
    existing = {f.lower() for f in model.get("files") or []}
    return sorted(p for p in (CONFIG, README, GOAL_PLAN) if p.lower() in existing) + sorted(
        f for f in model.get("files") or [] if f.lower().startswith((REQUIREMENTS_DIR + "/").lower())
        or f.lower().startswith((GOALS_DIR + "/").lower()))


def render(model: dict, copilot_files: dict[str, str], items: list[dict]) -> dict[str, str]:
    """{path: text} of the set, from GitHub Copilot's rendering of the same model and its plan (render.work_items)."""
    if model.get("techStack"):
        raise NotPrepared("the goal workflow's inputs are for a .NET conversion only")
    taken = _taken(model)
    if taken:
        raise NotPrepared(f"the repository already has {', '.join(taken[:5])}: the goal workflow's inputs never replace a "
                          "file the repository has. Rename it in the repository, then prepare again")
    goals = plan(model, items)
    wis = work_items_of(goals)
    by_name = {wi["name"]: wi for wi in wis if wi["status"] == READY}
    commands = rendering.commands(model)
    files: dict[str, str] = {}
    for wi in wis:
        copilot_text = copilot_files.get(f"{paths.UPGRADE_SKILLS_DIR}/{wi['name']}.md") if wi["status"] == READY else None
        files[wi["file"]] = work_item_file(model, wi, copilot_text, by_name)
    files[README] = readme(model, goals, copilot_files[paths.COPILOT_INSTRUCTIONS])
    for name in ("decision-sheet.md", "assessment-addendum.md"):
        files[f"{REQUIREMENTS_DIR}/{name}"] = to_goal(copilot_files[f"{paths.PLATFORM_INPUTS_DIR}/{name}"])
    for path, text in copilot_files.items():
        if path.startswith(f"{paths.PLATFORM_INPUTS_DIR}/places/"):      # a work item's full places lists
            files[to_goal(path)] = to_goal(text)
    for wi in wis:
        if wi["status"] != READY:                                        # a needs-decision item's, its own
            every = rendering.places_file(model, f"{wi['item']['name']} — {NEEDS_DECISION}", wi["id"],
                                          [("## Places", rendering._place_lines(wi["item"]["occurrences"], full=True))])
            if every:
                files[needs_decision_places(wi)] = every
    files[GOAL_PLAN] = goal_plan(model, goals)
    for goal in goals:
        files[goal["file"]] = create_goal_text(model, goal, commands)
    files[CONFIG] = config(model, commands)
    return {k: v.replace("\r\n", "\n") for k, v in sorted(files.items())}


def _sections(text: str) -> dict[str, str]:
    """{"## title": body} of a Markdown file, up to the attribution at its end."""
    out, title = {}, None
    for line in text.split("\n"):
        if line.startswith("## "):
            title = line
            out[title] = []
        elif title is not None:
            if line.startswith("---") or line.startswith("Adapted from"):
                title = None
                continue
            out[title].append(line)
    return {k: "\n".join(v).strip() for k, v in out.items()}


def parity(copilot_files: dict[str, str], files: dict[str, str]) -> list[str]:
    """Every difference between this set and GitHub Copilot's rendering of the same model, once MECHANICS is undone."""
    from app.engine import paths

    out = []
    for path, text in sorted(files.items()):
        if not path.startswith(WORK_ITEMS_DIR + "/") or BEGIN not in text:
            continue
        name = path.rsplit("/", 1)[1][:-3].split("-", 2)[2]
        copilot = copilot_files.get(f"{paths.UPGRADE_SKILLS_DIR}/{name}.md")
        if copilot is None:
            out.append(f"{path}: GitHub Copilot has no work item `{name}`")
        elif neutral(instruction_of(text)) != claude._strip_frontmatter(copilot).rstrip("\n"):
            out.append(f"{path}: its instruction differs from GitHub Copilot's `{name}`")
    ready = {p.rsplit("/", 1)[1][:-3].split("-", 2)[2] for p, t in files.items()
             if p.startswith(WORK_ITEMS_DIR + "/") and BEGIN in t}
    for path in copilot_files:
        if path.startswith(paths.UPGRADE_SKILLS_DIR + "/") and path.rsplit("/", 1)[1][:-3] not in ready:
            out.append(f"GitHub Copilot's {path} has no work item file here")
    names = ["decision-sheet.md", "assessment-addendum.md"]
    names += [p[len(paths.PLATFORM_INPUTS_DIR) + 1:] for p in sorted(copilot_files)
              if p.startswith(f"{paths.PLATFORM_INPUTS_DIR}/places/")]          # every work item's full places lists
    for name in names:
        mine = files.get(f"{REQUIREMENTS_DIR}/{name}")
        theirs = copilot_files.get(f"{paths.PLATFORM_INPUTS_DIR}/{name}")
        if theirs is not None and (mine is None or neutral(mine) != theirs):
            out.append(f"{REQUIREMENTS_DIR}/{name} differs from GitHub Copilot's")
    rules = {k: neutral(v) for k, v in _sections(files.get(README, "")).items()}
    for title, body in _sections(copilot_files.get(paths.COPILOT_INSTRUCTIONS, "")).items():
        if rules.get(title) != body:
            out.append(f"{README}: the rules' section {title!r} differs from GitHub Copilot's")
    return out

