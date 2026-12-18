"""What each owner of a repository has picked (the Scope tab's "Picked by owners"): one row per conversion, grouped by
owner and machine, from the database alone, so everyone sees it without the owner's machine.

Read from:
- repository_conversions: each conversion's number, owner, machine and when it was created (app.engine.numbers);
- conversion_results: each machine's conversions as that machine last published them (app.results.conversions), and
  when ("as of": when the platform last learned the status from the owner's machine);
- conversion_stages: each conversion's stage statuses (app.engine.stages), the same on every machine.

A conversion's status, in plain words, from what is recorded, the first that applies:
removed (a superseded conversion nobody ran, its worktree and branch deleted); superseded (by which conversion, and
why); verified (with its verdict); converted (commits beyond its inputs); in progress (a stage started, or an
extension's path started); prepared (not run). A number with nothing published yet reads "not published yet".

An owner's current conversion is their newest one that is neither superseded nor removed: the projects it includes are
what the scope tree marks "picked by <owner> in conversion N" for everyone else. Information only: it never stops
anyone selecting a project.
"""
from sqlalchemy.orm import Session

from app import models
from app.engine import modes, stages
from app.repositories import owners
from app.results import conversions as shared

PREPARED, IN_PROGRESS, CONVERTED, VERIFIED, SUPERSEDED, REMOVED, UNPUBLISHED = (
    "prepared", "in_progress", "converted", "verified", "superseded", "removed", "unpublished")
HIDDEN = (SUPERSEDED, REMOVED)       # hidden by default on the tab, with a toggle to show them


def included(entry: dict) -> list[str]:
    """The projects in the conversion's scope, by path, as its machine published them (its excluded projects are not
    listed); [] from a machine that has not published them since this was added."""
    return list((entry.get("scope") or {}).get("included") or [])


def extension_status(entry: dict, listed: list[dict]) -> str:
    """An extension's mode's one card, as the Conversion tab reads it: skipped, checked (passed or with problems), in
    progress or waiting."""
    conversion = next((s for s in listed if s["stage"] == stages.CONVERSION), None)
    if conversion is not None and conversion["status"] == stages.SKIPPED:
        return "skipped"
    extension = next((x for x in entry.get("extensions") or [] if x.get("id") == entry.get("mode")), None)
    if extension is not None and extension.get("check"):
        return "checked, passed" if extension["check"].get("passed") else "checked, with problems"
    if ((extension or {}).get("started") or (conversion or {}).get("status") == stages.IN_PROGRESS
            or entry.get("state") in ("run", "verified")):
        return "in progress"
    return "waiting"


def status(entry: dict | None, listed: list[dict]) -> dict:
    """{key, label, detail?}: the conversion's status in plain words."""
    if entry is None:
        return {"key": UNPUBLISHED, "label": "not published yet",
                "detail": "its machine has not published it to the database yet"}
    if entry.get("removed") or entry.get("state") == "removed":
        return {"key": REMOVED, "label": "removed",
                "detail": "superseded and never run; its worktree and branch were deleted, its record kept"}
    by = entry.get("superseded_by")
    if by:
        from app.engine import convert

        return {"key": SUPERSEDED, "label": f"superseded by conversion {by.get('number')}",
                "detail": convert.superseded_why(by), "by": by.get("number")}
    if entry.get("state") == "verified":
        verdict = (entry.get("verification") or {}).get("verdict")
        return {"key": VERIFIED, "label": f"verified: {verdict}" if verdict else "verified"}
    if entry.get("state") == "run" or (entry.get("commits_beyond_inputs") or 0) > 0:
        n = entry.get("commits_beyond_inputs") or 0
        return {"key": CONVERTED, "label": "converted",
                "detail": f"{n} commit{'' if n == 1 else 's'} beyond its inputs" if n else entry.get("run_because")}
    # A stage started: its start marker was seen (in progress), its output kept (completed) or refused. A skip alone
    # starts nothing. An extension's mode: its card in progress or further.
    if modes.is_extension(entry.get("mode")):
        started = extension_status(entry, listed) != "waiting"
    else:
        started = any(s["status"] in (stages.IN_PROGRESS, stages.COMPLETED, stages.REFUSED) for s in listed)
    if started:
        return {"key": IN_PROGRESS, "label": "in progress", "detail": "a stage started"}
    return {"key": PREPARED, "label": "prepared (not run)"}


