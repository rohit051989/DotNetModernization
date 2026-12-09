"""The npm tech stack's outbound invocations, written to the database: what the repository's browser code calls over HTTP
(`fetch` and the clients of the analyzer's table: axios, superagent, got, ky, request and others), as `outbound_invocations` rows of mechanism `http_client` and the repository's `outbound_scans` row.

Called by the outbound-invocation-inventory step's dispatcher (steps/step-003-fingerprinting/dispatch.py, `--hook outbound`)
after the .NET program has run, and only when this stack is switched on and the repository has npm projects. A repository is
of one tech stack, so the rows it replaces are the repository's own: the .NET program has just replaced them with none.
The Surface tab reads them through the same API as a .NET repository's (backend/app/routers/surface*.py).

Only outbound, by design: a React repository has no inbound entry points to list. Each call is read from the code alone
(analyzer/analyze.mjs): a URL known from the file is `resolved`, one with a part that is not is `partial`, any other is
`unresolved` and names what it waits on. A relative URL (`/api/orders`) is recorded as a path with no host: whichever backend
answers it is chosen by where the app is deployed, which the code does not say. The Linux verdict is `compatible` throughout:
the calls run in the user's browser, never on the platform the application is moved to.

Reads the repository folder, writes the database. Standard library plus psycopg, which every step program already uses.
"""
import datetime
import hashlib
import importlib.util
import re
import sys
from pathlib import Path
from urllib.parse import urlsplit

from psycopg.types.json import Jsonb

_PACK = importlib.util.spec_from_file_location("npm_pack__pack", Path(__file__).with_name("_pack.py"))
pack = sys.modules.setdefault(_PACK.name, importlib.util.module_from_spec(_PACK))
if not hasattr(pack, "load"):
    _PACK.loader.exec_module(pack)

SCANNER_VERSION = "npm-1.1.0"
MECHANISM = "http_client"
CONFIDENCE = {"resolved": 0.9, "partial": 0.7, "unresolved": 0.4}
BROWSER_REASON = "runs in the user's browser: the platform the application moves to does not make this call"


def normalise(url: str | None, resolution: str, placeholder: str | None) -> dict:
    """{"scheme", "host", "port", "path", "resolution", "placeholder"} of a call's URL: userinfo, query and fragment never
    kept, the host lowercased. A URL with no host is a path (`scheme` and `host` None); an unknown URL has no parts."""
    if url is None:
        return {"scheme": None, "host": None, "port": None, "path": None, "resolution": "unresolved",
                "placeholder": placeholder or "dynamic"}
    # A {placeholder} in the host would make urlsplit's host unusable, so only a literal host is split out.
    if re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*://", url) and "{" not in url.split("/", 3)[2]:
        parts = urlsplit(url)
        try:
            port = parts.port
        except ValueError:
            port = None
        return {"scheme": parts.scheme.lower(), "host": (parts.hostname or "").lower() or None, "port": port,
                "path": parts.path or "/", "resolution": resolution, "placeholder": placeholder}
    if url.startswith("{") and resolution != "resolved":
        # Begins with something unknown (a base URL held in a variable): the whole of it is waiting on that.
        return {"scheme": None, "host": None, "port": None, "path": re.split(r"[?#]", url, maxsplit=1)[0],
                "resolution": resolution, "placeholder": placeholder}
    return {"scheme": None, "host": None, "port": None, "path": re.split(r"[?#]", url, maxsplit=1)[0] or "/",
            "resolution": resolution, "placeholder": placeholder}


def invocation_id(repository_id: str, project_id: str, endpoint: dict) -> str:
    key = "|".join(str(x) for x in (repository_id, project_id, MECHANISM, endpoint["scheme"], endpoint["host"],
                                    endpoint["port"], endpoint["path"], endpoint["placeholder"]))
    return hashlib.sha256(key.encode("utf-8")).hexdigest()[:32]


def project_of(source_path: str, projects: list[tuple[str, str]]) -> str | None:
    """The id of the npm project whose folder holds `source_path`, the deepest folder first; None when none does."""
    found = pack.owner(source_path, projects)
    return found[0] if found else None


