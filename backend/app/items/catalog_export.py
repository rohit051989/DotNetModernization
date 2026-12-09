"""Item catalog export — one file per item, for review and history in git.

The database is authoritative for the catalog (app/items/baseline.py,
28-ITEM Part V). This exports `catalog_items`, `item_resolutions` and
`resolution_derivations` as `catalog/items/<item-id>.yaml`: the item, its
resolutions, and each resolution's derivations. One file per item keeps git
diffs small and merge conflicts rare.

**Deterministic.** Keys sorted at every level; resolutions sorted by id,
derivations by dependent item; items in id order; detection exactly as
stored. An unchanged catalog exports byte-identically.

**Content only.** Exactly the baseline content of each row
(baseline.CONTENT_FIELDS): no `seeded_hash`, no computed columns (readiness,
version), no timestamps. A soft-deleted row is exported with
`deleted: true` and its `deleted_by` — a deletion, and why, is a reviewable
change. Engagement data
(decisions, scope) is client data, not catalog content, and never exported.

**Staleness.** `status` compares the database's items with the content of
the export files in catalog/items/ — what the files say, not when they were
written — so an item that matches the files never counts as changed, however
it got there (an export, an update that shipped the files, a seed that
corrected the database). For the master catalog view and the dashboard, cached
against a change counter the database advances on every catalog write and the
files' own listing (`cached_status`), so a dashboard poll is a cache read.
Each export into the repository is still recorded (catalog_exports), for the
time it ran. Nothing exports automatically: writing into the repository from a
web request would couple the running server to the working tree, so a person
exports and commits.

**Installations.** A platform folder with a PLATFORM_SOURCE.json is an
installation, not our development repository (app.experiment.instrument). Its
files change only through updates: a commit in the client's repository would
make the next update refuse. So there, nothing exports into the platform
folder; items edited on the installation are listed as local edits, and
exported to a folder outside it (`--changed`, default RUNS_DIR/catalog-edits),
to send upstream.

**One-way.** The export is for review and history, not a second place to
edit. `import` exists to bootstrap a new environment: onto an empty catalog
it inserts every row; onto a non-empty one it goes through
baseline.seed_row like any seed — inserting missing rows, updating rows not
edited since they were seeded, and reporting a conflict on an edited row,
never overwriting it.

**Signal support per tech stack.** Every `signal_tech_stack_support` row is exported, one file per tech stack, as
`tech-stacks/<tech-stack-id>.yaml` inside the export folder (a subfolder, so the item files' `*.yaml` listing never
sees it). An import seeds support from those files first; the copies inside an item's `tech_stacks` block are kept for
review and are imported only for a row no stack file carries (an export older than the stack files). Two items whose
copies of one row disagree are reported, and the first in item order is kept.

    python -m app.items.catalog_export export [--out DIR]           # default: <repo>/catalog/items
    python -m app.items.catalog_export export --changed [--out DIR] # only the items that differ from the files;
                                                                    # on an installation, the only export allowed
    python -m app.items.catalog_export import [--from DIR] [--dry-run]
    python -m app.items.catalog_export roundtrip                    # export, import into a fresh database, export, compare
"""

import argparse
import hashlib
import io
import os
import subprocess
import sys
import threading
import zipfile
from pathlib import Path

import yaml
from sqlalchemy import text
from sqlalchemy.orm import Session

from app import models
from app.items import baseline, defaults, impact_rules, readiness
from app.items.detection import referenced_signal_names, validate_detection

REPO_ROOT = Path(__file__).resolve().parents[3]
EXPORT_COMMAND = "python -m app.items.catalog_export export"
CHANGED_COMMAND = "python -m app.items.catalog_export export --changed"
SOURCE_FILE = "PLATFORM_SOURCE.json"     # app.experiment.instrument.SOURCE_FILE
DEFAULT_DIR = REPO_ROOT / "catalog" / "items"
ZIP_PREFIX = "catalog/items/"
IMPORTED_BY = "catalog import"
SUPPORT_FOLDER = "tech-stacks"           # <export folder>/tech-stacks/<tech-stack-id>.yaml


