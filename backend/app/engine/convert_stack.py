"""Preparing the conversion of a repository whose projects are all of another tech stack (React / npm).

`convert.prepare` hands over here when the repository has projects of that stack and none of .NET: a branch `conversion/<n>`
and its worktree from the commit discovery scanned, both engines' inputs (app.engine.inputs.stack) committed as the platform,
the conversion record and the runbook, in the same places and with the same record as a .NET conversion, so the Conversion
tab, the status and the refresh rules are the same. A repository with .NET projects keeps its .NET conversion exactly as
before; its npm projects are not prepared (a repository that holds both is a later decision).

What is not here: the platform's package step (no package is changed before the engine starts; package changes go to the
engine as instructions), the conversion's scope (a project left out), the assessment addendum, and verification of the result.
"""
import datetime
from pathlib import Path

from sqlalchemy import text

from app import models
from app.conversion import gitops
from app.engine import convert, engines, siblings
from app.engine.inputs import build_both, selfcontained, stack as stack_inputs, write
from app.experiment import instrument
from app.results import last_scan

MAX_ROUNDS = convert.MAX_ROUNDS


def stack_of(db, repository: models.Repository) -> str | None:
    """The tech stack a repository's conversion is prepared for by this module: the one other stack it has projects of when it
    has none of .NET, switched on; else None (the .NET preparation)."""
    from app.techstacks import registry as stack_registry

    rows = dict(db.execute(text("""
        SELECT coalesce(tech_stack_id, 'dotnet'), count(*) FROM projects WHERE repository_id = :r GROUP BY 1"""),
                {"r": repository.id}).all())
    if rows.get("dotnet"):
        return None
    enabled = {s.id for s in stack_registry.registry().enabled if not s.built_in}
    return next((s for s in sorted(rows) if s in enabled and rows[s]), None)


def goal_for(model: dict) -> str:
    target = model["engagement"]["target_framework"]
    return f"Upgrade this application's React / npm projects to {target} and make the application ready to run on OpenShift."


def commands_of(model: dict) -> dict:
    c = stack_inputs.commands(model)
    return {"install": c["install"], "build": c["build"], "test": c["test"]}


def opening(record: dict, engine: str) -> str:
    """The first message of an npm conversion: the goal, how to work, and what done means, in each engine's mechanics."""
    from app.engine.inputs import claude

    own = (record.get("engines") or {}).get(engine) or {}
    c = record["commands"]
    if engine == engines.CLAUDE:
        instructions = own.get("instructions") or claude.INSTRUCTIONS
        reading = [f"- Follow {instructions}: it gives the plan (the work items in order, each a skill in {claude.SKILLS_DIR}) and the "
                   f"rules. Read {claude.INPUTS_DIR}/decision-sheet.md before the first work item.",
                   "- Commit each work item on its own, naming it; never push, rebase or amend."]
    else:
        reading = ["- Follow .github/copilot-instructions.md. Read the work items under .github/upgrades/skills, one file each, in the "
                   "order .github/platform-inputs/decision-sheet.md gives, and the decision sheet itself, before the first one.",
                   "- Commit each work item on its own, naming it; never push, rebase or amend."]
    return "\n".join([
        record["goal"].strip(), "", "How to work:", *reading,
        "- Every work item names, by path, the existing files it concerns. Open those files by their paths; do not search for "
        "them, and never create a file the instructions say already exists.",
        "- Never suppress a warning or an error to make a check pass: no @ts-ignore, @ts-expect-error, eslint-disable comment, "
        "lowered TypeScript strictness or skipped test.",
        "- Work on the current branch and do not create another branch.",
        "- Keep every test, and the code it uses, unless an instruction says a decision chose otherwise.",
        "", "You are done only when all of these hold. Before you report done:",
        f"1. Build with `{c['build']}` with 0 errors.",
        f"2. Run `{c['test']}`. Every test must pass. Do not weaken, skip or delete any test. If a test file must change, keep the "
        "change minimal and list each change with its reason.",
        "3. Confirm that every JSON configuration file in the repository (package.json, tsconfig, lint and build settings) "
        "still parses.",
        f"If any of these fails, fix it and run all three again, at most {MAX_ROUNDS} times; then report what still fails.",
        "Every result you report must be from the final state of the code. If you change anything after a check, run all "
        "three checks again, and report only the results of that last run.",
        "Report each result with the command you ran and a summary of its output.",
    ])


