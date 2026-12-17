"""The stages of a conversion (36-COPILOT-ENHANCED-CONVERSION "Stages before the conversion"): review, external
preparation (only when enabled) and conversion, in that order, each run by a person from a runbook section in their own
tool, so the agent can ask questions, as the conversion runbook works.

Each stage has a status in the database (`conversion_stages`): waiting, in progress, completed, refused (with the reason)
or skipped (with the reason). It comes from evidence in the conversion's worktree, never from an agent saying so:

- in progress once the runbook's first step has written the stage's start marker (`.conversion-stages/<stage>/STARTED`);
- completed once the stage's output exists and passes the platform's checks; refused, with the reason, when it fails
  them. The review's output is `review.json`; the external preparation's is its output folder, complete once its
  `COMPLETED.md` is there; the conversion's is a verification of the branch's current head, PROVEN (any other verdict
  refuses it, with the verdict's reasons).

The platform checks when the Conversion tab is read on the repository's machine and on its "Check result" button. A
stage's output is judged only once every stage before it is completed or skipped. Any stage can be skipped, with a
reason, by the repository's owner (or an admin); a skip carries a version check. Every change of status is versioned
and recorded in the activity log. A preparation that makes the conversion again (a rescan's refresh) resets every stage
to waiting and clears the worktree's stage folder.

- **Review** (our own skill, `reviewing-the-preparation`, in both engines' inputs): it writes proposed reorders, its
  amendments (each agreed with the person first: app.engine.inputs.amend) and findings. On completion each move is
  checked against the hard ordering rules (app.engine.inputs.reorder) and each amendment against the scope, the same
  rules and the secret and self-containedness checks; the accepted ones are applied by rendering both engines' inputs
  again from the one content model, and every move and amendment, accepted or refused with the reason, is recorded in
  the decision sheet. Each accepted amendment names the platform fix it suggests. Findings are shown on the Conversion
  tab, never applied. The review may change no other file.
- **External preparation** (app.engine.external): its output must pass the secret, self-containedness and scope checks
  (written only inside its folder, nothing else changed) before the platform keeps it, where it is: the stage folder is
  never staged. An output refused for its secrets can be redacted and kept ("Redact and keep": every secret replaced by
  where it is, then checked again); a skipped stage's output is deleted.
- **Conversion**: the existing runbook (both engines, and the external one under its display name when enabled). Its
  runbook appears once the stages before it are completed or skipped.

The stage folder at the worktree's root is ignored by git: its own `.gitignore` holds `*`, written at preparation and
never committed, so no agent commits a marker or an output by mistake and the conversion never counts as run for it.
"""
import datetime
import hashlib
import json
from pathlib import Path

from sqlalchemy.orm import Session

from app import models
from app.engine import paths

REVIEW, EXTERNAL, CONVERSION = "review", "external", "conversion"
ORDER = (REVIEW, EXTERNAL, CONVERSION)
WAITING, IN_PROGRESS, COMPLETED, REFUSED, SKIPPED = "waiting", "in_progress", "completed", "refused", "skipped"
DONE = (COMPLETED, SKIPPED)
NAMES = {REVIEW: "Review", EXTERNAL: "External preparation", CONVERSION: "Conversion"}

MARKER = "STARTED"
REVIEW_OUTPUT = f"{paths.STAGES_DIR}/review/review.json"
IGNORE_FILE = f"{paths.STAGES_DIR}/.gitignore"
REVIEW_COMMIT = "Apply the review's moves and corrections to the conversion's work items (do not edit)"


def marker_path(stage: str) -> str:
    return f"{paths.STAGES_DIR}/{stage}/{MARKER}"


def _now() -> str:
    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")


def present(external_enabled: bool) -> list[str]:
    """The stages a conversion has now, in order: the external preparation only while it is enabled."""
    return [s for s in ORDER if s != EXTERNAL or external_enabled]


# ---------------------------------------------------------------- the worktree's stage folder

def prepare_folder(worktree: Path) -> None:
    """At every preparation: an empty stage folder, ignored by git. Whatever an earlier preparation's stages left there
    goes: their status was reset with them."""
    from app.conversion import gitops

    folder = worktree / paths.STAGES_DIR
    if folder.exists():
        gitops._rmtree(folder)
    folder.mkdir(parents=True, exist_ok=True)
    (worktree / IGNORE_FILE).write_text("*\n", encoding="utf-8", newline="\n")
    exclude_locally(worktree)


