"""An item's per tech stack data: bindings, variants and signal support
(docs/DATA-MODEL-MULTI-TECH-STACK.html, "New tables" and sections 5 to 7).

Master catalog data: client-agnostic and edited in one place (CLAUDE.md rules 6 and 9). Every change is admins only
(app.auth.policy lists nothing here), carries a version check like every shared record (app.auth.versions), and is
recorded with who and from which machine. Deprecate (`status: deprecated`) and soft delete are distinct (rule 7);
nothing is hard-deleted. Readiness is computed (app.items.readiness), never supplied.
"""
from typing import Annotated
import datetime

from fastapi import APIRouter, Depends, Header, Query
from sqlalchemy.orm import Session

from app import models
from app.auth import versions
from app.db import get_db
from app.errors import ErrorResponse, error
from app.items import impact_rules, readiness
from app.items import tech_stack_schemas as t
from app.items.detection import referenced_signal_names, validate_detection
from app.routers import catalog_items

router = APIRouter(prefix="/api/catalog/items/{item_id}/tech-stacks", tags=["Item Catalog"])
support_router = APIRouter(prefix="/api/catalog/tech-stacks/{tech_stack_id}/signal-support", tags=["Item Catalog"])
stacks_router = APIRouter(prefix="/api/catalog/tech-stacks", tags=["Item Catalog"])

_IF_MATCH = Header(description="The edit_version of the copy being edited: the binding's (0 when it does not exist "
                               "yet) or, for a variant, the item's. A stale copy is refused (409 STALE_COPY).")
_NOT_FOUND = {"model": ErrorResponse, "description": "No such item, tech stack, binding, variant or resolution."}


def _now() -> datetime.datetime:
    return datetime.datetime.now(datetime.timezone.utc)


def _stack(db: Session, tech_stack_id: str) -> models.TechStack:
    stack = db.get(models.TechStack, tech_stack_id)
    if stack is None:
        raise error(404, f"Tech stack '{tech_stack_id}' not found", code="NOT_FOUND")
    return stack


def _binding(db: Session, item_id: str, tech_stack_id: str, *, live: bool = True,
             lock: bool = False) -> models.ItemTechStackBinding:
    binding = db.get(models.ItemTechStackBinding, (item_id, tech_stack_id), with_for_update=lock)
    if binding is None or (live and binding.deleted_at is not None):
        raise error(404, f"Item '{item_id}' has no binding for tech stack '{tech_stack_id}'", code="NOT_FOUND")
    return binding


def _out(db: Session, binding: models.ItemTechStackBinding) -> t.BindingOut:
    variants = (db.query(models.ResolutionTechStackVariant)
                .filter_by(item_id=binding.item_id, tech_stack_id=binding.tech_stack_id)
                .order_by(models.ResolutionTechStackVariant.resolution_id).all())
    names = referenced_signal_names(binding.detection)
    support = (db.query(models.SignalTechStackSupport)
               .filter(models.SignalTechStackSupport.tech_stack_id == binding.tech_stack_id,
                       models.SignalTechStackSupport.signal_name.in_(names))
               .order_by(models.SignalTechStackSupport.signal_name).all()) if names else []
    out = t.BindingOut.model_validate(binding)
    out.variants = [t.VariantOut.model_validate(v) for v in variants]
    out.signal_support = [t.SupportOut.model_validate(s) for s in support]
    return out


def _check_guidance(db: Session, payload) -> None:
    if "engine_guidance" in payload.model_fields_set:
        from app.items import engine_text
        engine_text.check(db, "engine_guidance", payload.engine_guidance, "engine guidance")


@stacks_router.get("", response_model=list[t.TechStackOut], summary="The tech stacks and which are switched on",
                   operation_id="list_tech_stacks")
