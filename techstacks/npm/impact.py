"""The npm tech stack's impact analysis, written to the database: for each React work item, the files its conversion
touches under the default resolution and the chosen one, and what happens to each. The Impact tab reads it through the same
API as a .NET repository's (backend/app/routers/impact.py). 33-IMPACT-ANALYSIS.md, "React (npm) repositories".

Called by the impact-analysis step's dispatcher (steps/step-003-fingerprinting/dispatch.py, `--hook impact`), and only when
this stack is switched on and the repository has npm projects. The .NET program needs the .NET entry-point inventory, which
a React-only repository does not have, so the dispatcher does not run it there (`--original-needs`); on a repository of both
stacks it runs first and replaces every row of the repository, and this hook then adds the npm work items' rows.

The rules are the catalog's, as for .NET (Part D): `resolution_tech_stack_variants.impact_rules` for npm, else the
resolution's own, else the default rule (the seed's evidence files, `update`). Authored in catalog/items/react-*.yaml under
`tech_stacks.npm.variants`. The primitives are React's:

| Primitive | Returns |
|---|---|
| `self` | The seed's files: where the occurrences were found, and each evidence `source_path` |
| `importing_files` | Files that import the given files (`import`, `export ... from`, `require`, dynamic `import()`) |
| `package_importers` | Files that import the named package(s) (`package:`; `{value}` stands for the occurrence's values) |
| `package_manifest` | The project's package.json |
| `lock_file` | The project's lock file (package-lock.json, yarn.lock, pnpm-lock.yaml) |
| `project_files` | Files of the project matching `pattern` (relative to the project folder; `*` crosses folders) |
| `referencing_tests` | Test files mapped to the given files by test-coverage-assessment (0.8 or more is confirmed, less possible) |

`create` rules propose files (a Vite config, a tsconfig, an nginx configuration), once per `for_each` file or, with no
`{file.*}` placeholder, once per project. `client_call_sites` is left to dependency-and-context-map, as for .NET. A primitive
this stack does not evaluate (a .NET one) reaches nothing and is recorded as a known limit.

Certainty: `confirmed` for a path reached through a resolved import, an exact package name, a file that exists or a test
mapped at 0.8 or more; `possible` for a test mapped on its name alone. Nothing the analysis cannot see is claimed: a file in
the result that loads code by a path computed at run time (`import(name)`, `require(name)`) adds a known limit naming it.

Phase 1 only, as for .NET: no LLM, nothing run. Standard library plus psycopg, which every step program already uses.
"""
import fnmatch
import importlib.util
import os
import posixpath
import sys
from pathlib import Path

from psycopg.types.json import Jsonb

_PACK = importlib.util.spec_from_file_location("npm_pack__pack", Path(__file__).with_name("_pack.py"))
pack = sys.modules.setdefault(_PACK.name, importlib.util.module_from_spec(_PACK))
if not hasattr(pack, "load"):
    _PACK.loader.exec_module(pack)

ACTIONS = ("update", "rewrite", "delete", "create", "review")
CHANGES = ("update", "rewrite", "delete")
STRENGTH = {"delete": 0, "rewrite": 1, "update": 2, "review": 3}
IMPACT_RANK = ("none", "low", "medium", "high")
DEFAULT_RULES = [{"id": "evidence", "from": "seed", "select": "self", "action": "update",
                  "reason": "Default rule: the work item's own evidence files. This resolution declares no impact rules of its own."}]
NOT_EVALUATED = ("implemented_interfaces", "implementations_of", "signature_types", "declaring_files", "referencing_files",
                 "config_elements", "convention_files", "project_file", "entry_points", "hosting_project",
                 "deploy_parameter_files", "version_declaration")
package_name = pack.package_name


# ---------- the code index ----------


def build_index(modules: list[dict], projects: list[tuple[str, str]], base_urls: dict[str, str | None], tests) -> dict:
    """What the traversal reads, from the analyzer's modules: every file, who imports each file, which packages each file
    imports, and the files that load code by a computed path (with the lines that do)."""
    known = {m["source_path"] for m in modules}
    importers: dict[str, list[str]] = {}
    packages: dict[str, set[str]] = {}
    computed: dict[str, list[int]] = {}
    for module in modules:
        path = module["source_path"]
        owning = tests.owner(path, projects)
        base_url = base_urls.get(owning[1]) if owning else None
        if module.get("computed_loads"):
            computed[path] = sorted({load["line_start"] for load in module["computed_loads"]})
        for imp in module.get("imports") or []:
            specifier = imp["specifier"]
            target = tests.resolve(specifier, path, known, base_url)
            if target is not None and target != path:
                if path not in importers.setdefault(target, []):
                    importers[target].append(path)
                continue
            if package_name(specifier):
                packages.setdefault(path, set()).add(specifier)
    return {"known": known, "importers": importers, "packages": packages, "computed": computed}


