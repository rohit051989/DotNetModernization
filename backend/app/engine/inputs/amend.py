"""The review's amendments to this conversion's instructions (36-COPILOT-ENHANCED-CONVERSION "Review amendments",
2026-12-03).

Beside its reorders, the review may correct what this conversion is told, each correction agreed with the person in the
session first (`agreedBy`, with a `reason`). Four kinds, in `.conversion-stages/review/review.json` under `amendments`:

- `instruction`: text added to one work item's instruction (`workItem`, `text`). It is shown after the work item's own
  steps as this conversion's correction, and where the two disagree the correction wins.
- `remove-file`: one file taken out of a work item's files (`workItem`, `file`): out of its Files and Files this changes,
  and any of its places in that file is left unchanged.
- `add-work-item`: places a change's approach applies to that the preparation did not cover (`resolution`, its work
  item's name or the catalog resolution, optionally `item`; `places`: [{file, line}]). The approach must be the one the
  engagement has for that change (decided, or the default): choosing another approach is a decision, never an amendment.
- `reorder`: a move, as the review's reorders (`move`, `before` or `after`), checked against the same hard rules.

Each amendment is checked on its own, and a refused one is recorded with its reason while the rest still apply: never
against the conversion's scope (no file of a project left out, or not converted by this track), never against the hard
ordering rules, and its text passes the secret and self-containedness checks. The accepted ones are applied to this
conversion only, by rendering both engines again from the one content model with the amendments recorded in it
(`apply`): never to the catalog. Each is recorded in the decision sheet with the person who agreed and the reason, and
each accepted one names the platform fix it suggests (the catalog, its engine guidance or the generator), shown on the
Conversion tab and in the export an admin reads (`export_rows`, GET /api/review-amendments), so a correction that
recurs is fixed once for every repository.
"""
import copy
import csv
import io

from app.engine.inputs import reorder

INSTRUCTION, REMOVE_FILE, ADD_WORK_ITEM, REORDER = "instruction", "remove-file", "add-work-item", "reorder"
KINDS = (INSTRUCTION, REMOVE_FILE, ADD_WORK_ITEM, REORDER)
ACCEPTED, REFUSED = "accepted", "refused"
MAX_TEXT = 4000                     # one correction, not a rewritten instruction
MAX_PLACES = 200

# The platform fix each accepted amendment suggests.
FIX_GUIDANCE, FIX_GENERATOR, FIX_CATALOG = "guidance", "generator", "catalog"
REMOVED_BY_REVIEW = "this conversion's review took this file out of the work item: leave it as it is"


def _text(value) -> str:
    return str(value or "").strip()


def _resolution_ref(value) -> str:
    """A resolution however the review named it: its work item (`applying-x`, a path to its file) or its id."""
    name = reorder.normalise(value)
    return name[len("applying-"):] if name.startswith("applying-") else name


# ---------------------------------------------------------------- form