EXCLUDE_LINE = f"/{paths.STAGES_DIR}/"


def exclude_locally(worktree: Path) -> Path:
    """The stage folder in the worktree's local exclude file (`git rev-parse --git-path info/exclude`: the repository's
    own .git/info/exclude, shared by its worktrees), never in a .gitignore the repository tracks: nothing under it is
    staged, whatever an engine runs. Added once; returns the file."""
    from app.conversion import gitops

    target = Path(gitops.git(worktree, "rev-parse", "--git-path", "info/exclude").strip())
    if not target.is_absolute():
        target = worktree / target
    target.parent.mkdir(parents=True, exist_ok=True)
    text = target.read_text(encoding="utf-8") if target.exists() else ""
    if EXCLUDE_LINE not in text.splitlines():
        with target.open("a", encoding="utf-8", newline="\n") as f:
            f.write(("" if not text or text.endswith("\n") else "\n") + EXCLUDE_LINE + "\n")
    return target


# ---------------------------------------------------------------- rows

def _rows(db: Session, repo: models.Repository, number: int, lock: bool = False) -> dict[str, models.ConversionStage]:
    q = db.query(models.ConversionStage).filter_by(repository_id=repo.id, conversion_number=number)
    if lock:
        q = q.with_for_update()
    return {r.stage: r for r in q}


def _change(db: Session, repo: models.Repository, row: models.ConversionStage, status: str, *, reason: str | None = None,
            details: list | None = None, evidence: dict | None = None, result: dict | None = None,
            summary: str | None = None) -> None:
    """One change of a stage's status: versioned, and recorded in the activity log."""
    from app.auth import activity, actor as actors

    who = actors.current() or actors.SYSTEM
    row.status, row.reason, row.details = status, reason, details
    if evidence is not None:
        row.evidence = evidence
    if result is not None:
        row.result = result
    row.version = (row.version or 0) + 1
    row.updated_by = who.label()
    row.updated_at = datetime.datetime.now(datetime.timezone.utc)
    activity.record(db, f"conversion stage {status.replace('_', ' ')}", "repository", str(repo.id),
                    summary or f"conversion {row.conversion_number}: {NAMES[row.stage].lower()} {status.replace('_', ' ')}"
                    + (f": {reason}" if reason else ""))


def predates(rec: dict) -> str | None:
    """Why a conversion cannot take the stages before it, or None: it was prepared before they existed (its inputs have
    no review skill), it counts as run already, or its mode is an extension's, which has no stage before the
    conversion (app.engine.modes). Its stages before the conversion are then skipped, by the platform, with this
    reason, so a conversion from before this change keeps working as it did (CLAUDE.md rule 15)."""
    from app.conversion import gitops
    from app.engine import convert, modes

    worktree = Path(rec["worktree"])
    if not worktree.exists() or not rec.get("head"):
        return "its worktree is not on this machine"
    mode = modes.of_record(rec)
    if modes.is_extension(mode):
        # An extension's mode (app.engine.modes) has no review stage: its runbook section starts the conversion.
        return f"{rec.get('modeName') or modes.name(mode)}, this conversion's mode, has no stage before the conversion"
    run = convert.not_run_because(convert.worktree_state(worktree, rec["baseline"]))
    if run:
        return f"the conversion had already been run when its stages were added ({run})"
    skill = f"{paths.SKILLS_DIR}/{paths.REVIEW_SKILL}.md"      # GitHub Copilot's copy: every other mode has it
    if not gitops.git(worktree, "ls-tree", "--name-only", rec["head"], "--", skill, check=False).strip():
        return ("it was prepared before the review stage existed, so its inputs have no review skill: rescan the "
                "repository to prepare it again with one")
    return None