def runbook_values(record: dict) -> dict:
    c = record["commands"]
    return {"install_command": c["install"], "build_command": c["build"], "test_command": c["test"]}


def prepare(db, engagement_id: str, slug: str, stack_id: str, *, baseline: str | None = None, goal: str | None = None,
            when_run: str = "new", mode: str | None = None, owner_user_id=None) -> dict:
    """Prepares the repository's conversion of one other tech stack. `when_run` is as convert.prepare's: "keep" (a rescan)
    refreshes an unrun latest conversion in place and leaves a run one; "new" refreshes an unrun one, else starts the next;
    "next" always starts a new one. `mode`: the conversion's mode (app.engine.modes), ai-assistant or None (every input
    set): its inputs are written. `owner_user_id`: whose conversion it is (convert.prepare): only their conversions here
    are refreshed, and a new one's number comes from the database."""
    repository = convert._repository(db, engagement_id, slug)
    if refused := last_scan.refusal(db, repository.id):
        raise convert.ResultsMixed(refused)
    root = Path(repository.local_path)
    latest = (convert.owner_records(repository, owner_user_id) or [None])[-1]
    base = gitops.git(root, "rev-parse", baseline or repository.ingest_commit_sha or "HEAD").strip()

    latest_state = convert.worktree_state(Path(latest["worktree"]), latest["baseline"]) if latest is not None else None
    run_because = convert.not_run_because(latest_state) if latest is not None else None
    refresh = latest is not None and run_because is None and when_run != "next"
    if latest is not None and run_because is not None and when_run == "keep":
        details = (latest_state["tracked"] if latest_state["tracked"] and not latest_state["commits"] and latest_state["onBaseline"] else [])
        return {**latest, "action": "kept", "keptBecause": "tracked changes" if details else "run",
                "reason": f"conversion {latest['number']} kept as it is: {run_because}. "
                          + ("A rescan prepares it again once they are gone." if details else
                             "A rescan does not start another: start the next conversion from the UI."),
                "reasonDetails": details}

    model = stack_inputs.collect(db, repository, stack_id)
    goal = goal or (latest or {}).get("goal") or goal_for(model)
    if convert.worktree_inside(convert.conversions_dir(engagement_id, slug), root):
        raise ValueError(f"{convert.conversions_dir(engagement_id, slug)} would be inside the registered checkout")
    number = latest["number"] if refresh else convert.new_number(db, repository, owner_user_id)
    folder = convert.conversions_dir(engagement_id, slug) / str(number)
    worktree = folder / "wt"
    branch = f"conversion/{number}"
    hazards = convert._outside_context(folder)

    if refresh:
        # A person's untracked file where the new inputs would be written is never overwritten.
        warned: list = []
        files, _ = build_both(model, root, warned, mode)
        written_paths = {p for f in files.values() for p in f}
        in_the_way = sorted(p for p in latest_state["untracked"] if p in written_paths)
        if in_the_way:
            why = (f"conversion {latest['number']} kept as it is: {len(in_the_way)} untracked file(s) in its worktree sit where the "
                   f"new inputs would be written ({convert._named(in_the_way)}). Move or delete them, or commit them on the "
                   "branch, then rescan")
            if when_run != "keep":
                raise convert.FilesInTheWay(why, in_the_way)
            return {**latest, "action": "kept", "keptBecause": "collision", "reason": why + ".", "reasonDetails": in_the_way}
    else:
        if folder.exists() or gitops.git(root, "rev-parse", "--verify", "--quiet", f"refs/heads/{branch}",
                                         check=False).strip():
            from app.engine import numbers

            numbers.release(db, repository.id, number)
            what = f"{folder} exists" if folder.exists() else f"branch {branch} exists"
            raise RuntimeError(f"{what} without its conversion record: resolve it by hand")

    try:
        return _prepare_on(db, repository, model, root, latest, base, goal, baseline, refresh, number, folder, worktree, branch, hazards,
                           mode, owner_user_id)
    except BaseException:
        if not refresh:
            convert._undo_creation(db, root, folder, worktree, branch, None)
            from app.engine import numbers

            numbers.release(db, repository.id, number)
        raise


