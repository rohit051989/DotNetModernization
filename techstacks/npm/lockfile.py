"""Reads an npm project's lock file: which version of each package is actually installed, and what depends on what.

`package-lock.json` / `npm-shrinkwrap.json` (lockfileVersion 1, 2 and 3), `pnpm-lock.yaml` and `yarn.lock` (classic and
berry). A project folder's own lock file is used, else the nearest one above it up to the repository root (an npm, pnpm or
yarn workspace keeps one at its root). Read-only; standard library plus PyYAML for pnpm, which the backend already depends on.

The result is {"kind", "path", "installed": {name: version}, "edges": [(parent, child)]}: `installed` is what a build
resolves for a package of the project (the direct dependencies, and every other package the lock file holds), `edges` the
dependency graph for the hierarchy view. A lock file that cannot be read gives None, never an exception: the declared
range in package.json is then the best answer, and the caller says so.

One lock file can govern many projects (a workspace root's), and each project resolves a package to the copy nearest to
it: its own `node_modules/<name>` (or pnpm importer) first, then the hoisted one at the lock file's folder, and only then
a copy nested under another package. A file is read and parsed once per process (cached by path and modification time);
each project's view of it is then cheap.
"""
import json
import re
from pathlib import Path, PurePosixPath

LOCK_FILES = ("package-lock.json", "npm-shrinkwrap.json", "pnpm-lock.yaml", "yarn.lock")
# The package manager that writes each lock file.
MANAGER_OF = {"package-lock.json": "npm", "npm-shrinkwrap.json": "npm", "pnpm-lock.yaml": "pnpm", "yarn.lock": "yarn"}

# How near a copy of a package is to the project asking: lower wins.
OWN, HOISTED, OTHER = 0, 1, 2

_PARSED: dict[str, tuple[tuple, dict | None]] = {}   # path -> ((mtime_ns, size), parsed document or None)


def find(repo_root: Path, project_dir: str) -> Path | None:
    """The lock file that governs the project in `project_dir` (repository-relative, "" for the root)."""
    folder = PurePosixPath(project_dir.strip("/") or ".")
    for candidate in (folder, *folder.parents):
        base = repo_root if str(candidate) == "." else repo_root / candidate
        for name in LOCK_FILES:
            if (base / name).is_file():
                return base / name
    return None


def _version(raw) -> str | None:
    """A lock file's version text without pnpm's peer suffix: `17.0.2(react@17.0.2)` and `17.0.2_react@17.0.2` → `17.0.2`."""
    if raw is None:
        return None
    return re.split(r"[(_]", str(raw), maxsplit=1)[0]


# ---------- each format into {"kind", "copies": [(name, version, where)], "edges"} ----------
# `where` says whose copy it is: ("project", folder) for a project's own, ("hoisted", "") for the lock folder's, or
# ("other", "") for one nested under another package.


def _package_lock(data: dict) -> dict:
    copies: list[tuple[str, str, tuple]] = []
    edges: list[tuple[str, str]] = []
    packages = data.get("packages")
    if isinstance(packages, dict):  # lockfileVersion 2 and 3
        for key, entry in packages.items():
            if not key or "node_modules/" not in key or not isinstance(entry, dict):
                continue
            holder, _sep, tail = key.rpartition("node_modules/")
            name = entry.get("name") or tail
            holder = holder.rstrip("/")
            if "version" in entry:
                if not holder:
                    where = ("hoisted", "")
                elif "node_modules" in holder.split("/"):
                    where = ("other", "")
                else:
                    where = ("project", holder)            # a workspace package's own node_modules
                copies.append((name, entry["version"], where))
            for child in (entry.get("dependencies") or {}):
                edges.append((name, child))
    else:  # lockfileVersion 1: nested `dependencies`
        def walk(table, parent):
            for name, entry in (table or {}).items():
                if not isinstance(entry, dict):
                    continue
                if "version" in entry:
                    copies.append((name, entry["version"], ("other", "") if parent else ("hoisted", "")))
                if parent:
                    edges.append((parent, name))
                for child in (entry.get("requires") or {}):
                    edges.append((name, child))
                walk(entry.get("dependencies"), name)
        walk(data.get("dependencies"), None)
    return {"kind": "npm", "copies": copies, "edges": edges}


