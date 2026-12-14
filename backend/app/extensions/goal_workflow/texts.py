"""The goal workflow's text templates, and an installation's overrides of them.

Each text the goal workflow writes or shows comes from a template here, `templates/<name>`, filled in with
`string.Template` (`$name` placeholders; `$$` for a literal dollar sign):

| Template | What it is |
|---|---|
| `goal-workflow-config.md` | the plugin's config file, `.goal-workflow.md`, in the input set |
| `create-goal.md` | each goal's create-goal text, `.conversion-goals/goals/goal-<nn>.md`, in the input set |
| `create-goals-message.md` | the message the runbook says to send to create the goals |
| `runbook.md` | its section of the conversion runbook |

GOAL_WORKFLOW_TEMPLATES_DIR names a folder outside every repository (an installation's own): a file there with one of
these names is used instead of the built-in one. Each override passes the same secret and self-containedness checks as
the inputs, before anything is rendered from it; one that fails, or that uses a placeholder its template does not have,
stops the goal workflow's preparation and runbook section, saying which file and why. Without the setting, every text is
the built-in one, as before.
"""
import string
from pathlib import Path

from app.extensions.goal_workflow import settings as goal_settings

BUILT_IN = Path(__file__).resolve().parent / "templates"
CONFIG = "goal-workflow-config.md"
CREATE_GOAL = "create-goal.md"
CREATE_GOALS_MESSAGE = "create-goals-message.md"
RUNBOOK = "runbook.md"
NAMES = (CONFIG, CREATE_GOAL, CREATE_GOALS_MESSAGE, RUNBOOK)


class TemplateRefused(Exception):
    """An override cannot be used: the message names the file and why."""


def folder() -> Path | None:
    """The overrides folder, or None when GOAL_WORKFLOW_TEMPLATES_DIR is not set."""
    value = goal_settings.current().templates_dir.strip()
    return Path(value).expanduser() if value else None


def in_a_repository(path: Path) -> Path | None:
    """The repository holding `path` (the nearest folder at or above it with a `.git`), or None."""
    for p in (path.resolve(), *path.resolve().parents):
        if (p / ".git").exists():
            return p
    return None


def problems() -> list[str]:
    """Why the overrides folder cannot be used; [] when it can, or when none is set."""
    at = folder()
    if at is None:
        return []
    if not at.is_dir():
        return [f"GOAL_WORKFLOW_TEMPLATES_DIR is {at}, which is not a folder"]
    repository = in_a_repository(at)
    if repository is not None:
        return [f"GOAL_WORKFLOW_TEMPLATES_DIR is {at}, inside the repository {repository}: keep the overrides in a folder "
                "outside every repository"]
    return []


def overridden() -> list[str]:
    """The names of the templates the overrides folder replaces, in NAMES order."""
    at = folder()
    if at is None or problems():
        return []
    return [n for n in NAMES if (at / n).is_file()]


def text(name: str) -> str:
    """A template's text: the override when there is one, else the built-in one."""
    if name in overridden():
        return (folder() / name).read_text(encoding="utf-8-sig").replace("\r\n", "\n")
    return (BUILT_IN / name).read_text(encoding="utf-8")


def check_overrides(vocabulary: dict | None = None) -> None:
    """Raises TemplateRefused when the folder cannot be used, or an override names a secret or something only the
    platform has (the same checks as the inputs, on the override as written)."""
    from app.engine.inputs import secrets, selfcontained

    found = problems()
    if found:
        raise TemplateRefused("; ".join(found))
    for name in overridden():
        at = folder() / name
        written = {str(at): text(name)}
        leaks = secrets.check(written, None, set())
        if leaks:
            raise TemplateRefused(f"the template override {at} names a secret ("
                                  + ", ".join(f"{f['check']}, {f['detail']}" for f in leaks) + ")")
        loose = selfcontained.check(written, vocabulary)
        if loose:
            raise TemplateRefused(f"the template override {at} is not self-contained ("
                                  + ", ".join(f"line {f['line']}: {f['check']} {f['match']!r}" for f in loose) + ")")


def fill(template: str, /, **values: str) -> str:
    """The template, filled in. An override's placeholder that the template does not have raises TemplateRefused."""
    try:
        return string.Template(text(template)).substitute(**values)
    except (KeyError, ValueError) as error:
        if template not in overridden():
            raise
        raise TemplateRefused(f"the template override {folder() / template} has a placeholder {template} does not offer "
                              f"({error}); it offers: " + ", ".join(f"${v}" for v in sorted(values))) from None