def list_tech_stacks(db: Session = Depends(get_db)):
    """The reference table, with `enabled` from ENABLED_TECH_STACKS (app.techstacks). The UI shows nothing about a
    stack that is not enabled, so with only .NET in use the catalog looks exactly as before. A switched-on stack's name
    is its pack manifest's and its status `active`; the reference row's own name and status stand only for a stack
    whose pack is not loaded."""
    from app.techstacks import registry as stack_registry
    loaded = {s.id: s for s in stack_registry.registry().enabled}
    rows = db.query(models.TechStack).order_by(models.TechStack.sort_order, models.TechStack.id).all()
    return [t.TechStackOut(id=r.id, display_name=loaded[r.id].display_name if r.id in loaded else r.display_name,
                           status="active" if r.id in loaded else r.status, enabled=r.id in loaded,
                           runtime=loaded[r.id].runtime if r.id in loaded else None)
            for r in rows]


# ---------- bindings ----------


@router.get("", response_model=list[t.BindingOut], summary="List an item's tech stack bindings",
            operation_id="list_item_tech_stacks", responses={404: _NOT_FOUND})
def list_bindings(item_id: str, include_deleted: bool = Query(False), db: Session = Depends(get_db)):
    catalog_items._get_item(db, item_id, include_deleted=True)
    query = db.query(models.ItemTechStackBinding).filter_by(item_id=item_id)
    if not include_deleted:
        query = query.filter(models.ItemTechStackBinding.deleted_at.is_(None))
    return [_out(db, b) for b in query.order_by(models.ItemTechStackBinding.tech_stack_id)]


@router.get("/{tech_stack_id}", response_model=t.BindingOut, summary="One tech stack binding of an item",
            operation_id="get_item_tech_stack", responses={404: _NOT_FOUND})
def get_binding(item_id: str, tech_stack_id: str, include_deleted: bool = Query(False), db: Session = Depends(get_db)):
    catalog_items._get_item(db, item_id, include_deleted=True)
    return _out(db, _binding(db, item_id, tech_stack_id, live=not include_deleted))


@router.put("/{tech_stack_id}", response_model=t.BindingWriteResult, summary="Create or replace a binding",
            operation_id="put_item_tech_stack",
            responses={404: _NOT_FOUND, 409: {"model": ErrorResponse, "description": "Soft-deleted, or a stale copy."}})
def put_binding(item_id: str, tech_stack_id: str, payload: t.BindingWrite, db: Session = Depends(get_db),
                if_match: Annotated[str | None, _IF_MATCH] = None):
    """Admins only (app.auth.policy). A binding is ready when every signal its detection reads is supported, and ready,
    on this tech stack; the item is ready when any live binding is."""
    item = catalog_items._get_item(db, item_id)
    db.refresh(item, with_for_update=True)
    _stack(db, tech_stack_id)
    binding = db.get(models.ItemTechStackBinding, (item_id, tech_stack_id), with_for_update=True)
    if binding is not None and binding.deleted_at is not None:
        raise error(409, f"The binding of '{item_id}' for '{tech_stack_id}' is soft-deleted: restore it first.",
                    code="DELETED")
    versions.check(db, binding.edit_version if binding else None, if_match, "catalog_item", item_id,
                   "this tech stack binding")
    detection, warnings = validate_detection(item.scope, payload.detection, catalog_items._registered_evidence_kinds(db))
    _check_guidance(db, payload)
    if binding is None:
        binding = models.ItemTechStackBinding(item_id=item_id, tech_stack_id=tech_stack_id, edit_version=1)
        db.add(binding)
    else:
        binding.edit_version += 1
    binding.detection = detection
    binding.excluded_roles = list(payload.excluded_roles)
    binding.status = payload.status
    if "engine_guidance" in payload.model_fields_set:
        binding.engine_guidance = payload.engine_guidance
    item.edit_version += 1
    readiness.recompute_item(db, item)
    db.commit()
    db.refresh(binding)
    return t.BindingWriteResult(binding=_out(db, binding), warnings=warnings)


@router.delete("/{tech_stack_id}", response_model=t.SoftDeleteOut, summary="Soft-delete a binding",
               operation_id="delete_item_tech_stack", responses={404: _NOT_FOUND})