def _yarn(text: str) -> dict | None:
    """yarn.lock, classic (`version "x"`) and berry (`version: x`, a YAML file with `__metadata`)."""
    copies: list[tuple[str, str, tuple]] = []
    edges: list[tuple[str, str]] = []
    name = None
    in_dependencies = False
    for line in text.splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        if not line.startswith(" "):
            header = line.rstrip(":").split(",")[0].strip().strip('"')
            name = header.rsplit("@", 1)[0] if "@" in header[1:] else header
            if name == "__metadata" or "@workspace:" in header:   # berry's own entries, not packages
                name = None
            in_dependencies = False
        elif line.startswith(("  version ", "  version:")) and name:
            copies.append((name, line.split(None, 1)[1].strip().strip('"'), ("hoisted", "")))
        elif line.startswith(("  dependencies:", "  optionalDependencies:")):
            in_dependencies = True
        elif line.startswith("    ") and in_dependencies and name:
            edges.append((name, line.strip().split(None, 1)[0].rstrip(":").strip('"')))
        elif line.startswith("  "):
            in_dependencies = False
    return {"kind": "yarn", "copies": copies, "edges": edges}


def _pnpm(text: str) -> dict:
    import yaml
    data = yaml.safe_load(text) or {}
    copies: list[tuple[str, str, tuple]] = []
    edges: list[tuple[str, str]] = []

    def direct(section, where):
        for kind in ("dependencies", "devDependencies", "optionalDependencies"):
            for name, value in ((section or {}).get(kind) or {}).items():
                version = _version(value.get("version") if isinstance(value, dict) else value)
                if version and not version.startswith(("link:", "file:", "workspace:")):
                    copies.append((name, version, where))

    direct(data, ("hoisted", ""))                                     # a single-project lock file (v5)
    for importer, section in (data.get("importers") or {}).items():
        folder = "" if importer in (".", "") else importer.strip("/")
        direct(section, ("hoisted", "") if not folder else ("project", folder))
    for key, entry in (data.get("packages") or {}).items():
        match = re.match(r"^/?((?:@[^/@]+/)?[^@/]+)[@/]([^()@]+)", key)
        if not match:
            continue
        name = match.group(1)
        copies.append((name, _version(match.group(2)), ("other", "")))
        for child in ((entry or {}).get("dependencies") or {}):
            edges.append((name, child))
    for key, entry in (data.get("snapshots") or {}).items():  # pnpm 9
        match = re.match(r"^((?:@[^/@]+/)?[^@/]+)@([^()@]+)", key)
        if match:
            for child in ((entry or {}).get("dependencies") or {}):
                edges.append((match.group(1), child))
    return {"kind": "pnpm", "copies": copies, "edges": edges}


def _read(path: Path) -> dict | None:
    """The parsed document of one lock file, cached by path and modification time; None when it cannot be read."""
    try:
        stat = path.stat()
    except OSError:
        return None
    stamp = (stat.st_mtime_ns, stat.st_size)
    key = str(path.resolve())
    cached = _PARSED.get(key)
    if cached is not None and cached[0] == stamp:
        return cached[1]
    try:
        text = path.read_text(encoding="utf-8-sig")
        if path.name in ("package-lock.json", "npm-shrinkwrap.json"):
            document = _package_lock(json.loads(text))
        elif path.name == "pnpm-lock.yaml":
            document = _pnpm(text)
        elif path.name == "yarn.lock":
            document = _yarn(text)
        else:
            document = None
    except (OSError, ValueError, ImportError, AttributeError, TypeError):
        document = None
    _PARSED[key] = (stamp, document)
    return document


def _view(document: dict, project: str) -> dict:
    """`document` as the project in `project` (relative to the lock file's folder, "" for the same folder) resolves it."""
    best: dict[str, tuple[int, str]] = {}
    for name, version, (kind, folder) in document["copies"]:
        if kind == "project":
            rank = OWN if folder == project else OTHER
        elif kind == "hoisted":
            rank = OWN if not project else HOISTED
        else:
            rank = OTHER
        if name not in best or rank < best[name][0]:
            best[name] = (rank, version)
    return {"installed": {name: version for name, (_rank, version) in best.items()},
            "edges": sorted(set(document["edges"]))}


def parse(path: Path, project: str = "") -> dict | None:
    """The lock file's installed versions and dependency edges, as the project `project` (relative to the lock file's
    folder) sees them, or None when it cannot be read."""
    document = _read(path)
    if document is None:
        return None
    return {"kind": document["kind"], "path": path.name, **_view(document, project.strip("/"))}


def installed_for(repo_root: Path, project_dir: str) -> dict | None:
    """parse() of the lock file that governs the project, with the path relative to the repository, or None."""
    found = find(repo_root, project_dir)
    if found is None:
        return None
    lock_folder = found.parent.relative_to(repo_root).as_posix()
    lock_folder = "" if lock_folder == "." else lock_folder
    project = project_dir.strip("/")
    result = parse(found, project[len(lock_folder) + 1:] if lock_folder else project)
    if result is not None:
        result["path"] = found.relative_to(repo_root).as_posix()
    return result
