"""Preflight's check of the goal workflow's settings (scripts/preflight.py loads this file by path, with no import of the
platform, so it runs before bootstrap installs the backend's environment). `cfg`: backend/.env, the environment over it,
keys upper-case. Returns [(level, what, detail)], level FAIL, WARNING or NOTE.
"""
from pathlib import Path

# texts.NAMES, repeated here because this file imports nothing of the platform (a test keeps the two equal).
TEMPLATE_NAMES = ("goal-workflow-config.md", "create-goal.md", "create-goals-message.md", "runbook.md")


def _true(value) -> bool:
    return str(value or "").strip().lower() in ("1", "true", "yes", "on")


def enabled(cfg: dict) -> bool:
    """Whether it is switched on: preflight's check of CONVERSION_MODES asks every extension a mode names."""
    return _true(cfg.get("GOAL_WORKFLOW_ENABLED"))


def templates(cfg: dict) -> list[tuple[str, str, str]]:
    """Which of its templates GOAL_WORKFLOW_TEMPLATES_DIR overrides, or why that folder cannot be used; nothing when it
    is not set (every template is the built-in one)."""
    what = "goal workflow templates"
    value = str(cfg.get("GOAL_WORKFLOW_TEMPLATES_DIR") or "").strip()
    if not value:
        return []
    folder = Path(value).expanduser()
    if not folder.is_dir():
        return [("FAIL", what, f"GOAL_WORKFLOW_TEMPLATES_DIR is {folder}, which is not a folder")]
    for p in (folder.resolve(), *folder.resolve().parents):
        if (p / ".git").exists():
            return [("FAIL", what, f"GOAL_WORKFLOW_TEMPLATES_DIR is {folder}, inside the repository {p}: keep the "
                                   "overrides in a folder outside every repository")]
    names = [n for n in TEMPLATE_NAMES if (folder / n).is_file()]
    return [("NOTE", what, f"overridden from {folder}: {', '.join(names)}" if names
             else f"none overridden: {folder} has none of {', '.join(TEMPLATE_NAMES)}")]


def check(cfg: dict) -> list[tuple[str, str, str]]:
    what = "goal workflow"
    if not _true(cfg.get("GOAL_WORKFLOW_ENABLED")):
        return [("NOTE", what, "not enabled (GOAL_WORKFLOW_ENABLED)")] + templates(cfg)
    out = []
    if _true(cfg.get("EXTERNAL_PREPARATION_ENABLED")):
        out.append(("FAIL", what, "GOAL_WORKFLOW_ENABLED and EXTERNAL_PREPARATION_ENABLED are both true in backend/.env: "
                                  "they are two ways of preparing the same conversion. Set one of them to false"))
    for key, why in (("GOAL_WORKFLOW_NAME", "its display name"),
                     ("GOAL_WORKFLOW_COMMAND", "how the coding assistant invokes the plugin's create-goal step")):
        if not str(cfg.get(key) or "").strip():
            out.append(("WARNING", what, f"{key} is not set: {why}"))
    if not out:
        out.append(("NOTE", what, f"enabled, as \"{cfg.get('GOAL_WORKFLOW_NAME')}\""))
    return out + templates(cfg)
