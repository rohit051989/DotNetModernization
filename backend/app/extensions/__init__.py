"""Installation-specific extensions: optional parts of the platform that only some installations receive.

An extension is a folder of its own here, `app/extensions/<package>/`, holding its code, templates and tests, with an
`extension.json` that says what it is without importing it:

    {"id": "<neutral id>", "inputPaths": ["<repository paths its conversion inputs are written to>", ...]}

The shared code knows no extension by name. It asks this module which are present and calls the hooks each one's
package offers (`EXTENSION`, an object with the methods below; any it lacks is not called). Without any extension
folder every installation behaves exactly as before: every function here returns nothing.

Hooks, each optional:

- `input_set(model, repository_root, copilot_files, items)`: {path: text} of a further input set rendered from the one
  content model, or raises `NotPrepared` with the reason. Built beside both engines' inputs, checked by the same secret
  and self-containedness checks, written and committed with them.
- `manifest_path()`: where that set's inputs manifest goes.
- `label()`, `enabled()`, `problems()`: its display name, whether it is switched on here, and why it cannot be used as
  configured.
- `runbook_section(record)`: its section of the conversion runbook, offered straight after preparation.
- `check(db, repository, record)`: its post-check of what was done in the worktree, as a dict, recorded in the
  conversion's record and shown on the Conversion tab.
- `check_label()`: the name of the Conversion tab's button that runs that post-check ("Check result" without it).
- `started(record)`: when the person started its path in the conversion's worktree (its start marker's time), or None:
  the Conversion tab shows it in progress from then.
- `assistant()`: the assistant id Verify offers for it.
- `runs_in()`: the engine its conversion runs in ("claude-code"): the Conversion tab warns that the repository's own
  CLAUDE.md or .claude/ is read during the run.
- `work_items(files)`: {work item name: its instruction, as GitHub Copilot's rendering has it} from the set's files as
  a branch holds them ({path: text}): what the verifier attributes changes to and reads package targets from, for a
  conversion prepared with only this set (app.engine.modes).

An enabled extension with an input set may be a conversion mode, named by its id in CONVERSION_MODES (app.engine.modes):
a conversion of that mode gets only its input set, its runbook section and its assistant.

update-platform.ps1 delivers an extension folder only when -IncludeExtension names it, and import-client-changes.ps1
never treats a missing one as a deletion (docs/VDI-SETUP.md, "Installation-specific extensions").
"""
import importlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DESCRIPTION = "extension.json"


class NotPrepared(Exception):
    """An extension's input set is not built for this conversion; the message says why."""


def _descriptions() -> list[tuple[str, dict]]:
    """[(package, its extension.json)] for every extension folder present, by package name."""
    out = []
    for folder in sorted(p for p in ROOT.iterdir() if p.is_dir() and not p.name.startswith(("_", "."))):
        described = folder / DESCRIPTION
        if not described.is_file() or not (folder / "__init__.py").is_file():
            continue
        try:
            data = json.loads(described.read_text(encoding="utf-8"))
        except ValueError:
            continue
        if isinstance(data, dict) and data.get("id"):
            out.append((folder.name, data))
    return out


def ids() -> list[str]:
    """The ids of the extensions present here."""
    return [d["id"] for _, d in _descriptions()]


def input_paths(extension_id: str | None = None) -> tuple[str, ...]:
    """Every repository path an extension present here writes conversion inputs to (or, given an id, that one's):
    excluded from the verifier's comparison, like both engines' inputs, and the only folders its own input set may
    name. Read from extension.json, never by importing the extension."""
    return tuple(sorted({p for _, d in _descriptions() if extension_id in (None, d["id"])
                         for p in d.get("inputPaths") or []}))


def loaded() -> list:
    """Each present extension's hooks (`EXTENSION`), in package order."""
    out = []
    for package, _ in _descriptions():
        module = importlib.import_module(f"{__name__}.{package}")
        hooks = getattr(module, "EXTENSION", None)
        if hooks is not None:
            out.append(hooks)
    return out


def get(extension_id: str):
    """One present extension's hooks by id, or None."""
    return next((e for e in loaded() if e.id == extension_id), None)


def _call(hooks, name: str, *args, default=None):
    method = getattr(hooks, name, None)
    return method(*args) if callable(method) else default


def enabled() -> list:
    """The present extensions switched on here."""
    return [e for e in loaded() if _call(e, "enabled", default=False)]


def input_sets(model: dict, repository_root, copilot_files: dict[str, str], items: list[dict], only: str | None = None
               ) -> tuple[dict[str, dict[str, str]], dict[str, str]]:
    """({extension id: {path: text}}, {extension id: why it has none}) for every enabled extension with an input set,
    or only the one `only` names. The files are not checked here: the caller checks them as it checks each engine's."""
    files, missing = {}, {}
    for e in enabled():
        if not callable(getattr(e, "input_set", None)) or only not in (None, e.id):
            continue
        try:
            files[e.id] = e.input_set(model, repository_root, copilot_files, items)
        except NotPrepared as why:
            missing[e.id] = str(why)
    return files, missing


def work_items_at(root, commit: str, extension_id: str) -> dict[str, str] | None:
    """{work item name: its instruction, as GitHub Copilot's rendering has it} from an extension's input set as `commit`
    holds it (its `work_items` hook, over the files under its input paths). None when the extension is not present here
    or has no such hook: the caller says so."""
    from app.conversion import gitops

    hooks = get(extension_id)
    read = getattr(hooks, "work_items", None) if hooks is not None else None
    if not callable(read):
        return None
    where = input_paths(extension_id)
    names = gitops.git(root, "ls-tree", "-r", "--name-only", commit, "--", *[p.rstrip("/") for p in where]).splitlines()
    return read({n: gitops.git(root, "show", f"{commit}:{n}") for n in names})


def manifest_path(extension_id: str) -> str | None:
    hooks = get(extension_id)
    return _call(hooks, "manifest_path") if hooks else None


def runbook_sections(record: dict) -> list[dict]:
    """[{id, name, runbook, checkLabel, started}] for each enabled extension with a runbook section: offered straight
    after preparation, with its check button's name and when its path was started in the worktree (or None)."""
    out = []
    for e in enabled():
        text = _call(e, "runbook_section", record)
        if text:
            out.append({"id": e.id, "name": _call(e, "label", default=e.id), "runbook": text,
                        "checkLabel": _call(e, "check_label", default=None) or "Check result",
                        "started": _call(e, "started", record, default=None)})
    return out


def assistants() -> dict[str, str]:
    """{assistant id: name} Verify offers for the enabled extensions."""
    out = {}
    for e in enabled():
        assistant = _call(e, "assistant")
        if assistant:
            out[assistant] = _call(e, "label", default=e.id)
    return out
