"""Render the engine inputs from the collected model (36-COPILOT-ENHANCED-CONVERSION Parts D, K and Q).

A pure function of `collect()`'s model: no clock, no database, no file reads beyond the static
templates, so the same discovery produces byte-identical files.

One content model, two renderers (Part Q): the work items, decisions, addendum, scope, build and test commands and
rules are produced here once. `render(model, engine)` gives GitHub Copilot's files below, or Claude Code's, which are
the same content in Claude Code's places through one table of engine mechanics (app.engine.inputs.claude).

GitHub Copilot's:

| Output | Where |
|---|---|
| One custom upgrade instruction per detected change and its chosen approach | `.github/upgrades/skills/applying-<resolution>.md` |
| The adapted plugin agents | `.github/skills/*.md` |
| Global instructions | `.github/copilot-instructions.md` |
| Assessment addendum | `.github/platform-inputs/assessment-addendum.md`, merged into the engine's assessment.md |
| Decision sheet | `.github/platform-inputs/decision-sheet.md` |

**Written for the engine, which reads only the branch (Part K).** Of the catalog, only engine-facing guidance and
names are used: an item's `engine_guidance` (what the change is and why), its resolution's `engine_guidance` (what
to do). Author-facing descriptions never reach a generated file. An item without guidance is emitted from its
resolution's guidance alone; a resolution without guidance cannot be applied, so its places are listed to leave
unchanged. Both are listed (`without_guidance`). The wording here avoids the platform's own vocabulary: the
self-containedness check (selfcontained.py) refuses any generated file that uses it.
"""
import re
from pathlib import Path

import yaml

from app.engine import engines, paths
from app.engine.inputs.collect import SILENT_ITEMS

GENERATOR_VERSION = "1.4.0"
TEMPLATES = Path(__file__).resolve().parent / "templates"
ADDENDUM_START = "<!-- platform-assessment-addendum:start -->"
ADDENDUM_END = "<!-- platform-assessment-addendum:end -->"
MAX_LIST = 200
# The approaches that move a secret or certificate into HashiCorp Vault (registry 1.18.0). When the repository already
# delivers vault secrets (app.engine.deployment_assets), the instruction names that mechanism: the moved value goes
# through it, never through a second one (Part N).
VAULT_RESOLUTIONS = ("secret-in-repository-hashicorp-vault", "certificate-in-repository-hashicorp-vault")


def report_only(resolution: dict | None) -> bool:
    """A resolution that changes no code and reports (its catalog resolution's report_only; 36 "Report-only
    resolutions"): its places are read, never changed (the goal workflow's Key files list them as reference), and its
    output is a report in the task's notes."""
    return bool((resolution or {}).get("report_only"))


def places_texts(resolution: dict | None) -> tuple[str, str, str]:
    """A work item's Places introduction, the paragraph after its list, and its Done-when line for the places: to change
    them, or, for a report-only resolution, to report on them and change nothing. Every renderer uses these."""
    if report_only(resolution):
        return ("Report on these places, and change nothing at them:",
                "If a listed place no longer contains it (an earlier task already changed it), record it in the report "
                "as gone. If you find the same kind of finding somewhere not listed, add it to the report, unchanged.",
                "- [ ] Every listed place is in the report in the task's notes, and unchanged")
    return ("Apply what to do above at these places, and only there:",
            "If a listed place no longer contains it (an earlier task already changed it), change nothing there and "
            "record it as not applicable. If you find the same pattern somewhere not listed, apply the same change "
            "there and record it in the task's notes.",
            "- [ ] Every listed place is changed, or recorded as not applicable with a reason")


# A change, or a default answer, with no instruction yet. Never "leave unchanged": that would be an instruction, and a
# wrong one for a change a person decided to make. The engine does not change it; a person supplies the instruction.
NO_GUIDANCE = "no instruction is written for this change yet: do not change it; a person supplies the instruction"
NO_INSTRUCTION = "no instruction yet: do not change; a person supplies it"
NO_PLACE = "no work item: every place is left unchanged"


def _no_place(item: dict) -> str:
    """The addendum's Instruction cell for a change with no place left: said so, with the work item's name it would
    have, so a review can add the places it should change (app.engine.inputs.amend)."""
    return f"{NO_PLACE} (`{skill_name(item['resolution']['id'])}` would apply it)"
# Items whose default is to decide: a person answers them before the conversion (catalog: windows-only-assembly-reference,
# raised from an assembly reference that only loads on Windows). Undecided, preparation's warning says so.
DECIDE_FIRST = {"windows-only-assembly-reference"}
# The item whose instruction answers "Package management" for packages.config projects (catalog: packages-config).
PACKAGES_CONFIG_ITEM = "packages-config"
# Resolutions without engine guidance on purpose for now, each with the reason (reviewed; a test keeps every other
# active resolution written): the reason goes into preparation's warning, never into the branch.
ALLOWLIST_FILE = Path(__file__).resolve().parents[2] / "seed" / "data" / "engine_guidance_allowlist.yaml"


def allowlist() -> dict[str, str]:
    """{resolution id: why it has no engine guidance yet}."""
    try:
        data = yaml.safe_load(ALLOWLIST_FILE.read_text(encoding="utf-8")) or {}
    except OSError:
        return {}
    return {r: entry["reason"] for item in (data.get("items") or {}).values() for r, entry in (item or {}).items()}

RESOLUTION_NEEDS = yaml.safe_load((Path(__file__).resolve().parent / "resolution_parameters.yaml").read_text(encoding="utf-8"))

# dependency-assessment outcomes and verdicts, in the engine's words.
PACKAGE_OUTCOME = {
    "upgrade_safe": "upgrade, no code change", "upgrade_breaking": "upgrade, calling code changes",
    "no_compatible_version": "no version supports the target", "framework_provided": "remove: the framework provides it",
    "current": "already current", "unknown": "not determined",
}
RUNTIME_VERDICT = {
    "supported": "supported", "supported_with_caveat": "supported, with a caveat", "unsupported": "not supported",
    "unknown": "not established",
}
LINUX_VERDICT = {
    "compatible": "works on Linux", "requires_change": "needs a change to work on Linux",
    "incompatible": "does not work on Linux", "unknown": "not yet established on Linux: test the call from the container",
}


def _env_name(text: str) -> str:
    """A configuration key as an environment variable name: ":" becomes "__", anything else not a letter, digit
    or underscore becomes "_"."""
    text = (text or "").replace(":", "__")
    return re.sub(r"_{3,}", "__", re.sub(r"[^A-Za-z0-9_]", "_", text)).strip("_")[:80] or "VALUE"


def _occurrence_value(occ: dict) -> str:
    if occ.get("value"):
        return occ["value"]
    first = (occ.get("lines") or [{}])[0]
    return first.get("value") or Path(occ.get("file") or occ["project"]).stem


def _config_key(line: dict | None) -> str | None:
    """The configuration key a place's value sits under (registry 1.12.0: a path literal in a configuration file carries
    it as its member), or None for a literal in code or an XML attribute that is not a setting."""
    if not line or line.get("type") or not line.get("member") or "@" in line["member"]:
        return None
    return line["member"]


# Gap 3 (2026-11-26): lines located by one signal that only some resolutions change. {item: (signal, {resolutions that
# change those lines, leaving every other line of the item unchanged with `why`})}. For any other resolution those lines
# are not places at all. The signed-in user's identity and group checks are what the identity provider's claims replace;
# a directory query for other users or groups is not, since a token cannot carry it.
LINE_ROLES = {
    "directory-services-usage": ("CURRENT_USER_IDENTITY_CHECK", {"identity-provider-claims"},
                                 "a directory query for other users or groups: a token cannot carry it, so it stays as "
                                 "it is until a person decides its source"),
}


def _split_lines(item: dict) -> tuple[list[dict], list[dict]]:
    """(places to apply, places to leave unchanged with `why`) for an item with LINE_ROLES; else every occurrence to
    apply. A line located by both counts as the role's line."""
    role = LINE_ROLES.get(item["id"])
    res = item["resolution"]
    if role is None or res is None:
        return list(item["occurrences"]), []
    signal, changing, why = role
    apply, keep = [], []
    for occ in item["occurrences"]:
        if occ.get("amended"):
            apply.append(occ)               # a place this conversion's review agreed it applies to (app.engine.inputs.amend)
            continue
        lines = occ["lines"] or []
        mine = [ln for ln in lines if ln.get("signal") == signal]
        rest = [ln for ln in lines if ln.get("signal") != signal and not any(m["line"] == ln["line"] for m in mine)]
        if res["id"] in changing:
            if mine:
                apply.append({**occ, "lines": mine})
            if rest or not lines:
                keep.append({**occ, "lines": rest, "why": why})
        elif rest or not lines:
            apply.append({**occ, "lines": rest})
    return apply, keep


def places_path(name: str) -> str:
    """Where a work item's full places lists go when one is longer than MAX_LIST (`name`: the work item's name): beside
    the decision sheet, in the platform's inputs, never beside the work item itself, where every file is a work item."""
    return f"{paths.PLATFORM_INPUTS_DIR}/places/{name}.md"


def _cut(lines: list[str], where: str | None, kind: str = "") -> list[str]:
    """`lines` up to MAX_LIST, then a pointer to `where`, the file with every one of them: no place is dropped."""
    if len(lines) <= MAX_LIST:
        return lines
    more = len(lines) - MAX_LIST
    return lines[:MAX_LIST] + [f"- ... and {more} more{kind}: every place is in `{where}`." if where
                               else f"- ... and {more} more{kind}."]


def _place_lines(places: list[dict], where: str | None = None, full: bool = False) -> list[str]:
    """One line per place: where, the project, the value and, for a hardcoded path, its category. Cut at MAX_LIST with
    a pointer to `where` (the work item's places file), or every one of them when `full`."""
    out, listed = [], set()
    for occ in places:
        for line in occ.get("lines") or [None]:
            site = _site(occ, line)
            if site in listed:
                continue
            listed.add(site)
            value = (line or {}).get("value") or occ.get("value")
            what = f": `{_md(value)}`" if value else ""
            category = f" (category: {_md(occ['category'])})" if occ.get("category") else ""
            out.append(f"- {site} ({occ['project']}){what}{category}")
    return out if full else _cut(out, where)


def _other_decisions(item: dict, where: str | None = None) -> list[str]:
    """The hardcoded path item (38-PATH-CLASSIFICATION.md Part I): places whose path takes another resolution (its own
    decision or its category's) than this instruction's, each with that resolution's guidance; and the places whose
    category needs no change."""
    out = []
    for group in item.get("other_decisions") or []:
        res = group["resolution"]
        categories = ", ".join(group["categories"]) or "not categorised"
        if res is None or not res.get("guidance"):
            out += ["", f"## Places not decided yet ({_md(categories)})", "",
                    "No resolution is decided for these places yet: leave them unchanged and record them in the task's "
                    "notes.", ""] + _place_lines(group["occurrences"], where)
            continue
        out += ["", f"## Places with another decision: {_md(res['name'])} ({_md(categories)})", "",
                f"{'Decided for these places' if group['decided'] else 'The default for these places'}: apply this "
                "instead of the approach above, at these places only.", "", res["guidance"].strip()]
        if res.get("engagement_note"):
            out += ["", "**For this engagement:**", "", res["engagement_note"].strip()]
        out += [""] + _place_lines(group["occurrences"], where)
    if item.get("no_change"):
        out += ["", "## Places that need no change", "",
                "Their category needs no change on the target: leave them as they are.", ""] + _place_lines(item["no_change"], where)
    return out