def build(repository_id: str, projects: list[tuple[str, str]], calls: list[dict]) -> dict:
    """{"rows": [...], "project_summaries": [...], "summary": {...}, "unplaced": n} from the analyzer's calls.

    One row for each project and endpoint: its verbs are the operations, each call site is kept."""
    grouped: dict[tuple, dict] = {}
    unplaced = 0
    for call in calls:
        project_id = project_of(call["source_path"], projects)
        if project_id is None:
            unplaced += 1
            continue
        endpoint = normalise(call.get("url"), call["resolution"], call.get("placeholder"))
        key = (project_id, endpoint["scheme"], endpoint["host"], endpoint["port"], endpoint["path"], endpoint["placeholder"])
        row = grouped.setdefault(key, {"project_id": project_id, "endpoint": endpoint, "libraries": set(), "calls": []})
        row["libraries"].add(call["library"])
        row["calls"].append(call)

    rows = []
    for key in sorted(grouped, key=lambda k: tuple("" if part is None else str(part) for part in k)):
        item = grouped[key]
        endpoint, calls_here = item["endpoint"], item["calls"]
        site = lambda c: {"filePath": c["source_path"], "lineStart": c["line_start"], "lineEnd": c["line_end"]}  # noqa: E731
        operations = [{"operation": c["verb"], "verb": c["verb"], "path": endpoint["path"], "member": c["library"],
                       "resolution": endpoint["resolution"], "reason": None, "callSite": site(c)} for c in calls_here]
        rows.append({
            "id": invocation_id(repository_id, item["project_id"], endpoint), "project_id": item["project_id"],
            "endpoint": endpoint, "libraries": sorted(item["libraries"]),
            "verbs": sorted({c["verb"] for c in calls_here}), "operations": operations,
            "call_sites": [site(c) for c in calls_here],
            "confidence": CONFIDENCE[endpoint["resolution"]],
            "confidence_reasons": [{"resolved": "the URL is written in the code",
                                    "partial": "part of the URL is only known at run time",
                                    "unresolved": "the URL is only known at run time"}[endpoint["resolution"]]],
        })

    summaries = []
    for project_id, relative in sorted(projects, key=lambda p: p[1]):
        mine = [r for r in rows if r["project_id"] == project_id]
        summaries.append({"projectId": project_id, "projectPath": relative, "status": "SCANNED", "skipReason": None,
                          "summary": {"countByMechanism": {MECHANISM: len(mine)} if mine else {},
                                      "countByVerdict": {"compatible": len(mine)} if mine else {}, "unusedCount": 0},
                          "deployParameters": []})
    summary = {"invocationCount": len(rows), "unusedCount": 0,
               "countByMechanism": {MECHANISM: len(rows)} if rows else {},
               "countByVerdict": {"compatible": len(rows)} if rows else {}}
    return {"rows": rows, "project_summaries": summaries, "summary": summary, "unplaced": unplaced}


def run(database_url: str, repository_id: str, step_execution_id: str | None = None, job_dir: str | None = None,
        analyzer_env: dict | None = None) -> dict:
    """Finds and stores the repository's outbound HTTP calls. Returns {"projects", "invocations", "calls", "warnings", "summary"}.

    `job_dir` is the scan's run folder, where fingerprinting left the analyzer's document. `analyzer_env` is a test seam
    (a stand-in analyzer); the step passes none."""
    analyzer = pack.load("analyzer")
    with pack.connect(database_url) as conn, conn.cursor() as cur:
        root = Path(pack.repository(cur, repository_id)[0])
        projects = pack.npm_projects(cur, repository_id)

        warnings: list[str] = []
        try:
            document = analyzer.analyze(root, cache_dir=job_dir, extra_env=analyzer_env)
        except analyzer.AnalyzerUnavailable as exc:
            raise RuntimeError(f"outbound calls were not read: {exc}") from exc  # a stale list would mislead more than none
        for failure in document.get("failures", []):
            warnings.append(f"{failure['source_path']}: could not be parsed ({failure['error']})")
        built = build(repository_id, projects, document.get("calls", []))
        if built["unplaced"]:
            warnings.append(f"{built['unplaced']} call(s) are in files outside every npm project and were left out")

        cur.execute("DELETE FROM outbound_invocations WHERE repository_id = %s", (repository_id,))
        cur.execute("DELETE FROM outbound_scans WHERE repository_id = %s", (repository_id,))
        now = datetime.datetime.now(datetime.timezone.utc)
        cur.executemany(
            "INSERT INTO outbound_invocations (id, repository_id, project_id, mechanism, usage, endpoint_scheme, endpoint_host, "
            "endpoint_port, endpoint_path, resolution, placeholder, detail, environment_bindings, call_sites, operations, "
            "construction_sites, credentials, linux_verdict, linux_reasons, confidence, confidence_reasons, "
            "step_execution_id, detected_at) VALUES (%s, %s, %s, %s, 'used', %s, %s, %s, %s, %s, %s, %s, '[]'::jsonb, %s, %s, "
            "'[]'::jsonb, '[]'::jsonb, 'compatible', %s, %s, %s, %s, %s)",
            [(r["id"], repository_id, r["project_id"], MECHANISM, r["endpoint"]["scheme"], r["endpoint"]["host"],
              r["endpoint"]["port"], r["endpoint"]["path"], r["endpoint"]["resolution"], r["endpoint"]["placeholder"],
              Jsonb({"endpoint": r["endpoint"], "block": {"library": " · ".join(r["libraries"]), "verbs": r["verbs"]}}),
              Jsonb(r["call_sites"]), Jsonb(r["operations"]), Jsonb([BROWSER_REASON]), r["confidence"],
              Jsonb(r["confidence_reasons"]), step_execution_id, now) for r in built["rows"]])
        cur.execute(
            "INSERT INTO outbound_scans (repository_id, scanner_version, skip_source, summary, project_summaries, warnings, "
            "step_execution_id, scanned_at) VALUES (%s, %s, 'application-fingerprint', %s, %s, %s, %s, %s)",
            (repository_id, SCANNER_VERSION, Jsonb(built["summary"]), Jsonb(built["project_summaries"]),
             Jsonb(warnings) if warnings else None, step_execution_id, now))
        conn.commit()
    calls = len(document.get("calls", []))
    return {"projects": len(projects), "invocations": len(built["rows"]), "calls": calls, "warnings": warnings,
            "summary": f"{len(built['rows'])} outbound endpoint(s) from {calls} call(s) in {len(projects)} project(s)"}