def delete_binding(item_id: str, tech_stack_id: str, deleted_by: str | None = Query(None),
                   db: Session = Depends(get_db)):
    """Hides the binding and its variants everywhere until restored. The item's own detection and the other stacks'
    bindings are not touched."""
    item = catalog_items._get_item(db, item_id)
    binding = _binding(db, item_id, tech_stack_id, lock=True)
    who = deleted_by or catalog_items._who()
    binding.deleted_at, binding.deleted_by = _now(), who
    (db.query(models.ResolutionTechStackVariant)
     .filter(models.ResolutionTechStackVariant.item_id == item_id,
             models.ResolutionTechStackVariant.tech_stack_id == tech_stack_id,
             models.ResolutionTechStackVariant.deleted_at.is_(None))
     .update({"deleted_at": binding.deleted_at, "deleted_by": who}, synchronize_session=False))
    item.edit_version += 1
    readiness.recompute_item(db, item)
    db.commit()
    return t.SoftDeleteOut(item_id=item_id, tech_stack_id=tech_stack_id, deleted_at=binding.deleted_at)


@router.post("/{tech_stack_id}/restore", response_model=t.SoftDeleteOut, summary="Restore a soft-deleted binding",
             operation_id="restore_item_tech_stack", responses={404: _NOT_FOUND})
def restore_binding(item_id: str, tech_stack_id: str, db: Session = Depends(get_db)):
    """Clears deleted_at on the binding only; its variants stay deleted until restored one by one."""
    item = catalog_items._get_item(db, item_id)
    binding = _binding(db, item_id, tech_stack_id, live=False, lock=True)
    binding.deleted_at, binding.deleted_by = None, None
    binding.edit_version += 1
    item.edit_version += 1
    readiness.recompute_item(db, item)
    db.commit()
    return t.SoftDeleteOut(item_id=item_id, tech_stack_id=tech_stack_id, deleted_at=None)


# ---------- variants ----------


def _live_default(db: Session, item_id: str, tech_stack_id: str, excluding: str | None = None):
    query = db.query(models.ResolutionTechStackVariant).filter_by(
        item_id=item_id, tech_stack_id=tech_stack_id, is_default=True).filter(
        models.ResolutionTechStackVariant.deleted_at.is_(None))
    if excluding is not None:
        query = query.filter(models.ResolutionTechStackVariant.resolution_id != excluding)
    return query.first()


def _other_live_active(db: Session, item_id: str, tech_stack_id: str, resolution_id: str) -> int:
    return (db.query(models.ResolutionTechStackVariant)
            .filter_by(item_id=item_id, tech_stack_id=tech_stack_id, status="active")
            .filter(models.ResolutionTechStackVariant.deleted_at.is_(None),
                    models.ResolutionTechStackVariant.resolution_id != resolution_id).count())


def _resolution_of(db: Session, item_id: str, resolution_id: str) -> models.ItemResolution:
    resolution = db.get(models.ItemResolution, resolution_id)
    if resolution is None or resolution.item_id != item_id or resolution.deleted_at is not None:
        raise error(404, f"Resolution '{resolution_id}' not found on item '{item_id}'", code="NOT_FOUND")
    return resolution


@router.put("/{tech_stack_id}/variants/{resolution_id}", response_model=t.VariantOut,
            summary="Create or replace a resolution's variant on a tech stack", operation_id="put_resolution_variant",
            responses={404: _NOT_FOUND, 409: {"model": ErrorResponse, "description": "A second default, or stale."}})
