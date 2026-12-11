"""Where engine inputs and engine state live in a repository (36-COPILOT-ENHANCED-CONVERSION
Parts D and E). One definition, used by the generator that writes the inputs, the run record that
hashes them, and the verifier that excludes them from diff and impact comparison.

Locations are those GitHub Copilot upgrade reads, confirmed 2026-10-12 against
learn.microsoft.com/dotnet/core/porting/github-copilot-upgrade/customization (ms.date 2026-09-21)
and microsoft/upgrade-agent-plugins at 90bc71e0 (2026-10-09):

- `.github/skills/*.md`: repository skills, priority 2;
- `.github/upgrades/skills/*.md`: repository upgrade skills, priority 3. The current agent has no
  separate location for "custom upgrade instructions": it retrieves them through the same
  `get_instructions` call as skills, so one instruction per item and resolution is an upgrade skill;
- `.github/copilot-instructions.md`: global instructions, sent with every request;
- `.github/upgrades/{scenarioId}/`: the engine's own state (assessment.md, plan.md, tasks.md ...).

Platform files that the engine is not meant to read on its own — the assessment addendum, the
decision sheet and the inputs manifest — go under `.github/platform-inputs/`.

Claude Code's (Part Q; app.engine.inputs.claude says where each goes and why): `.claude/CLAUDE.md` or
`.claude/rules/conversion-instructions.md`, `.claude/skills/<work item>/SKILL.md`, `.claude/agents/*.md`,
`.claude/settings.json` or `.claude/settings.local.json`, and `.claude/conversion/`. The whole of `.claude/` is engine
state, excluded from comparison as `.github/upgrades/` is.
"""

import re

COPILOT_INSTRUCTIONS = ".github/copilot-instructions.md"
SKILLS_DIR = ".github/skills"
UPGRADE_SKILLS_DIR = ".github/upgrades/skills"
PLATFORM_INPUTS_DIR = ".github/platform-inputs"
ENGINE_STATE_DIR = ".github/upgrades"

CLAUDE_DIR = ".claude"
CLAUDE_SKILLS_DIR = ".claude/skills"

# Every path the generator may write. A file under one of these is an input.
GENERATED_INPUT_PATHS = (COPILOT_INSTRUCTIONS, SKILLS_DIR + "/", UPGRADE_SKILLS_DIR + "/", PLATFORM_INPUTS_DIR + "/")
# Claude Code's: under .claude/, beside whatever of its own the repository keeps there.
CLAUDE_INPUT_PATHS = (CLAUDE_DIR + "/",)

# Where each engine's work items are: one file each (GitHub Copilot), one folder with a SKILL.md each (Claude Code).
WORK_ITEM_DIRS = (UPGRADE_SKILLS_DIR, CLAUDE_SKILLS_DIR)


def work_item_dirs(engine: str | None) -> tuple[str, ...]:
    """Where one engine's work items are (GitHub Copilot's, Claude Code's); both when the engine is not known."""
    from app.engine import engines

    return {engines.COPILOT: (UPGRADE_SKILLS_DIR,), engines.CLAUDE: (CLAUDE_SKILLS_DIR,)}.get(engine, WORK_ITEM_DIRS)

# The engine's record of the design questions it asked and the developer's answers, at the worktree's root, committed
# with the first work item (36-COPILOT-ENHANCED-CONVERSION "Design questions before converting"). The same for both
# engines; the verifier reads it.
DESIGN_DECISIONS = "CONVERSION-DECISIONS.md"

# The stages before the conversion (app.engine.stages): a folder at the worktree's root that git ignores (its own
# .gitignore holds "*", written by the platform, never committed), with each stage's start marker and output. The
# external preparation's output, once it passes the platform's checks, is committed by the platform on the branch.
STAGES_DIR = ".conversion-stages"

# The review skill, the same text for both engines (app.engine.stages): GitHub Copilot's repository skill and Claude
# Code's project skill. Not a work item: work items are the `applying-` skills.
REVIEW_SKILL = "reviewing-the-preparation"
WORK_ITEM_PREFIX = "applying-"

# Excluded from the verifier's diff, impact comparison and re-discovery: inputs and records, not
# conversion. The same list for every run of every arm, and for both engines.
# An installation-specific extension's input paths (app.extensions, from its extension.json) too, when one is present.
def _extension_input_paths() -> tuple[str, ...]:
    from app import extensions

    return extensions.input_paths()


EXCLUDED_FROM_COMPARISON = (ENGINE_STATE_DIR + "/", COPILOT_INSTRUCTIONS, SKILLS_DIR + "/", PLATFORM_INPUTS_DIR + "/",
                            CLAUDE_DIR + "/", DESIGN_DECISIONS, STAGES_DIR + "/") + _extension_input_paths()


def is_work_item(path: str) -> bool:
    """A work item's file: `.github/upgrades/skills/applying-<name>.md` or `.claude/skills/applying-<name>/SKILL.md`.
    The review skill beside them is not one."""
    path = path.replace("\\", "/")
    parts = path.split("/")
    if path.startswith(UPGRADE_SKILLS_DIR + "/"):
        return len(parts) == 4 and path.endswith(".md") and parts[3].startswith(WORK_ITEM_PREFIX)
    return (path.startswith(CLAUDE_SKILLS_DIR + "/") and len(parts) == 4 and parts[3] == "SKILL.md"
            and parts[2].startswith(WORK_ITEM_PREFIX))


def work_item_name(path: str) -> str:
    """A work item's name from its file: `applying-x` for both engines' files."""
    parts = path.replace("\\", "/").split("/")
    return parts[-2] if parts[-1] == "SKILL.md" else parts[-1].rsplit(".", 1)[0]


# A restored NuGet package's folder, as packages.config restores them: packages/<id>.<version>/ at any level. Its files
# are a package's, not the repository's own: no instruction names one, and the engine is never sent into one.
_RESTORED_PACKAGE = re.compile(r"(?:^|/)packages/(?P<id>[A-Za-z0-9_.-]+?)\.(?P<version>\d+(?:\.\d+){1,3}(?:-[0-9A-Za-z.-]+)?)/",
                               re.IGNORECASE)


def restored_package(path: str | None) -> tuple[str, str] | None:
    """(package id, version) when the repository-relative `path` lies in a restored package folder
    (`packages/Newtonsoft.Json.13.0.3/lib/net45/Newtonsoft.Json.dll`, `../packages/...` from a HintPath), else None."""
    if not path:
        return None
    m = _RESTORED_PACKAGE.search(path.replace("\\", "/"))
    return (m["id"], m["version"]) if m else None


def is_under(path: str, prefixes: tuple[str, ...]) -> bool:
    """True when the repository-relative `path` ("/" separated) is one of `prefixes`
    or lies under one ending in "/"."""
    path = path.replace("\\", "/")
    if path.startswith("./"):
        path = path[2:]
    return any(path == p or (p.endswith("/") and path.startswith(p)) for p in prefixes)