def plan_item(item: dict) -> dict:
    """How the chosen approach applies: the places it applies to, the places it cannot (left unchanged, with why),
    and the deployment parameters it needs — never a decision the engine has to stop for."""
    res = item["resolution"]
    needs = RESOLUTION_NEEDS.get(res["id"], {}) if res else {}
    candidates, unresolved = _split_lines(item)
    removed = set(item.get("removed_files") or [])
    apply = []
    for occ in candidates:
        value = _occurrence_value(occ)
        why = None
        if res is None:
            why = "no approach is defined for this change"
        elif not res.get("guidance"):
            why = NO_GUIDANCE
        elif occ.get("file") in removed:
            from app.engine.inputs import amend

            why = amend.REMOVED_BY_REVIEW
        for rule in needs.get("cannot_apply", []) if why is None else []:
            if "always" in rule:
                why = rule["always"]
            elif re.search(rule["value_matches"], value or "", re.I):
                why = rule["why"]
        (unresolved if why else apply).append({**occ, "why": why} if why else occ)
    parameters: dict[str, dict] = {}
    for p in needs.get("parameters", []):
        if p["per"] == "application":
            targets = [(p["name"], None, None)] if apply else []
        elif p["per"] == "project":
            targets = [(p["name"].replace("{PROJECT}", _env_name(Path(o["project"]).stem).upper()), o, None) for o in apply]
        elif "{KEY}" in p["name"]:
            # Named after the configuration key the code reads (FileContent__FilePath), one per key, at every place
            # it is set; a literal in code has no key yet, so it takes the fallback name.
            targets = []
            for o in apply:
                for line in o["lines"] or [None]:
                    key = _config_key(line)
                    name = (p["name"].replace("{KEY}", _env_name(key)) if key else
                            p["fallback"].replace("{VALUE}", _env_name((line or {}).get("value") or _occurrence_value(o))))
                    targets.append((name, o, line))
        else:
            targets = [(p["name"].replace("{VALUE}", _env_name(_occurrence_value(o))), o, None) for o in apply]
        for name, occ, line in targets:
            entry = parameters.setdefault(name, {"name": name, "kind": p["kind"], "what": p["what"], "places": []})
            if occ is not None:
                place = _site(occ, line or (occ["lines"] or [None])[0]).strip("`")
                if place not in entry["places"]:
                    entry["places"].append(place)
    return {"apply": apply, "unresolved": unresolved, "parameters": sorted(parameters.values(), key=lambda x: x["name"])}


def without_guidance(model: dict) -> list[dict]:
    """What is missing engine-facing guidance, for the person preparing the inputs: {item, resolution, missing, change,
    approach, decided}. `item`: emitted from the resolution's guidance alone. `resolution`: not emitted; the engine is
    told not to change its places, and a person supplies the instruction. `default`: a default answer of the decision
    sheet that would keep something that cannot work on the target (`item` and `resolution` None; `why` says what)."""
    if model.get("techStack"):
        from app.engine.inputs import stack
        return stack.without_guidance(model)
    out = []
    for item in model["items"]:
        res = item["resolution"]
        named = {"change": item["name"], "approach": res["name"] if res else None, "decided": bool(item.get("decided"))}
        if res is not None and not res.get("guidance"):
            out.append({"item": item["id"], "resolution": res["id"], "missing": "resolution", **named})
        elif not item.get("guidance"):
            out.append({"item": item["id"], "resolution": res["id"] if res else None, "missing": "item", **named})
        if res is not None and res.get("guidance") and not phase_set(item):
            out.append({"item": item["id"], "resolution": res["id"], "missing": "phase", **named})
        if res is not None and res.get("guidance") and item["occurrences"] and not _applies(item):
            out.append({"item": item["id"], "resolution": res["id"], "missing": "place",
                        "left": places_left(item), **named})
        if item["id"] in DECIDE_FIRST and not item.get("decided"):
            # Its default has an instruction (leave it unchanged), but a person decides before the conversion runs.
            out.append({"item": item["id"], "resolution": res["id"] if res else None, "missing": "decision",
                        "assemblies": item.get("assemblies") or [], **named})
    for option in upgrade_options(model):
        if option.get("missing"):
            out.append({"item": None, "resolution": None, "missing": "default", "change": option["question"],
                        "approach": option["answer"], "decided": False, "why": option["source"]})
    # 1b (2026-11-26): choices that cannot work together (EF Core in a library on the bridge).
    linq = next((i for i in model["items"] if i["id"] == "linq-to-sql-usage"), None)
    for warning in plan_warnings(model):
        out.append({"item": "linq-to-sql-usage", "resolution": EF_CORE, "missing": "conflict",
                    "change": linq["name"] if linq else None, "approach": (linq or {}).get("resolution", {}).get("name"),
                    "decided": bool((linq or {}).get("decided")), "why": warning})
    return out


def incomplete(model_or_missing) -> dict | None:
    """{summary, details} for preparation's record and the Conversion tab when the inputs are incomplete: every change
    whose approach has no instruction (the engine is told not to change it), and every default answer that would keep
    what cannot work on the target. None when nothing is missing. Takes the model, or without_guidance's list."""
    missing = model_or_missing if isinstance(model_or_missing, list) else without_guidance(model_or_missing)
    deciding = {m["item"] for m in missing if m["missing"] == "decision"}
    gaps = [m for m in missing if m["missing"] in ("default", "decision", "phase", "conflict", "place")
            or (m["missing"] == "resolution" and m["item"] not in deciding)]     # one line per change
    if not gaps:
        return None
    reasons = allowlist()
    details = []
    for m in gaps:
        if m["missing"] == "default":
            details.append(f"{m['change']}: no instruction yet ({m['why']})")
        elif m["missing"] == "conflict":
            details.append(m["why"])
        elif m["missing"] == "place":
            details.append(f"{m['change']}: {m['approach']} ({'chosen' if m['decided'] else 'default'}) applies to none of "
                           f"its places: all {m['left']} are left unchanged, so it has no work item. If the code has "
                           "places it should change, the review can add them, or the catalog's detection needs them")
        elif m["missing"] == "phase":
            details.append(f"{m['change']}: {m['approach']} has no phase set in the catalog; its work item is placed with "
                           f"phase {DEFAULT_PHASE} ({PHASES[DEFAULT_PHASE].lower()}) until an admin sets it in the "
                           "resolution's form")
        elif m["missing"] == "decision":
            names = f" for {', '.join(m['assemblies'])}" if m.get("assemblies") else ""
            details.append(f"{m['change']}: no decision recorded{names}; a person decides the replacement before the "
                           "conversion is run, and the engine is told not to change it")
        else:
            why = reasons.get(m["resolution"])
            details.append(f"{m['change']}: {m['approach']} ({'chosen' if m['decided'] else 'default'}) has no instruction "
                           "yet; the engine is told not to change it"
                           + (f" (on the guidance allow-list: {why})" if why else ""))
    return {"summary": f"{len(gaps)} change(s) need a person before the conversion is run: the engine does not make a "
                       "change that has no instruction yet (the catalog's engine guidance), nor one awaiting a decision",
            "details": details}


def _keeps_packages_config(model: dict) -> list[str]:
    """The in-scope projects that manage packages with packages.config while the target is .NET (5 and later), which
    cannot restore them: keeping the arrangement cannot work there."""
    from app.conversion import frameworks

    try:
        modern = frameworks._parse(model["engagement"]["target_framework"] or "")[0] == "netcore"
    except ValueError:
        modern = False
    return [p["path"] for p in model["projects"] if modern and p.get("packages_config")]


def deployment_parameters(model: dict) -> list[dict]:
    """Every value to supply before deployment: {name, kind, what, changes, places}."""
    out: dict[str, dict] = {}
    for item in model["items"]:
        for p in plan_item(item)["parameters"]:
            entry = out.setdefault(p["name"], {**p, "changes": [], "places": []})
            entry["changes"] = sorted(set(entry["changes"]) | {item["name"]})
            entry["places"] = sorted(set(entry["places"]) | set(p["places"]))
    return [out[k] for k in sorted(out)]


def unresolved(model: dict) -> list[dict]:
    """Every place the chosen approach cannot apply: {item, change, resolution, place, value, why}. Left unchanged."""
    out = []
    for item in model["items"]:
        seen: set[str] = set()
        for occ in plan_item(item)["unresolved"]:
            for line in occ["lines"] or [None]:
                place = _site(occ, line).strip("`")
                if place in seen:
                    continue
                seen.add(place)
                out.append({"item": item["id"], "change": item["name"],
                            "resolution": item["resolution"]["id"] if item["resolution"] else None,
                            "place": place, "value": occ.get("value"), "why": occ["why"]})
    return out


def skill_name(resolution_id: str) -> str:
    """Copilot skill names are kebab-case, start with a gerund and are at most 64 characters."""
    return ("applying-" + resolution_id)[:64].rstrip("-")


def _md(text) -> str:
    """A table cell: one line, no pipe."""
    return str(text if text is not None else "").replace("|", "/").replace("\r", " ").replace("\n", " ").strip()


def _site(occurrence: dict, line: dict | None = None) -> str:
    where = occurrence["file"] or occurrence["project"]
    return f"`{where}:{line['line']}`" if line else f"`{where}`"


def _generated_note(model: dict) -> str:
    return (f"> Generated for this repository at commit `{(model['repository']['commit'] or 'unknown')[:12]}`. "
            "Do not edit this file.")


generated_note = _generated_note


def commands(model: dict) -> dict:
    """The build and test commands, the same for every engine: with the conversion's own solution, in-scope.sln (every
    conversion has it, from 2026-11-23), else the repository's solution at its root (the first by name), else whatever
    the root builds."""
    if model.get("techStack"):
        from app.engine.inputs import stack
        return stack.commands(model)
    solution = (model.get("scope") or {}).get("build")
    if not solution:
        roots = sorted(f for f in model.get("files") or [] if "/" not in f and f.lower().endswith((".sln", ".slnx")))
        solution = roots[0] if roots else None
    suffix = f" {solution}" if solution else ""
    return {"solution": solution, "build": f"dotnet build{suffix}", "test": f"dotnet test{suffix}"}


def upgrade_options(model: dict) -> list[dict]:
    """The answers at the engine's upgrade-options stage, with where each comes from. Used by the decision sheet
    and by the operator runbook, identically for every arm. `presumptive`: a default, not someone's decision."""
    eng = model["engagement"]
    frameworks = model["current_frameworks"]
    projects = [p for p in model["projects"] if p["framework"]]
    lift = eng["posture"] == "lift-and-shift"
    packages_config = _keeps_packages_config(model)
    instructed = next((i for i in model["items"] if i["id"] == PACKAGES_CONFIG_ITEM
                       and (i["resolution"] or {}).get("guidance")), None)
    # The packages.config projects the instruction moves, with their SDK-style conversion, and those whose move to
    # ASP.NET Core makes them SDK-style and moves their packages in the same task (review finding 3: the counts agree).
    converted = sorted({o["project"] for o in (instructed or {}).get("occurrences") or []} & set(packages_config))
    hosted = sorted(set(packages_config) - set(converted))
    where = format_transitions(model) if hosted else {}
    packages = ({"question": "Package management (Central Package Management)",
                 "answer": "Move each packages.config project to PackageReference, as its instruction says",
                 "source": f"the instruction for packages.config: {len(converted)} project(s), each in the same task "
                           "as its conversion to an SDK-style project"
                           + (f"; {len(hosted)} classic web project(s) in the task that makes each SDK-style: "
                              + ", ".join(f"`{p}` in `{where[p]}`" if p in where else f"`{p}` (no work item makes it "
                                          "SDK-style)" for p in hosted) if hosted else ""),
                 "presumptive": not instructed["decided"]}
                if packages_config and instructed else
                {"question": "Package management (Central Package Management)", "answer": NO_INSTRUCTION.capitalize(),
                 "source": f"missing guidance: {len(packages_config)} project(s) use packages.config, which "
                           f"{eng['target_framework']} cannot restore, so keeping the current arrangement cannot work",
                 "presumptive": True, "missing": True} if packages_config else
                {"question": "Package management (Central Package Management)", "answer": "Keep the current arrangement",
                 "source": "default: no instruction changes how packages are managed", "presumptive": True})
    return [
        {"question": "Target framework", "answer": eng["target_framework"],
         "source": "the target framework of this upgrade", "presumptive": False},
        # Never all-at-once: one task per project in dependency order keeps every commit small, buildable and
        # attributable, which is what the verifier and the per-task commit strategy measure.
        {"question": "Upgrade strategy", "answer": "Bottom-up",
         "source": f"default: {len(projects)} project(s) on {', '.join(frameworks) or 'no framework'}; "
                   "leaf projects first, one task per project", "presumptive": True},
        {"question": "Project upgrade approach", "answer": "In-place" if lift else "Side-by-side",
         "source": f"the {eng['posture']} approach", "presumptive": True},
        {"question": "Technology modernization (Entity Framework, dependency injection, logging, configuration)",
         "answer": "None beyond what the instructions require: keep the current technologies" if lift
         else "As the instructions require",
         "source": f"the {eng['posture']} approach", "presumptive": True},
        packages,
        {"question": "Compatibility handling (unsupported APIs and packages)",
         "answer": "As each instruction says (decision sheet, Changes)",
         "source": "the approach chosen for each change, or its default", "presumptive": True},
    ]


