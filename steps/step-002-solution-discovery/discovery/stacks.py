"""Project discovery per tech stack (docs/REACT-SUPPORT-IMPACT.html, "Packaging, isolation and the kill switch").

The step finds and parses the projects of a repository. What a project file looks like depends on the stack, so that
part sits behind `ProjectDiscovery`. .NET is the built-in implementation and is what runs today, unchanged: it calls
the same `project_parser` functions the step always called. Another stack is a pack, `techstacks/<id>/discovery.py`
under the platform root, loaded only when `ENABLED_TECH_STACKS` names it.

This step runs as its own process and must not import `backend.app`, so the setting is read from the environment,
where the backend puts it for every step program (`app.config.apply_tech_stacks`), and the parsing of the list repeats
the backend's (`Settings.enabled_tech_stacks_list`); `tests/test_stacks.py` holds both to the same rules. The backend has
already refused any name that is not one of its `TechStackId` members, so what arrives here is well spelt; a name with no
pack folder is still reported and skipped, for a step run by hand.

A pack that cannot be loaded is reported and skipped. It never stops .NET discovery.
"""

import importlib.util
import os
import sys
from pathlib import Path
from typing import Protocol

from . import project_parser

BUILT_IN = "dotnet"
ENV_NAME = "ENABLED_TECH_STACKS"
PLATFORM_ROOT = Path(__file__).resolve().parents[3]  # <root>/steps/step-002-solution-discovery/discovery/stacks.py


class ProjectDiscovery(Protocol):
    """What a tech stack provides to find and read its projects. `parse` returns the neutral project dict the step
    already uses (see project_parser.parse for the keys)."""

    stack_id: str

    def find_project_files(self, repo_root: Path) -> list[Path]: ...

    def parse(self, path: Path, repo_root: Path) -> dict: ...


class DotnetDiscovery:
    """The MSBuild projects (.csproj, .vbproj, ...): the step's own parser, behind the interface."""

    stack_id = BUILT_IN

    def find_project_files(self, repo_root: Path) -> list[Path]:
        return project_parser.find_project_files(repo_root)

    def parse(self, path: Path, repo_root: Path) -> dict:
        return project_parser.parse(path, repo_root)


def enabled_ids(environ=None) -> list[str]:
    """The switched-on stacks other than .NET, sorted: the same rules as the backend's `enabled_tech_stacks_list`."""
    raw = (environ if environ is not None else os.environ).get(ENV_NAME, "")
    ids = {part.strip().lower() for part in raw.split(",") if part.strip()}
    return sorted(ids - {BUILT_IN})


def dotnet() -> ProjectDiscovery:
    return DotnetDiscovery()


def load_packs(environ=None, packs_root: Path | None = None) -> tuple[list[ProjectDiscovery], list[str]]:
    """The discovery of every enabled pack that has one, and a list of problems (a pack named but missing, or one that
    fails to load). Empty and quiet when nothing is enabled, which is the default."""
    root = packs_root if packs_root is not None else PLATFORM_ROOT / "techstacks"
    found: list[ProjectDiscovery] = []
    problems: list[str] = []
    for stack_id in enabled_ids(environ):
        module_path = root / stack_id / "discovery.py"
        if not module_path.is_file():
            problems.append(f"tech stack '{stack_id}' is enabled but {module_path} does not exist; ignored")
            continue
        try:
            spec = importlib.util.spec_from_file_location(f"techstack_{stack_id}_discovery", module_path)
            module = importlib.util.module_from_spec(spec)
            sys.modules[spec.name] = module
            spec.loader.exec_module(module)
            discovery = module.DISCOVERY
            if discovery.stack_id != stack_id:
                raise ValueError(f"stack_id '{discovery.stack_id}' must equal the folder name '{stack_id}'")
            found.append(discovery)
        except Exception as exc:  # noqa: BLE001 - a broken pack must never stop .NET discovery
            problems.append(f"tech stack '{stack_id}' could not be loaded and is ignored: {type(exc).__name__}: {exc}")
    return found, problems
