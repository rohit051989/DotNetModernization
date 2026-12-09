"""The LLM step of hardcoded path analysis (docs/38-PATH-CLASSIFICATION.md Part F): the LLM decides each path's
category, from the code itself. The rules (app.paths.detect, app.paths.usage) find every path and where it is used;
the LLM reads the code at those locations, follows it as far as it needs, and maps the path to one category of
path_categories.json. It also writes its finding, explanation and recommended action. The recommendation and status
then come from the category (app.paths.validate). It also recommends a target decision (one of the decision item's
resolutions, app.paths.decisions) with its reason: a recommendation only, shown beside the engagement's decision,
which a person chooses. Until this step runs, a path is PENDING ("Not categorised yet").

The platform never calls an LLM itself (no API key, nothing that can hang a workflow step): a person runs GitHub Copilot
(VS Code, Agent mode) or Claude Code on a prepared pack, the agent writes answers.json, and the platform reads it.

    prepare(db, repository, force=True), called by the step path-category-llm on every scan (never failing it):
        copies the repository's code to RUNS_DIR/hardcoded-path-testing/<repository>/<code folder>/ (the run folder
        from .env; the client's repository is never touched) and writes the pack into that copy, for the paths
        waiting: the skill where each engine looks for it, and .hardcoded-paths/ (evidence, prompt, runbooks; the
        agent's answers.json). The agent opens only that copied code folder; the prompt names no absolute path.
        The pack has an id (packId, from the paths it asks about); answers to another pack are refused, so an answer
        never lands on paths that changed since its prompt. A runbook per engine the engagement allows
        (RUNBOOK-github-copilot.md, RUNBOOK-claude-code.md), and the skill where each engine looks for it.

    import_answers(db, repository, answers.json): the strict check below, then records the answers and who gave them
        (engine, model, time) in usage.json.

The command line does the same by hand:

    python -m app.paths.llm export --repository <id> --out <folder>
        Writes evidence.json (every path: its code location, file and line, and where the code uses it; a few code
        lines as a hint), the skill (.github/skills/hardcoded-path-category/SKILL.md, built from
        path_categories.json), PROMPT.txt and usage.json with the estimated input tokens. Refused unless the
        engagement's engine allowlist names github-copilot.

    python -m app.paths.llm import --repository <id> --answers <folder>/answers.json
        Checks Copilot's answer and records it: JSON only, exactly one answer per path asked about, matched by file
        and path, each category one of path_categories.json's. Refuses and records nothing if any answer is wrong.
        Adds the estimated output tokens to usage.json. Kept across rescans for a path still there.

Token usage (usage.json): an estimate, 4 characters to a token, of what the export hands Copilot (evidence, skill,
prompt and the files at the code locations) and of its answer. Files Copilot opens beyond those are not counted:
the person adds GitHub's premium requests and VS Code's Agent Debug Logs session tokens to the same file.
"""
import argparse
import datetime
import hashlib
import json
import sys
from pathlib import Path

from sqlalchemy.orm import Session

from app import models
from app.engine import boundary
from app.paths import decisions, types, validate

SKILL_NAME = "hardcoded-path-category"
ANSWERS = "answers.json"
WORK_DIR = "hardcoded-path-testing"   # under RUNS_DIR: one folder per repository, holding the copy of its code
PACK_DIR = ".hardcoded-paths"         # in the copy: the evidence, prompt, runbooks and the agent's answers
SOURCE = "source.json"                # in the pack folder: which repository the copy was taken from, and when
COPY_IGNORED = (".git", ".vs", "bin", "obj", "node_modules", "packages", "TestResults")
# The engines a person may run the pack with, and where each looks for a skill.
ENGINES = {"github-copilot": "GitHub Copilot", "claude-code": "Claude Code"}
SKILL_FOLDERS = {"github-copilot": (".github", "skills"), "claude-code": (".claude", "skills")}
HEADER = {"packId", "engine", "model"}
LAST_CHECK = "last-check.json"      # the last answers file checked: its hash, accepted or not, and the message
TARGET = ".NET 10, running on Linux in Docker containers"
FIELDS = {"path", "file", "category", "categoryReason", "actualUsage", "finding", "explanation", "recommendedAction",
          "recommendedTargetDecision", "targetDecisionReason"}
LIMITS = {"categoryReason": 300, "actualUsage": 200, "finding": 200, "explanation": 1000, "recommendedAction": 600,
          "targetDecisionReason": 300}
CODE_RADIUS = 2          # hint lines before and after the declaration and each use
MAX_USES = 6             # use locations sent per path
MAX_LINE = 200
CHARS_PER_TOKEN = 4


class Refused(Exception):
    pass


class NotCopied(Exception):
    """The repository's code could not be copied to the run folder: the pack is not prepared."""


def _norm_path(value) -> str:
    return str(value or "").strip().replace("/", "\\").rstrip("\\").lower()


def _same_file(answer, evidence: str) -> bool:
    a, e = str(answer or "").replace("\\", "/").lower().strip("/"), evidence.lower()
    return a == e or e.endswith("/" + a) or a.endswith("/" + e)