def _status(chosen: bool) -> str:
    return "chosen" if chosen else "default"


# ---------------------------------------------------------------- per-change upgrade instructions

def _prerequisites(item: dict, present: set[str], by_id: dict, entry: dict | None = None) -> list[str]:
    """Where this instruction stands in the plan (render.work_items): its phase, the changes it is one task with, the
    earlier work items it follows (on the same project or on a project it references, or by an ordering rule), and the
    ordering rules that name a later one."""
    lines = []
    if entry is not None and not entry.get("phase_set", True):
        lines.append(f"- Phase not set in the catalog for this approach: placed with phase {entry['phase']}, "
                     f"{PHASES[entry['phase']].lower()}, until it is set. Apply it after every work item of the phases "
                     "before that.")
    elif entry is not None:
        phase = entry["phase"]
        lines.append(f"- Phase {phase} of {len(PHASES)}, {PHASES[phase].lower()}: apply it after every work item of the "
                     "phases before it." if phase > 1 else f"- Phase 1 of {len(PHASES)}, {PHASES[1].lower()}: apply it "
                     "before the work items of every later phase.")
    if entry is not None and entry.get("moved"):
        lines.append(f"- Placed in phase {entry['phase']} rather than phase {entry['moved']['from']}: it needs the "
                     "SDK-style project file, and "
                     + "; ".join(f"`{p}` becomes SDK-style only in `{t}`" for p, t in entry["moved"]["because"])
                     + ". Apply it after that work item.")
    if entry is not None and entry.get("together_with"):
        lead = by_id.get(next((i for i, x in by_id.items()
                               if x.get("resolution") and skill_name(x["resolution"]["id"]) == entry["together_with"]), ""))
        lines.append(f"- Apply **together with** `{entry['together_with']}`"
                     + (f" ({lead['name']})" if lead else "") + ", in the same task and commit: it comes first in that task.")
    rules = [(rule["relation"], rule["item"]) for rule in item["ordering"] if rule["relation"] != "first"]
    reverse = {"before": "after", "after": "before", "together": "together"}
    for other in by_id.values():
        if other["id"] == item["id"]:
            continue
        for rule in other["ordering"]:
            if rule["relation"] != "first" and rule["item"] == item["id"]:
                rules.append((reverse[rule["relation"]], other["id"]))
    for relation, other_id in rules:
        other = by_id.get(other_id)
        if other_id not in present or other is None or other["resolution"] is None:
            continue
        name = skill_name(other["resolution"]["id"])
        if relation == "before":
            line = f"- Apply this **before** `{name}` ({other['name']})."
        elif relation == "after":
            line = f"- Apply `{name}` ({other['name']}) **first**; this one depends on it."
        elif item["id"].startswith("package-upgrade") and other_id.startswith("package-upgrade"):
            line = (f"- Apply **together with** `{name}` ({other['name']}), in the same task and commit: "
                    f"for one package, bump the version everywhere, then fix its call sites.")
        else:
            line = f"- Apply **together with** `{name}` ({other['name']}), in the same task and commit."
        if line not in lines:
            lines.append(line)
    for follows in (entry or {}).get("follows") or []:
        line = f"- Apply after `{follows['name']}` ({follows['title']}): {follows['why']}."
        if not any(f"`{follows['name']}`" in existing for existing in lines):
            lines.append(line)
    return lines


# The kinds of file an instruction names by path (36-COPILOT-ENHANCED-CONVERSION Part N). The pilot's agent could not
# find Build/ and created a root Dockerfile beside deploy/docker/Dockerfile: it is told where every one is.
FILE_KINDS = {
    "project settings": re.compile(r"(^|/)(Directory\.(Build|Packages)\.(props|targets)|nuget\.config|global\.json)$", re.I),
    "container": re.compile(r"(^|/)(Dockerfile[^/]*|[^/]*\.dockerfile|\.dockerignore|docker-compose[^/]*\.ya?ml|"
                            r"docker-entrypoint[^/]*)$", re.I),
    "build": re.compile(r"(^|/)build/|\.(bat|cmd|ps1|sh|cake)$|(^|/)(Jenkinsfile[^/]*|Makefile)$", re.I),
    "ci": re.compile(r"^\.github/workflows/|(^|/)azure-pipelines[^/]*\.ya?ml$|(^|/)\.gitlab-ci\.ya?ml$", re.I),
    "deployment": re.compile(r"(^|/)(deploy|deployment|deployments|k8s|kubernetes|openshift|helm|charts|manifests)/|"
                             r"(^|/)manifest[^/]*\.ya?ml$", re.I),
}
PACKAGE_KINDS = ("project settings",)


def concerned_files(model: dict, item: dict) -> list[str]:
    """Every existing file this item's instruction concerns, by repository path: the files of its places and of its
    impact, the project files of its projects, and the repository's files of the kinds it touches — for a package
    change its project settings, for every other change also its container, build, CI and deployment files."""
    existing = set(model.get("files") or [])
    if not existing:
        return []
    wanted = {o["file"] for o in item["occurrences"] if o.get("file")}
    wanted |= {o["project"] for o in item["occurrences"] if o.get("project")}
    wanted |= {e["file"] for e in impact_of(model, item) if e.get("file") and e.get("action") != "reference"}
    # Gap 7 (2026-11-25): the files of a kind it touches (build, deployment, CI, container, project settings) only where
    # they belong to one of this item's own projects or to no project at all (the repository's pipeline and deployment):
    # never a batch file or manifest of another project, in scope or not.
    left, every = _left_out(model)
    own = {o["project"] for o in item["occurrences"] if o.get("project")} | {e["project"] for e in item["impact"]
                                                                              if e.get("project")}
    kinds = PACKAGE_KINDS if item["id"].startswith("package-") else tuple(FILE_KINDS)
    wanted |= {f for f in existing if any(FILE_KINDS[k].search(f) for k in kinds) and _owner(f, every) in own | {None}}
    # Never a file of a project outside the conversion's scope (Part O), nor of one this track does not convert.
    wanted = {f for f in wanted if _owner(f, every) not in left}
    # Never a file this conversion's review took out of the work item (app.engine.inputs.amend).
    wanted -= set(item.get("removed_files") or [])
    # Never a file in a restored package folder (packages/<id>.<version>/): a package's own scripts are not the
    # repository's build files (related issue 3: vendored tools/*.ps1 were listed under a work item).
    return sorted(f for f in wanted & existing
                  if not paths.is_under(f, paths.GENERATED_INPUT_PATHS) and not paths.restored_package(f))


def _left_out(model: dict) -> tuple[set[str], list[str]]:
    """(the projects outside the conversion: left out of its scope, or not converted by this track; every project, kept
    and left out, for finding a file's owner)."""
    scope = model.get("scope") or {}
    left = {p["path"] for p in scope.get("excluded") or []} | {p["path"] for p in scope.get("notConverted") or []}
    return left, [p["path"] for p in model.get("projects") or []] + sorted(left)


def impact_of(model: dict, item: dict) -> list[dict]:
    """The item's impact rows (Files this changes) for this conversion: never a file, or a proposed new one, in a project
    outside its scope, a test project's included (review finding, 2026-12-03: unit test files of two projects left out
    were listed to update), and never a file this conversion's review took out of the work item."""
    left, every = _left_out(model)
    excluded = {p["path"] for p in (model.get("scope") or {}).get("excluded") or []}
    removed = set(item.get("removed_files") or [])
    out = []
    for e in item.get("impact") or []:
        target = e.get("file") or e.get("proposed")
        owner = _owner(target.replace("*", "x"), every) if target and left else None
        # A file to read, never change, of a project this track does not convert (an SSIS package's .dtproj) is the
        # change's specification and stays; nothing of a project left out of the scope does.
        if owner in excluded or (owner in left and e.get("action") != "reference"):
            continue
        if e.get("file") in removed:
            continue
        out.append(e)
    return out


def _owner(path: str, projects: list[str]) -> str | None:
    """The project a repository file belongs to: the one whose folder holds it most closely (app.scope.service.owner)."""
    best = None
    for project in projects:
        folder = project.rsplit("/", 1)[0] + "/" if "/" in project else ""
        if path.startswith(folder) and (best is None or len(folder) > len(best[0])):
            best = (folder, project)
    return best[1] if best else None


def tests_of(model: dict, item: dict) -> list[dict]:
    """The tests that exercise the code this item's instruction touches (test-coverage-assessment's mapping): every
    mapping from a file of its places or impact. Named in the instruction, so that no instruction conflicts with the
    rule never to delete or edit a test (Part N: conversion 2 removed FileLoggerProvider and its two tests)."""
    touched = {o["file"] for o in item["occurrences"] if o.get("file")} | {e["file"] for e in impact_of(model, item)
                                                                           if e.get("file")}
    left, every = _left_out(model)
    return [m for m in model.get("test_mappings") or [] if m["source_file"] in touched
            and not (left and _owner(m["test_file"], every) in left)]


def sdk_short_form(framework: str | None) -> str | None:
    """A .NET Framework version as an SDK-style project names it (`v4.7.2` -> `net472`, `v4.8` -> `net48`); any other
    framework as it is; None when unknown."""
    if not framework:
        return None
    from app.conversion import frameworks

    try:
        kind, version = frameworks._parse(framework)
    except ValueError:
        return framework
    if kind != "netfx" or not version:
        return framework
    major, minor, patch = (list(version) + [0, 0, 0])[:3]
    return f"net{major}{minor}{patch if patch else ''}"


# The items whose resolution rewrites a classic ASP.NET web project's hosting for the target framework: the work item
# that replaces such a project, which never becomes SDK-style (frameworks_section).
REWRITE_ITEMS = ("wcf-service", "wcf-service-host", "wcf-iis-servicemodel", "asmx-service", "aspnet-webforms",
                 "fx-aspnet-mvc")


def _rewrites(model: dict, project: str) -> list[str]:
    """The work items, by name, that rewrite a classic web project's hosting: they replace it."""
    return sorted({skill_name(i["resolution"]["id"]) for i in model["items"]
                   if i["id"] in REWRITE_ITEMS and _applies(i) and any(o.get("project") == project for o in i["occurrences"])})