# ---------- rendering ----------


class _Dumper(yaml.SafeDumper):
    """Deterministic, diff-friendly YAML: no aliases, multi-line text as
    literal blocks, no line folding."""

    def ignore_aliases(self, data):
        return True


def _str(dumper, value: str):
    style = "|" if "\n" in value else None
    return dumper.represent_scalar("tag:yaml.org,2002:str", value, style=style)


_Dumper.add_representer(str, _str)


def render(document: dict) -> str:
    return yaml.dump(document, Dumper=_Dumper, sort_keys=True, allow_unicode=True, default_flow_style=False, width=4096)


# ---------- export ----------


def _without(values: dict, *fields: str) -> dict:
    return {k: v for k, v in values.items() if k not in fields}


def _exported(row, *omit: str) -> dict:
    """A row's exported content: its baseline content, and for a
    soft-deleted row why it was deleted (`deleted_by`) — the reason is
    reviewable history, and a bootstrap must keep it. Not part of the seed
    baseline: a reseed never changes it."""
    values = _without(baseline.content(row), *omit)
    if row.deleted_at is not None:
        values["deleted_by"] = row.deleted_by
    return values


def documents(db: Session) -> list[tuple[models.CatalogItem, dict]]:
    """(item, document) for every item, soft-deleted included, in id order:
    the item's content, its resolutions' and their derivations'. Nested rows
    omit what nesting already says (item_id, resolution_id). Three queries
    for the whole catalog — the dashboard computes staleness on every poll."""
    derivations_by_resolution: dict[str, list[dict]] = {}
    for row in db.query(models.ResolutionDerivation).order_by(
            models.ResolutionDerivation.resolution_id, models.ResolutionDerivation.dependent_item_id):
        derivations_by_resolution.setdefault(row.resolution_id, []).append(
            {"dependent_item_id": row.dependent_item_id, **_exported(row, "item_id")})
    resolutions_by_item: dict[str, list[dict]] = {}
    for resolution in db.query(models.ItemResolution).order_by(models.ItemResolution.item_id, models.ItemResolution.id):
        resolutions_by_item.setdefault(resolution.item_id, []).append({
            "id": resolution.id, **_exported(resolution, "item_id"),
            "derivations": derivations_by_resolution.get(resolution.id, []),
        })
    tech_stacks_by_item = _tech_stack_blocks(db)
    return [(item, {"id": item.id, **_exported(item), "resolutions": resolutions_by_item.get(item.id, []),
                    # Present only for an item that has bindings, so every legacy item exports exactly as before.
                    **({"tech_stacks": tech_stacks_by_item[item.id]} if item.id in tech_stacks_by_item else {})})
            for item in db.query(models.CatalogItem).order_by(models.CatalogItem.id)]


def _tech_stack_blocks(db: Session) -> dict[str, dict]:
    """{item id: {tech stack id: block}}: each binding with its variants (by resolution id) and the signal support of
    the signals its detection reads (docs/DATA-MODEL-MULTI-TECH-STACK.html, section 7). Keys sort on render, so the
    export stays deterministic."""
    variants: dict[tuple, dict] = {}
    for variant in db.query(models.ResolutionTechStackVariant).order_by(
            models.ResolutionTechStackVariant.item_id, models.ResolutionTechStackVariant.tech_stack_id,
            models.ResolutionTechStackVariant.resolution_id):
        variants.setdefault((variant.item_id, variant.tech_stack_id), {})[variant.resolution_id] = _exported(
            variant, "item_id")
    support = {(row.tech_stack_id, row.signal_name): row for row in db.query(models.SignalTechStackSupport)}
    blocks: dict[str, dict] = {}
    for binding in db.query(models.ItemTechStackBinding).order_by(
            models.ItemTechStackBinding.item_id, models.ItemTechStackBinding.tech_stack_id):
        block = _exported(binding)
        mine = variants.get((binding.item_id, binding.tech_stack_id))
        if mine:
            block["variants"] = mine
        rows = {name: baseline.content(support[(binding.tech_stack_id, name)])
                for name in sorted(referenced_signal_names(binding.detection))
                if (binding.tech_stack_id, name) in support}
        if rows:
            block["signal_support"] = rows
        blocks.setdefault(binding.item_id, {})[binding.tech_stack_id] = block
    return blocks


