"""One conversion at a time (36-COPILOT-ENHANCED-CONVERSION Part N): prepare a branch for an engine, then verify it.

    python -m app.engine.convert prepare --engagement test-client-a --repository accountsapi-net10
        [--baseline e89bc6a] [--goal "..."] [--sibling-link EnterprisePackages]
        [--canary-file F --canary-find X --canary-replace Y --canary-why W]
    python -m app.engine.convert verify --engagement test-client-a --repository accountsapi-net10 --branch conversion/1
        [--base e89bc6a] [--label L] [--refresh-baseline]
    python -m app.engine.convert approve-removal --engagement test-client-a --repository accountsapi-net10
        --branch conversion/2 --test <test name or test file> [--test ...] --reason "..." --by "<person>"

`prepare` makes the next conversion of a repository, for both engines (app.engine.engines, Part Q: GitHub Copilot and
Claude Code, from one content model; whichever is installed does the work): a branch `conversion/<n>` from its baseline,
with `in-scope.sln` at its root (app.scope.files), in a worktree at
`<RUNS_DIR>/<engagement>/<repository>/conversions/<n>/wt`. First the platform applies the package changes that need no
code: safe upgrades (each also fixing the vulnerability its package carries) and removals of packages the target
framework provides. It uses the conversion unit loop (app.conversion.runner): one commit each on the conversion
branch, every one building and passing the baseline's tests. A change that does not go green is not committed, and is
reported. Then it generates the engine inputs, less what those commits did, commits them as the platform, and writes
`RUNBOOK.md` and `conversion.json` beside the worktree. The agent is left what needs code: breaking upgrades, a
retired package's successor, and any package change that did not go green. It records the platform commit it ran at
and pins nothing. There are no arms or generations. When the latest conversion has not been run (every commit on its
branch is the platform's, and its worktree is clean), preparing again refreshes it in place. Its package commits are
kept when the planned package changes are the same, and made again otherwise. Otherwise preparing again makes the
next one. So fixing an instruction and preparing again needs nothing more.

A conversion's baseline, goal, sibling links and canaries default to the previous conversion's, so they are given
once per repository.

Before anything is changed, every package version the inputs ask for (an upgrade's, a vulnerability's fix, a retired
package's successor) is checked against the package lookups: none may carry a known advisory, and the lookups must be
less than a day old. Otherwise prepare refuses and says to run discovery again.

`verify` runs the verifier (app.engine.verifier) on a branch against its baseline. It needs no experiment
configuration. The baseline, sibling links and canaries come from the branch's conversion record, or from the
repository's latest one for any other branch (then `--base` is required). Package lookups are answered live, and a
package upgrade is judged against the version the branch's inputs asked for when the conversion was prepared, not
today's newest release (app.engine.verifier.packages).
"""
import argparse
import datetime
import json
import string
import sys
import tempfile
import uuid
from pathlib import Path

from app import models
from app.conversion import gitops, planner
from app.engine import engines, modes, siblings
from app.engine.inputs import generate
from app.experiment import instrument
from app.results import last_scan
from app.scope import service as scope_service

INPUTS_COMMIT = "Add generated conversion inputs for GitHub Copilot and Claude Code (do not edit)"
DEFAULT_GOAL = "Upgrade this solution to .NET 10 and make the application ready to run on OpenShift."
TEMPLATES = Path(__file__).resolve().parent / "templates"
RUNBOOK_TEMPLATE = TEMPLATES / "conversion-runbook.md"            # the header both sections share
# A React / npm conversion's (a record with `techStack`): the same three files, with npm's commands and VS Code.
RUNBOOK_TEMPLATE_NPM = TEMPLATES / "conversion-runbook-npm.md"
RUNBOOK_SECTIONS_NPM = {engines.COPILOT: TEMPLATES / "conversion-runbook-npm-copilot.md",
                        engines.CLAUDE: TEMPLATES / "conversion-runbook-npm-claude.md"}
RUNBOOK_SECTIONS = {engines.COPILOT: TEMPLATES / "conversion-runbook-copilot.md",
                    engines.CLAUDE: TEMPLATES / "conversion-runbook-claude.md"}
RECORD = "conversion.json"
STUCK_MINUTES = 5
MAX_ROUNDS = 3


# ---------------------------------------------------------------- the opening message

def opening_message(goal: str, solution: str | None, engine: str = engines.COPILOT, instructions: str | None = None) -> str:
    """Everything the agent needs, in the first message: the goal, how to work, the inputs, and what done means.
    Claude Code's says the same in its own mechanics: its instructions file holds the plan."""
    if engine == engines.CLAUDE:
        return _claude_opening(goal, solution, instructions)
    build = f"Build the solution ({solution})" if solution else "Build the solution"
    tests = f"Run all tests of the solution ({solution})" if solution else "Run all tests"
    return "\n".join([
        goal.strip(),
        "",
        "How to work:",
        "- Every instruction names, by path, the existing files it concerns. Open those files by their paths; do not "
        "search for them, and never create a file the instructions say already exists.",
        "- Edit files with your file-editing tools, not through terminal commands.",
        "- Never suppress a warning or an error to make a check pass: no -nowarn, NoWarn, #pragma warning disable, "
        "lowered warning level or skipped analyzer.",
        "- Keep every terminal command on a single line.",
        "- Work on the current branch and do not create another branch.",
        "- Keep every test, and the code it uses, unless an instruction says a decision chose otherwise; keep every "
        "existing deployment and build mechanism, adding beside it.",
        "- Use the custom upgrade instructions in .github/upgrades/skills and the skills in .github/skills, and follow "
        ".github/copilot-instructions.md. Read .github/platform-inputs/assessment-addendum.md and "
        ".github/platform-inputs/decision-sheet.md, and follow them.",
        "",
        "You are done only when all of these hold. Before you report done:",
        f"1. {build} with 0 errors.",
        f"2. {tests}. Every test must pass. Do not weaken, skip or delete any test. If a test file must change "
        "(a renamed namespace, for instance), keep the change minimal and list each change with its reason.",
        "3. Confirm that every JSON and XML configuration file in the repository still parses.",
        "4. Start the application without blocking the terminal, wait until it reports that it is listening or until "
        "it fails, then stop it. If it fails only because a secret, a vault or an external service is unavailable on "
        "this machine, report that, and do not change code to work around it.",
        f"If any of these fails, fix it and run all four again, at most {MAX_ROUNDS} times; then report what still "
        "fails.",
        "Every result you report must be from the final state of the code. If you change anything after a check, "
        "run all four checks again, and report only the results of that last run.",
        "Report each result with the command you ran and a summary of its output.",
    ])


def _done_checks(solution: str | None) -> list[str]:
    build = f"Build the solution ({solution})" if solution else "Build the solution"
    tests = f"Run all tests of the solution ({solution})" if solution else "Run all tests"
    return [
        "You are done only when all of these hold. Before you report done:",
        f"1. {build} with 0 errors.",
        f"2. {tests}. Every test must pass. Do not weaken, skip or delete any test. If a test file must change "
        "(a renamed namespace, for instance), keep the change minimal and list each change with its reason.",
        "3. Confirm that every JSON and XML configuration file in the repository still parses.",
        "4. Start the application without blocking the terminal, wait until it reports that it is listening or until "
        "it fails, then stop it. If it fails only because a secret, a vault or an external service is unavailable on "
        "this machine, report that, and do not change code to work around it.",
        f"If any of these fails, fix it and run all four again, at most {MAX_ROUNDS} times; then report what still "
        "fails.",
        "Every result you report must be from the final state of the code. If you change anything after a check, "
        "run all four checks again, and report only the results of that last run.",
        "Report each result with the command you ran and a summary of its output.",
    ]


def _claude_opening(goal: str, solution: str | None, instructions: str | None) -> str:
    from app.engine.inputs import claude

    instructions = instructions or claude.INSTRUCTIONS
    return "\n".join([
        goal.strip(),
        "",
        "How to work:",
        f"- Follow {instructions}: it gives the plan (the work items in order, each a skill in {claude.SKILLS_DIR}), "
        "the rules and the scope. Read "
        f"{claude.INPUTS_DIR}/assessment-addendum.md and {claude.INPUTS_DIR}/decision-sheet.md before the first work item.",
        "- Every work item names, by path, the existing files it concerns. Open those files by their paths; do not "
        "search for them, and never create a file the instructions say already exists.",
        "- Never suppress a warning or an error to make a check pass: no -nowarn, NoWarn, #pragma warning disable, "
        "lowered warning level or skipped analyzer.",
        "- Work on the current branch and do not create another branch. Commit each work item on its own, naming it; "
        "never push, rebase or amend.",
        "- Keep every test, and the code it uses, unless an instruction says a decision chose otherwise; keep every "
        "existing deployment and build mechanism, adding beside it.",
        "- Never change a project outside the conversion's scope; if a change seems to need one, stop and say so.",
        "",
        *_done_checks(solution),
    ])


def opening_for(record: dict, engine: str | None = None) -> str:
    """The first message of a conversion for `engine` (else the one a record from before both engines was prepared
    for). The same goal and done checks for both; each engine's own mechanics."""
    engine = engine or (engines.of_record(record) if modes.includes(record, engines.of_record(record))
                        else (modes.engines_of(record) or [engines.COPILOT])[0])
    if record.get("techStack"):
        from app.engine import convert_stack
        return convert_stack.opening(record, engine)
    own = (record.get("engines") or {}).get(engine) or {}
    instructions = own.get("instructions") or (record.get("instructions") if engine == engines.of_record(record) else None)
    return opening_message(record["goal"], record.get("solution"), engine, instructions)


def framework_name(tfm: str) -> str:
    """`net10.0` as the agent names it: `.NET 10`."""
    if tfm.startswith("net") and tfm[3:4].isdigit():
        major, _, minor = tfm[3:].partition(".")
        return f".NET {major}" + (f".{minor}" if minor and minor != "0" else "")
    return tfm


# ---------------------------------------------------------------- conversion records

def conversions_dir(engagement_id: str, slug: str) -> Path:
    return planner.RUNS / engagement_id / slug / "conversions"


def records(engagement_id: str, slug: str) -> list[dict]:
    """Every conversion record of a repository, oldest first."""
    home = conversions_dir(engagement_id, slug)
    found = [json.loads(f.read_text(encoding="utf-8")) for f in home.glob(f"*/{RECORD}")] if home.exists() else []
    return sorted(found, key=lambda r: r["number"])


