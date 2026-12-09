"""The npm tech stack's dependency graph, in the shape of `hierarchy_nodes` and `hierarchy_edges` rows
(backend/app/models.py HierarchyNode, HierarchyEdge; docs/37-DEPENDENCY-HIERARCHY.md).

The graph is drawn from package.json and the lock file alone, with no registry lookup:

- a **project** node for each npm project, a root;
- a **package** node for each package reachable from a project's declared packages, at the version the lock file holds;
- a `package_reference` edge from a project to each package it declares (the range as written, the line in package.json),
  a `project_reference` edge instead when the declared name is another project of the repository (a workspace package);
- a `package_dependency` edge from a package to each package the lock file says it depends on.

The lock file records versions and dependencies by package name, so a package that is installed at two versions (nested
node_modules) is one node here, at the version the lock file lists first. A package that a project declares but the lock
file does not hold is a node that was not checked, with the reason. A dependency that is absent from the lock file (an
optional one this platform did not install) is left out.

Pure: no database, no network, no files. `hierarchy.py` reads the repository and the database and writes the rows.
"""
import re

MAX_PACKAGES = 5000
ORIGIN_BASIS = "an npm package, from the registry or the client's mirror"
LOCKFILE = "lockfile"
SECTIONS = ("dependencies", "devDependencies", "peerDependencies", "optionalDependencies")
LOCAL_SPECS = ("workspace:", "file:", "link:")
# Worst first, as dependency-assessment orders outcomes.
OUTCOME_ORDER = ("no_compatible_version", "upgrade_breaking", "framework_provided", "unknown", "upgrade_safe", "current")
APP_SCRIPTS = ("start", "build", "dev")


def project_node_id(path: str) -> str:
    return f"project:{path}"


def package_node_id(name: str, version: str | None) -> str:
    return f"package:{name.lower()}@{version.lower() if version else 'unresolved'}"


def declaration_lines(package_json_text: str) -> dict[str, int]:
    """{package name: line in package.json} of each declared package, from the first dependency section that names it."""
    found: dict[str, int] = {}
    section = None
    for number, line in enumerate(package_json_text.splitlines(), start=1):
        heading = re.match(r'^\s*"(dependencies|devDependencies|peerDependencies|optionalDependencies)"\s*:\s*\{', line)
        if heading:
            rest = line[heading.end():]
            # A section written on one line ("dependencies": {} or {"a": "1"}) names its entries and closes here.
            for entry in re.finditer(r'"([^"]+)"\s*:', rest.split("}", 1)[0]):
                found.setdefault(entry.group(1), number)
            section = None if "}" in rest else heading.group(1)
            continue
        if section and re.match(r"^\s*\}", line):
            section = None
            continue
        entry = re.match(r'^\s*"([^"]+)"\s*:', line)
        if section and entry:
            found.setdefault(entry.group(1), number)
    return found


def project_kind(project: dict) -> tuple[str, str]:
    """(kind, why): an application when it is a React project or has a start, build or dev script; a workspace root with
    neither is other; any other npm project is a library."""
    scripts = set(project.get("scripts") or [])
    if project.get("framework") == "react":
        return "application", "a React project"
    started = sorted(scripts & set(APP_SCRIPTS))
    if started:
        return "application", f"has a {started[0]} script"
    if project.get("is_workspace_root"):
        return "other", "a workspace root with no application of its own"
    return "library", "no start, build or dev script"


def _findings(row: dict | None) -> dict | None:
    """dependency-assessment's findings for a package one project declares (its package_assessments row), or None.
    Two projects' findings for one package are combined by _merge."""
    if row is None:
        return None
    out = {"outcome": row["outcome"], "outdated": row["outcome"] in ("upgrade_safe", "upgrade_breaking"),
           "deprecated": bool(row.get("deprecated")), "vulnerable": False}
    if row.get("outcome_reason"):
        out["outcomeReason"] = row["outcome_reason"]
    if row.get("recommended_version"):
        out["recommendedVersion"] = row["recommended_version"]
    return out


def _rank(outcome: str) -> int:
    return OUTCOME_ORDER.index(outcome) if outcome in OUTCOME_ORDER else len(OUTCOME_ORDER)


def _merge(first: dict | None, second: dict) -> dict:
    """The findings of a package that two projects declare: the worse outcome, and any flag either has."""
    if first is None:
        return second
    worse = first if _rank(first["outcome"]) <= _rank(second["outcome"]) else second
    return {**worse, "outdated": first["outdated"] or second["outdated"], "deprecated": first["deprecated"] or second["deprecated"],
            "vulnerable": first["vulnerable"] or second["vulnerable"]}


def _prune(value: dict) -> dict:
    return {k: v for k, v in value.items() if v is not None}


