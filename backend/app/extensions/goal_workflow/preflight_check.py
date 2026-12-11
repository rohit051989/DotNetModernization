"""Preflight's check of the goal workflow's settings (scripts/preflight.py loads this file by path, with no import of the
platform, so it runs before bootstrap installs the backend's environment). `cfg`: backend/.env, the environment over it,
keys upper-case. Returns [(level, what, detail)], level FAIL, WARNING or NOTE.
"""


def _true(value) -> bool:
    return str(value or "").strip().lower() in ("1", "true", "yes", "on")


def check(cfg: dict) -> list[tuple[str, str, str]]:
    what = "goal workflow"
    if not _true(cfg.get("GOAL_WORKFLOW_ENABLED")):
        return [("NOTE", what, "not enabled (GOAL_WORKFLOW_ENABLED)")]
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
    return out