def owner_records(repository, owner_user_id) -> list[dict]:
    """This machine's conversions of one owner (app.repositories.owners), oldest first: a record from before several
    owners belongs to the repository's owner from then."""
    from app.repositories import owners

    wanted = str(owner_user_id) if owner_user_id else None
    return [r for r in here_records(repository.engagement_id, repository.slug) if owners.owner_of(repository, r) == wanted]


def is_here(rec: dict) -> bool:
    """Whether a conversion's files are on this machine: its record names this machine, or no machine (before
    several owners, when only the repository's own machine prepared)."""
    from app.auth import machine

    return not rec.get("machine") or machine.same(rec["machine"], machine.hostname())


def here_records(engagement_id: str, slug: str) -> list[dict]:
    """The conversions whose files are on this machine (is_here), oldest first."""
    return [r for r in records(engagement_id, slug) if is_here(r)]


def owner_fields(db, owner_user_id, root: Path) -> dict:
    """What a record says of whose it is (2026-12-18): its owner, the machine its files are on, and the checkout its
    worktree belongs to."""
    from app.auth import machine
    from app.repositories import owners

    return {"owner": {"userId": str(owner_user_id) if owner_user_id else None, "name": owners.name_of(db, owner_user_id)},
            "machine": machine.hostname(), "checkout": str(root)}


def checkout_of(db, repository, rec: dict) -> Path:
    """The checkout a conversion's worktree belongs to: its record's; for one from before records named it, its owner's
    clone on this machine, else the repository's checkout."""
    if rec.get("checkout"):
        return Path(rec["checkout"])
    if db is None:
        from sqlalchemy.orm import object_session

        db = object_session(repository)
    if db is None:
        return Path(repository.local_path)
    from app.auth import actor as actors, machine
    from app.repositories import clones, owners

    owner = owners.owner_of(repository, rec)
    if owner:
        person = actors.Actor(user_id=uuid.UUID(owner), login="", name="", role="developer", hostname=machine.hostname())
        path = clones.path_for(db, repository, person, machine.hostname())
        if path:
            return Path(path)
    return Path(repository.local_path)


def record(engagement_id: str, slug: str, number: int) -> dict | None:
    """Conversion `number`'s record, or None."""
    path = conversions_dir(engagement_id, slug) / str(number) / RECORD
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None


def commits_beyond_inputs(rec: dict) -> int:
    """How many commits the conversion's branch has beyond what prepare left (its inputs commit): the engine's work.
    A conversion counts as run once there is one (Part N)."""
    worktree = Path(rec["worktree"])
    if not worktree.exists():
        return 0
    return int(gitops.git(worktree, "rev-list", "--count", f"{rec['head']}..HEAD", check=False).strip() or 0)


def uncommitted(rec: dict) -> list[str]:
    worktree = Path(rec["worktree"])
    return gitops.changed_files(worktree) if worktree.exists() else []


def verification_of(rec: dict) -> dict | None:
    """The verification of this conversion's branch (label conversion-<n>), when one was made."""
    path = planner.RUNS / rec["engagement"] / rec["repository"] / "verification" / rec["branch"].replace("/", "-") / "verification.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None


def status(rec: dict) -> dict:
    """prepared (not run: not_run_because finds nothing), run (anything else), verified (a verification of the
    branch's current head exists) or removed (remove_superseded), with what each is read from. "prepared" here and `unrun` are the same check, so the
    Conversion tab and preparation never disagree."""
    if rec.get("removed"):
        # Removed (remove_superseded): its worktree and branch are gone on purpose, so git is not asked.
        return {"state": "removed", "head": None, "commitsBeyondInputs": 0, "uncommitted": [], "untracked": [],
                "runBecause": None, "verification": None, "verificationIsCurrent": False}
    beyond = commits_beyond_inputs(rec)
    worktree = Path(rec["worktree"])
    state = worktree_state(worktree, rec["baseline"])
    why = not_run_because(state)
    head = gitops.head(worktree) if worktree.exists() else None
    v = verification_of(rec)
    verified = bool(v and head and v.get("tip") == head)
    return {"state": "verified" if verified else ("run" if why else "prepared"), "head": head,
            "commitsBeyondInputs": beyond, "uncommitted": uncommitted(rec), "untracked": state["untracked"],
            "runBecause": why, "verification": v, "verificationIsCurrent": verified}


def verify_refusal(rec: dict) -> str | None:
    """Why this conversion cannot be verified now, or None: its worktree has uncommitted changes, or its branch has
    nothing beyond its inputs."""
    worktree = Path(rec["worktree"])
    if rec.get("removed"):
        return "it was removed: its worktree and branch were deleted"
    if rec.get("techStack"):
        return ("the verifier builds and tests .NET solutions only: a React / npm conversion is reviewed from its branch's "
                "commits for now")
    if not worktree.exists():
        return f"the worktree {worktree} does not exist"
    changed = uncommitted(rec)
    if changed:
        return (f"the worktree has {len(changed)} uncommitted change(s) ({', '.join(changed[:3])}"
                + (" ..." if len(changed) > 3 else "") + "): commit them on the branch first")
    if not commits_beyond_inputs(rec):
        # The verifier's fixed rules make "nothing converted" a failed check, so the verdict is known without a run.
        return (f"NOT PROVEN, nothing converted: {rec['branch']} has nothing beyond its inputs, so the conversion "
                "has not been run. Run it, commit on the branch, then verify")
    return None


def _write_record(record: dict) -> None:
    path = Path(record["folder"]) / RECORD
    path.write_text(json.dumps(record, indent=2, sort_keys=True) + "\n", encoding="utf-8", newline="\n")


def record_scope_change(repository, number: int, previous: int | None, change: dict) -> None:
    """After a scope change prepared conversion `number` (app.scope.change): its record says the scope change that
    created it (`scopeChange`: the scope's version, who changed it, from which machine, when and why, and the conversion
    it supersedes), and the conversion before it, `previous`, is marked superseded by it, with the change of mode too
    when the scope change also changed it (supersede)."""
    if previous is None:
        new = record(repository.engagement_id, repository.slug, number)
        if new is not None:
            new["scopeChange"] = {**change, "supersedes": None}
            _write_record(new)
        return
    supersede(repository, number, previous, scope_change=change)


class RemovalRefused(ValueError):
    """The conversion is not removed: why, in a sentence the Conversion tab shows."""


def removal_refusal(rec: dict) -> str | None:
    """Why this conversion cannot be removed (remove_superseded), or None. Only a superseded conversion (supersede: a scope
    change, a change of mode or a new conversion started) that nobody ran: one that counts as run keeps its branch and
    worktree for good, and so does one where a person left untracked files, which the removal would delete."""
    n = rec["number"]
    if rec.get("removed"):
        return f"conversion {n} was already removed"
    if not rec.get("supersededBy"):
        return f"conversion {n} is not superseded: only a superseded conversion can be removed"
    state = worktree_state(Path(rec["worktree"]), rec["baseline"])
    if why := not_run_because(state):
        return f"conversion {n} counts as run ({why}): a run conversion is kept, with its branch and worktree"
    if state["untracked"]:
        return (f"conversion {n}'s worktree has {len(state['untracked'])} untracked file(s) a person left "
                f"({_named(state['untracked'])}): move or delete them first")
    return None


def remove_superseded(repository, number: int, *, by: str | None, host: str | None) -> dict:
    """Removes a superseded conversion that was never run (removal_refusal): its worktree, the sibling junctions beside
    it (the links only, never what they point at) and its branch. Its record, runbook and folder stay, the record
    marked `removed` {by, on, at}: the Conversion tab keeps listing it, and its number is never used again. Returns
    the record. Raises RemovalRefused, before anything changes, when it may not be removed."""
    rec = record(repository.engagement_id, repository.slug, number)
    if rec is None:
        raise LookupError(f"{repository.slug} has no conversion {number}")
    if why := removal_refusal(rec):
        raise RemovalRefused(why)
    root = checkout_of(None, repository, rec)
    siblings.remove(Path(rec["folder"]), rec.get("siblingLinks") or [])
    gitops.remove(root, Path(rec["worktree"]))
    gitops.git(root, "branch", "-D", rec["branch"], check=False)
    kept = gitops.git(root, "rev-parse", "--verify", "--quiet", f"refs/heads/{rec['branch']}", check=False).strip()
    rec["removed"] = {"by": by, "on": host, "at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
                      "worktree": rec["worktree"], "branch": rec["branch"],
                      **({"branchKept": f"git could not delete {rec['branch']}: delete it by hand"} if kept else {})}
    _write_record(rec)
    return rec


def worktree_state(worktree: Path, base: str) -> dict:
    """What has happened in a conversion's worktree since it was prepared, as the one check of whether it has been run
    reads it (not_run_because): {exists, onBaseline (its branch still starts from `base`), commits (on the branch after
    the baseline, not the platform's), tracked (tracked files modified or staged), untracked (untracked files the
    repository does not ignore)}."""
    from app.engine.verifier.packages import PLATFORM_EMAIL

    if not worktree.exists():
        return {"exists": False, "onBaseline": False, "commits": 0, "tracked": [], "untracked": []}
    on_baseline = gitops.git(worktree, "merge-base", base, "HEAD", check=False).strip() == base
    authors = gitops.git(worktree, "log", "--format=%ae", f"{base}..HEAD", check=False).split() if on_baseline else []
    tracked, untracked = [], []
    for line in gitops.git(worktree, "status", "--porcelain=v1", "--untracked-files=all").splitlines():
        if line.strip():
            path = line[3:].split(" -> ")[-1].strip().strip('"')
            (untracked if line.startswith("??") else tracked).append(path)
    return {"exists": True, "onBaseline": on_baseline, "commits": sum(1 for a in authors if a.lower() != PLATFORM_EMAIL),
            "tracked": sorted(tracked), "untracked": sorted(untracked)}


def _named(paths: list[str], most: int = 5) -> str:
    return ", ".join(paths[:most]) + (f" and {len(paths) - most} more" if len(paths) > most else "")


def not_run_because(state: dict) -> str | None:
    """Why a conversion counts as run, from worktree_state; None when it has not been run. Not run: its branch is the
    baseline plus only the platform's commits (its package commits, its scope and inputs commits), and no tracked file
    is modified or staged: exactly what a refresh's `git reset --hard` could not throw away. An untracked file the
    repository does not ignore does not count: a reset leaves it as it is (it is listed in the record), unless it sits
    where the new inputs would be written (files_in_the_way)."""
    if not state["exists"]:
        return "its worktree does not exist"
    if not state["onBaseline"]:
        return "its branch no longer starts from its baseline"
    if state["commits"]:
        return f"its branch has {state['commits']} commit(s) beyond its inputs that are not the platform's"
    if state["tracked"]:
        return (f"its worktree has uncommitted changes to {len(state['tracked'])} tracked file(s) "
                f"({_named(state['tracked'])}): commit them on the branch, or discard them")
    return None


