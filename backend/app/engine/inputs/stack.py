"""The conversion inputs of one other tech stack's projects (React / npm), in the one content model both engines render
(36-COPILOT-ENHANCED-CONVERSION Part Q; docs/REACT-SUPPORT-IMPACT.html, "Conversion").

`collect` reads the database into a model that has the same shape as the .NET one where the shared renderers read it (items
with a chosen resolution, occurrences, the engagement, files, projects, scope), plus `techStack`. A model with `techStack` set
is rendered here instead of by the .NET renderer: render.py hands `work_items`, `commands`, `without_guidance` and `render` to
this module, and claude.py skips what is .NET's own (its three helper agents, the assessment addendum).

What is stack-specific lives here and only here:

- the work items: one per change that has an instruction, chosen as the .NET model chooses (the engagement's decision, else the
  default), but from the stack's own variant of the resolution (`resolution_tech_stack_variants`): a resolution with no live
  variant for the stack is not offered for it, so it is never chosen here;
- the commands: the repository's own `npm ci`, `npm run build` and `npm test`, per project folder;
- the rules, the decision sheet and a work item's text, with no .NET term in them.

The text is written once, in GitHub Copilot's form; Claude Code's is the same text through claude.MECHANICS. A project left out of the
conversion's scope (app.scope) is not in the model, and its folder is named in the instructions as untouched. Not built yet: the
assessment addendum, the helper agents and the platform's own package step: no package is moved before the engine starts.
"""
from sqlalchemy import text
from sqlalchemy.orm import Session

from app import models
from app.engine import paths
from app.engine.inputs import collect as base
from app.engine.inputs import render as rendering

MAX_LIST = 200


