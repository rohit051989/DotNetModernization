"""A repository's conversions in the database (app.results): what the Conversion tab shows, as its owner's machine
last saw them, for everyone on another machine.

A conversion lives on the machine its repository was registered on: its record, worktree, runbook and VERIFICATION.md
are files under that machine's RUNS_DIR, and its state comes from git there. The owner's platform publishes them here
whenever it reads them (the tab), prepares a conversion or verifies one; every other platform shows what was
published, saying whose machine it is on and as of when. Evidence files and worktrees stay on the owner's machine.
"""
import datetime
import json
from pathlib import Path

from sqlalchemy.orm import Session

from app import models
from app.auth import machine
from app.engine import engines, modes
from app.repositories import owners


def _verification(rec: dict, s: dict) -> dict | None:
    from app.engine import convert

    v = s["verification"]
    if not v:
        return None
    md = convert.planner.RUNS / rec["engagement"] / rec["repository"] / "verification" / v["label"] / "VERIFICATION.md"
    return {"verdict": v["verdict"], "reasons": v["reasons"], "verifiedAt": v["verifiedAt"], "tip": v["tip"],
            "markdown": md.read_text(encoding="utf-8") if md.exists() else "", "current": s["verificationIsCurrent"]}


# Where each engine's instruction files are in a conversion's worktree (app.engine.inputs.render and .claude).
INSTRUCTION_FILES = {"github-copilot": (".github/upgrades/skills", "applying-*.md"),
                     "claude-code": (".claude/skills", "applying-*/SKILL.md")}


def instructions(worktree: str) -> dict:
    """Each engine's instruction files in the conversion's worktree, one per change: {engine: [{name, title, text}]},
    `name` its path in the worktree and `title` its first heading. Published with the conversion, so every machine
    shows them from the database; a worktree that is not on this machine (removed) has none."""
    root = Path(worktree)
    out = {}
    for engine, (where, pattern) in INSTRUCTION_FILES.items():
        folder = root / where
        files = []
        for f in sorted(folder.glob(pattern)) if folder.is_dir() else []:
            text = f.read_text(encoding="utf-8", errors="replace")
            title = next((line[2:].strip() for line in text.splitlines() if line.startswith("# ")), f.parent.name)
            files.append({"name": f.relative_to(root).as_posix(), "title": title, "text": text})
        out[engine] = files
    return out


def _engines(rec: dict) -> dict:
    from app.engine import convert

    out = {}
    for engine, state in engines.of_conversion(rec).items():
        out[engine] = {k: state.get(k) for k in ("prepared", "usable", "unsafe", "notPrepared")}
        if state.get("prepared"):
            out[engine].update(opening=convert.opening_for(rec, engine), runbook=convert.runbook_for(rec, engine))
    return out


def _extensions(rec: dict) -> list[dict]:
    """[{id, name, prepared, notPrepared, needsDecision, runbook, check}] for each enabled extension with a runbook
    section (app.extensions); [] on an installation without one."""
    from app import extensions

    recorded = rec.get("extensions") or {}
    return [{**{k: v for k, v in (recorded.get(x["id"]) or {}).items() if k != "manifest"}, **x}
            for x in extensions.runbook_sections(rec) if modes.includes(rec, x["id"])]


def _one_engine(rec: dict, s: dict) -> dict | None:
    """For a conversion prepared before every conversion got both engines' inputs: {engine, missing, how} — the engine
    it has, the one it lacks, and how to add it. None for one prepared for both. Nothing adds it on its own: an unrun
    one gains it at its next rescan or prepare; a run one keeps its one engine, and the next conversion has both."""
    if rec.get("engines") or s["state"] == "removed":
        return None
    only = engines.of_record(rec)
    missing = next(e for e in engines.ENGINES if e != only)
    if s["state"] == "prepared":
        how = (f"It has not been run, so its next preparation adds {engines.name(missing)}'s inputs: rescan the "
               "repository, or prepare it from the command line (python -m app.engine.convert prepare --engagement "
               f"{rec['engagement']} --repository {rec['repository']}).")
    else:
        how = (f"It counts as run ({s['runBecause'] or 'it has been verified'}), so it keeps its one engine: start the "
               f"next conversion to have {engines.name(missing)}'s inputs too.")
    return {"engine": only, "missing": missing, "how": how}