def imports_package(specifiers: set[str], name: str) -> bool:
    return any(s == name or s.startswith(name + "/") for s in specifiers)


# ---------- the rule engine ----------


_under, _join = pack.under, pack.join


def _extensions(value) -> tuple[str, ...]:
    return tuple(e.lower() for e in ([value] if isinstance(value, str) else value or []))


def evaluate(rules: list[dict], seeds: list[dict], project: dict, ctx: dict) -> dict:
    """Evaluates one resolution's rules for one work item.

    seeds:   [{"path": ..., "values": [...]}], the files the occurrences were found in and what they found.
    project: {"path": the package.json, "folder": its folder}.
    ctx:     {"index": build_index(...), "files": the project's files (repository paths), "tests": {source: [(test, confidence)]}}.
    Returns {"entries": [...], "known_limits": [...]} in the shape work_item_impacts stores.
    """
    folder, manifest = project["folder"], project["path"]
    index, files, tests_by_source = ctx["index"], ctx["files"], ctx["tests"]
    values = sorted({v for s in seeds for v in s.get("values") or []})
    nodes: dict[str, list[dict]] = {"seed": [{"path": s["path"], "certainty": "confirmed", "trail": s["path"]} for s in seeds]}
    entries: dict[str, dict] = {}
    limits: list[str] = []

    def node(path, certainty, trail):
        return {"path": path, "certainty": certainty, "trail": trail}

    def sources(rule) -> list[dict]:
        found, seen = [], set()
        for source in rule["from"] if isinstance(rule["from"], list) else [rule["from"]]:
            for n in nodes.get(source, []):
                if n["path"] not in seen:
                    seen.add(n["path"])
                    found.append(n)
        return found

    def keep(rule, found: list[dict]) -> list[dict]:
        wanted = _extensions((rule.get("filter") or {}).get("extension"))
        return [n for n in found if not wanted or n["path"].lower().endswith(wanted)]

    def touch(rule, n, action, key=None, details=(), create=None):
        """One entry per file: the strongest action, every reason and every path back to the seed (Part F)."""
        key = key or n["path"]
        entry = entries.get(key)
        if entry is None:
            entry = entries[key] = {"path": None if create else n["path"], "proposed_path": create["path"] if create else None,
                                    "description": create["description"] if create else None, "action": action,
                                    "certainty": n["certainty"], "reasons": [], "paths": [], "details": []}
        elif STRENGTH.get(action, 9) < STRENGTH.get(entry["action"], 9):
            entry["action"] = action
        if n["certainty"] == "confirmed":
            entry["certainty"] = "confirmed"
        reason = {"ruleId": rule["id"], "action": action, "reason": rule.get("reason") or rule.get("create") or rule["id"]}
        if reason not in entry["reasons"]:
            entry["reasons"].append(reason)
        if n["trail"] not in entry["paths"]:
            entry["paths"].append(n["trail"])
        for detail in details:
            if detail not in entry["details"]:
                entry["details"].append(detail)

    for rule in rules:
        action = rule["action"]
        found: list[dict] = []
        if "select" in rule:
            found = keep(rule, [dict(n) for n in sources(rule)])
        elif "traverse" in rule:
            primitive = rule["traverse"]
            origin = sources(rule)
            if primitive == "importing_files":
                for n in origin:
                    for importer in index["importers"].get(n["path"], []):
                        found.append(node(importer, "confirmed", f"{importer} ← imports {n['trail']}"))
            elif primitive == "package_importers":
                wanted = rule["package"] if isinstance(rule["package"], list) else [rule["package"]]
                names = sorted({v for w in wanted for v in (values if w == "{value}" else [w])})
                for path in sorted(index["packages"]):
                    if not _under(folder, path):
                        continue
                    for name in names:
                        if imports_package(index["packages"][path], name):
                            found.append(node(path, "confirmed", f"{path} ← imports the package {name}"))
            elif primitive == "package_manifest":
                if origin:
                    found.append(node(manifest, "confirmed", f"{manifest} ← the project's package.json"))
            elif primitive == "lock_file":
                # The lock file that governs the project: its own, else a workspace's above it (lockfile.find).
                lock = ctx.get("lock_file")
                if origin and lock:
                    whose = "the project's" if _under(folder, lock) else "the workspace's"
                    found.append(node(lock, "confirmed", f"{lock} ← {whose} lock file"))
            elif primitive == "project_files":
                if origin:
                    pattern = rule["pattern"]
                    for path in sorted(files):
                        # fnmatchcase: the same rule selects the same files on Windows and Linux.
                        if _under(folder, path) and fnmatch.fnmatchcase(pack.within(path, folder), pattern):
                            found.append(node(path, "confirmed", f"{path} ← matches {pattern} in the project"))
            elif primitive == "referencing_tests":
                for n in origin:
                    for test, confidence in tests_by_source.get(n["path"], []):
                        found.append(node(test, "confirmed" if confidence >= 0.8 else "possible", f"{test} ← tests {n['trail']}"))
            elif primitive == "client_call_sites":
                continue  # dependency-and-context-map's, at the end of the estate run
            elif primitive in NOT_EVALUATED:
                limits.append(f"Rule '{rule['id']}' uses {primitive}, which the React analysis does not evaluate: its files are not listed.")
            found = keep(rule, found)
            # A later rule may build on a traversal; the same file reached twice is one node, the surer certainty kept.
            merged: dict[str, dict] = {}
            for n in found:
                merged.setdefault(n["path"], n)
                if n["certainty"] == "confirmed":
                    merged[n["path"]]["certainty"] = "confirmed"
            found = list(merged.values())
        elif "create" in rule:
            for n in nodes.get(rule["for_each"], []):
                per_file = "{file." in rule["proposed_path"]
                proposed = rule["proposed_path"].replace("{project.dir}", folder).replace("{file.dir}", posixpath.dirname(n["path"])) \
                    .replace("{file.stem}", posixpath.splitext(posixpath.basename(n["path"]))[0])
                proposed = posixpath.normpath(proposed.lstrip("/"))
                if not per_file and ("create:" + proposed) in entries:
                    continue
                if proposed in files:
                    touch(rule, node(proposed, "confirmed", f"{proposed} ← proposed by '{rule['id']}'; it already exists"), "update",
                          details=["The file this rule would create already exists: it is updated instead."])
                    continue
                touch(rule, node(proposed, "confirmed", f"{proposed} ← {rule['create']} (from {n['trail']})"), "create",
                      key="create:" + proposed, create={"path": proposed, "description": rule["create"]})
            continue
        nodes[rule["id"]] = found
        if action != "none":
            for n in found:
                touch(rule, n, action)

    if not entries:
        # An empty set is never reported (Part D): a work item whose rules reach nothing still has its own evidence.
        limits.append("The rules reached no file; the work item's own evidence files are listed.")
        for n in nodes["seed"]:
            touch({"id": "evidence", "reason": "The work item's own evidence file."}, n, "update")
    out = [{"file_path": e["path"], "proposed_path": e["proposed_path"], "description": e["description"], "action": e["action"],
            "certainty": e["certainty"], "reasons": e["reasons"], "paths": e["paths"], "details": e["details"]}
           for _, e in sorted(entries.items())]
    for entry in out:
        lines = index["computed"].get(entry["file_path"])
        if lines:
            where = ", ".join(str(n) for n in lines)
            limits.append(f"{entry['file_path']} loads code by a path computed at run time (import() or require(), "
                          f"line{'s' if len(lines) > 1 else ''} {where}): what it loads is not traced.")
    return {"entries": out, "known_limits": sorted(set(limits))}


