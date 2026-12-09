"""The npm tech stack's test coverage, written to the database: a React repository's test files, which source files they
test, each source file's bucket, coverage from an existing report, and CI maturity. The Tests tab reads it through the same
API as a .NET repository's (backend/app/routers/test_coverage.py). 32-TEST-COVERAGE-ASSESSMENT.md, "React (npm)".

Called by the test-coverage-assessment step's dispatcher (steps/step-003-fingerprinting/dispatch.py, `--hook tests`) after
the .NET program has run, and only when this stack is switched on and the repository has npm projects. The .NET program has
just replaced the repository's rows with none (it finds no .NET project), and written its CI maturity and a coverage_scans
row; this hook replaces the rows, adds the npm facts to the CI maturity, and adds its own coverage_scans row, which the API
reads as the latest.

Phase 1 only, as for .NET: no test is executed and no LLM is asked. Everything is read from the code (analyzer/analyze.mjs,
the TypeScript compiler API), package.json, the pipeline files and any coverage report already in the repository.

- **A test file** is a file named or placed as a test (`*.test.js`, `*.spec.tsx`, `*.cy.js`, under `__tests__/`, `e2e/`,
  `cypress/`, `test/` or `tests/`) that declares at least one test (`it`, `test`). It stands where .NET has a test class:
  named by its first top-level `describe`, or by its file name. A file placed as a test with no test in it is a helper,
  neither a test nor a source file.
- **Its type** comes from evidence, never a guess: Cypress, Playwright or Puppeteer, or an `e2e/` or `cypress/` path, is
  functional; a name or folder saying integration, supertest, or a URL to a host that is not local is integration; a file
  run by a unit runner (Jest, Vitest, Mocha, Jasmine) with none of those is unit, and a component renderer (React Testing
  Library, Enzyme, react-test-renderer) or a mocked module supports it. Strong evidence that disagrees is unclassified.
- **A source file** is a JS or TS file of the project that is not a test, a test helper, a story or tooling: under `src/`
  when the project has one, otherwise every file but config files and the `scripts/`, `config/`, `mock/`, `public/` and
  test folders.
- **Mapping.** A test file that imports a source file (a relative path, or one under the project's jsconfig or tsconfig
  `baseUrl`) tests it, at 0.90; one it only mocks (`jest.mock`, `vi.mock`) it does not. A name that matches as well
  (`todos.test.js`, `todos.js`) adds 0.05; a matching name alone maps at 0.30. Stored as `type_reference` with the import
  as evidence: the module is what a JavaScript test references.
- **Buckets.** A file declaring a function, a component, a class method or an object's function has testable logic; one
  of constants, styles or re-exports does not.
- **Coverage** comes from an lcov report (`lcov.info`) or Istanbul's `coverage-final.json`, as Jest, Vitest and nyc write
  them, anywhere in the project but node_modules. Without one every figure is not measured, with the reason; never 0%.
- **CI maturity** adds npm's facts (`npm test`, `jest`, `vitest`, `--coverage`, a coverage threshold) to the .NET
  scanner's, on the same pipeline files, comment lines skipped. A pipeline running an npm script is read through the
  script it runs.

Reads the repository folder, writes the database. Standard library plus psycopg, which every step program already uses.
"""
import datetime
import hashlib
import importlib.util
import json
import os
import posixpath
import re
import sys
from pathlib import Path

from psycopg.types.json import Jsonb

_PACK = importlib.util.spec_from_file_location("npm_pack__pack", Path(__file__).with_name("_pack.py"))
pack = sys.modules.setdefault(_PACK.name, importlib.util.module_from_spec(_PACK))
if not hasattr(pack, "load"):
    _PACK.loader.exec_module(pack)

SCANNER_VERSION = "npm-1.0.0"

TYPES = ("unit", "integration", "functional", "smoke", "unclassified")
BUCKETS = ("has_tests", "missing_tests", "no_testable_logic")
EXTENSIONS = pack.SOURCE_EXTENSIONS
RESOLVE_SUFFIXES = ("",) + EXTENSIONS + tuple(f"/index{e}" for e in EXTENSIONS)
# The report search looks inside coverage/ (where Jest, Vitest and nyc write their reports); nothing else does.
REPORT_SKIP_DIRS = pack.SKIP_DIRS - {"coverage"}

TEST_NAME = re.compile(r"\.(test|spec|cy|e2e)\.[cm]?[jt]sx?$", re.IGNORECASE)
TEST_DIRS = {"__tests__", "__mocks__", "test", "tests", "e2e", "cypress", "spec", "specs", "playwright"}
HELPER_NAME = re.compile(r"^(setupTests|setupProxy|jest\.setup|vitest\.setup|test-utils|testUtils|test-setup)\.", re.IGNORECASE)
TOOLING_DIRS = {"scripts", "config", "mock", "mocks", "tools", "public", ".storybook", "coverage"}
TOOLING_NAME = re.compile(r"(^\.|\.config\.|^(webpack|babel|rollup|vite|gulpfile|gruntfile|karma|jest|vitest|craco|postcss|"
                          r"tailwind|eslint|prettier|commitlint|lint-staged)\b)", re.IGNORECASE)