def parse(raw) -> tuple[list[dict], list[str]]:
    """(each amendment in a normal form, with `problems` of its own form; problems refusing the whole output). Only an
    `amendments` that is not a list refuses the output: a single malformed amendment is refused on its own."""
    if raw is None:
        return [], []
    if not isinstance(raw, list):
        return [], ["`amendments` must be a list"]
    out = []
    for n, a in enumerate(raw, 1):
        if not isinstance(a, dict):
            out.append({"n": n, "kind": None, "problems": [f"amendment {n} is not an object"]})
            continue
        kind = _text(a.get("kind")).lower()
        entry = {"n": n, "kind": kind, "agreedBy": _text(a.get("agreedBy")), "reason": _text(a.get("reason"))}
        problems = []
        if kind not in KINDS:
            problems.append(f"`kind` must be one of {', '.join(KINDS)}")
        if not entry["agreedBy"]:
            problems.append("`agreedBy` names nobody: every amendment is agreed with the person first")
        if not entry["reason"]:
            problems.append("it gives no `reason`")
        if kind in (INSTRUCTION, REMOVE_FILE):
            entry["workItem"] = reorder.normalise(a.get("workItem"))
            if not entry["workItem"]:
                problems.append("it names no work item (`workItem`)")
        if kind == INSTRUCTION:
            entry["text"] = str(a.get("text") or "").replace("\r\n", "\n").strip()
            if not entry["text"]:
                problems.append("it has no `text`")
            elif len(entry["text"]) > MAX_TEXT:
                problems.append(f"its `text` is longer than {MAX_TEXT} characters: correct the instruction, do not rewrite it")
        elif kind == REMOVE_FILE:
            entry["file"] = _text(a.get("file")).replace("\\", "/").lstrip("/")
            if not entry["file"]:
                problems.append("it names no `file`")
        elif kind == ADD_WORK_ITEM:
            entry["resolution"] = _resolution_ref(a.get("resolution"))
            entry["item"] = _text(a.get("item")) or None
            places = a.get("places") if isinstance(a.get("places"), list) else []
            entry["places"] = []
            for p in places[:MAX_PLACES]:
                if isinstance(p, str):
                    p = {"file": p}
                if not isinstance(p, dict):
                    continue
                line = p.get("line")
                entry["places"].append({"file": _text(p.get("file")).replace("\\", "/").lstrip("/"),
                                        "line": line if isinstance(line, int) and line > 0 else None})
            if not entry["resolution"]:
                problems.append("it names no `resolution`")
            if not entry["places"] or any(not p["file"] for p in entry["places"]):
                problems.append("it names no `places` (each a `file`, with its `line`)")
        elif kind == REORDER:
            entry.update(move=reorder.normalise(a.get("move")), before=reorder.normalise(a.get("before")),
                         after=reorder.normalise(a.get("after")))
            if not entry["move"]:
                problems.append("it names no work item to move (`move`)")
            if bool(entry["before"]) == bool(entry["after"]):
                problems.append("it must name exactly one of `before` or `after`")
        entry["problems"] = problems
        out.append(entry)
    return out, []


# ---------------------------------------------------------------- the catalog, for a work item the review adds

def catalog_lookup(db, engagement_id: str):
    """lookup(resolution id, item id or None) -> (the change as the content model holds it, without places; or None
    and why): the approach must be the engagement's own for that change (its decision, else the default), have an
    instruction, and the change must not be decided not applicable."""
    from sqlalchemy import text

    from app import models
    from app.engine.inputs.collect import _ordering
    from app.items import applicability

    def lookup(resolution_id: str, item_id: str | None = None) -> tuple[dict | None, str | None]:
        res = db.get(models.ItemResolution, resolution_id)
        if res is None or res.deleted_at is not None:
            return None, "the catalog has no such approach"
        if item_id and res.item_id != item_id:
            return None, "that approach belongs to another change"
        item = db.get(models.CatalogItem, res.item_id)
        if item is None or item.deleted_at is not None:
            return None, "the catalog has no such change"
        if res.item_id in applicability.not_applicable(db, engagement_id):
            return None, f"this engagement decided that {item.name} is not applicable"
        resolutions = (db.query(models.ItemResolution).filter_by(item_id=item.id)
                       .filter(models.ItemResolution.deleted_at.is_(None)).order_by(models.ItemResolution.id).all())
        decided = db.execute(text("""
            SELECT resolution_id FROM engagement_decisions WHERE engagement_id = :e AND item_id = :i
               AND status <> 'superseded' AND resolution_id IS NOT NULL"""), {"e": engagement_id, "i": item.id}).scalar()
        chosen = next((x for x in resolutions if x.id == decided), None) if decided else \
            next((x for x in resolutions if x.is_default), None)
        if chosen is None or chosen.id != res.id:
            said = f"{chosen.name} ({'chosen' if decided else 'default'})" if chosen else "none"
            return None, (f"this engagement's approach for {item.name} is {said}: another approach is a decision, "
                          "recorded on the Decisions page, never an amendment")
        if not res.engine_guidance:
            return None, f"{res.name} has no instruction in the catalog yet"
        note = db.execute(text("""SELECT note FROM engagement_resolution_notes
                                  WHERE engagement_id = :e AND resolution_id = :r AND note IS NOT NULL"""),
                          {"e": engagement_id, "r": res.id}).scalar()
        return {
            "id": item.id, "name": item.name, "category": item.category, "scope": item.scope,
            "guidance": item.engine_guidance, "ordering": _ordering(item.description), "decided": decided is not None,
            "resolution": {"id": res.id, "name": res.name, "guidance": res.engine_guidance,
                           "consumer_impact": res.consumer_impact, "container_ready": res.container_ready,
                           "phase": res.phase, **({"engagement_note": note} if note else {}),
                           **({"confirm_design": True} if res.confirm_design else {}),
                           **({"report_only": True} if res.report_only else {})},
            "alternatives": [{"id": x.id, "name": x.name, "default": x.is_default} for x in resolutions if x.id != res.id],
            "occurrences": [], "impact": [],
        }, None

    return lookup