def frameworks_section(model: dict, item: dict) -> list[str]:
    """The real frameworks a work item's text names by role ("the target framework", "the project's current
    framework"): the target framework of this upgrade, and the current framework of each project the item concerns,
    with how a target framework moniker writes it where that differs (notation, never a statement of the project's
    format). Guidance never hard-codes a version; this section supplies them. A classic ASP.NET web project in the
    conversion is named in every work item's section as never converted to SDK style, with the work item that
    replaces it."""
    current = {p["path"]: p.get("framework") for p in model.get("projects") or []}
    classic = {p["path"]: p["classic_web"] for p in model.get("projects") or [] if p.get("classic_web")}
    concerned = sorted({o["project"] for o in item["occurrences"] if o.get("project")})
    out = ["", "## Frameworks", "", f"- The target framework: `{model['engagement']['target_framework']}`."]
    for project in concerned[:MAX_LIST]:
        framework = current.get(project)
        short = sdk_short_form(framework)
        if not framework:
            out.append(f"- `{project}`: the project's current framework is not recorded; read it from its project file.")
        else:
            out.append(f"- `{project}`: the project's current framework is `{framework}`"
                       + (f" (written `{short}` as a target framework moniker)" if short and short != framework else "")
                       + ".")
    for project, why in sorted(classic.items()):
        rewrites = _rewrites(model, project)
        out.append(f"- `{project}`: not converted to SDK style: a classic ASP.NET project ({_md(why)}), "
                   + (f"replaced by the rewrite in {' and '.join(f'`{r}`' for r in rewrites)}." if rewrites
                      else "with no rewrite among this conversion's work items: leave its project file as it is."))
    return out


def packages_section(model: dict, places: set[str]) -> list[str]:
    """The packages of each of `places` (the instruction's projects), with what the move to PackageReference does with
    each (collect.packages_config): the instruction's step on packages only another package depends on, worked out."""
    projects = [p for p in model.get("packages_config") or [] if p["project"] in places]
    if not projects:
        return []
    out = ["", "## The packages", "",
           "What `packages.config` pins, and what each becomes. \"Leave out\" holds only while this project's own code "
           "does not use the package's types directly: keep it otherwise.", "",
           "| Project | Package | Pinned version | What to do | Why |", "|---|---|---|---|---|"]
    count = 0
    for project in projects:
        for p in project["packages"]:
            if count >= MAX_LIST:
                break
            count += 1
            action = ("Leave out: restore brings it in" if p["action"] == "leave out"
                      else f"Keep as a direct `PackageReference` at {p['version']}")
            out.append(f"| `{_md(project['project'])}` | `{_md(p['id'])}` | {_md(p['version'] or 'unknown')} | {action} | "
                       f"{_md(p['why'])} |")
    total = sum(len(p["packages"]) for p in projects)
    if total > count:
        out.append(f"| ... and {total - count} more | | | as step 2 above says | |")
    return out


def _apply_lines(plan: dict) -> list[str]:
    """The Places section's lines, one per place the approach applies to, every one of them."""
    out: list[str] = []
    listed: set[str] = set()
    for occ in plan["apply"]:
        for line in occ["lines"] or [None]:
            if _site(occ, line) in listed:
                continue                    # one place, located by two signals or two values (gap 3, 2026-11-26)
            listed.add(_site(occ, line))
            what = []
            if line and line.get("value"):
                what.append(f"`{_md(line['value'])}`")
            elif occ.get("value"):
                what.append(f"`{_md(occ['value'])}`")
            if line and line.get("member"):
                what.append(f"in `{_md(line.get('type') or '')}.{_md(line['member'])}`".replace("`.", "`"))
            found = f": {' '.join(what)}" if what else ""
            ambiguous = (line or {}).get("certainty") == "ambiguous" or occ["certainty"] == "possible"
            category = f" (category: {_md(occ['category'])})" if occ.get("category") else ""
            out.append(f"- {_site(occ, line)} ({occ['project']}){found}{category}"
                       f"{' (this call site is ambiguous: confirm before changing)' if ambiguous else ''}"
                       f"{' (added by this conversion' + chr(39) + 's review)' if occ.get('amended') else ''}")
    return out


def places_file(model: dict, title: str, name: str, sections: list[tuple[str, list[str]]]) -> str | None:
    """A work item's places file: every place of each of its lists (`sections`: (heading, every line)), when one of
    them is longer than MAX_LIST, else None (the work item lists them all)."""
    if not any(len(lines) > MAX_LIST for _, lines in sections):
        return None
    out = [f"# Every place: {title}", "", _generated_note(model), "",
           f"Every place of the work item `{name}`, in its lists' order: the work item lists the first {MAX_LIST} of "
           "each list longer than that. What to do at each, and why, is in the work item."]
    for heading, lines in sections:
        if lines:
            out += ["", heading, ""] + lines
    return "\n".join(out) + "\n"


def item_places_file(model: dict, item: dict) -> str | None:
    """The places file of an item's work item (places_file): its Places, and the hardcoded path item's places with
    another decision, not decided yet, or needing no change, under the work item's own headings."""
    res = item["resolution"]
    sections = [("## Places", _apply_lines(plan_item(item)))]
    for group in item.get("other_decisions") or []:
        other = group["resolution"]
        categories = _md(", ".join(group["categories"]) or "not categorised")
        heading = (f"## Places not decided yet ({categories})" if other is None or not other.get("guidance")
                   else f"## Places with another decision: {_md(other['name'])} ({categories})")
        sections.append((heading, _place_lines(group["occurrences"], full=True)))
    if item.get("no_change"):
        sections.append(("## Places that need no change", _place_lines(item["no_change"], full=True)))
    return places_file(model, f"{res['name']} — {item['name']}", skill_name(res["id"]), sections)


def _instruction(model: dict, item: dict, present: set[str], by_id: dict, entry: dict | None = None) -> str:
    res = item["resolution"]
    eng = model["engagement"]
    name = skill_name(res["id"])
    out = [
        "---",
        f"name: {name}",
        "description: >",
        f"  {_md(item['name'])}: {_md(res['name'])}. Custom upgrade instruction for this repository, for the upgrade",
        f"  to {eng['target_framework']} and OpenShift readiness. Activates during assessment, planning and execution",
        f"  of this upgrade, and for: {_md(item['name'])}; {_md(res['name'])}.",
        "metadata:",
        "  discovery: preload",
        "  traits: .NET | CSharp",
        "---",
        "",
        f"# {res['name']} — {item['name']}",
        "",
        _generated_note(model),
        f"> {'Chosen for this repository' if item['decided'] else 'The default approach for this change'}: apply it "
        "as written; do not stop to ask.",
    ]
    if item.get("guidance"):
        out += ["", "## The change", "", item["guidance"].strip()]
    out += ["", "## What to do", "", res["guidance"].strip()]
    if res.get("engagement_note"):
        out += ["", "**For this engagement:**", "", res["engagement_note"].strip(), "",
                "Where this note and the steps above disagree, follow this note: it is this engagement's decision."]
    if res.get("review_notes"):
        # Corrections agreed in this conversion's review (app.engine.inputs.amend): this conversion only.
        out += ["", "**From this conversion's review:**", ""]
        for note in res["review_notes"]:
            out += [note["text"].strip(), ""]
        out += ["Where this correction and the steps above disagree, follow the correction: it was agreed for this "
                "conversion when its preparation was reviewed."]
    out += frameworks_section(model, item)
    if item["id"] == "windows-build-pipeline" and _built(model):
        out += ["", f"The Linux build pipeline builds {_built(model)}, not the repository's other solutions: the "
                "projects it leaves out are outside this conversion's scope and not part of the converted build."]
    if item["id"] == PACKAGES_CONFIG_ITEM and res["id"] == "packagereference-migration":
        out += packages_section(model, {o["project"] for o in plan_item(item)["apply"]})
    if entry is None and "items" in model:
        entry = next((w for w in work_items(model) if w["item"]["id"] == item["id"]), None)
    prereq = _prerequisites(item, present, by_id, entry)
    out += ["", "## Prerequisites", ""] + (prereq or ["- None among this repository's other instructions."])

    plan = plan_item(item)
    where = places_path(skill_name(res["id"]))
    intro, after, done_places = places_texts(res)
    out += ["", "## Places", "", intro, ""]
    out += _cut(_apply_lines(plan), where, " of the same kind")
    out += ["", after]
    out += _other_decisions(item, where)

    if plan["parameters"]:
        out += ["", "## Values this needs (deployment parameters)", "",
                "Nobody has supplied these values, and you must not invent them. Make the code read each one by name "
                "from configuration (environment variable, ConfigMap or Secret) and put only the name in any manifest "
                "or settings file. A person supplies them before deployment.", "",
                "| Name | Kind | What | Where |", "|---|---|---|---|"]
        for p in plan["parameters"]:
            out.append(f"| `{p['name']}` | {p['kind']} | {_md(p['what'])} | {_md(', '.join(p['places']) or 'the application')} |")
    if plan["unresolved"]:
        out += ["", "## Leave unchanged", "",
                "This approach cannot apply at these places. Do not change them, and do not choose another approach: "
                "record each as left unchanged in the task's notes.", ""]
        left: set[str] = set()
        for occ in plan["unresolved"]:
            for line in occ["lines"] or [None]:
                if _site(occ, line) in left:
                    continue
                left.add(_site(occ, line))
                what = (line or {}).get("value") or occ.get("value")
                out.append(f"- {_site(occ, line)}{f' `{_md(what)}`' if what else ''}: {occ['why']}")

    if res["id"] in VAULT_RESOLUTIONS and model.get("vault_delivery"):
        out += ["", "## The existing vault delivery", "",
                "These deployment files already deliver the vault secrets. Deliver this one through them too, in the "
                "same form as the others; never replace them or add a second delivery mechanism:", ""]
        out += [f"- `{v['file']}`: {v['description']}" for v in model["vault_delivery"]]

    tests = tests_of(model, item)
    if tests:
        out += ["", "## Tests that use this code", "",
                "These tests exercise the code this change touches. Keep every one of them, unchanged and passing. "
                "If the change would leave a test without code it uses, keep that code: the instruction never asks "
                "you to delete or edit a test unless it says a decision chose that.", ""]
        out += [f"- `{m['test_file']}`, `{m['test_class'].rsplit('.', 1)[-1]}`: "
                + ", ".join(f"`{x}`" for x in m["test_methods"]) + f" (uses `{m['production_type'].rsplit('.', 1)[-1]}`)"
                for m in tests[:MAX_LIST]]

    files = concerned_files(model, item)
    if files:
        out += ["", "## Files", "",
                "These files exist in this repository and concern this change. Open each one by this path; do not "
                "search for them. Never create a file listed here, or a second copy of one elsewhere: change it where "
                "it is.", ""]
        out += [f"- `{f}`" for f in files[:MAX_LIST]]
        if len(files) > MAX_LIST:
            out.append(f"- ... and {len(files) - MAX_LIST} more")
        if any(FILE_KINDS["deployment"].search(f) or FILE_KINDS["build"].search(f) for f in files):
            out += ["", "The deployment and build files listed are the application's working deployment and pipeline. "
                    "Change them in place and add beside them; never replace, remove or rewrite a mechanism they hold "
                    "(an init container, a ConfigMap, a script, a job) unless this instruction says a decision chose "
                    "that."]

    impact = impact_of(model, item)
    if impact:
        out += ["", "## Files this changes", "", "| Action | File | Project | Certainty |", "|---|---|---|---|"]
        for e in impact[:MAX_LIST]:
            target = e["file"] or f"new: {e['proposed']}"
            action = "reference (read, never change)" if e.get("action") == "reference" else e.get("action")
            out.append(f"| {action} | `{_md(target)}` | {_md(e['project'])} | {_md(e['certainty'])} |")
        if any(e.get("action") == "reference" for e in impact):
            out += ["", "A file marked reference is the specification of this change: read it, and never change, move or "
                    "delete it."]
        if any(e.get("action") == "create" for e in impact):
            out += ["", "A new file is created where its row says (`*` stands for the names you choose). A new test "
                    "project for in-scope code is created beside the project it tests and added to the conversion's "
                    "solution."]
        out += ["", "A change to a file not in this table needs a reason in the task's notes."]

    out += ["", "## Done when", "",
            done_places,
            f"- [ ] {'The solution ' + _built(model) if _built(model) else 'The solution'} builds, from a build "
            "actually run",
            "- [ ] Every test that passed before still passes; no test was edited, deleted or weakened", ""]
    return "\n".join(out)


# ---------------------------------------------------------------- addendum and decision sheet

