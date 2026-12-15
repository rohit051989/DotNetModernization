"""Request and response shapes for the item catalog —
28-ITEM-AND-CONVERSION-MODEL.md Parts C to H.

Readiness (`state`, `state_reason`) appears only on response models. Every
request model forbids extra fields, so a caller trying to set readiness gets
a 422 rather than a silently ignored field.
"""

import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app import models
from app.items.detection import ItemScope
from app.schemas import ConsumerImpact, EffortLevel, ForcingPerspective, _validate_slug

ReadinessState = Literal["ready", "not_ready"]
ExtractorStatus = Literal["implemented", "planned"]
ItemCategory = Literal[
    "hosting",
    "logging",
    "configuration",
    "security",
    "data-access",
    "integration",
    "packaging",
    "dependencies",
    "framework",
    "code-quality",
]
ItemStatus = Literal["active", "deprecated"]
# Part D "Project role is computed, not catalogued" — the values step 7
# derives. An item lists the roles it never applies to.
ProjectRole = Literal["TEST", "DEPLOYMENT", "DATABASE", "APPLICATION", "LIBRARY", "UNKNOWN"]
EngagementDecisionStatus = Literal["pending", "in_review", "approved", "superseded"]
# A decision chooses a resolution, or decides the item is not applicable to the engagement (app.items.applicability).
EngagementDecisionOutcome = Literal["resolve", "not_applicable"]

_COMPUTED_FIELDS = ("state", "state_reason")


def _reject_computed(data):
    """Clearer than pydantic's generic 'extra inputs are not permitted'."""
    if isinstance(data, dict):
        present = [name for name in _COMPUTED_FIELDS if name in data]
        if present:
            raise ValueError(
                f"{', '.join(present)} is computed from signal readiness and cannot be set; "
                "change the detection, or the signals and extractors it depends on."
            )
    return data


# ---------- readiness propagation ----------


class StateChange(BaseModel):
    signal: str | None = Field(default=None, description="Set for a signal state change.")
    item_id: str | None = Field(default=None, description="Set for an item state change.")
    from_: str = Field(alias="from", serialization_alias="from")
    to: str

    model_config = ConfigDict(populate_by_name=True)


class Propagation(BaseModel):
    """What a write changed, downstream. An item listed in `items_changed`
    moved because a signal it depends on did — nobody edited it."""

    signals_changed: list[StateChange] = Field(description="Signals whose state changed in this write.")
    items_changed: list[StateChange] = Field(description="Items whose state changed as a result.")


# ---------- extractors ----------


class ExtractorDeclaration(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={
            "examples": [
                {
                    "description": "Serilog sink configuration in appsettings*.json.",
                    "status": "planned",
                    "emits": ["SERILOG_FILE_SINK_CONFIG"],
                    "owner_team": "platform",
                }
            ]
        },
    )

    description: str | None = Field(default=None)
    status: ExtractorStatus = Field(
        description="'implemented' makes every signal it declares ready; 'planned' declares them ahead of the code."
    )
    emits: list[str] = Field(
        default_factory=list,
        description="Every signal this extractor emits today (or will, for a planned extractor).",
    )
    planned_emits: list[str] = Field(
        default_factory=list,
        description="Signals an implemented extractor will gain but does not emit yet: claimed, not ready. "
        "Move a name to `emits` when its extraction code ships.",
    )
    owner_team: str | None = Field(default=None)

    @model_validator(mode="after")
    def _disjoint(self) -> "ExtractorDeclaration":
        overlap = sorted(set(self.emits) & set(self.planned_emits))
        if overlap:
            raise ValueError(f"A signal is either emitted or planned, not both: {', '.join(overlap)}")
        return self


class ExtractorOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    name: str
    description: str | None
    status: ExtractorStatus
    emits: list[str]
    planned_emits: list[str]
    owner_team: str | None
    created_at: datetime.datetime
    updated_at: datetime.datetime


class ExtractorWriteResult(BaseModel):
    extractor: ExtractorOut
    created: bool
    propagation: Propagation


# ---------- signals ----------


