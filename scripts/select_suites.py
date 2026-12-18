"""Which test suites a change can affect: scripts\\run-suites.ps1 -Since <commit> or -Paths <paths>, and
scripts\\import-client-changes.ps1 for the paths a merge changed.

    python scripts\\select_suites.py --root <repository> --paths-file <file>    one changed path per line
    python scripts\\select_suites.py --root <repository> --all                  every suite
    python scripts\\select_suites.py --root <repository> --all --changed-file <file> --base <ref>
                                                   every suite, but the delivery-tooling tests only if what they
                                                   test changed since <ref> (the full tier)

Prints JSON: {"suites": [{"name", "why", "modules"?, "skip"?}], "none": why nothing runs, or null, "skipped"?}, in
the order run-suites.ps1 runs them. "modules": for "backend tests", the backend test modules to run. "skip" (the
backend suite) and "skipped": [{"module", "why"}], the delivery-tooling tests the full tier leaves out.

The full tier (--all with --changed-file) runs every suite and every test, except the tests of our delivery tooling: a
test module SCRIPT_TESTS names that scripts/our-side-only.txt lists (today test_import_client_changes and
test_update_platform). Each runs only when a script it tests, or the module itself, changed since --base
(run-suites.ps1 gives origin/master and what this checkout has beyond it, uncommitted and untracked files included);
otherwise it is listed as skipped, with that reason. They are long (git and PowerShell runs) and test only those
scripts, which change seldom. Without --changed-file (no such ref here) every one runs.

The rules, by each changed path (relative to the repository, forward slashes):

- documentation: docs/, and any *.md file -> nothing; so does PLATFORM_SOURCE.json, which a delivery rewrites;
- frontend/ -> the frontend tests and the type check;
- step registrations (steps/<step>/registration/, backend/app/steps/*.registration.json), job definitions
  (backend/app/jobs/), the catalog (catalog/), seed data (backend/app/seed/) and migrations (backend/alembic/) ->
  the seed and registration tests and the reproduce check;
- steps/<step>/ otherwise -> that step's tests: its C# test projects and its Python tests;
- techstacks/<id>/ -> that tech stack pack's own tests, and the backend test modules that run the pack;
- a script SCRIPT_TESTS names -> the backend test modules that test it ("backend tests"); any other script -> the
  backend suite;
- one backend test module (backend/tests/test_*.py) -> that module alone ("backend tests"); the reproduce check's
  own module (backend/tests/reproduce_on_scratch.py) -> the reproduce check;
- backend/ otherwise -> the backend suite (it holds the seed and registration tests and every test module above:
  when it runs, they run there, once);
- third_party/code-modernization/ -> its own suite;
- anything else -> every suite: no rule says what it can affect.

Standard library only: it runs before anything else is installed, and on a client's copy of the platform.
"""
import argparse
import json
import re
import sys
from pathlib import Path

SEED_TESTS = ("tests.test_platform_seed", "tests.test_catalog_baseline", "tests.test_catalog_export",
              "tests.test_catalog_corrections")
# The backend test modules that test each script: a change to the script runs them, not the whole backend suite. A
# script not named here runs the whole backend suite. Keep it with the tests: a new test of a script goes here too.
SCRIPT_TESTS = {
    "scripts/run-suites.ps1": ("tests.test_suite_selection",),
    "scripts/select_suites.py": ("tests.test_suite_selection",),
    "scripts/backend_shards.py": ("tests.test_suite_selection", "tests.test_test_time_limit"),
    "scripts/step-programs.ps1": ("tests.test_suite_selection",),
    "scripts/update-platform.ps1": ("tests.test_update_platform", "tests.test_import_client_changes"),
    "scripts/write-platform-source.ps1": ("tests.test_update_platform", "tests.test_import_client_changes"),
    "scripts/our-side-only.txt": ("tests.test_update_platform", "tests.test_import_client_changes"),
    "scripts/import-client-changes.ps1": ("tests.test_import_client_changes",),
    "scripts/preflight.py": ("tests.test_client_install",),
}
# The backend test modules that run a tech stack pack (its discovery, its fingerprint, its signals): a change to a pack
# runs them, with the pack's own tests.
PACK_TESTS = ("tests.test_techstacks", "tests.test_techstack_projects", "tests.test_techstack_fingerprint",
              "tests.test_react_detection")
SHOWN = 3   # paths named in a reason, before "and N more"
_TEST_MODULE = re.compile(r"^backend/tests/(test_[A-Za-z0-9_]+)\.py$")