def ensure(db: Session, repo: models.Repository, rec: dict, external_enabled: bool) -> dict[str, models.ConversionStage]:
    """The conversion's stage rows, made when missing (waiting), and reset to waiting when the conversion was prepared
    again since (its record's preparedAt differs). A stage before the conversion made for a conversion that predates
    the stages (predates) is skipped, with the reason. Flushes; the caller commits."""
    rows = _rows(db, repo, rec["number"], lock=True)
    prepared = rec.get("preparedAt")
    old: str | None | bool = False                # not looked at yet
    for stage in present(external_enabled):
        row = rows.get(stage)
        if row is None:
            row = models.ConversionStage(repository_id=repo.id, conversion_number=rec["number"], stage=stage,
                                         status=WAITING, prepared_at=prepared, version=1)
            db.add(row)
            rows[stage] = row
            if stage != CONVERSION:
                old = predates(rec) if old is False else old
                if old:
                    _change(db, repo, row, SKIPPED, reason=f"skipped by the platform: {old}")
        elif row.prepared_at != prepared:
            row.prepared_at = prepared
            row.evidence, row.result = None, None
            _change(db, repo, row, WAITING, summary=f"conversion {rec['number']}: {NAMES[stage].lower()} reset to "
                                                    "waiting: the conversion was prepared again")
    db.flush()
    return rows


def prepared(db: Session, repo: models.Repository, rec: dict) -> None:
    """At the end of a preparation (app.engine.convert): an empty stage folder in the worktree, and every stage waiting."""
    from app.engine import external

    prepare_folder(Path(rec["worktree"]))
    ensure(db, repo, rec, external.current().enabled)
    db.commit()


def current_stage(rows: list[dict]) -> str | None:
    """The first stage not completed or skipped; None when all are."""
    return next((r["stage"] for r in rows if r["status"] not in DONE), None)


def view(row: models.ConversionStage) -> dict:
    return {"stage": row.stage, "name": NAMES[row.stage], "status": row.status, "reason": row.reason,
            "details": row.details or [], "evidence": row.evidence or {}, "result": row.result or {},
            "version": row.version, "updatedBy": row.updated_by,
            "updatedAt": row.updated_at.isoformat(timespec="seconds") if row.updated_at else None}


def listing(db: Session, repo: models.Repository, number: int, stages: list[str]) -> list[dict]:
    """The conversion's stages in order, as stored (what every machine shows): `stages` names the ones the
    repository's machine gives it (present). A stage with no row yet is waiting."""
    rows = _rows(db, repo, number)
    out = []
    for stage in [s for s in ORDER if s in stages]:
        row = rows.get(stage)
        out.append(view(row) if row is not None else
                   {"stage": stage, "name": NAMES[stage], "status": WAITING, "reason": None, "details": [],
                    "evidence": {}, "result": {}, "version": 0, "updatedBy": None, "updatedAt": None})
    return out


# ---------------------------------------------------------------- skip

class StageNotFound(LookupError):
    pass


def skip(db: Session, repo: models.Repository, number: int, stage: str, reason: str, if_match: str | None) -> dict:
    """A person skips a stage, with a reason. Version-checked (app.auth.versions): a skip from a stale copy is refused."""
    from app.auth import versions
    from app.engine import convert, external

    if not reason or not reason.strip():
        raise ValueError("a skip needs a reason")
    rec = convert.record(repo.engagement_id, repo.slug, number)
    if rec is None:
        raise StageNotFound(f"{repo.slug} has no conversion {number}")
    enabled = external.current(db).enabled
    if stage not in present(enabled):
        raise StageNotFound(f"conversion {number} has no stage '{stage}'")
    rows = ensure(db, repo, rec, enabled)
    row = rows[stage]
    versions.check(db, row.version, if_match, "repository", str(repo.id), f"the {NAMES[stage].lower()} stage")
    if row.status == COMPLETED:
        raise ValueError(f"the {NAMES[stage].lower()} stage is completed: there is nothing to skip")
    _change(db, repo, row, SKIPPED, reason=reason.strip())
    if stage == EXTERNAL:
        # Its output, refused or unfinished, is not kept: deleted with the skip, so nothing of it lies in the worktree.
        from app.conversion import gitops

        folder = Path(rec["worktree"]) / external.OUTPUT_DIR
        if folder.exists():
            gitops._rmtree(folder)
    db.flush()
    return view(row)


# ---------------------------------------------------------------- check: evidence to status

def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _changed_outside(rec: dict) -> list[str]:
    """What the conversion's worktree has changed since it was prepared, outside the ignored stage folder: commits that
    are not the platform's, tracked files modified, untracked files that were not there at preparation."""
    from app.engine import convert

    state = convert.worktree_state(Path(rec["worktree"]), rec["baseline"])
    out = [f"{state['commits']} commit(s) beyond the inputs"] if state["commits"] else []
    out += state["tracked"]
    out += [p for p in state["untracked"] if p not in set(rec.get("untracked") or [])]
    return out