# A package place in an instruction, as _instruction writes it: "- `file:line` (project): `value`". The value asks for
# a version in one of three ways (dependency-assessment 1.5.0): an upgrade "Package from -> to"; a vulnerability
# "Package from: severity; fixed in V"; a retired package's successor "Old from: package deprecated (...); replacement
# New V", which asks for New at V.
PACKAGE_PLACE = re.compile(r"^- `[^`]+` \((?P<project>[^)]+)\): `(?P<value>[^`]+)`", re.MULTILINE)
ASKED = (
    re.compile(r"^(?P<package>\S+) (?P<current>\S+) -> (?P<asked>\S+)$"),
    re.compile(r"^(?P<package>\S+) (?P<current>\S+): \w+; fixed in (?P<asked>\S+)$"),
    re.compile(r"^\S+ \S+: package deprecated \([^)]*\); replacement (?P<package>[^\s;]+) (?P<asked>\d[^\s;]*)$"),
)


def package_targets(files: dict[str, str]) -> list[dict]:
    """The version each package instruction asks for, read back from generated instruction texts ({path: text}):
    [{project, package, current, asked, instruction}]; `current` is None for a successor the project does not
    reference yet. The verifier judges a package upgrade against these (Part N), and prepare checks none has a
    known advisory."""
    out = []
    for path, text in sorted(files.items()):
        if not paths.work_item_name(path).startswith("applying-package-"):
            continue
        for place in PACKAGE_PLACE.finditer(text):
            for shape in ASKED:
                m = shape.match(place["value"].strip())
                if m:
                    out.append({"project": place["project"], "package": m["package"], "current": m.groupdict().get("current"),
                                "asked": m["asked"], "instruction": Path(path).name if Path(path).name != "SKILL.md"
                                else paths.work_item_name(path)})
                    break
    return out


def _soap_security(s: dict) -> str:
    return "; ".join(f"{b or 'unknown binding'}, {m or 'no'} security, {c or 'no'} client credential"
                     for b, m, c in s["security"]) or "binding not determined"


def addendum(model: dict) -> str:
    out = [ADDENDUM_START, "", "# Platform assessment addendum", "", _generated_note(model), "",
           "Findings from a deterministic scan of this repository that the upgrade tool's own assessment does not "
           "see. They are facts about this code, each with where it was found. Plan for them; do not drop them.", ""]

    out += ["## Changes required", "", "| Change | Approach | Instruction | Places | Files changed |", "|---|---|---|---|---|"]
    for item in model["items"]:
        res = item["resolution"]
        instruction = (f"`{skill_name(res['id'])}`" if _applies(item) else _no_place(item) if res is not None
                       and res.get("guidance") else NO_INSTRUCTION)
        out.append(f"| {_md(item['name'])} | {_md(res['name'] if res else 'none')} | {instruction} | "
                   f"{sum(max(1, len(o['lines'])) for o in item['occurrences'])} | {len(impact_of(model, item))} |")
    out += ["", "Each change with an instruction has a custom upgrade instruction under `.github/upgrades/skills/`, "
            "named in the table."]
    if any(not (i["resolution"] or {}).get("guidance") for i in model["items"]):
        out += ["", f"A change marked \"{NO_INSTRUCTION}\" has no instruction yet. Do not make it, and do not choose an "
                "approach for it yourself: its places stay as they are until a person supplies the instruction."]
    unplaced = unplaced_items(model)
    if unplaced:
        # Review finding (2026-12-03): a decided approach with an instruction whose places all ended under "leave
        # unchanged" had no work item, and the table named one that was never written.
        out += ["", f"A change marked \"{NO_PLACE}\" has an instruction, but it applies to none of the places found: "
                "every place is left unchanged, as the decision sheet's Unresolved section says, so there is no work item "
                "for it. Do not make it elsewhere, and do not choose another approach for it yourself:", ""]
        out += [f"- {_md(i['name'])}: {_md(i['resolution']['name'])} ({_status(i['decided'])}), "
                f"{places_left(i)} place(s) left unchanged" for i in unplaced]
    listed = listed_out(model)
    if listed:
        out += ["", "## Conversion scope", "",
                f"{len(listed)} project(s) are outside this conversion's scope and left untouched; their "
                f"findings are not listed above. Build and test with {_built(model)}.", ""]
        out += [f"- `{p['path']}`" for p in listed[:MAX_LIST]]
    out += not_converted_lines(model)

    out += ["", "## Framework deltas", ""]
    if model["deltas"]:
        for d in model["deltas"]:
            out += [f"### {d['id']}", "", d["description"], ""]
            if d.get("symptom"):
                out += [f"Symptom: `{d['symptom']}`", ""]
            for fix_file, consumers in d["sites"].items():
                out.append(f"- Fix at `{fix_file}`; seen by {', '.join(f'`{c}`' for c in consumers)}")
            if d.get("fix"):
                out += ["", f"Proven fix: {d['fix']}"]
            out.append("")
    else:
        out += ["No known breaking change between these .NET versions applies to this repository.", ""]

    out += ["## Behavioural deltas on Linux", "",
            "These compile and run but give a different result in a Linux container. Before changing them, write "
            "one characterization test for each distinct behaviour the sites have, not one per site: sites that do "
            "the same thing (format the local time, compare a deadline with it) share one test, which names every "
            "site it covers (skill `writing-characterization-tests`)."
            + (" " + NO_TESTS if no_tests(model) else ""), ""]
    silent = [i for i in model["items"] if i["id"] in SILENT_ITEMS]
    for item in silent:
        out.append(f"- **{item['name']}**: {SILENT_ITEMS[item['id']]}.")
        for occ in item["occurrences"]:
            for line in occ["lines"] or [None]:
                out.append(f"  - {_site(occ, line)}" + (f" `{_md(line['value'])}`" if line and line.get("value") else ""))
    if not silent:
        out.append("- None found.")

    out += ["", "## Windows-only assumptions", ""]
    if model["outbound"]:
        out += ["| Kind | Host | On Linux | Why | Configured in |", "|---|---|---|---|---|"]
        rows: dict[tuple, set] = {}
        soap_hosts = {s["host"]: s for s in model["soap"]}
        for o in model["outbound"]:
            # A SOAP call's reasons are the support tables' bookkeeping: state its binding instead.
            why = (_soap_security(soap_hosts[o["host"]]) if o["mechanism"] == "soap_client" and o["host"] in soap_hosts
                   else "; ".join(o["reasons"]))
            key = (o["mechanism"].replace("_", " "), o["host"] or "unresolved", LINUX_VERDICT.get(o["linux"], o["linux"]), why)
            rows.setdefault(key, set()).update(b["file"] for b in o["bindings"] if b["file"])
        for (mechanism, host, linux, why), files in sorted(rows.items()):
            where = ", ".join(f"`{f}`" for f in sorted(files)) or "-"
            out.append(f"| {_md(mechanism)} | {_md(host)} | {_md(linux)} | {_md(why)} | {where} |")
    else:
        out.append("No outbound dependency needs a change to run on Linux.")
    for item in model["items"]:
        if item["id"] in ("windows-auth-connection-string", "unqualified-hostname", "hardcoded-windows-path", "registry-access"):
            places = ", ".join(_site(o, (o["lines"] or [None])[0]) for o in item["occurrences"])
            out.append(f"- {item['name']}: {places}")

    out += ["", "## Deploy parameters (Web Deploy SetParameters)", ""]
    bound = [(o, b) for o in model["outbound"] for b in o["bindings"] if b["deploy_parameter"]]
    if bound:
        for o, b in bound:
            out.append(f"- `{b['file']}` key `{b['key']}` ({b['environment']}): a value is set; values are never copied here")
    else:
        out.append("No SetParameters file binds an endpoint in this repository.")

    out += ["", "## SOAP backends", ""]
    if model["soap"]:
        out += ["| Host | Binding and security | .NET WCF client on the target | On Linux |", "|---|---|---|---|"]
        for s in model["soap"]:
            out.append(f"| {_md(s['host'] or 'unresolved')} | {_md(_soap_security(s))} | "
                       f"{_md(RUNTIME_VERDICT.get(s['runtime'], s['runtime']))} | {_md(LINUX_VERDICT.get(s['linux'], s['linux']))} |")
        out += ["", "Keep each client's binding, security mode and credential exactly as configured."]
    else:
        out.append("This repository calls no SOAP backend.")

    out += ["", "## Package upgrades and their dependencies", ""]
    if model["packages"]:
        out += ["Recommended versions are the latest supporting the target framework, from the organisation's feeds first. "
                "\"Before\" means bump on the current framework, before the retarget; \"after\" means after it.", "",
                "| Package | From | To | Change | Retarget | Projects |", "|---|---|---|---|---|---|"]
        for p in model["packages"]:
            out.append(f"| {p['package']} | {p['from']} | {p['to']} | {PACKAGE_OUTCOME.get(p['outcome'], p['outcome'])} | "
                       f"{p['retarget']} | {len(p['projects'])} |")
        if model["couplings"]["together"]:
            out += ["", "Packages that only resolve **together** (one task, one commit):", ""]
            out += [f"- {a} + {b}: {why}" for a, b, why in model["couplings"]["together"]]
        if model["couplings"]["depends"]:
            out += ["", "Packages that must be bumped **in order** (the second first):", ""]
            out += [f"- {a} after {b}: {why}" for a, b, why in model["couplings"]["depends"]]
        if model.get("version_drift"):
            out += ["", "**Version drift**: one package at different versions in different projects. Move every project to "
                    "the same recommended version, in one task per package:", ""]
            out += [f"- {d}" for d in model["version_drift"]]
        unknown = [p["package"] for p in model["packages"] if not p["dependencies_known"]]
        if unknown:
            out += ["", "Dependencies not known (couplings may be missing): " + ", ".join(unknown) + "."]
        out += ["", "Known gap: couplings are read from each package's direct dependencies only; an exact-version clash "
                "between two transitive pins (NU1107) is not visible here and appears only at restore."]
    else:
        out.append("No package upgrade is recommended.")
    out += assembly_section(model)
    out += ["", ADDENDUM_END, ""]
    return "\n".join(out)


ASSEMBLY_HEADING = "## Assembly references no package declares"
ASSEMBLY_VERDICT = {
    "package": "a NuGet package referenced by path: declare it as a package reference",
    "windows-only": "needs a replacement on Linux: a person decides it before the conversion; do not replace it yourself",
    "replaced": "replaced by",
    "unknown": "unknown: check it builds and loads on Linux",
    # Gap 4 (2026-11-26): every asset is a .NET Framework one (frameworks.FALLBACK_ONLY).
    "fallback-only": "a NuGet package built only for .NET Framework referenced by path: it loads on the target framework "
                     "only through .NET Framework fallback (NU1701) and needs .NET Framework at run time, so it is "
                     "replaced, not declared as it is",
}