# ---------------------------------------------------------------- applying them to the content model

def _work_item(model: dict, name: str) -> dict | None:
    from app.engine.inputs import render

    return next((i for i in model["items"] if i.get("resolution") and render.skill_name(i["resolution"]["id"]) == name),
                None)


def _occurrences(places: list[dict], owner) -> list[dict]:
    """One occurrence per file, its lines the places' lines: marked as the review's (`amended`)."""
    by_file: dict[str, dict] = {}
    for p in places:
        occ = by_file.setdefault(p["file"], {"project": owner(p["file"]), "file": p["file"], "value": None,
                                             "certainty": "confirmed", "lines": [], "amended": True})
        if p["line"] and all(ln["line"] != p["line"] for ln in occ["lines"]):
            occ["lines"].append({"line": p["line"], "value": None, "member": None, "type": None, "certainty": None,
                                 "signal": None})
    for occ in by_file.values():
        occ["lines"].sort(key=lambda ln: ln["line"])
    return list(by_file.values())


def owner_of(model: dict):
    """owner(path) -> the in-scope project a repository file belongs to, or None."""
    from app.engine.inputs import render

    kept = [p["path"] for p in model.get("projects") or []]
    scope = model.get("scope") or {}
    left = [p["path"] for p in scope.get("excluded") or []] + [p["path"] for p in scope.get("notConverted") or []]
    every = kept + left

    def owner(path: str) -> str | None:
        found = render._owner(path, every)
        return found if found in kept else None
    return owner


def left_out(model: dict) -> list[str]:
    """The projects outside the conversion: left out of its scope, and not converted by this track."""
    scope = model.get("scope") or {}
    return [p["path"] for p in scope.get("excluded") or []] + [p["path"] for p in scope.get("notConverted") or []]


def apply(model: dict, amendments: list[dict], lookup=None) -> dict:
    """The model with the accepted amendments applied, and every amendment recorded in it (`model["amendments"]`, for
    the decision sheet). A reorder amendment joins the review's reorders, so the plan applies it under the same rules;
    a refused one is passed too, so the decision sheet records it with the rule. Never touches the catalog."""
    m = copy.deepcopy(model)
    m["amendments"] = [a for a in amendments if a.get("kind") != REORDER]
    owner = owner_of(m)
    for a in amendments:
        if a.get("kind") == REORDER and (a.get("outcome") == ACCEPTED or a.get("rule")):
            side = "before" if a.get("before") else "after"
            m["reorders"] = [*(m.get("reorders") or []),
                             {"move": a["move"], side: a[side], "reason": a.get("reason") or ""}]
        if a.get("outcome") != ACCEPTED:
            continue
        if a["kind"] == INSTRUCTION:
            item = _work_item(m, a["workItem"])
            if item is not None:
                notes = [*(item["resolution"].get("review_notes") or []), {"text": a["text"], "agreedBy": a["agreedBy"],
                                                                         "reason": a["reason"]}]
                item["resolution"] = {**item["resolution"], "review_notes": notes}
        elif a["kind"] == REMOVE_FILE:
            item = _work_item(m, a["workItem"])
            if item is not None:
                item["removed_files"] = sorted({*(item.get("removed_files") or []), a["file"]})
        elif a["kind"] == ADD_WORK_ITEM:
            existing = next((i for i in m["items"] if i.get("resolution") and i["resolution"]["id"] == a["resolution"]),
                            None)
            if existing is None and lookup is not None:
                found, _ = lookup(a["resolution"], a.get("item"))
                if found is not None:
                    existing = found
                    m["items"].append(existing)
                    m["items"].sort(key=lambda i: i["id"])
            if existing is not None:
                existing["occurrences"] = [*existing["occurrences"], *_occurrences(a["places"], owner)]
    return m