def check(db: Session, repo: models.Repository, rec: dict | None = None) -> list[dict]:
    """Reads each stage's evidence in the conversion's worktree and moves its status (the Conversion tab, read on the
    repository's machine, and its "Check result" button). Defaults to each owner's latest conversion on this machine
    (app.repositories.owners). Commits."""
    from app.engine import convert, external

    if rec is None:
        from app.repositories import owners

        latest: dict = {}
        for known in convert.here_records(repo.engagement_id, repo.slug):
            latest[owners.owner_of(repo, known)] = known
        out: list[dict] = []
        for known in sorted(latest.values(), key=lambda r: r["number"]):
            out = check(db, repo, known)
        return out
    config = external.current(db)
    rows = ensure(db, repo, rec, config.enabled)
    worktree = Path(rec["worktree"])
    before_done = True
    for stage in present(config.enabled):
        row = rows[stage]
        if row.status == SKIPPED or (row.status == COMPLETED and stage != CONVERSION):
            before_done = before_done and row.status in DONE
            continue
        if stage == CONVERSION:
            _check_conversion(db, repo, rec, row, before_done)
        else:
            marker = worktree / marker_path(stage)
            evidence = dict(row.evidence or {})
            if marker.is_file():
                evidence.setdefault("startedAt", datetime.datetime.fromtimestamp(
                    marker.stat().st_mtime, datetime.timezone.utc).isoformat(timespec="seconds"))
            output = _output_of(stage, worktree)
            if output is not None and before_done:
                if stage == REVIEW:
                    rec = _check_review(db, repo, rec, row, output, evidence) or rec
                else:
                    rec = _check_external(db, repo, rec, row, output, evidence, config) or rec
            elif marker.is_file() and row.status == WAITING:
                _change(db, repo, row, IN_PROGRESS, evidence=evidence)
        before_done = before_done and row.status in DONE
    db.commit()
    return listing(db, repo, rec["number"], present(config.enabled))


def _output_of(stage: str, worktree: Path) -> Path | None:
    from app.engine import external

    path = worktree / (REVIEW_OUTPUT if stage == REVIEW else external.DONE_FILE)
    return path if path.is_file() else None


def _unchanged(row: models.ConversionStage, sha: str) -> bool:
    """A refused output that has not changed since: refused still, without checking it again."""
    return row.status == REFUSED and (row.evidence or {}).get("sha256") == sha


# ---------------------------------------------------------------- the review

def parse_review(text: str) -> tuple[dict | None, list[str]]:
    """(the review's output, read; every problem with its form). Refused when it is not JSON, or a move or finding lacks
    what it needs."""
    try:
        data = json.loads(text)
    except ValueError as error:
        return None, [f"{REVIEW_OUTPUT} is not JSON: {error}"]
    from app.engine.inputs import amend

    problems = []
    if not isinstance(data, dict):
        return None, [f"{REVIEW_OUTPUT} must hold an object with `reorders` and `findings`"]
    amendments, amendment_problems = amend.parse(data.get("amendments"))
    problems += amendment_problems
    reorders, findings = data.get("reorders", []), data.get("findings", [])
    if not isinstance(reorders, list):
        problems.append("`reorders` must be a list")
        reorders = []
    if not isinstance(findings, list):
        problems.append("`findings` must be a list")
        findings = []
    for n, move in enumerate(reorders, 1):
        if not isinstance(move, dict):
            problems.append(f"move {n} is not an object")
            continue
        if not str(move.get("move") or "").strip():
            problems.append(f"move {n} names no work item to move (`move`)")
        if bool(move.get("before")) == bool(move.get("after")):
            problems.append(f"move {n} must name exactly one of `before` or `after`")
        if not str(move.get("reason") or "").strip():
            problems.append(f"move {n} gives no `reason`")
    for n, finding in enumerate(findings, 1):
        if not isinstance(finding, dict):
            problems.append(f"finding {n} is not an object")
            continue
        if not str(finding.get("summary") or "").strip():
            problems.append(f"finding {n} has no `summary`")
        if not str(finding.get("evidence") or "").strip():
            problems.append(f"finding {n} has no `evidence`")
    if problems:
        return None, problems
    return {"reorders": reorders, "amendments": amendments,
            "findings": [{"summary": str(f["summary"]).strip(), "evidence": str(f["evidence"]).strip(),
                          "files": [str(x) for x in f.get("files") or []]} for f in findings]}, []