def counts_of(entries: list[dict]) -> dict:
    return {a: sum(1 for e in entries if e["action"] == a) for a in ACTIONS}


def summary_of(entries: list[dict]) -> dict:
    return {"changed": sum(1 for e in entries if e["action"] in CHANGES), "created": sum(1 for e in entries if e["action"] == "create"),
            "to_review": sum(1 for e in entries if e["action"] == "review"),
            "confirmed": sum(1 for e in entries if e["certainty"] == "confirmed"),
            "possible": sum(1 for e in entries if e["certainty"] == "possible")}


def computed_resolutions(resolutions: list[dict], chosen: str | None) -> list[tuple[dict, list[str]]]:
    """Part C: the default always (presumptive, the lowest consumer impact, when none is marked), and the chosen one."""
    default = next((r for r in resolutions if r["is_default"]), None)
    role = "default" if default else "presumptive"
    default = default or sorted(resolutions, key=lambda r: (IMPACT_RANK.index(r["consumer_impact"]) if r["consumer_impact"] in IMPACT_RANK
                                                            else len(IMPACT_RANK), r["id"]))[0]
    picked = next((r for r in resolutions if r["id"] == chosen), None)
    out = [(default, [role])]
    if picked is not None:
        if picked["id"] == default["id"]:
            out[0][1].append("chosen")
        else:
            out.append((picked, ["chosen"]))
    return out


