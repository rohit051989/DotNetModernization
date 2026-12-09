"""The npm tech stack's dependency hierarchy, written to the database: the repository's `hierarchy_nodes` and
`hierarchy_edges`, built from package.json and the lock file (hierarchy_graph.py) with dependency-assessment's findings
on the packages a project declares.

Called by the dependency-hierarchy step's dispatcher (steps/step-003-fingerprinting/dispatch.py, `--hook hierarchy`) after
the .NET program has run, and only when this stack is switched on and the repository has npm projects. A repository is of
one tech stack, so the rows it replaces are the repository's own: the .NET program has just replaced them with none.
The Dependency graph tab reads them through the same API as a .NET repository's (backend/app/hierarchy).

Reads the repository folder, writes the database. Standard library plus psycopg, which every step program already uses.
"""
import importlib.util
import sys
from pathlib import Path

from psycopg.types.json import Jsonb

_PACK = importlib.util.spec_from_file_location("npm_pack__pack", Path(__file__).with_name("_pack.py"))
pack = sys.modules.setdefault(_PACK.name, importlib.util.module_from_spec(_PACK))
if not hasattr(pack, "load"):
    _PACK.loader.exec_module(pack)


def run(database_url: str, repository_id: str, step_execution_id: str | None = None, job_dir: str | None = None) -> dict:
    """Builds and stores the repository's npm dependency graph. Returns {"projects", "nodes", "edges", "warnings", "summary"}.
    `job_dir` is accepted as every hook accepts it, and unused here."""
    discovery, lockfile, graph = pack.load("discovery"), pack.load("lockfile"), pack.load("hierarchy_graph")
    with pack.connect(database_url) as conn, conn.cursor() as cur:
        root = Path(pack.repository(cur, repository_id)[0])
        recorded = pack.npm_projects(cur, repository_id)
        cur.execute("SELECT p.relative_path, a.package_id, a.outcome, a.outcome_reason, a.recommended_version, a.deprecated "
                    "FROM package_assessments a JOIN projects p ON p.id = a.project_id "
                    "WHERE a.repository_id = %s AND a.tech_stack_id = 'npm'", (repository_id,))
        assessments = {(path, package): {"outcome": outcome, "outcome_reason": reason, "recommended_version": recommended,
                                         "deprecated": deprecated}
                       for path, package, outcome, reason, recommended, deprecated in cur.fetchall()}

        projects = []
        for project_id, relative in recorded:
            file = root / relative
            if not file.is_file():
                continue
            try:
                text = file.read_text(encoding="utf-8-sig")
            except OSError:
                continue
            parsed = discovery.DISCOVERY.parse(file, root, text=text)
            if parsed["parse_status"] == "failed":
                continue
            projects.append({"project_id": project_id, "parsed": parsed, "lines": graph.declaration_lines(text),
                             "lock": lockfile.installed_for(root, pack.project_folder(relative))})
        built = graph.build(projects, assessments)

        cur.execute("DELETE FROM hierarchy_edges WHERE repository_id = %s", (repository_id,))
        cur.execute("DELETE FROM hierarchy_nodes WHERE repository_id = %s", (repository_id,))
        cur.executemany(
            "INSERT INTO hierarchy_nodes (repository_id, node_id, node_type, name, status, is_root, project_id, detail, "
            "step_execution_id) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)",
            [(repository_id, n["node_id"], n["node_type"], n["name"], n["status"], n["is_root"], n["project_id"],
              Jsonb(n["detail"]), step_execution_id) for n in built["nodes"]])
        cur.executemany(
            "INSERT INTO hierarchy_edges (repository_id, from_node, to_node, kind, resolution, closes_cycle, detail) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s)",
            [(repository_id, e["from_node"], e["to_node"], e["kind"], e["resolution"], e["closes_cycle"], Jsonb(e["detail"]))
             for e in built["edges"]])
        conn.commit()
    return {"projects": len(projects), "nodes": len(built["nodes"]), "edges": len(built["edges"]),
            "warnings": built["warnings"],
            "summary": f"{len(built['nodes'])} node(s) and {len(built['edges'])} edge(s) for {len(projects)} project(s)"}