def suites(root: Path) -> list[dict]:
    """Every suite of the repository, in the order run-suites.ps1 runs them: {name, kind, step?, project?}."""
    out = [{"name": "backend", "kind": "backend"},
           {"name": "backend tests", "kind": "backend-tests"},
           {"name": "seed and registrations", "kind": "seed"},
           {"name": "reproduce", "kind": "reproduce"},
           {"name": "frontend tests", "kind": "frontend-tests"},
           {"name": "frontend type check", "kind": "frontend-types"}]
    steps = root / "steps"
    projects = sorted((p for p in steps.rglob("*Tests.csproj") if not {"bin", "obj"} & set(p.parts)),
                      key=lambda p: str(p).lower()) if steps.is_dir() else []
    for project in projects:
        out.append({"name": f"C# {project.stem}", "kind": "csharp", "step": project.relative_to(steps).parts[0],
                    "project": project.relative_to(root).as_posix()})
    for folder in sorted((p for p in steps.iterdir() if (p / "tests" / "__init__.py").is_file()),
                         key=lambda p: p.name.lower()) if steps.is_dir() else []:
        out.append({"name": f"step {folder.name}", "kind": "step", "step": folder.name})
    packs = root / "techstacks"
    for folder in sorted((p for p in packs.iterdir() if (p / "tests").is_dir()), key=lambda p: p.name.lower()) if packs.is_dir() else []:
        out.append({"name": f"techstack {folder.name}", "kind": "techstack", "stack": folder.name})
    if (root / "third_party" / "code-modernization" / "scripts" / "tests").is_dir():
        out.append({"name": "third_party code-modernization", "kind": "third-party"})
    return out


def _seed(path: str) -> bool:
    parts = path.split("/")
    return (path.startswith(("backend/alembic/", "backend/app/seed/", "backend/app/jobs/", "catalog/"))
            or (len(parts) >= 3 and parts[0] == "steps" and parts[2] == "registration")
            or (path.startswith("backend/app/steps/") and path.endswith(".registration.json")))


def rules(path: str) -> list[tuple[str, str]]:
    """[(what it affects, the rule's words)] for one changed path. "what" is a suite kind, "step:<name>" for one step's
    tests, "tests:<module>,..." for some backend test modules, "none", or "all"."""
    path = path.replace("\\", "/").removeprefix("./")
    if path.startswith("docs/") or path.lower().endswith(".md"):
        return [("none", "documentation")]
    if path == "PLATFORM_SOURCE.json":
        return [("none", "the delivery's record of our commit")]
    found = []
    if _seed(path):
        found += [("seed", "seed data, registrations, the catalog or migrations"),
                  ("reproduce", "seed data, registrations, the catalog or migrations")]
    if path.startswith("frontend/"):
        found += [("frontend-tests", "the frontend"), ("frontend-types", "the frontend")]
    elif path.startswith("steps/"):
        parts = path.split("/")
        if len(parts) >= 2 and not _seed(path):
            found.append((f"step:{parts[1]}", f"step {parts[1]}"))
    elif path.startswith("techstacks/"):
        parts = path.split("/")
        if len(parts) >= 3:
            found.append((f"techstack:{parts[1]}", f"tech stack {parts[1]}"))
        found.append(("tests:" + ",".join(PACK_TESTS), "a tech stack pack, and the backend tests that run it"))
    elif path in SCRIPT_TESTS:
        found.append(("tests:" + ",".join(SCRIPT_TESTS[path]), "a script, and its tests"))
    elif path.startswith("scripts/"):
        found.append(("backend", "a script no test is named for: the whole backend suite"))
    elif m := _TEST_MODULE.match(path):
        found.append((f"tests:tests.{m.group(1)}", "a backend test module"))
    elif path == "backend/tests/reproduce_on_scratch.py":
        found.append(("reproduce", "the reproduce check"))
    elif path.startswith("backend/"):
        found.append(("backend", "the backend"))
    elif path.startswith("third_party/code-modernization/"):
        found.append(("third-party", "third_party/code-modernization"))
    elif not found:
        found.append(("all", "no rule says what it can affect"))
    return found


def _named(paths: list[str]) -> str:
    shown = ", ".join(paths[:SHOWN])
    return shown + (f" and {len(paths) - SHOWN} more" if len(paths) > SHOWN else "")