def export_files(db: Session) -> dict[str, str]:
    """{"<item-id>.yaml": text} for every item, soft-deleted included."""
    return {f"{item.id}.yaml": render(document) for item, document in documents(db)}


def support_files(db: Session) -> dict[str, str]:
    """{"<tech-stack-id>.yaml": text}: every signal support row of each tech stack, whether or not an item reads it."""
    stacks: dict[str, dict] = {}
    for row in db.query(models.SignalTechStackSupport).order_by(models.SignalTechStackSupport.tech_stack_id,
                                                               models.SignalTechStackSupport.signal_name):
        stacks.setdefault(row.tech_stack_id, {})[row.signal_name] = baseline.content(row)
    return {f"{stack}.yaml": render({"tech_stack_id": stack, "signal_support": rows}) for stack, rows in stacks.items()}


def read_support(in_dir: Path = DEFAULT_DIR) -> dict[str, str]:
    """The tech stack files of an export folder; empty for an export made before they existed."""
    folder = in_dir / SUPPORT_FOLDER
    return {path.name: path.read_text(encoding="utf-8") for path in sorted(folder.glob("*.yaml"))} if folder.is_dir() else {}


def _write_support(db: Session, out_dir: Path, report: dict) -> None:
    files = support_files(db)
    folder = out_dir / SUPPORT_FOLDER
    if files:
        folder.mkdir(exist_ok=True)
    for name, content in files.items():
        path, data = folder / name, content.encode("utf-8")
        if not (path.exists() and path.read_bytes() == data):
            path.write_bytes(data)
            report["written"].append(f"{SUPPORT_FOLDER}/{name}")
    for path in sorted(folder.glob("*.yaml")) if folder.is_dir() else []:
        if path.name not in files:
            path.unlink()
            report["removed"].append(f"{SUPPORT_FOLDER}/{path.name}")


# ---------- staleness ----------


def _sha(text_: str) -> str:
    return hashlib.sha256(text_.encode("utf-8")).hexdigest()


def installation() -> bool:
    """True on an installation: a platform folder with a PLATFORM_SOURCE.json (written by every copy of the platform
    into a client's repository, never present in our development repository). Its files change only through
    updates, so nothing is ever exported into it."""
    return (REPO_ROOT / SOURCE_FILE).is_file()


def changed_dir() -> Path:
    """Where an installation's local edits are exported by default: outside the platform folder, under RUNS_DIR."""
    from app.config import settings

    return settings.runs_path / "catalog-edits"


def item_states(db: Session) -> dict[str, dict]:
    """{item_id: {"content", "hash", "deleted", "name"}}: the content is the item's exported file, parsed back, so
    it compares with a file's content whatever its line endings or formatting."""
    states = {}
    for item, document in documents(db):
        rendered = render(document)
        states[item.id] = {"content": yaml.safe_load(rendered), "hash": _sha(rendered),
                           "deleted": item.deleted_at is not None, "name": item.name}
    return states


def file_contents(in_dir: Path) -> dict[str, dict]:
    """{item_id: parsed content} of every <item-id>.yaml in the export folder. A file that does not parse counts as
    content no item can match."""
    contents = {}
    for path in sorted(in_dir.glob("*.yaml")) if in_dir.is_dir() else []:
        try:
            contents[path.stem] = yaml.safe_load(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, yaml.YAMLError):
            contents[path.stem] = {"unreadable": str(path)}
    return contents