def build(projects: list[dict], assessments: dict[tuple[str, str], dict] | None = None,
          max_packages: int = MAX_PACKAGES) -> dict:
    """The graph of a repository's npm projects.

    `projects`: [{"project_id", "parsed" (the pack's parse() record), "lock" (lockfile.parse() result or None),
    "lines" ({package name: line} or {})}]. `assessments`: {(project path, package name): a package_assessments row as
    {"outcome", "outcome_reason", "recommended_version", "deprecated"}}.

    Returns {"nodes", "edges", "warnings"}: nodes and edges as dicts with the keys the tables hold, and `detail`
    as the JSON the tables' `detail` column holds. Sorted, so the same repository always gives the same rows.
    """
    assessments = assessments or {}
    nodes: dict[str, dict] = {}
    edges: dict[tuple[str, str, str], dict] = {}
    warnings: list[str] = []
    by_name = {p["parsed"]["name"]: p["parsed"]["relative_path"] for p in projects}
    packages_added = 0
    limit_reached = False

    def add_edge(source: str, target: str, kind: str, resolution: str, requested: str | None = None,
                 declared: tuple[str, int | None] | None = None, closes_cycle: bool = False) -> None:
        detail = _prune({"from": source, "to": target, "kind": kind, "resolution": resolution, "versionRequested": requested,
                         "frameworks": [], "closesCycle": closes_cycle,
                         "declaredAt": _prune({"filePath": declared[0], "line": declared[1]}) if declared else None})
        edges.setdefault((source, target, kind), {"from_node": source, "to_node": target, "kind": kind,
                                                  "resolution": resolution, "closes_cycle": closes_cycle, "detail": detail})

    def package_node(name: str, version: str | None, transitive: bool, findings: dict | None, lock_kind: str | None) -> str:
        node_id = package_node_id(name, version)
        if node_id in nodes:
            node = nodes[node_id]
            if not transitive:
                node["detail"]["package"]["transitive"] = False
            if findings:
                node["detail"]["package"]["findings"] = _merge(node["detail"]["package"].get("findings"), findings)
            return node_id
        checked = version is not None
        reason = None if checked else "no lock file holds this package, so the installed version is not known"
        package = _prune({"packageId": name, "version": version, "origin": "external", "originBasis": ORIGIN_BASIS,
                          "transitive": transitive, "findings": findings,
                          "dependenciesResolution": LOCKFILE if checked and lock_kind else None,
                          "dependenciesNotCheckedReason": None if checked else reason})
        detail = _prune({"id": node_id, "type": "package", "name": name, "status": "checked" if checked else "not_checked",
                         "notCheckedReason": reason, "package": package})
        nodes[node_id] = {"node_id": node_id, "node_type": "package", "name": name, "status": detail["status"],
                          "is_root": False, "project_id": None, "detail": detail}
        return node_id

    for project in sorted(projects, key=lambda p: p["parsed"]["relative_path"]):
        parsed, lock = project["parsed"], project.get("lock")
        path = parsed["relative_path"]
        kind, why = project_kind(parsed)
        node_id = project_node_id(path)
        project_detail = _prune({"projectId": project.get("project_id"), "path": path, "kind": kind, "kindBasis": why,
                                 "targetFrameworks": [], "projectFormat": "unknown", "packageManagement": "npm"})
        nodes[node_id] = {"node_id": node_id, "node_type": "project", "name": parsed["name"], "status": "checked",
                          "is_root": True, "project_id": project.get("project_id"),
                          "detail": {"id": node_id, "type": "project", "name": parsed["name"], "status": "checked",
                                     "project": project_detail}}
        installed = (lock or {}).get("installed", {})
        children: dict[str, list[str]] = {}
        for parent, child in (lock or {}).get("edges", []):
            children.setdefault(parent, []).append(child)
        if lock is None and parsed["packages"]:
            warnings.append(f"{path}: no lock file, so its packages are shown at no version and without their own dependencies")

        stack_from_roots: list[tuple[str, str]] = []
        for declared in parsed["packages"]:
            name = declared["package_name"]
            raw = declared["version_raw"]
            line = (project.get("lines") or {}).get(name)
            if name in by_name and by_name[name] != path and (raw is None or raw.startswith(LOCAL_SPECS) or name not in installed):
                add_edge(node_id, project_node_id(by_name[name]), "project_reference", "declared", raw, (path, line))
                continue
            version = installed.get(name)
            findings = _findings(assessments.get((path, name)))
            if packages_added >= max_packages:
                limit_reached = True
                continue
            before = len(nodes)
            target = package_node(name, version, False, findings, (lock or {}).get("kind"))
            packages_added += len(nodes) - before
            add_edge(node_id, target, "package_reference", "declared", raw, (path, line))
            stack_from_roots.append((name, target))

        # Depth first through the lock file's dependencies, each package expanded once. An edge to a package that is on
        # the path being walked closes a cycle: it is recorded and not followed.
        expanded: set[str] = set()
        for name, target in stack_from_roots:
            if target in expanded or nodes[target]["status"] != "checked":
                continue
            on_path = [target]
            expanded.add(target)
            frames = [(target, iter(sorted(set(children.get(name, [])))))]
            while frames:
                parent_id, remaining = frames[-1]
                child = next(remaining, None)
                if child is None:
                    frames.pop()
                    on_path.pop()
                    continue
                version = installed.get(child)
                if version is None:
                    continue
                child_id = package_node_id(child, version)
                if child_id in on_path:
                    add_edge(parent_id, child_id, "package_dependency", LOCKFILE, closes_cycle=True)
                    continue
                if child_id not in nodes:
                    if packages_added >= max_packages:
                        limit_reached = True
                        continue
                    packages_added += 1
                    package_node(child, version, True, None, (lock or {}).get("kind"))
                add_edge(parent_id, child_id, "package_dependency", LOCKFILE)
                if child_id not in expanded:
                    expanded.add(child_id)
                    on_path.append(child_id)
                    frames.append((child_id, iter(sorted(set(children.get(child, []))))))

    if limit_reached:
        warnings.append(f"the graph reached its limit of {max_packages} packages: some dependencies are not shown")
    return {"nodes": [nodes[k] for k in sorted(nodes)], "edges": [edges[k] for k in sorted(edges)],
            "warnings": warnings}