def select(paths: list[str], root: Path) -> dict:
    """{suites: [{name, why, modules?}], none}: the suites the changed paths can affect, each with why."""
    every = suites(root)
    paths = [p.strip() for p in paths if p.strip()]
    if not paths:
        return {"suites": [], "none": "nothing changed"}
    hits: dict[str, dict[str, list[str]]] = {}          # suite name -> {rule's words: [paths]}
    modules: list[str] = []                             # for "backend tests", in the order found
    for path in paths:
        for what, words in rules(path):
            if what == "none":
                continue
            if what == "all":
                chosen = every
            elif what.startswith("step:"):
                chosen = [s for s in every if s.get("step") == what[5:] and s["kind"] in ("csharp", "step")]
                if not chosen:
                    continue                            # a step with no tests of its own
            elif what.startswith("techstack:"):
                chosen = [s for s in every if s["kind"] == "techstack" and s.get("stack") == what[10:]]
                if not chosen:
                    continue                            # a pack with no tests of its own
            elif what.startswith("tests:"):
                modules += [m for m in what[6:].split(",") if m not in modules]
                chosen = [s for s in every if s["kind"] == "backend-tests"]
            else:
                chosen = [s for s in every if s["kind"] == what]
            for suite in chosen:
                hits.setdefault(suite["name"], {}).setdefault(words, []).append(path)
    # The backend suite holds the seed and registration tests and every backend test module: when it runs, they run
    # there, once.
    if "backend" in hits:
        for part, label in (("seed and registrations", "its seed and registration tests"),
                            ("backend tests", "the test modules named")):
            for words, found in hits.pop(part, {}).items():
                if words not in hits["backend"]:
                    hits["backend"].setdefault(f"{words} ({label})", []).extend(found)
    chosen = []
    for s in every:
        if s["name"] not in hits:
            continue
        entry = {"name": s["name"], "why": "; ".join(f"{words}: {_named(found)}" for words, found in hits[s["name"]].items())}
        if s["kind"] == "backend-tests":
            # A test module the change deleted has nothing left to run.
            entry["modules"] = [m for m in modules if (root / "backend" / (m.replace(".", "/") + ".py")).is_file()]
            if not entry["modules"]:
                continue
            entry["why"] = f"{', '.join(entry['modules'])}: " + entry["why"]
        chosen.append(entry)
    if chosen:
        return {"suites": chosen, "none": None}
    return {"suites": [], "none": f"only documentation changed ({_named(paths)}), or steps without tests of their own"}


def _ours_alone(root: Path) -> set[str]:
    """The paths scripts/our-side-only.txt lists ({} where it is not: an installation)."""
    try:
        text = (root / "scripts" / "our-side-only.txt").read_text(encoding="utf-8-sig")
    except OSError:
        return set()
    return {line.strip() for line in text.splitlines() if line.strip() and not line.strip().startswith("#")}


def delivery_tooling(root: Path) -> dict[str, list[str]]:
    """{test module: [the scripts it tests]} for each test of our delivery tooling here: a module SCRIPT_TESTS names
    whose file scripts/our-side-only.txt lists."""
    ours = _ours_alone(root)
    out: dict[str, list[str]] = {}
    for script, modules in SCRIPT_TESTS.items():
        for module in modules:
            path = "backend/" + module.replace(".", "/") + ".py"
            if path in ours and (root / path).is_file():
                out.setdefault(module, []).append(script)
    return dict(sorted(out.items()))


def delivery_skips(root: Path, changed: list[str], base: str) -> list[dict]:
    """[{module, why}]: the delivery-tooling tests the full tier leaves out, because neither a script they test nor
    the module itself is among the paths changed since `base`."""
    changed_set = {p.strip().replace("\\", "/").removeprefix("./") for p in changed if p.strip()}
    out = []
    for module, scripts in delivery_tooling(root).items():
        own = "backend/" + module.replace(".", "/") + ".py"
        if changed_set & {own, *scripts}:
            continue
        out.append({"module": module,
                    "why": f"delivery tooling: neither the scripts it tests ({', '.join(scripts)}) nor the module "
                           f"itself changed since {base}"})
    return out


def select_all(root: Path, changed: list[str] | None = None, base: str = "origin/master") -> dict:
    """Every suite. With `changed` (the full tier: the paths changed since `base`), the backend suite leaves out the
    delivery-tooling tests nothing they test changed for (delivery_skips), listed in "skip" and "skipped"."""
    # The backend suite holds the seed and registration tests and every backend test module.
    chosen = [{"name": s["name"], "why": "every suite"} for s in suites(root) if s["kind"] not in ("seed", "backend-tests")]
    result = {"suites": chosen, "none": None}
    if changed is not None:
        skipped = delivery_skips(root, changed, base)
        for entry in chosen:
            if entry["name"] == "backend" and skipped:
                entry["skip"] = skipped
                entry["why"] = f"every suite, but {len(skipped)} delivery-tooling test module(s) (below)"
        result["skipped"] = skipped
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python scripts\\select_suites.py", description=__doc__.split("\n\n")[0])
    parser.add_argument("--root", required=True, help="the repository")
    parser.add_argument("--paths-file", help="the changed paths, one per line (UTF-8)")
    parser.add_argument("--all", action="store_true", help="every suite")
    parser.add_argument("--changed-file", help="with --all: the paths changed since --base, one per line (UTF-8); the "
                                               "delivery-tooling tests run only if what they test is among them")
    parser.add_argument("--base", default="origin/master", help="with --changed-file: what the paths changed since")
    args = parser.parse_args(argv)
    root = Path(args.root)
    if args.all:
        changed = None
        if args.changed_file:
            changed = Path(args.changed_file).read_text(encoding="utf-8-sig").splitlines()
        result = select_all(root, changed, args.base)
    else:
        text = Path(args.paths_file).read_text(encoding="utf-8-sig") if args.paths_file else ""
        result = select(text.splitlines(), root)
    sys.stdout.write(json.dumps(result, indent=2) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
