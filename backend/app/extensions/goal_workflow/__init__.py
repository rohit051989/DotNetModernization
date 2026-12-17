"""The goal workflow: an installation-specific extension (app.extensions) that prepares every conversion a third time,
as requirements a goal-based workflow plugin's create-goal step turns into goals and tasks itself, from our discovery.

Off unless GOAL_WORKFLOW_ENABLED (settings.py). When on: preparation writes its input set (render.py) beside both
engines', checked and committed with them; the runbook has its section straight after preparation, with no review stage
before it; the Conversion tab shows it and its post-check (check.py), with the answers given for the work items that
need a design decision; and Verify offers it as the assistant that did the conversion.

    python -m app.extensions.goal_workflow check --engagement <id> --repository <slug> [--conversion <n>]
"""
from pathlib import Path

from app.extensions.goal_workflow import render as goal_render
from app.extensions.goal_workflow import settings as goal_settings
from app.extensions.goal_workflow import texts

ID = "goal-workflow"
ASSISTANT = ID


class _Hooks:
    id = ID

    def label(self) -> str:
        return goal_settings.current().name.strip() or "Goal workflow"

    def problems(self) -> list[str]:
        """Why it cannot be used as configured; [] when it can."""
        from app.config import settings

        s = goal_settings.current()
        if not s.enabled:
            return []
        out = []
        if settings.external_preparation_enabled:
            out.append("GOAL_WORKFLOW_ENABLED and EXTERNAL_PREPARATION_ENABLED are both true: they are two ways of "
                       "preparing the same conversion, so enable only one")
        if not s.name.strip():
            out.append("GOAL_WORKFLOW_NAME is not set: give it a display name")
        if not s.command.strip():
            out.append("GOAL_WORKFLOW_COMMAND is not set: how the coding assistant invokes the plugin's create-goal step")
        return out + texts.problems()

    def enabled(self) -> bool:
        return goal_settings.current().enabled

    def manifest_path(self) -> str:
        return goal_render.MANIFEST

    def input_set(self, model: dict, repository_root, copilot_files: dict[str, str], items: list[dict]) -> dict[str, str]:
        from app.extensions import NotPrepared

        problems = self.problems()
        if problems:
            raise NotPrepared("not available as configured: " + "; ".join(problems))
        try:
            texts.check_overrides(model.get("vocabulary"))
            return goal_render.render(model, copilot_files, items)
        except texts.TemplateRefused as refused:
            raise NotPrepared(str(refused)) from None

    def record_entry(self, files: dict[str, str]) -> dict:
        """What the conversion's record keeps of the set: the work items that need a design decision."""
        marker = f"> Status: {goal_render.NEEDS_DECISION}."
        return {"needsDecision": sorted(Path(p).stem for p, t in files.items()
                                        if p.startswith(goal_render.WORK_ITEMS_DIR + "/") and marker in t)}

    def assistant(self) -> str:
        return ASSISTANT

    def runs_in(self) -> str:
        """The goal-based workflow plugin runs in Claude Code, which also reads the repository's own CLAUDE.md."""
        from app.engine import engines

        return engines.CLAUDE

    def work_items(self, files: dict[str, str]) -> dict[str, str]:
        """{applying-x: its instruction as GitHub Copilot's rendering has it} from the requirement files a branch holds:
        each one's instruction between its markers, with this set's mechanics undone (render.neutral)."""
        out = {}
        for path, text in files.items():
            if path.startswith(goal_render.WORK_ITEMS_DIR + "/") and goal_render.BEGIN in text:
                name = path.rsplit("/", 1)[1][:-3].split("-", 2)[2]
                out[name] = goal_render.neutral(goal_render.instruction_of(text.replace("\r\n", "\n")))
        return out

    def parity(self, copilot_files: dict[str, str], files: dict[str, str]) -> list[str]:
        """Where this set says something GitHub Copilot's rendering of the same model does not (CLAUDE.md rule 20): each
        work item's instruction, the decision sheet, the addendum and every section of the rules, through MECHANICS.
        [] when in parity."""
        return goal_render.parity(copilot_files, files)

    def runbook_section(self, record: dict) -> str | None:
        return runbook_section(record)

    def check(self, db, repository, record: dict) -> dict:
        return check_conversion(db, repository, record)

    def check_label(self) -> str:
        return "Check the goals"

    def started(self, record: dict) -> str | None:
        """When the runbook's first step wrote its start marker in the worktree, or None."""
        import datetime

        from app.extensions.goal_workflow import check

        marker = Path(record.get("worktree") or "") / check.MARKER
        if not record.get("worktree") or not marker.is_file():
            return None
        return datetime.datetime.fromtimestamp(marker.stat().st_mtime, datetime.timezone.utc).isoformat(timespec="seconds")


EXTENSION = _Hooks()


# ---------------------------------------------------------------- the runbook section

def create_goals_message() -> str:
    """The message that creates the goals, from the template `create-goals-message.md` (texts.py)."""
    return texts.fill(texts.CREATE_GOALS_MESSAGE, goal_texts_dir=goal_render.GOAL_TEXTS_DIR,
                      command=goal_settings.current().command.strip(),
                      goals_dir=goal_settings.current().goals_dir.strip("/"), created=_created()).rstrip("\n")