STORY_NAME = re.compile(r"\.stories\.[cm]?[jt]sx?$", re.IGNORECASE)

UNIT_RUNNERS = ("jest", "vitest", "mocha", "jasmine", "ava", "karma", "react-scripts")
FUNCTIONAL_LIBRARIES = ("cypress", "@playwright/test", "playwright", "puppeteer", "webdriverio", "selenium-webdriver",
                        "@wdio/globals", "testcafe", "nightwatch")
RENDERERS = ("@testing-library/react", "@testing-library/react-native", "@testing-library/preact", "enzyme",
             "react-test-renderer", "@testing-library/vue")
MOCK_LIBRARIES = ("msw", "nock", "fetch-mock", "jest-fetch-mock", "axios-mock-adapter", "sinon")
INFRASTRUCTURE_LIBRARIES = ("supertest", "testcontainers", "@testcontainers/postgresql", "mongodb-memory-server")
LOCAL_HOST = re.compile(r"^https?://(localhost|127\.0\.0\.1|\[::1\]|0\.0\.0\.0|[^/:]*\.(example|test|localhost|invalid)"
                        r"|example\.(com|org|net))([:/]|$)", re.IGNORECASE)

NO_REPORT_REASON = ("not measured — no coverage report in the repository (Jest, Vitest and nyc write coverage/lcov.info), "
                    "and test execution is not enabled")
NO_UNIT_REPORT_REASON = "not measured — no unit coverage report, and test execution is not enabled"
INTEGRATION_REASON = ("not measured — integration tests are not executed during discovery, and no integration coverage "
                      "report exists")
NOT_IN_REPORT_REASON = "not measured — this file is in no coverage report"
NOTHING_TO_TEST_REASON = "not measured — no testable logic"

# CI maturity, line-level as the .NET scanner's (CiMaturityScanner.cs), for what an npm pipeline runs.
CI_RULES = (
    ("runs_tests", re.compile(r"(?i)\b(npm|pnpm|yarn)\s+(run\s+)?test\b|\bnpx\s+(jest|vitest|mocha|cypress|playwright)\b"
                              r"|(^|[\s/\\])(jest|vitest|mocha)(\s|$)|\bcypress\s+run\b|\bplaywright\s+test\b")),
    ("collects_coverage", re.compile(r"(?i)--coverage\b|--collectCoverage\b|\bnyc\b|\bc8\s|\bcoverage/lcov|\bcoverage-final\.json")),
    ("enforces_coverage_gate", re.compile(r"(?i)--coverageThreshold\b|--coverage\.thresholds|\bcheck-coverage\b")),
)
SCRIPT_RUN = re.compile(r"(?i)\b(?:npm|pnpm)\s+(?:run(?:-script)?\s+)?([\w:.-]+)|\byarn\s+(?:run\s+)?([\w:.-]+)")
SCRIPT_TEST = re.compile(r"(?i)(^|[\s/\\&;])(jest|vitest|mocha|jasmine|ava|karma|react-scripts\s+test|cypress\s+run|"
                         r"playwright\s+test)\b")
SCRIPT_COVERAGE = re.compile(r"(?i)--coverage\b|\bnyc\b|\bc8\b|--collectCoverage\b")
NPM_BUILTINS = {"install", "ci", "i", "add", "audit", "publish", "pack", "config", "cache", "exec", "init", "link", "ls",
                "outdated", "prune", "rebuild", "uninstall", "update", "version", "view", "set", "use", "x", "dlx"}


project_folder, within, owner = pack.project_folder, pack.within, pack.owner


def placed_as_test(path_in_project: str) -> bool:
    parts = path_in_project.split("/")
    return bool(TEST_NAME.search(parts[-1])) or any(p.lower() in TEST_DIRS for p in parts[:-1])


def file_kind(path_in_project: str, module: dict, has_src: bool) -> str:
    """'test', 'helper' (placed as a test, no test in it), 'source' or 'other' (tooling, stories, outside src/)."""
    name = path_in_project.rsplit("/", 1)[-1]
    if placed_as_test(path_in_project) or HELPER_NAME.match(name):
        return "test" if module.get("tests") and not HELPER_NAME.match(name) else "helper"
    if STORY_NAME.search(name):
        return "other"
    if has_src:
        return "source" if path_in_project.startswith("src/") else "other"
    parts = path_in_project.split("/")
    if len(parts) > 1 and parts[0].lower() in TOOLING_DIRS:
        return "other"
    if len(parts) == 1 and TOOLING_NAME.search(name):
        return "other"
    return "source"


def resolve(specifier: str, from_path: str, known: set[str], base_url: str | None = None) -> str | None:
    """The repository path a module specifier names, among `known`: relative to the importing file, or under the project's
    `baseUrl` (a repository-relative folder). None for a package or a path that names no known file."""
    candidates = []
    if specifier.startswith("./") or specifier.startswith("../") or specifier in (".", ".."):
        candidates.append(posixpath.normpath(posixpath.join(posixpath.dirname(from_path), specifier)))
    elif base_url is not None and not specifier.startswith("/"):
        candidates.append(pack.join(base_url, specifier))
    for base in candidates:
        if base.startswith("../"):
            continue
        for suffix in RESOLVE_SUFFIXES:
            if base + suffix in known:
                return base + suffix
    return None