# ---------------------------------------------------------------- checking them

def _named_left_out(text: str, model: dict) -> list[str]:
    """The files and projects outside the conversion that `text` names by path."""
    left = left_out(model)
    if not left:
        return []
    folders = [p.rsplit("/", 1)[0] + "/" for p in left if "/" in p]
    named = [p for p in left if p in text]
    named += [f for f in model.get("files") or [] if f in text and any(f.startswith(d) for d in folders)]
    return sorted(set(named))[:5]


def _text_problems(text: str, model: dict, root, vocabulary) -> list[str]:
    from app.engine.inputs import secrets, selfcontained

    out = []
    outside = _named_left_out(text, model)
    if outside:
        out.append("it names what is outside the conversion's scope: " + ", ".join(outside))
    found = secrets.check({"amendment": text}, root, secrets.paths_of(model))
    if found:
        out.append("secret check: " + "; ".join(f"{f['check']} ({f['detail']})" for f in found[:5])
                   + ": name a secret by its file, key and line instead of quoting it")
    loose = selfcontained.check({"amendment": text}, vocabulary, root)
    if loose:
        out.append("self-containedness check: " + "; ".join(f"{f['check']} ({f['match']})" for f in loose[:5]))
    return out


def files_of(model: dict, item: dict) -> set[str]:
    """Every file a work item names: its Files, the files of its places, and its Files this changes."""
    from app.engine.inputs import render

    out = set(render.concerned_files(model, item))
    out |= {o["file"] for o in item["occurrences"] if o.get("file")}
    out |= {e["file"] for e in item.get("impact") or [] if e.get("file")}
    return out


