"""Hardcoded path analysis for one repository (docs/38-PATH-CLASSIFICATION.md Part F), in three separate layers:

1. Detection: the existing scanner's paths first (application-fingerprinting's WINDOWS_PATH_LITERAL and
   UNC_PATH_LITERAL signals, with their file, line and key), then app.paths.detect's additional patterns, only for
   what the scanner does not find (other path forms, other files, .NET run-time paths).
2. Usage: each path's uses in the code (app.paths.usage) and the actual usage the rules read from them
   (app.paths.rules). The rules' category is kept in rule_category for comparison only: the category is the LLM's
   (app.paths.llm), PENDING ("Not categorised yet") until the LLM step has run.
3. Validation: PASS / FAIL / REVIEW and the recommendation (app.paths.validate), from the category.

Replaces the repository's rows on every scan, from scratch: every path is "Not categorised yet" again, and the step
path-category-llm asks the LLM about all of them.
"""
import datetime
import uuid
from pathlib import Path, PurePosixPath

from sqlalchemy.orm import Session

from app import models
from app.paths import rules, types, validate
from app.paths.detect import Found, detect, display_value, path_type_of
from app.paths.usage import SourceIndex, find_usage

SCANNER_SIGNALS = ("WINDOWS_PATH_LITERAL", "UNC_PATH_LITERAL")


def _now() -> datetime.datetime:
    return datetime.datetime.now(datetime.timezone.utc)


def _project_finder(db: Session, repository_id):
    """The project a file belongs to: the one whose folder holds it most closely, or None."""
    folders = sorted(((str(PurePosixPath(p.relative_path).parent).strip("."), p.id)
                      for p in db.query(models.Project).filter_by(repository_id=repository_id)),
                     key=lambda f: -len(f[0]))

    def find(file: str):
        for folder, project_id in folders:
            if not folder or file.startswith(folder.rstrip("/") + "/"):
                return project_id
        return None
    return find


def from_scanner(db: Session, repository_id) -> list[Found]:
    """The existing scanner's paths, as recorded by application-fingerprinting."""
    out = []
    for signal in (db.query(models.FingerprintSignal)
                   .filter(models.FingerprintSignal.repository_id == repository_id,
                           models.FingerprintSignal.signal_name.in_(SCANNER_SIGNALS),
                           models.FingerprintSignal.source_path.isnot(None))):
        for entry in signal.evidence or [{}]:
            value = entry.get("matchedValue") or signal.value
            if not value:
                continue
            in_code = signal.source_path.lower().endswith(".cs")
            kind = path_type_of(value) or ("UNC" if signal.signal_name == "UNC_PATH_LITERAL" else "WINDOWS_ABSOLUTE")
            out.append(Found(signal.source_path, entry.get("lineStart"), display_value(value), kind, "literal",
                             None if in_code else entry.get("member"), None,
                             entry.get("declaringType") if in_code else None, "scanner"))
    return out


def detect_paths(db: Session, root: Path, repository_id) -> list[Found]:
    """Scanner first; an additional pattern's path only where the scanner has none at that file, line and value."""
    scanned = from_scanner(db, repository_id)
    seen = {(f.file, f.line, f.value.lower()) for f in scanned}
    extra = [f for f in detect(root) if (f.file, f.line, f.value.lower()) not in seen]
    unique, keys = [], set()
    for f in scanned + extra:
        key = (f.file, f.line, f.value, f.path_type)
        if key not in keys:
            keys.add(key)
            unique.append(f)
    return sorted(unique, key=lambda f: (f.file, f.line or 0, f.value))


def classify_repository(db: Session, repository: models.Repository, step_execution_id=None) -> dict:
    types.refresh(db)
    root = Path(repository.local_path)
    index = SourceIndex(root)
    project_of = _project_finder(db, repository.id)
    now, rows = _now(), []
    for found in detect_paths(db, root, repository.id):
        # Every path, also one resolved at run time: a path no code uses is not shown (reviewer, 27 Nov).
        usage = find_usage(index, path_file=found.file, line=found.line, key=found.key,
                           declaring_type=found.declaring_type)
        uses, access = usage.uses, usage.access
        found.code_name = found.code_name or usage.code_name
        decided = rules.classify(path_type=found.path_type, value=found.value, key=found.key,
                                 code_name=found.code_name,
                                 uses=[rules.Use(tuple(u.calls), u.in_class) for u in uses])
        row = models.HardcodedPath(
            id=uuid.uuid4(), repository_id=repository.id, project_id=project_of(found.file), file_path=found.file,
            line=found.line, original_value=found.value, path_type=found.path_type, resolution=found.resolution,
            detected_by=found.detected_by, config_key=found.key, code_name=found.code_name, access=access,
            uses=[u.as_dict(False) for u in uses], category=types.PENDING, method="pending",
            actual_usage=decided.actual_usage, reason="", rule_category=decided.category,
            rule_reason=decided.reason, step_execution_id=step_execution_id, classified_at=now)
        verdict = validate.validate(category=row.category, path_type=row.path_type)
        row.status, row.recommendation = verdict.status, verdict.recommendation
        rows.append(row)

    db.query(models.HardcodedPath).filter_by(repository_id=repository.id).delete()
    db.flush()
    db.add_all(rows)
    scan = db.get(models.HardcodedPathScan, repository.id)
    if scan is None:
        db.add(models.HardcodedPathScan(repository_id=repository.id, scanned_at=now, paths_found=len(rows)))
    else:
        scan.scanned_at, scan.paths_found = now, len(rows)
    db.flush()
    return artifact(rows)


def artifact(rows: list[models.HardcodedPath]) -> dict:
    """The seven agreed fields per path, plus the counts."""
    names, type_names = types.display_names(), types.path_type_names()

    def count(attribute: str) -> dict[str, int]:
        out: dict[str, int] = {}
        for r in rows:
            out[getattr(r, attribute)] = out.get(getattr(r, attribute), 0) + 1
        return dict(sorted(out.items()))

    return {
        "summary": {"paths": len(rows), "byCategory": count("category"), "byStatus": count("status"),
                    "byMethod": count("method")},
        "paths": [{
            "sourceFile": r.file_path, "detectedPath": r.original_value,
            "pathType": type_names.get(r.path_type, r.path_type), "category": names.get(r.category, r.category),
            "actualUsage": r.actual_usage, "status": r.status, "recommendation": r.recommendation,
        } for r in sorted(rows, key=lambda r: (r.file_path, r.line or 0, r.original_value))],
    }