def _tokens(chars: int) -> int:
    return (chars + CHARS_PER_TOKEN - 1) // CHARS_PER_TOKEN


def all_paths(db: Session, repository_id) -> list[models.HardcodedPath]:
    return (db.query(models.HardcodedPath).filter_by(repository_id=repository_id)
            .order_by(models.HardcodedPath.file_path, models.HardcodedPath.line, models.HardcodedPath.original_value)
            .all())


def work_folder(repository: models.Repository) -> Path:
    """RUNS_DIR/hardcoded-path-testing/<repository>/: the run folder from .env (RUNS_DIR), never the client's
    repository (38-PATH-CLASSIFICATION.md Part F; 2 Dec review)."""
    from app.config import settings
    return settings.runs_path / WORK_DIR / repository.slug


def code_name(repository: models.Repository) -> str:
    """The copy's folder name: the repository's own folder name, else its slug."""
    return Path(repository.local_path).name if repository.local_path else repository.slug


def folder(repository: models.Repository) -> Path:
    """Where the pack and the answers live: .hardcoded-paths/ inside the copy of the repository's code, so the agent
    opens one folder, the copied code, and writes its answers there."""
    return work_folder(repository) / code_name(repository) / PACK_DIR


def copied_root(out: Path) -> Path | None:
    """The copy of the code a pack folder sits in (the folder the agent opens), or None for a pack written elsewhere
    (the command line's export)."""
    return out.parent if (out / SOURCE).is_file() else None


def _remove_tree(path: Path) -> None:
    import os
    import shutil
    import stat

    def writable(function, name, *_):              # a read-only file (git objects, packages) is made writable first
        os.chmod(name, stat.S_IWRITE)
        function(name)
    try:
        shutil.rmtree(path, onexc=writable)
    except TypeError:                              # Python before 3.12
        shutil.rmtree(path, onerror=writable)


def copy_code(repository: models.Repository) -> Path:
    """A fresh copy of the repository's code in its work folder (every scan asks again from scratch), without build
    output and version control (COPY_IGNORED). Returns the copy's root. Only the platform's own copy is ever
    replaced: a folder there that is not one (no source.json) is refused, as is a source that is not a folder."""
    import shutil
    from app.config import settings

    source = Path(repository.local_path) if repository.local_path else None
    if source is None or not source.is_dir():
        raise NotCopied(f"The repository's folder {source} is not on this machine: the code cannot be copied.")
    root = folder(repository).parent
    runs = (settings.runs_path / WORK_DIR).resolve()
    if not root.resolve().is_relative_to(runs) or root.resolve() == source.resolve():
        raise NotCopied(f"{root} is not inside the run folder {runs}: the copy is made only there.")
    if root.exists():
        if not (root / PACK_DIR / SOURCE).is_file():
            raise NotCopied(f"{root} exists and is not the platform's copy: move it, then rescan.")
        _remove_tree(root)
    shutil.copytree(source, root, ignore=shutil.ignore_patterns(*COPY_IGNORED))
    (root / PACK_DIR).mkdir(parents=True, exist_ok=True)
    (root / PACK_DIR / SOURCE).write_text(json.dumps(
        {"repository": repository.name, "copiedFrom": str(source), "copiedAt": _now().isoformat(),
         "leftOut": list(COPY_IGNORED)}, indent=2) + "\n", encoding="utf-8")
    return root


def waiting(db: Session, repository_id) -> list[list[models.HardcodedPath]]:
    """The paths to ask about: used in the code (the only ones shown) and not answered by the LLM yet."""
    return grouped([r for r in all_paths(db, repository_id) if r.method != "llm" and r.uses])


def pack_id(groups: list[list[models.HardcodedPath]]) -> str:
    """The pack's id, from the paths it asks about: the same paths give the same id."""
    text = "\n".join(f"{g[0].file_path}\t{g[0].original_value}" for g in groups)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:12]


def allowed_engines(engagement: models.Engagement, organisation: str | None = None) -> list[str]:
    return [e for e in ENGINES if boundary.is_allowed(engagement, e, organisation)]


def grouped(rows: list[models.HardcodedPath]) -> list[list[models.HardcodedPath]]:
    """One group per file and path: the same path written twice in one file is asked about once."""
    groups: dict[tuple[str, str], list[models.HardcodedPath]] = {}
    for r in rows:
        groups.setdefault((r.file_path, r.original_value), []).append(r)
    return list(groups.values())


class _Code:
    """The repository's files, read once: the hint lines around a line, and each file's size for the estimate."""

    def __init__(self, root: Path | None):
        self.root, self.files = root, {}

    def text(self, file: str) -> list[str]:
        if self.root is None:
            return []
        if file not in self.files:
            try:
                self.files[file] = (self.root / file).read_text(encoding="utf-8-sig", errors="replace").splitlines()
            except OSError:
                self.files[file] = []
        return self.files[file]

    def lines(self, file: str, line: int | None) -> list[str]:
        text = self.text(file)
        if not line or not text:
            return []
        start, end = max(0, line - 1 - CODE_RADIUS), min(len(text), line + CODE_RADIUS)
        return [f"{i + 1}: {text[i].strip()[:MAX_LINE]}" for i in range(start, end)]

    def chars(self) -> int:
        return sum(len(line) + 1 for lines in self.files.values() for line in lines)


