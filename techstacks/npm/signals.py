"""The npm tech stack's signals, in the shape of `fingerprint_signals` rows.

Two sources, both read-only against the repository:

- the facts a project's `package.json` and `web.config` state (NpmProjectExtractor): the build tool, the React version,
  JavaScript or TypeScript, deprecated packages, IIS hosting of the single-page application;
- the code constructs the TypeScript analyzer found (ReactCodeExtractor, `analyzer.py`), each file's signals going to the
  project that owns the file.

The signals are the ones declared in backend/app/seed/data/anticipated_signals.yaml; each one's category and type come
from there. A row is one (project, signal, file, value); repeats are counted and their evidence is capped at 20, like
the other extractors' rows (docs/21-APPLICATION-FINGERPRINTING.md Part E).

Pure: no database, no network. The step that runs it (and writes the rows) is separate.
"""
import importlib.util
import re
import sys
from pathlib import Path

_PACK = importlib.util.spec_from_file_location("npm_pack__pack", Path(__file__).with_name("_pack.py"))
pack = sys.modules.setdefault(_PACK.name, importlib.util.module_from_spec(_PACK))
if not hasattr(pack, "load"):
    _PACK.loader.exec_module(pack)

EVIDENCE_CAP = 20
NPM_PROJECT_EXTRACTOR = "NpmProjectExtractor"
REACT_CODE_EXTRACTOR = "ReactCodeExtractor"

# signal -> (category, type, source_type, confidence). Category and type are the registry's
# (anticipated_signals.yaml); tests/test_signals.py holds the two equal, so neither can drift. They are kept here, not
# read from the backend's seed file at run time, so the pack stays a self-contained step program.
SPEC = {
    "REACT_CLASS_COMPONENT": ("SOURCE_CONSTRUCT", "BASE_CLASS", "SOURCE_CODE", 0.95),
    "REACT_LEGACY_LIFECYCLE": ("SOURCE_CONSTRUCT", "API_INVOCATION", "SOURCE_CODE", 0.95),
    "REACT_ENZYME_IMPORT": ("SOURCE_CONSTRUCT", "NAMESPACE", "SOURCE_CODE", 0.95),
    "REACT_REDUX_CREATE_STORE": ("SOURCE_CONSTRUCT", "API_INVOCATION", "SOURCE_CODE", 0.90),
    "REACT_CRA_SCRIPTS": ("PACKAGE_DEPENDENCY", "PACKAGE", "PACKAGE_REFERENCE", 1.00),
    "REACT_VERSION": ("FRAMEWORK_REFERENCE", "PACKAGE", "PACKAGE_REFERENCE", 1.00),
    "REACT_JAVASCRIPT_PROJECT": ("PROJECT_METADATA", "FILE_PRESENCE", "PROJECT_FILE", 1.00),
    "REACT_NPM_PACKAGE_DEPRECATED": ("PACKAGE_DEPENDENCY", "PACKAGE", "PACKAGE_REFERENCE", 1.00),
    "REACT_SPA_IIS_HOSTING": ("HOSTING_INDICATOR", "CONFIG_ELEMENT", "CONFIGURATION", 0.90),
    # Only for a repository that moves from Windows to Linux hosting (repositories.current/target_hosting_os).
    "REACT_LINUX_DEPLOYMENT": ("HOSTING_INDICATOR", "FILE_PRESENCE", "PROJECT_FILE", 1.00),
    # Every npm project, React or not: which lock file governs it, and the Node version it asks for.
    "REACT_PACKAGE_MANAGER": ("PROJECT_METADATA", "FILE_PRESENCE", "PROJECT_FILE", 1.00),
    "REACT_NODE_ENGINE": ("PROJECT_METADATA", "LITERAL", "PROJECT_FILE", 1.00),
}
CODE_SIGNALS = frozenset({"REACT_CLASS_COMPONENT", "REACT_LEGACY_LIFECYCLE", "REACT_ENZYME_IMPORT",
                          "REACT_REDUX_CREATE_STORE"})
_REWRITE = re.compile(r"<\s*rewrite\b", re.IGNORECASE)


def _dockerfile(repo_root: Path, folder: str) -> str | None:
    """The project's own Dockerfile (Dockerfile, Dockerfile.prod, app.dockerfile) or, failing that, the repository's."""
    for base in ([folder] if folder else []) + [""]:
        directory = repo_root / base if base else repo_root
        if directory.is_dir():
            for entry in sorted(directory.iterdir(), key=lambda e: e.name):
                name = entry.name.lower()
                if entry.is_file() and (name.startswith("dockerfile") or name.endswith(".dockerfile")):
                    return f"{base}/{entry.name}".lstrip("/")
    return None


def _package_manager(repo_root: Path, folder: str) -> tuple[str, str] | None:
    """(package manager, repository-relative lock file) of the lock file that governs the project folder, or None."""
    lockfile = pack.load("lockfile")
    found = lockfile.find(repo_root, folder)
    if found is None:
        return None
    return lockfile.MANAGER_OF[found.name], found.relative_to(repo_root).as_posix()


def _node_engine(repo_root: Path, folder: str, package_json: str) -> tuple[str, str] | None:
    """(Node version asked for, repository-relative file that says so): `engines.node` of the project's package.json,
    else the first line of a .nvmrc or .node-version in the project folder or at the repository root."""
    engines = (pack.read_json(repo_root / package_json) or {}).get("engines")
    node = engines.get("node") if isinstance(engines, dict) else None
    if isinstance(node, str) and node.strip():
        return node.strip(), package_json
    for base in dict.fromkeys([folder, ""]):
        for name in (".nvmrc", ".node-version"):
            relative = f"{base}/{name}".lstrip("/")
            try:
                lines = (repo_root / relative).read_text(encoding="utf-8-sig").strip().splitlines()
            except OSError:
                continue
            if lines and lines[0].strip():
                return lines[0].strip().removeprefix("v"), relative
    return None


