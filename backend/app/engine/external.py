"""External preparation: a skill installed on this machine, configured in backend/.env and never named in code or shipped
with the platform (36-COPILOT-ENHANCED-CONVERSION "Stages before the conversion").

When enabled, every conversion has an external preparation stage after the review. A person runs it from the Conversion
tab's runbook in whatever tool the skill's plugin supports (Claude Code, GitHub Copilot, Devin ...): the runbook names no
tool-specific step beyond how to invoke the skill, and that comes from the preparation prompt file. The skill writes only
to its own output folder in the worktree, which git ignores; the platform keeps that output where it is, for the
conversion, never staged or committed (2026-12-03), only once it passes the secret, self-containedness and scope checks,
and records the skill, the prompt files' checksums, each file's checksum and the time. Only a real secret refuses it (a
sensitive key with a value, a value shaped like a secret, a secret value of the repository's configuration): an
ordinary configuration value it copies (a provider name, a timeout) does not. An output refused for its secrets can be
redacted and kept (app.engine.stages.redact_external); a skipped stage's output is deleted. The conversion stage then
has a runbook section of its own under the display name, built from the conversion prompt file, and Verify offers it
as the assistant that did the conversion.

Settings (all optional; app.config): EXTERNAL_PREPARATION_ENABLED, EXTERNAL_PREPARATION_NAME (the display name),
EXTERNAL_PREPARATION_PLUGINS (comma-separated), EXTERNAL_PREPARATION_SKILL, EXTERNAL_PREPARATION_PROMPT_FILE and
EXTERNAL_CONVERSION_PROMPT_FILE. Each prompt file is outside every repository: the platform's own, the host repository's,
any registered repository's and RUNS_DIR. The prompts are read from the files each time, never stored in .env or the
database (their checksums are).
"""
import hashlib
from dataclasses import dataclass, field
from pathlib import Path

from app.engine import paths

ASSISTANT = "external"                       # the value Verify records for a conversion done with it
OUTPUT_DIR = f"{paths.STAGES_DIR}/external/output"
DONE_FILE = f"{OUTPUT_DIR}/COMPLETED.md"     # written last: the output is complete


@dataclass
class Configuration:
    enabled: bool = False
    name: str = ""
    plugins: list[str] = field(default_factory=list)
    skill: str = ""
    preparation_prompt: str = ""             # the files' paths, as configured
    conversion_prompt: str = ""
    problems: list[str] = field(default_factory=list)   # why it cannot be used as configured; [] when it can

    @property
    def label(self) -> str:
        return self.name or "External preparation"


def _outside_repositories(path: Path, registered: list[Path]) -> str | None:
    """Why `path` may not hold a prompt (it is inside a repository or RUNS_DIR), or None."""
    from app.config import settings

    resolved = path.resolve()
    for parent in [resolved, *resolved.parents]:
        if (parent / ".git").exists():
            return f"{path} is inside the git repository {parent}: keep prompt files outside every repository"
    for root in registered:
        try:
            if resolved.is_relative_to(root.resolve()):
                return f"{path} is inside the registered repository {root}: keep prompt files outside every repository"
        except OSError:
            continue
    if resolved.is_relative_to(settings.runs_path.resolve()):
        return f"{path} is inside RUNS_DIR: keep prompt files outside it"
    return None


def configuration(settings=None, registered: list[Path] | None = None) -> Configuration:
    """The configured external preparation, with every problem that stops it being used. `registered`: the folders of
    the registered repositories (a prompt file may not be inside one)."""
    from app.config import settings as default

    s = settings or default
    c = Configuration(enabled=bool(s.external_preparation_enabled), name=(s.external_preparation_name or "").strip(),
                      plugins=[p.strip() for p in (s.external_preparation_plugins or "").split(",") if p.strip()],
                      skill=(s.external_preparation_skill or "").strip(),
                      preparation_prompt=(s.external_preparation_prompt_file or "").strip(),
                      conversion_prompt=(s.external_conversion_prompt_file or "").strip())
    if not c.enabled:
        return c
    if not c.name:
        c.problems.append("EXTERNAL_PREPARATION_NAME is not set: give it a display name")
    if not c.skill:
        c.problems.append("EXTERNAL_PREPARATION_SKILL is not set")
    for key, value in (("EXTERNAL_PREPARATION_PROMPT_FILE", c.preparation_prompt),
                       ("EXTERNAL_CONVERSION_PROMPT_FILE", c.conversion_prompt)):
        if not value:
            c.problems.append(f"{key} is not set")
            continue
        path = Path(value)
        if not path.is_absolute():
            c.problems.append(f"{key} must be an absolute path, not {value}")
        elif not path.is_file():
            c.problems.append(f"{key}: {value} does not exist or is not a file")
        elif why := _outside_repositories(path, registered or []):
            c.problems.append(f"{key}: {why}")
    return c


def registered_folders(db) -> list[Path]:
    from app import models

    return [Path(r.local_path) for r in db.query(models.Repository).filter(models.Repository.deleted_at.is_(None))
            if r.local_path]


