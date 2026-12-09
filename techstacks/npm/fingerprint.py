"""The npm tech stack's fingerprint: its signals into `fingerprint_signals`, and a fingerprint row per npm project.

Called by the fingerprinting step's dispatcher (steps/step-003-fingerprinting/dispatch.py) after the .NET program has run,
and only when this stack is switched on and the repository has npm projects. It writes under its own extractor names
(ReactCodeExtractor, NpmProjectExtractor) and replaces only those rows and the npm projects' fingerprints, the way the
other producers that write signals do (docs/21-APPLICATION-FINGERPRINTING.md), so it never touches a .NET row.

Reads the repository folder, writes the database. Standard library plus psycopg, which every step program already uses.
A machine without Node or the `typescript` package still gets the facts from package.json and web.config; the projects
are then `partial`, and the reason is recorded.
"""
import importlib.util
import sys
from pathlib import Path

from psycopg.types.json import Jsonb

# The pack's shared helpers (_pack.py), loaded once per process.
_PACK = importlib.util.spec_from_file_location("npm_pack__pack", Path(__file__).with_name("_pack.py"))
pack = sys.modules.setdefault(_PACK.name, importlib.util.module_from_spec(_PACK))
if not hasattr(pack, "load"):
    _PACK.loader.exec_module(pack)

SCANNER_VERSION = "npm-1.0.0"


def run(database_url: str, repository_id: str, step_execution_id: str | None = None, job_dir: str | None = None,
        analyzer_env: dict | None = None) -> dict:
    """Fingerprints the repository's npm projects. Returns {"projects", "signals", "warnings"}.

    `job_dir` is the scan's run folder, where the analyzer's document is kept for the scan's later steps. `analyzer_env`
    is a test seam (the dispatcher never passes it)."""
    discovery, signals, analyzer = pack.load("discovery"), pack.load("signals"), pack.load("analyzer")
    with pack.connect(database_url) as conn, conn.cursor() as cur:
        root = Path(pack.repository(cur, repository_id)[0])
        recorded = {path: project_id for project_id, path in pack.npm_projects(cur, repository_id)}

        parsed = []
        for relative, project_id in recorded.items():
            file = root / relative
            if file.is_file():
                parsed.append((project_id, discovery.DISCOVERY.parse(file, root)))
        warnings: list[str] = []
        unavailable: str | None = None
        failures: list[dict] = []
        capabilities = {"packageJson": True, "typescriptCompilerApi": False}
        result = None
        try:
            result = analyzer.analyze(root, cache_dir=job_dir, extra_env=analyzer_env)
            capabilities["typescriptCompilerApi"] = True
            capabilities["typescriptVersion"] = result.get("typescript_version")
            failures = result.get("failures", [])
            warnings.extend(f"{f['source_path']}: could not be parsed ({f['error']})" for f in failures)
        except analyzer.AnalyzerUnavailable as exc:
            unavailable = f"React code constructs were not checked: {exc}"
            warnings.append(unavailable)

        hosting = pack.repository(cur, repository_id, "current_hosting_os, target_hosting_os")
        rows = signals.collect(root, [project for _id, project in parsed], result,
                               to_linux=tuple(hosting) == ("windows", "linux"))
        ids = {project["relative_path"]: project_id for project_id, project in parsed}
        projects = [(project_id, project["relative_path"]) for project_id, project in parsed]
        # Each project's warnings are its own: its parse warnings, the analyzer being unavailable, and its files that
        # could not be parsed.
        own_warnings: dict = {project_id: list(project["parse_warnings"]) + ([unavailable] if unavailable else [])
                              for project_id, project in parsed}
        for failure in failures:
            owning = pack.owner(failure["source_path"], projects)
            if owning:
                own_warnings[owning[0]].append(f"{failure['source_path']}: could not be parsed ({failure['error']})")
        status_of = {project_id: ("failed" if project["parse_status"] == "failed"
                                  else "complete" if result is not None else "partial")
                     for project_id, project in parsed}

        cur.execute("DELETE FROM fingerprint_signals WHERE repository_id = %s AND extractor = ANY(%s)",
                    (repository_id, [signals.REACT_CODE_EXTRACTOR, signals.NPM_PROJECT_EXTRACTOR]))
        cur.execute("DELETE FROM project_fingerprints WHERE repository_id = %s AND project_id = ANY(%s::uuid[])",
                    (repository_id, list(recorded.values())))
        by_project: dict = {}
        for signal in rows:
            by_project.setdefault(ids[signal["project"]], []).append(signal)
        fingerprint_rows, signal_rows = [], []
        for project_id, project in parsed:
            mine = by_project.get(project_id, [])
            categories: dict[str, int] = {}
            for signal in mine:
                categories[signal["signal_category"]] = categories.get(signal["signal_category"], 0) + 1
            fingerprint_rows.append(
                (project_id, repository_id, status_of[project_id], SCANNER_VERSION, Jsonb(capabilities), len(mine),
                 sum(len(s["evidence"]) for s in mine), Jsonb(dict(sorted(categories.items()))),
                 Jsonb(own_warnings[project_id]), step_execution_id))
            signal_rows.extend(
                (project_id, repository_id, signal["signal_name"], signal["signal_category"], signal["signal_type"],
                 signal["value"], signal["source_type"], signal["source_path"], signal["evidence_kind"],
                 signal["occurrence_count"], Jsonb(signal["evidence"]), signal["extractor"],
                 signal["extraction_confidence"]) for signal in mine)
        cur.executemany(
            """INSERT INTO project_fingerprints (
                   project_id, repository_id, fingerprint_status, scanner_version, analysis_capabilities,
                   signal_count, evidence_count, category_summary, warnings, step_execution_id, fingerprinted_at)
               VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, now())""", fingerprint_rows)
        cur.executemany(
            """INSERT INTO fingerprint_signals (
                   project_id, repository_id, signal_name, signal_category, signal_type, value, source_type,
                   source_path, evidence_kind, occurrence_count, evidence, extractor, extraction_confidence)
               VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)""", signal_rows)
        conn.commit()
    return {"projects": len(parsed), "signals": len(rows), "warnings": warnings,
            "summary": f"{len(rows)} signal(s) for {len(parsed)} project(s)"}