# ---------- the rollup (Part G), as app/impact/rollup.py ----------


def rollup(entries: list[tuple[str, dict]]) -> list[dict]:
    """entries: (file key, {itemId, projectPath, resolutionId, action, source, ruleIds}). The same rules as
    backend/app/impact/rollup.py (tests hold the two equal)."""
    groups: dict[str, list[dict]] = {}
    for key, item in entries:
        groups.setdefault(key, [])
        if item not in groups[key]:
            groups[key].append(item)
    result = []
    for key in sorted(groups):
        items = sorted(groups[key], key=lambda i: (i["itemId"], i["projectPath"], i["source"]))
        distinct = len({(i["itemId"], i["projectPath"]) for i in items})
        conflicts = []
        for a in range(len(items)):
            for b in range(a + 1, len(items)):
                first, second = items[a], items[b]
                if (first["itemId"], first["projectPath"]) == (second["itemId"], second["projectPath"]):
                    continue
                if (first["action"] == "delete") != (second["action"] == "delete"):
                    kind = "delete_with_change"
                elif first["action"] == "create" and second["action"] == "create":
                    kind = "create_same_path"
                else:
                    continue
                conflicts.append({"kind": kind, "first": first, "second": second})
        result.append({"fileKey": key, "workItems": items, "hotspot": distinct >= 3, "conflicts": conflicts})
    return result


# ---------- the database ----------


def list_files(root: Path, folder: str, skip: set[str]) -> set[str]:
    """Every file of the project folder as a repository path, without node_modules, build output and the like."""
    found: set[str] = set()
    start = root / folder if folder else root
    for current, dirs, names in os.walk(start):
        dirs[:] = [d for d in dirs if d.lower() not in skip]
        for name in names:
            found.add(Path(current, name).relative_to(root).as_posix())
    return found


def seeds_of(rows: list[tuple]) -> dict[tuple[str, str], list[dict]]:
    """Per work item (item id, project path): the files its occurrences name (where each was found, and every evidence
    `source_path` that is not repository-level), with the values they found. A work item with no file of its own is seeded with
    the project's package.json, which is the project path, so every one has at least its evidence."""
    grouped: dict[tuple[str, str], dict[str, set]] = {}
    for item_id, project_path, file_path, evidence in rows:
        seeds = grouped.setdefault((item_id, project_path), {})
        values = {str(e["value"]) for e in evidence or [] if e.get("value") not in (None, "")}
        paths = [file_path] if file_path else []
        paths += [e["source_path"] for e in evidence or [] if e.get("source_path") and not e.get("repository_level")]
        for path in paths or [project_path]:
            seeds.setdefault(path, set()).update(values)
    return {key: [{"path": p, "values": sorted(v)} for p, v in sorted(seeds.items())] for key, seeds in grouped.items()}