def assembly_section(model: dict) -> list[str]:
    """The addendum's section on the in-scope projects (format, packages.config) and their assembly references that no
    declared package stands for, each with its verdict (related issue 2). The same for both engines."""
    # A project this track does not convert (an SSIS .dtproj) is not an in-scope project of this table (gap 2).
    not_converted = {p["path"] for p in (model.get("scope") or {}).get("notConverted") or []}
    projects = [p for p in model["projects"] if p.get("format") and p["path"] not in not_converted]
    references = model.get("assembly_references") or []
    out = ["", ASSEMBLY_HEADING, ""]
    if projects:
        where = format_transitions(model)
        out += ["The projects in scope, as their project files declare them. An old-style project is converted to the SDK "
                "style before it can target the new framework; packages.config is not restored there. A work item that "
                "needs the SDK-style project file (a package bump or replacement, a retarget) runs on each project after "
                "the work item named here.", "",
                "| Project | Format | packages.config | Becomes SDK-style in |", "|---|---|---|---|"]
        out += [f"| `{_md(p['path'])}` | {p['format']} | {'yes' if p.get('packages_config') else 'no'} | "
                + (f"`{where[p['path']]}` |" if p["path"] in where else
                   "no work item: it stays old-style |" if p["format"] == "old-style" else "- |")
                for p in projects[:MAX_LIST]]
        out.append("")
    if not references:
        out.append("No in-scope project references an assembly by path that a declared package does not stand for.")
        return out
    out += ["References to a DLL (a HintPath, or the GAC) that no declared package stands for. No package assessment sees "
            "them, so each is judged here:", "",
            "| Project | Assembly | Version | Where | File exists | Verdict |", "|---|---|---|---|---|---|"]
    for a in references[:MAX_LIST]:
        where = a["kind"] + (f": `{_md(a['path'])}`" if a.get("path") else "")
        verdict = ASSEMBLY_VERDICT[a["verdict"]]
        if a["verdict"] == "package":
            look = a.get("lookup") or {}
            pkg = a["package"]
            verdict += (f" `{pkg['id']}`; {look['newest_supporting']} is the newest version known to support "
                        f"{model['engagement']['target_framework']}" if look.get("newest_supporting") else
                        f" `{pkg['id']}`; no version known to support {model['engagement']['target_framework']} yet: "
                        "check its support before declaring it")
        if a["verdict"] == "replaced":
            verdict += f" `{a['replaced_by']}`: that work item removes the reference and the code that uses it"
        if a["verdict"] == "fallback-only":
            verdict += (f" (`{a['package']['id']}` {a['package']['version']}): replace it with {a['replacement']}, as the "
                        "package replacement instruction says" if a.get("replacement") else
                        f" (`{a['package']['id']}` {a['package']['version']}): no replacement is known; the package "
                        "replacement instruction lists it to leave unchanged until a person chooses one")
        if a.get("why") and a["verdict"] not in ("package", "replaced", "fallback-only"):
            verdict += f" ({a['why']})"
        exists = "-" if a.get("exists") is None else "yes" if a["exists"] else "no"
        out.append(f"| `{_md(a['project'])}` | {_md(a['name'])} | {_md(a.get('version') or '-')} | {_md(where)} | "
                   f"{exists} | {_md(verdict)} |")
    if len(references) > MAX_LIST:
        out.append(f"| ... and {len(references) - MAX_LIST} more | | | | | |")
    return out


def decision_sheet(model: dict) -> str:
    eng = model["engagement"]
    out = ["# Decision sheet", "", _generated_note(model), "",
           "The answers to give at the upgrade tool's upgrade-options stage, and the approach for each change. "
           "**Default** means nobody has chosen: the default approach is used and marked as such.", "",
           f"Target: {eng['target_framework']} on {eng['target_platform'] or 'an unrecorded platform'}; "
           f"approach: {eng['posture']}.", "", "## Upgrade options", "",
           "| Question | Answer | Source | Status |", "|---|---|---|---|"]
    for o in upgrade_options(model):
        status = "no instruction yet" if o.get("missing") else _status(not o["presumptive"])
        out.append(f"| {_md(o['question'])} | {_md(o['answer'])} | {_md(o['source'])} | {status} |")
    out += ["", "## Changes", "", "| Change | Approach | Status | Other approaches |", "|---|---|---|---|"]
    for item in model["items"]:
        res = item["resolution"]
        out.append(f"| {_md(item['name'])} | {_md(res['name'] if res else 'none defined')} | {_status(item['decided'])} | "
                   f"{_md(', '.join(a['name'] for a in item['alternatives']))} |")
    out += library_section(model)
    warnings = plan_warnings(model)
    if warnings:
        out += ["", "## Warnings", "", "Choices that cannot work together. The conversion follows each instruction as "
                "written; a person resolves these before it is run.", ""]
        out += [f"- {_md(w)}" for w in warnings]
    out += ["", "## Ordering", "",
            "The work items in the order to apply them: by phase, and within a phase each project's referenced projects "
            "first. Items in one step are one task and one commit.", ""]
    plan = work_items(model)
    step = 0
    for w in plan:
        if not w["together_with"]:
            step += 1
            said = (f"phase {w['phase']}, {PHASES[w['phase']].lower()}" if w.get("phase_set", True)
                    else f"phase not set: placed with phase {w['phase']}")
            out.append(f"{step}. `{w['name']}`: {_md(w['title'])} ({said})")
        else:
            out.append(f"   with `{w['name']}`: {_md(w['title'])}, in the same task and commit")
    if not plan:
        out.append("- No work item.")
    moved = reorder_outcomes(model)
    if moved:
        from app.engine.inputs import reorder

        out += ["", "### Changes to this order from the review", "",
                "A review of this preparation proposed these moves. Each was checked against the order's fixed rules "
                "(the project format first; a framework-only removal before its project's bridge or retarget; "
                "referenced projects first; the catalog's ordering rules). The order above includes the accepted ones; "
                "a rejected one names the rule it would break.", ""]
        out += [f"- {_md(reorder.describe(o))}" for o in moved]
    from app.engine.inputs import amend

    out += amend.sheet_lines(model)

    out += ["", "## To supply before deployment", "",
            "Values a default approach needs that nobody has supplied. The conversion references each by name and "
            "never contains a value; a person supplies them in the deployment (ConfigMap, environment or Secret).", ""]
    params = deployment_parameters(model)
    if params:
        out += ["| Name | Kind | What | For | Where |", "|---|---|---|---|---|"]
        for p in params:
            out.append(f"| `{p['name']}` | {p['kind']} | {_md(p['what'])} | {_md(', '.join(p['changes']))} | "
                       f"{_md(', '.join(p['places']) or 'the application')} |")
    else:
        out.append("None.")
    out += scope_listing(model, "## Conversion scope")
    out += not_converted_lines(model)
    out += ["", "## Unresolved", "",
            "Places where the approach cannot apply. They are left unchanged by the conversion and need a decision "
            "afterwards.", ""]
    left = unresolved(model)
    if left:
        out += ["| Change | Place | Value | Why |", "|---|---|---|---|"]
        for u in left:
            out.append(f"| {_md(u['change'])} | `{_md(u['place'])}` | {_md(u['value'])} | {_md(u['why'])} |")
    else:
        out.append("None.")
    out.append("")
    return "\n".join(out)


LIBRARY_ITEM = "fx47-class-library"
BRIDGE = "netstandard20-bridge"
EF_CORE = "rewrite-to-ef-core"


def library_section(model: dict) -> list[str]:
    """1c (2026-11-26): each .NET Framework class library's recommended approach, from its consumers, and why
    (collect.class_library_recommendations). Without a recorded decision the conversion follows it; a recorded
    decision is never overridden, and the recommendation is shown beside it."""
    libraries = model.get("class_libraries") or []
    item = next((i for i in model["items"] if i["id"] == LIBRARY_ITEM), None)
    if not libraries or item is None or item["resolution"] is None:
        return []
    names = {item["resolution"]["id"]: item["resolution"]["name"]}
    names.update({a["id"]: a["name"] for a in item["alternatives"]})
    chosen = item["resolution"]["id"]
    if item["decided"]:
        said = f"Decided: {item['resolution']['name']}. The recommendation does not override a recorded decision."
    elif item.get("recommended"):
        said = (f"No decision recorded: the conversion follows the recommendation, {item['resolution']['name']}, for "
                "every library (the bridge when any library needs it: every consumer builds against it).")
    else:
        said = (f"No decision recorded: {item['resolution']['name']}, the default, which the recommendation agrees with "
                "for the libraries together (the bridge when any library needs it: every consumer builds against it).")
    out = ["", "## Class libraries: bridge or direct retarget", "", said, "",
           "| Library | Recommended | Why | Applied |", "|---|---|---|---|"]
    for lib in libraries[:MAX_LIST]:
        applied = names.get(chosen, chosen) + ("" if lib["recommended"] == chosen else " (differs from the recommendation)")
        recommended = names.get(lib["recommended"], lib["recommended"])
        if lib["recommended"] == BRIDGE and lib.get("blockers"):
            recommended += f", once {len(lib['blockers'])} blocker(s) below are decided"
        out.append(f"| `{_md(lib['project'])}` | {_md(recommended)} | {_md(lib['reason'])} | {_md(applied)} |")
    blocked = [lib for lib in libraries if lib.get("blockers") and BRIDGE in (lib["recommended"], chosen)]
    if blocked:
        out += ["", "### What blocks netstandard2.0", "",
                "A library on the bridge builds for netstandard2.0. Each of these stays in the library after the work "
                "items, so it cannot build for netstandard2.0 until a person decides how to resolve it: replace or remove "
                "it, keep the library on .NET Framework, or retarget the library directly and keep its .NET Framework "
                "consumers on a copy. Decide each before the bridge's work item; the conversion reports any left as a "
                "compile error and never stubs it out.", "",
                "| Library | Blocker | What | Where |", "|---|---|---|---|"]
        for lib in blocked[:MAX_LIST]:
            for b in lib["blockers"]:
                out.append(f"| `{_md(lib['project'])}` | {_md(b['kind'])} | {_md(b['what'])} | `{_md(b['where'])}` |")
    return out


def bridge_blocked(model: dict) -> list[str]:
    """`library: blocker` for each library on the bridge (chosen or recommended) that cannot build for netstandard2.0
    as the conversion leaves it (collect.bridge_blockers). The decision sheet lists them; preparation's warnings do not
    repeat them: each one's cause is already there as a change with no instruction or a decision to make first."""
    item = next((i for i in model["items"] if i["id"] == LIBRARY_ITEM), None)
    chosen = ((item or {}).get("resolution") or {}).get("id")
    return [f"`{lib['project']}`: {b['kind']}: {b['what']} (`{b['where']}`)"
            for lib in model.get("class_libraries") or [] if BRIDGE in (lib["recommended"], chosen)
            for b in lib.get("blockers") or []]


def plan_warnings(model: dict) -> list[str]:
    """1b (2026-11-26): choices that cannot work together, for the decision sheet and preparation's warnings. LINQ to SQL
    rewritten to EF Core in a library on the bridge: current EF Core does not build for .NET Framework or .NET Standard
    2.0, so the rewrite needs the library retargeted to the target framework with all its consumers."""
    by_id = {i["id"]: i for i in model["items"]}
    library, linq = by_id.get(LIBRARY_ITEM), by_id.get("linq-to-sql-usage")
    if not library or not linq or (library["resolution"] or {}).get("id") != BRIDGE \
            or (linq["resolution"] or {}).get("id") != EF_CORE:
        return []
    bridged = {o["project"] for o in library["occurrences"]}
    both = sorted(bridged & {o["project"] for o in linq["occurrences"]})
    if not both:
        return []
    return [f"{linq['name']}: {linq['resolution']['name']} is chosen for {len(both)} class librar"
            f"{'y' if len(both) == 1 else 'ies'} on the bridge ({', '.join(both[:5])}{', ...' if len(both) > 5 else ''}). "
            "Current EF Core does not build for .NET Framework or .NET Standard 2.0: retarget each such library to the "
            "target framework with all its consumers (the direct retarget), or choose the ADO.NET or Dapper rewrite, "
            "which builds for both. Until then its instruction leaves the LINQ to SQL code unchanged."]


def _built(model: dict) -> str:
    """The solution a conversion that leaves projects out builds and tests, its own, as text: "`in-scope.sln`", or
    ""."""
    built = (model.get("scope") or {}).get("build")
    return f"`{built}`" if built else ""


def scope_decided(scope: dict) -> str:
    """Who left the projects out, when and why, in one sentence."""
    who = scope.get("decidedBy")
    when = (scope.get("decidedAt") or "")[:10]
    said = "Left out" + (f" by {who}" if who else "") + (f" on {when}" if when else "") + "."
    reason = (scope.get("reason") or "").strip()
    return said + (f" Reason: {reason.rstrip('.')}." if reason else " No reason was given.")