def _stem(path: str) -> str:
    name = path.rsplit("/", 1)[-1]
    name = re.sub(r"\.[cm]?[jt]sx?$", "", name, flags=re.IGNORECASE)
    return re.sub(r"\.(test|spec|cy|e2e|unit|integration)$", "", name, flags=re.IGNORECASE).lower()


def _packages(module: dict) -> set[str]:
    """The packages a file imports or requires: `@scope/name` or `name`, without a subpath."""
    return {name for item in module.get("imports") or [] if (name := pack.package_name(item["specifier"]))}


def classify(path_in_project: str, module: dict, runners: list[str]) -> tuple[str, str, list[dict]]:
    """(test type, reason, evidence) of one test file. Evidence is {kind, value, indicates, strength}, as .NET's."""
    evidence = []
    lowered = path_in_project.lower()
    parts = lowered.split("/")
    name = parts[-1]
    imported = _packages(module)

    def add(kind, value, indicates, strength):
        evidence.append({"kind": kind, "value": value, "indicates": indicates, "strength": strength})

    if any(p in ("e2e", "cypress", "playwright") for p in parts[:-1]) or re.search(r"\.(cy|e2e)\.", name):
        add("file_name", path_in_project, "functional", "strong")
    if any("integration" in p for p in parts):
        add("file_name", path_in_project, "integration", "strong")
    if re.search(r"(^|[./])unit([./]|$)", lowered):
        add("file_name", path_in_project, "unit", "strong")
    for library in sorted(imported & set(FUNCTIONAL_LIBRARIES)):
        add("test_library", library, "functional", "strong")
    for library in sorted(imported & set(INFRASTRUCTURE_LIBRARIES)):
        add("infrastructure", library, "integration", "indicative")
    for url in module.get("urls") or []:
        if not LOCAL_HOST.match(url):
            add("service_url", url, "integration", "indicative")
    for library in sorted(imported & set(RENDERERS)):
        add("test_library", library, "unit", "supporting")
    for library in sorted(imported & set(MOCK_LIBRARIES)):
        add("mocking", library, "unit", "supporting")
    if module.get("mocks"):
        add("mocking", ", ".join(sorted({m["specifier"] for m in module["mocks"]})), "unit", "supporting")
    unit_runners = [r for r in runners if r in UNIT_RUNNERS]
    if unit_runners:
        add("test_runner", unit_runners[0], "unit", "supporting")

    strong = sorted({e["indicates"] for e in evidence if e["strength"] == "strong"})
    indicative = sorted({e["indicates"] for e in evidence if e["strength"] == "indicative"})
    supporting = sorted({e["indicates"] for e in evidence if e["strength"] == "supporting"})
    describe = lambda which: "; ".join(f"{e['kind'].replace('_', ' ')} {e['value']}" for e in evidence  # noqa: E731
                                       if e["strength"] == which)
    if len(strong) > 1:
        return "unclassified", f"strong evidence disagrees: {describe('strong')}", evidence
    if strong:
        if strong[0] == "unit" and indicative:
            return "unclassified", f"declared unit, but uses infrastructure: {describe('indicative')}", evidence
        return strong[0], describe("strong"), evidence
    if indicative:
        return indicative[0], describe("indicative"), evidence
    if supporting:
        return "unit", describe("supporting"), evidence
    return "unclassified", "no evidence: no unit runner in package.json and nothing in the file names a kind", evidence


# ---------- coverage reports ----------


def parse_lcov(text: str) -> dict[str, dict]:
    """{report path: {"lines": {line: hits}, "branches": {key: taken}}} from an lcov tracefile."""
    files, current = {}, None
    for raw in text.splitlines():
        line = raw.strip()
        if line.startswith("SF:"):
            current = files.setdefault(line[3:].strip(), {"lines": {}, "branches": {}})
        elif current is None:
            continue
        elif line.startswith("DA:"):
            fields = line[3:].split(",")
            if len(fields) >= 2 and fields[0].strip().isdigit():
                hits = int(fields[1]) if fields[1].strip().lstrip("-").isdigit() else 0
                n = int(fields[0])
                current["lines"][n] = max(current["lines"].get(n, 0), hits)
        elif line.startswith("BRDA:"):
            fields = line[5:].split(",")
            if len(fields) >= 4:
                key = ",".join(fields[:3])
                taken = 0 if fields[3].strip() == "-" else int(fields[3]) if fields[3].strip().isdigit() else 0
                current["branches"][key] = max(current["branches"].get(key, 0), taken)
        elif line == "end_of_record":
            current = None
    return files


def parse_istanbul(text: str) -> dict[str, dict]:
    """The same from Istanbul's coverage-final.json: a line is covered when a statement starting on it ran."""
    files = {}
    for key, entry in (json.loads(text) or {}).items():
        if not isinstance(entry, dict):
            continue
        lines, branches = {}, {}
        for sid, loc in (entry.get("statementMap") or {}).items():
            n = ((loc or {}).get("start") or {}).get("line")
            if isinstance(n, int):
                lines[n] = max(lines.get(n, 0), int((entry.get("s") or {}).get(sid, 0) or 0))
        for bid, counts in (entry.get("b") or {}).items():
            for i, count in enumerate(counts or []):
                branches[f"{bid},{i}"] = int(count or 0)
        files[entry.get("path") or key] = {"lines": lines, "branches": branches}
    return files