def _check_review(db, repo, rec, row, output: Path, evidence: dict) -> dict | None:
    """The review's output: its form, that it changed nothing else, then each move against the hard ordering rules and
    the accepted ones applied to both engines' inputs (render again from the one model, committed as the platform).
    Returns the conversion record when it changed."""
    from app.engine import convert
    from app.engine.inputs import NotSelfContained, SecretFound

    sha = _sha(output)
    if _unchanged(row, sha):
        return None
    evidence = {**evidence, "sha256": sha, "checkedAt": _now()}
    data, problems = parse_review(output.read_text(encoding="utf-8-sig"))
    if data is None:
        _change(db, repo, row, REFUSED, reason=f"the review's output does not have the form it needs ({len(problems)} "
                                               "problem(s))", details=problems, evidence=evidence)
        return None
    changed = _changed_outside(rec)
    if changed:
        _change(db, repo, row, REFUSED, reason=f"the review changed {len(changed)} thing(s) besides its output; it may "
                "change no other file. Undo them (git restore, or remove the files), then check again",
                details=changed, evidence=evidence)
        return None
    try:
        outcomes, amended, applied, why_not, rec2 = apply_review(db, repo, rec, data["reorders"], data["amendments"])
    except (SecretFound, NotSelfContained) as error:
        from app.steps.conversion_preparation import problem

        summary, details = problem(error)
        _change(db, repo, row, REFUSED, reason="the inputs with the review's moves and amendments would not pass the "
                "platform's checks: " + summary, details=details, evidence=evidence)
        return None
    from app.auth import actor as actors

    result = {"reorders": outcomes, "amendments": amended, "findings": data["findings"], "applied": applied,
              "notApplied": why_not,
              "accepted": sum(1 for o in outcomes if o["outcome"] == "accepted"),
              "rejected": sum(1 for o in outcomes if o["outcome"] == "rejected"),
              "amendmentsAccepted": sum(1 for a in amended if a["outcome"] == "accepted"),
              "amendmentsRefused": sum(1 for a in amended if a["outcome"] == "refused"),
              "checkedBy": (actors.current() or actors.SYSTEM).label(),
              "head": (rec2 or rec).get("head")}
    _change(db, repo, row, COMPLETED, evidence=evidence, result=result,
            summary=f"conversion {rec['number']}: review completed: {result['accepted']} move(s) accepted, "
                    f"{result['rejected']} rejected, {result['amendmentsAccepted']} amendment(s) accepted, "
                    f"{result['amendmentsRefused']} refused, {len(data['findings'])} finding(s)")
    return rec2


def apply_review(db, repo, rec: dict, moves: list[dict], amendments: list[dict] | None = None
                 ) -> tuple[list[dict], list[dict], bool, str | None, dict | None]:
    """(every move with its outcome; every amendment with its outcome, why and suggested fix; whether the inputs were
    rendered again; why not; the record when it changed). Each amendment is checked on its own (app.engine.inputs.amend):
    a refused one is recorded and the rest apply. The inputs are rendered again, both engines from one model, whenever
    the review proposed a move or an amendment, so the decision sheet records each one; only while the conversion has
    not been run."""
    from app.engine import convert
    from app.engine.inputs import amend, model_for, render

    from app.repositories import owners
    from app.scope import service as scope_service

    with scope_service.as_owner(owners.owner_of(repo, rec)):
        model, repository = model_for(db, repo.engagement_id, repo.slug, rec.get("applied") or [])
    checked = amend.validate(model, amendments or [], moves=moves, lookup=amend.catalog_lookup(db, repo.engagement_id),
                             root=convert.checkout_of(db, repo, rec),
                             vocabulary=model.get("vocabulary"))
    model["reorders"] = moves
    outcomes = render.reorder_outcomes(model)
    if not moves and not checked:
        return outcomes, checked, False, None, None
    worktree = Path(rec["worktree"])
    why = convert.not_run_because(convert.worktree_state(worktree, rec["baseline"]))
    if why:
        return outcomes, checked, False, f"not applied: the conversion counts as run ({why})", None
    return outcomes, checked, True, None, convert.render_again(db, repo, rec, reorders=moves, message=REVIEW_COMMIT,
                                                               amendments=checked)


# ---------------------------------------------------------------- the external preparation