def evidence_of(group: list[models.HardcodedPath], code: _Code) -> dict:
    first, type_names = group[0], types.path_type_names()
    seen, uses = set(), []
    for r in group:
        for u in r.uses or []:
            place = (u.get("file"), u.get("line"))
            if place in seen or len(uses) >= MAX_USES:
                continue
            seen.add(place)
            uses.append({"file": u.get("file"), "line": u.get("line"), "inClass": u.get("inClass"),
                         "inMethod": u.get("inMethod"), "usedBy": u.get("usedBy"),
                         "codeHint": code.lines(u.get("file") or "", u.get("line"))})
    return {
        "path": first.original_value, "file": first.file_path, "lines": [r.line for r in group],
        "pathType": type_names.get(first.path_type, first.path_type), "configurationKey": first.config_key,
        "codeName": first.code_name,
        "codeHint": [line for r in group for line in code.lines(r.file_path, r.line)],
        "uses": uses,
    }


def skill_text(options: list[tuple[str, str, str]]) -> str:
    """`options`: the target decisions to recommend from, (resolution id, name, what it does)."""
    all_ids = [i for i, _, _ in options]
    rows = "\n".join(f"| `{c['id']}` | {c['name']} | {c['description']} | "
                     f"{', '.join(f'`{i}`' for i in types.allowed_decisions(c['id'], all_ids))} |"
                     for c in types.categories())
    decision_rows = "\n".join(f"| `{i}` | {n} | {d} |" for i, n, d in options)
    return f"""---
name: {SKILL_NAME}
description: Map every hardcoded path of a .NET application listed in evidence.json to one category, by reading the application's code at the given locations, and say what to do with it on {TARGET}; write {ANSWERS}. JSON output only.
---

# Categorise hardcoded paths from the code

A .NET application hosted on Windows holds hardcoded paths. It is moving to **{TARGET}**. The platform has found
every path and where the code uses it. You decide, **from the code**, what the application uses each path for, and
map it to one category.

## Input

- `evidence.json`: `packId` (copy it into your answer), `repositoryFolder` (where the application's code is, relative
  to the folder you opened: `.` when you opened the copy of the repository the platform made for this run) and
  `paths`, one entry per path:
  - `path`, `file`, `lines`: the path as written, and its **code location** (file relative to the repository
    folder, line numbers).
  - `pathType`: how it is written (Windows absolute, UNC, FTP URI, temp directory...).
  - `configurationKey` / `codeName`: the setting or the C# name holding it, or null.
  - `uses`: other code locations where the platform found it used (file, line, and the class and method there).
  - `codeHint` (on the path and on each use): a few lines around the location. **Only a hint**: always open the
    location itself.

## How to decide

1. **Read the code at the location.** Open `file` in the repository folder at `lines`. Follow the code as far as
   you need to know what the application does with the path: the variable or constant holding it, where it is
   combined with other parts (`Path.Combine`, string concatenation), the options class or configuration key that
   binds a setting to code, the methods that receive it, and the file, directory, network or process calls made with
   it. Look at the `uses` locations too, and search the repository folder for the key or name when you need to.
2. **Context over names.** A folder or file name (`Logs`, `Archive`, `Temp`) is a hint, not proof. Decide from what
   the code does: reads, writes, lists, deletes, loads as a certificate or library, starts as a process, logs to.
   **A category is never how the path is written**: a drive letter, a UNC share, `ftp://` or `file://` says nothing
   about the category (that is `pathType`). A network share the code only reads is a File Read; one it
   writes an archive to is a File Write; one another system drops files into is a File Exchange.
3. **One category per path**, from the table below: the category of what the application mainly uses the path for.
   When it has several purposes, choose the main one and name every other use in `explanation`. When the code does
   not fully show the purpose, choose the closest category and say in `explanation` what is missing and which code
   to investigate.
   Never invent a category.
4. **Target compatibility.** On {TARGET}: there is no drive letter (`C:\\`, `D:\\`), no UNC share
   (`\\\\server\\share`), no Windows user profile, no registry, no IIS; paths are case-sensitive and use `/`. A
   network share must be mounted or replaced; an external endpoint (FTP, HTTP, database) must be reachable from the
   container.
5. **Not every path must change.** A remote endpoint the application connects to, a path already resolved at run
   time (ContentRootPath, AppContext.BaseDirectory, Path.GetTempPath) or relative to the application, or one used
   only by tests or tools may stay: recommend "Retain" then, with the reason.
6. Recommend in plain words what the developer does: move the value to configuration (appsettings / environment
   variable), mount a volume or network storage into the container, use object or blob storage, a secret store,
   the container's console log, a relative or run-time path, or retain. Do not invent a cloud service the code does
   not point to. Do not answer PASS, FAIL or any status.
7. **Read only.** Do not change, create or delete any file in the repository folder.

## Categories

| id | Name | What it is | Target decisions it allows |
|---|---|---|---|
{rows}

## Target decisions

Recommend, for each path, the target decision that fits what the code does with it on {TARGET}: exactly one `id`
from this table, **among those its category allows** (last column of the Categories table).
A person makes the decision; yours is a recommendation.

| id | Decision | What it does |
|---|---|---|
{decision_rows}

## Output: `{ANSWERS}`, in the export folder (beside evidence.json)

JSON only, no markdown, no comments:

```json
{{"packId": "...", "engine": "github-copilot", "model": "...", "answers": [{{"path": "...", "file": "...", "category": "LOGGING", "categoryReason": "...", "actualUsage": "...", "finding": "...", "explanation": "...", "recommendedAction": "...", "recommendedTargetDecision": "...", "targetDecisionReason": "..."}}]}}
```

- `packId`: copied unchanged from evidence.json.
- `engine`: `github-copilot` when you are GitHub Copilot, `claude-code` when you are Claude Code.
- `model`: the name of the model you are running as.

One answer per entry of `evidence.json`, in the same order, with exactly these fields:
- `path` and `file`: copied unchanged.
- `category`: one `id` from the table.
- `categoryReason`: one short sentence: why that category, from what the code does with the path (at most
  {LIMITS['categoryReason']} characters).
- `actualUsage`: a few words on what the application does with the path (at most {LIMITS['actualUsage']} characters).
- `finding`: one short line: what the path is (at most {LIMITS['finding']} characters).
- `explanation`: what the code shows, naming the files and methods you read, and what happens to the path on
  {TARGET} (at most {LIMITS['explanation']} characters).
- `recommendedAction`: what to do (at most {LIMITS['recommendedAction']} characters).
- `recommendedTargetDecision`: one `id` from the Target decisions table that the path's category allows.
- `targetDecisionReason`: one short sentence: why that decision, from the code (at most
  {LIMITS['targetDecisionReason']} characters).

No other field. Escape every backslash in JSON strings.
"""