def by_file_name(paths) -> dict[str, list[str]]:
    """{file name: the paths with that name}: what match_report_path looks a report's path up in."""
    index: dict[str, list[str]] = {}
    for path in paths:
        index.setdefault(posixpath.basename(path), []).append(path)
    return index


def match_report_path(report_path: str, report_folder: str, known: set[str],
                      names: dict[str, list[str]] | None = None) -> str | None:
    """The repository path a report's file path names: joined to the report's own project folder, else the longest known
    path it ends with. None when no path, or more than one, fits. `names` is by_file_name(known), when the caller
    matches many paths against the same files."""
    normal = report_path.replace("\\", "/")
    if not re.match(r"^([a-zA-Z]:)?/", normal):
        joined = pack.join(report_folder, normal)
        if joined in known:
            return joined
    candidates = (names if names is not None else by_file_name(known)).get(posixpath.basename(normal), [])
    fitting = [p for p in candidates if normal == p or normal.endswith("/" + p)]
    if not fitting:
        return None
    longest = max(len(p) for p in fitting)
    best = [p for p in fitting if len(p) == longest]
    return best[0] if len(best) == 1 else None


def _merge(into: dict, data: dict) -> None:
    for n, hits in data["lines"].items():
        into["lines"][n] = max(into["lines"].get(n, 0), hits)
    for k, taken in data["branches"].items():
        into["branches"][k] = max(into["branches"].get(k, 0), taken)


def _pct(covered: int, total: int) -> float | None:
    return round(100.0 * covered / total, 1) if total else None


def figures(data: dict | None) -> tuple[float | None, float | None, int, int]:
    """(line %, branch %, covered lines, instrumented lines)."""
    if not data:
        return None, None, 0, 0
    total = len(data["lines"])
    covered = sum(1 for hits in data["lines"].values() if hits > 0)
    branches = len(data["branches"])
    taken = sum(1 for t in data["branches"].values() if t > 0)
    return _pct(covered, total), _pct(taken, branches), covered, total


# ---------- the whole result ----------