def catalog_hash(states: dict[str, dict]) -> str:
    return _sha("\n".join(f"{item_id} {state['hash']}" for item_id, state in sorted(states.items())))


def record_export(db: Session, out_dir: Path, states: dict[str, dict]) -> models.CatalogExport:
    row = models.CatalogExport(
        catalog_hash=catalog_hash(states), item_count=len(states), out_dir=str(out_dir),
        items={item_id: {"hash": state["hash"], "deleted": state["deleted"]} for item_id, state in sorted(states.items())},
    )
    db.add(row)
    db.flush()
    return row


def status(db: Session) -> dict:
    """Which items differ from the content of the export files in catalog/items/. Read-only — never exports. Each
    changed item is `added` (no file), `deleted` (soft-deleted, its file not; or a file with no item at all) or
    `edited` (its file would differ; a restore is an edit). Timestamps and the export record play no part: an item
    that matches its file is never changed. On an installation the changes are the operator's local edits, and the
    command exports them outside the platform folder."""
    last = db.query(models.CatalogExport).order_by(models.CatalogExport.id.desc()).first()
    current = item_states(db)
    files = file_contents(DEFAULT_DIR)
    changes = []
    for item_id, state in sorted(current.items()):
        content = files.get(item_id)
        if content is None:
            change = "added"
        elif state["content"] == content:
            continue
        elif state["deleted"] and not (isinstance(content, dict) and content.get("deleted")):
            change = "deleted"
        else:
            change = "edited"
        changes.append({"item_id": item_id, "item_name": state["name"], "change": change})
    for item_id in sorted(set(files) - set(current)):
        changes.append({"item_id": item_id, "item_name": None, "change": "deleted"})
    changes.sort(key=lambda c: c["item_id"])
    on_installation = installation()
    return {
        "last_export": None if last is None else {
            "exported_at": last.exported_at, "catalog_hash": last.catalog_hash, "item_count": last.item_count,
        },
        "current_hash": catalog_hash(current),
        "is_current": not changes,
        "changed": len(changes),
        "changes": changes,
        "installation": on_installation,
        "command": f'{CHANGED_COMMAND} --out "{changed_dir()}"' if on_installation else EXPORT_COMMAND,
    }


def _inside_platform(out_dir: Path) -> bool:
    return out_dir.resolve().is_relative_to(REPO_ROOT.resolve())


def write(db: Session, out_dir: Path = DEFAULT_DIR) -> dict:
    """Writes the export into `out_dir`, which it owns: a .yaml file there
    for an item that no longer exists is removed. Bytes are written as-is
    (LF line endings), so an unchanged catalog leaves every file untouched.
    An export into the repository's catalog/items/ is recorded
    (catalog_exports), for the time it ran; an export anywhere else is not.
    On an installation, an export anywhere inside the platform folder is
    refused (ValueError). Flushes; the caller commits."""
    if installation() and _inside_platform(out_dir):
        raise ValueError(f"{out_dir} is inside the platform folder of an installation, whose files change only through "
                         f"updates. Export the items edited here to a folder outside it instead: {CHANGED_COMMAND}")
    files = export_files(db)
    out_dir.mkdir(parents=True, exist_ok=True)
    report = {"written": [], "unchanged": 0, "removed": []}
    for name, content in files.items():
        path = out_dir / name
        data = content.encode("utf-8")
        if path.exists() and path.read_bytes() == data:
            report["unchanged"] += 1
            continue
        path.write_bytes(data)
        report["written"].append(name)
    for path in sorted(out_dir.glob("*.yaml")):
        if path.name not in files:
            path.unlink()
            report["removed"].append(path.name)
    _write_support(db, out_dir, report)
    report["recorded"] = False
    if out_dir.resolve() == DEFAULT_DIR.resolve():
        record_export(db, out_dir, {name[: -len(".yaml")]: {"hash": _sha(text_), "deleted": yaml.safe_load(text_)["deleted"]}
                                    for name, text_ in files.items()})
        report["recorded"] = True
    return report