def put_variant(item_id: str, tech_stack_id: str, resolution_id: str, payload: t.VariantWrite,
                db: Session = Depends(get_db), if_match: Annotated[str | None, _IF_MATCH] = None):
    """Admins only. A resolution with no variant for a tech stack is not offered for it. The variant needs a live
    binding of the item on that stack."""
    item = catalog_items._get_item(db, item_id)
    db.refresh(item, with_for_update=True)
    versions.check(db, item.edit_version, if_match, "catalog_item", item_id, "this catalog item")
    _binding(db, item_id, tech_stack_id)
    _resolution_of(db, item_id, resolution_id)
    impact_rules.checked(payload.impact_rules, f"variant {resolution_id} on {tech_stack_id}")
    _check_guidance(db, payload)

    variant = db.get(models.ResolutionTechStackVariant, (resolution_id, tech_stack_id), with_for_update=True)
    was_default = bool(variant and variant.is_default and variant.deleted_at is None)
    if payload.is_default and _live_default(db, item_id, tech_stack_id, excluding=resolution_id):
        raise error(409, f"'{tech_stack_id}' already has a default resolution for '{item_id}': make this one the "
                         "default instead of setting two.", code="DEFAULT_EXISTS")
    others = _other_live_active(db, item_id, tech_stack_id, resolution_id)
    if was_default and others and (not payload.is_default or payload.status != "active"):
        raise error(409, f"This is the default resolution of '{item_id}' on '{tech_stack_id}': make another the "
                         "default first.", code="DEFAULT_MUST_STAY")
    if variant is None:
        variant = models.ResolutionTechStackVariant(resolution_id=resolution_id, tech_stack_id=tech_stack_id,
                                                    item_id=item_id)
        db.add(variant)
    # A tech stack's only live, active variant is its default (a deferred trigger refuses a commit without exactly one,
    # migration f7c3d5e9a1b4), so a first variant, or one left alone, is made the default rather than refused.
    if payload.status == "active" and not _live_default(db, item_id, tech_stack_id, excluding=resolution_id):
        payload = payload.model_copy(update={"is_default": True})
    variant.is_default = payload.is_default
    variant.target_description = payload.target_description
    variant.impact_rules = list(payload.impact_rules)
    variant.effort = payload.effort
    variant.consumer_impact = payload.consumer_impact
    variant.linux_compatible = payload.linux_compatible
    variant.container_ready = payload.container_ready
    variant.status = payload.status
    variant.deleted_at = variant.deleted_by = None
    if "engine_guidance" in payload.model_fields_set:
        variant.engine_guidance = payload.engine_guidance
    item.edit_version += 1
    db.commit()
    db.refresh(variant)
    return t.VariantOut.model_validate(variant)


@router.post("/{tech_stack_id}/variants/{resolution_id}/make-default", response_model=t.VariantOut,
             summary="Make a variant the default on its tech stack", operation_id="make_variant_default",
             responses={404: _NOT_FOUND})
def make_variant_default(item_id: str, tech_stack_id: str, resolution_id: str, db: Session = Depends(get_db)):
    item = catalog_items._get_item(db, item_id)
    _binding(db, item_id, tech_stack_id)
    variant = db.get(models.ResolutionTechStackVariant, (resolution_id, tech_stack_id), with_for_update=True)
    if variant is None or variant.deleted_at is not None or variant.item_id != item_id:
        raise error(404, f"No variant of '{resolution_id}' on '{tech_stack_id}'", code="NOT_FOUND")
    if variant.status != "active":
        raise error(409, "A deprecated variant cannot be the default.", code="DEFAULT_MUST_BE_ACTIVE")
    current = _live_default(db, item_id, tech_stack_id, excluding=resolution_id)
    if current is not None:
        current.is_default = False
        db.flush()  # the partial unique index allows one live default: the old one goes first
    variant.is_default = True
    item.edit_version += 1
    db.commit()
    db.refresh(variant)
    return t.VariantOut.model_validate(variant)


@router.delete("/{tech_stack_id}/variants/{resolution_id}", response_model=t.SoftDeleteOut,
               summary="Soft-delete a variant", operation_id="delete_resolution_variant", responses={404: _NOT_FOUND})
def delete_variant(item_id: str, tech_stack_id: str, resolution_id: str, deleted_by: str | None = Query(None),
                   db: Session = Depends(get_db)):
    item = catalog_items._get_item(db, item_id)
    variant = db.get(models.ResolutionTechStackVariant, (resolution_id, tech_stack_id), with_for_update=True)
    if variant is None or variant.deleted_at is not None or variant.item_id != item_id:
        raise error(404, f"No variant of '{resolution_id}' on '{tech_stack_id}'", code="NOT_FOUND")
    if variant.is_default and _other_live_active(db, item_id, tech_stack_id, resolution_id):
        raise error(409, "This is the default: make another variant the default before deleting it.",
                    code="DEFAULT_MUST_STAY")
    variant.deleted_at, variant.deleted_by = _now(), deleted_by or catalog_items._who()
    item.edit_version += 1
    db.commit()
    return t.SoftDeleteOut(item_id=item_id, tech_stack_id=tech_stack_id, resolution_id=resolution_id,
                           deleted_at=variant.deleted_at)