def build(projects: list[tuple[str, str]], packages: dict[str, dict], modules: list[dict],
          reports: list[dict] | None = None, base_urls: dict[str, str | None] | None = None) -> dict:
    """Everything the step stores, from the analyzer's modules: {"test_classes", "mappings", "source_files", "result",
    "unplaced"}. `packages` maps each project's package.json path to its parsed content; `reports` are
    {"path", "format", "files": {report path: data}}, each found in a project's folder; `base_urls` maps a package.json path
    to its jsconfig or tsconfig baseUrl as a repository path."""
    reports = reports or []
    base_urls = base_urls or {}
    by_path = {m["source_path"]: m for m in modules}
    kinds: dict[str, tuple[str, str, str]] = {}  # path -> (kind, project id, package.json path)
    placed = {path: owner(path, projects) for path in by_path}
    unplaced = sum(1 for p in placed.values() if p is None)
    # A project with a src/ folder keeps its source there; anything else in it is tooling.
    src_projects = {p[1] for path, p in placed.items() if p and within(path, project_folder(p[1])).startswith("src/")}
    for path, module in sorted(by_path.items()):
        if placed[path] is None:
            continue
        project_id, relative = placed[path]
        kinds[path] = (file_kind(within(path, project_folder(relative)), module, relative in src_projects), project_id, relative)
    sources = {p for p, (k, _, _) in kinds.items() if k == "source"}

    def runners_of(relative: str) -> list[str]:
        package = packages.get(relative) or {}
        names = {**(package.get("dependencies") or {}), **(package.get("devDependencies") or {})}
        return [r for r in UNIT_RUNNERS + FUNCTIONAL_LIBRARIES if r in names]

    # Test files and their type.
    test_classes = []
    for path, (kind, project_id, relative) in sorted(kinds.items()):
        if kind != "test":
            continue
        module = by_path[path]
        test_type, reason, evidence = classify(within(path, project_folder(relative)), module, runners_of(relative))
        top = [s for s in module.get("suites") or [] if s.get("depth", 0) == 0]
        test_classes.append({
            "project_id": project_id, "project_path": relative, "file_path": path,
            "class_name": top[0]["name"] if top else path.rsplit("/", 1)[-1],
            "line_start": top[0]["line_start"] if top else 1, "test_type": test_type, "classification_reason": reason,
            "evidence": evidence, "test_count": len(module["tests"]),
            "test_names": sorted({t["name"] for t in module["tests"]}),
        })

    # Mapping: what each test file imports, less what it mocks; then names.
    mappings = {}
    named_by_stem: dict[tuple[str, str], list[str]] = {}            # (package.json path, stem) -> source files
    for source in sorted(sources):
        named_by_stem.setdefault((kinds[source][2], _stem(source)), []).append(source)
    for test in test_classes:
        module = by_path[test["file_path"]]
        base = base_urls.get(test["project_path"])
        mocked = {resolve(m["specifier"], test["file_path"], sources, base) for m in module.get("mocks") or []} - {None}
        for item in module.get("imports") or []:
            target = resolve(item["specifier"], test["file_path"], sources, base)
            if target is None or target in mocked or kinds[target][2] != test["project_path"]:
                continue
            entry = mappings.setdefault((target, test["file_path"]), {"evidence": [], "import": False, "naming": False})
            entry["import"] = True
            entry["evidence"].append(f"imports {item['specifier']} (line {item['line_start']})")
        named = named_by_stem.get((test["project_path"], _stem(test["file_path"])), [])
        for target in named:
            if target in mocked:
                continue
            if (target, test["file_path"]) not in mappings and len(named) > 1:
                continue  # a name alone that fits several files says nothing about which
            entry = mappings.setdefault((target, test["file_path"]), {"evidence": [], "import": False, "naming": False})
            entry["naming"] = True
            entry["evidence"].append(f"named after it: {test['file_path'].rsplit('/', 1)[-1]}")
    tests_by_file = {t["file_path"]: t for t in test_classes}
    mapping_rows = []
    for (source, test_file), entry in sorted(mappings.items()):
        test = tests_by_file[test_file]
        method = ("type_reference+naming" if entry["import"] and entry["naming"]
                  else "type_reference" if entry["import"] else "naming_only")
        mapping_rows.append({
            "source_file": source, "production_type": source.rsplit("/", 1)[-1].rsplit(".", 1)[0],
            "test_file": test_file, "test_class": test["class_name"], "test_type": test["test_type"],
            "test_methods": test["test_names"], "method": method,
            "confidence": {"type_reference+naming": 0.95, "type_reference": 0.90, "naming_only": 0.30}[method],
            "evidence": entry["evidence"],
        })

    # Coverage: each report's files matched to the repository's, by attribution.
    test_types_by_project: dict[str, set[str]] = {}
    for test in test_classes:
        test_types_by_project.setdefault(test["project_path"], set()).add(test["test_type"])
    report_entries, combined, unit, integration = [], {}, {}, {}
    source_names = by_file_name(sources)
    for report in reports:
        folder = posixpath.dirname(report["path"])
        placed = owner(report["path"], projects)
        project_rel = placed[1] if placed else None
        lowered = report["path"].lower()
        if "integration" in lowered or "e2e" in lowered:
            attribution, why = "integration", "its path names integration"
        elif "unit" in lowered.split("/"):
            attribution, why = "unit", "its path names unit"
        elif project_rel and test_types_by_project.get(project_rel) == {"unit"}:
            attribution, why = "unit", "every test file of its project is unit"
        elif project_rel and test_types_by_project.get(project_rel) == {"integration"}:
            attribution, why = "integration", "every test file of its project is integration"
        else:
            attribution, why = "unattributed", "its project's test files are of more than one kind, or none"
        matched, unmatched = 0, []
        project_dir = project_folder(project_rel) if project_rel else ""
        for report_path, data in sorted(report["files"].items()):
            target = (match_report_path(report_path, project_dir, sources, source_names)
                      or match_report_path(report_path, folder, sources, source_names))
            if target is None:
                unmatched.append(report_path)
                continue
            matched += 1
            for bucket_map in [combined] + ([unit] if attribution == "unit" else [integration] if attribution == "integration" else []):
                _merge(bucket_map.setdefault(target, {"lines": {}, "branches": {}}), data)
        report_entries.append({"path": report["path"], "format": report["format"], "attribution": attribution,
                               "attributionReason": why, "filesInReport": len(report["files"]), "filesMatched": matched,
                               "unmatchedPaths": unmatched})
    has_unit_report = any(r["attribution"] == "unit" for r in report_entries)
    has_integration_report = any(r["attribution"] == "integration" for r in report_entries)

    # Buckets and per-file figures.
    mapped = {}
    for row in mapping_rows:
        mapped.setdefault(row["source_file"], []).append(row)
    source_rows = []
    for path in sorted(sources):
        _, project_id, relative = kinds[path]
        logic = int(by_path[path].get("logic_members") or 0)
        links = mapped.get(path, [])
        bucket = "no_testable_logic" if logic == 0 else "has_tests" if links else "missing_tests"
        line_pct, branch_pct, _, _ = figures(combined.get(path))
        unit_pct, _, _, _ = figures(unit.get(path))
        integration_pct, _, _, _ = figures(integration.get(path))
        source_rows.append({
            "project_id": project_id, "project_path": relative, "file_path": path, "bucket": bucket,
            "testable_members": logic, "test_files": sorted({l["test_file"] for l in links}),
            "test_types": sorted({l["test_type"] for l in links}),
            "coverage_source": "existing_report" if line_pct is not None else "not_measured",
            "line_pct": line_pct, "branch_pct": branch_pct if line_pct is not None else None,
            "not_measured_reason": None if line_pct is not None else NOTHING_TO_TEST_REASON if bucket == "no_testable_logic"
            else NO_REPORT_REASON if not reports else NOT_IN_REPORT_REASON,
            "unit_line_pct": unit_pct,
            "unit_not_measured_reason": None if unit_pct is not None else NOT_IN_REPORT_REASON if has_unit_report else NO_UNIT_REPORT_REASON,
            "integration_line_pct": integration_pct,
            "integration_not_measured_reason": None if integration_pct is not None
            else NOT_IN_REPORT_REASON if has_integration_report else INTEGRATION_REASON,
        })

    # Per project, and the summary.
    project_entries, test_projects = [], []
    for project_id, relative in sorted(projects, key=lambda p: p[1]):
        mine = [f for f in source_rows if f["project_path"] == relative]

        def aggregate(store):
            covered = total = 0
            for f in mine:
                _, _, c, t = figures(store.get(f["file_path"]))
                covered, total = covered + c, total + t
            return _pct(covered, total)

        unit_pct, integration_pct = aggregate(unit), aggregate(integration)
        project_entries.append({
            "projectPath": relative, "files": len(mine),
            "hasTests": sum(f["bucket"] == "has_tests" for f in mine),
            "missingTests": sum(f["bucket"] == "missing_tests" for f in mine),
            "noTestableLogic": sum(f["bucket"] == "no_testable_logic" for f in mine),
            "unitLinePct": unit_pct,
            "unitNotMeasuredReason": None if unit_pct is not None else NOT_IN_REPORT_REASON if has_unit_report else NO_UNIT_REPORT_REASON,
            "integrationLinePct": integration_pct,
            "integrationNotMeasuredReason": None if integration_pct is not None
            else NOT_IN_REPORT_REASON if has_integration_report else INTEGRATION_REASON,
        })
        tests_here = [t for t in test_classes if t["project_path"] == relative]
        if tests_here:
            runners = runners_of(relative)
            reason = (f"{', '.join(runners)} in package.json" if runners else "no test runner in package.json") + \
                f"; {len(tests_here)} test file(s)"
            test_projects.append({"projectPath": relative, "reason": reason, "testClasses": len(tests_here),
                                  "testClassesByType": {t: sum(c["test_type"] == t for c in tests_here) for t in TYPES}})
    summary = {
        "testProjects": len(test_projects), "testClasses": len(test_classes),
        "testMethods": sum(t["test_count"] for t in test_classes),
        "testClassesByType": {t: sum(c["test_type"] == t for c in test_classes) for t in TYPES},
        "sourceFiles": len(source_rows), "sourceFilesByBucket": {b: sum(f["bucket"] == b for f in source_rows) for b in BUCKETS},
        "mappings": len(mapping_rows), "coverageReports": len(report_entries),
        "sourceFilesMeasured": sum(f["coverage_source"] != "not_measured" for f in source_rows),
    }
    result = {"scannerVersion": SCANNER_VERSION, "techStack": "npm", "summary": summary, "testProjects": test_projects,
              "projects": project_entries, "coverageReports": report_entries}
    return {"test_classes": test_classes, "mappings": mapping_rows, "source_files": source_rows, "result": result,
            "unplaced": unplaced}