class SignalRegistration(BaseModel):
    """Registers a signal ahead of its registry file — typically alongside a
    `planned` extractor declaring it. The expected extractor must already
    list it in `emits`; otherwise the signal would be unclaimed (hard error)."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(description="SCREAMING_SNAKE_CASE signal name.")
    category: str = Field(description="One of the sixteen step 3 categories (21-APPLICATION-FINGERPRINTING.md Part D).")
    type: str = Field(
        description="One of the step 3 signal types, including API_INVOCATION and LITERAL (Part D 'Signal types')."
    )
    description: str | None = None
    extractor: str = Field(description="The extractor expected to emit it (the registry file's `extractor` field).")
    evidence_kind: Literal["FILE", "FOLDER", "NONE"]
    value_semantics: str | None = None
    signal_introduced_in_version: str = Field(
        description="The signal registry version this signal will ship in, e.g. '1.4.0'.",
        pattern=r"^\d+\.\d+\.\d+$",
    )

    @model_validator(mode="before")
    @classmethod
    def _no_computed_fields(cls, data):
        return _reject_computed(data)

    @field_validator("category")
    @classmethod
    def _known_category(cls, value: str) -> str:
        if value not in models.SIGNAL_CATEGORY:
            raise ValueError(f"'{value}' is not a step 3 signal category")
        return value

    @field_validator("type")
    @classmethod
    def _known_type(cls, value: str) -> str:
        if value not in models.SIGNAL_TYPE:
            raise ValueError(f"'{value}' is not a step 3 signal type")
        return value


class SignalOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    name: str
    category: str
    type: str
    description: str | None
    expected_extractor: str
    evidence_kind: str
    value_semantics: str | None
    signal_introduced_in_version: str
    state: ReadinessState
    state_reason: dict | None
    updated_at: datetime.datetime


class SignalWriteResult(BaseModel):
    signal: SignalOut
    created: bool
    propagation: Propagation


class RegistrySyncResult(BaseModel):
    registry_version: str
    signals_in_registry: int
    signals_anticipated: int = Field(description="Signals registered ahead of step 3 from anticipated_signals.yaml.")
    signals_created: int
    extractors: int
    signals_changed: list[StateChange]
    items_changed: list[StateChange]


# ---------- catalog items ----------


class ItemCategoryIn(BaseModel):
    """One of an item's categories (38-PATH-CLASSIFICATION.md Part I): one item plus one category is one decision."""

    model_config = ConfigDict(extra="forbid")

    id: str = Field(pattern=r"^[A-Z][A-Z0-9_]*$", description="Upper-case id, e.g. LOGGING.")
    name: str = Field(min_length=1)
    description: str = Field(min_length=1, description="What the category is: an LLM reads it to choose the category.")
    recommendation: str = Field(min_length=1, description="What to do with a finding of this category.")
    resolutions: list[str] = Field(default_factory=list, description="The item's resolutions a decision for this "
                                   "category may choose, in display order; empty: all its live resolutions.")
    decision_needed: bool = Field(True, description="False where there is no choice to make: the finding stays as "
                                  "it is, and no decision is recorded for the category.")
    default_resolution: str | None = Field(None, description="The decision taken by default for the category, with no "
                                                             "one to choose: the one right answer (one of its resolutions).")


def checked_categories(categories: list, resolution_ids: set[str] | None = None) -> list[dict]:
    """Validated categories as stored: ids unique; with `resolution_ids` (the item's live resolutions), each
    category's resolutions among them."""
    rows = [ItemCategoryIn.model_validate(c).model_dump() for c in categories or []]
    ids = [c["id"] for c in rows]
    duplicates = sorted({i for i in ids if ids.count(i) > 1})
    if duplicates:
        raise ValueError(f"category ids must be unique: {', '.join(duplicates)}")
    wrong = [c["id"] for c in rows if c["default_resolution"] and c["resolutions"]
             and c["default_resolution"] not in c["resolutions"]]
    if wrong:
        raise ValueError(f"a category's default_resolution must be one of its resolutions: {', '.join(wrong)}")
    if resolution_ids is not None:
        unknown = sorted({r for c in rows for r in [*c["resolutions"], c["default_resolution"]] if r and r not in resolution_ids})
        if unknown:
            raise ValueError(f"category resolutions must be the item's live resolutions: {', '.join(unknown)}")
    return rows