def collect(db: Session, repository: models.Repository, stack_id: str = "npm") -> dict:
    """The model of the repository's projects of one tech stack. Only what the scan stored is read."""
    from app.techstacks import registry as stack_registry

    stack = stack_registry.pack(stack_id)
    if stack is None:
        raise ValueError(f"'{stack_id}' is not a tech stack that is switched on")
    engagement = db.get(models.Engagement, repository.engagement_id)
    from app.scope import service as scope_service

    r = repository.id
    scope = scope_service.for_conversion(db, repository)    # the projects left out (app.scope): not in the model at all
    excluded = set(scope["excluded"])
    projects = [dict(path=p, framework=None, format=lang, packages_config=False) for p, lang in db.execute(text(
        "SELECT relative_path, language FROM projects WHERE repository_id = :r AND tech_stack_id = :s ORDER BY relative_path"),
        {"r": r, "s": stack.id}) if p not in excluded]
    runtime_version = ((engagement.target_runtimes or {}).get(stack.runtime) if stack.runtime else None)

    occurrences: dict[str, list[dict]] = {}
    for item_id, project, file_path, value, certainty, evidence in db.execute(text("""
            SELECT o.item_id, p.relative_path, o.file_path, o.value, o.certainty, o.evidence
            FROM item_occurrences o JOIN projects p ON p.id = o.project_id
            WHERE o.repository_id = :r AND o.detection_state = 'found' AND p.tech_stack_id = :s
            ORDER BY o.item_id, p.relative_path, o.file_path NULLS FIRST, o.value NULLS FIRST"""), {"r": r, "s": stack.id}):
        if project in excluded:
            continue
        occurrences.setdefault(item_id, []).append({"project": project, "file": file_path, "value": value,
                                                    "certainty": certainty, "lines": base._lines(evidence)})

    # The decision for this stack, else the one that covers every stack the item is bound to (tech_stack_id null).
    decisions: dict[str, str] = {}
    for item_id, resolution_id, scoped in db.execute(text("""
            SELECT item_id, resolution_id, tech_stack_id FROM engagement_decisions
            WHERE engagement_id = :e AND status <> 'superseded' AND resolution_id IS NOT NULL
              AND (tech_stack_id = :s OR tech_stack_id IS NULL) ORDER BY tech_stack_id NULLS FIRST"""),
            {"e": engagement.id, "s": stack.id}):
        decisions[item_id] = resolution_id          # the stack's own comes last, so it wins
    notes = {rid: note for rid, note in db.execute(text(
        "SELECT resolution_id, note FROM engagement_resolution_notes WHERE engagement_id = :e AND note IS NOT NULL"),
        {"e": engagement.id})}

    # One query per table for every found item, not four per item.
    ids = sorted(occurrences)
    catalog = {x.id: x for x in db.query(models.CatalogItem).filter(models.CatalogItem.id.in_(ids))}
    bindings = {b.item_id: b for b in db.query(models.ItemTechStackBinding).filter(
        models.ItemTechStackBinding.item_id.in_(ids), models.ItemTechStackBinding.tech_stack_id == stack.id,
        models.ItemTechStackBinding.deleted_at.is_(None))}          # a soft-deleted binding guides nothing
    all_variants: dict[str, dict] = {}
    for v in db.query(models.ResolutionTechStackVariant).filter(
            models.ResolutionTechStackVariant.item_id.in_(ids), models.ResolutionTechStackVariant.tech_stack_id == stack.id,
            models.ResolutionTechStackVariant.status == "active", models.ResolutionTechStackVariant.deleted_at.is_(None)):
        all_variants.setdefault(v.item_id, {})[v.resolution_id] = v
    all_resolutions: dict[str, list] = {}
    for x in db.query(models.ItemResolution).filter(models.ItemResolution.item_id.in_(ids),
                                                     models.ItemResolution.deleted_at.is_(None)).order_by(models.ItemResolution.id):
        all_resolutions.setdefault(x.item_id, []).append(x)

    items = []
    for item_id in ids:
        item = catalog[item_id]
        binding = bindings.get(item_id)
        variants = all_variants.get(item_id, {})
        resolutions = {x.id: x for x in all_resolutions.get(item_id, []) if x.id in variants}
        default = next((x for x in resolutions.values() if variants[x.id].is_default), None)
        decided = decisions.get(item_id) if decisions.get(item_id) in resolutions else None
        chosen = resolutions.get(decided) if decided else default
        variant = variants.get(chosen.id) if chosen else None
        items.append({
            "id": item_id, "name": item.name, "category": item.category, "scope": item.scope,
            "guidance": (binding.engine_guidance if binding and binding.engine_guidance else item.engine_guidance),
            "ordering": [], "decided": decided is not None,
            "resolution": None if chosen is None else {
                "id": chosen.id, "name": chosen.name, "guidance": variant.engine_guidance or None,
                "consumer_impact": variant.consumer_impact or chosen.consumer_impact,
                "container_ready": variant.container_ready, "phase": chosen.phase,
                **({"engagement_note": notes[chosen.id]} if notes.get(chosen.id) else {}),
                **({"confirm_design": True} if chosen.confirm_design else {})},
            "alternatives": [{"id": x.id, "name": x.name, "default": variants[x.id].is_default}
                             for x in resolutions.values() if chosen is None or x.id != chosen.id],
            "occurrences": occurrences[item_id], "impact": [],
        })

    from app.engine.inputs import selfcontained

    return {
        "techStack": stack.id, "files": base._repository_files(repository), "vault_delivery": [], "test_mappings": [],
        "engagement": {"id": engagement.id, "target_framework": f"{stack.runtime.capitalize()} {runtime_version}"
                       if stack.runtime and runtime_version else "its target runtime",
                       "target_platform": engagement.target_platform, "posture": engagement.default_posture,
                       "conventions": engagement.conventions},
        "repository": {"slug": repository.slug, "commit": repository.ingest_commit_sha},
        "projects": projects, "current_frameworks": [], "references": {}, "items": items, "packages": [],
        "couplings": {"together": [], "depends": []}, "version_drift": [], "deltas": [], "outbound": [], "soap": [],
        "vocabulary": selfcontained.vocabulary(db), "assembly_references": [], "packages_config": [], "class_libraries": [],
        "not_applicable": [], "scope": {"excluded": scope["left"], "build": None, "notConverted": []},
    }


# ---------------------------------------------------------------- the plan

def _folder(project_path: str) -> str:
    return project_path.rsplit("/", 1)[0] if "/" in project_path else ""