def prompt_text(decision_ids: list[str], repository: str | None = None, paths: int | None = None,
                copied: bool = True) -> str:
    """The prompt. For the copy of the repository (copied): every location relative to the folder the agent opened,
    so the prompt names no absolute path and an agent opened anywhere else finds nothing to answer."""
    ids = ", ".join(types.category_ids())
    pack = f"{PACK_DIR}/" if copied else ""
    scope = (f"This folder is a copy of the repository {repository}, made by the platform for this run: work only in "
             f"this folder. {pack}evidence.json lists {paths} path(s); answer exactly those.\n"
             if repository and copied else
             f"This run is for the repository {repository}: evidence.json lists {paths} path(s); answer exactly "
             "those.\n" if repository else "")
    code = ("open its code location (its file, relative to this folder)" if copied else
            "open its code location in the repository folder (evidence.json's repositoryFolder)")
    return (scope + f"Follow the skill {SKILL_NAME} (.github/skills/{SKILL_NAME}/SKILL.md for GitHub Copilot, "
            f".claude/skills/{SKILL_NAME}/SKILL.md for Claude Code).\n"
            f"Read {pack}evidence.json. For every path in it, {code} and read the code there, following it as far as "
            "you need.\n"
            f"Map each path to exactly one category id: {ids}.\n"
            f"Recommend one target decision id for each path, among those its category allows in the skill's "
            f"Categories table: {', '.join(decision_ids)}.\n"
            "Decide each one fresh from the code; do not reuse any earlier answer. Do not change any code file.\n"
            f"Create {pack}{ANSWERS} exactly as the skill's Output section says:\n"
            '{"packId": ..., "engine": ..., "model": ..., "answers": [ ... ]}, with packId copied from evidence.json, '
            "one answer per path, same order, with only path, file, category, categoryReason, "
            "actualUsage, finding, explanation, recommendedAction, recommendedTargetDecision, targetDecisionReason.\n"
            "In model, write the exact name of the model you are running as right now, as your model picker shows it; "
            "do not copy a name from this prompt, and do not write the tool's name.\n")