def unrun(worktree: Path, base: str) -> bool:
    """True when the conversion has not been run (not_run_because): the one check preparation and status() use."""
    return not_run_because(worktree_state(worktree, base)) is None


def inputs_commit(mode: str | None) -> str:
    """The message of the platform's inputs commit: both engines' for ai-assistant and for every input set ("mixed"),
    as before modes; naming the extension for an extension's mode (app.engine.modes)."""
    if not modes.is_extension(mode):
        return INPUTS_COMMIT
    return f"Add generated conversion inputs for {modes.name(mode)} (do not edit)"


def mode_fields(mode: str | None) -> dict:
    """The record's `mode` and `modeName` (app.engine.modes); nothing with the feature off, so the record reads as
    every earlier one does ("mixed")."""
    return {} if mode is None else {"mode": mode, "modeName": modes.name(mode)}


def files_in_the_way(db, engagement_id: str, slug: str, worktree: Path, scope: dict, mode: str | None = None) -> list[str]:
    """The files at paths a refresh would write (its mode's inputs, app.engine.modes; in-scope.sln, the scope's notes)
    that a person put there: in the worktree, not tracked, and not a file the platform wrote earlier (its hash in an
    inputs manifest there, or the same text it would write now). A refresh refuses before changing anything while there
    is one."""
    import hashlib

    from app.engine.inputs import build_both, manifest_path, model_for
    from app.scope import files as scope_files

    model, repository = model_for(db, engagement_id, slug, None)      # nothing applied yet: every input it could write
    by_engine, _ = build_both(model, Path(repository.local_path), mode=mode)
    planned = {p: t for files in by_engine.values() for p, t in files.items()}
    planned.update(scope_files.planned(scope, worktree))
    present = sorted(p for p in planned if (worktree / p).is_file())
    if not present:
        return []
    tracked = set(gitops.git(worktree, "ls-files", "--", *present).splitlines())
    own: dict[str, str] = {}
    for engine in [*engines.ENGINES, *(e for e in [*by_engine, *([mode] if modes.is_extension(mode) else [])]
                                       if e not in engines.ENGINES)]:
        at = manifest_path(engine)
        manifest = worktree / at if at else None
        if manifest is not None and manifest.is_file():
            try:
                own.update({f["path"]: f["sha256"] for f in json.loads(manifest.read_text(encoding="utf-8"))["files"]})
            except (ValueError, KeyError, TypeError):
                pass
    out = []
    for p in present:
        if p in tracked:
            continue                                    # the platform's committed file: the reset takes it away
        text = (worktree / p).read_text(encoding="utf-8-sig", errors="replace").replace("\r\n", "\n")
        if text == planned[p].replace("\r\n", "\n") or own.get(p) == hashlib.sha256(text.encode("utf-8")).hexdigest():
            continue
        out.append(p)
    return out


def _repository(db, engagement_id: str, slug: str) -> models.Repository:
    return (db.query(models.Repository).filter_by(engagement_id=engagement_id, slug=slug)
            .filter(models.Repository.deleted_at.is_(None)).one())


def rendering_incomplete(unguided: list[dict]) -> dict | None:
    """{summary, details} for inputs missing an instruction (app.engine.inputs.render.incomplete), or None."""
    from app.engine.inputs import render

    return render.incomplete(unguided)


def _commit_inputs(db, engagement_id: str, slug: str, worktree: Path, applied: list[dict],
                   unguided: list | None = None, reorders: list[dict] | None = None,
                   message: str | None = None, amendments: list[dict] | None = None, mode: str | None = None
                   ) -> tuple[list[dict], dict[str, dict[str, str]], dict[str, str]]:
    """Generates the inputs from one model, only those of `mode` (app.engine.modes; every input set for None or "mixed"), and
    commits them together, as the platform. Returns ([{file, references}]: each input that names a secret value by its
    file, key and line instead of quoting it (app.engine.inputs.secrets); {engine: its files}; {engine: why it has
    none}). `unguided` receives what has no engine-facing guidance (render.without_guidance)."""
    from app.engine.inputs import generate_both, selfcontained

    warnings: list[dict] = []
    files, missing = generate_both(db, engagement_id, slug, worktree, applied=applied, warnings=warnings,
                                   unguided=unguided, reorders=reorders,
                                   **({"amendments": amendments} if amendments else {}),
                                   **({"mode": mode} if mode else {}))
    # Exactly the files generated, even where the repository's own ignore rules would hide one (.claude/ often is);
    # never a folder, so a person's untracked file beside them stays out of the platform's commit.
    paths = sorted({p for engine_files in files.values() for p in engine_files})
    if paths:
        gitops.platform_commit(worktree, message or inputs_commit(mode), vocabulary=selfcontained.vocabulary(db),
                               force=True, paths=paths)
    return warnings, files, missing


def render_again(db, repository, rec: dict, *, reorders: list[dict] | None, message: str,
                 amendments: list[dict] | None = None) -> dict:
    """The conversion's inputs (its mode's, app.engine.modes) rendered again from the one content model, with the
    review's proposed moves and its checked amendments (the stages before the conversion, app.engine.stages;
    app.engine.inputs.amend), and committed as the platform; the record and the runbook follow. Only for a conversion
    not run yet: the caller checks. Returns the record."""
    worktree = Path(rec["worktree"])
    unguided: list[dict] = []
    mode = modes.of_record(rec)
    from app.repositories import owners

    with scope_service.as_owner(owners.owner_of(repository, rec)):          # the scope of the conversion's owner
        secret_references, written, missing = _commit_inputs(db, repository.engagement_id, repository.slug, worktree,
                                                             rec.get("applied") or [], unguided, reorders, message,
                                                             amendments, mode)
    hazards = ((rec.get("engines") or {}).get(engines.CLAUDE) or {}).get("hazards") or []
    rec = {**rec, "head": gitops.head(worktree), "secretReferences": secret_references,
           "engines": _engines_of(written, missing, hazards, worktree, mode),
           "extensions": _extensions_of(written, missing, mode),
           "withoutGuidance": unguided, "incompleteInputs": rendering_incomplete(unguided)}
    _write_record(rec)
    Path(rec["runbook"]).write_text(render_runbook(rec), encoding="utf-8", newline="\n")
    return rec


def keep_external_output(db, repository, rec: dict, files: list[str]) -> dict:
    """The external preparation's output, once it passed the platform's checks (app.engine.stages): kept where it is, in
    the worktree's stage folder, which git ignores, for the conversion to read. Never staged or committed (2026-12-03):
    the record names each file and its sha256, and the runbook follows. Returns the record."""
    import hashlib

    worktree = Path(rec["worktree"])
    kept = [{"path": f, "sha256": hashlib.sha256((worktree / f).read_bytes()).hexdigest()} for f in files]
    rec = {**rec, "externalOutput": kept}
    _write_record(rec)
    Path(rec["runbook"]).write_text(render_runbook(rec), encoding="utf-8", newline="\n")
    return rec


# ---------------------------------------------------------------- the package changes the platform applies

# Settled on the branch (app.conversion.runner.SATISFIED): committed, or found already done.
SATISFIED = ("committed", "not_applicable")


def plan_packages(db, engagement_id: str, slug: str, base: str, branch: str, worktree: Path, scope: dict | None = None):
    """A conversion plan (app.conversion.planner) on the conversion's own branch and worktree. Its deterministic units
    are the package changes that need no code; its breaking upgrades stay assisted and are left for the agent. With
    projects left out of scope, it plans only the kept ones and builds the conversion's own solution of them, which
    holds every kept unit test project (app.scope.files)."""
    from app.toolchain import service as toolchain

    # A machine without the runtimes or build tools the baseline needs (Part P) is said so now, in plain words,
    # instead of by a baseline that fails half way.
    if (why := toolchain.blocking(db, _repository(db, engagement_id, slug))) is not None:
        raise LookupError(why)
    excluded = set((scope or {}).get("excluded") or [])
    plan = planner.create(db, engagement_id, slug, [], excluded_projects=excluded, solution=(scope or {}).get("build"))
    plan.legacy_commit, plan.branch, plan.worktree_path = base, branch, str(worktree)
    db.commit()
    units = db.query(models.ConversionUnit).filter_by(plan_id=plan.id).order_by(models.ConversionUnit.sequence).all()
    return plan, units


def unit_targets(units) -> list[dict]:
    """[{project, package, asked}] for every version the plan's deterministic units would set."""
    out = []
    for u in units:
        if u.automation_class != "deterministic" or u.approach_id != "package-upgrade-safe":
            continue
        for b in u.target.get("bumps") or [u.target]:
            out.append({"project": b["project"], "package": b["package_id"], "asked": b["to"]})
    return out


def applied_changes(units) -> list[dict]:
    """[{item, project, package, to}] for every unit settled on the branch: what the inputs leave out."""
    out = []
    for u in units:
        if u.status not in SATISFIED:
            continue
        if u.approach_id == "package-upgrade-safe":
            out += [{"item": "package-upgrade-safe", "project": b["project"], "package": b["package_id"], "to": b["to"]}
                    for b in u.target.get("bumps") or [u.target]]
        elif u.approach_id == "remove-package-reference":
            out.append({"item": "package-provided-by-framework", "project": u.target["project"],
                        "package": u.target["package_id"], "to": None})
        elif u.approach_id == "retarget-tfm":
            out.append({"item": "target-framework-retarget", "project": "*", "package": "", "to": u.target["to"]})
        elif u.target.get("delta_id"):
            out.append({"item": "framework-delta", "project": u.target["file"], "package": u.target["delta_id"], "to": None})
    return out


def _unit_record(u) -> dict:
    return {"sequence": u.sequence, "title": u.target.get("title"), "approach": u.approach_id,
            "automation": u.automation_class, "status": u.status, "reason": u.status_reason, "commit": u.commit_sha}


def run_packages(db, plan, sibling_links: list[str]) -> tuple[list, dict]:
    """(the plan's units, settled; the step's report: seconds, build-and-test cycles, flaky tests): the batch unit
    loop (app.conversion.batch), all of a group at once, by halves when red."""
    from app.conversion import batch

    step = batch.Batch(db, plan, sibling_links).run()
    units = db.query(models.ConversionUnit).filter_by(plan_id=plan.id).order_by(models.ConversionUnit.sequence).all()
    return units, step


