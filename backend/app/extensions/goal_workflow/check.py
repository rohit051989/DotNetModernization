"""The post-check of the goals the plugin created from this conversion's inputs: it reports, and never fixes.

It reads `.conversion-stages/goal-workflow/created.json` (which goal file became which goal folder), the goal folders,
and this conversion's own inputs in the worktree (each goal's create-goal text and each work item's file), and checks:

1. every goal file was created once, in order, into a folder holding its goal;
2. every planned work item leads exactly one task, in its planned goal, and the tasks keep the plan's order;
3. each task's Key files hold its work item's rows unchanged (path and status), every file to modify or read exists,
   and every new production `.cs` file has a test row;
4. no default of another stack is left unmarked (a line naming one must say N/A);
5. each goal's Clarification Record keeps every generated decision unchanged; a row the platform left unresolved holds
   the developer's answer, which is read back and shown;
6. the verification flags are still false, code fences are balanced, and nothing changed outside the goals' folder;
   the files pass the secret and self-containedness checks.
"""
import json
import re
from pathlib import Path

from app.extensions.goal_workflow import render as goal_render

STAGE_DIR = ".conversion-stages/goal-workflow"
CREATED = f"{STAGE_DIR}/created.json"
MARKER = f"{STAGE_DIR}/STARTED"

WI = re.compile(r"\bWI-\d{2}\b")
FENCE = re.compile(r"^\s*(```|~~~)")
ROW = re.compile(r"^\|\s*`?([^|`]+?)`?\s*\|\s*(.*?)\s*\|\s*(modify|create|reference)\s*\|\s*$", re.IGNORECASE)
OTHER_STACK = (re.compile(r"\bSpring profiles?\b", re.I), re.compile(r"\bGradle\b", re.I), re.compile(r"\bJava 21\b", re.I),
               re.compile(r"\bBigDecimal\b"), re.compile(r"\bjava\.time\b"), re.compile(r"\bKafka\b", re.I),
               re.compile(r"\b90\s?%"))
# What marks another stack's default as not applying: "N/A" or "not applicable", and the platform's own phrases for it
# and their paraphrases ("do not apply", "omit the section", "no Spring profiles section"). A real leftover (the
# template's service example, "undocumented Kafka topics") has none of them, and is still reported.
NOT_APPLICABLE = re.compile(
    r"\bN/?A\b|not applicable|\bdo(?:es)?\s+not\s+apply\b|\b(?:don|doesn)['’]?t\s+apply\b"
    r"|\bomit(?:s|ted|ting)?\b(?:\s+[\w.-]+){0,4}?\s+sections?\b|\bno\s+(?:[\w.-]+\s+){0,4}sections?\b"
    r"|\bsections?\b[^.]{0,30}\bomitted\b", re.I)
FLAG = re.compile(r"^\s*[-*]?\s*`?(integration_verified|test_matrix_verified)`?\s*:\s*`?(\w+)`?", re.I | re.M)