class ItemCategoriesWrite(BaseModel):
    model_config = ConfigDict(extra="forbid")

    categories: list[ItemCategoryIn] = Field(description="The full list, in display order; empty removes them.")


class CatalogItemWrite(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={
            "examples": [
                {
                    "name": "Serilog file sink writing to a Windows path",
                    "scope": "occurrence",
                    "category": "logging",
                    "detection": {
                        "match": {"all": [{"id": "has-file-sink", "signal": {"name": "SERILOG_FILE_SINK_CONFIG"}}]},
                        "occurrence_source": {"signal": "SERILOG_FILE_SINK_CONFIG", "group_by": "source_path"},
                    },
                    "excluded_roles": ["TEST"],
                }
            ]
        },
    )

    name: str
    description: str | None = None
    scope: ItemScope = Field(
        description="'application': at most once per project, a choice about the project. "
        "'occurrence': can occur many times in one project; located by occurrence_source."
    )
    category: ItemCategory
    detection: dict = Field(description="`match` plus, for occurrence scope, `occurrence_source` (Part E).")
    excluded_roles: list[ProjectRole] = Field(default_factory=list, description="Project roles this item never applies to.")
    owner_team: str | None = None
    status: ItemStatus = Field(default="active", description="Lifecycle status. Distinct from computed readiness.")
    engine_guidance: str | None = Field(
        default=None, description="Engine-facing guidance (36-COPILOT-ENHANCED-CONVERSION Part K): self-contained text for a "
        "conversion engine, kept apart from the author-facing description. Omit it to leave the stored guidance unchanged.")

    @model_validator(mode="before")
    @classmethod
    def _no_computed_fields(cls, data):
        return _reject_computed(data)


class CatalogItemCreate(CatalogItemWrite):
    id: str = Field(description="Slug, e.g. 'serilog-file-sink'.")

    @field_validator("id")
    @classmethod
    def _slug(cls, value: str) -> str:
        return _validate_slug(value)


class CatalogItemOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    name: str
    description: str | None
    scope: ItemScope
    category: str
    detection: dict
    excluded_roles: list[str]
    state: ReadinessState = Field(description="Computed. Only 'ready' items are evaluated by detection.")
    state_reason: dict | None = Field(description="Computed. Null when ready.")
    version: int = Field(description="Bumped whenever detection changes.")
    edit_version: int = Field(default=1, description="Goes up with every edit of the item or its resolutions. Send it back in If-Match: an edit made from a stale copy is refused.")
    owner_team: str | None
    status: ItemStatus
    engine_guidance: str | None = None
    tech_stacks: list[str] = Field(
        default_factory=list,
        description="The tech stacks the item has a live binding for, computed from its bindings and not stored on the item. "
                    "Empty: no binding, which is every item from before tech stacks and applies to .NET.")
    categories: list[dict] | None = Field(None, description="The item's categories (one item plus one category is one "
                                                           "decision), or null.")
    deleted_at: datetime.datetime | None
    deleted_by: str | None
    created_at: datetime.datetime
    updated_at: datetime.datetime


class CatalogItemWriteResult(BaseModel):
    item: CatalogItemOut
    warnings: list[str] = Field(description="Non-blocking, e.g. signals referenced but not yet registered.")


class SoftDeleteResponse(BaseModel):
    id: str
    deleted_at: datetime.datetime | None


# ---------- resolutions ----------