def _check_external(db, repo, rec, row, done: Path, evidence: dict, config) -> dict | None:
    """The external preparation's output folder, once complete: written only there, then the secret and
    self-containedness checks, then committed by the platform on the branch, for the conversion."""
    from app.engine import convert, external
    from app.engine.inputs import secrets, selfcontained

    folder = Path(rec["worktree"]) / external.OUTPUT_DIR
    files = {f.relative_to(rec["worktree"]).as_posix(): f for f in sorted(folder.rglob("*")) if f.is_file()}
    sha = hashlib.sha256("".join(f"{p}\0{_sha(f)}\n" for p, f in files.items()).encode("utf-8")).hexdigest()
    if _unchanged(row, sha):
        return None
    evidence = {**evidence, "sha256": sha, "checkedAt": _now()}
    if config.problems:
        _change(db, repo, row, REFUSED, reason="the external preparation is not configured so it can be used",
                details=config.problems, evidence=evidence)
        return None
    changed = _changed_outside(rec)
    if changed:
        _change(db, repo, row, REFUSED, reason=f"scope check: the external preparation changed {len(changed)} thing(s) "
                "outside its output folder; it may write only there. Undo them, then check again",
                details=changed, evidence=evidence)
        return None
    texts = {}
    for path, f in files.items():
        try:
            texts[path] = f.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            _change(db, repo, row, REFUSED, reason=f"{path} is not UTF-8 text: the output must be text the conversion "
                    "can read", evidence=evidence)
            return None
    from app.engine import convert

    root = convert.checkout_of(db, repo, rec)
    found = secrets.check(texts, root)
    if found:
        _change(db, repo, row, REFUSED, reason=f"secret check: {len(found)} finding(s) in the output; name a secret by its "
                "file, key and line instead of quoting it, or press Redact and keep",
                details=[f"{f['file']}: {f['check']} ({f['detail']})" for f in found],
                evidence={**evidence, "refusedBy": SECRET_CHECK})
        return None
    evidence.pop("refusedBy", None)
    loose = selfcontained.check(texts, selfcontained.vocabulary(db), root)
    if loose:
        _change(db, repo, row, REFUSED, reason=f"self-containedness check: {len(loose)} finding(s) in the output; it may "
                "refer to nothing outside this repository",
                details=[f"{f['file']}:{f['line']}: {f['check']} ({f['match']})" for f in loose], evidence=evidence)
        return None
    rec2 = convert.keep_external_output(db, repo, rec, sorted(files))
    result = {"skill": config.skill, "name": config.label, "plugins": config.plugins,
              "promptChecksums": external.checksums(config), "at": _now(), "files": sorted(files),
              "kept": "in the worktree's stage folder, ignored by git: never committed",
              "redacted": evidence.get("redacted") or []}
    _change(db, repo, row, COMPLETED, evidence=evidence, result=result,
            summary=f"conversion {rec['number']}: external preparation completed: {len(files)} file(s) kept"
                    + (f", {len(result['redacted'])} secret(s) redacted" if result["redacted"] else ""))
    return rec2


SECRET_CHECK = "secret check"


def redact_external(db: Session, repo: models.Repository, number: int, if_match: str | None) -> dict:
    """"Redact and keep" (2026-12-03): an external preparation's output refused by the secret check has every secret
    replaced by where it is ("[not copied: <file>, <key>, line <n>]"), in place, so the refused text is gone from the
    worktree; then it is checked again, every check, and kept when it passes. The record lists what was redacted, never
    a value. Version-checked; only for an output the secret check refused."""
    from app.auth import versions
    from app.engine import convert, external
    from app.engine.inputs import secrets

    rec = convert.record(repo.engagement_id, repo.slug, number)
    if rec is None:
        raise StageNotFound(f"{repo.slug} has no conversion {number}")
    config = external.current(db)
    if EXTERNAL not in present(config.enabled):
        raise StageNotFound(f"conversion {number} has no stage '{EXTERNAL}'")
    rows = ensure(db, repo, rec, config.enabled)
    row = rows[EXTERNAL]
    versions.check(db, row.version, if_match, "repository", str(repo.id), "the external preparation stage")
    if row.status != REFUSED or (row.evidence or {}).get("refusedBy") != SECRET_CHECK:
        raise ValueError("only an output the secret check refused can be redacted")
    worktree = Path(rec["worktree"])
    folder = worktree / external.OUTPUT_DIR
    files = {f.relative_to(worktree).as_posix(): f for f in sorted(folder.rglob("*")) if f.is_file()}
    texts = {p: f.read_bytes().decode("utf-8") for p, f in files.items()}          # its own line endings, kept
    from app.engine import convert

    redacted, done = secrets.redact_output(texts, convert.checkout_of(db, repo, rec))
    for path, text in redacted.items():
        if text != texts[path]:
            files[path].write_text(text, encoding="utf-8", newline="")
    row.evidence = {**(row.evidence or {}), "redacted": [*((row.evidence or {}).get("redacted") or []), *done]}
    db.flush()
    check(db, repo, rec)
    return view(rows[EXTERNAL])