def _squash(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def _cells(row: str) -> list[str]:
    return [c.strip() for c in row.strip().strip("|").split("|")]


def planned(worktree: Path) -> list[dict]:
    """The goals as this conversion's inputs plan them: [{file, tasks: [[work item file, ...]], rows: [record row]}], in
    order, from each goal's create-goal text in the worktree."""
    out = []
    for path in sorted((worktree / goal_render.GOAL_TEXTS_DIR).glob("*.create-goal.md")):
        text = path.read_text(encoding="utf-8").replace("\r\n", "\n")
        context = text.partition("## Context")[2].partition("\n## ")[0]
        tasks = [re.findall(r"`([^`]+\.md)`", line) for line in context.split("\n") if re.match(r"^\s+\d+\. ", line)]
        record = text.partition("### Questions and Resolutions")[2].partition("\n### ")[0]
        rows = [line for line in record.split("\n") if re.match(r"^\| \d+ \|", line)]
        out.append({"file": path.relative_to(worktree).as_posix(), "tasks": tasks, "rows": rows})
    return out


def _work_item_rows(worktree: Path, file: str) -> list[tuple[str, str]]:
    path = worktree / file
    if not path.is_file():
        return []
    text = path.read_text(encoding="utf-8").replace("\r\n", "\n")
    table = text.partition(goal_render.KEY_FILES_HEADING)[2].partition("\n### ")[0]
    return [(m.group(1).strip(), m.group(3).lower()) for m in map(ROW.match, table.split("\n")) if m]


def _task_files(folder: Path) -> list[Path]:
    def number(p: Path) -> int:
        m = re.search(r"(\d+)", p.stem)
        return int(m.group(1)) if m else 0
    return sorted((p for p in folder.glob("task*.md") if p.is_file()), key=number)


def _title(text: str) -> str:
    return next((line for line in text.split("\n") if line.startswith("# ")), "")


def _key_rows(text: str) -> list[tuple[str, str]]:
    section = re.split(r"(?im)^#+\s*Key files\s*$", text, maxsplit=1)
    if len(section) < 2:
        return []
    table = re.split(r"(?m)^#+\s", section[1], maxsplit=1)[0]
    return [(m.group(1).strip(), m.group(3).lower()) for m in map(ROW.match, table.split("\n")) if m]


def check(worktree: Path, changed_outside: list[str], goals_dir: str, repository_root: Path | None = None,
          vocabulary: dict | None = None) -> dict:
    """{goals: [{file, directory, tasks, checked}], problems: [...], answers: [{workItem, change, answer, how}], passed}."""
    from app.engine.inputs import secrets, selfcontained

    problems: list[str] = []
    answers: list[dict] = []
    goals_out: list[dict] = []
    plan = planned(worktree)
    created_path = worktree / CREATED
    if not plan:
        problems.append(f"this conversion has no goal to check: `{goal_render.GOAL_TEXTS_DIR}/` holds no create-goal text")
    if not created_path.is_file():
        problems.append(f"`{CREATED}` is not there: the goals have not been created yet, or their folders were not "
                        "recorded")
        return {"goals": [], "problems": problems, "answers": [], "passed": False}
    try:
        created = json.loads(created_path.read_text(encoding="utf-8-sig"))
        entries = created["goals"] if isinstance(created, dict) else created
        entries = [{"goalFile": str(e["goalFile"]).replace("\\", "/"), "directory": str(e["directory"]).replace("\\", "/")}
                   for e in entries]
    except (ValueError, KeyError, TypeError) as error:
        problems.append(f"`{CREATED}` is not a list of {{goalFile, directory}}: {error}")
        return {"goals": [], "problems": problems, "answers": [], "passed": False}

    by_goal = {}
    for e in entries:
        key = e["goalFile"].split("/")[-1]
        if key in by_goal:
            problems.append(f"goal file `{key}` was created more than once")
        by_goal[key] = e
    listed = [e["goalFile"].split("/")[-1] for e in entries]
    expected = [g["file"].split("/")[-1] for g in plan]
    if [x for x in listed if x in expected] != [x for x in expected if x in listed]:
        problems.append("the goals were not created in the plan's order: " + ", ".join(listed))
    created_texts: dict[str, str] = {}
    lead_at: dict[str, list[tuple[int, int]]] = {}         # work item id -> [(goal number, task number)]
    order_in_goal: dict[int, list[str]] = {}
    for g_number, goal in enumerate(plan, 1):
        name = goal["file"].split("/")[-1]
        entry = by_goal.get(name)
        if entry is None:
            problems.append(f"goal {g_number} (`{name}`) was not created")
            continue
        folder = worktree / entry["directory"]
        if not (folder / "goal.md").is_file():
            problems.append(f"goal {g_number}: `{entry['directory']}` holds no goal.md")
            goals_out.append({"file": goal["file"], "directory": entry["directory"], "tasks": 0, "checked": False})
            continue
        goal_text = (folder / "goal.md").read_text(encoding="utf-8").replace("\r\n", "\n")
        created_texts[f"{entry['directory']}/goal.md"] = goal_text
        tasks = _task_files(folder)
        goals_out.append({"file": goal["file"], "directory": entry["directory"], "tasks": len(tasks), "checked": True})
        order_in_goal[g_number] = []
        task_rows: dict[str, list[tuple[str, str]]] = {}
        for t_number, task in enumerate(tasks, 1):
            text = task.read_text(encoding="utf-8").replace("\r\n", "\n")
            created_texts[f"{entry['directory']}/{task.name}"] = text
            lead = WI.search(_title(text))
            if lead:
                lead_at.setdefault(lead.group(0), []).append((g_number, t_number))
                order_in_goal[g_number].append(lead.group(0))
                task_rows[lead.group(0)] = _key_rows(text)
        # The tasks' Key files against their work items'.
        for files in goal["tasks"]:
            ids = [WI.search(Path(f).name).group(0) for f in files if WI.search(Path(f).name)]
            if not ids or ids[0] not in task_rows:
                continue
            mine = dict(task_rows[ids[0]])
            for f, wi_id in zip(files, ids):
                for path, status in _work_item_rows(worktree, f):
                    if path not in mine:
                        problems.append(f"goal {g_number}, {ids[0]}: Key files lacks `{path}` ({status}), which its work "
                                        "item lists")
                    elif mine[path] != status:
                        problems.append(f"goal {g_number}, {ids[0]}: Key files row changed: `{path}` is {mine[path]}, "
                                        f"its work item says {status}")
            for path, status in task_rows[ids[0]]:
                if status in ("modify", "reference") and "*" not in path and not (worktree / path).is_file():
                    problems.append(f"goal {g_number}, {ids[0]}: `{path}` ({status}) does not exist")
                if status == "create" and path.lower().endswith(".cs") and "test" not in path.lower():
                    stem = Path(path).name.rsplit(".", 1)[0].replace("*", "")
                    if not any(s == "create" and "test" in p.lower() and stem.lower() in p.lower()
                               for p, s in task_rows[ids[0]]):
                        problems.append(f"goal {g_number}, {ids[0]}: the new production file `{path}` has no test row")
        # The Clarification Record: every generated row unchanged, but for the answers to unresolved ones.
        if "## Clarification Record" not in goal_text:
            problems.append(f"goal {g_number}: goal.md has no Clarification Record")
        else:
            record = goal_text.partition("## Clarification Record")[2]
            theirs = [line for line in record.split("\n") if line.startswith("|")]
            for row in goal["rows"]:
                cells = _cells(row)
                if goal_render.UNRESOLVED not in row:
                    if _squash(row) not in {_squash(t) for t in theirs}:
                        problems.append(f"goal {g_number}: the Clarification Record's row {cells[0]} ({cells[1]}) was "
                                        "changed or removed")
                    continue
                match = next((t for t in theirs if _cells(t)[:2] == cells[:2]), None)
                wi_id = (WI.search(cells[1]) or WI.search(row)).group(0)
                if match is None:
                    problems.append(f"goal {g_number}: the Clarification Record lacks the unresolved row for {wi_id}")
                    continue
                answer = _cells(match)[4] if len(_cells(match)) > 4 else ""
                design = cells[1].startswith(goal_render.DESIGN_QUESTIONS)
                if not answer or goal_render.UNRESOLVED in match or answer.upper().startswith("UNRESOLVED"):
                    problems.append(f"goal {g_number}, {wi_id}: " + (
                        "its design questions are not asked and answered yet" if design
                        else "needs a design decision, and no answer is recorded yet"))
                else:
                    change = re.sub(rf"^(?:Approach for|{goal_render.DESIGN_QUESTIONS}) |\s*\(WI-\d{{2}}\)$", "", cells[1])
                    answers.append({"workItem": wi_id, "change": f"design questions: {change}" if design else change,
                                    "answer": answer, "how": _cells(match)[5] if len(_cells(match)) > 5 else ""})
    # Every planned work item leads exactly one task, in its goal and in order.
    for g_number, goal in enumerate(plan, 1):
        if goal["file"].split("/")[-1] not in by_goal:
            continue
        leads = [WI.search(Path(files[0]).name).group(0) for files in goal["tasks"] if files and WI.search(Path(files[0]).name)]
        for wi_id in leads:
            where = lead_at.get(wi_id, [])
            if not where:
                problems.append(f"{wi_id} is in no task: goal {g_number} is missing its task")
            elif len(where) > 1:
                problems.append(f"{wi_id} leads {len(where)} tasks; it must lead exactly one")
            elif where[0][0] != g_number:
                problems.append(f"{wi_id} is in goal {where[0][0]}, planned for goal {g_number}")
        seen = [w for w in order_in_goal.get(g_number, []) if w in leads]
        if seen != [w for w in leads if w in seen]:
            problems.append(f"goal {g_number}: the tasks are not in the plan's order ({', '.join(seen)})")
    # What every created file must be.
    for path, text in sorted(created_texts.items()):
        lines = text.split("\n")
        for number, line in enumerate(lines, 1):
            # A heading's mark is in the first line of its section ("## Spring profiles", then "N/A: ...").
            marked = line + (" " + next((x for x in lines[number:] if x.strip()), "") if line.lstrip().startswith("#") else "")
            for pattern in OTHER_STACK:
                m = pattern.search(line)
                if m and not NOT_APPLICABLE.search(marked):
                    problems.append(f"{path}:{number}: another stack's default left unmarked (`{m.group(0)}`): mark it "
                                    "N/A, with the reason, or replace it")
        for flag, value in FLAG.findall(text):
            if value.lower() != "false":
                problems.append(f"{path}: `{flag}` is {value}; it must stay false until it is verified")
        if sum(1 for line in text.split("\n") if FENCE.match(line)) % 2:
            problems.append(f"{path}: a code fence is not closed")
    prefix = goals_dir.strip("/") + "/"
    outside = [p for p in changed_outside if not p.replace("\\", "/").startswith(prefix)]
    if outside:
        problems.append(f"{len(outside)} thing(s) changed outside `{prefix}`: " + ", ".join(outside[:10]))
    for f in secrets.check(created_texts, repository_root):
        problems.append(f"secret check: {f['file']}: {f['check']} ({f['detail']})")
    for f in selfcontained.check(created_texts, vocabulary, repository_root,
                                 allowed=(goal_render.REQUIREMENTS_DIR + "/", goal_render.GOALS_DIR + "/", prefix)):
        problems.append(f"self-containedness check: {f['file']}:{f['line']}: {f['check']} ({f['match']})")
    return {"goals": goals_out, "problems": problems, "answers": answers, "passed": not problems}