def commands(model: dict) -> dict:
    """The repository's own install, build and test, per project folder. `build` and `test` are the text the instructions
    say once: for one project at the root `npm run build`, for others one command per folder."""
    folders = sorted({_folder(p["path"]) for p in model.get("projects") or []})

    def one(tail: str, folder: str) -> str:
        return f"npm {tail}" if not folder else f"npm --prefix {folder} {tail}"
    return {"solution": None, "folders": folders,
            "install": " ; ".join(one("ci", f) for f in folders) or "npm ci",
            "build": " ; ".join(one("run build", f) for f in folders) or "npm run build",
            "test": " ; ".join(one("test", f) for f in folders) or "npm test"}


def _applies(item: dict) -> bool:
    res = item["resolution"]
    return res is not None and bool((res.get("guidance") or "").strip()) and bool(item["occurrences"])


def work_items(model: dict) -> list[dict]:
    """The work items in the order to apply them: by phase, then by name. Each names the earlier ones on the same project it
    follows. [{name, item, title, phase, phase_set, together_with, follows}]"""
    items = sorted((i for i in model["items"] if _applies(i)), key=lambda i: (rendering.phase_of(i), i["id"]))
    out, seen = [], []
    for item in items:
        projects = {o["project"] for o in item["occurrences"]}
        name = rendering.skill_name(item["resolution"]["id"])
        title = f"{item['resolution']['name']} ({item['name']})"
        follows = [{"name": n, "title": t, "why": "it changes the same project first"} for n, t, p in seen if p & projects]
        out.append({"name": name, "item": item, "title": title, "phase": rendering.phase_of(item),
                    "phase_set": rendering.phase_set(item), "together_with": None, "follows": follows})
        seen.append((name, title, projects))
    return out


def without_guidance(model: dict) -> list[dict]:
    """What has no instruction yet, for the person preparing the inputs: the same entries as the .NET model's."""
    out = []
    for item in model["items"]:
        res = item["resolution"]
        named = {"change": item["name"], "approach": res["name"] if res else None, "decided": bool(item.get("decided"))}
        if res is None:
            out.append({"item": item["id"], "resolution": None, "missing": "resolution", **named})
        elif not (res.get("guidance") or "").strip():
            out.append({"item": item["id"], "resolution": res["id"], "missing": "resolution", **named})
        elif not rendering.phase_set(item):
            out.append({"item": item["id"], "resolution": res["id"], "missing": "phase", **named})
    return out


# ---------------------------------------------------------------- the text (GitHub Copilot's form)

def _md(value) -> str:
    return rendering._md(value)


def _site(occurrence: dict, line: dict | None = None) -> str:
    return rendering._site(occurrence, line)


def _place_lines(item: dict) -> list[str]:
    """The Places section's lines, one per place, every one of them (rendering._cut lists the first MAX_LIST)."""
    out: list[str] = []
    listed: set[str] = set()
    for occ in item["occurrences"]:
        for line in occ["lines"] or [None]:
            site = _site(occ, line)
            if site in listed:
                continue
            listed.add(site)
            what = (line or {}).get("value") or occ.get("value")
            ambiguous = (line or {}).get("certainty") == "ambiguous" or occ["certainty"] == "possible"
            out.append(f"- {site} ({occ['project']})" + (f": `{_md(what)}`" if what else "")
                       + (" (this place is ambiguous: confirm before changing)" if ambiguous else ""))
    return out