def listed_out(model: dict) -> list[dict]:
    """The projects outside the scope as the inputs count and list them: every one left out, less those this track does
    not convert, which are counted and listed apart (not_converted_lines) even when the scope excludes them too (review
    finding 9, 2026-12-03). Each excluded project still has its OUT-OF-SCOPE.md and every protection."""
    scope = model.get("scope") or {}
    apart = {p["path"] for p in scope.get("notConverted") or []}
    return [p for p in scope.get("excluded") or [] if p["path"] not in apart]


def scope_listing(model: dict, heading: str) -> list[str]:
    """The projects outside the scope, by name and path, with who left them out, when and why: lines for the
    decision sheet (and the runbooks). [] when every project is in scope."""
    scope = model.get("scope") or {}
    listed = listed_out(model)
    if not listed:
        return []
    out = ["", heading, "",
           f"{len(listed)} project(s) are outside this conversion's scope: never changed, retargeted or fixed. "
           f"Build and test only {_built(model) or 'the conversion' + chr(39) + 's own solution'}.", "",
           scope_decided(scope), "", "| Project | Path |", "|---|---|"]
    out += [f"| {_md(p.get('name') or Path(p['path']).stem)} | `{_md(p['path'])}` |" for p in listed[:MAX_LIST]]
    if len(listed) > MAX_LIST:
        out.append(f"| ... and {len(listed) - MAX_LIST} more | each with its `OUT-OF-SCOPE.md` |")
    return out


def not_converted_lines(model: dict, heading: str = "## Not converted by this track") -> list[str]:
    """The projects this track does not convert (an SSIS .dtproj, any project that is not a .csproj or .vbproj), by
    path: never in in-scope.sln, never changed by the conversion. [] when there are none. The same list for both
    engines' instructions and the runbook."""
    listed = (model.get("scope") or {}).get("notConverted") or []
    if not listed:
        return []
    out = ["", heading, "",
           f"{len(listed)} project(s) are not .NET projects this conversion converts (an SSIS package project, a database "
           f"project, or another project that is not a .csproj or .vbproj). They are not in {_built(model) or 'the solution'}, "
           "and are not converted by this track: leave each exactly as it is.", "", "| Project | Path |", "|---|---|"]
    out += [f"| {_md(p.get('name') or Path(p['path']).stem)} | `{_md(p['path'])}` |" for p in listed[:MAX_LIST]]
    if len(listed) > MAX_LIST:
        out.append(f"| ... and {len(listed) - MAX_LIST} more | |")
    return out


def scope_section(model: dict) -> str:
    """The instructions' section for a conversion that leaves projects out (Part O), and the projects not converted by
    this track, or "": where the agent reads first, not only in the OUT-OF-SCOPE.md files it may never open."""
    scope = model.get("scope") or {}
    not_converted = not_converted_lines(model)
    listed = listed_out(model)
    if not listed:
        return ("\n".join(not_converted) + "\n") if not_converted else ""
    c = commands(model)
    out = ["", "## Conversion scope", "",
           f"This conversion covers only some of this repository's projects. Build and test only {_built(model)} "
           f"(`{c['build']}`, `{c['test']}`), never the repository's other solutions: it lists exactly the projects in "
           "scope, wherever they live, each once. Do not add a project outside the scope to it. A new test project "
           "for in-scope code is not outside the scope: create it beside the project it tests and add it to "
           f"{_built(model)}.",
           "", "**Never change, retarget or fix a project outside the scope**, not even to make a build or a test pass: "
           "not its code, its project file, its packages or its tests. Each one has an `OUT-OF-SCOPE.md` in its folder "
           "and is left exactly as it is; it is not part of the converted build. If a change seems to need one of them, "
           "stop and say so, naming the project and why: this is the one case where you stop instead of deciding.",
           "", scope_decided(scope), "", "| Project | Path |", "|---|---|"]
    out += [f"| {_md(p.get('name') or Path(p['path']).stem)} | `{_md(p['path'])}` |" for p in listed[:MAX_LIST]]
    if len(listed) > MAX_LIST:
        out.append(f"| ... and {len(listed) - MAX_LIST} more | each with its `OUT-OF-SCOPE.md` |")
    return "\n".join(out + not_converted) + "\n"


DESIGN_HEADING = "## Design questions before converting"


def design_items(model: dict) -> list[dict]:
    """The work items whose chosen resolution changes the design (its catalog resolution's confirm_design), in work item
    order: [{name, title}]."""
    return [{"name": w["name"], "title": w["title"]} for w in work_items(model)
            if (w["item"]["resolution"] or {}).get("confirm_design")]


def design_items_in(instructions: str) -> list[str]:
    """The work items an instructions file's "Design questions before converting" section lists, by name; [] when it
    has none. Read by the runbook and the verifier from the inputs on the branch, for either engine's instructions."""
    _, found, rest = instructions.replace("\r\n", "\n").partition(DESIGN_HEADING + "\n")
    if not found:
        return []
    section = rest.split("\n## ", 1)[0]
    return re.findall(r"^- `([^`]+)`: ", section, re.MULTILINE)


def design_section(model: dict) -> str:
    """The instructions' rule for the work items that change the design, and their list, or "" when there is none. The
    rule only: the questions are the engine's to choose, from the code and the work item; none is written here. The
    same for every engine (Claude Code's instructions carry it through the mechanics table)."""
    flagged = design_items(model)
    if not flagged:
        return ""
    from app.engine import paths

    out = ["", DESIGN_HEADING, "",
           "These work items change the design or the architecture, not only the code. How to implement them is "
           "confirmed with the developer first:", ""]
    out += [f"- `{w['name']}`: {_md(w['title'])}" for w in flagged]
    out += ["",
            "- At the start of the conversion, **before changing any code**, ask the developer 3 to 5 questions for each "
            "work item above, all of them in one message: one round for every work item. This is the one time you stop "
            "for a decision.",
            "- Choose the questions yourself, from the code and the work item: how to implement the change (for example "
            "logging, exposing an API description, input validation). Each question names the default you will use if "
            "the developer does not choose. Do not ask about anything these instructions, a work item or the decision "
            "sheet already decide" + (", nor about anything this engagement's conventions decide (\"This engagement's "
                                      "conventions\" above)." if _conventions(model) else "."),
            "- \"Use the defaults\" is an answer: it accepts every default. Then work through every work item without "
            "stopping again for these questions.",
            f"- Record every question, its default and the answer in `{paths.DESIGN_DECISIONS}` at the repository's root: "
            "a section for each work item, headed by its name (`## <work item name>`), holding a table "
            "`| Question | Default | Answer |` with one row per question. Commit it with the first work item."]
    return "\n".join(out) + "\n"


CONVENTIONS_HEADING = "## This engagement's conventions"


def _conventions(model: dict) -> str:
    return ((model.get("engagement") or {}).get("conventions") or "").strip()


def conventions_section(model: dict) -> str:
    """The engagement's conventions (logging, naming, error format and the like), in the top-level instructions of every
    conversion of its repositories, for both engines; "" when it has none."""
    text = _conventions(model)
    if not text:
        return ""
    return "\n".join(["", CONVENTIONS_HEADING, "",
                      "Follow these conventions in every change of this conversion, in every work item. They are this "
                      "engagement's decisions: do not ask about them, and do not depart from them unless a work item's "
                      "\"For this engagement\" note says otherwise.", "", text]) + "\n"


def build_section(model: dict) -> str:
    """The instructions' build and test commands, the same for every engine."""
    c = commands(model)
    return "\n".join(["", "## Build and test", "",
                      f"- Build with `{c['build']}` and test with `{c['test']}`, from the repository's root. Run both "
                      "after each change and before reporting done; these are the build and the tests the result is "
                      "judged by.",
                      "- A new test project for in-scope code is created beside the project it tests and added to "
                      f"{_built(model) or 'the solution'}, so the build and the tests include it."]
                     + ([f"- {NO_TESTS}"] if no_tests(model) else [])) + "\n"


# Review finding 6 (2026-12-03): with every test project left out of the scope, `dotnet test in-scope.sln` tests nothing,
# and "every test that passed before still passes" holds for no test. Said plainly, in every engine's inputs.
NO_TESTS = ("**`in-scope.sln` holds no test project**: every test project of this repository is outside the conversion's "
            "scope. `dotnet test in-scope.sln` runs no test, no existing test checks this conversion, and \"every test "
            "that passed before still passes\" covers none. The characterization tests the work items ask for go in a "
            "new test project beside the project they test, added to `in-scope.sln`; report how many tests ran, even "
            "when it is none.")


def no_tests(model: dict) -> bool:
    """Whether the conversion's own solution holds no test project (only when the scope says which it holds)."""
    scope = model.get("scope") or {}
    return "tests" in scope and not scope["tests"]


def _applies(item: dict) -> bool:
    return item["resolution"] is not None and bool(item["resolution"].get("guidance")) and bool(plan_item(item)["apply"])


def places_left(item: dict) -> int:
    """How many places an item leaves unchanged, each file and line once (as the decision sheet's Unresolved lists them)."""
    return len({_site(o, ln) for o in plan_item(item)["unresolved"] for ln in o["lines"] or [None]})


def unplaced_items(model: dict) -> list[dict]:
    """The changes whose approach has an instruction but applies to none of their places, all of them left unchanged:
    no work item, said so in the addendum and in preparation's warnings, never dropped silently."""
    return [i for i in model["items"] if i["resolution"] is not None and i["resolution"].get("guidance")
            and i["occurrences"] and not _applies(i)]


# The phases of a conversion's plan (36-COPILOT-ENHANCED-CONVERSION "Phases"): every catalog resolution has one
# (item_resolutions.phase, seeded from seed/data/phases.yaml). A resolution with none counts as platform and deployment.
# Replacing framework-only dependencies comes before the libraries (2026-11-26): on one project, the work item that removes
# a framework-only API runs before that project's bridge or retarget, which cannot build while the API is still used.
PHASES = {
    1: "Project format",
    2: "Replace framework-only dependencies",
    3: "Libraries",
    4: "Retarget and host applications",
    5: "Platform and deployment",
    6: "Decisions a person still has to make",
}
DEFAULT_PHASE = 5

# Resolutions that are one task and one commit when both are chosen on the same project (2026-11-26): current EF Core
# runs only on the target framework, so LINQ to SQL is rewritten to it in the library's direct retarget.
TOGETHER = (("net10-class-library", "rewrite-to-ef-core"),)


# Review finding 3 (2026-12-03): each old-style project's format transition point is the work item that makes it
# SDK-style: the SDK-style conversion, or, for a classic ASP.NET web project (never one of its places), its move to
# ASP.NET Core, whose instruction makes the project file SDK-style "in this same task". A work item that needs the new
# format runs after that point on each of its projects; one that does not may run earlier, and no work item's
# Prerequisites claim a step that does not apply to its projects.
SDK_STYLE_ITEM = "legacy-project-format"
HOST_MOVES_TO_SDK = {"wcf-host-aspnetcore-web-host", "wcf-service-corewcf", "wcf-service-grpc-rewrite",
                     "wcf-service-rest-rewrite", "corewcf-basichttp", "rest-api-rewrite"}
# Changes that need the SDK-style project file: package bumps, replacements and PackageReference changes, and the
# retargets. Every other change may run before a project's transition point.
NEEDS_NEW_FORMAT = ("package-", "fx47-class-library", "target-framework-retarget")


def format_transitions(model: dict) -> dict[str, str]:
    """{old-style project in scope: the work item (skill name) that makes it SDK-style}, in the plan's order: the
    SDK-style conversion for its places, else the first move to ASP.NET Core on the project. A project in neither has no
    entry: it stays old-style."""
    old_style = {p["path"] for p in model.get("projects") or [] if p.get("format") == "old-style"}
    out: dict[str, str] = {}
    for w in work_items(model):
        item = w["item"]
        if item["id"] == SDK_STYLE_ITEM or item["resolution"]["id"] in HOST_MOVES_TO_SDK:
            for o in item["occurrences"]:
                if o.get("project") in old_style and (item["id"] == SDK_STYLE_ITEM or o["project"] not in out):
                    out[o["project"]] = w["name"]
    return out


