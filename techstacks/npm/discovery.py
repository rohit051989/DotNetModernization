"""Project discovery for the npm tech stack: one project per package.json.

Implements `ProjectDiscovery` (steps/step-002-solution-discovery/discovery/stacks.py): `find_project_files` and `parse`.
Standard library only. Read-only against the repository.

`parse` returns the project as plain facts, not the MSBuild-shaped record the .NET discovery returns: what a stack
declares differs, and the shared record is widened separately (a new artifact version), not bent to fit here.
"""

import importlib.util
import json
import os
import sys
from pathlib import Path

_PACK = importlib.util.spec_from_file_location("npm_pack__pack", Path(__file__).with_name("_pack.py"))
pack = sys.modules.setdefault(_PACK.name, importlib.util.module_from_spec(_PACK))
if not hasattr(pack, "load"):
    _PACK.loader.exec_module(pack)

STACK_ID = "npm"
# Folders that hold installed or built output, never source (the pack's one list). Compared case-insensitively.
SKIP_DIR_NAMES = pack.SKIP_DIRS
DEPENDENCY_SECTIONS = ("dependencies", "devDependencies", "peerDependencies", "optionalDependencies")


class NpmDiscovery:
    stack_id = STACK_ID

    def find_project_files(self, repo_root: Path) -> list[Path]:
        found = []
        for current_root, dirs, files in os.walk(repo_root):
            dirs[:] = [d for d in dirs if d.lower() not in SKIP_DIR_NAMES]
            if "package.json" in files:
                found.append(Path(current_root) / "package.json")
        return sorted(found)

    def parse(self, path: Path, repo_root: Path, text: str | None = None) -> dict:
        """The project's facts. `text` is package.json's content when the caller has already read it."""
        relative = path.relative_to(repo_root).as_posix()
        project = {
            "tech_stack_id": STACK_ID,
            "name": path.parent.name if path.parent != repo_root else repo_root.name,
            "relative_path": relative,
            "extension": ".json",
            "project_format": "package_json",
            "language": "javascript",
            "framework": None,
            "framework_version": None,
            "is_workspace_root": False,
            "packages": [],
            "scripts": [],
            "parse_status": "success",
            "parse_warnings": [],
        }
        try:
            data = json.loads(path.read_text(encoding="utf-8-sig") if text is None else text)
            if not isinstance(data, dict):
                raise ValueError("package.json is not a JSON object")
        except (OSError, ValueError) as exc:
            project["parse_status"] = "failed"
            project["parse_warnings"].append(f"parse failed: {exc}")
            return project

        if isinstance(data.get("name"), str) and data["name"].strip():
            project["name"] = data["name"].strip()
        project["is_workspace_root"] = "workspaces" in data
        scripts = data.get("scripts")
        project["scripts"] = sorted(scripts) if isinstance(scripts, dict) else []

        packages = []
        for section in DEPENDENCY_SECTIONS:
            declared = data.get(section)
            if not isinstance(declared, dict):
                continue
            for package_name, version in declared.items():
                packages.append({"package_name": package_name,
                                 "version_raw": version if isinstance(version, str) else None,
                                 "declaration_source": section,
                                 "is_malformed": not isinstance(version, str)})
        project["packages"] = sorted(packages, key=lambda p: (p["declaration_source"], p["package_name"]))
        by_name = {p["package_name"]: p["version_raw"] for p in packages if p["declaration_source"] != "devDependencies"}
        if "react" in by_name:
            project["framework"] = "react"
            project["framework_version"] = by_name["react"]
        dev_and_runtime = {p["package_name"] for p in packages}
        if "typescript" in dev_and_runtime or (path.parent / "tsconfig.json").is_file():
            project["language"] = "typescript"
        return project


DISCOVERY = NpmDiscovery()