# ---------------------------------------------------------------- the conversion

def _check_conversion(db, repo, rec: dict, row, before_done: bool) -> None:
    """The conversion: in progress once its marker exists or its branch has the engine's work; completed when a
    verification of the branch's current head is PROVEN, refused (with its reasons) when it is not."""
    from app.engine import convert

    worktree = Path(rec["worktree"])
    s = convert.status(rec)
    v = s["verification"]
    evidence = dict(row.evidence or {})
    started = (worktree / marker_path(CONVERSION)).is_file() or s["state"] != "prepared"
    if v and s["verificationIsCurrent"]:
        evidence.update(verifiedAt=v.get("verifiedAt"), tip=v.get("tip"), verdict=v.get("verdict"))
        if v.get("verdict") == "PROVEN":
            if row.status != COMPLETED:
                _change(db, repo, row, COMPLETED, evidence=evidence)
        elif row.status != REFUSED or (row.evidence or {}).get("tip") != v.get("tip"):
            _change(db, repo, row, REFUSED, reason=f"verified {v.get('verdict')}", details=list(v.get("reasons") or []),
                    evidence=evidence)
        return
    if row.status == COMPLETED:
        # The branch moved on since its PROVEN verification: in progress again, until verified again.
        _change(db, repo, row, IN_PROGRESS, evidence=evidence, summary=f"conversion {rec['number']}: conversion in "
                "progress again: the branch moved on since its verification")
    elif started and row.status == WAITING:
        _change(db, repo, row, IN_PROGRESS, evidence=evidence)


# ---------------------------------------------------------------- runbooks

def marker_command(rec: dict, stage: str) -> str:
    sep = "\\" if "\\" in rec["worktree"] else "/"
    target = rec["worktree"] + sep + marker_path(stage).replace("/", sep)
    return f"New-Item -ItemType File -Force -Path '{target}' | Out-Null"


def review_message(engine: str) -> str:
    """The first message of the review, for one engine: where its skill is, and what it may change."""
    from app.engine import engines
    from app.engine.inputs import claude

    skill = (f"the skill `{paths.REVIEW_SKILL}` (`{claude.skill_path(paths.REVIEW_SKILL)}`)" if engine == engines.CLAUDE
             else f"the skill in `{paths.SKILLS_DIR}/{paths.REVIEW_SKILL}.md`")
    return (f"Review this prepared conversion with {skill}. Do not convert anything and change no file: write only "
            f"`{REVIEW_OUTPUT}`, as the skill says. Ask me when the code and the inputs do not settle something, and agree "
            "each amendment with me before you write it. Tell me when you are done, with the number of moves, amendments "
            "and findings.")


def review_section(rec: dict, engine: str) -> str:
    from app.engine import convert, engines

    worktree = rec["worktree"]
    if engine == engines.CLAUDE:
        open_it = ("Open a terminal at the worktree's root and start Claude Code there (or open that folder in VS Code "
                   "with the Claude Code extension). Start it in the worktree, not above it:\n\n"
                   f"   ```powershell\n   cd '{worktree}'\n   claude\n   ```")
    else:
        open_it = (f"Open the worktree's folder `{worktree}` in VS Code, or `{convert.solution_path(rec)}` in Visual "
                   "Studio, with GitHub Copilot Chat in agent mode.")
    return "\n".join([
        f"## Review, with {engines.name(engine)}",
        "",
        "Optional, before the conversion: an assistant reads what the conversion will be told and the in-scope code, and "
        "proposes moves in the order of the work items, amendments to this conversion's instructions (a correction to a "
        "work item's text, a file taken out of a work item, a work item for places nothing covers), each agreed with you "
        "first, and findings, each with its evidence. It changes nothing else. To leave it out, press **Skip** on the "
        "Conversion tab and give the reason.",
        "",
        "1. Mark the start, in PowerShell:",
        "",
        f"   ```powershell\n   {marker_command(rec, REVIEW)}\n   ```",
        "",
        "   The Conversion tab shows the review as in progress once it exists.",
        f"2. {open_it}",
        "3. Send this message:",
        "",
        "```text", review_message(engine), "```",
        "",
        "4. Answer its questions, and agree or decline each amendment it proposes: it writes only the ones you agree, "
        "with your name. It writes `" + REVIEW_OUTPUT + "` and says it is done.",
        "5. On the Conversion tab, press **Check result**. The platform checks the file and that nothing else changed. "
        "Each move is checked against the order's fixed rules, and each amendment against the conversion's scope, the "
        "same rules and the secret and self-containedness checks; the accepted ones are applied to both assistants' "
        "inputs, for this conversion only, and every move and amendment, accepted or refused with the reason, is recorded "
        "in the decision sheet. Each accepted amendment names the platform fix it suggests, on the tab and in the export "
        "of suggested fixes. Findings are shown on the tab, for you to act on; none is applied. A refused output names "
        "the reason: have it corrected, then press **Check result** again.",
        ""])