@router.post("/{tech_stack_id}/variants/{resolution_id}/restore", response_model=t.SoftDeleteOut,
             summary="Restore a soft-deleted variant", operation_id="restore_resolution_variant",
             responses={404: _NOT_FOUND})
def restore_variant(item_id: str, tech_stack_id: str, resolution_id: str, db: Session = Depends(get_db)):
    item = catalog_items._get_item(db, item_id)
    _binding(db, item_id, tech_stack_id)
    variant = db.get(models.ResolutionTechStackVariant, (resolution_id, tech_stack_id), with_for_update=True)
    if variant is None or variant.item_id != item_id:
        raise error(404, f"No variant of '{resolution_id}' on '{tech_stack_id}'", code="NOT_FOUND")
    if variant.is_default and _live_default(db, item_id, tech_stack_id, excluding=resolution_id):
        variant.is_default = False  # another became the default while this was deleted
    variant.deleted_at = variant.deleted_by = None
    item.edit_version += 1
    db.commit()
    return t.SoftDeleteOut(item_id=item_id, tech_stack_id=tech_stack_id, resolution_id=resolution_id, deleted_at=None)


# ---------- signal support ----------


@support_router.get("", response_model=list[t.SupportOut], summary="A tech stack's signal support",
                    operation_id="list_signal_support", responses={404: _NOT_FOUND})
def list_support(tech_stack_id: str, db: Session = Depends(get_db)):
    _stack(db, tech_stack_id)
    return [t.SupportOut.model_validate(s) for s in db.query(models.SignalTechStackSupport)
            .filter_by(tech_stack_id=tech_stack_id).order_by(models.SignalTechStackSupport.signal_name)]


@support_router.put("/{signal_name}", response_model=t.SupportOut, summary="Declare or change a signal's support",
                    operation_id="put_signal_support",
                    responses={404: _NOT_FOUND, 422: {"model": ErrorResponse, "description": "Unknown signal, "
                                                                                          "extractor or mismatch."}})
def put_support(tech_stack_id: str, signal_name: str, payload: t.SupportWrite, db: Session = Depends(get_db)):
    """Admins only. Says which extractor sees `signal_name` for this tech stack. The signal and the extractor must
    exist, and an extractor that belongs to a tech stack may only support that stack. Readiness follows: the support is
    ready when its extractor is implemented and emits the signal, and every binding that reads it is recomputed.
    Unversioned on purpose (app.auth.versions): it sets the whole declaration."""
    _stack(db, tech_stack_id)
    if db.get(models.SignalRegistryEntry, signal_name) is None:
        raise error(422, f"Signal '{signal_name}' is not registered", field="signal_name", code="SIGNAL_NOT_REGISTERED")
    extractor = db.get(models.Extractor, payload.extractor_name)
    if extractor is None:
        raise error(422, f"Extractor '{payload.extractor_name}' is not declared", field="extractor_name",
                    code="EXTRACTOR_NOT_DECLARED")
    if extractor.tech_stack_id not in (None, tech_stack_id):
        raise error(422, f"Extractor '{extractor.name}' belongs to tech stack '{extractor.tech_stack_id}', not "
                         f"'{tech_stack_id}'", field="extractor_name", code="EXTRACTOR_OTHER_STACK")
    support = db.get(models.SignalTechStackSupport, (signal_name, tech_stack_id), with_for_update=True)
    if support is None:
        support = models.SignalTechStackSupport(signal_name=signal_name, tech_stack_id=tech_stack_id)
        db.add(support)
    support.extractor_name = payload.extractor_name
    support.introduced_in_version = payload.introduced_in_version
    db.flush()
    readiness.refresh_readiness(db, touched_signals={signal_name})
    db.commit()
    db.refresh(support)
    return t.SupportOut.model_validate(support)
