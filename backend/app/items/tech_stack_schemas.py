"""Request and response shapes for an item's per tech stack data: bindings, variants and signal support
(docs/DATA-MODEL-MULTI-TECH-STACK.html, "New tables").

Readiness (`state`, `state_reason`) appears only on responses: a request that tries to set it is refused, as for items.
Every request model forbids extra fields.
"""
import datetime

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.items.schemas import ItemStatus, ProjectRole, ReadinessState
from app.schemas import ConsumerImpact, EffortLevel

_COMPUTED = ("state", "state_reason", "edit_version", "seeded_hash")


def _reject_computed(data):
    if isinstance(data, dict):
        present = [name for name in _COMPUTED if name in data]
        if present:
            raise ValueError(f"{', '.join(present)} is computed or kept by the platform and cannot be set; change the "
                             "detection, or the signals and extractors it depends on.")
    return data


class BindingWrite(BaseModel):
    """An item's detection on one tech stack. Replaces the binding; `engine_guidance` omitted leaves it unchanged."""
    model_config = ConfigDict(extra="forbid")

    detection: dict = Field(description="`match` plus, for occurrence scope, `occurrence_source`: the same grammar an "
                                        "item's detection uses, read against this tech stack's signals.")
    excluded_roles: list[ProjectRole] = Field(default_factory=list)
    engine_guidance: str | None = Field(default=None, description="Self-contained text for a conversion engine. Omit to "
                                                                  "leave the stored guidance unchanged.")
    status: ItemStatus = "active"

    @model_validator(mode="before")
    @classmethod
    def _no_computed_fields(cls, data):
        return _reject_computed(data)


class VariantWrite(BaseModel):
    """One tech stack's form of a resolution. `engine_guidance` omitted leaves it unchanged."""
    model_config = ConfigDict(extra="forbid")

    is_default: bool = Field(default=False, description="At most one live default per item and tech stack.")
    target_description: str | None = None
    engine_guidance: str | None = None
    impact_rules: list = Field(default_factory=list)
    effort: EffortLevel | None = Field(default=None, description="Overrides the resolution's effort for this stack.")
    consumer_impact: ConsumerImpact | None = Field(default=None, description="Overrides the resolution's.")
    linux_compatible: bool = True
    container_ready: bool = True
    status: ItemStatus = "active"

    @model_validator(mode="before")
    @classmethod
    def _no_computed_fields(cls, data):
        return _reject_computed(data)


class SupportWrite(BaseModel):
    """Whether a tech stack's scan can see a signal, and which extractor claims it."""
    model_config = ConfigDict(extra="forbid")

    extractor_name: str
    introduced_in_version: str = Field(pattern=r"^\d+\.\d+\.\d+$", description=(
        "The first version of this tech stack's own registry stream that carries the signal, as X.Y.Z. Informational: "
        "the scan of a stack reads every supported signal, so detection does not compare it with a scan version."))

    @model_validator(mode="before")
    @classmethod
    def _no_computed_fields(cls, data):
        return _reject_computed(data)


class VariantOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    resolution_id: str
    tech_stack_id: str
    item_id: str
    is_default: bool
    target_description: str | None
    engine_guidance: str | None
    impact_rules: list
    effort: str | None
    consumer_impact: str | None
    linux_compatible: bool
    container_ready: bool
    status: str
    deleted_at: datetime.datetime | None
    deleted_by: str | None


class SupportOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    signal_name: str
    tech_stack_id: str
    extractor_name: str
    state: ReadinessState
    state_reason: dict | None
    introduced_in_version: str


class BindingOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    item_id: str
    tech_stack_id: str
    detection: dict
    excluded_roles: list
    engine_guidance: str | None
    state: ReadinessState
    state_reason: dict | None
    status: str
    deleted_at: datetime.datetime | None
    deleted_by: str | None
    edit_version: int
    variants: list[VariantOut] = Field(default_factory=list)
    signal_support: list[SupportOut] = Field(default_factory=list, description="The support rows for the signals this "
                                                                              "binding's detection reads.")


class BindingWriteResult(BaseModel):
    binding: BindingOut
    warnings: list = Field(default_factory=list)


class TechStackOut(BaseModel):
    id: str
    display_name: str
    status: str
    enabled: bool = Field(description="Switched on for this platform (ENABLED_TECH_STACKS; .NET is always on). Nothing "
                                      "about a stack that is not enabled is shown.")
    runtime: str | None = Field(default=None, description="The runtime an engagement sets a target version for, e.g. "
                                                          "'node' (engagements.target_runtimes). Null: none of its own.")


class SoftDeleteOut(BaseModel):
    item_id: str
    tech_stack_id: str
    resolution_id: str | None = None
    deleted_at: datetime.datetime | None