def _instruction(model: dict, entry: dict) -> str:
    item, res = entry["item"], entry["item"]["resolution"]
    eng = model["engagement"]
    out = ["---", f"name: {entry['name']}", "description: >",
           f"  {_md(item['name'])}: {_md(res['name'])}. Custom upgrade instruction for this repository, for the upgrade",
           f"  to {eng['target_framework']}. Activates during assessment, planning and execution of this upgrade, and for:",
           f"  {_md(item['name'])}; {_md(res['name'])}.",
           "metadata:", "  discovery: preload", "  traits: JavaScript | TypeScript | React", "---", "",
           f"# {res['name']} — {item['name']}", "", rendering.generated_note(model),
           f"> {'Chosen for this repository' if item['decided'] else 'The default approach for this change'}: apply it "
           "as written; do not stop to ask."]
    if item.get("guidance"):
        out += ["", "## The change", "", item["guidance"].strip()]
    out += ["", "## What to do", "", res["guidance"].strip()]
    if res.get("engagement_note"):
        out += ["", "**For this engagement:**", "", res["engagement_note"].strip(), "",
                "Where this note and the steps above disagree, follow this note: it is this engagement's decision."]
    if entry["follows"]:
        out += ["", "## Prerequisites", "", "Apply these work items first, in this order:", ""]
        out += [f"- `{f['name']}`: {_md(f['title'])} ({f['why']})" for f in entry["follows"]]
    else:
        out += ["", "## Prerequisites", "", "- None among this repository's other instructions."]
    out += ["", "## Places", "", "Apply what to do above at these places, and only there:", ""]
    out += rendering._cut(_place_lines(item), rendering.places_path(entry["name"]), " of the same kind")
    out += ["", "If a listed place no longer contains it (an earlier task already changed it), change nothing there and "
            "record it as not applicable. If you find the same pattern somewhere not listed, apply the same change there and "
            "record it in the task's notes."]
    folders = {_folder(o["project"]) for o in item["occurrences"]}
    out += ["", "## Done when", "",
            "- [ ] Every listed place is changed, or recorded as not applicable with a reason",
            f"- [ ] The project builds, from a build actually run: {_run(folders, 'run build')}",
            f"- [ ] Every test that passed before still passes, from a test run actually made: {_run(folders, 'test')}; "
            "no test was edited, deleted or weakened", ""]
    return "\n".join(out)


def _run(folders: set[str], tail: str) -> str:
    return " ; ".join(f"`npm {tail}`" if not f else f"`npm --prefix {f} {tail}`" for f in sorted(folders))


def build_section(model: dict) -> str:
    c = commands(model)
    return "\n".join(["", "## Build and test", "",
                      f"- Install with `{c['install']}`, build with `{c['build']}` and test with `{c['test']}`, from the "
                      "repository's root. Run the build and the tests after each change and before reporting done; these are "
                      "the build and the tests the result is judged by.",
                      "- Install only what the lock file lists: `npm ci`. Run `npm install <package>` only for a package a "
                      "work item names, and commit the lock file change with it.",
                      "- A new test for in-scope code is created beside the file it tests, in the style the repository's own "
                      "tests use, so the test command runs it."]) + "\n"


RULES = """# Instructions for every request in this repository

These rules apply to every stage of an upgrade or migration of this application: assessment, planning and
execution. They are this project's rules for the upgrade and override any general habit.

## Change as little as possible

- Make the **smallest set of edits** that builds and behaves the same on the target. Preserve structure,
  names and layout. Adopt a new idiom only where the old one was removed and there is no choice.
- "While we're here" clean-ups are a defect, not a feature: do not reformat, rename, reorder or modernize code that
  the upgrade does not require.

## Never stop for a decision

- Every required change has an instruction under `.github/upgrades/skills/` that already says what to do: apply
  it. Do not stop to ask which option to take; where an instruction is marked as the default approach, it is still
  the one to apply.
- Where an instruction says **leave unchanged**, leave those places exactly as they are and record them as left
  unchanged. Do not choose another approach yourself.

## Files the instructions name

- Every instruction under `.github/upgrades/skills/` names, by path, the existing files it concerns. **Open them by
  those paths; do not search for them.** Never create a file an instruction says already exists.

## Keep what works

- Keep every test and the code it uses. Never delete, skip or weaken a test unless the instruction says a decision chose
  that. A snapshot is updated only where the change makes it differ, and the difference is reviewed.

## Never hide a warning or an error

- Never suppress a warning or an error to make a check pass: no `// @ts-ignore`, `// @ts-expect-error`,
  `eslint-disable` comment, lowered TypeScript strictness, rule turned off, test skipped (`.skip`, `xit`) or
  `--legacy-peer-deps` added. A vulnerability reported by `npm audit` is fixed by the package version its instruction
  names, or reported; never hidden.

## Use only the tools this repository already has

- Never download, install or run a tool the repository does not already use: no global package, no new package
  manager, no script fetched from the network. Build and test with the commands under "Build and test".
  If a change seems to need a new tool, stop and say so.

## One commit per work item

- Commit each instruction under `.github/upgrades/skills/` on its own once it is applied, builds and its tests pass,
  on the current branch, with a commit message that names it (`applying-...`). Never create another branch, push,
  rebase, amend a commit or otherwise rewrite the branch's history.

## Report only what you ran

- Report a project as **built only from a build you actually ran in this session**, and as **tested only from a test
  run you made**. Do not report a result you inferred.
"""