def included_projects(rec: dict) -> list[str]:
    """Every project in the conversion's scope, by path: as its record lists them; for a record prepared before it
    did (2026-12-19), the projects its own solution builds and those this track does not convert."""
    scope = rec.get("scope") or {}
    if scope.get("included") is not None:
        return list(scope["included"])
    return sorted({*(p["path"] for p in scope.get("keptProjects") or []), *(p["path"] for p in scope.get("notConverted") or [])},
                  key=str.lower)


def local_snapshot(repo: models.Repository) -> dict:
    """The conversions as this machine's files and git have them: one entry per conversion record, newest first, with
    its runbook and VERIFICATION.md; the last preparation attempt; and the commit the next conversion would start
    from."""
    from app.conversion import gitops
    from app.engine import convert, external, stages
    from app.steps.conversion_preparation import LAST_PREPARE

    entries = []
    for rec in reversed(convert.here_records(repo.engagement_id, repo.slug)):
        s = convert.status(rec)
        runbook = Path(rec["runbook"])
        entries.append({
            "number": rec["number"], "branch": rec["branch"], "state": s["state"], "baseline": rec["baseline"],
            "baseline_from": rec.get("baselineFrom"), "scanned_at": rec.get("scannedAt"), "head": s["head"],
            "commits_beyond_inputs": s["commitsBeyondInputs"], "uncommitted": s["uncommitted"], "worktree": rec["worktree"],
            # The one check of whether it has been run (app.engine.convert.not_run_because) and the untracked files it
            # does not count.
            "untracked": s["untracked"], "run_because": s["runBecause"],
            "one_engine": _one_engine(rec, s),
            "prepared_at": rec.get("preparedAt"), "runbook_path": str(runbook),
            "runbook": runbook.read_text(encoding="utf-8") if runbook.exists() else None,
            # An extension's mode has no engine's first message: its runbook section gives its own.
            "opening_message": None if modes.is_extension(modes.of_record(rec)) else convert.opening_for(rec),
            # The conversion mode it was prepared with (app.engine.modes), by id and name: "mixed" for every input set.
            # The tab shows only that mode's inputs, and Verify offers only its assistants (and the external tool's).
            "mode": modes.of_record(rec), "mode_name": rec.get("modeName") or modes.name(modes.of_record(rec)),
            "mode_change": rec.get("modeChange"),
            "own_claude_context": rec.get("ownClaudeContext") or [],
            "assistants": convert.assistants_for(rec),
            # Both engines (36-COPILOT-ENHANCED-CONVERSION Part Q): whether each was prepared and is usable here, its
            # own first message and its runbook (the shared header and its section), for the tab's engine view.
            "engines": _engines(rec),
            # Each engine's instruction files, with their text (the tab's "Instructions for ..."): published, so a
            # person on another machine reads them too. Only the instructions route sends them.
            "instructions": instructions(rec["worktree"]),
            "assistant": engines.ran_with(rec), "assistant_name": convert.assistant_name(rec),
            # The stages before the conversion (app.engine.stages): which this machine gives the conversion, and their
            # runbook sections. Their status is in the database, the same on every machine.
            "stages_present": stages.present(external.current().enabled),
            "stage_runbooks": convert.stage_sections(rec),
            # An installation-specific extension's path (app.extensions), when one is enabled: its runbook section,
            # offered straight after preparation whatever the stage, and its post-check's last result.
            "extensions": _extensions(rec),
            "package_step": rec.get("packageStep") or {}, "left_for_agent": rec.get("leftForAgent") or {},
            "verify_refusal": convert.verify_refusal(rec), "verification": _verification(rec, s),
            "plan_id": rec.get("planId"),
            # A scope change (app.scope.change): the one that created this conversion, and the later conversion that
            # superseded this one, each {version, by, on, at, ...}; None when neither happened.
            "scope_change": rec.get("scopeChange"), "superseded_by": rec.get("supersededBy"),
            # A superseded conversion nobody ran, removed from the Conversion tab (app.engine.convert.remove_superseded):
            # {by, on, at, worktree, branch}; its record stays.
            "removed": rec.get("removed"),
            # Whose it is and the machine its files are on (app.repositories.owners): a record from before several
            # owners belongs to the repository's owner from then, on this machine.
            "owner_user_id": owners.owner_of(repo, rec), "owner_name": (rec.get("owner") or {}).get("name"),
            "machine": rec.get("machine") or machine.hostname(),
            # The scope it was prepared with (36-COPILOT-ENHANCED-CONVERSION Part O): kept once it has been run.
            "scope": {"left_out": len((rec.get("scope") or {}).get("excluded") or []),
                      "projects": (rec.get("scope") or {}).get("projects"),
                      # A conversion prepared before its own solution was built built a solution filter.
                      "build": (rec.get("scope") or {}).get("build") or (rec.get("scope") or {}).get("filter"),
                      # Projects this track does not convert (an SSIS .dtproj, ...): never in in-scope.sln.
                      "not_converted": [p["path"] for p in (rec.get("scope") or {}).get("notConverted") or []],
                      # Every project in its scope, by path (app.results.picked): the Scope tab's "Picked by owners".
                      "included": included_projects(rec)},
        })
    root = Path(repo.local_path)
    head = gitops.git(root, "rev-parse", "HEAD", check=False).strip() if root.exists() else ""
    subject = gitops.git(root, "log", "-1", "--format=%s", check=False).strip() if head else ""
    last = convert.conversions_dir(repo.engagement_id, repo.slug) / LAST_PREPARE
    return {
        "entries": entries,
        "next": {"starts_from": head or None, "starts_from_subject": subject or None},
        "last_prepare": json.loads(last.read_text(encoding="utf-8")) if last.exists() else None,
    }