def conversion_message(record: dict) -> str:
    goals_dir = goal_settings.current().goals_dir.strip("/")
    commands = (record.get("solution") or "in-scope.sln")
    return "\n".join([
        f"Work the goals in `{goals_dir}/`, in the order of `{goal_render.GOAL_PLAN}`, one task at a time, as each task "
        "says. Each task's work item file is binding: apply it at its places, and only there.",
        f"After each task, build with `dotnet build {commands}` and test with `dotnet test {commands}`: both must "
        "succeed, and every test that passed before must still pass.",
        f"Commit each task on its own, on the current branch, with a message that starts with its work item's id. Never "
        f"commit `{goals_dir}/` or `.goal-workflow.md`. Never push, rebase or reset.",
        "Skip a task whose work item needs a design decision and has no answer in its goal's Clarification Record, and "
        "tell me which.",
    ])


def _created() -> str:
    from app.extensions.goal_workflow import check

    return check.CREATED


def check_command(record: dict) -> str:
    return (f"python -m app.extensions.goal_workflow check --engagement {record['engagement']} --repository "
            f"{record['repository']} --conversion {record['number']}")


def runbook_section(record: dict) -> str | None:
    """Its section of the conversion runbook, or None when the conversion was not prepared for it. An override of its
    template that cannot be used (texts.py) gives a section saying so instead."""
    from app.extensions.goal_workflow import check

    state = ((record.get("extensions") or {}).get(ID)) or {}
    name = EXTENSION.label()
    if record.get("techStack"):
        return None
    if not state.get("prepared"):
        return (f"## C. {name}\n\nNot prepared for {name}: "
                f"{state.get('notPrepared') or 'the conversion was prepared before it was enabled; prepare it again'}.\n")
    sep = "\\" if "\\" in record["worktree"] else "/"
    target = record["worktree"] + sep + check.MARKER.replace("/", sep)
    decisions = state.get("needsDecision") or []
    try:
        texts.check_overrides()
        return _runbook(record, name, target, decisions)
    except texts.TemplateRefused as refused:
        return f"## C. {name}\n\nNot available: {refused}.\n"


def _runbook(record: dict, name: str, target: str, decisions: list[str]) -> str:
    from app.engine import convert

    return texts.fill(
        texts.RUNBOOK, name=name, worktree=record["worktree"], branch=record["branch"], assistant=ASSISTANT,
        marker=f"New-Item -ItemType File -Force -Path '{target}' | Out-Null",
        create_goals=create_goals_message(), conversion=conversion_message(record),
        decisions=", ".join(f"`{d}`" for d in decisions) or "none in this conversion",
        check_command=check_command(record), verify_command=convert.verify_command(record))


# ---------------------------------------------------------------- the post-check, on the repository's machine

def check_conversion(db, repository, record: dict) -> dict:
    """Runs the post-check in the conversion's worktree and records its result in the conversion's record."""
    import datetime

    from app.engine import convert, stages
    from app.engine.inputs import selfcontained
    from app.extensions.goal_workflow import check

    worktree = Path(record["worktree"])
    if not worktree.exists():
        raise LookupError(f"the worktree {worktree} is not on this machine")
    result = check.check(worktree, stages._changed_outside(record), goal_settings.current().goals_dir,
                         Path(repository.local_path) if repository.local_path else None, selfcontained.vocabulary(db))
    result["at"] = datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")
    extensions = dict(record.get("extensions") or {})
    extensions[ID] = {**(extensions.get(ID) or {}), "check": result}
    convert._write_record({**record, "extensions": extensions})
    return result


def main(argv: list[str] | None = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(prog="python -m app.extensions.goal_workflow")
    parser.add_argument("command", choices=["check"])
    parser.add_argument("--engagement", required=True)
    parser.add_argument("--repository", required=True)
    parser.add_argument("--conversion", type=int)
    args = parser.parse_args(argv)
    from app import models
    from app.db import SessionLocal
    from app.engine import convert

    db = SessionLocal()
    try:
        repository = (db.query(models.Repository).filter_by(engagement_id=args.engagement, slug=args.repository)
                      .filter(models.Repository.deleted_at.is_(None)).one())
        known = convert.records(args.engagement, args.repository)
        record = (convert.record(args.engagement, args.repository, args.conversion) if args.conversion
                  else (known[-1] if known else None))
        if record is None:
            print("no such conversion")
            return 1
        result = check_conversion(db, repository, record)
    finally:
        db.close()
    for goal in result["goals"]:
        print(f"  goal {goal['file']} -> {goal['directory']}: {goal['tasks']} task(s)")
    for answer in result["answers"]:
        print(f"  answer for {answer['workItem']} ({answer['change']}): {answer['answer']}")
    for problem in result["problems"]:
        print(f"  PROBLEM  {problem}")
    print("passed" if result["passed"] else f"{len(result['problems'])} problem(s)")
    return 0 if result["passed"] else 1