deprecated_packages = pack.deprecated_packages


def _row(project: str, name: str, source_path: str, value: str | None, evidence: list[dict]) -> dict:
    category, type_, source_type, confidence = SPEC[name]
    return {
        "project": project, "signal_name": name, "signal_category": category, "signal_type": type_, "value": value,
        "source_type": source_type, "source_path": source_path, "evidence_kind": "FILE", "occurrence_count": 1,
        "evidence": evidence,
        "extractor": REACT_CODE_EXTRACTOR if name in CODE_SIGNALS else NPM_PROJECT_EXTRACTOR,
        "extraction_confidence": confidence,
    }


def _line_of(path: Path, pattern: re.Pattern) -> int | None:
    try:
        for number, line in enumerate(path.read_text(encoding="utf-8-sig", errors="replace").splitlines(), start=1):
            if pattern.search(line):
                return number
    except OSError:
        return None
    return None


def project_facts(repo_root: Path, project: dict, deprecated: dict | None = None, to_linux: bool = False) -> list[dict]:
    """The signals one project's package.json and web.config state. `project` is the pack's parse() result.

    `to_linux`: the repository moves from Windows to Linux hosting, so a React project also says whether it has a
    Dockerfile (`dockerfile-present`, which must work with nginx) or not (`dockerfile-missing`, which must be created)."""
    deprecated = deprecated if deprecated is not None else deprecated_packages()
    path = project["relative_path"]
    folder = pack.project_folder(path)
    rows = []
    by_name = {p["package_name"]: p for p in project["packages"] if p["declaration_source"] != "devDependencies"}
    everything = {p["package_name"]: p for p in project["packages"]}
    manager = _package_manager(repo_root, folder)
    if manager is not None:
        rows.append(_row(path, "REACT_PACKAGE_MANAGER", manager[1], manager[0], []))
    node = _node_engine(repo_root, folder, path)
    if node is not None:
        rows.append(_row(path, "REACT_NODE_ENGINE", node[1], node[0], []))
    if "react-scripts" in everything:
        rows.append(_row(path, "REACT_CRA_SCRIPTS", path, everything["react-scripts"]["version_raw"], []))
    if project.get("framework") == "react":
        rows.append(_row(path, "REACT_VERSION", path, by_name["react"]["version_raw"], []))
        if project.get("language") == "javascript":
            rows.append(_row(path, "REACT_JAVASCRIPT_PROJECT", path, "javascript", []))
    for name in sorted(everything):
        if name in deprecated:
            rows.append(_row(path, "REACT_NPM_PACKAGE_DEPRECATED", path, name, []))
    if to_linux and project.get("framework") == "react":
        found = _dockerfile(repo_root, folder)
        rows.append(_row(path, "REACT_LINUX_DEPLOYMENT", found or path,
                         "dockerfile-present" if found else "dockerfile-missing", []))
    if project.get("framework") == "react":
        for candidate in (f"{folder}/web.config".lstrip("/"), f"{folder}/public/web.config".lstrip("/")):
            config = repo_root / candidate
            if config.is_file():
                line = _line_of(config, _REWRITE)
                if line is not None:
                    rows.append(_row(path, "REACT_SPA_IIS_HOSTING", candidate, "iis-web-config",
                                     [{"lineStart": line, "lineEnd": line}]))
    return rows


def code_signals(analyzer_result: dict, project_paths: list[str]) -> list[dict]:
    """The analyzer's findings, each assigned to the project that owns its file; a file under no package.json owns
    nothing and is left out."""
    projects = [(p, p) for p in project_paths]
    rows = []
    for found in analyzer_result.get("signals", []):
        owner = pack.owner(found["source_path"], projects)
        if owner is None or found["signal_name"] not in CODE_SIGNALS:
            continue
        rows.append(_row(owner[1], found["signal_name"], found["source_path"], found.get("value"),
                         [{"lineStart": found["line_start"], "lineEnd": found["line_end"]}]))
    return rows


def aggregate(rows: list[dict]) -> list[dict]:
    """One row per (project, signal, file, value): repeats are counted, evidence merged and capped. Sorted, so the same
    repository always gives the same rows."""
    merged: dict[tuple, dict] = {}
    for row in rows:
        key = (row["project"], row["signal_name"], row["source_path"], row["value"])
        if key in merged:
            merged[key]["occurrence_count"] += 1
            merged[key]["evidence"] = (merged[key]["evidence"] + row["evidence"])[:EVIDENCE_CAP]
        else:
            merged[key] = {**row, "evidence": list(row["evidence"][:EVIDENCE_CAP])}
    return [merged[k] for k in sorted(merged, key=lambda k: tuple("" if part is None else str(part) for part in k))]


def collect(repo_root: Path, projects: list[dict], analyzer_result: dict | None = None, to_linux: bool = False) -> list[dict]:
    """Every npm signal row of a repository: the projects' facts, plus the analyzer's code signals when it ran."""
    deprecated = deprecated_packages()
    rows = []
    for project in projects:
        if project.get("parse_status") == "failed":
            continue
        rows.extend(project_facts(repo_root, project, deprecated, to_linux))
    if analyzer_result is not None:
        rows.extend(code_signals(analyzer_result, [p["relative_path"] for p in projects]))
    return aggregate(rows)