class ResolutionWrite(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str
    description: str | None = None
    target_description: str | None = None
    consumer_impact: ConsumerImpact
    effort: EffortLevel
    is_default: bool = Field(default=False, description="At most one default per item.")
    linux_compatible: bool = True
    container_ready: bool = True
    notes: str | None = None
    status: ItemStatus = "active"
    engine_guidance: str | None = Field(
        default=None, description="Engine-facing guidance (36-COPILOT-ENHANCED-CONVERSION Part K): self-contained text for a "
        "conversion engine, kept apart from the author-facing description. Omit it to leave the stored guidance unchanged.")
    confirm_design: bool | None = Field(
        default=None, description="Confirm the design before implementing: the resolution changes the design or the "
        "architecture (SOAP to REST), so a conversion's engine asks the developer how to implement it before changing any "
        "code (36-COPILOT-ENHANCED-CONVERSION \"Design questions before converting\"). Omit it to leave it unchanged.")
    report_only: bool | None = Field(
        default=None, description="Report only: the resolution asks for a report and changes no code, so a conversion "
        "lists its work item's places for reference and asks for a report of them (36-COPILOT-ENHANCED-CONVERSION "
        "\"Report-only resolutions\"). Omit it to leave it unchanged.")
    phase: int | None = Field(
        default=None, ge=1, le=6, description="Where its work item stands in a conversion's plan (36-COPILOT-ENHANCED-"
        "CONVERSION \"Phases\"): 1 project format, 2 libraries, 3 replace framework-only dependencies, 4 retarget and "
        "host applications, 5 platform and deployment, 6 decisions a person still has to make. Omit it to leave it "
        "unchanged.")


class ResolutionCreate(ResolutionWrite):
    id: str = Field(description="Slug, e.g. 'console-json-only'.")

    @field_validator("id")
    @classmethod
    def _slug(cls, value: str) -> str:
        return _validate_slug(value)


class DerivationOut(BaseModel):
    """What choosing a resolution means for one dependent item (Part U)."""

    model_config = ConfigDict(from_attributes=True)

    dependent_item_id: str
    action: Literal["derive", "not_derived", "subsume", "not_subsumed"]
    dependent_resolution_id: str | None
    applies_to: Literal["all", "internal_clients"]
    reason: str


class ResolutionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    item_id: str
    name: str
    description: str | None
    target_description: str | None
    consumer_impact: ConsumerImpact
    effort: EffortLevel
    is_default: bool
    linux_compatible: bool
    container_ready: bool
    notes: str | None
    engine_guidance: str | None = None
    confirm_design: bool = False
    report_only: bool = False
    phase: int | None = None
    status: ItemStatus
    deleted_at: datetime.datetime | None
    created_at: datetime.datetime
    updated_at: datetime.datetime
    derivations: list[DerivationOut] = Field(
        default_factory=list, description="What choosing this resolution derives for dependent items (resolution_derivations).")


# ---------- engagement decisions ----------


class EngagementDecisionUpsert(BaseModel):
    """Partial update. A field OMITTED from the body keeps its current value;
    a field sent as an explicit `null` is cleared. That distinction is what
    lets a decision shed a forcing perspective it no longer needs — e.g. after
    moving from a higher-impact resolution back to the default. `status`
    cannot be null."""

    model_config = ConfigDict(extra="forbid")

    @field_validator("status")
    @classmethod
    def _status_not_null(cls, value):
        # Only reached when status is present in the body; omitted is fine.
        if value is None:
            raise ValueError("status cannot be null; omit it to keep the current status")
        return value

    tech_stack_id: str | None = Field(
        default=None, description="The one tech stack this decision covers, e.g. 'npm'. Omitted or null: every tech stack the "
                                  "item is bound to (every decision from before tech stacks). It names which decision this "
                                  "is, so it cannot be changed on an existing one: supersede it and decide again.")
    resolution_id: str | None = None
    candidates_considered: list[str] | None = Field(
        default=None, description="Resolution ids presented at decision time. History only; validation uses the full menu."
    )
    rationale: str | None = None
    forcing_perspective: ForcingPerspective | None = None
    forcing_rationale: str | None = Field(
        default=None, description="Why the forcing perspective overrides the lowest-impact option. Paired with forcing_perspective."
    )
    evaluation_notes: str | None = None
    approver_name: str | None = None
    approver_role: str | None = None
    decision_date: datetime.date | None = None
    status: Literal["pending", "in_review", "approved"] | None = Field(
        default=None, description="Use the supersede endpoint to supersede. Defaults to 'pending' on create."
    )
    outcome: EngagementDecisionOutcome | None = Field(
        default=None, description="'resolve' (the default): the decision chooses a resolution. 'not_applicable': the item "
                                  "does not apply to this engagement; no resolution, and once approved its findings are "
                                  "kept, marked and counted apart, and it is no work.")

    @field_validator("outcome")
    @classmethod
    def _outcome_not_null(cls, value):
        if value is None:
            raise ValueError("outcome cannot be null; omit it to keep the current outcome")
        return value


class EngagementDecisionOut(BaseModel):
    id: str
    engagement_id: str
    item_id: str
    item_name: str
    tech_stack_id: str | None = Field(default=None, description="The one tech stack the decision covers; null: every tech stack the item is bound to.")
    category: str | None = Field(None, description="The item's category this decision is for (one item plus one "
                                                   "category is one decision); null for the item's own decision.")
    path_file: str | None = Field(None, description="With path_value: the decision for one path, an exception to its "
                                                    "category's decision.")
    path_value: str | None = None
    resolution_id: str | None
    resolution_name: str | None
    candidates_considered: list[str] | None
    rationale: str | None
    forcing_perspective: str | None
    forcing_rationale: str | None
    evaluation_notes: str | None
    approver_name: str | None
    approver_role: str | None
    decision_date: datetime.date | None
    status: EngagementDecisionStatus
    outcome: EngagementDecisionOutcome = "resolve"
    warnings: list[str] = Field(
        description="Non-blocking, recomputed on every read — e.g. a Linux-incompatible resolution on a Linux-targeted engagement."
    )
    source: Literal["manual", "derived"] = Field(
        default="manual", description="Part S: 'derived' — this decision follows another item's decision (derived_from)."
    )
    derived_from: "DecisionLink | None" = Field(
        default=None, description="The decision this one follows (derived), or was overridden against (by hand), with the derivation's reason."
    )
    overrides_derivation: bool = Field(
        default=False, description="Decided by hand where a derivation applies: what it would give is `derived_from.would_derive`."
    )
    needs_review: bool = Field(
        default=False, description="An override made against a leading decision that has since changed (`review_note` says how)."
    )
    review_note: str | None = None
    followers: list["DecisionLink"] = Field(
        default_factory=list, description="Decisions that follow this one — derived, or manual and overriding the rule."
    )
    created_at: datetime.datetime
    updated_at: datetime.datetime
    version: int = Field(default=1, description="Goes up with each edit. Send it back in If-Match: an edit made from a stale copy is refused.")


class DecisionLink(BaseModel):
    """One end of a Part U dependency between two decisions."""

    decision_id: str
    item_id: str
    item_name: str
    resolution_id: str | None
    resolution_name: str | None
    status: str
    source: Literal["manual", "derived"]
    derived_against_resolution_id: str | None = Field(
        default=None, description="The leading resolution the dependent was derived from or overridden against.")
    derivation_reason: str | None = Field(default=None, description="The catalog derivation's reason (resolution_derivations).")
    would_derive: str | None = Field(default=None, description="For an override: the resolution the live leading decision would give, by name.")
    overrides_derivation: bool = False
    needs_review: bool = False


EngagementDecisionOut.model_rebuild()


class WorkListItemNote(BaseModel):
    subsumed_by: dict | None = Field(
        default=None, description="{item_id, decision_id, resolution_id, resolution_name, reason}: another item's decision on this project covers this one."
    )
    follows: str | None = Field(default=None, description="The leading item whose decision this one depends on (Part U).")
    action: str | None = Field(default=None, description="The leading resolution's derivation for this item: derive, not_derived, not_subsumed.")
    applies: bool | None = Field(
        default=None, description="Whether the leading decision settles this item on this project; null while the leader is undecided.")
    note: str | None = None


class WorkListProjectNotes(BaseModel):
    project_id: str
    items: dict[str, WorkListItemNote]


class WorkListDecisionsOut(BaseModel):
    engagement_id: str
    decisions: dict[str, EngagementDecisionOut] = Field(description="Live decision per item found in the repository.")
    projects: list[WorkListProjectNotes]


# ---------- catalog export staleness (Part W) ----------


class CatalogExportChange(BaseModel):
    item_id: str
    item_name: str | None = Field(description="Null when the item is no longer in the database at all.")
    change: Literal["added", "edited", "deleted"]


class CatalogExportLast(BaseModel):
    exported_at: datetime.datetime
    catalog_hash: str
    item_count: int


class CatalogExportStatus(BaseModel):
    """Which items in the database differ from the content of the export files
    in catalog/items/. Nothing exports automatically."""

    last_export: CatalogExportLast | None = Field(description="The last export recorded into the repository, for its time; null when none. Changes are measured against the files, not this record.")
    current_hash: str = Field(description="What the export would hash to now.")
    is_current: bool = Field(description="True when every item matches its file.")
    changed: int = Field(description="Items whose content differs from the export files: added, edited or deleted.")
    changes: list[CatalogExportChange]
    installation: bool = Field(description="True on an installation (PLATFORM_SOURCE.json in the platform folder): its files change only through updates, so the changes are local edits, never exported into the platform folder or committed.")
    command: str = Field(description="Our repository: the command that exports into catalog/items, to run and commit. An installation: the command that exports the local edits to a folder outside the platform folder, to send upstream.")


class CatalogExportSummary(BaseModel):
    """The dashboard's staleness count: the master catalog's, the same for every engagement."""

    is_current: bool
    changed: int
    last_exported_at: datetime.datetime | None
    installation: bool = Field(description="True on an installation: the changes are local edits, to send upstream.")


# ---------- coverage (Part H) ----------


class BlockingSignal(BaseModel):
    signal: str
    reason_code: str
    expected_extractor: str | None


class ItemCoverageEntry(BaseModel):
    item_id: str
    name: str
    scope: ItemScope
    reason_code: str
    blocking_by_extractor: dict[str, list[str]] = Field(
        description="Blocking signals grouped by expected extractor. '(none declared)' collects signals no extractor declares yet."
    )


class ItemCoverage(BaseModel):
    ready_count: int
    not_ready_count: int
    not_ready: list[ItemCoverageEntry]


class UnreferencedSignal(BaseModel):
    name: str
    category: str
    expected_extractor: str


class SignalCoverage(BaseModel):
    ready_signal_count: int
    referenced_ready_count: int
    unreferenced: list[UnreferencedSignal] = Field(
        description="Ready signals no active item references: either the extractor does unneeded work, or an item is missing."
    )


class ExtractorBacklogEntry(BaseModel):
    expected_extractor: str | None = Field(description="Null when no extractor declares the signal yet.")
    extractor_status: ExtractorStatus | None
    signals: list[str] = Field(description="Blocking signals this extractor would supply.")
    items_blocked: list[str] = Field(description="Items this extractor's signals block.")
    items_unblocked: list[str] = Field(
        description="Items that become ready once this extractor lands, because it is their only remaining blocker."
    )


# ---------- signal index ----------

SignalUsage = Literal["match", "none", "occurrence_source", "context"]


class SignalReference(BaseModel):
    item_id: str
    item_name: str
    item_scope: ItemScope
    item_status: ItemStatus
    usages: list[SignalUsage] = Field(description="How this item uses the signal: in match, in a none condition, as occurrence_source, or as occurrence_source.context.")


class SignalIndexEntry(BaseModel):
    name: str
    registered: bool = Field(description="False for a name an item references that the registry does not have.")
    type: str | None
    category: str | None
    expected_extractor: str | None
    state: ReadinessState | None
    signal_introduced_in_version: str | None
    description: str | None
    referenced: bool
    usages: list[SignalUsage] = Field(description="Union of usages across all referencing items.")
    exclusion_only: bool = Field(description="Referenced, but only ever in `none`: exclusion work, not detection.")
    referenced_by: list[SignalReference]


class ItemSignal(BaseModel):
    name: str
    registered: bool
    type: str | None
    category: str | None
    expected_extractor: str | None
    state: ReadinessState | None
    usages: list[SignalUsage]


class ExtractorBacklog(BaseModel):
    entries: list[ExtractorBacklogEntry] = Field(description="Ordered by items_unblocked, then items_blocked.")