# ---------- CI maturity ----------


def _is_comment(line: str) -> bool:
    stripped = line.strip()
    return stripped.startswith("#") or stripped.startswith("//") or stripped.startswith("REM ") or stripped.startswith("::")


def ci_evidence(pipelines: dict[str, str], scripts: dict[str, str]) -> list[dict]:
    """npm's CI facts, {fact, path, line, text}, from each pipeline's text: what a line runs, and what the npm script it runs
    runs (`scripts`: every project's scripts, by name)."""
    found = []
    for path, text in sorted(pipelines.items()):
        for number, line in enumerate(text.splitlines(), start=1):
            if not line.strip() or _is_comment(line):
                continue
            facts = {fact for fact, pattern in CI_RULES if pattern.search(line)}
            for match in SCRIPT_RUN.finditer(line):
                name = match.group(1) or match.group(2)
                if not name or name.lower() in NPM_BUILTINS:
                    continue
                script = scripts.get(name)
                if script and SCRIPT_TEST.search(script):
                    facts.add("runs_tests")
                if script and SCRIPT_COVERAGE.search(script):
                    facts.add("collects_coverage")
            for fact in sorted(facts):
                found.append({"fact": fact, "path": path, "line": number, "text": line.strip()[:300]})
    return found


def threshold_evidence(files: dict[str, str]) -> list[dict]:
    """A coverage threshold in package.json's jest block or a Jest or Vitest config: a gate, once coverage is collected."""
    found = []
    for path, text in sorted(files.items()):
        for number, line in enumerate(text.splitlines(), start=1):
            if re.search(r"coverageThreshold|\bthresholds\s*:", line) and not _is_comment(line):
                found.append({"fact": "enforces_coverage_gate", "path": path, "line": number, "text": line.strip()[:300]})
                break
    return found