def runbook_text(engine: str, repository: models.Repository, out: Path, root: Path | None, paths: int,
                 pack: str) -> str:
    """What the person does, step by step, for one engine. `root`: the copy of the code, the only folder to open."""
    name = ENGINES[engine]
    code = root or out
    if engine == "github-copilot":
        start = (f"1. Open this folder, and only this folder, in VS Code (File > Open Folder):\n\n"
                 f"       {code}\n\n"
                 "   It is a copy of the repository's code that the platform made for this run, in the run folder; "
                 "the\n   repository itself is never opened or changed.\n"
                 "2. Open Copilot Chat, start a **new chat in Agent mode**, and pick the model.\n")
    else:
        start = (f"1. Open a terminal in this folder, and start Claude Code there:\n\n"
                 f"       cd \"{code}\"\n       claude\n\n"
                 "   It is a copy of the repository's code that the platform made for this run, in the run folder; "
                 "the\n   repository itself is never opened or changed.\n")
        start += "2. Start a new conversation.\n"
    answers = f"{PACK_DIR}/{ANSWERS}" if root else ANSWERS
    return f"""# LLM category mapping: {repository.name}, with {name}

{paths} hardcoded path(s) are waiting for their category (pack `{pack}`). The platform does not call an LLM: you run
{name} on this pack, it writes `{answers}` in the folder you opened, and the platform reads it.

{start}3. Paste the prompt (`{PACK_DIR + '/' if root else ''}PROMPT.txt`, or Copy prompt on the platform) and send it.
   {name} reads the code at each location and writes `{answers}`.
4. Nothing more to do: the platform finds `{ANSWERS}` within a minute and the paused workflow continues (or click
   **Check for answers** on the workflow execution's LLM step to read it at once). The table then shows each path's
   category and the LLM's suggestion.

If the platform refuses the answers, it lists every problem and records nothing: ask {name} to correct `{ANSWERS}`,
then check again. If the paths changed since this prompt (a rescan), it asks you to copy the new prompt.

Token usage (optional): note GitHub's premium requests and VS Code's Agent Debug Logs, or Claude Code's `/cost`, in
`usage.json`.
"""


def export(db: Session, repository: models.Repository, out: Path, organisation: str | None = None) -> int:
    """Writes the pack for the paths still waiting; returns how many. Refused unless the engagement's engine allowlist
    names GitHub Copilot or Claude Code."""
    engagement = db.get(models.Engagement, repository.engagement_id)
    engines = allowed_engines(engagement, organisation)
    if not engines:
        try:
            boundary.require_allowed(engagement, "github-copilot", organisation)
        except boundary.EngineNotAllowed as refused:
            raise Refused(f"{refused} (GitHub Copilot or Claude Code must be allowed)") from None
    types.refresh(db)
    groups = waiting(db, repository.id)
    pack = pack_id(groups)
    # The copy of the code the pack sits in (prepare): the agent opens it alone, and every location is relative to it.
    # Otherwise (the command line's export), the repository's own folder, read only.
    copied = copied_root(out)
    root = copied
    if root is None and repository.local_path and Path(repository.local_path).is_dir():
        root = Path(repository.local_path)
    code = _Code(root)
    out.mkdir(parents=True, exist_ok=True)
    options = [(o.id, o.name, o.description or "") for o in decisions.options(db)]
    evidence = {"packId": pack, "repository": repository.name,
                "repositoryFolder": "." if copied else (str(root.resolve()) if root is not None else None),
                "target": TARGET, "paths": [evidence_of(g, code) for g in groups]}
    texts = {
        "evidence.json": json.dumps(evidence, indent=2, ensure_ascii=False) + "\n",
        "PROMPT.txt": prompt_text([o[0] for o in options], repository.name, len(groups), copied=copied is not None),
    }
    for engine in engines:
        texts[f"RUNBOOK-{engine}.md"] = runbook_text(engine, repository, out, copied, len(groups), pack)
    for name, text in texts.items():
        (out / name).write_text(text, encoding="utf-8")
    skill_md = skill_text(options)
    for engine in ENGINES:                     # both places, so either engine finds it whichever is used
        skill = (copied or out).joinpath(*SKILL_FOLDERS[engine], SKILL_NAME)
        skill.mkdir(parents=True, exist_ok=True)
        (skill / "SKILL.md").write_text(skill_md, encoding="utf-8")
    sent = len(texts["evidence.json"]) + len(texts["PROMPT.txt"]) + len(skill_md)
    usage = {
        "repository": repository.name, "packId": pack, "engines": engines, "paths": len(groups),
        "exportedAt": _now().isoformat(), "imports": [],
        "estimate": {
            "method": f"{CHARS_PER_TOKEN} characters to a token; files Copilot opens beyond the code locations are "
                      "not counted",
            "inputTokens": _tokens(sent + code.chars()),
            "evidenceSkillPromptTokens": _tokens(sent),
            "codeLocationFiles": len(code.files), "codeLocationTokens": _tokens(code.chars()),
            "outputTokens": None,
        },
        "githubPremiumRequests": {"before": None, "after": None,
                                  "note": "GitHub > Settings > Copilot: the premium requests count before and after "
                                          "the run"},
        "vsCodeSessionTokens": {"input": None, "output": None,
                                "note": "VS Code > Copilot Chat > ... > Agent Debug Logs > Summary, for this chat"},
    }
    (out / "usage.json").write_text(json.dumps(usage, indent=2) + "\n", encoding="utf-8")
    return len(groups)


