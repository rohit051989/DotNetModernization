"""The npm dependency assessment: for each direct package of a project, how far it is behind the registry's latest and
whether it is deprecated, in the shape of a `package_assessments` row (backend/app/models.py PackageAssessment).

The outcome vocabulary is the table's own, read the way it reads for NuGet where it fits: `current` (installed is the
latest or newer), `upgrade_safe` (a patch or minor release is available), `upgrade_breaking` (a major release is), and
`unknown` (the registry cannot say, or the version is not a plain version). The classification is by version distance
alone, so it is always `semver_heuristic` and its confidence is stated as such: npm has no API diff here.

What package.json declares decides what is asked:
- a version or range (`^17.0.2`, `~4.1`, `>=3 <5`) is a registry package;
- an alias (`npm:other@^1.2.0`) is the registry package it names;
- a dist-tag (`latest`, `next`, `*`, `x`) is a registry package whose version only the lock file knows;
- anything else (`workspace:*`, `file:`, `link:`, a git reference, a URL, `owner/repo`) is not a registry package and
  is never asked of the registry.

Pure given a lookup function: no database, no network of its own. `lookup(name)` returns (PackageInfo or None when the
registry does not know the package, a reason it could not be asked or None); the caller keeps one answer per package.
"""
import hashlib
import re

RUNTIME_SECTIONS = ("dependencies", "peerDependencies", "optionalDependencies")
_TAG = re.compile(r"^(?:\*|[xX]|[A-Za-z][\w.-]*)$")


def row_id(repository_id: str, project_id: str, package: str) -> str:
    return hashlib.sha256(f"{repository_id}|{project_id}|{package}".encode("utf-8")).hexdigest()


def declared_as(name: str, version_text: str | None, semver) -> tuple[str, str, str]:
    """(kind, the registry package to ask about, the version text to read): kind is "range", "tag" or "local"."""
    text = (version_text or "").strip()
    if text.startswith("npm:"):                      # npm:other@^1.2.0, npm:@scope/other@1.0.0, npm:other
        target = text[4:]
        at = target.rfind("@")
        if at > 0:
            return ("range" if semver.parse(target[at + 1:]) else "tag"), target[:at], target[at + 1:]
        return "tag", target, ""
    if semver.parse(text):
        return "range", name, text
    if not text or _TAG.match(text):
        return "tag", name, text
    return "local", name, text


def _base_row(name: str, kind: str, registry_url: str | None) -> dict:
    return {
        "package_id": name, "current_version": None, "recommended_version": None, "outcome": "unknown",
        "outcome_reason": None, "classification_method": "semver_heuristic", "deprecated": False,
        "deprecation_replacement": None, "deprecation_scope": None, "latest_public_version": None,
        "feed_source": "npm_registry", "feed_name": registry_url.split("//", 1)[-1].split("/", 1)[0] if registry_url else None,
        "feed_url": registry_url, "confidence": 0.30, "package_kind": kind, "not_in_client_feed": False,
    }


def assess_package(package: dict, installed: dict | None, lookup, registry_for, shipped: dict, semver) -> dict:
    """One row (without ids) for one declared package. `package` is the pack's parse() package record."""
    name = package["package_name"]
    declared = package["version_raw"]
    kind, target, text = declared_as(name, declared, semver)
    row = _base_row(name, "runtime" if package["declaration_source"] in RUNTIME_SECTIONS else "build",
                    registry_for(target))
    locked = (installed or {}).get("installed", {})
    from_lock = locked.get(name) or (locked.get(target) if target != name else None)
    if from_lock:
        current, source = from_lock, "the lock file"
    elif kind == "range":
        current, source = ".".join(str(n) for n in semver.parse(text)[:3]), "the range declared in package.json"
    else:
        current, source = None, None
    row["current_version"] = current

    if package["is_malformed"] or kind == "local":
        row["outcome_reason"] = (f"declared as {declared!r}, which is not a registry version "
                                 "(a workspace, file, link or git reference, or a URL)")
        return row
    if kind == "tag" and current is None:
        row["outcome_reason"] = (f"declared as the registry tag {declared!r}: the installed version is whatever the tag "
                                 "named at install time, and no lock file records it")
        return row

    info, unavailable = lookup(target)
    # Deprecation: the registry's notice for the installed version first, then the shipped list of known packages.
    notice = info.versions.get(current) if info is not None else None
    if notice is not None:
        row["deprecated"] = True
        row["deprecation_scope"] = "package" if (info.latest and info.versions.get(info.latest)) else "version"
    elif target in shipped:
        row["deprecated"] = True
        row["deprecation_scope"] = "package"
    if row["deprecated"] and target in shipped:
        row["deprecation_replacement"] = shipped[target]["replacement"]

    if unavailable:
        row["outcome_reason"] = f"the registry could not be asked ({unavailable}); version {current} taken from {source}"
        return row
    if info is None:
        row["outcome_reason"] = "the registry does not know this package (a private or local package, or a mirror without it)"
        return row
    row["latest_public_version"] = info.latest
    distance = semver.distance(current, info.latest)
    if distance is None:
        row["outcome_reason"] = f"{current} is not a plain version, so it cannot be compared with {info.latest}"
        return row
    if distance in ("same", "ahead"):
        row.update(outcome="current", confidence=1.0 if distance == "same" else 0.9,
                   outcome_reason=f"{current} (from {source}) is the registry's latest, {info.latest}, or newer")
    elif distance == "major":
        row.update(outcome="upgrade_breaking", recommended_version=info.latest, confidence=0.60,
                   outcome_reason=f"{current} (from {source}) is a major version behind {info.latest}: expect breaking changes")
    else:
        row.update(outcome="upgrade_safe", recommended_version=info.latest, confidence=0.80,
                   outcome_reason=f"{current} (from {source}) is a {distance} release behind {info.latest}")
    return row


def assess(repository_id: str, project_id: str, project: dict, lookup, installed: dict | None, registry_for,
           shipped: dict, semver) -> list[dict]:
    """Rows for one project's direct packages, ready to insert (with id, repository_id, project_id, tech_stack_id).

    `project` is the pack's parse() result, `installed` lockfile.installed_for()'s result or None, `registry_for(name)`
    the normalised registry address the package is asked from, and `shipped` the pack's deprecated-packages list. A
    package named in several sections of package.json gets one row, from the section that matters most at runtime."""
    ordered = sorted(project["packages"], key=lambda p: (p["declaration_source"] not in RUNTIME_SECTIONS,
                                                        p["declaration_source"], p["package_name"]))
    rows, done = [], set()
    for package in ordered:
        name = package["package_name"]
        if name in done:
            continue
        done.add(name)
        row = assess_package(package, installed, lookup, registry_for, shipped, semver)
        rows.append({"id": row_id(repository_id, str(project_id), name), "repository_id": repository_id,
                     "project_id": project_id, "tech_stack_id": "npm", **row})
    return rows


def registry_names(project: dict, semver) -> set[str]:
    """The registry packages assess() may ask about for this project: what the caller looks up ahead, together."""
    names = set()
    for package in project["packages"]:
        if package["is_malformed"]:
            continue
        kind, target, _text = declared_as(package["package_name"], package["version_raw"], semver)
        if kind != "local":
            names.add(target)
    return names