def instructions(model: dict) -> str:
    head, mark, tail = RULES.partition("\n## Change as little as possible")
    left = (model.get("scope") or {}).get("excluded") or []
    scope = ""
    if left:
        scope = ("\n## Conversion scope\n\n"
                 f"{len(left)} project(s) are outside this conversion's scope and left untouched: never change, build or test them. "
                 "Their findings are not listed.\n\n" + "\n".join(f"- `{p['path']}`" for p in left[:MAX_LIST]) + "\n")
    return (head.rstrip("\n") + "\n" + build_section(model) + scope + rendering.conventions_section(model)
            + rendering.design_section(model) + mark + tail)


def decision_sheet(model: dict) -> str:
    eng = model["engagement"]
    out = ["# Decision sheet", "", rendering.generated_note(model), "",
           "The approach for each change. **Default** means nobody has chosen: the default approach is used and marked as such.",
           "", f"Target: {eng['target_framework']} on {eng['target_platform'] or 'an unrecorded platform'}; approach: "
           f"{eng['posture']}.", "", "## Changes", "", "| Change | Approach | Status | Other approaches |", "|---|---|---|---|"]
    for item in model["items"]:
        res = item["resolution"]
        out.append(f"| {_md(item['name'])} | {_md(res['name'] if res else 'none defined')} | "
                   f"{rendering._status(item['decided'])} | {_md(', '.join(a['name'] for a in item['alternatives']))} |")
    if not model["items"]:
        out.append("| None | | | |")
    out += ["", "## Ordering", "", "The work items in the order to apply them: by phase, then by name.", ""]
    plan = work_items(model)
    for number, w in enumerate(plan, 1):
        said = (f"phase {w['phase']}, {rendering.PHASES[w['phase']].lower()}" if w["phase_set"]
                else f"phase not set: placed with phase {w['phase']}")
        out.append(f"{number}. `{w['name']}`: {_md(w['title'])} ({said})")
    if not plan:
        out.append("- No work item.")
    out += ["", "## Unresolved", "",
            "Changes with no instruction yet. They are left unchanged by the conversion and need a person.", ""]
    left = [i for i in model["items"] if not _applies(i)]
    if left:
        out += ["| Change | Places | Why |", "|---|---|---|"]
        for i in left:
            why = "no approach is available for this tech stack" if i["resolution"] is None else "no instruction is written for it yet"
            out.append(f"| {_md(i['name'])} | {len(i['occurrences'])} | {why} |")
    else:
        out.append("None.")
    out.append("")
    return "\n".join(out)


def render(model: dict) -> dict[str, str]:
    """{path: text} in GitHub Copilot's form; render.render hands Claude Code's to claude.render with these."""
    files: dict[str, str] = {}
    for entry in work_items(model):
        files[f"{paths.UPGRADE_SKILLS_DIR}/{entry['name']}.md"] = _instruction(model, entry)
        item = entry["item"]
        every = rendering.places_file(model, f"{item['resolution']['name']} — {item['name']}", entry["name"],
                                      [("## Places", _place_lines(item))])
        if every:
            files[rendering.places_path(entry["name"])] = every
    files[paths.COPILOT_INSTRUCTIONS] = instructions(model)
    files[f"{paths.PLATFORM_INPUTS_DIR}/decision-sheet.md"] = decision_sheet(model)
    return {k: v.replace("\r\n", "\n") for k, v in sorted(files.items())}