def prepare(db: Session, repository: models.Repository, force: bool = False, fresh_copy: bool | None = None) -> dict:
    """The step path-category-llm's call (app.steps.path_category_llm): the pack for the paths waiting, in folder(repository).
    `force` (every scan): a fresh copy of the repository's code in the run folder first (copy_code), the pack written
    into it. Otherwise the pack is rewritten only when the waiting paths changed, so a person part-way through a run
    keeps a valid prompt. `fresh_copy` (default: `force`) False keeps an existing copy and the answers in it ("Prepare
    the prompt again"). Never raises: the workflow never stops for the LLM.
    {state: prepared | nothing-waiting | not-allowed | error, ...}"""
    out = folder(repository)
    try:
        groups = waiting(db, repository.id)
        if not groups:
            return {"state": "nothing-waiting", "paths": 0, "folder": str(out)}
        if force and (fresh_copy is not False or copied_root(out) is None):
            engagement = db.get(models.Engagement, repository.engagement_id)
            if not allowed_engines(engagement):        # refused (Refused, from export) before anything is copied
                export(db, repository, out)
            copy_code(repository)
        pack = pack_id(groups)
        try:
            current = json.loads((out / "evidence.json").read_text(encoding="utf-8")).get("packId")
        except (OSError, ValueError):
            current = None
        if force or current != pack:
            export(db, repository, out)
        return {"state": "prepared", "paths": len(groups), "packId": pack, "folder": str(out)}
    except Refused as refused:
        return {"state": "not-allowed", "paths": None, "folder": str(out), "message": str(refused)}
    except NotCopied as not_copied:
        return {"state": "error", "paths": None, "folder": str(out), "message": str(not_copied)}
    except Exception as exc:                                    # noqa: BLE001 - a pack problem never fails the step
        return {"state": "error", "paths": None, "folder": str(out), "message": f"{type(exc).__name__}: {exc}"}