def validate(model: dict, amendments: list[dict], *, moves: list[dict] | None = None, lookup=None, root=None,
             vocabulary=None) -> list[dict]:
    """Each amendment with `outcome` (accepted or refused), `why` when refused, and the platform fix it suggests when
    accepted (`fix`). Checked in order, each against the model the accepted ones before it left; the reorder ones
    last, after the review's own `moves`, under the hard ordering rules (app.engine.inputs.reorder)."""
    from app.engine.inputs import render

    vocabulary = vocabulary if vocabulary is not None else model.get("vocabulary")
    working = copy.deepcopy(model)
    owner = owner_of(working)
    left = set(left_out(working))
    every = [p["path"] for p in working.get("projects") or []] + sorted(left)
    out: list[dict] = []
    reorders: list[dict] = []
    for a in amendments:
        a = dict(a)
        why = list(a.pop("problems", None) or [])
        if not why and a["kind"] != REORDER:
            why += _text_problems(a["reason"], working, root, vocabulary)
        if not why and a["kind"] in (INSTRUCTION, REMOVE_FILE):
            item = _work_item(working, a["workItem"])
            if item is None or not render._applies(item):
                why.append(f"{reorder.UNKNOWN}: `{a['workItem']}`")
            elif a["kind"] == INSTRUCTION:
                why += _text_problems(a["text"], working, root, vocabulary)
                if not why:
                    a["fix"] = {"kind": FIX_GUIDANCE, "item": item["id"], "resolution": item["resolution"]["id"],
                                "subject": f"{item['resolution']['name']} ({item['name']})",
                                "detail": "add this correction to the resolution's engine guidance, so every repository "
                                          "gets it"}
            elif a["file"] not in files_of(working, item):
                why.append(f"`{a['file']}` is not one of `{a['workItem']}`'s files")
            else:
                a["fix"] = {"kind": FIX_GENERATOR, "item": item["id"], "resolution": item["resolution"]["id"],
                            "subject": f"{item['resolution']['name']} ({item['name']})",
                            "detail": f"the generator listed `{a['file']}` among this work item's files"}
        elif not why and a["kind"] == ADD_WORK_ITEM:
            existing = next((i for i in working["items"] if i.get("resolution")
                             and i["resolution"]["id"] == a["resolution"]), None)
            found = None
            if existing is not None and a.get("item") and existing["id"] != a["item"]:
                why.append("that approach belongs to another change")
            elif existing is not None and not existing["resolution"].get("guidance"):
                why.append(f"{existing['resolution']['name']} has no instruction in the catalog yet")
            elif existing is None:
                other = next((i for i in working["items"] if a.get("item") == i["id"]), None)
                if other is None and lookup is not None:
                    found, problem = lookup(a["resolution"], a.get("item"))
                    if found is None:
                        why.append(problem)
                    else:
                        other = next((i for i in working["items"] if i["id"] == found["id"]), None)
                elif other is None:
                    why.append("the catalog has no such approach")
                if other is not None:
                    why.append(f"this conversion's approach for {other['name']} is "
                               f"{(other['resolution'] or {}).get('name') or 'none'}: another approach is a decision, "
                               "recorded on the Decisions page, never an amendment")
            for p in a["places"]:
                if why:
                    break
                if p["file"] not in set(working.get("files") or []):
                    why.append(f"`{p['file']}` is not a file of this repository")
                elif render._owner(p["file"], every) in left:
                    why.append(f"`{p['file']}` is outside the conversion's scope")
                elif owner(p["file"]) is None:
                    why.append(f"`{p['file']}` is not in a project this conversion converts")
            if not why:
                change = existing or found
                known = {(o["file"], ln["line"]) for o in change["occurrences"] for ln in o["lines"] or []}
                a["fix"] = {"kind": FIX_GENERATOR if existing is not None and any(
                                (p["file"], p["line"]) in known for p in a["places"]) else FIX_CATALOG,
                            "item": change["id"], "resolution": a["resolution"],
                            "subject": f"{change['resolution']['name']} ({change['name']})",
                            "detail": (f"{len(a['places'])} place(s) the preparation did not give this approach: "
                                       + ", ".join(f"{p['file']}" + (f":{p['line']}" if p["line"] else "")
                                                   for p in a["places"][:5]))}
                a["item"] = change["id"]
        elif not why and a["kind"] == REORDER:
            reorders.append(a)
            out.append(a)
            continue
        a["outcome"] = REFUSED if why else ACCEPTED
        if why:
            a["why"] = "; ".join(why)
            a.pop("fix", None)
        else:
            working = apply(working, [a], lookup)
        out.append(a)
    if reorders:
        working["reorders"] = [*(moves or []), *[{"move": r["move"], ("before" if r["before"] else "after"):
                                                  r["before"] or r["after"], "reason": r["reason"]} for r in reorders]]
        outcomes = render.reorder_outcomes(working)[len(moves or []):]
        for r, o in zip(reorders, outcomes):
            r["outcome"] = ACCEPTED if o["outcome"] == "accepted" else REFUSED
            if o["rule"]:
                r["rule"] = r["why"] = o["rule"]
            else:
                side = "before" if r["before"] else "after"
                r["fix"] = {"kind": FIX_CATALOG, "item": None, "resolution": None,
                            "subject": f"`{r['move']}` {side} `{r[side]}`",
                            "detail": "the catalog's ordering rules or phases put these the other way round"}
    return out


# ---------------------------------------------------------------- the record

def describe(a: dict, model: dict | None = None) -> str:
    """One line for the decision sheet: what the amendment does, its outcome, who agreed and why. Names only, never a
    catalog id."""
    from app.engine.inputs import render

    kind = a.get("kind")
    if kind == INSTRUCTION:
        what = f"Correct the instruction of `{a['workItem']}`"
    elif kind == REMOVE_FILE:
        what = f"Take `{a['file']}` out of `{a['workItem']}`'s files"
    elif kind == ADD_WORK_ITEM:
        places = ", ".join(f"`{p['file']}" + (f":{p['line']}`" if p["line"] else "`") for p in a["places"][:10])
        more = f" and {len(a['places']) - 10} more" if len(a["places"]) > 10 else ""
        what = f"Add `{render.skill_name(a['resolution'])}` at {places}{more}"
    else:
        what = f"Amendment {a.get('n')}"
    said = what + (": accepted" if a.get("outcome") == ACCEPTED else f": refused, {a.get('why') or 'not valid'}")
    who = f" Agreed with {a['agreedBy']}." if a.get("agreedBy") else ""
    reason = (a.get("reason") or "").strip().rstrip(".")
    return said + "." + who + (f" The review's reason: {reason}." if reason else "")