def merge_ci(existing: dict | None, extra: list[dict], thresholds: list[dict]) -> dict:
    """The .NET scanner's CI maturity with npm's evidence added. A threshold counts only where a pipeline collects coverage."""
    base = existing or {"has_pipeline": False, "pipelines": [], "evidence": [], "runs_tests": False,
                        "collects_coverage": False, "publishes_coverage": False, "enforces_coverage_gate": False}
    evidence = list(base.get("evidence") or [])
    seen = {(e["fact"], e["path"], e["line"]) for e in evidence}
    collects = base.get("collects_coverage") or any(e["fact"] == "collects_coverage" for e in extra)
    for e in extra + (thresholds if collects else []):
        if (e["fact"], e["path"], e["line"]) not in seen:
            evidence.append(e)
            seen.add((e["fact"], e["path"], e["line"]))
    facts = {fact for fact in ("runs_tests", "collects_coverage", "publishes_coverage", "enforces_coverage_gate")
             if base.get(fact) or any(e["fact"] == fact for e in evidence)}
    return {"has_pipeline": bool(base.get("has_pipeline")), "pipelines": base.get("pipelines") or [], "evidence": evidence,
            **{fact: fact in facts for fact in ("runs_tests", "collects_coverage", "publishes_coverage", "enforces_coverage_gate")}}


# ---------- reading the repository and writing the database ----------


def _base_url(root: Path, folder: str) -> str | None:
    """The project's jsconfig or tsconfig `compilerOptions.baseUrl`, as a repository path."""
    for name in ("jsconfig.json", "tsconfig.json"):
        config = pack.read_json(root / folder / name)
        base = ((config or {}).get("compilerOptions") or {}).get("baseUrl")
        if isinstance(base, str):
            return pack.join(folder, base)
    return None


def find_reports(root: Path, projects: list[tuple[str, str]]) -> tuple[list[dict], list[str]]:
    """Coverage reports in the projects' folders: lcov.info, and coverage-final.json where no lcov.info sits beside it.
    One walk of the repository; links and junctions are not followed."""
    reports, warnings = [], []
    for folder, dirs, files in os.walk(root):
        dirs[:] = sorted(d for d in dirs if d.lower() not in REPORT_SKIP_DIRS)
        for name in sorted(files):
            if not (name == "lcov.info" or (name == "coverage-final.json" and "lcov.info" not in files)):
                continue
            entry = Path(folder) / name
            path = entry.relative_to(root).as_posix()
            if owner(path, projects) is None:
                continue
            try:
                text = entry.read_text(encoding="utf-8-sig", errors="replace")
                found = parse_lcov(text) if name == "lcov.info" else parse_istanbul(text)
            except (OSError, ValueError) as exc:
                warnings.append(f"{path}: the coverage report could not be read ({exc})")
                continue
            reports.append({"path": path, "format": "lcov" if name == "lcov.info" else "istanbul_json", "files": found})
    return sorted(reports, key=lambda r: r["path"]), warnings