# ---------------------------------------------------------------- advisories

LOOKUP_TTL = datetime.timedelta(hours=24)       # dependency-assessment's lookup_cache_ttl_hours


class AdvisoryFound(RuntimeError):
    pass


def check_advisories(db, files: dict[str, str] | None = None, now: datetime.datetime | None = None,
                     targets: list[dict] | None = None, check_age: bool = True) -> list[dict]:
    """Every package version the generated instructions (`files`) and the package commits (`targets`) ask for,
    checked against the package lookups: [{project, package, asked, advisories, fetchedAt}]. Refuses (AdvisoryFound)
    when one has a known advisory, is unknown to the lookups, or was answered by lookups older than a day: "today's
    advisories" must be today's."""
    from sqlalchemy import text

    from app.engine.inputs import render
    from app.techstacks.filters import dotnet_sql

    now = now or datetime.datetime.now(datetime.timezone.utc)
    checked, problems, stale = [], [], []
    for t in (targets or []) + render.package_targets(files or {}):
        rows = db.execute(text(f"SELECT metadata, fetched_at FROM package_lookup_cache WHERE package_id = :p AND {dotnet_sql()}"),
                          {"p": t["package"].lower()}).all()
        answers = [(m.get(t["asked"]) or {}, fetched) for m, fetched in rows if (m or {}).get(t["asked"])]
        entry = {**{k: t[k] for k in ("project", "package", "asked")},
                 "advisories": sorted({v["advisoryUrl"] for meta, _ in answers for v in meta.get("vulnerabilities") or []}),
                 "fetchedAt": min((f for _, f in answers), default=None)}
        checked.append(entry)
        where = f"{t['package']} {t['asked']} ({t['project']})"
        if not answers:
            problems.append(f"{where}: no package lookup knows this version")
        elif entry["advisories"]:
            problems.append(f"{where}: known advisories {', '.join(entry['advisories'])}")
        elif check_age and now - entry["fetchedAt"] > LOOKUP_TTL:
            stale.append(f"{where}: looked up {entry['fetchedAt']:%Y-%m-%d %H:%M} UTC, more than a day ago")
    if stale and not problems:
        # Part N: old lookups are refreshed, never refused. The caller runs discovery, which answers them again and
        # ends by preparing the conversion.
        raise LookupsStale(f"{len(stale)} package lookup(s) older than a day; the first: {stale[0]}")
    if problems:
        raise AdvisoryFound("the inputs ask for package versions that cannot be confirmed free of known advisories "
                            "today. Run discovery again (python -m app.repositories.cli discover) so the lookups are "
                            "fresh, then prepare again:\n  " + "\n  ".join(problems))
    return checked


# ---------------------------------------------------------------- prepare

class LookupsStale(RuntimeError):
    """The package lookups are older than their limit: discovery answers them again before prepare runs."""


class ResultsMixed(RuntimeError):
    """The latest discovery run failed: some steps' results are from it and others from an earlier run."""


class FilesInTheWay(RuntimeError):
    """A person's untracked file sits where a refresh would write: nothing was changed. `files` names each."""

    def __init__(self, message: str, files: list[str]):
        super().__init__(message)
        self.files = files


def prepare(db, engagement_id: str, slug: str, *, baseline: str | None = None, goal: str | None = None,
            sibling_links: list[str] | None = None, canaries: list[dict] | None = None, when_run: str = "new",
            lookups_from_discovery: bool = False, cause: str | None = None, owner_user_id=None) -> dict:
    """Prepares the repository's conversion. `when_run`:
    - "keep" (a rescan): refreshes an unrun latest conversion in place (unrun: one check, not_run_because); leaves
      one that has been run, and prepares nothing — a person starts the next conversion from the UI. A kept
      conversion's `reason` says why: commits beyond its inputs, uncommitted changes to tracked files (named), or
      untracked files where the new inputs would be written (named, files_in_the_way);
    - "new" (the command line): refreshes an unrun latest conversion, else starts the next one; untracked files in
      the way raise FilesInTheWay, before anything changes;
    - "next" (the UI's "Start the next conversion", and a scope change, app.scope.change): always a new conversion;
      no existing one is changed (a scope change then marks the one before it superseded, record_scope_change).

    The conversion starts from the commit discovery scanned (`repository.ingest_commit_sha`), so its package step,
    instructions and runbook are about the code that was analysed — never from an earlier conversion's baseline.
    `baseline` overrides it (the command line's --baseline). Refreshing an unrun conversion moves it onto that commit.
    `lookups_from_discovery`: the discovery run this prepare ends has just answered the package lookups, so their age
    is not checked again; otherwise lookups older than their limit raise LookupsStale.

    Refused (ResultsMixed) when the repository's latest discovery run failed: the steps before the failure stored new
    results, about the commit it scanned, and the rest still hold an earlier run's (app.results.last_scan).

    The conversion's mode (app.engine.modes) decides which inputs are written: the repository's target mode, or every
    input set with the feature off. A conversion is only refreshed in its own mode: when the target differs from the
    latest conversion's (one with no mode counts as "mixed"), whatever `when_run` says the next conversion is prepared.

    `cause`: what asked for it, "rescan", "next" (Start the next conversion) or "scope" (a scope change, whose step marks
    the one before superseded itself, record_scope_change). A new conversion that changes the mode, or that "next"
    started with the feature on, marks the latest one superseded by it (supersede). Refused (modes.Unavailable) when an
    extension's mode is asked of a repository of another tech stack, which that extension does not prepare.

    `owner_user_id`: whose conversion it is (app.repositories.owners); default, the owner the person acting acts as.
    Only that owner's conversions on this machine are refreshed or superseded, their scope is the one read, and the
    number of a new conversion is allocated from the database (app.engine.numbers), unique across every owner."""
    repository = _repository(db, engagement_id, slug)
    if refused := last_scan.refusal(db, repository.id):
        raise ResultsMixed(refused)
    from app.auth import actor as actors
    from app.repositories import owners

    owner = owner_user_id or owners.acting(db, repository, actors.current()) or owners.legacy_owner(repository)
    with scope_service.as_owner(owner):
        return _prepare(db, repository, engagement_id, slug, baseline=baseline, goal=goal, sibling_links=sibling_links,
                        canaries=canaries, when_run=when_run, lookups_from_discovery=lookups_from_discovery, cause=cause,
                        owner=owner)


def new_number(db, repository, owner) -> int:
    """A new conversion's number, from the database (app.engine.numbers)."""
    from app.auth import machine
    from app.engine import numbers

    local = max((r["number"] for r in records(repository.engagement_id, repository.slug)), default=0)
    return numbers.allocate(db, repository.id, owner, machine.hostname(), local=local)


def _prepare(db, repository, engagement_id: str, slug: str, *, baseline, goal, sibling_links, canaries, when_run: str,
             lookups_from_discovery: bool, cause, owner) -> dict:
    mode = modes.target(repository)
    latest = (owner_records(repository, owner) or [None])[-1]
    if latest is not None and modes.of_record(latest) != (mode or modes.MIXED):
        when_run = "next"
    # A repository whose projects are all of another tech stack (React / npm) is prepared by convert_stack; one with .NET
    # projects, or none, takes the .NET preparation below, unchanged.
    from app.engine import convert_stack
    if (stack_id := convert_stack.stack_of(db, repository)) is not None:
        if modes.is_extension(mode):
            raise modes.Unavailable(f"{modes.name(mode)} prepares .NET conversions only: choose another conversion mode "
                                    "for this repository")
        result = convert_stack.prepare(db, engagement_id, slug, stack_id, baseline=baseline, goal=goal, when_run=when_run,
                                       mode=mode, owner_user_id=owner)
        return _superseding(repository, result, latest, cause)
    engagement = db.get(models.Engagement, engagement_id)
    root = Path(repository.local_path)
    base = gitops.git(root, "rev-parse", baseline or repository.ingest_commit_sha or "HEAD").strip()
    goal = goal or (latest or {}).get("goal") or DEFAULT_GOAL
    if sibling_links is None:
        sibling_links = (latest or {}).get("siblingLinks") if latest and latest.get("siblingLinks") is not None else siblings.detect(root)
    canaries = canaries if canaries is not None else (latest or {}).get("canaries") or []
    # Which projects the conversion covers (app.scope): read once, so the plan, the inputs and the record agree.
    scope = scope_service.for_conversion(db, repository)

    # The one check of whether the latest conversion has been run (not_run_because), the same as the tab's "prepared".
    latest_state = worktree_state(Path(latest["worktree"]), latest["baseline"]) if latest is not None else None
    run_because = not_run_because(latest_state) if latest is not None else None
    refresh = latest is not None and run_because is None and when_run != "next"
    if latest is not None and run_because is not None and when_run == "keep":
        details = (latest_state["tracked"] if latest_state["tracked"] and not latest_state["commits"]
                   and latest_state["onBaseline"] else [])
        return {**latest, "action": "kept", "keptBecause": "tracked changes" if details else "run",
                "reason": f"conversion {latest['number']} kept as it is: {run_because}. "
                          + ("A rescan prepares it again once they are gone." if details else
                             "A rescan does not start another: start the next conversion from the UI."),
                "reasonDetails": details}
    if refresh:
        # A person's untracked file where the new inputs would be written is never overwritten: refused before
        # anything changes, naming each file.
        in_the_way = files_in_the_way(db, engagement_id, slug, Path(latest["worktree"]), scope, mode)
        if in_the_way:
            why = (f"conversion {latest['number']} kept as it is: {len(in_the_way)} untracked file(s) in its worktree "
                   f"sit where the new inputs would be written ({_named(in_the_way)}). Move or delete them, or commit "
                   "them on the branch, then rescan")
            if when_run != "keep":
                raise FilesInTheWay(why, in_the_way)
            return {**latest, "action": "kept", "keptBecause": "collision", "reason": why + ".",
                    "reasonDetails": in_the_way}
    if worktree_inside(conversions_dir(engagement_id, slug), root):
        raise ValueError(f"{conversions_dir(engagement_id, slug)} would be inside the registered checkout")
    number = latest["number"] if refresh else new_number(db, repository, owner)
    folder = conversions_dir(engagement_id, slug) / str(number)
    worktree = folder / "wt"
    branch = f"conversion/{number}"
    # Claude Code also reads instruction files above the folder it starts in: under one, its inputs are prepared but
    # marked not safe to use here; GitHub Copilot's stay usable (Part Q).
    hazards = _outside_context(folder)

    if not refresh:
        if folder.exists() or gitops.git(root, "rev-parse", "--verify", "--quiet", f"refs/heads/{branch}",
                                         check=False).strip():
            from app.engine import numbers

            numbers.release(db, repository.id, number)
            what = f"{folder} exists" if folder.exists() else f"branch {branch} exists"
            raise RuntimeError(f"{what} without its conversion record: resolve it by hand")

    # The package step's plan. A repository the planner cannot plan (no unit test project, two target frameworks)
    # gets no package step: its package changes go to the agent as instructions, and the reason is recorded.
    try:
        plan, units = plan_packages(db, engagement_id, slug, base, branch, worktree, scope)
        not_planned = None
    except (LookupError, ValueError) as error:
        db.rollback()
        plan, units, not_planned = None, [], f"no package step: {error}"

    # Creating a conversion is all or nothing: if any part fails, everything this creation made goes (_undo_creation),
    # so the next preparation starts clean instead of finding a branch or folder without its record.
    try:
        result = _prepare_on(db, repository, engagement, root, latest, base, goal, sibling_links, canaries, baseline,
                             lookups_from_discovery, refresh, number, folder, worktree, branch, plan, units, not_planned,
                             scope, hazards, mode, owner)
    except BaseException:
        if not refresh:
            _undo_creation(db, root, folder, worktree, branch, plan)
            from app.engine import numbers

            numbers.release(db, repository.id, number)
        raise
    return _superseding(repository, result, latest, cause)