def external_section(rec: dict, config) -> str:
    """The external preparation's runbook section, built from the preparation prompt file. It names no step of any one
    tool beyond how to invoke the skill, which the prompt gives."""
    from app.engine import external

    head = f"## {config.label}"
    if config.problems:
        return "\n".join([head, "", "Not available as configured:", "", *[f"- {p}" for p in config.problems], "",
                          "Fix backend/.env and restart the backend, or press **Skip** on the Conversion tab and give "
                          "the reason.", ""])
    return "\n".join([
        head, "",
        f"After the review: {config.label} prepares this conversion further, in the tool you use it with. It writes only "
        f"into `{external.OUTPUT_DIR}/`, which git ignores: its output stays in the worktree and is never committed. To "
        "leave it out, press **Skip** on the Conversion tab and give the reason; its output is deleted then.", "",
        "It names every configuration value by its file, key and line (for example `src/App/Web.config, "
        "connectionStrings/Orders, line 12`) and never copies one: a connection string, password, token or key copied "
        "into the output refuses it. The message below says so.", "",
        "1. Mark the start, in PowerShell:", "",
        f"   ```powershell\n   {marker_command(rec, EXTERNAL)}\n   ```", "",
        f"2. Open the worktree's folder `{rec['worktree']}` in the tool you use with {config.label}.",
        "3. Send this message, exactly:", "",
        "```text", external.preparation_message(config), "```", "",
        f"4. Answer its questions. It writes `{external.DONE_FILE}` last.",
        "5. On the Conversion tab, press **Check result**. Its output must pass the secret, self-containedness and scope "
        "checks (written only inside its folder, nothing else changed); then the platform keeps it in the worktree for "
        "the conversion, never committed, and records the skill, the prompt files' checksums, each file's checksum and "
        "the time. A refused output names the reason: have it corrected, then press **Check result** again. One refused "
        "only for its secrets can be kept with **Redact and keep**: every secret is replaced by `[not copied: <file>, "
        "<key>, line <n>]`, the output is checked again, and the record lists what was redacted.", ""])


def external_conversion_section(rec: dict, config) -> str:
    """The conversion runbook's section for the external tool, under its display name, built from the conversion prompt
    file."""
    from app.engine import convert, external

    if config.problems:
        return f"## {config.label}\n\nNot available as configured: {'; '.join(config.problems)}.\n"
    return "\n".join([
        f"## {config.label}", "",
        "1. Mark the start, in PowerShell:", "",
        f"   ```powershell\n   {marker_command(rec, CONVERSION)}\n   ```", "",
        f"2. Open the worktree's folder `{rec['worktree']}` in the tool you use with {config.label}.",
        "3. Send this message, exactly:", "",
        "```text", external.conversion_message(config), "```", "",
        f"4. When it reports done, check that each work item was committed on `{rec['branch']}`, then verify: on the "
        f"Conversion tab, **Verify** and choose {config.label}, or run this from `backend`:", "",
        "```powershell", f"{convert.verify_command(rec)} --assistant external", "```",
        ""])


def conversion_marker_step(rec: dict) -> str:
    return ("\n**First, mark the start**, in PowerShell, so the Conversion tab shows the conversion as in progress:\n\n"
            f"```powershell\n{marker_command(rec, CONVERSION)}\n```\n")
