"""What the npm pack's modules share: loading a sibling module, the database connection and the repository's npm projects,
and the small path and package-name helpers every hook needs.

A pack module is loaded by file path (importlib), never imported by package name, so a module loads this one with
`_pack.py`'s own two-line bootstrap and asks it for every other sibling through `load`. `load` keeps one copy of each
module per process, so a hook that uses `lockfile` and a module it loads that uses `lockfile` too share it.

Standard library only, apart from psycopg inside `connect`, which every step program already uses.
"""
import json
import posixpath
import re
import importlib.util
import sys
from pathlib import Path

PACK = Path(__file__).resolve().parent
# The folders no scan reads. analyzer/analyze.mjs keeps the same list (SKIP_DIRS); tests/test_analyzer.py holds them equal.
SKIP_DIRS = frozenset({".git", "node_modules", "dist", "build", "out", "coverage", ".next", ".turbo", ".cache"})
SOURCE_EXTENSIONS = (".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs")
_DRIVER_SUFFIX = re.compile(r"^(postgres(?:ql)?)\+[^:]+://")


def load(name: str):
    """The pack module `<name>.py`, loaded once per process."""
    key = f"npm_pack_{name}"
    module = sys.modules.get(key)
    if module is None:
        spec = importlib.util.spec_from_file_location(key, PACK / f"{name}.py")
        module = importlib.util.module_from_spec(spec)
        sys.modules[key] = module
        try:
            spec.loader.exec_module(module)
        except BaseException:
            del sys.modules[key]
            raise
    return module


# ---------- the database ----------


def connect(database_url: str):
    """A psycopg connection from the backend's SQLAlchemy URL (`postgresql+psycopg://` becomes `postgresql://`)."""
    import psycopg  # here, so the pure modules that use this one never need it

    return psycopg.connect(_DRIVER_SUFFIX.sub(r"\1://", database_url))


def repository(cur, repository_id: str, columns: str = "local_path") -> tuple:
    """The repository's `columns`, as a row. A repository that does not exist is an error."""
    cur.execute(f"SELECT {columns} FROM repositories WHERE id = %s", (repository_id,))
    row = cur.fetchone()
    if row is None:
        raise ValueError(f"repository {repository_id} not found")
    return row


def npm_projects(cur, repository_id: str) -> list[tuple[str, str]]:
    """(project id, package.json path) of the repository's npm projects, in path order."""
    cur.execute("SELECT id, relative_path FROM projects WHERE repository_id = %s AND tech_stack_id = 'npm' "
                "ORDER BY relative_path", (repository_id,))
    return [(str(project_id), path) for project_id, path in cur.fetchall()]


# ---------- paths, repository-relative with forward slashes ----------


def project_folder(relative: str) -> str:
    """The folder of a project's package.json, '' at the repository root."""
    return posixpath.dirname(relative)


def under(folder: str, path: str) -> bool:
    """Whether `path` is inside `folder` ('' holds everything)."""
    return not folder or path == folder or path.startswith(folder + "/")


def within(path: str, folder: str) -> str:
    """`path` relative to `folder`."""
    return path[len(folder) + 1:] if folder else path


def join(folder: str, relative: str) -> str:
    """`relative` resolved against `folder`, normalised."""
    return posixpath.normpath(posixpath.join(folder, relative))


def owner(path: str, projects: list[tuple[str, str]]) -> tuple[str, str] | None:
    """(project id, package.json path) of the deepest project whose folder holds `path`, or None."""
    best, depth = None, -1
    for project_id, relative in projects:
        folder = project_folder(relative)
        if not under(folder, path):
            continue
        d = folder.count("/") + 1 if folder else 0
        if d > depth:
            best, depth = (project_id, relative), d
    return best


# ---------- packages ----------


def package_name(specifier: str) -> str | None:
    """`react-dom/client` → `react-dom`; `@reduxjs/toolkit/query` → `@reduxjs/toolkit`; None for a relative or absolute path."""
    if not specifier or specifier.startswith((".", "/")):
        return None
    parts = specifier.split("/")
    return "/".join(parts[:2]) if specifier.startswith("@") and len(parts) > 1 else parts[0]


def read_json(path: Path) -> dict | None:
    """A JSON object from `path`, or None when the file is missing, unreadable or not an object."""
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


_DEPRECATED: dict | None = None


def deprecated_packages() -> dict:
    """{package: {reason, replacement}} from deprecated-packages.json, read once."""
    global _DEPRECATED
    if _DEPRECATED is None:
        _DEPRECATED = json.loads((PACK / "deprecated-packages.json").read_text(encoding="utf-8-sig"))["packages"]
    return _DEPRECATED