def _prepare_on(db, repository, model, root: Path, latest, base: str, goal: str, baseline, refresh: bool, number: int,
                folder: Path, worktree: Path, branch: str, hazards: list[str], mode: str | None = None,
                owner=None) -> dict:
    engagement_id, slug = repository.engagement_id, repository.slug
    sibling_links = latest["siblingLinks"] if latest and latest.get("siblingLinks") is not None else siblings.detect(root)
    if refresh:
        gitops.git(worktree, "reset", "--hard", "-q", base)
        action = "refreshed"
    else:
        gitops.ensure_branch_worktree(root, worktree, branch, base)
        action = "prepared"
    siblings.link(worktree, root, sibling_links)
    packages_head = gitops.head(worktree)

    warnings: list[dict] = []
    files, missing = build_both(model, root, warnings, mode)
    for engine_files in files.values():
        write(engine_files, worktree)
    written = sorted({p for engine_files in files.values() for p in engine_files})
    if written:
        gitops.platform_commit(worktree, convert.inputs_commit(mode), vocabulary=selfcontained.vocabulary(db),
                               force=True, paths=written)
    unguided = stack_inputs.without_guidance(model)
    record = {
        "number": number, "engagement": engagement_id, "repository": slug, "baseline": base, "branch": branch,
        "techStack": model["techStack"], "commands": commands_of(model),
        **convert.mode_fields(mode),
        **convert.owner_fields(db, owner, root),
        "engines": convert._engines_of(files, missing, hazards, worktree, mode),
        "baselineFrom": "the --baseline given" if baseline else "the commit discovery scanned"
                        if repository.ingest_commit_sha else "the checkout's HEAD",
        "scannedAt": repository.last_scanned_at.isoformat(timespec="seconds") if repository.last_scanned_at else None,
        "planId": None, "folder": str(folder), "worktree": str(worktree), "runbook": str(folder / "RUNBOOK.md"),
        "head": gitops.head(worktree), "platform": instrument.platform_state(),
        "preparedAt": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
        "goal": goal, "solution": None, "siblingLinks": sibling_links, "canaries": (latest or {}).get("canaries") or [],
        "targetFramework": model["engagement"]["target_framework"],
        "packageVersionsChecked": [], "plannedPackageChanges": [], "packageChanges": [], "applied": [],
        "packagesHead": packages_head,
        "packageStep": {"seconds": 0, "cycles": 0, "flaky": [],
                        "skipped": "no package step for React / npm: package changes go to the engine as instructions"},
        "leftForAgent": {"items": [{"item": i["id"], "resolution": (i["resolution"] or {}).get("id"),
                                    "places": len(i["occurrences"]), "values": []} for i in model["items"]],
                         "packageChangesNotGreen": [], "assisted": []},
        "secretReferences": warnings, "withoutGuidance": unguided,
        "incompleteInputs": convert.rendering_incomplete(unguided),
        "scope": {"excluded": [], "left": [], "build": None, "notConverted": [], "keptProjects": [p["path"] for p in model["projects"]],
                  "files": {"written": [], "kept": []}},
        "untracked": convert.worktree_state(worktree, base)["untracked"],
    }
    convert._write_record(record)
    Path(record["runbook"]).write_text(convert.render_runbook(record), encoding="utf-8", newline="\n")
    return {**record, "action": action}
