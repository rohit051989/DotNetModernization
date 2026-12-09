"""The tech stacks the platform can work with, and which of them are switched on.

A tech stack is a pack: a folder `techstacks/<id>/` at the platform root with a `techstack.yaml` manifest (and, later, its
implementations, catalog items and conversion text). The core never names a stack: it asks this registry. `dotnet` is
built in and always on; any other stack is on only when its pack is on disk AND its id is in ENABLED_TECH_STACKS, whose
accepted names are app.config.TechStackId (a misspelling refuses startup). With only .NET the platform behaves exactly as
before. docs/REACT-SUPPORT-IMPACT.html, "Packaging, isolation and the
kill switch".
"""
from __future__ import annotations

import importlib.util
import logging
import sys
from dataclasses import dataclass, field
from pathlib import Path

import yaml

from app.config import TechStackId, settings

log = logging.getLogger(__name__)

MANIFEST = "techstack.yaml"
BUILT_IN = TechStackId.DOTNET.value


@dataclass(frozen=True)
class TechStack:
    id: str
    # The name the UI shows. The manifest is its one source; tech_stacks.display_name is the reference row's copy, read
    # only for a stack whose pack is not loaded (the UI shows nothing about one).
    display_name: str
    # The runtime an engagement sets a target version for (engagements.target_runtimes): 'node' for npm. None: the stack
    # has none of its own. .NET's is the engagement's target_framework, so it is never a key there.
    runtime: str | None = None
    built_in: bool = False
    path: Path | None = None


@dataclass(frozen=True)
class Registry:
    """The enabled tech stacks, and what was wrong with a pack (reported, never raised: a missing or broken pack must not
    stop the backend, and .NET keeps working). A misspelt name never gets here: the settings refuse it."""
    enabled: tuple[TechStack, ...]
    problems: tuple[str, ...] = field(default=())

    def ids(self) -> list[str]:
        return [s.id for s in self.enabled]

    def is_enabled(self, tech_stack_id: str | None) -> bool:
        """None is a legacy project, which is .NET. A stack that is not enabled is simply not enabled."""
        return (tech_stack_id or BUILT_IN) in self.ids()

    def get(self, tech_stack_id: str) -> TechStack | None:
        return next((s for s in self.enabled if s.id == tech_stack_id), None)


def _built_in() -> TechStack:
    return TechStack(id=BUILT_IN, display_name=".NET", built_in=True)


def _read_manifest(folder: Path) -> TechStack:
    data = yaml.safe_load((folder / MANIFEST).read_text(encoding="utf-8")) or {}
    if data.get("id") != folder.name:
        raise ValueError(f"{folder / MANIFEST}: id {data.get('id')!r} must equal the folder name {folder.name!r}")
    if not data.get("display_name"):
        raise ValueError(f"{folder / MANIFEST}: display_name is required")
    return TechStack(id=data["id"], display_name=data["display_name"], runtime=data.get("runtime"), path=folder)


def load_registry(packs_root: Path | None = None, enabled_ids: list[str] | None = None) -> Registry:
    """Read the packs under `packs_root` (default: <platform root>/techstacks) and keep the ones switched on."""
    root = packs_root if packs_root is not None else Path(settings.platform_root) / "techstacks"
    wanted = settings.enabled_tech_stacks_list if enabled_ids is None else sorted(set(enabled_ids) - {BUILT_IN})
    stacks: list[TechStack] = [_built_in()]
    problems: list[str] = []
    for tech_stack_id in wanted:
        folder = root / tech_stack_id
        if not (folder / MANIFEST).is_file():
            problems.append(f"ENABLED_TECH_STACKS names {tech_stack_id!r}, but there is no pack at {folder}: ignored")
            continue
        try:
            stacks.append(_read_manifest(folder))
        except (ValueError, OSError, yaml.YAMLError) as exc:
            problems.append(f"The {tech_stack_id!r} pack is not loaded: {exc}")
    for problem in problems:
        log.warning(problem)
    return Registry(enabled=tuple(stacks), problems=tuple(problems))


_registry: Registry | None = None


def registry() -> Registry:
    """The process's registry, loaded once from the settings at first use."""
    global _registry
    if _registry is None:
        _registry = load_registry()
    return _registry


def pack(tech_stack_id: str | None, needs: str | None = None) -> TechStack | None:
    """The switched-on stack `tech_stack_id` that is a pack (not .NET), or None. With `needs`, only one whose pack has
    that file (e.g. "build.py")."""
    stack = registry().get(tech_stack_id) if tech_stack_id else None
    if stack is None or stack.built_in or (needs and not (Path(stack.path) / needs).is_file()):
        return None
    return stack


def pack_module(stack: TechStack, name: str):
    """The pack's module `<name>.py`, loaded once per process. It is registered under the name the pack's own modules
    give each other (techstacks/<id>/_pack.py `load`), so the backend and the pack share one copy."""
    key = f"{stack.id}_pack_{name}"
    module = sys.modules.get(key)
    if module is None:
        spec = importlib.util.spec_from_file_location(key, Path(stack.path) / f"{name}.py")
        module = importlib.util.module_from_spec(spec)
        sys.modules[key] = module
        try:
            spec.loader.exec_module(module)
        except BaseException:
            del sys.modules[key]
            raise
    return module


def reset_registry() -> None:
    """For tests and for a settings change: the next registry() call reads again."""
    global _registry
    _registry = None
