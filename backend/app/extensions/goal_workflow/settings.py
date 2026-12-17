"""The goal workflow's settings, from the environment and backend/.env, like the platform's own (app.config). All
optional; the path is off unless GOAL_WORKFLOW_ENABLED is true (CLAUDE.md rule 15).

| Setting | What |
|---|---|
| GOAL_WORKFLOW_ENABLED | Switches the goal workflow on. With CONVERSION_MODES unset, every conversion gets its inputs beside both engines'; named there as `goal-workflow`, it is a conversion mode (app.engine.modes): a conversion of that mode gets only its inputs, its runbook section and Verify's assistant. |
| GOAL_WORKFLOW_NAME | The display name: the runbook, the Conversion tab and Verify use it. Required when enabled. |
| GOAL_WORKFLOW_COMMAND | How the coding assistant invokes the plugin's create-goal step, as the plugin names it there. Required when enabled. |
| GOAL_WORKFLOW_GOALS_DIR | The folder the plugin writes its goals into, relative to the worktree. Default `docs/implementation`. |
| GOAL_WORKFLOW_TEMPLATES_DIR | A folder outside every repository whose files replace the built-in templates of the same name (texts.py). Default: none. |

No setting names the plugin in this repository: an installation sets them in its own backend/.env. The goal workflow and
the external preparation (EXTERNAL_PREPARATION_ENABLED) are two ways of preparing the same conversion: only one may be
enabled, and preflight refuses both.
"""
from pydantic_settings import BaseSettings, SettingsConfigDict

from app.config import ENV_FILE


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=ENV_FILE, env_prefix="GOAL_WORKFLOW_", extra="ignore")

    enabled: bool = False
    name: str = ""
    command: str = ""
    goals_dir: str = "docs/implementation"
    templates_dir: str = ""


def current() -> Settings:
    """Read each time: a test or a restarted backend sees what backend/.env holds now."""
    return Settings()