def changed_files(db: Session) -> dict[str, str]:
    """{"<item-id>.yaml": text} for the items that differ from the export files and are still in the database: on
    an installation, the operator's local edits, to send upstream."""
    changed = {c["item_id"] for c in status(db)["changes"] if c["item_name"] is not None}
    return {name: text_ for name, text_ in export_files(db).items() if name[: -len(".yaml")] in changed}


def write_changed(db: Session, out_dir: Path) -> list[str]:
    """Writes only the changed items' files into `out_dir`, outside the platform folder on an installation
    (ValueError otherwise). Removes nothing, records nothing. The names written."""
    if installation() and _inside_platform(out_dir):
        raise ValueError(f"{out_dir} is inside the platform folder of an installation, whose files change only "
                         f"through updates. Choose a folder outside it.")
    files = changed_files(db)
    out_dir.mkdir(parents=True, exist_ok=True)
    for name, content in files.items():
        (out_dir / name).write_bytes(content.encode("utf-8"))
    return sorted(files)


def zip_bytes(files: dict[str, str]) -> bytes:
    """The export as a zip with fixed timestamps and order: the same catalog
    gives the same bytes."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name in sorted(files):
            info = zipfile.ZipInfo(ZIP_PREFIX + name, date_time=(1980, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            archive.writestr(info, files[name].encode("utf-8"))
    return buffer.getvalue()


# ---------- cached status ----------

# The status is a function of the catalog tables and the export files. The
# tables change when a person edits the catalog, a seed runs or the export
# runs: catalog_change_counter is bumped by a trigger on every statement that
# writes any of them, from any process (migration d3b8e5f07a29), inside the
# writer's transaction — so the new version becomes visible together with
# the rows it describes. The files change when an export or an update writes
# them: their listing (name, size, modification time) is part of the key. That
# listing only decides when to recompute; the status itself compares content.
# A poll reads one number and lists one folder. Per server process; sync
# endpoints run on a thread pool, hence the lock.
_cache_lock = threading.Lock()
_cache: dict = {"version": None, "status": None, "computed": 0}


def catalog_version(db: Session) -> int:
    """The committed catalog change counter (or this session's own, if it has
    written catalog rows in its open transaction)."""
    return int(db.execute(text("SELECT version FROM catalog_change_counter WHERE id = 1")).scalar_one())


def _files_listing(in_dir: Path) -> tuple:
    try:
        return tuple((path.name, path.stat().st_size, path.stat().st_mtime_ns) for path in sorted(in_dir.glob("*.yaml")))
    except OSError:
        return ()


def cached_status(db: Session) -> dict:
    """`status`, recomputed only when a catalog row was written, or an export
    file written, since the last computation. The version is read before computing: a
    write committed during the computation moves the version, so the next
    poll recomputes; a stale status is never stored under a current version."""
    version = (catalog_version(db), _files_listing(DEFAULT_DIR))
    with _cache_lock:
        if _cache["version"] == version and _cache["status"] is not None:
            return _cache["status"]
    computed = status(db)
    with _cache_lock:
        _cache.update(version=version, status=computed, computed=_cache["computed"] + 1)
    return computed


def clear_cache() -> None:
    with _cache_lock:
        _cache.update(version=None, status=None)


# ---------- import ----------


def read_files(in_dir: Path = DEFAULT_DIR) -> dict[str, str]:
    return {path.name: path.read_text(encoding="utf-8") for path in sorted(in_dir.glob("*.yaml"))}


def _deleted(values: dict, document: dict) -> dict:
    """A soft-deleted row keeps the reason it was deleted, as exported."""
    if not values.get("deleted"):
        return values
    return {**values, "_deleted_by": document.get("deleted_by") or IMPORTED_BY}


def import_files(db: Session, files: dict[str, str], support: dict[str, str] | None = None) -> dict:
    """Imports exported documents through baseline.seed_row: never
    overwrites a row edited since it was seeded. Items first, then
    resolutions, then derivations (foreign keys). Detection is validated
    against the signal registry exactly as the API does. `support` is the
    export's tech stack files (read_support). Flushes; the caller
    commits. Raises ValueError on a malformed export."""
    registered = {row.name: row.evidence_kind for row in db.query(models.SignalRegistryEntry)}
    if not registered:
        raise ValueError("signal_registry_entries is empty: seed the signal registry before importing the catalog")
    documents = []
    for name, content in sorted(files.items()):
        document = yaml.safe_load(content)
        if f"{document.get('id')}.yaml" != name:
            raise ValueError(f"{name}: holds item '{document.get('id')}'; the file name must be <item-id>.yaml")
        documents.append(document)

    report = baseline.new_report()
    report["mode"] = "bootstrap (empty catalog)" if db.query(models.CatalogItem).first() is None else "merge (seed_row)"
    item_fields = baseline.CONTENT_FIELDS[models.CatalogItem]
    for document in documents:
        # Optional fields (engine_guidance) are absent when empty.
        values = {field: document[field] for field in item_fields if field in document}
        values["detection"], _warnings = validate_detection(values["scope"], values["detection"], registered)
        existing = db.get(models.CatalogItem, document["id"])
        before = (existing.detection, existing.scope) if existing is not None else None
        item, outcome = baseline.seed_row(db, models.CatalogItem, {"id": document["id"]}, _deleted(values, document), report)
        if outcome == "updated" and before != (item.detection, item.scope):
            item.version += 1
    db.flush()
    for document in documents:
        readiness.recompute_item(db, db.get(models.CatalogItem, document["id"]))

    resolution_fields = [f for f in baseline.CONTENT_FIELDS[models.ItemResolution] if f != "item_id"]
    for document in documents:
        for resolution in document.get("resolutions", []):
            # Optional fields (impact_rules, engine_guidance) are absent when empty.
            values = {"item_id": document["id"], **{field: resolution[field] for field in resolution_fields if field in resolution}}
            impact_rules.checked(values.get("impact_rules"), f"{document['id']}.yaml resolution {resolution['id']}")
            baseline.seed_row(db, models.ItemResolution, {"id": resolution["id"]}, _deleted(values, resolution), report)
    db.flush()

    derivation_fields = [f for f in baseline.CONTENT_FIELDS[models.ResolutionDerivation] if f != "item_id"]
    for document in documents:
        for resolution in document.get("resolutions", []):
            for derivation in resolution.get("derivations", []):
                key = {"resolution_id": resolution["id"], "dependent_item_id": derivation["dependent_item_id"]}
                values = {"item_id": document["id"], **{field: derivation[field] for field in derivation_fields}}
                baseline.seed_row(db, models.ResolutionDerivation, key, _deleted(values, derivation), report)
    db.flush()
    _import_tech_stacks(db, documents, registered, report, support or {})
    db.flush()
    defaults.check(db, "catalog import")
    return report


def _import_tech_stacks(db: Session, documents: list[dict], registered: dict, report: dict,
                        support_documents: dict[str, str]) -> None:
    """The tech stack files' signal support, then the per tech stack blocks: bindings, then their variants
    (resolutions exist by now), then the support copies no stack file carried. Each goes through baseline.seed_row, so
    a reseed never overwrites an edited row (rule 10)."""
    binding_fields = baseline.CONTENT_FIELDS[models.ItemTechStackBinding]
    variant_fields = [f for f in baseline.CONTENT_FIELDS[models.ResolutionTechStackVariant] if f != "item_id"]
    support_fields = baseline.CONTENT_FIELDS[models.SignalTechStackSupport]
    seen: dict[tuple[str, str], tuple[dict, str]] = {}       # (stack, signal) -> (values, where they came from)
    for name, content in sorted(support_documents.items()):
        stack_document = yaml.safe_load(content) or {}
        stack_id = stack_document.get("tech_stack_id")
        if f"{stack_id}.yaml" != name:
            raise ValueError(f"{SUPPORT_FOLDER}/{name}: holds tech stack '{stack_id}'; the file name must be "
                             "<tech-stack-id>.yaml")
        for signal_name, row in sorted((stack_document.get("signal_support") or {}).items()):
            values = {field: row[field] for field in support_fields}
            baseline.seed_row(db, models.SignalTechStackSupport, {"signal_name": signal_name, "tech_stack_id": stack_id},
                              values, report)
            seen[(stack_id, signal_name)] = (values, f"{SUPPORT_FOLDER}/{name}")
    for document in documents:
        for stack_id, block in sorted((document.get("tech_stacks") or {}).items()):
            where = f"{document['id']}.yaml tech stack {stack_id}"
            values = {field: block[field] for field in binding_fields if field in block}
            values["detection"], _warnings = validate_detection(document["scope"], values["detection"], registered)
            baseline.seed_row(db, models.ItemTechStackBinding, {"item_id": document["id"], "tech_stack_id": stack_id},
                              _deleted(values, block), report)
            db.flush()
            for resolution_id, variant in sorted((block.get("variants") or {}).items()):
                variant_values = {"item_id": document["id"],
                                  **{field: variant[field] for field in variant_fields if field in variant}}
                impact_rules.checked(variant_values.get("impact_rules"), f"{where} variant {resolution_id}")
                baseline.seed_row(db, models.ResolutionTechStackVariant,
                                  {"resolution_id": resolution_id, "tech_stack_id": stack_id},
                                  _deleted(variant_values, variant), report)
            for signal_name, support in sorted((block.get("signal_support") or {}).items()):
                values = {field: support[field] for field in support_fields}
                first = seen.get((stack_id, signal_name))
                if first is not None:
                    if first[0] != values and not first[1].startswith(SUPPORT_FOLDER):
                        report.setdefault("warnings", []).append(
                            f"{where}: its copy of the support of '{signal_name}' differs from {first[1]}'s; "
                            f"{first[1]}'s is kept")
                    continue
                baseline.seed_row(db, models.SignalTechStackSupport,
                                  {"signal_name": signal_name, "tech_stack_id": stack_id}, values, report)
                seen[(stack_id, signal_name)] = (values, f"{document['id']}.yaml")
    # Readiness is computed, never taken from a file: each binding from its signals' support, then the item's rollup.
    db.flush()
    for document in documents:
        if document.get("tech_stacks"):
            readiness.recompute_item(db, db.get(models.CatalogItem, document["id"]))


# ---------- round trip ----------


def roundtrip() -> bool:
    """Export the platform's schema, import into a fresh scratch schema in the same database (created, migrated,
    signal registry seeded, then dropped), export again, compare byte for byte. Returns whether the two exports
    are identical."""
    from app.db import SessionLocal, make_engine
    from app.items import registry
    from app.seed.reproduce import Scratch
    from app.seed.seed_data import _load

    with SessionLocal() as db:
        first = export_files(db)
        first_support = support_files(db)

    with Scratch("catalog_roundtrip") as scratch:
        print(f"Fresh schema {scratch.name} created")
        env = {**os.environ, "DB_SCHEMA": scratch.name}
        subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], cwd=Path(__file__).resolve().parents[2],
                       env=env, check=True, capture_output=True)
        print("  migrated to head")
        scratch.engine = make_engine(scratch.url)
        with Session(scratch.engine) as db:
            registry.sync_from_registry_files(db, _load("extractors.yaml")["extractors"], _load("anticipated_signals.yaml")["signals"])
            db.commit()
            print("  signal registry seeded (no catalog rows)")
            report = import_files(db, first, first_support)
            db.commit()
            print(f"  imported, {report['mode']}: {baseline.summary(report)}")
        with Session(scratch.engine) as db:
            second = export_files(db)
            second_support = support_files(db)
    print(f"Fresh schema {scratch.name} dropped")

    first = {**first, **{f"{SUPPORT_FOLDER}/{n}": v for n, v in first_support.items()}}
    second = {**second, **{f"{SUPPORT_FOLDER}/{n}": v for n, v in second_support.items()}}
    identical = first == second
    print(f"First export: {len(first)} files, {sum(len(t.encode()) for t in first.values())} bytes; "
          f"second export: {len(second)} files, {sum(len(t.encode()) for t in second.values())} bytes")
    print("Byte-identical: " + ("yes" if identical else "NO"))
    if not identical:
        for name in sorted(set(first) | set(second)):
            if first.get(name) != second.get(name):
                print(f"  differs: {name}")
    return identical


# ---------- CLI ----------


def main() -> None:
    from app.db import SessionLocal

    parser = argparse.ArgumentParser(description="Export the item catalog for review in git; import only to bootstrap.")
    commands = parser.add_subparsers(dest="command", required=True)
    export = commands.add_parser("export", help="Write catalog/items/<item-id>.yaml")
    export.add_argument("--out", type=Path, default=None,
                        help="Default: catalog/items in the repository; with --changed, RUNS_DIR/catalog-edits.")
    export.add_argument("--changed", action="store_true",
                        help="Only the items that differ from the files in catalog/items, to send upstream. On an "
                             "installation, the only export allowed, and only outside the platform folder.")
    imported = commands.add_parser("import", help="Import an export; never overwrites an edited row")
    imported.add_argument("--from", dest="source", type=Path, default=DEFAULT_DIR)
    imported.add_argument("--dry-run", action="store_true", help="Report what would change and write nothing.")
    commands.add_parser("roundtrip", help="Export, import into a fresh database, export, compare")
    args = parser.parse_args()

    if args.command == "roundtrip":
        sys.exit(0 if roundtrip() else 1)
    with SessionLocal() as db:
        from app.auth import service as auth

        # Writing the catalog's files, or importing them into the catalog, is for admins.
        auth.cli_actor(db, admin=True)
        if args.command == "export" and (args.changed or installation()):
            if not args.changed:
                raise SystemExit("This platform folder is an installation (it has a PLATFORM_SOURCE.json): its files "
                                 "change only through updates, so nothing is exported into it, and nothing is "
                                 "committed. To send the items edited here upstream, export them outside it:\n  "
                                 f'{CHANGED_COMMAND} --out "{changed_dir()}"')
            out = args.out or changed_dir()
            try:
                names = write_changed(db, out)
            except ValueError as exc:
                raise SystemExit(str(exc)) from exc
            print(f"Exported {len(names)} item(s) that differ from catalog/items to {out}" +
                  (": send them upstream." if names else ": none differ."))
            for name in names:
                print(f"  {name}")
            return
        if args.command == "export":
            report = write(db, args.out or DEFAULT_DIR)
            db.commit()
            print(f"Exported to {args.out}: {len(report['written'])} written, {report['unchanged']} unchanged, "
                  f"{len(report['removed'])} removed" + ("; recorded as the current export" if report["recorded"] else
                                                       "; not recorded (not the repository's catalog/items)"))
            for name in report["written"] + report["removed"]:
                print(f"  {name}")
            return
        files = read_files(args.source)
        if not files:
            raise SystemExit(f"No <item-id>.yaml files in {args.source}")
        report = import_files(db, files, read_support(args.source))
        if args.dry_run:
            db.rollback()
        else:
            db.commit()
        print(("Would import" if args.dry_run else "Imported") + f", {report['mode']}: {baseline.summary(report)}")
        for key in ("inserted", "updated", "kept_edits"):
            for label in report[key]:
                print(f"  {key}: {label}")
        for warning in report.get("warnings", []):
            print(f"  warning: {warning}")
        if report["conflicts"]:
            print(baseline.format_conflicts(report["conflicts"]))


if __name__ == "__main__":
    main()