def sheet_lines(model: dict) -> list[str]:
    """The decision sheet's section on the review's amendments ([] when it made none). A line that would not pass the
    secret or self-containedness check (a refused amendment quoting what it should not) is recorded without its text."""
    from app.engine.inputs import render, secrets, selfcontained

    recorded = model.get("amendments") or []
    if not recorded:
        return []
    out = ["", "## Amendments from the review", "",
           "This conversion's review corrected its instructions, each correction agreed with the person named. The "
           "accepted ones are in the work items above, for this conversion only; a refused one names why. Moves in the "
           "order are under Ordering.", ""]
    for a in recorded:
        line = f"- {render._md(describe(a, model))}"
        if secrets.check({"x": line}, None, secrets.paths_of(model)) or selfcontained.check({"x": line},
                                                                                            model.get("vocabulary")):
            line = (f"- Amendment {a.get('n')} ({a.get('kind') or 'unknown kind'}): "
                    + ("accepted." if a.get("outcome") == ACCEPTED else "refused; the Conversion tab says why."))
        out.append(line)
    return out


# ---------------------------------------------------------------- the export an admin reads

EXPORT_COLUMNS = ("engagement", "repository", "conversion", "checkedAt", "checkedBy", "n", "kind", "outcome", "why",
                  "agreedBy", "reason", "workItem", "file", "item", "resolution", "places", "fixKind", "fixSubject",
                  "fixDetail")


def export_rows(db) -> list[dict]:
    """Every amendment of every completed review, newest first, from the database (every machine sees the same): with
    its suggested platform fix, so a correction that recurs across repositories is fixed once in the catalog, its engine
    guidance or the generator."""
    from app import models

    rows = (db.query(models.ConversionStage, models.Repository)
            .join(models.Repository, models.Repository.id == models.ConversionStage.repository_id)
            .filter(models.ConversionStage.stage == "review", models.ConversionStage.status == "completed")
            .order_by(models.ConversionStage.updated_at.desc()).all())
    out = []
    for stage, repo in rows:
        for a in (stage.result or {}).get("amendments") or []:
            fix = a.get("fix") or {}
            out.append({
                "engagement": repo.engagement_id, "repository": repo.name, "conversion": stage.conversion_number,
                "checkedAt": stage.updated_at.isoformat(timespec="seconds") if stage.updated_at else None,
                "checkedBy": stage.updated_by, "n": a.get("n"), "kind": a.get("kind"), "outcome": a.get("outcome"),
                "why": a.get("why"), "agreedBy": a.get("agreedBy"), "reason": a.get("reason"),
                "workItem": a.get("workItem") or a.get("move"), "file": a.get("file"), "item": a.get("item"),
                "resolution": a.get("resolution"),
                "places": "; ".join(p["file"] + (f":{p['line']}" if p.get("line") else "") for p in a.get("places") or []),
                "fixKind": fix.get("kind"), "fixSubject": fix.get("subject"), "fixDetail": fix.get("detail")})
    return out


def to_csv(rows: list[dict]) -> str:
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=EXPORT_COLUMNS, lineterminator="\n")
    writer.writeheader()
    for row in rows:
        writer.writerow({k: "" if row.get(k) is None else row[k] for k in EXPORT_COLUMNS})
    return buffer.getvalue()


def main(argv: list[str] | None = None) -> int:
    """python -m app.engine.inputs.amend export [--format csv|json] [--out FILE]: every review amendment with the platform
    fix it suggests."""
    import argparse
    import json
    from pathlib import Path

    parser = argparse.ArgumentParser(prog="python -m app.engine.inputs.amend")
    parser.add_argument("command", choices=["export"])
    parser.add_argument("--format", choices=["csv", "json"], default="csv")
    parser.add_argument("--out", type=Path)
    args = parser.parse_args(argv)
    from app.db import SessionLocal

    db = SessionLocal()
    try:
        rows = export_rows(db)
    finally:
        db.close()
    text = to_csv(rows) if args.format == "csv" else json.dumps(rows, indent=2, sort_keys=True) + "\n"
    if args.out:
        args.out.write_text(text, encoding="utf-8", newline="\n")
        print(f"{len(rows)} amendment(s) written to {args.out}")
    else:
        print(text, end="")
    return 0


if __name__ == "__main__":
    import sys

    sys.exit(main())