def _read_json(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return None


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def status(db: Session, repository: models.Repository) -> dict:
    """Where the repository's LLM category mapping stands, read from the database and the pack folder:
    not-allowed (no engine allowed), all-mapped (no path waiting), not-prepared (paths waiting, no pack for them yet),
    waiting (the pack is ready, no answers yet), answers-new (an answers file not checked yet), refused (the answers
    file was checked and refused). With the runbook per engine and the prompt while there is something to run."""
    out = folder(repository)
    engagement = db.get(models.Engagement, repository.engagement_id)
    engines = allowed_engines(engagement)
    groups = waiting(db, repository.id)
    pack = pack_id(groups) if groups else None
    used = [r for r in all_paths(db, repository.id) if r.uses]
    usage = _read_json(out / "usage.json") or {}
    imports = usage.get("imports") or []
    last_check = _read_json(out / LAST_CHECK)
    answers = out / ANSWERS
    answers_sha = _sha(answers) if answers.is_file() else None
    prepared = (_read_json(out / "evidence.json") or {}).get("packId")
    if not engines:
        state = "not-allowed"
    elif not groups:
        state = "all-mapped"
    elif prepared != pack:
        state = "not-prepared"
    elif answers_sha and last_check and last_check.get("sha256") == answers_sha and not last_check.get("ok"):
        state = "refused"
    elif answers_sha and answers_sha not in {i.get("sha256") for i in imports}:
        state = "answers-new"
    else:
        state = "waiting"
    runnable = state in ("waiting", "answers-new", "refused")
    runbooks = {}
    if runnable:
        for engine in engines:
            text = (out / f"RUNBOOK-{engine}.md")
            if text.is_file():
                runbooks[engine] = text.read_text(encoding="utf-8")
    prompt = (out / "PROMPT.txt").read_text(encoding="utf-8") if runnable and (out / "PROMPT.txt").is_file() else None
    return {
        "state": state, "waiting": len(groups), "mapped": len(grouped([r for r in used if r.method == "llm"])),
        "packId": pack, "engines": engines, "folder": str(out), "answersFile": str(answers),
        "codeFolder": str(copied_root(out)) if copied_root(out) else None,
        "answersPresent": answers_sha is not None, "runbooks": runbooks, "prompt": prompt,
        "lastImport": imports[-1] if imports else None,
        "lastCheck": last_check, "registeredHost": repository.registered_host,
        "waitingExecutionId": waiting_execution_id(db, repository.id),
    }


def waiting_execution_id(db: Session, repository_id) -> str | None:
    """The repository's execution paused at the step path-category-llm (app.steps.path_category_llm), if any: where
    the runbook is run from."""
    row = (db.query(models.WfStepExecution.job_execution_id)
           .join(models.WfJobExecution, models.WfJobExecution.id == models.WfStepExecution.job_execution_id)
           .join(models.WfJobInstance, models.WfJobInstance.id == models.WfJobExecution.job_instance_id)
           .filter(models.WfStepExecution.step_name == "path-category-llm",
                   models.WfStepExecution.batch_status == "WAITING",
                   models.WfJobInstance.parameters["repository_id"].astext == str(repository_id))
           .order_by(models.WfStepExecution.started_at.desc()).first())
    return str(row[0]) if row else None


def sync(db: Session, repository: models.Repository) -> dict:
    """Check for answers: reads answers.json when it is new (a file already imported, or already refused, is not read
    again), imports it, and records the outcome. {result: no-answers | unchanged | imported | refused, message,
    counts?}. Commits an import; records nothing on a refusal."""
    out = folder(repository)
    answers = out / ANSWERS
    if not answers.is_file():
        return {"result": "no-answers", "message": f"No {ANSWERS} in {out} yet: run the runbook first."}
    sha = _sha(answers)
    usage = _read_json(out / "usage.json") or {}
    if sha in {i.get("sha256") for i in usage.get("imports") or []}:
        return {"result": "unchanged", "message": "These answers are already imported."}
    last = _read_json(out / LAST_CHECK)
    if last and last.get("sha256") == sha:
        return {"result": "unchanged", "message": last.get("message")}
    try:
        counts = import_answers(db, repository, answers)
        db.commit()
    except Refused as refused:
        db.rollback()
        _record_check(out, sha, False, str(refused))
        return {"result": "refused", "message": str(refused)}
    message = "Imported: " + ", ".join(f"{n} {c}" for c, n in counts.items())
    _record_check(out, sha, True, message)
    prepare(db, repository)                       # the pack for whatever still waits (none, after a full answer)
    return {"result": "imported", "message": message, "counts": counts}


def _record_check(out: Path, sha: str, ok: bool, message: str) -> None:
    out.mkdir(parents=True, exist_ok=True)
    (out / LAST_CHECK).write_text(json.dumps({"sha256": sha, "ok": ok, "message": message, "at": _now().isoformat()},
                                             indent=2) + "\n", encoding="utf-8")


def _now() -> datetime.datetime:
    return datetime.datetime.now(datetime.timezone.utc)


def _category(value) -> str | None:
    text = str(value or "").strip()
    if text in types.category_ids():
        return text
    return {c["name"].lower(): c["id"] for c in types.categories()}.get(text.lower())


def check(answers_raw: str, groups: list[list[models.HardcodedPath]], decision_ids: list[str],
          pack: str | None = None) -> dict:
    """{group index: (category, actual usage, finding, explanation, action, target decision, its reason, category
    reason)}, or Refused
    listing every problem. `decision_ids`: the target decisions it may recommend. `pack`: the id of the pack the
    answers must be for, with the engine and model that gave them (none asked when None)."""
    try:
        data = json.loads(answers_raw)
    except json.JSONDecodeError as exc:
        raise Refused(f"{ANSWERS} is not valid JSON: {exc}") from None
    answers = data.get("answers") if isinstance(data, dict) else None
    if not isinstance(answers, list):
        raise Refused(f'{ANSWERS} must be one object {{"answers": [...]}}')
    if pack is not None:
        if data.get("packId") != pack:
            raise Refused(f"These answers are for an earlier prompt (pack {data.get('packId')!r}; the paths waiting now "
                          f"are pack {pack!r}): the paths changed since. Copy the new prompt and run it again.")
        header = []
        if data.get("engine") not in ENGINES:
            header.append(f"engine {data.get('engine')!r} is not one of {list(ENGINES)}")
        if not isinstance(data.get("model"), str) or not data["model"].strip():
            header.append("model is missing: the name of the model that answered")
        elif data["model"].strip().lower() in ENGINES or data["model"].strip().lower() in {
                n.lower() for n in ENGINES.values()}:
            header.append(f"model {data['model']!r} is the tool, not the model: name the model that answered "
                          "exactly, as the model picker shows it")
        if set(data) - HEADER - {"answers"}:
            header.append(f"unknown field(s) {sorted(set(data) - HEADER - {'answers'})}")
        if header:
            raise Refused("Not imported:\n" + "\n".join(header))
    ids, problems, chosen = types.category_ids(), [], {}
    for n, a in enumerate(answers, 1):
        if not isinstance(a, dict) or set(a) != FIELDS:
            problems.append(f"answer {n}: must have exactly path, file, category, categoryReason, actualUsage, finding, "
                            "explanation, recommendedAction, recommendedTargetDecision, targetDecisionReason")
            continue
        matches = [i for i, g in enumerate(groups)
                   if _norm_path(a["path"]) == _norm_path(g[0].original_value) and _same_file(a["file"], g[0].file_path)]
        if len(matches) != 1:
            problems.append(f"answer {n} ({a['file']}, {a['path']}): matches {len(matches)} paths asked about, not 1")
            continue
        category = _category(a["category"])
        if category is None:
            problems.append(f"answer {n}: category {a['category']!r} is not one of {ids}")
        allowed = types.allowed_decisions(category, decision_ids) if category else decision_ids
        if a["recommendedTargetDecision"] not in allowed:
            problems.append(f"answer {n}: recommendedTargetDecision {a['recommendedTargetDecision']!r} is not one of "
                            f"{allowed}" + (f" (what {category} allows)" if category else ""))
        for field, limit in LIMITS.items():
            value = a[field]
            if not isinstance(value, str):
                problems.append(f"answer {n}: {field} must be text")
            elif not value.strip():
                problems.append(f"answer {n}: {field} is empty")
            elif len(value.strip()) > limit:
                problems.append(f"answer {n}: {field} is longer than {limit} characters")
        if matches[0] in chosen:
            problems.append(f"answer {n}: a second answer for {a['file']}, {a['path']}")
        chosen[matches[0]] = (category, str(a["actualUsage"]).strip(), str(a["finding"]).strip(),
                              str(a["explanation"]).strip(), str(a["recommendedAction"]).strip(),
                              a["recommendedTargetDecision"], str(a["targetDecisionReason"]).strip(),
                              str(a["categoryReason"]).strip())
    for i, g in enumerate(groups):
        if i not in chosen:
            problems.append(f"no answer for {g[0].file_path} {g[0].original_value}")
    if problems:
        raise Refused("Not imported:\n" + "\n".join(problems))
    return chosen


def import_answers(db: Session, repository: models.Repository, answers_file: Path) -> dict:
    """Records the answers; returns the count per category. Adds the output estimate to usage.json beside them."""
    raw = answers_file.read_text(encoding="utf-8-sig")
    types.refresh(db)
    groups = waiting(db, repository.id)
    if not groups:
        raise Refused("No path is waiting for the LLM: every path used in the code is already categorised.")
    chosen = check(raw, groups, [o.id for o in decisions.options(db)], pack=pack_id(groups))
    header = json.loads(raw)
    now, counts = _now(), {}
    for i, group in enumerate(groups):
        category, actual_usage, finding, explanation, action, target, target_reason, category_reason = chosen[i]
        counts[category] = counts.get(category, 0) + 1
        for r in group:
            r.category, r.actual_usage, r.reason, r.method = category, actual_usage, explanation[:500], "llm"
            r.llm_finding, r.llm_explanation, r.llm_action, r.llm_at = finding, explanation, action, now
            r.llm_target_decision, r.llm_target_decision_reason = target, target_reason
            r.llm_category_reason = category_reason
            verdict = validate.validate(category=category, path_type=r.path_type)
            r.status, r.recommendation = verdict.status, verdict.recommendation
    db.flush()
    usage_file = answers_file.parent / "usage.json"
    if usage_file.is_file():
        usage = json.loads(usage_file.read_text(encoding="utf-8"))
        usage["estimate"]["outputTokens"] = _tokens(len(raw))
        usage["importedAt"] = now.isoformat()
        # Who answered: the engine and model, when, and which file (by its content's hash).
        usage.setdefault("imports", []).append({
            "packId": header["packId"], "engine": header["engine"], "model": header["model"].strip(),
            "at": now.isoformat(), "paths": len(groups), "outputTokens": _tokens(len(raw)),
            "sha256": hashlib.sha256(raw.encode("utf-8")).hexdigest()})
        usage_file.write_text(json.dumps(usage, indent=2) + "\n", encoding="utf-8")
    return dict(sorted(counts.items()))


def main(argv: list[str] | None = None) -> int:
    from app.auth import service as auth
    from app.db import SessionLocal

    parser = argparse.ArgumentParser(prog="python -m app.paths.llm", description=__doc__.split("\n\n")[0])
    parser.add_argument("command", choices=("export", "import"))
    parser.add_argument("--repository", required=True, help="the repository's id (from its page's address)")
    parser.add_argument("--out", help="export: the folder to write the evidence, skill, prompt and workspace to")
    parser.add_argument("--answers", help="import: the agent's answers.json")
    parser.add_argument("--organisation", help="export: the GitHub organisation, where the allowlist names one")
    args = parser.parse_args(argv)
    db = SessionLocal()
    try:
        auth.cli_actor(db)
        repository = db.get(models.Repository, args.repository)
        if repository is None or repository.deleted_at is not None:
            print(f"no repository {args.repository}", file=sys.stderr)
            return 1
        if args.command == "export":
            if not args.out:
                parser.error("--out is required")
            out = Path(args.out)
            n = export(db, repository, out, args.organisation)
            usage = json.loads((out / "usage.json").read_text(encoding="utf-8"))["estimate"]
            print(f"{n} path(s) written to {out}; estimated input {usage['inputTokens']} tokens "
                  f"({usage['codeLocationFiles']} code files).\n"
                  f"Follow a runbook in {out}: RUNBOOK-github-copilot.md or RUNBOOK-claude-code.md.")
        else:
            if not args.answers:
                parser.error("--answers is required")
            answers = Path(args.answers)
            if not answers.is_file():
                print(f"{answers} does not exist yet: run the pack's runbook first, and keep the {ANSWERS} the agent "
                      "writes.", file=sys.stderr)
                return 1
            counts = import_answers(db, repository, answers)
            db.commit()
            print("Imported: " + ", ".join(f"{n} {c}" for c, n in counts.items()))
            usage_file = answers.parent / "usage.json"
            if usage_file.is_file():
                estimate = json.loads(usage_file.read_text(encoding="utf-8"))["estimate"]
                print(f"Estimated tokens: input {estimate['inputTokens']}, output {estimate['outputTokens']} "
                      f"(usage.json; add GitHub premium requests and VS Code session tokens there).")
        return 0
    except (Refused, auth.NotRegistered) as refused:
        db.rollback()
        print(str(refused), file=sys.stderr)
        return 1
    finally:
        db.close()


if __name__ == "__main__":
    sys.exit(main())