def run(database_url: str, repository_id: str, step_execution_id: str | None = None, job_dir: str | None = None,
        analyzer_env: dict | None = None) -> dict:
    """Finds and stores the repository's tests, mapping, buckets, coverage and CI facts. Returns {"summary", "warnings"}.

    `job_dir` is the scan's run folder, where fingerprinting left the analyzer's document. `analyzer_env` is a test seam
    (a stand-in analyzer); the step passes none."""
    analyzer = pack.load("analyzer")
    with pack.connect(database_url) as conn, conn.cursor() as cur:
        local_path, commit, has_history = pack.repository(cur, repository_id, "local_path, ingest_commit_sha, has_git_history")
        root, commit_sha = Path(local_path), (commit if has_history else None)
        projects = pack.npm_projects(cur, repository_id)

        warnings: list[str] = []
        try:
            document = analyzer.analyze(root, cache_dir=job_dir, extra_env=analyzer_env)
        except analyzer.AnalyzerUnavailable as exc:
            raise RuntimeError(f"tests were not read: {exc}") from exc  # a stale list would mislead more than none
        for failure in document.get("failures", []):
            warnings.append(f"{failure['source_path']}: could not be parsed ({failure['error']})")
        packages = {rel: pack.read_json(root / rel) or {} for _, rel in projects}
        base_urls = {rel: _base_url(root, project_folder(rel)) for _, rel in projects}
        reports, report_warnings = find_reports(root, projects)
        warnings += report_warnings
        built = build(projects, packages, document.get("modules", []), reports, base_urls)
        if built["unplaced"]:
            warnings.append(f"{built['unplaced']} file(s) are outside every npm project and were left out")

        # CI maturity: the .NET scanner's row, with npm's facts on the same pipeline files.
        cur.execute("SELECT has_pipeline, runs_tests, collects_coverage, publishes_coverage, enforces_coverage_gate, "
                    "pipelines, evidence FROM ci_maturity WHERE repository_id = %s", (repository_id,))
        ci_row = cur.fetchone()
        existing = None if ci_row is None else dict(zip(
            ("has_pipeline", "runs_tests", "collects_coverage", "publishes_coverage", "enforces_coverage_gate",
             "pipelines", "evidence"), ci_row))
        pipeline_texts = {}
        for pipeline in (existing or {}).get("pipelines") or []:
            try:
                pipeline_texts[pipeline["path"]] = (root / pipeline["path"]).read_text(encoding="utf-8-sig", errors="replace")
            except OSError:
                continue
        scripts = {}
        for _, rel in projects:
            scripts.update({k: v for k, v in ((packages.get(rel) or {}).get("scripts") or {}).items() if isinstance(v, str)})
        config_texts = {}
        for _, rel in projects:
            folder = project_folder(rel)
            for name in [Path(rel).name] + [f"{tool}.config.{ext}" for tool in ("jest", "vitest", "vite")
                                            for ext in ("js", "cjs", "mjs", "ts")]:
                candidate = root / folder / name if folder else root / name
                if candidate.is_file():
                    try:
                        config_texts[candidate.relative_to(root).as_posix()] = candidate.read_text(encoding="utf-8-sig",
                                                                                                    errors="replace")
                    except OSError:
                        pass
        ci = merge_ci(existing, ci_evidence(pipeline_texts, scripts), threshold_evidence(config_texts))

        result = built["result"]
        canonical = json.dumps(result, sort_keys=True, separators=(",", ":"))
        checksum = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
        cache_key = "npm:" + hashlib.sha256(f"{SCANNER_VERSION}|{document.get('analyzer_version')}".encode()).hexdigest()[:16]

        for table in ("test_classes", "test_mappings", "source_file_coverage"):
            cur.execute(f"DELETE FROM {table} WHERE repository_id = %s", (repository_id,))
        cur.executemany(
            "INSERT INTO test_classes (repository_id, project_id, project_path, file_path, class_name, namespace, line_start, "
            "test_type, classification_reason, evidence, test_count, step_execution_id) "
            "VALUES (%s, %s, %s, %s, %s, NULL, %s, %s, %s, %s, %s, %s)",
            [(repository_id, t["project_id"], t["project_path"], t["file_path"], t["class_name"], t["line_start"],
              t["test_type"], t["classification_reason"], Jsonb(t["evidence"]), t["test_count"], step_execution_id)
             for t in built["test_classes"]])
        cur.executemany(
            "INSERT INTO test_mappings (repository_id, source_file, production_type, test_file, test_class, test_type, "
            "test_methods, mapping_method, confidence, evidence, step_execution_id) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
            [(repository_id, m["source_file"], m["production_type"], m["test_file"], m["test_class"], m["test_type"],
              Jsonb(m["test_methods"]), m["method"], m["confidence"], Jsonb(m["evidence"]), step_execution_id)
             for m in built["mappings"]])
        cur.executemany(
            "INSERT INTO source_file_coverage (repository_id, project_id, project_path, file_path, bucket, testable_members, "
            "test_files, test_types, coverage_source, line_pct, branch_pct, not_measured_reason, unit_line_pct, "
            "unit_not_measured_reason, integration_line_pct, integration_not_measured_reason, step_execution_id) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
            [(repository_id, f["project_id"], f["project_path"], f["file_path"], f["bucket"], f["testable_members"],
              Jsonb(f["test_files"]), Jsonb(f["test_types"]), f["coverage_source"], f["line_pct"], f["branch_pct"],
              f["not_measured_reason"], f["unit_line_pct"], f["unit_not_measured_reason"], f["integration_line_pct"],
              f["integration_not_measured_reason"], step_execution_id) for f in built["source_files"]])
        cur.execute("DELETE FROM ci_maturity WHERE repository_id = %s", (repository_id,))
        cur.execute(
            "INSERT INTO ci_maturity (repository_id, has_pipeline, runs_tests, collects_coverage, publishes_coverage, "
            "enforces_coverage_gate, pipelines, evidence, step_execution_id) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)",
            (repository_id, ci["has_pipeline"], ci["runs_tests"], ci["collects_coverage"], ci["publishes_coverage"],
             ci["enforces_coverage_gate"], Jsonb(ci["pipelines"]), Jsonb(ci["evidence"]), step_execution_id))
        # Stamped now, after the .NET program's row of this run, so the API reads this one as the latest.
        cur.execute(
            "INSERT INTO coverage_scans (repository_id, commit_sha, cache_key, cache_state, cache_note, reused_from_scan_id, "
            "report_sources, result, result_checksum, step_execution_id, scanned_at) "
            "VALUES (%s, %s, %s, %s, %s, NULL, %s, %s, %s, %s, %s)",
            (repository_id, commit_sha, cache_key, "computed" if commit_sha else "no_commit",
             "React (npm): read from the code at every scan, so nothing is reused", Jsonb(
                 [{"path": r["path"], "format": r["format"], "attribution": r["attribution"]}
                  for r in result["coverageReports"]]), Jsonb(result), checksum, step_execution_id,
             datetime.datetime.now(datetime.timezone.utc)))
        conn.commit()

    s = result["summary"]
    buckets = s["sourceFilesByBucket"]
    coverage = (f"coverage from {s['coverageReports']} report(s) for {s['sourceFilesMeasured']} file(s)"
                if s["coverageReports"] else "coverage not measured (no report)")
    return {"summary": f"{s['testClasses']} test file(s) with {s['testMethods']} test(s); {s['sourceFiles']} source file(s): "
                       f"{buckets['has_tests']} with tests, {buckets['missing_tests']} missing, "
                       f"{buckets['no_testable_logic']} with no testable logic; {coverage}",
            "warnings": warnings}