def _superseding(repository, result: dict, latest: dict | None, cause: str | None) -> dict:
    """After prepare made a new conversion: the latest one before it superseded by it, when the mode changed or "Start
    the next conversion" started it with the feature on (a scope change's step does it itself, record_scope_change).
    The result re-read, with the action."""
    if result.get("action") != "prepared" or latest is None or cause == "scope":
        return result
    marked = supersede(repository, result["number"], latest["number"], started=cause == "next" and modes.on())
    return {**marked, "action": result["action"]} if marked is not None else result


def _mode_change(repository, old: dict, new: dict) -> dict | None:
    """{from, fromName, to, toName, by, on, at} when `new` was prepared in another mode than `old` (app.engine.modes), or
    None. Who and when: the repository's last choice, when that is the new mode; else no one, now."""
    before, after = modes.of_record(old), modes.of_record(new)
    if before == after:
        return None
    choice = modes.choice_of(repository)
    chose = choice is not None and choice["mode"] == after
    return {"from": before, "fromName": old.get("modeName") or modes.name(before),
            "to": after, "toName": new.get("modeName") or modes.name(after),
            "by": choice["by"] if chose else None, "on": choice["on"] if chose else None,
            "at": choice["at"] if chose and choice["at"] else
            datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")}


# supersededBy.reason, by what superseded it: "scope changed" is the value every earlier record has.
REASONS = {("scope",): "scope changed", ("mode",): "mode changed", ("scope", "mode"): "scope and mode changed",
           ("started",): "new conversion started"}


def superseded_why(by: dict) -> str:
    """supersededBy in words, as the Conversion tab says it: "scope changed", "mode changed from X to Y", both, or "a new
    conversion started"."""
    reasons = by.get("reasons") or (["scope"] if by.get("reason") == "scope changed" else [])
    change = by.get("mode") or {}
    parts = []
    if "scope" in reasons:
        parts.append("scope changed")
    if "mode" in reasons:
        parts.append(f"mode changed from {change.get('fromName') or change.get('from')} to "
                     f"{change.get('toName') or change.get('to')}")
    if "started" in reasons:
        parts.append("a new conversion started")
    return " and ".join(parts) or by.get("reason") or "superseded"


def supersede(repository, number: int, previous: int, *, scope_change: dict | None = None,
              started: bool = False) -> dict | None:
    """Conversion `number` supersedes `previous`, and both records say why: a scope change (`scope_change`, the change
    as app.scope.change describes it), a change of mode (from the two records' modes), or both; else, when `started`, a
    new conversion a person started. The new record keeps `scopeChange` and `modeChange` (each with the conversion it
    supersedes); the previous one gets `supersededBy` {number, reason (REASONS), reasons, scopeVersion, mode: the change
    of mode, by, on, at}. Nothing else of the previous one changes: its branch, worktree, inputs, mode, runbook and
    stages stay as they are, never deleted; a record something already superseded is not touched. Returns the new
    record, or None when there is nothing to record."""
    new = record(repository.engagement_id, repository.slug, number)
    old = record(repository.engagement_id, repository.slug, previous)
    if new is None or old is None:
        return new
    change = _mode_change(repository, old, new)
    why = tuple(r for r, on in (("scope", scope_change is not None), ("mode", change is not None)) if on) \
        or (("started",) if started else ())
    if not why:
        return new
    if scope_change is not None:
        new["scopeChange"] = {**scope_change, "supersedes": previous}
    if change is not None:
        new["modeChange"] = {**change, "supersedes": previous}
    _write_record(new)
    if not old.get("supersededBy"):
        source = scope_change or change or {}
        old["supersededBy"] = {
            "number": number, "reason": REASONS[why], "reasons": list(why),
            **({"scopeVersion": scope_change.get("version")} if scope_change is not None else {}),
            **({"mode": change} if change is not None else {}),
            "by": source.get("by"), "on": source.get("on"),
            "at": source.get("at") or datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")}
        _write_record(old)
    return new


def _outside_context(folder: Path) -> list[str]:
    """Claude Code also reads CLAUDE.md, CLAUDE.local.md and .claude folders above the folder it starts in (Part Q): a
    conversion's worktree under one would hand it instructions that are not the conversion's, the platform's own
    development CLAUDE.md among them. Each one found, by full path; [] when there is none."""
    from app.engine.inputs import claude

    return claude.context_hazards(folder / "wt")


def unsafe_text(hazards: list[str]) -> str:
    """Why Claude Code's inputs are not safe to use here, naming each file or folder."""
    return ("not safe to use here: Claude Code would also read instruction files above the worktree, which are not the "
            f"conversion's: {', '.join(hazards)}. Use GitHub Copilot's inputs, or set RUNS_DIR in backend/.env to a "
            "folder with no CLAUDE.md, CLAUDE.local.md or .claude folder above it, restart the backend and prepare again")


def _commit_scope(worktree: Path, scope: dict) -> dict:
    """Writes and commits, as the platform, the conversion's own solution, in-scope.sln, and the OUT-OF-SCOPE.md notes
    of a scope that leaves a project out (app.scope.files)."""
    from app.scope import files as scope_files

    written = scope_files.write(worktree, scope)
    if written["written"]:
        message = scope_files.COMMIT_MESSAGE if scope["excluded"] else scope_files.COMMIT_MESSAGE_FULL
        gitops.platform_commit(worktree, message, paths=written["written"])
    return written


def worktree_inside(folder: Path, root: Path) -> bool:
    """Whether a conversions folder lies inside the checkout (never allowed)."""
    return folder.resolve().is_relative_to(root.resolve())


def _undo_creation(db, root: Path, folder: Path, worktree: Path, branch: str, plan) -> None:
    """Removes what a failed creation made: the worktree, the conversion's folder (its partial record and runbook), the
    branch and the plan. Each existed only because this creation made it: prepare refuses to start over a folder or
    branch that exists without its record. A sibling's junction in the folder is unlinked, never followed."""
    import os

    if folder.exists():
        for child in folder.iterdir():
            if os.path.isjunction(child):
                os.rmdir(child)                     # the junction only; the sibling it points at is untouched
    gitops.remove(root, worktree)
    gitops._rmtree(folder)
    gitops.git(root, "branch", "-D", branch, check=False)
    if plan is not None:
        db.rollback()
        db.query(models.ConversionUnit).filter_by(plan_id=plan.id).delete()
        db.query(models.ConversionPlan).filter_by(id=plan.id).delete()
        db.commit()


def _prepare_on(db, repository, engagement, root: Path, latest: dict | None, base: str, goal: str,
                sibling_links: list[str], canaries: list[dict], baseline: str | None, lookups_from_discovery: bool,
                refresh: bool, number: int, folder: Path, worktree: Path, branch: str, plan, units,
                not_planned: str | None, scope: dict, hazards: list[str] | None = None, mode: str | None = None,
                owner=None) -> dict:
    """prepare, from the advisories check to the written record and runbook."""
    engagement_id, slug = repository.engagement_id, repository.slug

    # Nothing is changed unless no version the package commits or the inputs would ask for has a known advisory
    # today. The inputs are generated aside first, whole: a superset of what they will ask for.
    with tempfile.TemporaryDirectory() as tmp:
        fresh = generate(db, engagement_id, slug, Path(tmp), engine=engines.COPILOT)
    checked = check_advisories(db, fresh, targets=unit_targets(units), check_age=not lookups_from_discovery)

    planned = [u.target.get("title") for u in units]
    reuse = bool(refresh and latest["baseline"] == base and latest.get("packagesHead")
                 and latest.get("plannedPackageChanges") == planned
                 and (latest.get("scope") or {}).get("excluded", []) == scope["excluded"]
                 and (latest.get("scope") or {}).get("keptProjects", []) == scope["keptProjects"])
    if reuse and plan is not None:
        # The package commits on the branch stand, so this plan is not run: the record keeps the plan that made them.
        db.query(models.ConversionUnit).filter_by(plan_id=plan.id).delete()
        db.delete(plan)
        db.commit()
    if refresh:
        # Not run, so nothing is lost: back to the package commits when the same changes are planned on the same
        # commit, else to the new baseline (the commit discovery scanned), and everything again.
        gitops.git(worktree, "reset", "--hard", "-q", latest["packagesHead"] if reuse else base)
        action = "refreshed"
    else:
        gitops.ensure_branch_worktree(root, worktree, branch, base)
        action = "prepared"
    siblings.link(worktree, root, sibling_links)
    # The scope's files, before the package step, so every build of the conversion builds only what is in scope. A
    # refresh that keeps the package commits keeps the scope commit beneath them: the scope is the same.
    scope_written = ((latest.get("scope") or {}).get("files") or {"written": [], "kept": []}) if reuse \
        else _commit_scope(worktree, scope)
    if reuse:
        changes, applied, step = latest["packageChanges"], latest["applied"], latest.get("packageStep") or {}
    elif plan is None:
        changes, applied, step = [], [], {"seconds": 0, "cycles": 0, "flaky": [], "skipped": not_planned}
    else:
        units, step = run_packages(db, plan, sibling_links)
        changes, applied = [_unit_record(u) for u in units], applied_changes(units)
    packages_head = gitops.head(worktree)
    unguided: list[dict] = []
    secret_references, written, missing = _commit_inputs(db, engagement_id, slug, worktree, applied, unguided,
                                                         mode=mode)

    solutions = sorted(p.name for p in worktree.glob("*.sln"))
    # The conversion builds its own solution, in-scope.sln: exactly the .NET projects in scope.
    solution = scope["build"] or (solutions[0] if solutions else None)
    record = {
        "number": number, "engagement": engagement_id, "repository": slug, "baseline": base, "branch": branch,
        # The conversion mode it was prepared with (app.engine.modes), by id and name: only its inputs were written. No
        # mode (the feature off): every input set, "mixed".
        **mode_fields(mode),
        # Whose it is, the machine its files are on and the checkout its worktree belongs to (app.repositories.owners).
        **owner_fields(db, owner, root),
        # The repository's own files Claude Code reads during the run, when an extension's mode runs in it (Claude Code
        # itself (whose section names them): the Conversion tab warns.
        "ownClaudeContext": own_claude_context(worktree) if modes.runs_in_claude_code(mode) else [],
        # Both engines (Part Q): where each one's instructions and settings are, and whether it is usable here.
        "engines": _engines_of(written, missing, hazards or [], worktree, mode),
        # An installation-specific extension's input set (app.extensions), when one is enabled here: prepared, or why not.
        "extensions": _extensions_of(written, missing, mode),
        # Where the baseline came from: the commit discovery scanned, or the command line's --baseline.
        "baselineFrom": "the --baseline given" if baseline else "the commit discovery scanned"
                        if repository.ingest_commit_sha else "the checkout's HEAD",
        "scannedAt": repository.last_scanned_at.isoformat(timespec="seconds") if repository.last_scanned_at else None,
        # The package step's plan whose units this record reports (a refresh that reuses the commits keeps its plan).
        "planId": (latest.get("planId") if reuse else str(plan.id) if plan is not None else None),
        "folder": str(folder), "worktree": str(worktree), "runbook": str(folder / "RUNBOOK.md"),
        "head": gitops.head(worktree), "platform": instrument.platform_state(),
        "preparedAt": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
        "goal": goal, "solution": solution, "siblingLinks": sibling_links,
        "canaries": canaries, "targetFramework": engagement.target_framework,
        # Every package version the package commits and the inputs ask for, confirmed free of known advisories.
        "packageVersionsChecked": [{**c, "fetchedAt": c["fetchedAt"].isoformat() if c["fetchedAt"] else None}
                                   for c in checked],
        # The package changes the platform applied before the agent: each unit, committed or why not.
        "plannedPackageChanges": planned, "packageChanges": changes, "applied": applied, "packagesHead": packages_head,
        # How long the package step took, its build-and-test cycles, and the tests that failed once and passed on
        # their rerun: flaky, reported, never a failure. `skipped`: why no package change was applied.
        "packageStep": step,
        "leftForAgent": left_for_agent(db, engagement_id, slug, applied, changes),
        # The inputs that name a secret value by its file, key and line instead of quoting it: a warning, never a
        # failure (app.engine.inputs.secrets).
        "secretReferences": secret_references,
        # What has no engine-facing guidance (render.without_guidance), the same for both engines; `incompleteInputs`:
        # the changes the engine is told not to make for want of an instruction, and default answers that would keep
        # what cannot work on the target, each named: a warning on the Conversion tab, never a failure.
        "withoutGuidance": unguided,
        "incompleteInputs": rendering_incomplete(unguided),
        # The projects this conversion covers (app.scope): the ones left out, who decided, when and why, the solution
        # that builds the rest, and the files written for them (`kept`: already there, left as they were).
        "scope": {**scope, "files": scope_written},
        # Untracked files a person left in the worktree (the repository does not ignore them): not the platform's,
        # never committed or changed by it, and no reason to count the conversion as run.
        "untracked": worktree_state(worktree, base)["untracked"],
    }
    _write_record(record)
    Path(record["runbook"]).write_text(render_runbook(record), encoding="utf-8", newline="\n")
    # The stages before the conversion (app.engine.stages): an empty, ignored stage folder, and every stage waiting.
    from app.engine import stages

    stages.prepared(db, repository, record)
    return {**record, "action": action}


def own_claude_context(worktree: Path) -> list[str]:
    """The repository's own CLAUDE.md, CLAUDE.local.md and .claude/ in the worktree (modes.CLAUDE_OWN_CONTEXT): kept
    unchanged, and read by Claude Code during the run."""
    return [p for p in modes.CLAUDE_OWN_CONTEXT if (worktree / p.rstrip("/")).exists()]


def _engines_of(written: dict[str, dict[str, str]], missing: dict[str, str], hazards: list[str], worktree: Path,
                mode: str | None = None) -> dict:
    """{engine: {prepared, usable, unsafe | notPrepared, instructions, settings, ownInstructions}} for the record. In an
    extension's mode (app.engine.modes) neither engine is prepared, and each says so."""
    out = {}
    for engine in engines.ENGINES:
        files = written.get(engine)
        if modes.is_extension(mode):
            out[engine] = {"prepared": False, "usable": False,
                           "notPrepared": f"not this conversion's mode: it was prepared for {modes.name(mode)} only"}
            continue
        if files is None:
            out[engine] = {"prepared": False, "usable": False, "notPrepared": missing.get(engine) or "not prepared"}
            continue
        entry = {"prepared": True, "usable": True, "instructions": _instructions_of(engine, files),
                 "settings": _settings_of(engine, files)}
        if engine == engines.CLAUDE:
            # The repository's own instruction files Claude Code also loads: kept unchanged, named in the runbook.
            entry["ownInstructions"] = [p for p in ("CLAUDE.md", "CLAUDE.local.md", ".claude/CLAUDE.md")
                                        if p not in files and (worktree / p).is_file()]
            if hazards:
                entry.update(usable=False, unsafe=unsafe_text(hazards), hazards=hazards)
        out[engine] = entry
    return out


def _extensions_of(written: dict[str, dict[str, str]], missing: dict[str, str], mode: str | None = None) -> dict:
    """{extension id: {prepared, notPrepared | manifest, ...}} for the enabled extensions with an input set (app.extensions):
    {} on an installation without one. In a mode (app.engine.modes), only the mode's own: none for ai-assistant."""
    from app import extensions

    out = {}
    for hooks in extensions.enabled():
        if not modes.includes({"mode": mode}, hooks.id):
            continue
        if hooks.id in written:
            entry_of = getattr(hooks, "record_entry", None)
            out[hooks.id] = {"prepared": True, "manifest": extensions.manifest_path(hooks.id),
                             **(entry_of(written[hooks.id]) if callable(entry_of) else {})}
        elif hooks.id in missing:
            out[hooks.id] = {"prepared": False, "notPrepared": missing[hooks.id]}
    return out


def _instructions_of(engine: str, files: dict[str, str]) -> str:
    from app.engine import paths
    from app.engine.inputs import claude

    if engine == engines.COPILOT:
        return paths.COPILOT_INSTRUCTIONS
    return next(p for p in (claude.INSTRUCTIONS, claude.INSTRUCTIONS_ALTERNATIVE) if p in files)


def _settings_of(engine: str, files: dict[str, str]) -> str | None:
    from app.engine.inputs import claude

    return next((p for p in (claude.SETTINGS, claude.SETTINGS_ALTERNATIVE) if p in files), None)


def left_for_agent(db, engagement_id: str, slug: str, applied: list[dict], changes: list[dict]) -> dict:
    """What the agent's inputs still ask for: each item with its resolution and places (a package item's values),
    the package changes that did not go green, and the assisted ones (breaking upgrades)."""
    from app.engine.inputs import model_for, secrets

    model, repository = model_for(db, engagement_id, slug, applied)
    model = secrets.redact(model, Path(repository.local_path))     # a secret is named by where it is, never quoted
    return {"items": [{"item": i["id"], "resolution": (i["resolution"] or {}).get("id"), "places": len(i["occurrences"]),
                       "values": [o.get("value") for o in i["occurrences"]] if i["id"].startswith("package-") else []}
                      for i in model["items"]],
            "packageChangesNotGreen": [c for c in changes if c["automation"] == "deterministic"
                                       and c["status"] not in SATISFIED],
            "assisted": [c for c in changes if c["automation"] != "deterministic"]}


def verify_command(record: dict, branch: str | None = None, base: str | None = None) -> str:
    return (f"python -m app.engine.convert verify --engagement {record['engagement']} --repository {record['repository']} "
            f"--branch {branch or record['branch']}" + (f" --base {base[:8]}" if base else ""))


def runbook_not_converted(record: dict) -> str:
    """The runbook's list of the projects this track does not convert, the same as both engines' instructions."""
    from app.engine.inputs import render

    scope = record.get("scope") or {}
    lines = render.not_converted_lines({"scope": {"notConverted": scope.get("notConverted") or [],
                                                  "build": scope.get("build")}})
    return ("\n".join(lines) + "\n") if lines else ""


def solution_path(record: dict) -> str:
    """The full path of the solution the conversion builds: the worktree's in-scope.sln."""
    solution = record.get("solution") or "<solution>.sln"
    return f"{record['worktree']}\\{solution}" if "\\" in record["worktree"] else f"{record['worktree']}/{solution}"


def work_item_names(record: dict) -> list[str]:
    """The work items of the conversion, in order, from Claude Code's skills on the branch at its inputs commit."""
    from app.engine import paths

    worktree = Path(record["worktree"])
    if not worktree.exists() or not record.get("head"):
        return []
    names = gitops.git(worktree, "ls-tree", "-r", "--name-only", record["head"], "--", paths.CLAUDE_SKILLS_DIR,
                       check=False).splitlines()
    return sorted({paths.work_item_name(n) for n in names if paths.is_work_item(n)})


def design_work_items(record: dict) -> list[str]:
    """The work items whose approach is confirmed with the developer before any code changes (the instructions' "Design
    questions before converting", render.design_section), from the inputs on the branch at its inputs commit."""
    from app.engine import paths
    from app.engine.inputs import claude, render

    worktree = Path(record["worktree"])
    if not worktree.exists() or not record.get("head"):
        return []
    for path in (paths.COPILOT_INSTRUCTIONS, claude.INSTRUCTIONS, claude.INSTRUCTIONS_ALTERNATIVE):
        text = gitops.git(worktree, "show", f"{record['head']}:{path}", check=False)
        if text.strip():
            return render.design_items_in(text)
    return []


def runbook_design(record: dict) -> str:
    """The runbook's step for the design questions both engines ask first, or "" when no work item has them."""
    from app.engine import paths

    names = design_work_items(record)
    if not names:
        return ""
    return ("\n**Expect questions first.** Before changing any code, the assistant asks you 3 to 5 questions about how to "
            "implement each of these work items, all in one round: " + ", ".join(f"`{n}`" for n in names) + ". Answer "
            "them, or send this to accept the default each question names:\n\n```text\nUse the defaults.\n```\n\n"
            f"It records the questions and your answers in `{paths.DESIGN_DECISIONS}`, committed with the first work "
            "item, then works through every work item without asking them again.\n")


def runbook_scope(record: dict) -> str:
    """The runbook's section on the projects left out (Part O), the same list as the instructions and the decision
    sheet: by name and path, with who, when and why. "" when every project is in scope."""
    from app.engine.inputs import render

    scope = record.get("scope") or {}
    excluded = scope.get("left") or []
    if not excluded:
        return ""
    model = {"scope": {"excluded": excluded, "build": scope.get("build"), "decidedBy": scope.get("decidedBy"),
                       "decidedAt": scope.get("decidedAt"), "reason": scope.get("reason")}}
    lines = render.scope_listing(model, "## Conversion scope: the projects left out")
    lines += ["", "The agent must not change, retarget or fix any of them; its instructions say so, and to stop and say so "
              "if a change seems to need one. The verifier reports any change inside one (other than its "
              "`OUT-OF-SCOPE.md`) as a scope violation, and a branch with one cannot be PROVEN."]
    return "\n".join(lines) + "\n"


def _runbook_values(record: dict) -> dict:
    extra = {}
    if record.get("techStack"):
        from app.engine import convert_stack
        extra = convert_stack.runbook_values(record)
    return dict(
        **extra,
        repository=record["repository"], branch=record["branch"], worktree=record["worktree"],
        solution=record.get("solution") or "<solution>.sln", solution_path=solution_path(record),
        base=record["baseline"][:8], head=(record.get("head") or "")[:8],
        platform=instrument.describe(record["platform"]),
        target=framework_name(record["targetFramework"]), stuck_minutes=STUCK_MINUTES,
        verify_command=verify_command(record),
        scope_section=("\n" + runbook_scope(record)) if runbook_scope(record) else "",
        not_converted_section=("\n" + runbook_not_converted(record)) if runbook_not_converted(record) else "")


def runbook_section(record: dict, engine: str) -> str:
    """The runbook's complete section for one engine (A: GitHub Copilot, B: Claude Code)."""
    from app.engine.inputs import claude

    state = engines.of_conversion(record)[engine]
    values = _runbook_values(record)
    if not state.get("prepared"):
        return (f"## {'A' if engine == engines.COPILOT else 'B'}. {engines.name(engine)}\n\n"
                f"Not prepared for {engines.name(engine)}: {state.get('notPrepared')}.\n")
    # A record from before both engines keeps its one engine's paths at the top level.
    legacy = record if not record.get("engines") else {}
    state = {"instructions": legacy.get("instructions"), "settings": legacy.get("settings"),
             "ownInstructions": legacy.get("ownInstructions"), **{k: v for k, v in state.items() if v is not None}}
    own = state.get("ownInstructions") or []
    names = work_item_names(record)
    values.update(
        opening=opening_for(record, engine),
        unsafe=(f"\n> **{state['unsafe'][0].upper() + state['unsafe'][1:]}.**\n") if state.get("unsafe") else "",
        instructions=state.get("instructions") or claude.INSTRUCTIONS,
        settings=state.get("settings") or claude.SETTINGS,
        settings_scope=", and no edit inside a project left out of the scope" if (record.get("scope") or {}).get("left") else "",
        own_claude_md=("| " + ", ".join(f"`{f}`" for f in own) + " | The repository's own, kept unchanged. Claude Code "
                       "loads it too; where it and the conversion's instructions disagree, the conversion's "
                       "instructions say they win for this conversion. |\n") if own else "",
        work_items=("The work items, in order: " + ", ".join(f"`{n}`" for n in names) + ".") if names else "",
        design_questions=runbook_design(record))
    sections = RUNBOOK_SECTIONS_NPM if record.get("techStack") else RUNBOOK_SECTIONS
    text = string.Template(sections[engine].read_text(encoding="utf-8")).substitute(values)
    if record.get("techStack"):
        return text  # a React / npm conversion has no stages before it (app.engine.convert_stack)
    # Its first step marks the conversion stage as started (app.engine.stages), after the section's heading.
    from app.engine import stages

    heading, _, rest = text.partition("\n")
    return heading + "\n" + stages.conversion_marker_step(record) + rest


def runbook_header(record: dict) -> str:
    from app.engine import external

    config = external.current()
    values = _runbook_values(record)
    mode = modes.of_record(record)
    name = record.get("modeName") or modes.name(mode)
    both = ("The conversion is prepared for both assistants: GitHub Copilot (section A) and Claude Code (section B). Use "
            "whichever is installed on this machine, and follow only its section.")
    if modes.is_extension(mode):
        values["follow_line"] = f"Conversion mode: {name}. Follow section C."
        values["prepared_for"] = (f"The conversion is prepared in the {name} mode only: its inputs are the only ones on "
                                  "the branch, and section C is the only section.")
    else:
        values["follow_line"] = ("" if mode == modes.MIXED else f"Conversion mode: {name}. ") + \
            "GitHub Copilot users: follow section A. Claude Code users: follow section B."
        values["prepared_for"] = both
    values["stages_line"] = (
        "**Stages:** none before the conversion; it starts straight after preparation."
        if modes.is_extension(mode) else
        "**Stages, in order:** the review (optional), "
        + (f"{config.label} (optional), " if config.enabled else "")
        + "then the conversion. The Conversion tab shows each stage's status and only the current stage's section; "
        "press **Skip** there, with a reason, to leave an optional stage out.")
    template = RUNBOOK_TEMPLATE_NPM if record.get("techStack") else RUNBOOK_TEMPLATE
    return string.Template(template.read_text(encoding="utf-8")).substitute(values)


def stage_sections(record: dict) -> dict:
    """The runbook sections of the stages before the conversion (app.engine.stages): {"review": {engine: text},
    "external": text or None, "externalConversion": text or None, "externalName": its display name or None}."""
    from app.engine import external, stages

    from app import extensions

    config = external.current()
    # Only the conversion's own mode's (app.engine.modes): an extension's mode has no review stage.
    return {"review": {e: stages.review_section(record, e) for e in modes.engines_of(record)},
            "external": stages.external_section(record, config) if config.enabled else None,
            "externalConversion": stages.external_conversion_section(record, config) if config.enabled else None,
            "externalName": config.label if config.enabled else None,
            # An enabled extension's section (app.extensions): offered straight after preparation, whatever the stage.
            "extensions": [x for x in extensions.runbook_sections(record) if modes.includes(record, x["id"])]}


def runbook_footer(record: dict) -> str:
    mode = modes.of_record(record)
    return (f"\n## After fixing an instruction\n\nTo start again, run this from `backend`:\n\n```powershell\n"
            f"python -m app.engine.convert prepare --engagement {record['engagement']} --repository "
            f"{record['repository']}\n```\n\nIf this conversion has not been run, its inputs are refreshed in place, "
            + (f"in its mode, {record.get('modeName') or modes.name(mode)}. " if modes.is_extension(mode)
               else "for both assistants. ")
            + "Otherwise it prepares the next conversion, with its own worktree and runbook.\n")


def runbook_for(record: dict, engine: str) -> str:
    """What the Conversion tab shows for one engine: the shared header, that engine's section, and the footer."""
    return runbook_header(record) + "\n" + runbook_section(record, engine) + runbook_footer(record)


def render_runbook(record: dict) -> str:
    """RUNBOOK.md: the shared header; the stages before the conversion (the review, for each engine, and the external
    preparation when enabled); then a complete section for each engine, GitHub Copilot's and Claude Code's, and the
    external tool's under its display name when enabled."""
    own = modes.engines_of(record)              # both engines, or none in an extension's mode (app.engine.modes)
    if record.get("techStack"):
        # A React / npm conversion has no stage before it (app.engine.convert_stack): the header, a section for each engine.
        return (runbook_header(record) + "".join("\n" + runbook_section(record, e) for e in own)
                + runbook_footer(record))
    sections = stage_sections(record)
    before = "".join("\n" + text for text in sections["review"].values())
    if sections["external"]:
        before += "\n" + sections["external"]
    if not before:
        before = "\nNone: this conversion's mode has no stage before the conversion.\n"
    conversion = "".join("\n" + runbook_section(record, e) for e in own)
    if sections["externalConversion"]:
        conversion += "\n" + sections["externalConversion"]
    conversion += "".join("\n" + x["runbook"] for x in sections["extensions"])
    return (runbook_header(record) + "\n# Before the conversion\n" + before + "\n# The conversion\n" + conversion
            + runbook_footer(record))


# ---------------------------------------------------------------- approved test removals

def approvals_path(engagement_id: str, slug: str) -> Path:
    return planner.RUNS / engagement_id / slug / "approvals.json"


def approvals_for(engagement_id: str, slug: str, branch: str) -> list[dict]:
    path = approvals_path(engagement_id, slug)
    return (json.loads(path.read_text(encoding="utf-8")).get(branch) or []) if path.exists() else []


def approve_removal(engagement_id: str, slug: str, branch: str, tests: list[str], reason: str, by: str) -> list[dict]:
    """A person approves the removal of tests (a test's name, or a test file's path) from a branch, with a reason
    (Part N). The verifier records each approval and does not count the removal against the verdict; an unapproved
    removal still fails it. Engagement data, under RUNS_DIR."""
    if not reason.strip() or not by.strip():
        raise ValueError("an approval needs a reason and the name of the person approving")
    path = approvals_path(engagement_id, slug)
    data = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    at = datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")
    kept = [a for a in data.get(branch, []) if a["test"] not in tests]
    data[branch] = kept + [{"test": t, "reason": reason.strip(), "approvedBy": by.strip(), "at": at} for t in tests]
    path.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8", newline="\n")
    return data[branch]


# ---------------------------------------------------------------- verify

def assistants() -> dict[str, str]:
    """{assistant: its name} Verify offers: both engines, and the external tool under its display name while the
    external preparation is enabled (app.engine.external)."""
    from app.engine import external

    from app import extensions

    out = dict(engines.NAMES)
    config = external.current()
    if config.enabled:
        out[external.ASSISTANT] = config.label
    out.update(extensions.assistants())        # an installation-specific extension's (app.extensions), when enabled
    return out


def assistants_for(rec: dict | None) -> dict[str, str]:
    """{assistant: its name} Verify offers for this conversion (app.engine.modes): both engines for ai-assistant, which
    keeps the choice of which did it; the extension's assistant for an extension's mode; every one for "mixed". The
    external tool while the external preparation is enabled, which is a stage, not a mode, in every mode."""
    mode = modes.of_record(rec)
    offered = assistants()
    if mode == modes.MIXED:
        return offered
    from app.engine import external

    if modes.is_extension(mode):
        own = modes.assistant_of(mode)
        out = {own: offered.get(own) or (rec or {}).get("modeName") or modes.name(mode)}
    else:
        out = {e: offered[e] for e in engines.ENGINES}
    if external.ASSISTANT in offered:
        out[external.ASSISTANT] = offered[external.ASSISTANT]
    return out


def check_assistant(assistant: str) -> str:
    if assistant not in assistants():
        raise ValueError(f"unknown assistant '{assistant}': one of {', '.join(assistants())}")
    return assistant


def record_assistant(rec: dict, assistant: str) -> dict:
    """Records, in conversion.json, which assistant did the conversion, as the person verifying it said: an engine, or
    the external tool (with its display name)."""
    entry = {"engine": check_assistant(assistant),
             "at": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")}
    if assistant not in engines.ENGINES:
        entry["name"] = assistants()[assistant]
    rec = {**rec, "assistant": entry}
    _write_record(rec)
    return rec


def assistant_name(rec: dict | None) -> str | None:
    """The name of the assistant that did the conversion, as Verify recorded it; None before."""
    entry = (rec or {}).get("assistant") or {}
    engine = entry.get("engine")
    if not engine:
        return None
    return engines.NAMES.get(engine) or entry.get("name") or engine


def verify(db, engagement_id: str, slug: str, branch: str, *, base: str | None = None, label: str | None = None,
           refresh_baseline: bool = False, assistant: str | None = None) -> dict:
    """`assistant`: which one did the conversion (Part Q), recorded in conversion.json and VERIFICATION.md. Omitted, the
    one recorded at an earlier verification, else the one a record from before both engines was prepared for."""
    from app.engine import verifier

    known = records(engagement_id, slug)
    own = next((r for r in reversed(known) if r["branch"] == branch), None)
    if own is not None and assistant:
        own = record_assistant(own, assistant)
    facts = own or (known[-1] if known else {})
    base = base or (own or {}).get("baseline")
    if not base:
        raise RuntimeError(f"{branch} is not a prepared conversion of {slug}: give its baseline with --base")
    # The repository's facts, as the verifier's configuration: no experiment, no frozen package lookups.
    config = {"sibling_links": facts.get("siblingLinks") or [], "canaries": facts.get("canaries") or [],
              # Package upgrades against the versions the branch's inputs asked for, not today's newest release.
              "package_targets_from_inputs": True,
              # Removed tests a person approved, with a reason: recorded, not counted (approve_removal).
              "approved_test_removals": approvals_for(engagement_id, slug, branch),
              # The scope the branch's conversion was prepared with (Part O): its own solution is built and tested,
              # and the projects it left out are not counted.
              "scope": (own or {}).get("scope") or {},
              # The package step's plan of this conversion, whose baseline is the one measured for its scope: never
              # another conversion's from the same commit (a scope change makes several, app.scope.change).
              # A record from before plans were recorded (no planId) keeps the earlier rule: any plan at the commit.
              **({"own_plan": own["planId"]} if own is not None and "planId" in own else {}),
              # The assistant that did the conversion (Part Q), named in VERIFICATION.md: its own instructions are
              # the ones the verifier reads on the branch, never the other engine's copy of them.
              "engine": assistant or (engines.ran_with(own) or (engines.of_record(own) if not own.get("engines") else None))
              if own else assistant}
    repository = (db.query(models.Repository).filter_by(engagement_id=engagement_id, slug=slug)
                  .filter(models.Repository.deleted_at.is_(None)).one_or_none())
    if own is not None and repository is not None:
        # The checkout its worktree belongs to: its owner's clone (app.repositories.owners), whoever scanned last.
        config["checkout"] = str(checkout_of(db, repository, own))
    if config["engine"] and config["engine"] not in engines.ENGINES:
        # The external tool (app.engine.external) or an extension's assistant: VERIFICATION.md names it, and the inputs
        # read are the ones the branch has. Every input set says the same, so for a conversion prepared with all of
        # them, or both engines', GitHub Copilot's copy; in an extension's mode (app.engine.modes) the extension's own,
        # through its `work_items`.
        config["assistant_name"] = assistant_name(own) or config["engine"]
        config["engine"] = modes.of_record(own) if modes.is_extension(modes.of_record(own)) else engines.COPILOT
    from app.repositories import owners

    with scope_service.as_owner(owners.owner_of(repository, own) if own is not None and repository is not None else None):
        return verifier.verify(db, engagement_id=engagement_id, slug=slug, base=base, ref=branch,
                               label=label or branch.replace("/", "-"), config=config, refresh_baseline=refresh_baseline)


# ---------------------------------------------------------------- the command line

def main(argv: list[str] | None = None) -> int:
    from app.db import SessionLocal
    from app.engine import verifier

    parser = argparse.ArgumentParser(prog="python -m app.engine.convert", description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("prepare", help="a branch and worktree from the baseline, with the inputs and RUNBOOK.md")
    p.add_argument("--engagement", required=True)
    p.add_argument("--repository", required=True, help="repository slug")
    p.add_argument("--baseline", help="the commit to convert (default: the previous conversion's, else the checkout's HEAD)")
    p.add_argument("--goal", help="the first line of the opening message (default: the previous conversion's)")
    p.add_argument("--sibling-link", action="append", dest="sibling_links",
                   help="a folder beside the checkout the repository reaches by relative path (repeatable)")
    p.add_argument("--canary-file")
    p.add_argument("--canary-find")
    p.add_argument("--canary-replace")
    p.add_argument("--canary-why")
    v = sub.add_parser("verify", help="the verifier on a branch against its baseline")
    v.add_argument("--engagement", required=True)
    v.add_argument("--repository", required=True, help="repository slug")
    v.add_argument("--branch", required=True)
    v.add_argument("--base", help="the baseline commit (default: the conversion record's)")
    v.add_argument("--label", help="names the verification folder (default: the branch, '/' as '-')")
    v.add_argument("--refresh-baseline", action="store_true", help="re-run discovery on the base commit")
    from app import extensions

    v.add_argument("--assistant", choices=(*engines.ENGINES, "external", *extensions.ids()), help="which assistant did the conversion (recorded); external: the external preparation's tool, when enabled; an installation-specific extension's id, when enabled")
    a = sub.add_parser("approve-removal", help="approve, with a reason, the removal of tests from a branch")
    a.add_argument("--engagement", required=True)
    a.add_argument("--repository", required=True, help="repository slug")
    a.add_argument("--branch", required=True)
    a.add_argument("--test", action="append", required=True, dest="tests", help="a test's name or a test file (repeatable)")
    a.add_argument("--reason", required=True)
    a.add_argument("--by", required=True, help="the person approving")
    args = parser.parse_args(argv)

    db = SessionLocal()
    try:
        if args.command == "prepare":
            canary = [args.canary_file, args.canary_find, args.canary_replace, args.canary_why]
            if any(canary) and not all(canary):
                parser.error("a canary needs all four: --canary-file, --canary-find, --canary-replace, --canary-why")
            canaries = ([{"file": canary[0], "find": canary[1], "replace": canary[2], "why": canary[3]}]
                        if all(canary) else None)
            options = dict(baseline=args.baseline, goal=args.goal, sibling_links=args.sibling_links, canaries=canaries)
            try:
                r = prepare(db, args.engagement, args.repository, **options)
            except ResultsMixed as mixed:
                raise SystemExit(f"refused: {mixed}")
            except LookupsStale as stale:
                # Part N: refreshed, never refused. Discovery answers the lookups again (its own prepare step off,
                # so these options are kept), then prepare runs on what it answered.
                from app.repositories import cli as repositories_cli

                print(f"{stale}: running discovery to refresh them")
                execution = repositories_cli.discover(db, _repository(db, args.engagement, args.repository),
                                                      prepare_conversion=False)
                if execution.batch_status != "COMPLETED":
                    raise SystemExit(f"discovery ended {execution.batch_status}: nothing prepared")
                r = prepare(db, args.engagement, args.repository, lookups_from_discovery=True, **options)
            print(f"{r['action']} {args.repository} {r['branch']} at {r['head'][:8]} (baseline {r['baseline'][:8]})")
            print(f"worktree: {r['worktree']}")
            print(f"runbook:  {r['runbook']}")
            for c in r["packageChanges"]:
                print(f"  package {c['sequence']:>3} {c['status']:<14} {(c['commit'] or '')[:8]:<8} {c['title']}"
                      + (f"  ({c['reason']})" if c["status"] not in SATISFIED and c["reason"] else ""))
            step = r.get("packageStep") or {}
            print(f"package step: {step.get('seconds', 0)} s, {step.get('cycles', 0)} build-and-test cycle(s)")
            for f in step.get("flaky") or []:
                print(f"  flaky: {f['test']} ({f['project']}) failed once in {f['where']} and passed on its rerun")
            left = r["leftForAgent"]
            print(f"left for the agent: {len(left['items'])} instruction item(s); "
                  f"{len(left['packageChangesNotGreen'])} package change(s) not green; {len(left['assisted'])} assisted")
            checked = r["packageVersionsChecked"]
            oldest = min((c["fetchedAt"] for c in checked if c["fetchedAt"]), default=None)
            print(f"package versions asked for: {len(checked)}, none with a known advisory"
                  + (f" (lookups from {oldest[:16]} UTC or later)" if oldest else ""))
        elif args.command == "approve-removal":
            for x in approve_removal(args.engagement, args.repository, args.branch, args.tests, args.reason, args.by):
                print(f"approved: {x['test']} ({x['reason']}; {x['approvedBy']}, {x['at']})")
        else:
            report = verify(db, args.engagement, args.repository, args.branch, base=args.base, label=args.label,
                            refresh_baseline=args.refresh_baseline, assistant=args.assistant)
            print(f"{report['label']}: {report['verdict']}")
            for reason in report["reasons"]:
                print(f"  - {reason}")
            print(f"  {verifier.RUNS / args.engagement / args.repository / 'verification' / report['label'] / 'VERIFICATION.md'}")
    finally:
        db.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