def needs_new_format(item: dict) -> bool:
    return item["id"].startswith(NEEDS_NEW_FORMAT) and item["id"] != PACKAGES_CONFIG_ITEM


def phase_of(item: dict) -> int:
    phase = (item.get("resolution") or {}).get("phase")
    return phase if phase in PHASES else DEFAULT_PHASE


def phase_set(item: dict) -> bool:
    """Whether the catalog gives the chosen resolution a phase. One without is placed with DEFAULT_PHASE, and the plan,
    its Prerequisites and preparation's warning say "phase not set"."""
    return (item.get("resolution") or {}).get("phase") in PHASES


def _referenced(model: dict, projects: set[str]) -> set[str]:
    """Every project `projects` reference, directly or through others, not counting themselves."""
    graph = model.get("references") or {}
    seen: set[str] = set()
    todo = [t for p in projects for t in graph.get(p, [])]
    while todo:
        project = todo.pop()
        if project not in seen:
            seen.add(project)
            todo.extend(graph.get(project, []))
    return seen - projects


def work_items(model: dict) -> list[dict]:
    """The work items, one per change with an instruction, in the order to apply them: by phase (PHASES); within a phase,
    a work item on a project's referenced projects before the one on the project itself, then the ordering rules of
    the catalog's descriptions, then the model's order. Changes that run as one unit stay next to each other, and each
    after the first names it (`together_with`): one task and one commit. Each names the earlier work items it follows
    (`follows`: on the same project or on a project it references, or by an ordering rule). The review's accepted
    moves (`model["reorders"]`, app.engine.inputs.reorder) are applied last, the same for both engines.
    [{name, item, title, phase, together_with, follows}]"""
    if model.get("techStack"):
        from app.engine.inputs import stack
        return stack.work_items(model)
    return _plan(model)[0]


def reorder_outcomes(model: dict) -> list[dict]:
    """Every move the review proposed (`model["reorders"]`), accepted or rejected with the rule (reorder.apply); [] when
    it proposed none (and always for another tech stack, whose work items are not reordered)."""
    if model.get("techStack"):
        return []
    return _plan(model)[1]


def _plan(model: dict) -> tuple[list[dict], list[dict]]:
    items = [i for i in model["items"] if _applies(i)]
    ids = [i["id"] for i in items]
    by_id = {i["id"]: i for i in items}
    # One unit: each item's group is its first member in the model's order.
    group = {i: i for i in ids}
    def lead(i):
        while group[i] != i:
            i = group[i]
        return i
    def join(a, b):
        a, b = lead(a), lead(b)
        if a != b:
            first, second = sorted((a, b), key=ids.index)
            group[second] = first
    for i in items:
        for rule in i["ordering"]:
            if rule["relation"] == "together" and rule["item"] in group and rule["item"] != i["id"]:
                join(i["id"], rule["item"])
    for first, second in TOGETHER:
        a = next((i for i in items if i["resolution"]["id"] == first), None)
        b = next((i for i in items if i["resolution"]["id"] == second), None)
        if a and b and {o["project"] for o in a["occurrences"]} & {o["project"] for o in b["occurrences"]}:
            join(a["id"], b["id"])
    groups = [g for g in ids if lead(g) == g]
    members = {g: [i for i in ids if lead(i) == g] for g in groups}
    phase = {g: min(phase_of(by_id[i]) for i in members[g]) for g in groups}
    projects = {g: {o["project"] for i in members[g] for o in by_id[i]["occurrences"] if o.get("project")} for g in groups}
    below = {g: _referenced(model, projects[g]) for g in groups}
    ruled: dict[str, set] = {g: set() for g in groups}           # group -> the groups an ordering rule puts before it
    first = {lead(i["id"]) for i in items if any(rule["relation"] == "first" for rule in i["ordering"])}
    for i in items:
        for rule in i["ordering"]:
            other = rule["item"]
            if other not in group or lead(other) == lead(i["id"]):
                continue
            if rule["relation"] == "before":
                ruled[lead(other)].add(lead(i["id"]))
            elif rule["relation"] == "after":
                ruled[lead(i["id"])].add(lead(other))
    # The format transition point of each old-style project (SDK_STYLE_ITEM, HOST_MOVES_TO_SDK), and the groups that
    # need the new format moved after the transition points of their projects, into a later phase if need be.
    old_style = {p["path"] for p in model.get("projects") or [] if p.get("format") == "old-style"}
    transition: dict[str, str] = {}
    # In the order the plan gives them within a phase: a group an ordering rule runs first comes first.
    for g in sorted(groups, key=lambda g: (phase[g], g not in first, ids.index(g))):
        converts = any(by_id[i]["id"] == SDK_STYLE_ITEM for i in members[g])
        moves = any(by_id[i]["resolution"]["id"] in HOST_MOVES_TO_SDK for i in members[g])
        for project in projects[g] & old_style:
            if converts or (moves and project not in transition):
                transition[project] = g
    moved: dict[str, dict] = {}
    for g in groups:
        if not any(needs_new_format(by_id[i]) for i in members[g]):
            continue
        late = {project: transition[project] for project in projects[g] & old_style
                if project in transition and transition[project] != g and phase[transition[project]] > phase[g]}
        if late:
            moved[g] = {"from": phase[g], "because": late}
            phase[g] = max(phase[t] for t in late.values())
            ruled[g] |= set(late.values())
    after: dict[str, set] = {g: set() for g in groups}            # within its phase, the groups that must come before
    for g in groups:
        for h in groups:
            if h == g or phase[h] != phase[g]:
                continue
            graph = bool(projects[h] & below[g]) and not (projects[g] & below[h])
            # An ordering rule wins over the reference order: a package bump moved after a web project's host move
            # (review finding 3) follows it even though it changes a library the web project references.
            if h in ruled[g] or (h in first and g not in first) or (graph and g not in ruled[h]):
                after[g].add(h)
    ordered: list[str] = []
    for p in sorted(set(phase.values())):
        todo = [g for g in groups if phase[g] == p]
        placed: set[str] = set()
        while todo:
            ready = [g for g in todo if after[g] <= placed]
            nxt = ready[0] if ready else todo[0]                  # a cycle: keep the model's order
            ordered.append(nxt)
            placed.add(nxt)
            todo.remove(nxt)
    outcomes: list[dict] = []
    if model.get("reorders"):
        from app.engine.inputs import reorder

        named = {skill_name(by_id[i]["resolution"]["id"]): lead(i) for i in ids}
        ordered, outcomes = reorder.apply(ordered, model["reorders"], {
            "group": named, "phase": phase, "projects": projects, "below": below, "ruled": ruled, "first": first})

    out, seen = [], []
    for g in ordered:
        for i in members[g]:
            item = by_id[i]
            name = skill_name(item["resolution"]["id"])
            title = f"{item['resolution']['name']} ({item['name']})"
            follows = []
            for h, h_name, h_title in seen:
                if h == g:
                    continue
                converted = sorted(p for p in projects[g] if transition.get(p) == h)
                if converted and any(needs_new_format(by_id[x]) for x in members[g]):
                    why = (f"it makes {', '.join(f'`{p}`' for p in converted)} SDK-style, which this change needs "
                           "there")
                elif (h in ruled[g] or (h in first and g not in first)) and projects[h] & projects[g]:
                    # A rule binds two work items only where they change the same project: the SDK-style conversion
                    # is no prerequisite on a project it does not convert (review finding 3).
                    why = "an ordering rule puts it first"
                elif projects[h] & projects[g]:
                    why = "it changes the same project first"
                elif projects[h] & below[g]:
                    why = "it changes a project this one references"
                else:
                    continue
                follows.append({"name": h_name, "title": h_title, "why": why})
            out.append({"name": name, "item": item, "title": title, "phase": phase[g], "phase_set": phase_set(item),
                        "moved": None if g not in moved else {
                            "from": moved[g]["from"],
                            "because": [(p, skill_name(by_id[t]["resolution"]["id"]))
                                        for p, t in sorted(moved[g]["because"].items())]},
                        "together_with": None if i == g else skill_name(by_id[g]["resolution"]["id"]),
                        "follows": follows})
        seen += [(g, skill_name(by_id[i]["resolution"]["id"]), f"{by_id[i]['resolution']['name']} ({by_id[i]['name']})")
                 for i in members[g]]
    return out, outcomes


REVIEW_DESCRIPTION = ("Review this prepared conversion before it is run: read its inputs and the in-scope code, and "
                      "write proposed reorders of the work items, amendments agreed with the developer and findings, "
                      "with evidence, to one output file. Use only when the developer asks for the review; never while "
                      "converting.")


def review_skill(engine: str) -> str:
    """The review skill (36-COPILOT-ENHANCED-CONVERSION "Stages before the conversion"), the same text for both engines:
    it reviews both engines' inputs, so nothing in it is one engine's. Only the frontmatter is each engine's own form."""
    import json
    import string

    from app.engine import stages

    body = string.Template((TEMPLATES / "review" / f"{paths.REVIEW_SKILL}.md").read_text(encoding="utf-8")).substitute(
        marker=stages.marker_path(stages.REVIEW), output=stages.REVIEW_OUTPUT)
    if engines.check(engine) == engines.CLAUDE:
        head = ["---", f"name: {paths.REVIEW_SKILL}", f"description: {json.dumps(REVIEW_DESCRIPTION)}", "---"]
    else:
        head = ["---", f"name: {paths.REVIEW_SKILL}", "description: >", f"  {REVIEW_DESCRIPTION}", "metadata:",
                "  discovery: lazy", "  traits: .NET | CSharp", "---"]
    return "\n".join(head) + "\n\n" + body


def render(model: dict, engine: str = engines.COPILOT) -> dict[str, str]:
    """{repository-relative path: text} for every generated input of `engine` except the manifest."""
    if model.get("techStack"):
        from app.engine.inputs import stack
        files = stack.render(model)
    else:
        files = _copilot(model)
    if engines.check(engine) == engines.CLAUDE:
        from app.engine.inputs import claude
        return claude.render(model, files, work_items(model))
    return files


def _copilot(model: dict) -> dict[str, str]:
    """The .NET model's GitHub Copilot inputs. A model with `techStack` set is rendered by stack.render instead."""
    files: dict[str, str] = {}
    by_id = {i["id"]: i for i in model["items"]}
    present = set(by_id)
    plan = {w["item"]["id"]: w for w in work_items(model)}
    for item in model["items"]:
        if not _applies(item):
            continue                # nothing to apply: listed as unresolved in the decision sheet
        files[f"{paths.UPGRADE_SKILLS_DIR}/{skill_name(item['resolution']['id'])}.md"] = _instruction(
            model, item, present, by_id, plan.get(item["id"]))
        every = item_places_file(model, item)
        if every:
            files[places_path(skill_name(item["resolution"]["id"]))] = every
    for template in sorted((TEMPLATES / "skills").glob("*.md")):
        files[f"{paths.SKILLS_DIR}/{template.name}"] = template.read_text(encoding="utf-8")
    # The review is .NET's; another tech stack's model never reaches here (render routes it to stack.render).
    files[f"{paths.SKILLS_DIR}/{paths.REVIEW_SKILL}.md"] = review_skill(engines.COPILOT)
    instructions = (TEMPLATES / "copilot-instructions.md").read_text(encoding="utf-8")
    # Before the attribution at the end: sections of this repository's rules, like the others.
    head, mark, tail = instructions.partition("\n---\n")
    instructions = (head.rstrip("\n") + "\n" + build_section(model) + conventions_section(model) + design_section(model)
                    + scope_section(model) + mark + tail)
    files[paths.COPILOT_INSTRUCTIONS] = instructions
    files[f"{paths.PLATFORM_INPUTS_DIR}/assessment-addendum.md"] = addendum(model)
    files[f"{paths.PLATFORM_INPUTS_DIR}/decision-sheet.md"] = decision_sheet(model)
    return {k: v.replace("\r\n", "\n") for k, v in sorted(files.items())}