def current(db=None) -> Configuration:
    """The configuration as this backend has it, checked against the registered repositories when `db` is given."""
    return configuration(registered=registered_folders(db) if db is not None else None)


def prompt_text(path: str) -> str:
    return Path(path).read_text(encoding="utf-8-sig").replace("\r\n", "\n").strip()


def checksum(path: str) -> str | None:
    try:
        return hashlib.sha256(Path(path).read_bytes()).hexdigest()
    except OSError:
        return None


def checksums(c: Configuration) -> dict[str, str | None]:
    return {"preparation": checksum(c.preparation_prompt), "conversion": checksum(c.conversion_prompt)}


def where_to_write() -> str:
    """The platform's paragraph after the preparation prompt: where the skill writes, and that it writes nothing else."""
    return (f"Write everything you produce into the folder `{OUTPUT_DIR}/` at the root of this folder, and nothing "
            "outside it: change, create or delete no other file, and commit or stage nothing (git ignores that folder). "
            f"When you are done, write `{DONE_FILE}` last, saying in a few lines what you wrote. The output is checked "
            "before the conversion may use it. Name every configuration value by its file, key and line, for example "
            "`src/App/Web.config, connectionStrings/Orders, line 12`, instead of copying it: never copy a connection "
            "string, password, token or key, which refuses the output. Refer to nothing outside this repository, and "
            "leave every project as it is.")


def preparation_message(c: Configuration) -> str:
    return prompt_text(c.preparation_prompt) + "\n\n" + where_to_write()


def conversion_message(c: Configuration) -> str:
    return prompt_text(c.conversion_prompt)


# ---------------------------------------------------------------- is it installed (preflight)

def installed(c: Configuration, home: Path | None = None) -> list[dict]:
    """For each configured plugin and the skill: {what, name, state: found | not found | cannot tell, checked}, from
    the places the tools that run skills keep them under the user's home folder. Never raises: preflight reports these
    as warnings, and bootstrap never fails because of them."""
    home = home or Path.home()
    claude_plugins = home / ".claude" / "plugins"
    plugin_list = claude_plugins / "installed_plugins.json"
    skill_roots = [home / ".claude" / "skills", home / ".copilot" / "skills", home / ".agents" / "skills"]
    plugin_roots = [claude_plugins / "cache", claude_plugins / "marketplaces", home / ".copilot" / "plugins",
                    home / ".copilot" / "installed-plugins"]
    known = [p for p in [plugin_list, *skill_roots, *plugin_roots] if p.exists()]
    out = []

    def listed_plugins() -> set[str]:
        import json

        try:
            data = json.loads(plugin_list.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return set()
        names = set()
        for key in (data.get("plugins") or {}) if isinstance(data, dict) else {}:
            names.add(key.split("@", 1)[0].lower())
            names.add(key.lower())
        return names

    for plugin in c.plugins:
        checked = [str(plugin_list), *(str(r) for r in plugin_roots)]
        if not known:
            out.append({"what": "plugin", "name": plugin, "state": "cannot tell", "checked": checked})
            continue
        found = plugin.lower() in listed_plugins() or any(
            (root / plugin).exists() or any(root.glob(f"*/{plugin}")) for root in plugin_roots if root.exists())
        out.append({"what": "plugin", "name": plugin, "state": "found" if found else "not found", "checked": checked})
    if c.skill:
        checked = [*(str(r) for r in skill_roots), *(f"{r} (in a plugin's skills folder)" for r in plugin_roots)]
        if not known:
            out.append({"what": "skill", "name": c.skill, "state": "cannot tell", "checked": checked})
        else:
            found = any((root / c.skill / "SKILL.md").is_file() for root in skill_roots) or any(
                any(root.glob(f"**/skills/{c.skill}/SKILL.md")) for root in plugin_roots if root.exists())
            out.append({"what": "skill", "name": c.skill, "state": "found" if found else "not found", "checked": checked})
    return out


def main(argv: list[str] | None = None) -> int:
    """python -m app.engine.external check: the configuration and whether its plugins and skill are installed, one line
    each, for preflight. Exits 0 whatever it finds."""
    import argparse

    parser = argparse.ArgumentParser(prog="python -m app.engine.external")
    parser.add_argument("command", choices=["check"])
    parser.parse_args(argv)
    c = configuration()
    if not c.enabled:
        print("  NOTE     external preparation: not enabled (EXTERNAL_PREPARATION_ENABLED)")
        return 0
    print(f"  NOTE     external preparation: enabled, as \"{c.label}\"")
    for problem in c.problems:
        print(f"  WARNING  external preparation: {problem}")
    for x in installed(c):
        detail = f"{x['what']} {x['name']}: {x['state']} (checked {', '.join(x['checked'])})"
        print(f"  {'NOTE    ' if x['state'] == 'found' else 'WARNING '} external preparation: {detail}")
    return 0


if __name__ == "__main__":
    import sys

    sys.exit(main())
