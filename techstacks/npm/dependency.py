"""The npm tech stack's dependency assessment, written to the database: one `package_assessments` row per project and direct
package, and the lock file's installed version of each as a `project_packages` row declared by `lockfile`.

Called by the dependency-assessment step's dispatcher (steps/step-003-fingerprinting/dispatch.py) after the .NET program has
run, and only when this stack is switched on and the repository has npm projects. It replaces only the npm projects' rows,
so it never touches a .NET one. The registry is the one the machine is configured for (npm_registry.py); one that cannot be
reached gives `unknown` rows with the reason, and a warning, never a silent "current".

What a registry said is kept in `package_lookup_cache` (tech_stack_id 'npm', keyed by the registry's normalised address
and the package) and reused for CACHE_TTL_HOURS, as the .NET program does with its own lookups; the .NET readers of that
table ask only for .NET rows. The packages not in the cache are asked together, LOOKUP_CONCURRENCY at a time, and a
registry that cannot be reached at all is not asked again in the same run: every other package of it gets the same
reason at once, instead of each waiting out the timeout.

The assessment itself is assess.py; this module reads the repository and the database and writes the rows.
"""
import importlib.util
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

_PACK = importlib.util.spec_from_file_location("npm_pack__pack", Path(__file__).with_name("_pack.py"))
pack = sys.modules.setdefault(_PACK.name, importlib.util.module_from_spec(_PACK))
if not hasattr(pack, "load"):
    _PACK.loader.exec_module(pack)

CACHE_TTL_HOURS = 24
LOOKUP_CONCURRENCY = 8

ASSESSMENT_COLUMNS = (
    "id", "repository_id", "project_id", "tech_stack_id", "package_id", "current_version", "recommended_version",
    "outcome", "outcome_reason", "classification_method", "deprecated", "deprecation_replacement", "deprecation_scope",
    "latest_public_version", "feed_source", "feed_name", "feed_url", "confidence", "package_kind", "not_in_client_feed",
)


def _cached(cur, registry, wanted: set[tuple[str, str]]) -> dict[tuple[str, str], object]:
    """{(registry address, name): PackageInfo} for the wanted packages the cache answered within its TTL."""
    if not wanted:
        return {}
    cur.execute(
        "SELECT feed_url_normalised, package_id, metadata FROM package_lookup_cache "
        "WHERE tech_stack_id = 'npm' AND feed_url_normalised = ANY(%s) AND package_id = ANY(%s) "
        "AND fetched_at > now() - make_interval(hours => %s)",
        (sorted({registry.normalised(a) for a, _n in wanted}), sorted({n for _a, n in wanted}), CACHE_TTL_HOURS))
    by_feed = {(feed, name): meta for feed, name, meta in cur.fetchall()}
    found = {}
    for address, name in wanted:
        meta = by_feed.get((registry.normalised(address), name))
        if meta is not None:
            found[(address, name)] = registry.PackageInfo(name=name, latest=meta.get("latest"),
                                                          versions=dict(meta.get("versions") or {}),
                                                          registry=registry.normalised(address))
    return found


def _ask(registry, wanted: dict[tuple[str, str], object], opener) -> dict[tuple[str, str], tuple]:
    """{(registry address, name): (PackageInfo or None, reason or None)}, asked concurrently. After a registry proves
    unreachable, the packages not yet asked of it get its reason without asking."""
    down: dict[str, str] = {}
    lock = threading.Lock()

    def one(key):
        address, name = key
        with lock:
            if address in down:
                return key, (None, down[address])
        try:
            return key, (registry.lookup(wanted[key], name, opener), None)
        except registry.Unavailable as exc:
            if exc.unreachable:
                with lock:
                    down.setdefault(address, f"{exc} (not asked again in this run)")
            return key, (None, str(exc))

    if not wanted:
        return {}
    with ThreadPoolExecutor(max_workers=min(LOOKUP_CONCURRENCY, len(wanted))) as workers:
        return dict(workers.map(one, sorted(wanted)))