def created(allocated: models.RepositoryConversion | None, entry: dict | None) -> str | None:
    """When the conversion was created: the earlier of its number's allocation and its preparation. A conversion from
    before numbers were allocated in the database got its number's row when its machine next published it, long after
    it was prepared; a refreshed one was prepared again after its number was allocated."""
    import datetime

    times = []
    if allocated is not None and allocated.created_at:
        times.append(allocated.created_at)
    prepared = (entry or {}).get("prepared_at")
    if prepared:
        try:
            times.append(datetime.datetime.fromisoformat(prepared))
        except ValueError:
            pass
    return min(times).isoformat() if times else None


def picked(db: Session, repository: models.Repository) -> dict:
    """{owners: [{owner_user_id, owner_name, machine, conversions: [row]}], current: [{owner_user_id, owner_name,
    number, projects}]}: every conversion of the repository, newest first within each owner and machine, and each
    owner's current conversion's projects."""
    snapshot, _ = shared.stored_snapshot(db, repository)
    published = {e["number"]: e for e in snapshot["entries"]}
    numbered = {r.number: r for r in db.query(models.RepositoryConversion).filter_by(repository_id=repository.id)}
    names: dict[str, str | None] = {}

    def name(user_id):
        if user_id and user_id not in names:
            names[user_id] = owners.name_of(db, user_id)
        return names.get(user_id) if user_id else None

    rows = []
    for number in sorted(set(published) | set(numbered), reverse=True):
        entry, allocated = published.get(number), numbered.get(number)
        owner_id = ((entry or {}).get("owner_user_id")
                    or (str(allocated.owner_user_id) if allocated is not None and allocated.owner_user_id else None)
                    or owners.owner_of(repository, None))
        where = (entry or {}).get("machine") or (allocated.hostname if allocated is not None else None)
        mode = (entry or {}).get("mode")
        present = (entry or {}).get("stages_present") or [stages.REVIEW, stages.CONVERSION]
        listed = stages.listing(db, repository, number, present)
        extension = modes.is_extension(mode)
        verification = (entry or {}).get("verification") or {}
        projects = included(entry) if entry else []
        rows.append({
            "number": number,
            "owner_user_id": owner_id,
            "owner_name": (entry or {}).get("owner_name") or name(owner_id),
            "machine": where,
            "mode": mode,
            "mode_name": (entry or {}).get("mode_name") or (modes.name(mode) if mode else None),
            "status": status(entry, listed),
            # ai-assistant (and mixed): each stage's status; an extension's mode: its one card's.
            "stages": [] if extension else [{"stage": s["stage"], "name": s["name"], "status": s["status"]} for s in listed],
            "card_status": extension_status(entry, listed) if extension and entry else None,
            "verdict": verification.get("verdict"),
            "projects": projects,
            "created_at": created(allocated, entry),
            "as_of": (entry or {}).get("published_at"),
        })

    groups: dict[tuple, dict] = {}
    for row in rows:
        key = (row["owner_user_id"], (row["machine"] or "").lower())
        group = groups.setdefault(key, {"owner_user_id": row["owner_user_id"], "owner_name": row["owner_name"],
                                        "machine": row["machine"], "conversions": []})
        group["conversions"].append(row)
    ordered = sorted(groups.values(), key=lambda g: ((g["owner_name"] or "").lower(), (g["machine"] or "").lower()))

    current: dict[str, dict] = {}
    for row in rows:                                  # newest first: the first one of each owner that still counts
        if row["status"]["key"] in (*HIDDEN, UNPUBLISHED) or not row["owner_user_id"]:
            continue
        current.setdefault(row["owner_user_id"], {"owner_user_id": row["owner_user_id"], "owner_name": row["owner_name"],
                                                  "number": row["number"], "projects": row["projects"]})
    return {"owners": ordered, "current": sorted(current.values(), key=lambda c: c["number"], reverse=True)}