def run(database_url: str, repository_id: str, step_execution_id: str | None = None, job_dir: str | None = None,
        analyzer_env: dict | None = None) -> dict:
    """Computes and stores the npm work items' impact. Returns {"summary", "warnings"}.

    `job_dir` is the scan's run folder, where fingerprinting left the analyzer's document. `analyzer_env` is a test seam
    (a stand-in analyzer); the step passes none."""
    tests, analyzer, lockfile = pack.load("tests"), pack.load("analyzer"), pack.load("lockfile")
    warnings: list[str] = []
    with pack.connect(database_url) as conn, conn.cursor() as cur:
        local_path, engagement_id = pack.repository(cur, repository_id, "local_path, engagement_id")
        root = Path(local_path)
        projects = pack.npm_projects(cur, repository_id)
        project_ids = {p: i for i, p in projects}
        manifests = [p for _, p in projects]

        cur.execute("SELECT o.item_id, p.relative_path, o.file_path, o.evidence FROM item_occurrences o "
                    "JOIN projects p ON p.id = o.project_id WHERE o.repository_id = %s AND o.detection_state = 'found' "
                    "AND p.tech_stack_id = 'npm' ORDER BY o.item_id, p.relative_path, o.file_path", (repository_id,))
        occurrences = cur.fetchall()
        cur.execute("SELECT item_id FROM engagement_decisions WHERE engagement_id = %s AND status = 'approved' "
                    "AND outcome = 'not_applicable'", (engagement_id,))
        not_applicable = {r[0] for r in cur.fetchall()}
        cur.execute("SELECT item_id, resolution_id FROM engagement_decisions WHERE engagement_id = %s AND status <> 'superseded' "
                    "AND resolution_id IS NOT NULL AND (tech_stack_id IS NULL OR tech_stack_id = 'npm') "
                    "ORDER BY tech_stack_id NULLS FIRST", (engagement_id,))
        decisions = {item: resolution for item, resolution in cur.fetchall()}
        item_ids = sorted({o[0] for o in occurrences} - not_applicable)
        cur.execute(
            "SELECT i.id, i.name, r.id, r.name, v.is_default, COALESCE(v.consumer_impact, r.consumer_impact), v.impact_rules, "
            "r.impact_rules FROM catalog_items i JOIN item_resolutions r ON r.item_id = i.id AND r.deleted_at IS NULL "
            "AND r.status = 'active' JOIN resolution_tech_stack_variants v ON v.resolution_id = r.id AND v.tech_stack_id = 'npm' "
            "AND v.deleted_at IS NULL AND v.status = 'active' WHERE i.id = ANY(%s) AND i.deleted_at IS NULL ORDER BY i.id, r.id",
            (item_ids,))
        catalog: dict[str, dict] = {}
        for item_id, item_name, rid, rname, is_default, impact, variant_rules, own_rules in cur.fetchall():
            entry = catalog.setdefault(item_id, {"name": item_name, "resolutions": []})
            entry["resolutions"].append({"id": rid, "name": rname, "is_default": is_default, "consumer_impact": impact,
                                         "rules": variant_rules or own_rules or []})
        cur.execute("SELECT test_file, source_file, confidence FROM test_mappings WHERE repository_id = %s", (repository_id,))
        tests_by_source: dict[str, list[tuple[str, float]]] = {}
        for test_file, source_file, confidence in cur.fetchall():
            tests_by_source.setdefault(source_file, []).append((test_file, float(confidence)))

        try:
            document = analyzer.analyze(root, cache_dir=job_dir, extra_env=analyzer_env)
        except analyzer.AnalyzerUnavailable as exc:
            raise RuntimeError(f"impact was not computed: {exc}") from exc  # a stale list would mislead more than none
        for failure in document.get("failures", []):
            warnings.append(f"{failure['source_path']}: could not be parsed ({failure['error']})")
        base_urls = {rel: tests._base_url(root, tests.project_folder(rel)) for rel in manifests}
        index = build_index(document.get("modules", []), projects, base_urls, tests)

        work = []
        files_of: dict[str, set[str]] = {}
        lock_of: dict[str, str | None] = {}
        for (item_id, project_path), seeds in sorted(seeds_of([o for o in occurrences if o[0] not in not_applicable]).items()):
            item = catalog.get(item_id)
            if item is None or not item["resolutions"]:
                warnings.append(f"{item_id} on {project_path}: no live React resolution to analyse")
                continue
            folder = tests.project_folder(project_path)
            if project_path not in files_of:
                files_of[project_path] = list_files(root, folder, pack.SKIP_DIRS)
                found_lock = lockfile.find(root, folder)
                lock_of[project_path] = found_lock.relative_to(root).as_posix() if found_lock else None
            ctx = {"index": index, "files": files_of[project_path], "tests": tests_by_source,
                   "lock_file": lock_of[project_path]}
            chosen = decisions.get(item_id) if decisions.get(item_id) in {r["id"] for r in item["resolutions"]} else None
            computed = computed_resolutions(item["resolutions"], chosen)
            effective_id = chosen or computed[0][0]["id"]
            resolutions = [{"resolution": resolution, "roles": roles, "explicit": bool(resolution["rules"]),
                            "effective": resolution["id"] == effective_id,
                            "result": evaluate(resolution["rules"] or DEFAULT_RULES, seeds, {"path": project_path, "folder": folder}, ctx)}
                           for resolution, roles in computed]
            work.append({"item_id": item_id, "project_path": project_path, "chosen": chosen, "resolutions": resolutions})

        # Replace this stack's rows only: on a repository of both stacks the .NET program's stay.
        for table in ("work_item_impacts", "impact_summaries"):
            cur.execute(f"DELETE FROM {table} WHERE repository_id = %s AND project_path = ANY(%s)", (repository_id, manifests))
        impact_rows, summary_rows = [], []
        for w in work:
            for r in w["resolutions"]:
                entries = r["result"]["entries"]
                impact_rows += [
                    (repository_id, engagement_id, w["item_id"], project_ids.get(w["project_path"]), w["project_path"],
                     r["resolution"]["id"], repository_id, e["file_path"], e["proposed_path"], e["description"], e["action"],
                     e["certainty"], Jsonb(e["reasons"]), Jsonb(sorted({x["ruleId"] for x in e["reasons"]})), Jsonb(e["paths"]),
                     Jsonb(e["details"]), step_execution_id) for e in entries]
                s = summary_of(entries)
                summary_rows.append(
                    (repository_id, engagement_id, w["item_id"], project_ids.get(w["project_path"]), w["project_path"],
                     r["resolution"]["id"], Jsonb(r["roles"]), r["effective"], Jsonb(counts_of(entries)), s["changed"], s["created"],
                     s["to_review"], s["confirmed"], s["possible"], "explicit" if r["explicit"] else "default",
                     Jsonb(r["result"]["known_limits"]), w["chosen"], step_execution_id))
        if impact_rows:
            cur.executemany(
                "INSERT INTO work_item_impacts (repository_id, engagement_id, item_id, project_id, project_path, resolution_id, "
                "file_repository_id, file_path, proposed_path, description, action, certainty, reasons, rule_ids, "
                "traversal_paths, details, source, step_execution_id) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, "
                "%s, %s, %s, %s, 'structural', %s)", impact_rows)
        if summary_rows:
            cur.executemany(
                "INSERT INTO impact_summaries (repository_id, engagement_id, item_id, project_id, project_path, resolution_id, roles, "
                "effective, counts, changed, created, to_review, confirmed, possible, client_changed, client_review, rules_source, "
                "known_limits, decision_resolution_id, stale, step_execution_id) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, "
                "%s, %s, %s, 0, 0, %s, %s, %s, false, %s)", summary_rows)

        # The repository's rollup, over every work item (the .NET ones too), as app/impact/rollup.py recompute().
        cur.execute("SELECT repository_id, item_id, project_path, resolution_id FROM impact_summaries "
                    "WHERE engagement_id = %s AND effective", (engagement_id,))
        effective_set = {tuple(map(str, r)) for r in cur.fetchall()}
        cur.execute("SELECT repository_id, item_id, project_path, resolution_id, file_path, proposed_path, action, source, rule_ids "
                    "FROM work_item_impacts WHERE file_repository_id = %s AND (source = 'client' OR repository_id = %s)",
                    (repository_id, repository_id))
        rolled = []
        for repo, item, project_path, resolution, file_path, proposed, action, source, rule_ids in cur.fetchall():
            if (str(repo), item, project_path, resolution) in effective_set:
                rolled.append((file_path if file_path is not None else "create:" + proposed,
                               {"itemId": item, "projectPath": project_path, "resolutionId": resolution, "action": action,
                                "source": source, "ruleIds": sorted(set(rule_ids))}))
        cur.execute("DELETE FROM file_impact_rollup WHERE repository_id = %s", (repository_id,))
        rollup_rows = [(repository_id, f["fileKey"], Jsonb(f["workItems"]), f["hotspot"], Jsonb(f["conflicts"]),
                        any(i["source"] == "client" for i in f["workItems"])) for f in rollup(rolled)]
        if rollup_rows:
            cur.executemany("INSERT INTO file_impact_rollup (repository_id, file_key, work_items, hotspot, conflicts, "
                            "includes_client) VALUES (%s, %s, %s, %s, %s, %s)", rollup_rows)
        conn.commit()

    eff = [next(r for r in w["resolutions"] if r["effective"]) for w in work]
    changed = {e["file_path"] for r in eff for e in r["result"]["entries"] if e["action"] in CHANGES}
    created = {e["proposed_path"] for r in eff for e in r["result"]["entries"] if e["action"] == "create"}
    return {"summary": f"{len(work)} work item(s); {len(changed)} existing file(s) changed and {len(created)} new under the "
                       f"effective resolutions", "warnings": warnings}