def check_stages(db: Session, repo: models.Repository) -> None:
    """The latest conversion's stages, read from the evidence in its worktree (app.engine.stages.check), on the
    repository's machine. Never fails the read: a problem is logged and the stored statuses stand."""
    import logging

    from app.engine import stages

    try:
        stages.check(db, repo)
    except Exception:       # the tab still shows the conversions, with the statuses last stored
        db.rollback()
        logging.getLogger(__name__).exception("conversion stages of %s not checked", repo.slug)


def publish(db: Session, repo: models.Repository, snapshot: dict | None = None) -> dict:
    """Stores this machine's view of the repository's conversions, when it differs from what is stored: one row per
    machine, so each owner's machine publishes its own. Each conversion here gets its number's row
    (app.engine.numbers) if it has none yet. A machine with no conversion of the repository stores nothing. The caller
    commits."""
    from app.engine import convert, numbers

    snapshot = snapshot if snapshot is not None else local_snapshot(repo)
    host = machine.hostname()
    row = db.get(models.ConversionResult, (repo.id, host))
    conversions = {"entries": snapshot["entries"], "next": snapshot["next"]}
    numbers.register(db, repo, convert.here_records(repo.engagement_id, repo.slug), host)
    if row is None and not snapshot["entries"]:
        return snapshot
    if row is None:
        db.add(models.ConversionResult(repository_id=repo.id, conversions=conversions,
                                       last_prepare=snapshot["last_prepare"], published_host=machine.hostname()))
    elif row.conversions != conversions or row.last_prepare != snapshot["last_prepare"]:
        row.conversions, row.last_prepare = conversions, snapshot["last_prepare"]
        row.published_host = machine.hostname()
        row.published_at = datetime.datetime.now(datetime.timezone.utc)
    db.flush()
    return snapshot


def stored_snapshot(db: Session, repo: models.Repository, *, except_host: str | None = None) -> tuple[dict, list]:
    """What every machine (but `except_host`) last published, merged: each entry carries the machine it is on
    (`machine`) and when that machine published it (`published_at`); newest number first. Returns (snapshot, rows)."""
    rows = [r for r in db.query(models.ConversionResult).filter(models.ConversionResult.repository_id == repo.id)
            .order_by(models.ConversionResult.published_at.desc())
            if except_host is None or not machine.same(r.published_host or "", except_host)]
    entries = []
    for row in rows:
        for entry in (row.conversions or {}).get("entries") or []:
            entries.append({**entry, "machine": entry.get("machine") or row.published_host or None,
                            "published_at": row.published_at.isoformat() if row.published_at else None})
    entries.sort(key=lambda e: e["number"], reverse=True)
    latest = rows[0] if rows else None
    return {"entries": entries,
            "next": (latest.conversions or {}).get("next") if latest else {"starts_from": None, "starts_from_subject": None},
            "last_prepare": latest.last_prepare if latest else None}, rows


def publish_after_step(db: Session, repo: models.Repository) -> None:
    """At the end of a preparation or a verification: everyone else sees it without its owner opening the tab."""
    try:
        publish(db, repo)
        db.commit()
    except Exception:   # never fails the step: the tab publishes again when its owner opens it
        db.rollback()