def run(database_url: str, repository_id: str, step_execution_id: str | None = None, job_dir: str | None = None,
        opener=None, environ=None, home: Path | None = None) -> dict:
    """Assesses the repository's npm projects. Returns {"projects", "assessments", "unknown", "warnings", "summary"}.

    `opener`, `environ` and `home` are test seams (a local registry, the environment and the user's folder); the step
    passes none of them. `job_dir` is accepted as every hook accepts it, and unused here."""
    discovery, lockfile, registry, assess, semver = (pack.load(n) for n in (
        "discovery", "lockfile", "npm_registry", "assess", "semver"))
    shipped = pack.deprecated_packages()
    with pack.connect(database_url) as conn, conn.cursor() as cur:
        root = Path(pack.repository(cur, repository_id)[0])
        recorded = pack.npm_projects(cur, repository_id)

        # Read every project first, so the registry is asked once, together, for every package of every project.
        projects = []
        no_lock = []
        configs: dict[tuple[str, str], object] = {}           # (registry address, name) -> the config to ask it with
        for project_id, relative in recorded:
            file = root / relative
            if not file.is_file():
                continue
            parsed = discovery.DISCOVERY.parse(file, root)
            if parsed["parse_status"] == "failed":
                continue
            folder = pack.project_folder(relative)
            config = registry.configuration(root, folder, environ, home)
            installed = lockfile.installed_for(root, folder)
            if installed is None:
                no_lock.append(relative)
            for name in assess.registry_names(parsed, semver):
                configs.setdefault((config.registry_for(name), name), config)
            projects.append((project_id, parsed, config, installed))

        answers: dict[tuple[str, str], tuple] = {key: (info, None) for key, info in _cached(cur, registry, set(configs)).items()}
        asked = _ask(registry, {k: c for k, c in configs.items() if k not in answers}, opener)
        answers.update(asked)

        rows: list[dict] = []
        lock_rows: list[tuple] = []
        for project_id, parsed, config, installed in projects:
            rows.extend(assess.assess(
                str(repository_id), project_id, parsed,
                lambda name, config=config: answers[(config.registry_for(name), name)], installed,
                lambda name, config=config: registry.normalised(config.registry_for(name)), shipped, semver))
            if installed:
                direct = {p["package_name"] for p in parsed["packages"]}
                lock_rows += [(project_id, name, version) for name, version in sorted(installed["installed"].items())
                              if name in direct]

        warnings: list[str] = []
        unreachable = sorted({reason for _info, reason in answers.values() if reason})
        warnings += unreachable[:3]
        if len(unreachable) > 3:
            warnings.append(f"and {len(unreachable) - 3} more registry problem(s)")
        if no_lock:
            warnings.append("no lock file for " + ", ".join(no_lock[:3]) + (f" and {len(no_lock) - 3} more" if len(no_lock) > 3 else "")
                            + ": versions are the lowest the declared ranges name")

        fresh = [(registry.normalised(address), name, sorted(info.versions),
                  {"latest": info.latest, "versions": info.versions})
                 for (address, name), (info, reason) in sorted(asked.items()) if info is not None and reason is None]
        if fresh:
            from psycopg.types.json import Jsonb
            cur.executemany(
                "INSERT INTO package_lookup_cache (feed_url_normalised, package_id, versions, metadata, fetched_at, "
                "lookup_rule, tech_stack_id) VALUES (%s, %s, %s, %s, now(), 1, 'npm') "
                "ON CONFLICT (feed_url_normalised, package_id) DO UPDATE SET versions = EXCLUDED.versions, "
                "metadata = EXCLUDED.metadata, fetched_at = EXCLUDED.fetched_at "
                "WHERE package_lookup_cache.tech_stack_id = 'npm'",       # never a .NET row of the same address
                [(feed, name, Jsonb(versions), Jsonb(meta)) for feed, name, versions, meta in fresh])

        project_ids = [pid for pid, _ in recorded]
        cur.execute("DELETE FROM package_assessments WHERE repository_id = %s AND tech_stack_id = 'npm'", (repository_id,))
        cur.execute("DELETE FROM project_packages WHERE declaration_source = 'lockfile' AND project_id = ANY(%s::uuid[])",
                    (project_ids,))
        if rows:
            cur.executemany(
                f"INSERT INTO package_assessments ({', '.join(ASSESSMENT_COLUMNS)}, step_execution_id, assessed_at) "
                f"VALUES ({', '.join(['%s'] * len(ASSESSMENT_COLUMNS))}, %s, now())",
                [(*[row[c] for c in ASSESSMENT_COLUMNS], step_execution_id) for row in rows])
        if lock_rows:
            cur.executemany(
                "INSERT INTO project_packages (id, project_id, tech_stack_id, package_name, version_raw, declaration_source, "
                "is_malformed) VALUES (gen_random_uuid(), %s, 'npm', %s, %s, 'lockfile', false) "
                "ON CONFLICT (project_id, package_name, declaration_source) DO UPDATE SET version_raw = EXCLUDED.version_raw",
                lock_rows)
        conn.commit()
    unknown = sum(1 for r in rows if r["outcome"] == "unknown")
    return {"projects": len(recorded), "assessments": len(rows), "unknown": unknown, "warnings": warnings,
            "summary": f"{len(rows)} package assessment(s) for {len(recorded)} project(s), {unknown} unknown"}
