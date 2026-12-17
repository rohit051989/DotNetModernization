import datetime
import uuid

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    Text,
    UniqueConstraint,
    func,
    text,
    SmallInteger,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base

LIFECYCLE_STATUS = ("draft", "active", "deprecated")
CONSUMER_IMPACT = ("none", "low", "medium", "high")
EFFORT = ("low", "medium", "high")
DECISION_STATUS = ("parked", "in_review", "approved", "superseded")
SCOPE_STATUS = ("active", "deferred")
# 25-STANDARDS-AND-VIEWPOINTS.md Part A1 — the quality concern that forced a
# higher-impact selection over the lift-and-shift default.
FORCING_PERSPECTIVE = (
    "SECURITY",
    "EVOLUTION",
    "REGULATION",
    "PERFORMANCE_SCALABILITY",
    "AVAILABILITY_RESILIENCE",
    "LOCATION",
    "DEVELOPMENT_RESOURCE",
)

# ---- pattern-classification (now item-detection) — catalog schema (24-PATTERN-CLASSIFICATION.md Part B1) ----
CLASSIFICATION_ROLE = ("PRIMARY", "SECONDARY", "PROJECT_ROLE")
PATTERN_SCOPE = ("PROJECT", "REPOSITORY")
RULES_STATUS = ("active", "awaiting_signals", "draft")
CATALOG_REVISION_ENTITY_TYPE = ("pattern", "target_state_option")
CATALOG_REVISION_OPERATION = ("insert", "update", "soft_delete")

# 25-STANDARDS-AND-VIEWPOINTS.md Part A2 — Rozanski & Woods. Nullable:
# governance and orchestration steps map to no viewpoint.
VIEWPOINT = (
    "CONTEXT",
    "FUNCTIONAL",
    "INFORMATION",
    "CONCURRENCY",
    "DEVELOPMENT",
    "DEPLOYMENT",
    "OPERATIONAL",
    "NONE",
)

ADAPTER_TYPE = ("python", "process", "http", "event", "stub")
# Combined codes (e.g. "P + S") denote shared authorship within one step and are
# stored verbatim — see 17-LIFECYCLE-STEPS.md "Owner codes". "C" is retired as a
# step owner (v2.0) and survives only on deprecated rows.
STEP_OWNER_CODE = ("P", "C", "S", "H", "P + S", "P + H")
IMPLEMENTATION_STATUS = ("stub", "implemented", "deprecated")
VALIDATION_STATUS = ("valid", "invalid")
BATCH_STATUS = (
    "STARTING",
    "STARTED",
    "COMPLETED",
    "FAILED",
    "STOPPING",
    "STOPPED",
    "ABANDONED",
    # A step waits for something outside the platform (the LLM category mapping's answers, 38-PATH-CLASSIFICATION.md
    # Part F): the execution pauses at it and continues, in the same execution, once it is resolved (app.workflow.waiting).
    "WAITING",
    "UNKNOWN",
)
TRIGGERED_BY = ("manual", "api", "resume", "schedule")
# 22-STEP-SEQUENCING-AND-POLICY.md Part D, split per
# 23-WORKFLOW-ADMINISTRATION.md Part A: POLICY_DISABLED became
# POLICY_DISABLED_GLOBAL / POLICY_DISABLED_ENGAGEMENT so the timeline can say
# which layer disabled the step. Null unless exit_status is SKIPPED (enforced
# by ck_wf_step_executions_skip_reason_pairing below).
SKIP_REASON = (
    "POLICY_DISABLED_GLOBAL",
    "POLICY_DISABLED_ENGAGEMENT",
    "CONDITION_FALSE",
    "TIER_NOT_APPLICABLE",
    "UPSTREAM_SKIPPED",
    "CASCADED_POLICY",
)
CLONE_URL_VERIFICATION = ("verified", "mismatch", "unverifiable", "not_applicable")
SOURCE_TYPE = ("local_path", "git_clone")
CRITICALITY = ("low", "medium", "high", "critical")
RETIREMENT_STATUS = ("active", "slated_for_retirement", "decommissioned")
INGEST_STATUS = ("registered", "cloning", "scanned", "scan_failed", "path_missing")
SOURCE_STATUS = ("active", "archived", "disabled", "inaccessible")
# Whether the registered folder is under git at all — distinct from
# source_status above (a provider-side lifecycle status, only ever knowable
# via a provider API). A legacy estate routinely contains folders that were
# never in source control (a file share, an old FTP drop); clone_url has no
# meaning for those. See 15-REPOSITORY-INGEST-UI.md Part C.
SOURCE_CONTROL_STATUS = ("GIT", "NONE")

# ---- solution-discovery — solution & project discovery (19-SOLUTION-DISCOVERY.md) ----
SCAN_STATUS = ("complete", "partial", "failed")
PARSE_STATUS = ("success", "partial", "failed", "out_of_scope")
# 'javascript', 'typescript' and 'npm' are the npm tech stack's (a4c8e1f7b2d6); the rest are .NET's.
PROJECT_FORMAT = ("legacy_msbuild", "sdk_style", "unknown")
PROJECT_LANGUAGE = ("csharp", "vb", "fsharp", "sql", "ssis", "cpp", "shared", "unknown", "javascript", "typescript")
SOLUTION_PROJECT_RESOLUTION_STATUS = ("resolved", "unresolved")
PROJECT_REFERENCE_RESOLUTION_STATUS = ("resolved", "unresolved", "external_repository")
PACKAGE_DECLARATION_SOURCE = ("packagereference", "packages_config", "package_json", "lockfile")  # last two: npm
PACKAGE_MANAGEMENT_STYLE = ("packagereference", "packages_config", "mixed", "none", "npm")
REPOSITORY_ARTIFACT_CATEGORY = (
    "build",
    "package",
    "pipeline",
    "container",
    "script",
    "configuration",
    "deployment",
    "documentation",
)

# ---- application-fingerprinting (21-APPLICATION-FINGERPRINTING.md Part E) ----
FINGERPRINT_STATUS = ("complete", "partial", "failed", "skipped", "not_supported")
# The sixteen categories from application-fingerprinting-v1.md section 19,
# SCREAMING_SNAKE_CASE per 21-APPLICATION-FINGERPRINTING.md Part D. Renaming any of
# these later means rewriting every signal registry entry and catalog detection
# rule that references it — see that doc's note on pattern-classification.
SIGNAL_CATEGORY = (
    "PROJECT_METADATA",
    "FRAMEWORK_REFERENCE",
    "PACKAGE_DEPENDENCY",
    "SOURCE_CONSTRUCT",
    "FILE_INDICATOR",
    "CONFIGURATION_INDICATOR",
    "ENTRY_POINT",
    "ENDPOINT_INDICATOR",
    "EXECUTION_INDICATOR",
    "HOSTING_INDICATOR",
    "UI_INDICATOR",
    "DATA_ACCESS_INDICATOR",
    "MESSAGING_INDICATOR",
    "SCHEDULING_INDICATOR",
    "DEPLOYMENT_INDICATOR",
    "TESTING_INDICATOR",
)
SIGNAL_TYPE = (
    "ATTRIBUTE",
    "BASE_CLASS",
    "FILE_PRESENCE",
    "INVOCATION",
    "CONFIG_ELEMENT",
    "PACKAGE",
    "ASSEMBLY",
    "NAMESPACE",
    "ROUTE",
    "ENTRY_POINT",
    # 21-APPLICATION-FINGERPRINTING.md Part D "Signal types" — added with
    # application-fingerprint@1.2.0. API_INVOCATION: use of a specific member
    # (DateTime.Now). LITERAL: a source or config value matching a pattern (a
    # Windows path); its evidence carries matchedValue.
    "API_INVOCATION",
    "LITERAL",
    # 38-UNUSED-CODE-AND-VULNERABILITY-ANALYSIS.md Part F: a finding of a compiler or analyzer rule over the compiled code (code-analysis).
    "DIAGNOSTIC",
)

# The nine source types from application-fingerprinting-v1.md section 18.
EVIDENCE_SOURCE_TYPE = (
    "PROJECT_FILE",
    "SOURCE_CODE",
    "CONFIGURATION",
    "FILE_STRUCTURE",
    "PACKAGE_REFERENCE",
    "ASSEMBLY_REFERENCE",
    "PIPELINE",
    "DEPLOYMENT_SCRIPT",
    "SOLUTION_METADATA",
)

# What source_path names — from the signal registry's evidence_kind field
# (25-STANDARDS-AND-VIEWPOINTS.md Part A3 addendum). FOLDER and NONE must
# never be treated as an openable file location by any consumer of
# fingerprint_signals (e.g. a future "view evidence" UI) — that assumption is
# exactly what broke the application-fingerprinting SARIF viewer.
SIGNAL_EVIDENCE_KIND = ("FILE", "FOLDER", "NONE")


class Pattern(Base):
    __tablename__ = "patterns"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    summary: Mapped[str] = mapped_column(Text, nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    legacy_stack: Mapped[str] = mapped_column(Text, nullable=False)
    category: Mapped[str] = mapped_column(Text, nullable=False)
    detection_rules: Mapped[dict] = mapped_column(JSONB, nullable=False)
    typical_indicators: Mapped[str | None] = mapped_column(Text)
    known_risks: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default="active")
    version: Mapped[int] = mapped_column(Integer, nullable=False, server_default="1")

    # ---- pattern-classification schema (24-PATTERN-CLASSIFICATION.md Part B1) ----
    # `detection_rules` holds the Part C signal-rules/1.0 structure. The
    # pre-pattern-classification tag-input rules this superseded lived in
    # `detection_rules_legacy` through J1-J4's transition; dropped once the
    # rule builder (J4) was verified (Part B4).
    classification_role: Mapped[str] = mapped_column(Text, nullable=False, server_default="PRIMARY")
    classification_family: Mapped[str | None] = mapped_column(Text)
    classification_value: Mapped[str | None] = mapped_column(Text)
    scope: Mapped[str] = mapped_column(Text, nullable=False, server_default="PROJECT")
    priority: Mapped[int] = mapped_column(Integer, nullable=False, server_default="50")
    compatible_with: Mapped[list] = mapped_column(JSONB, nullable=False, server_default="[]")
    conflicts_with: Mapped[list] = mapped_column(JSONB, nullable=False, server_default="[]")
    anchor_signals: Mapped[list] = mapped_column(JSONB, nullable=False, server_default="[]")
    eligibility: Mapped[dict | None] = mapped_column(JSONB)
    analysis_requirements: Mapped[dict | None] = mapped_column(JSONB)
    thresholds: Mapped[dict] = mapped_column(
        JSONB, nullable=False, server_default='{"minimumScore": 70, "highConfidenceScore": 90}'
    )
    rules_status: Mapped[str] = mapped_column(Text, nullable=False, server_default="draft")
    required_signals_pending: Mapped[list] = mapped_column(JSONB, nullable=False, server_default="[]")

    created_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    deleted_at: Mapped[datetime.datetime | None] = mapped_column(DateTime(timezone=True))
    deleted_by: Mapped[str | None] = mapped_column(Text)

    __table_args__ = (
        CheckConstraint(
            f"status IN {LIFECYCLE_STATUS}", name="ck_patterns_status"
        ),
        CheckConstraint(
            f"classification_role IN {CLASSIFICATION_ROLE}", name="ck_patterns_classification_role"
        ),
        CheckConstraint(f"scope IN {PATTERN_SCOPE}", name="ck_patterns_scope"),
        CheckConstraint(f"rules_status IN {RULES_STATUS}", name="ck_patterns_rules_status"),
        Index("ix_patterns_status", "status"),
        Index("ix_patterns_category", "category"),
        Index("ix_patterns_not_deleted", "id", postgresql_where=text("deleted_at IS NULL")),
        Index("ix_patterns_rules_status", "rules_status"),
    )


class TargetStateOption(Base):
    __tablename__ = "target_state_options"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    pattern_id: Mapped[str] = mapped_column(
        Text, ForeignKey("patterns.id", ondelete="RESTRICT"), nullable=False
    )
    name: Mapped[str] = mapped_column(Text, nullable=False)
    summary: Mapped[str] = mapped_column(Text, nullable=False)
    target_stack: Mapped[str] = mapped_column(Text, nullable=False)
    consumer_impact: Mapped[str] = mapped_column(Text, nullable=False)
    effort: Mapped[str] = mapped_column(Text, nullable=False)
    linux_compatible: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default="true"
    )
    container_ready: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default="true"
    )
    is_lift_and_shift: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default="false"
    )
    is_recommended: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default="false"
    )
    engine_support: Mapped[dict | None] = mapped_column(JSONB)
    playbook_md: Mapped[str | None] = mapped_column(Text)
    prerequisites: Mapped[str | None] = mapped_column(Text)
    known_limitations: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default="active")
    version: Mapped[int] = mapped_column(Integer, nullable=False, server_default="1")
    created_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    deleted_at: Mapped[datetime.datetime | None] = mapped_column(DateTime(timezone=True))
    deleted_by: Mapped[str | None] = mapped_column(Text)

    __table_args__ = (
        UniqueConstraint("pattern_id", "name", name="uq_target_state_options_pattern_name"),
        CheckConstraint(
            f"status IN {LIFECYCLE_STATUS}", name="ck_target_state_options_status"
        ),
        CheckConstraint(
            f"consumer_impact IN {CONSUMER_IMPACT}",
            name="ck_target_state_options_consumer_impact",
        ),
        CheckConstraint(f"effort IN {EFFORT}", name="ck_target_state_options_effort"),
        Index("ix_target_state_options_pattern_id", "pattern_id"),
        Index("ix_target_state_options_status", "status"),
        Index(
            "ix_target_state_options_not_deleted", "id", postgresql_where=text("deleted_at IS NULL")
        ),
    )


class CatalogRevision(Base):
    """One row per mutating write to `patterns` or `target_state_options`.
    The current catalog revision is `MAX(id)` — a monotonic integer that never
    goes backwards, since nothing here is ever hard-deleted. Recorded on every
    classification (pattern-classification, now item-detection) so a result can always be traced back to the exact
    catalog state that produced it (24-PATTERN-CLASSIFICATION.md Part H)."""

    __tablename__ = "catalog_revisions"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    entity_type: Mapped[str] = mapped_column(Text, nullable=False)
    entity_id: Mapped[str] = mapped_column(Text, nullable=False)
    operation: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    __table_args__ = (
        CheckConstraint(
            f"entity_type IN {CATALOG_REVISION_ENTITY_TYPE}", name="ck_catalog_revisions_entity_type"
        ),
        CheckConstraint(
            f"operation IN {CATALOG_REVISION_OPERATION}", name="ck_catalog_revisions_operation"
        ),
        Index("ix_catalog_revisions_entity", "entity_type", "entity_id"),
    )


class TechStack(Base):
    """A tech stack the platform can work with (dotnet, npm, later others). Reference data: a row tags nothing. Which
    stacks are switched on is the ENABLED_TECH_STACKS setting (app.techstacks), not this table."""

    __tablename__ = "tech_stacks"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    display_name: Mapped[str] = mapped_column(Text, nullable=False)
    project_languages: Mapped[list] = mapped_column(JSONB, nullable=False, server_default=text("'[]'::jsonb"))
    package_manager: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default="planned")
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")


class Engagement(Base):
    __tablename__ = "engagements"

    # The target per tech stack, e.g. {"dotnet": "net10.0", "node": "22"}. NULL: only target_framework applies.
    target_runtimes: Mapped[dict | None] = mapped_column(JSONB)

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    client_name: Mapped[str] = mapped_column(Text, nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    target_platform: Mapped[str | None] = mapped_column(Text)
    default_posture: Mapped[str] = mapped_column(
        Text, nullable=False, server_default="lift-and-shift"
    )
    # dependency-assessment (30-DEPENDENCY-ASSESSMENT Part C1): the framework packages must support.
    target_framework: Mapped[str] = mapped_column(Text, nullable=False, server_default="net10.0")
    # dependency-and-context-map (31-DEPENDENCY-AND-CONTEXT-MAP Part C1): the environment whose host names a
    # service in the endpoint register. Null: group by the host as found.
    production_environment: Mapped[str | None] = mapped_column(Text)
    # 29-ENTRY-POINT-AND-OUTBOUND-INVENTORIES C11: the WCF client package version (System.ServiceModel.*) the
    # engagement targets; the SOAP report flags probe evidence older than it. Null: the version the WCF client
    # matrices record for target_framework.
    target_wcf_client_version: Mapped[str | None] = mapped_column(Text)
    # outbound-invocation-inventory (29-ENTRY-POINT-AND-OUTBOUND-INVENTORIES Part C9, 1.3.0): globs for Web Deploy SetParameters
    # files. Null means **/SetParam*.xml and **/SetParameters*.xml.
    deploy_parameter_globs: Mapped[list | None] = mapped_column(JSONB)
    # 36-COPILOT-ENHANCED-CONVERSION Part I: the engines and LLM providers this engagement's code may be
    # sent to, [{provider, organisation}], enforced by app.engine.boundary. Empty by default: nothing is
    # allowed until a person sets it. Names and organisations only; never a credential.
    engine_allowlist: Mapped[list] = mapped_column(JSONB, nullable=False, server_default=text("'[]'::jsonb"))
    # 36-COPILOT-ENHANCED-CONVERSION Part Q: the conversion engine its repositories use unless one chooses its own
    # ('github-copilot' or 'claude-code'). Chosen at creation, changed by an admin; every existing engagement kept Copilot.
    default_engine: Mapped[str] = mapped_column(Text, nullable=False, server_default="github-copilot")
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default="active")
    created_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    deleted_at: Mapped[datetime.datetime | None] = mapped_column(DateTime(timezone=True))
    deleted_by: Mapped[str | None] = mapped_column(Text)
    # Bumped on every edit of the engagement's settings: an edit from a stale copy is refused (app.auth.versions).
    version: Mapped[int] = mapped_column(Integer, nullable=False, server_default="1")
    # The engagement's conventions (logging, naming, error format and the like), carried in the top-level instructions
    # of every conversion of its repositories, for both engines (36-COPILOT-ENHANCED-CONVERSION "Engagement guidance").
    conventions: Mapped[str | None] = mapped_column(Text)

    __table_args__ = (
        CheckConstraint(f"status IN {LIFECYCLE_STATUS}", name="ck_engagements_status"),
        CheckConstraint("default_engine IN ('github-copilot', 'claude-code')", name="ck_engagements_default_engine"),
    )


class DecisionRecord(Base):
    __tablename__ = "decision_records"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid()
    )
    engagement_id: Mapped[str] = mapped_column(
        Text, ForeignKey("engagements.id"), nullable=False
    )
    pattern_id: Mapped[str] = mapped_column(
        Text, ForeignKey("patterns.id"), nullable=False
    )
    selected_target_state_id: Mapped[str | None] = mapped_column(
        Text, ForeignKey("target_state_options.id")
    )
    candidates_considered: Mapped[list | None] = mapped_column(JSONB)
    evaluation_notes: Mapped[str | None] = mapped_column(Text)
    forcing_perspective: Mapped[str | None] = mapped_column(Text)
    forcing_rationale: Mapped[str | None] = mapped_column(Text)
    rationale: Mapped[str | None] = mapped_column(Text)
    approver_name: Mapped[str | None] = mapped_column(Text)
    approver_role: Mapped[str | None] = mapped_column(Text)
    decision_date: Mapped[datetime.date | None] = mapped_column(Date)
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default="parked")
    created_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    deleted_at: Mapped[datetime.datetime | None] = mapped_column(DateTime(timezone=True))
    deleted_by: Mapped[str | None] = mapped_column(Text)
    # Bumped on every edit: an edit from a stale copy is refused (app.auth.versions).
    version: Mapped[int] = mapped_column(Integer, nullable=False, server_default="1")

    __table_args__ = (
        CheckConstraint(
            f"status IN {DECISION_STATUS}", name="ck_decision_records_status"
        ),
        CheckConstraint(
            f"forcing_perspective IS NULL OR forcing_perspective IN {FORCING_PERSPECTIVE}",
            name="ck_decision_records_forcing_perspective",
        ),
        Index("ix_decision_records_engagement_id", "engagement_id"),
        Index("ix_decision_records_pattern_id", "pattern_id"),
        Index("ix_decision_records_status", "status"),
        Index(
            "uq_decision_records_live_per_pattern",
            "engagement_id",
            "pattern_id",
            unique=True,
            postgresql_where=text("status <> 'superseded' AND deleted_at IS NULL"),
        ),
    )


class EngagementPattern(Base):
    """The client-scoped overlay on a master pattern. Lazy: absence of a row
    means active and not deleted for that engagement — see 02-DATA-MODEL.md."""

    __tablename__ = "engagement_patterns"

    engagement_id: Mapped[str] = mapped_column(
        Text, ForeignKey("engagements.id"), primary_key=True
    )
    pattern_id: Mapped[str] = mapped_column(
        Text, ForeignKey("patterns.id"), primary_key=True
    )
    scope_status: Mapped[str] = mapped_column(Text, nullable=False, server_default="active")
    deferred_reason: Mapped[str | None] = mapped_column(Text)
    deleted_at: Mapped[datetime.datetime | None] = mapped_column(DateTime(timezone=True))
    deleted_by: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    __table_args__ = (
        CheckConstraint(f"scope_status IN {SCOPE_STATUS}", name="ck_engagement_patterns_scope_status"),
        Index("ix_engagement_patterns_engagement_id", "engagement_id"),
        Index("ix_engagement_patterns_engagement_scope_status", "engagement_id", "scope_status"),
    )


class EngagementFeed(Base):
    """A NuGet feed an engagement's scans ask, listed in its Artifactory tab. Never a credential: the login comes from
    NuGet.config or the scanning machine's environment (docs/39-ARTIFACTORY.md)."""

    __tablename__ = "engagement_feeds"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    engagement_id: Mapped[str] = mapped_column(Text, ForeignKey("engagements.id", ondelete="CASCADE"), nullable=False)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    url: Mapped[str] = mapped_column(Text, nullable=False)
    url_normalised: Mapped[str] = mapped_column(Text, nullable=False)
    created_by: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    deleted_at: Mapped[datetime.datetime | None] = mapped_column(DateTime(timezone=True))
    deleted_by: Mapped[str | None] = mapped_column(Text)
    # An admin may edit a saved artifactory's URL or name: the edit names this version (app.auth.versions).
    version: Mapped[int] = mapped_column(Integer, nullable=False, server_default="1")
    updated_at: Mapped[datetime.datetime | None] = mapped_column(DateTime(timezone=True))
    updated_by: Mapped[str | None] = mapped_column(Text)

    __table_args__ = (
        Index("uq_engagement_feeds_live_url", "engagement_id", "url_normalised", unique=True,
              postgresql_where=text("deleted_at IS NULL")),
        Index("uq_engagement_feeds_live_name", "engagement_id", text("lower(name)"), unique=True,
              postgresql_where=text("deleted_at IS NULL")),
    )


PROBE_OUTCOMES = ("passed", "failed", "error")
MATRIX_KINDS = ("support", "platform")


class EngagementProbeEvidence(Base):
    """A WCF client matrix probe run in this engagement's (the client's)
    environment — 29-ENTRY-POINT-AND-OUTBOUND-INVENTORIES.md C10, the probe
    evidence boundary. Client data: it lives here, with the engagement, never in
    a shipped matrix file. `content` is the evidence document exactly as written;
    `sha256` is its hash then, so a changed or emptied document shows as
    evidence missing."""

    __tablename__ = "engagement_probe_evidence"

    engagement_id: Mapped[str] = mapped_column(Text, ForeignKey("engagements.id"), primary_key=True)
    id: Mapped[str] = mapped_column(Text, primary_key=True)
    scenario: Mapped[str] = mapped_column(Text, nullable=False)
    where: Mapped[str] = mapped_column(Text, nullable=False)
    outcome: Mapped[str] = mapped_column(Text, nullable=False)
    error_type: Mapped[str | None] = mapped_column(Text)
    attribution: Mapped[str | None] = mapped_column(Text)
    # A control run (the same scenario on the Windows host, or with WCF's own Cryptography.Xml): its main probe's id.
    control_of: Mapped[str | None] = mapped_column(Text)
    covers: Mapped[dict | None] = mapped_column(JSONB)
    # The shipped matrix entries (runtime and platform) it bears on.
    matrix_entries: Mapped[list] = mapped_column(JSONB, nullable=False)
    content: Mapped[str | None] = mapped_column(Text)
    sha256: Mapped[str] = mapped_column(Text, nullable=False)
    probed_on: Mapped[datetime.date] = mapped_column(Date, nullable=False)
    created_at: Mapped[datetime.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    __table_args__ = (
        CheckConstraint(f"outcome IN {PROBE_OUTCOMES}", name="ck_engagement_probe_evidence_outcome"),
        Index("ix_engagement_probe_evidence_engagement_id", "engagement_id"),
    )


class EngagementMatrixConfirmation(Base):
    """A person's confirmation of a shipped WCF client matrix entry, made in this
    engagement on this engagement's probe evidence: client data, applied on top
    of the shipped matrix the way engagement decisions overlay the catalog
    (29 C10). One row per entry the decision names; the decision itself is
    carried on each row (who, when, the instruction verbatim, every entry it
    named). Never deleted: a revert sets reverted_at."""

    __tablename__ = "engagement_matrix_confirmations"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    engagement_id: Mapped[str] = mapped_column(Text, ForeignKey("engagements.id"), nullable=False)
    matrix_kind: Mapped[str] = mapped_column(Text, nullable=False)
    entry_id: Mapped[str] = mapped_column(Text, nullable=False)
    decision_id: Mapped[str] = mapped_column(Text, nullable=False)
    decided_by: Mapped[str] = mapped_column(Text, nullable=False)
    decided_on: Mapped[datetime.date] = mapped_column(Date, nullable=False)
    instruction: Mapped[str] = mapped_column(Text, nullable=False)
    named_entries: Mapped[list] = mapped_column(JSONB, nullable=False)
    evidence_ids: Mapped[list] = mapped_column(JSONB, nullable=False)
    note: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    reverted_at: Mapped[datetime.datetime | None] = mapped_column(DateTime(timezone=True))
    reverted_by: Mapped[str | None] = mapped_column(Text)
    reverted_reason: Mapped[str | None] = mapped_column(Text)

    __table_args__ = (
        CheckConstraint(f"matrix_kind IN {MATRIX_KINDS}", name="ck_engagement_matrix_confirmations_kind"),
        CheckConstraint("named_entries ? entry_id", name="ck_engagement_matrix_confirmations_named"),
        CheckConstraint("jsonb_array_length(evidence_ids) > 0", name="ck_engagement_matrix_confirmations_evidence"),
        Index("uq_engagement_matrix_confirmations_active", "engagement_id", "matrix_kind", "entry_id", unique=True,
              postgresql_where=text("reverted_at IS NULL")),
    )


class StepPolicy(Base):
    """One policy row, at either the global or engagement layer — see
    23-WORKFLOW-ADMINISTRATION.md Part A. `engagement_id IS NULL` means
    global ("nobody should run this yet"); a non-null `engagement_id` means
    a client-specific override ("this client does not want this").
    Precedence is engagement beats global beats default (absence of any row).
    This table only ever holds deviations from default, so a newly
    registered step needs no backfill."""

    __tablename__ = "step_policies"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid()
    )
    # Null means global — a row scoped to every engagement at once, not to
    # one in particular.
    engagement_id: Mapped[str | None] = mapped_column(Text, ForeignKey("engagements.id"), nullable=True)
    step_name: Mapped[str] = mapped_column(
        Text, ForeignKey("wf_step_registrations.step_name"), nullable=False
    )
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="true")
    # Required in either direction (Part A): "why is this step running for
    # Client A when it is globally off" needs an answer as much as the
    # reverse. A cascade-created row's reason is always the literal
    # "cascaded from disabling <step_name>" — the runtime distinguishes
    # skip_reason CASCADED_POLICY from POLICY_DISABLED_GLOBAL /
    # POLICY_DISABLED_ENGAGEMENT by that convention rather than a separate
    # column (spec documents no such column).
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    set_by: Mapped[str | None] = mapped_column(Text)
    set_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    created_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    __table_args__ = (
        # A plain UNIQUE(engagement_id, step_name) would treat every NULL
        # engagement_id as distinct, allowing duplicate global rows — two
        # partial indexes instead, one per layer.
        Index(
            "uq_step_policies_global_step",
            "step_name",
            unique=True,
            postgresql_where=text("engagement_id IS NULL"),
        ),
        Index(
            "uq_step_policies_engagement_step",
            "engagement_id",
            "step_name",
            unique=True,
            postgresql_where=text("engagement_id IS NOT NULL"),
        ),
        Index("ix_step_policies_engagement_id", "engagement_id"),
    )


class WfStepRegistration(Base):
    """The registry of known engine steps — see 10-ENGINE-CONCEPTS.md."""

    __tablename__ = "wf_step_registrations"

    step_name: Mapped[str] = mapped_column(Text, primary_key=True)
    lifecycle_step_no: Mapped[int | None] = mapped_column(Integer)
    display_name: Mapped[str] = mapped_column(Text, nullable=False)
    owner_code: Mapped[str] = mapped_column(Text, nullable=False)
    version: Mapped[str] = mapped_column(Text, nullable=False)
    adapter_type: Mapped[str] = mapped_column(Text, nullable=False)
    adapter_config: Mapped[dict] = mapped_column(JSONB, nullable=False)
    consumes: Mapped[list] = mapped_column(JSONB, nullable=False)
    produces: Mapped[list] = mapped_column(JSONB, nullable=False)
    implementation_status: Mapped[str] = mapped_column(Text, nullable=False)
    owner_team: Mapped[str | None] = mapped_column(Text)
    viewpoint: Mapped[str | None] = mapped_column(Text)
    # Soft delete = the slug was renamed (the step lives on under
    # `superseded_by`); the row leaves the step list but still resolves by
    # name for wf_step_executions history. Distinct from
    # implementation_status 'deprecated', which means the step left the
    # lifecycle and stays listed. See migration e5c1d7a93f20.
    deleted_at: Mapped[datetime.datetime | None] = mapped_column(DateTime(timezone=True))
    deleted_by: Mapped[str | None] = mapped_column(Text)
    # Plain text pointer, not an FK: a retired row may point at a v2 step
    # that is registered later.
    superseded_by: Mapped[str | None] = mapped_column(Text)
    retired_reason: Mapped[str | None] = mapped_column(Text)
    registered_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    __table_args__ = (
        CheckConstraint(f"owner_code IN {STEP_OWNER_CODE}", name="ck_wf_step_registrations_owner_code"),
        # 'C' stays in STEP_OWNER_CODE only so deprecated rows keep their
        # true historical owner — no live step is owned by an engine
        # (17-LIFECYCLE-STEPS.md v2.0 "Owner codes").
        CheckConstraint(
            "owner_code <> 'C' OR implementation_status = 'deprecated'",
            name="ck_wf_step_registrations_no_engine_owner",
        ),
        CheckConstraint(f"adapter_type IN {ADAPTER_TYPE}", name="ck_wf_step_registrations_adapter_type"),
        CheckConstraint(
            f"implementation_status IN {IMPLEMENTATION_STATUS}",
            name="ck_wf_step_registrations_implementation_status",
        ),
        CheckConstraint(
            f"viewpoint IS NULL OR viewpoint IN {VIEWPOINT}", name="ck_wf_step_registrations_viewpoint"
        ),
    )


class WfJobDefinition(Base):
    __tablename__ = "wf_job_definitions"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid()
    )
    job_name: Mapped[str] = mapped_column(Text, nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    definition: Mapped[dict] = mapped_column(JSONB, nullable=False)
    # The exact YAML text this row was stored from — for the job definition
    # viewer's "Raw YAML" panel (22-STEP-SEQUENCING-AND-POLICY.md Part E).
    # Nullable only because rows stored before this column existed have none.
    source_yaml: Mapped[str | None] = mapped_column(Text)
    checksum: Mapped[str] = mapped_column(Text, nullable=False)
    validation_status: Mapped[str] = mapped_column(Text, nullable=False)
    validation_errors: Mapped[list | None] = mapped_column(JSONB)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="true")
    created_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    __table_args__ = (
        UniqueConstraint("job_name", "version", name="uq_wf_job_definitions_job_name_version"),
        CheckConstraint(
            f"validation_status IN {VALIDATION_STATUS}", name="ck_wf_job_definitions_validation_status"
        ),
        Index(
            "uq_wf_job_definitions_active_job_name",
            "job_name",
            unique=True,
            postgresql_where=text("is_active"),
        ),
    )


class WfJobInstance(Base):
    __tablename__ = "wf_job_instances"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid()
    )
    job_name: Mapped[str] = mapped_column(Text, nullable=False)
    job_key: Mapped[str] = mapped_column(Text, nullable=False)
    parameters: Mapped[dict] = mapped_column(JSONB, nullable=False)
    created_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    __table_args__ = (
        UniqueConstraint("job_name", "job_key", name="uq_wf_job_instances_job_name_job_key"),
        Index("ix_wf_job_instances_repository_id", text("(parameters ->> 'repository_id')")),
        Index("ix_wf_job_instances_engagement_id", text("(parameters ->> 'engagement_id')")),
    )


class WfJobExecution(Base):
    __tablename__ = "wf_job_executions"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid()
    )
    job_instance_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("wf_job_instances.id"), nullable=False
    )
    job_definition_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("wf_job_definitions.id"), nullable=False
    )
    execution_number: Mapped[int] = mapped_column(Integer, nullable=False)
    batch_status: Mapped[str] = mapped_column(Text, nullable=False)
    exit_status: Mapped[str | None] = mapped_column(Text)
    exit_message: Mapped[str | None] = mapped_column(Text)
    execution_context: Mapped[dict] = mapped_column(JSONB, nullable=False, server_default="{}")
    started_at: Mapped[datetime.datetime | None] = mapped_column(DateTime(timezone=True))
    ended_at: Mapped[datetime.datetime | None] = mapped_column(DateTime(timezone=True))
    engine_version: Mapped[str] = mapped_column(Text, nullable=False)
    triggered_by: Mapped[str | None] = mapped_column(Text)
    # The machine, and the person, that queued it: a backend runs only jobs queued on its own machine (several
    # backends share one database). Null for a job queued before sign-in existed.
    queued_by_host: Mapped[str | None] = mapped_column(Text)
    queued_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL", name="fk_wf_job_executions_queued_by"))
    created_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    __table_args__ = (
        CheckConstraint(f"batch_status IN {BATCH_STATUS}", name="ck_wf_job_executions_batch_status"),
        CheckConstraint(
            f"triggered_by IS NULL OR triggered_by IN {TRIGGERED_BY}",
            name="ck_wf_job_executions_triggered_by",
        ),
        Index("ix_wf_job_executions_job_instance_id_created_at", "job_instance_id", text("created_at DESC")),
        Index("ix_wf_job_executions_created_at", text("created_at DESC")),
        Index("ix_wf_job_executions_batch_status_created_at", "batch_status", text("created_at DESC")),
    )


class WfStepExecution(Base):
    __tablename__ = "wf_step_executions"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid()
    )
    job_execution_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("wf_job_executions.id"), nullable=False
    )
    step_name: Mapped[str] = mapped_column(Text, nullable=False)
    step_version: Mapped[str] = mapped_column(Text, nullable=False)
    partition_key: Mapped[str | None] = mapped_column(Text)
    attempt: Mapped[int] = mapped_column(Integer, nullable=False, server_default="1")
    batch_status: Mapped[str] = mapped_column(Text, nullable=False)
    exit_status: Mapped[str | None] = mapped_column(Text)
    exit_message: Mapped[str | None] = mapped_column(Text)
    skip_reason: Mapped[str | None] = mapped_column(Text)
    read_count: Mapped[int] = mapped_column(Integer, server_default="0")
    write_count: Mapped[int] = mapped_column(Integer, server_default="0")
    skip_count: Mapped[int] = mapped_column(Integer, server_default="0")
    commit_count: Mapped[int] = mapped_column(Integer, server_default="0")
    execution_context: Mapped[dict] = mapped_column(JSONB, nullable=False, server_default="{}")
    diagnostics: Mapped[list | None] = mapped_column(JSONB)
    inputs_resolved: Mapped[list | None] = mapped_column(JSONB)
    stdout_tail: Mapped[str | None] = mapped_column(Text)
    stderr_tail: Mapped[str | None] = mapped_column(Text)
    # The last progress the step reported while running: {phase, done, total, item, ...} (app.workflow.processes).
    progress: Mapped[dict | None] = mapped_column(JSONB)
    progress_at: Mapped[datetime.datetime | None] = mapped_column(DateTime(timezone=True))
    carried_forward: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")
    working_dir: Mapped[str | None] = mapped_column(Text)
    started_at: Mapped[datetime.datetime | None] = mapped_column(DateTime(timezone=True))
    ended_at: Mapped[datetime.datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        CheckConstraint(f"batch_status IN {BATCH_STATUS}", name="ck_wf_step_executions_batch_status"),
        CheckConstraint(f"skip_reason IS NULL OR skip_reason IN {SKIP_REASON}", name="ck_wf_step_executions_skip_reason"),
        CheckConstraint(
            "skip_reason IS NULL OR exit_status = 'SKIPPED'",
            name="ck_wf_step_executions_skip_reason_pairing",
        ),
        Index("ix_wf_step_executions_job_execution_id_step_name", "job_execution_id", "step_name"),
    )


class WfArtifact(Base):
    __tablename__ = "wf_artifacts"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid()
    )
    step_execution_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("wf_step_executions.id"), nullable=False
    )
    job_execution_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("wf_job_executions.id"), nullable=False
    )
    artifact_type: Mapped[str] = mapped_column(Text, nullable=False)
    artifact_version: Mapped[str] = mapped_column(Text, nullable=False)
    uri: Mapped[str] = mapped_column(Text, nullable=False)
    checksum: Mapped[str] = mapped_column(Text, nullable=False)
    size_bytes: Mapped[int | None] = mapped_column(BigInteger)
    artifact_metadata: Mapped[dict | None] = mapped_column("metadata", JSONB)
    created_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    __table_args__ = (
        Index("ix_wf_artifacts_job_execution_id_artifact_type", "job_execution_id", "artifact_type"),
        Index("ix_wf_artifacts_step_execution_id", "step_execution_id"),
    )


class Repository(Base):
    """Registered local repository for phase 0 discovery — see
    15-REPOSITORY-INGEST-UI.md Part C. Replaces the definition in
    13-REPOSITORY-INGEST.md."""

    __tablename__ = "repositories"

    # The tech stacks found in the repository, for the list's filter. NULL: not recorded (legacy, .NET).
    tech_stacks: Mapped[list | None] = mapped_column(JSONB)

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid()
    )
    engagement_id: Mapped[str] = mapped_column(Text, ForeignKey("engagements.id"), nullable=False)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    root_folder_name: Mapped[str] = mapped_column(Text, nullable=False)
    slug: Mapped[str] = mapped_column(Text, nullable=False)
    local_path: Mapped[str] = mapped_column(Text, nullable=False)
    local_path_normalised: Mapped[str] = mapped_column(Text, nullable=False)
    # Nullable — a folder that was never under source control has no
    # canonical URL to assert. Required only when source_control_status is
    # GIT; see ck_repositories_clone_url_required_for_git below.
    clone_url: Mapped[str | None] = mapped_column(Text)
    clone_url_normalised: Mapped[str | None] = mapped_column(Text)
    detected_clone_url: Mapped[str | None] = mapped_column(Text)
    clone_url_verification: Mapped[str] = mapped_column(
        Text, nullable=False, server_default="unverifiable"
    )
    # GIT when the folder has a .git directory, NONE otherwise. Re-derived on
    # every scan (repository_ingest.py), not just at registration — a folder
    # can be migrated into source control after being registered.
    source_control_status: Mapped[str] = mapped_column(Text, nullable=False, server_default="NONE")
    source_type: Mapped[str] = mapped_column(Text, nullable=False)
    provider: Mapped[str | None] = mapped_column(Text)
    default_branch: Mapped[str | None] = mapped_column(Text)

    description: Mapped[str | None] = mapped_column(Text)
    technical_owner: Mapped[str | None] = mapped_column(Text)
    criticality: Mapped[str] = mapped_column(Text, nullable=False, server_default="medium")
    retirement_status: Mapped[str] = mapped_column(Text, nullable=False, server_default="active")
    # Where the application is hosted now and where it is going (windows or linux); an admin sets them. The Linux
    # compatibility list is shown only for windows to linux.
    current_hosting_os: Mapped[str] = mapped_column(Text, nullable=False, server_default="windows")
    target_hosting_os: Mapped[str] = mapped_column(Text, nullable=False, server_default="linux")
    # The repository's last chosen conversion mode (app.engine.modes): 'ai-assistant' or an installation-specific
    # extension's id, offered first the next time an action asks. Null, or a value that is not a mode (an engine kept
    # from before 2026-11-23): no choice, never acted on.
    conversion_engine: Mapped[str | None] = mapped_column(Text)
    # How many choices were made (0: none), and who made the last, from which machine and when.
    conversion_engine_version: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    conversion_engine_by: Mapped[str | None] = mapped_column(Text)
    conversion_engine_on: Mapped[str | None] = mapped_column(Text)
    conversion_engine_at: Mapped[datetime.datetime | None] = mapped_column(DateTime(timezone=True))
    tags: Mapped[list] = mapped_column(JSONB, nullable=False, server_default="[]")
    notes: Mapped[str | None] = mapped_column(Text)

    has_git_history: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")
    ingest_commit_sha: Mapped[str | None] = mapped_column(Text)
    size_bytes: Mapped[int | None] = mapped_column(BigInteger)
    file_count: Mapped[int | None] = mapped_column(Integer)
    ingest_status: Mapped[str] = mapped_column(Text, nullable=False)
    ingest_error: Mapped[str | None] = mapped_column(Text)
    ingest_token: Mapped[str | None] = mapped_column(Text)
    # git's latest progress line while a repository registered by URL is cloned or fetched (ingest_status 'cloning').
    clone_progress: Mapped[str | None] = mapped_column(Text)

    # docs/19 Part A — repository-ingest amendments feeding solution-discovery's requirements.
    organization: Mapped[str | None] = mapped_column(Text)
    last_commit_date: Mapped[datetime.datetime | None] = mapped_column(DateTime(timezone=True))
    primary_languages: Mapped[list | None] = mapped_column(JSONB)
    # Source-control platform status — only knowable via a provider API, so
    # always null for local_path. Deliberately distinct from ingest_status
    # (did our scan work?) and retirement_status (in modernization scope?).
    source_status: Mapped[str | None] = mapped_column(Text)

    first_registered_at: Mapped[datetime.datetime | None] = mapped_column(DateTime(timezone=True))
    last_scanned_at: Mapped[datetime.datetime | None] = mapped_column(DateTime(timezone=True))
    deleted_at: Mapped[datetime.datetime | None] = mapped_column(DateTime(timezone=True))
    deleted_by: Mapped[str | None] = mapped_column(Text)
    # Its owner before a repository could have several (2026-12-18): kept, unchanged, and read only as the owner of
    # the conversions prepared before then, whose records name none. The owners are RepositoryOwner rows
    # (app.repositories.owners).
    owner_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL", name="fk_repositories_owner"))
    # The machine of the checkout the latest discovery scanned (`local_path`): the machine it was registered on until
    # another owner scans it from their own clone (app.repositories.owners.point_at). Its raw outputs are there.
    registered_host: Mapped[str | None] = mapped_column(Text)
    # The owner list's version, for the edit check (app.auth.versions).
    owners_version: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    created_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    __table_args__ = (
        CheckConstraint(
            f"clone_url_verification IN {CLONE_URL_VERIFICATION}",
            name="ck_repositories_clone_url_verification",
        ),
        CheckConstraint(
            f"source_control_status IN {SOURCE_CONTROL_STATUS}",
            name="ck_repositories_source_control_status",
        ),
        CheckConstraint(
            "source_control_status != 'GIT' OR clone_url IS NOT NULL",
            name="ck_repositories_clone_url_required_for_git",
        ),
        CheckConstraint(f"source_type IN {SOURCE_TYPE}", name="ck_repositories_source_type"),
        CheckConstraint(f"criticality IN {CRITICALITY}", name="ck_repositories_criticality"),
        CheckConstraint(
            f"retirement_status IN {RETIREMENT_STATUS}", name="ck_repositories_retirement_status"
        ),
        CheckConstraint("current_hosting_os IN ('windows', 'linux')", name="ck_repositories_current_hosting_os"),
        CheckConstraint("target_hosting_os IN ('windows', 'linux')", name="ck_repositories_target_hosting_os"),
        CheckConstraint("conversion_engine IS NULL OR conversion_engine ~ '^[a-z][a-z0-9-]{0,63}$'",
                        name="ck_repositories_conversion_engine"),
        CheckConstraint(f"ingest_status IN {INGEST_STATUS}", name="ck_repositories_ingest_status"),
        CheckConstraint(
            f"source_status IS NULL OR source_status IN {SOURCE_STATUS}",
            name="ck_repositories_source_status",
        ),
        Index(
            "uq_repositories_engagement_clone_url_normalised",
            "engagement_id",
            "clone_url_normalised",
            unique=True,
            postgresql_where=text("deleted_at IS NULL AND clone_url_normalised IS NOT NULL"),
        ),
        Index(
            "uq_repositories_engagement_root_folder_name",
            "engagement_id",
            "root_folder_name",
            unique=True,
            postgresql_where=text("deleted_at IS NULL"),
        ),
        Index(
            "uq_repositories_engagement_local_path_normalised",
            "engagement_id",
            "local_path_normalised",
            unique=True,
            postgresql_where=text("deleted_at IS NULL"),
        ),
        Index("ix_repositories_engagement_id", "engagement_id"),
        Index("ix_repositories_ingest_status", "ingest_status"),
        Index("ix_repositories_retirement_status", "retirement_status"),
    )


class RepositoryStructure(Base):
    """1:1 summary written by solution-discovery. Separate from
    `repositories` so step ownership is explicit and replacement — delete by
    repository_id, then insert — is trivial. See
    19-SOLUTION-DISCOVERY.md Part C."""

    __tablename__ = "repository_structure"

    repository_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("repositories.id", ondelete="CASCADE"), primary_key=True
    )
    scan_status: Mapped[str] = mapped_column(Text, nullable=False)
    solution_count: Mapped[int | None] = mapped_column(Integer)
    project_file_count: Mapped[int | None] = mapped_column(Integer)
    projects_referenced_count: Mapped[int | None] = mapped_column(Integer)
    standalone_project_count: Mapped[int | None] = mapped_column(Integer)
    shared_project_count: Mapped[int | None] = mapped_column(Integer)
    unresolved_reference_count: Mapped[int | None] = mapped_column(Integer)
    out_of_scope_project_count: Mapped[int | None] = mapped_column(Integer)
    unknown_project_count: Mapped[int | None] = mapped_column(Integer)
    failed_parse_count: Mapped[int | None] = mapped_column(Integer)
    legacy_project_count: Mapped[int | None] = mapped_column(Integer)
    sdk_project_count: Mapped[int | None] = mapped_column(Integer)
    framework_families: Mapped[dict | None] = mapped_column(JSONB)
    artifact_counts: Mapped[dict | None] = mapped_column(JSONB)
    parse_warnings: Mapped[list | None] = mapped_column(JSONB)
    step_execution_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    scanned_at: Mapped[datetime.datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        CheckConstraint(f"scan_status IN {SCAN_STATUS}", name="ck_repository_structure_scan_status"),
    )


class Solution(Base):
    """A `.sln` file found on disk. See 19-SOLUTION-DISCOVERY.md Part C."""

    __tablename__ = "solutions"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid()
    )
    repository_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("repositories.id", ondelete="CASCADE"), nullable=False
    )
    name: Mapped[str] = mapped_column(Text, nullable=False)
    relative_path: Mapped[str] = mapped_column(Text, nullable=False)
    format_version: Mapped[str | None] = mapped_column(Text)
    visual_studio_version: Mapped[str | None] = mapped_column(Text)
    minimum_vs_version: Mapped[str | None] = mapped_column(Text)
    project_count: Mapped[int | None] = mapped_column(Integer)
    resolved_project_count: Mapped[int | None] = mapped_column(Integer)
    missing_project_count: Mapped[int | None] = mapped_column(Integer)
    solution_folder_count: Mapped[int | None] = mapped_column(Integer)
    shared_project_count: Mapped[int | None] = mapped_column(Integer)
    parse_status: Mapped[str] = mapped_column(Text, nullable=False)
    parse_error: Mapped[str | None] = mapped_column(Text)

    __table_args__ = (
        UniqueConstraint("repository_id", "relative_path", name="uq_solutions_repository_relative_path"),
        CheckConstraint(f"parse_status IN {PARSE_STATUS}", name="ck_solutions_parse_status"),
        Index("ix_solutions_repository_id", "repository_id"),
    )


class Project(Base):
    """A project file (`.csproj`, `.vbproj`, ...) found on disk. Raw metadata
    only — no interpretation. See 19-SOLUTION-DISCOVERY.md Parts C/D/E."""

    __tablename__ = "projects"

    # The project's tech stack (tech_stacks.id). NULL is a legacy row, which is .NET until the one-time
    # assignment script runs (docs/DATA-MODEL-MULTI-TECH-STACK.html).
    tech_stack_id: Mapped[str | None] = mapped_column(Text, ForeignKey("tech_stacks.id"))

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid()
    )
    repository_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("repositories.id", ondelete="CASCADE"), nullable=False
    )
    name: Mapped[str] = mapped_column(Text, nullable=False)
    relative_path: Mapped[str] = mapped_column(Text, nullable=False)
    extension: Mapped[str] = mapped_column(Text, nullable=False)
    structural_type: Mapped[str] = mapped_column(Text, nullable=False)
    project_format: Mapped[str] = mapped_column(Text, nullable=False)
    language: Mapped[str] = mapped_column(Text, nullable=False)
    assembly_name: Mapped[str | None] = mapped_column(Text)
    root_namespace: Mapped[str | None] = mapped_column(Text)
    output_type: Mapped[str | None] = mapped_column(Text)
    # solution-discovery (solution-project-inventory 2.1.0): the SDK the project file
    # declares, version stripped; 'none' for a legacy MSBuild project.
    project_sdk: Mapped[str | None] = mapped_column(Text)
    target_framework_raw: Mapped[str | None] = mapped_column(Text)
    target_frameworks_raw: Mapped[list | None] = mapped_column(JSONB)
    framework_family: Mapped[str | None] = mapped_column(Text)
    framework_version: Mapped[str | None] = mapped_column(Text)
    is_multi_targeting: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")
    solution_membership_count: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    is_standalone: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")
    project_reference_count: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    package_reference_count: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    package_management_style: Mapped[str] = mapped_column(Text, nullable=False)
    has_packages_config: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")
    parse_status: Mapped[str] = mapped_column(Text, nullable=False)
    parse_warnings: Mapped[list | None] = mapped_column(JSONB)

    __table_args__ = (
        UniqueConstraint("repository_id", "relative_path", name="uq_projects_repository_relative_path"),
        CheckConstraint(f"project_format IN {PROJECT_FORMAT}", name="ck_projects_project_format"),
        CheckConstraint(f"language IN {PROJECT_LANGUAGE}", name="ck_projects_language"),
        CheckConstraint(
            f"package_management_style IN {PACKAGE_MANAGEMENT_STYLE}",
            name="ck_projects_package_management_style",
        ),
        CheckConstraint(f"parse_status IN {PARSE_STATUS}", name="ck_projects_parse_status"),
        Index("ix_projects_repository_id", "repository_id"),
        Index("ix_projects_repository_framework_family", "repository_id", "framework_family"),
        Index("ix_projects_repository_project_format", "repository_id", "project_format"),
    )


class SolutionProject(Base):
    """Solution membership — one row per `.sln` project entry (excluding
    solution-folder entries). See 19-SOLUTION-DISCOVERY.md Part C."""

    __tablename__ = "solution_projects"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid()
    )
    solution_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("solutions.id", ondelete="CASCADE"), nullable=False
    )
    project_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("projects.id", ondelete="SET NULL")
    )
    raw_path: Mapped[str] = mapped_column(Text, nullable=False)
    project_guid: Mapped[str | None] = mapped_column(Text)
    project_type_guid: Mapped[str | None] = mapped_column(Text)
    solution_folder: Mapped[str | None] = mapped_column(Text)
    resolution_status: Mapped[str] = mapped_column(Text, nullable=False)

    __table_args__ = (
        UniqueConstraint("solution_id", "raw_path", name="uq_solution_projects_solution_raw_path"),
        CheckConstraint(
            f"resolution_status IN {SOLUTION_PROJECT_RESOLUTION_STATUS}",
            name="ck_solution_projects_resolution_status",
        ),
        Index("ix_solution_projects_solution_id", "solution_id"),
        Index("ix_solution_projects_project_id", "project_id"),
    )


class ProjectReference(Base):
    """A `<ProjectReference>` declaration. See
    19-SOLUTION-DISCOVERY.md Part C."""

    __tablename__ = "project_references"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid()
    )
    source_project_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    referenced_project_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("projects.id", ondelete="SET NULL")
    )
    raw_path: Mapped[str] = mapped_column(Text, nullable=False)
    resolution_status: Mapped[str] = mapped_column(Text, nullable=False)
    is_cross_solution: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")

    __table_args__ = (
        UniqueConstraint("source_project_id", "raw_path", name="uq_project_references_source_raw_path"),
        CheckConstraint(
            f"resolution_status IN {PROJECT_REFERENCE_RESOLUTION_STATUS}",
            name="ck_project_references_resolution_status",
        ),
        Index("ix_project_references_source_project_id", "source_project_id"),
        Index("ix_project_references_referenced_project_id", "referenced_project_id"),
    )


class ProjectPackage(Base):
    """A NuGet package declaration — `<PackageReference>` or a
    `packages.config` entry. See 19-SOLUTION-DISCOVERY.md Part C."""

    __tablename__ = "project_packages"

    # The project's tech stack (tech_stacks.id). NULL is a legacy row, which is .NET until the one-time
    # assignment script runs (docs/DATA-MODEL-MULTI-TECH-STACK.html).
    tech_stack_id: Mapped[str | None] = mapped_column(Text, ForeignKey("tech_stacks.id"))

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid()
    )
    project_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    package_name: Mapped[str] = mapped_column(Text, nullable=False)
    version_raw: Mapped[str | None] = mapped_column(Text)
    declaration_source: Mapped[str] = mapped_column(Text, nullable=False)
    target_framework_raw: Mapped[str | None] = mapped_column(Text)
    is_malformed: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")

    __table_args__ = (
        UniqueConstraint(
            "project_id", "package_name", "declaration_source", name="uq_project_packages_project_name_source"
        ),
        CheckConstraint(
            f"declaration_source IN {PACKAGE_DECLARATION_SOURCE}", name="ck_project_packages_declaration_source"
        ),
        Index("ix_project_packages_project_id", "project_id"),
    )


class RepositoryArtifact(Base):
    """Presence-only record of a supporting file (build config, pipeline
    definition, container file, ...). No content interpretation. See
    19-SOLUTION-DISCOVERY.md Part C."""

    __tablename__ = "repository_artifacts"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid()
    )
    repository_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("repositories.id", ondelete="CASCADE"), nullable=False
    )
    category: Mapped[str] = mapped_column(Text, nullable=False)
    relative_path: Mapped[str] = mapped_column(Text, nullable=False)
    file_name: Mapped[str] = mapped_column(Text, nullable=False)

    __table_args__ = (
        UniqueConstraint("repository_id", "relative_path", name="uq_repository_artifacts_repository_relative_path"),
        CheckConstraint(f"category IN {REPOSITORY_ARTIFACT_CATEGORY}", name="ck_repository_artifacts_category"),
        Index("ix_repository_artifacts_repository_id", "repository_id"),
    )


class ProjectFingerprint(Base):
    """1:1 with `projects` — written by application-fingerprinting.
    Replaced wholesale per repository on rescan, same pattern as
    `repository_structure` for solution-discovery. See
    21-APPLICATION-FINGERPRINTING.md Part E."""

    __tablename__ = "project_fingerprints"

    project_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("projects.id", ondelete="CASCADE"), primary_key=True
    )
    repository_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("repositories.id", ondelete="CASCADE"), nullable=False
    )
    fingerprint_status: Mapped[str] = mapped_column(Text, nullable=False)
    scanner_version: Mapped[str] = mapped_column(Text, nullable=False)
    analysis_capabilities: Mapped[dict] = mapped_column(JSONB, nullable=False)
    project_sdk: Mapped[str | None] = mapped_column(Text)
    nullable_enabled: Mapped[bool | None] = mapped_column(Boolean)
    implicit_usings: Mapped[bool | None] = mapped_column(Boolean)
    evaluated_properties: Mapped[dict | None] = mapped_column(JSONB)
    signal_count: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    evidence_count: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    category_summary: Mapped[dict | None] = mapped_column(JSONB)
    warnings: Mapped[list | None] = mapped_column(JSONB)
    analysis_duration_ms: Mapped[int | None] = mapped_column(Integer)
    step_execution_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    fingerprinted_at: Mapped[datetime.datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        CheckConstraint(f"fingerprint_status IN {FINGERPRINT_STATUS}", name="ck_project_fingerprints_status"),
        Index("ix_project_fingerprints_repository_id", "repository_id"),
    )


class FingerprintSignal(Base):
    """One row per `(project, signal_name, source_path)` — aggregated, not
    per-occurrence; `occurrence_count` carries the true total and `evidence`
    is capped at 20 entries. `project_id` is null for repository-level
    signals. See 21-APPLICATION-FINGERPRINTING.md Part E."""

    __tablename__ = "fingerprint_signals"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid()
    )
    project_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("projects.id", ondelete="CASCADE")
    )
    repository_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("repositories.id", ondelete="CASCADE"), nullable=False
    )
    signal_name: Mapped[str] = mapped_column(Text, nullable=False)
    signal_category: Mapped[str] = mapped_column(Text, nullable=False)
    signal_type: Mapped[str] = mapped_column(Text, nullable=False)
    value: Mapped[str | None] = mapped_column(Text)
    source_type: Mapped[str] = mapped_column(Text, nullable=False)
    source_path: Mapped[str | None] = mapped_column(Text)
    evidence_kind: Mapped[str | None] = mapped_column(Text)
    occurrence_count: Mapped[int] = mapped_column(Integer, nullable=False, server_default="1")
    evidence: Mapped[list | None] = mapped_column(JSONB)
    extractor: Mapped[str] = mapped_column(Text, nullable=False)
    extraction_confidence: Mapped[float] = mapped_column(Numeric(3, 2), nullable=False)

    __table_args__ = (
        CheckConstraint(f"signal_category IN {SIGNAL_CATEGORY}", name="ck_fingerprint_signals_category"),
        CheckConstraint(f"signal_type IN {SIGNAL_TYPE}", name="ck_fingerprint_signals_type"),
        CheckConstraint(f"source_type IN {EVIDENCE_SOURCE_TYPE}", name="ck_fingerprint_signals_source_type"),
        CheckConstraint(
            f"evidence_kind IS NULL OR evidence_kind IN {SIGNAL_EVIDENCE_KIND}",
            name="ck_fingerprint_signals_evidence_kind",
        ),
        Index(
            "uq_fingerprint_signals_project_scope",
            "project_id",
            "signal_name",
            "source_path",
            "value",
            unique=True,
            postgresql_where=text("project_id IS NOT NULL"),
        ),
        Index(
            "uq_fingerprint_signals_repository_scope",
            "repository_id",
            "signal_name",
            "source_path",
            "value",
            unique=True,
            postgresql_where=text("project_id IS NULL"),
        ),
        Index("ix_fingerprint_signals_repository_signal_name", "repository_id", "signal_name"),
        Index("ix_fingerprint_signals_repository_signal_category", "repository_id", "signal_category"),
    )


class FingerprintScan(Base):
    """1:1 with `repositories` — the repository-level summary written by
    application-fingerprinting. See 21-APPLICATION-FINGERPRINTING.md
    Part E."""

    __tablename__ = "fingerprint_scans"

    repository_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("repositories.id", ondelete="CASCADE"), primary_key=True
    )
    scan_status: Mapped[str] = mapped_column(Text, nullable=False)
    scanner_version: Mapped[str] = mapped_column(Text, nullable=False)
    signal_registry_version: Mapped[str] = mapped_column(Text, nullable=False)
    projects_eligible: Mapped[int | None] = mapped_column(Integer)
    projects_complete: Mapped[int | None] = mapped_column(Integer)
    projects_partial: Mapped[int | None] = mapped_column(Integer)
    projects_failed: Mapped[int | None] = mapped_column(Integer)
    projects_skipped: Mapped[int | None] = mapped_column(Integer)
    total_signals: Mapped[int | None] = mapped_column(Integer)
    total_evidence: Mapped[int | None] = mapped_column(Integer)
    semantic_analysis_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False)
    repository_signal_count: Mapped[int | None] = mapped_column(Integer)
    warnings: Mapped[list | None] = mapped_column(JSONB)
    step_execution_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    scanned_at: Mapped[datetime.datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        CheckConstraint(f"scan_status IN {SCAN_STATUS}", name="ck_fingerprint_scans_scan_status"),
    )


class ValidationQueueItem(Base):
    """One thing a human must decide — 27-PATTERN-VALIDATION.md
    Part B.

    **Generic across every gate step**, not one step's own table. The
    since-retired pattern-validation was the first consumer;
    plan-approval-gate, code-review and release-approval raise items here too. Everything step-specific
    lives in `item_type` and `payload`, so a new gate needs no schema
    change and inherits the queue UI, the summary and the decide/defer
    endpoints as they stand.
    """

    __tablename__ = "validation_queue"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid())
    engagement_id: Mapped[str] = mapped_column(
        Text, ForeignKey("engagements.id", ondelete="CASCADE"), nullable=False
    )
    job_execution_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("wf_job_executions.id", ondelete="CASCADE"), nullable=False
    )
    step_execution_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("wf_step_executions.id", ondelete="CASCADE"), nullable=False
    )
    step_name: Mapped[str] = mapped_column(Text, nullable=False)
    item_type: Mapped[str] = mapped_column(Text, nullable=False)
    item_key: Mapped[str] = mapped_column(Text, nullable=False)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    payload: Mapped[dict] = mapped_column(JSONB, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default="open")
    outcome: Mapped[str | None] = mapped_column(Text)
    outcome_detail: Mapped[dict | None] = mapped_column(JSONB)
    decision_note: Mapped[str | None] = mapped_column(Text)
    decided_by: Mapped[str | None] = mapped_column(Text)
    decided_at: Mapped[datetime.datetime | None] = mapped_column(DateTime(timezone=True))
    # A deferred item keeps status 'open' — the subject still needs an
    # answer — but is set aside until the evidence improves.
    deferred_at: Mapped[datetime.datetime | None] = mapped_column(DateTime(timezone=True))
    deferred_until_coverage: Mapped[float | None] = mapped_column(Numeric(4, 3))
    deferred_until_member_count: Mapped[int | None] = mapped_column(Integer)
    priority: Mapped[int] = mapped_column(Integer, nullable=False, server_default="50")
    created_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

    # Created by migration d8f3a15c72be; declared here so the model matches
    # the database (alembic check reported them as drift until they were).
    __table_args__ = (
        # At most one open item per subject; closed ones accumulate freely.
        Index(
            "uq_validation_queue_open_item",
            "engagement_id",
            "step_name",
            "item_key",
            unique=True,
            postgresql_where=text("status = 'open'"),
        ),
        Index("ix_validation_queue_engagement_status", "engagement_id", "status"),
        Index("ix_validation_queue_job_execution", "job_execution_id"),
        Index("ix_validation_queue_status_priority", "status", "priority"),
    )

    @property
    def is_deferred(self) -> bool:
        return self.status == "open" and self.deferred_at is not None


# ---- Item & conversion model, catalog half (28-ITEM-AND-CONVERSION-MODEL.md Parts C-G) ----
# Built ALONGSIDE the pattern tables above, which stay untouched until the
# new model has been verified against the old (Part Q "run both models side
# by side"). Nothing here references `patterns`, `target_state_options`,
# `decision_records` or `engagement_patterns`.

READINESS_STATE = ("ready", "not_ready")
EXTRACTOR_STATUS = ("implemented", "planned")
ITEM_SCOPE = ("application", "occurrence")
ITEM_CATEGORY = (
    "hosting",
    "logging",
    "configuration",
    "security",
    "data-access",
    "integration",
    "packaging",
    "dependencies",
    "framework",
    # 38-UNUSED-CODE-AND-VULNERABILITY-ANALYSIS.md Part I: unused code and other code-health findings.
    "code-quality",
)
# Master catalog lifecycle, distinct from computed readiness `state` and from
# soft delete — CLAUDE.md rule 7.
ITEM_STATUS = ("active", "deprecated")
ENGAGEMENT_DECISION_STATUS = ("pending", "in_review", "approved", "superseded")
# What a decision decides (app.items.applicability): a resolution, or that the item is not applicable to the engagement.
ENGAGEMENT_DECISION_OUTCOME = ("resolve", "not_applicable")
DETECTION_STATE = ("found", "checked_absent", "not_checked")


class Extractor(Base):
    """An application-fingerprinting extractor and the signals it declares it can emit (Part C
    'Extractor declarations'). A signal can be declared ahead of its
    extraction code without being unclaimed, two ways: on a `planned`
    extractor (a new extractor), or in an `implemented` extractor's
    `planned_emits` (an extractor that ships, gaining a signal). Either way
    the signal is `not_ready` / `extractor_not_implemented` until it is in
    `emits` of an `implemented` extractor."""

    __tablename__ = "extractors"

    # The project's tech stack (tech_stacks.id). NULL is a legacy row, which is .NET until the one-time
    # assignment script runs (docs/DATA-MODEL-MULTI-TECH-STACK.html).
    tech_stack_id: Mapped[str | None] = mapped_column(Text, ForeignKey("tech_stacks.id"))

    name: Mapped[str] = mapped_column(Text, primary_key=True)
    description: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text, nullable=False)
    emits: Mapped[list] = mapped_column(JSONB, nullable=False, server_default="[]")
    planned_emits: Mapped[list] = mapped_column(JSONB, nullable=False, server_default="[]")
    owner_team: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    __table_args__ = (
        CheckConstraint(f"status IN {EXTRACTOR_STATUS}", name="ck_extractors_status"),
    )


class SignalRegistryEntry(Base):
    """One registered application-fingerprinting signal. Rows come from the versioned
    signal-registry-*.json files application-fingerprinting ships, or are registered ahead of
    their extractor through the API. `state` and `state_reason` are computed
    (app/items/readiness.py), never written by a caller."""

    __tablename__ = "signal_registry_entries"

    name: Mapped[str] = mapped_column(Text, primary_key=True)
    category: Mapped[str] = mapped_column(Text, nullable=False)
    type: Mapped[str] = mapped_column(Text, nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    # The registry file's `extractor` field. Must be a registered extractor
    # listing this signal in `emits`; otherwise the signal is unclaimed,
    # which is a hard error.
    expected_extractor: Mapped[str] = mapped_column(Text, ForeignKey("extractors.name"), nullable=False)
    evidence_kind: Mapped[str] = mapped_column(Text, nullable=False)
    value_semantics: Mapped[str | None] = mapped_column(Text)
    # Compared against a fingerprint's signal_registry_version to tell
    # `not_checked` apart from `checked_absent` (Part G).
    signal_introduced_in_version: Mapped[str] = mapped_column(Text, nullable=False)
    state: Mapped[str] = mapped_column(Text, nullable=False, server_default="not_ready")
    state_reason: Mapped[dict | None] = mapped_column(JSONB)
    created_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    __table_args__ = (
        CheckConstraint(f"state IN {READINESS_STATE}", name="ck_signal_registry_entries_state"),
        CheckConstraint(f"category IN {SIGNAL_CATEGORY}", name="ck_signal_registry_entries_category"),
        CheckConstraint(f"type IN {SIGNAL_TYPE}", name="ck_signal_registry_entries_type"),
        CheckConstraint(
            f"evidence_kind IN {SIGNAL_EVIDENCE_KIND}", name="ck_signal_registry_entries_evidence_kind"
        ),
    )


class CatalogItem(Base):
    """A thing that needs work (Part D). Client-agnostic master catalog."""

    __tablename__ = "catalog_items"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    scope: Mapped[str] = mapped_column(Text, nullable=False)
    category: Mapped[str] = mapped_column(Text, nullable=False)
    detection: Mapped[dict] = mapped_column(JSONB, nullable=False)
    excluded_roles: Mapped[list] = mapped_column(JSONB, nullable=False, server_default="[]")
    # Computed from signal readiness, never set directly (Part C).
    state: Mapped[str] = mapped_column(Text, nullable=False, server_default="not_ready")
    state_reason: Mapped[dict | None] = mapped_column(JSONB)
    version: Mapped[int] = mapped_column(Integer, nullable=False, server_default="1")
    owner_team: Mapped[str | None] = mapped_column(Text)
    # Bumped on every edit of the item or its resolutions (version is the item's own semantic version): an edit made
    # from a stale copy is refused (app.auth.versions).
    edit_version: Mapped[int] = mapped_column(Integer, nullable=False, server_default="1")
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default="active")
    deleted_at: Mapped[datetime.datetime | None] = mapped_column(DateTime(timezone=True))
    deleted_by: Mapped[str | None] = mapped_column(Text)
    # What the change is and why it matters on the target, written for a conversion engine
    # (36-COPILOT-ENHANCED-CONVERSION Part K). `description` is for catalog authors and never
    # reaches an engine. Null: none written yet.
    engine_guidance: Mapped[str | None] = mapped_column(Text)
    # The item's categories (38-PATH-CLASSIFICATION.md Part I): [{id, name, description, recommendation}], in display
    # order. One item plus one category is one decision: an engagement decides per category. Null: no categories.
    categories: Mapped[list | None] = mapped_column(JSONB)
    # Hash of the content the seed last wrote (app/items/baseline.py): a
    # reseed never overwrites a row edited since. Null: no baseline.
    seeded_hash: Mapped[str | None] = mapped_column(Text)
    # {field: digest of the value the seed last wrote} (app/items/baseline.py): a reseed decides field by field.
    seeded_fields: Mapped[dict | None] = mapped_column(JSONB)
    created_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    __table_args__ = (
        CheckConstraint(f"scope IN {ITEM_SCOPE}", name="ck_catalog_items_scope"),
        CheckConstraint(f"category IN {ITEM_CATEGORY}", name="ck_catalog_items_category"),
        CheckConstraint(f"state IN {READINESS_STATE}", name="ck_catalog_items_state"),
        CheckConstraint(f"status IN {ITEM_STATUS}", name="ck_catalog_items_status"),
        Index("ix_catalog_items_state", "state"),
    )


class EngagementResolutionNote(Base):
    """One engagement's note on one catalog resolution (36-COPILOT-ENHANCED-CONVERSION "Engagement guidance"): carried
    after the master guidance in its conversions' work items, and taking precedence over it where they conflict. It
    never replaces or changes the master text, which keeps reaching the engagement. Engagement data (rule 6)."""

    __tablename__ = "engagement_resolution_notes"

    engagement_id: Mapped[str] = mapped_column(Text, ForeignKey("engagements.id", ondelete="CASCADE"), primary_key=True)
    resolution_id: Mapped[str] = mapped_column(Text, ForeignKey("item_resolutions.id"), primary_key=True)
    note: Mapped[str | None] = mapped_column(Text)
    # Bumped on every edit: an edit from a stale copy is refused (app.auth.versions).
    version: Mapped[int] = mapped_column(Integer, nullable=False, server_default="1")
    updated_by: Mapped[str | None] = mapped_column(Text)
    updated_at: Mapped[datetime.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class ItemResolution(Base):
    """One option for resolving a catalog item, i.e. the menu (Part F).
    Client-agnostic; grows across engagements."""

    __tablename__ = "item_resolutions"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    item_id: Mapped[str] = mapped_column(Text, ForeignKey("catalog_items.id"), nullable=False)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    target_description: Mapped[str | None] = mapped_column(Text)
    consumer_impact: Mapped[str] = mapped_column(Text, nullable=False)
    effort: Mapped[str] = mapped_column(Text, nullable=False)
    is_default: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")
    linux_compatible: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="true")
    container_ready: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="true")
    notes: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default="active")
    deleted_at: Mapped[datetime.datetime | None] = mapped_column(DateTime(timezone=True))
    deleted_by: Mapped[str | None] = mapped_column(Text)
    # What to do, in steps, written for a conversion engine (36-COPILOT-ENHANCED-CONVERSION
    # Part K); `description`, `target_description` and `notes` are for catalog authors.
    engine_guidance: Mapped[str | None] = mapped_column(Text)
    # Changes the design or the architecture (SOAP to REST, a UI rewrite): the conversion's engine asks the developer how
    # to implement its work items before changing any code (36-COPILOT-ENHANCED-CONVERSION "Design questions").
    confirm_design: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")
    # Asks for a report and changes no code: its work item's places are for reference, and its task asks for a report
    # of them (36-COPILOT-ENHANCED-CONVERSION "Report-only resolutions").
    report_only: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")
    # Where its work item stands in a conversion's plan, 1 to 6 (36-COPILOT-ENHANCED-CONVERSION "Phases"; render.PHASES):
    # the plan orders work items by phase, then by the project dependency graph. Null: not set (the plan treats it as 5).
    phase: Mapped[int | None] = mapped_column(SmallInteger)
    # Hash of the content the seed last wrote (app/items/baseline.py): a
    # reseed never overwrites a row edited since. Null: no baseline.
    seeded_hash: Mapped[str | None] = mapped_column(Text)
    # {field: digest of the value the seed last wrote} (app/items/baseline.py): a reseed decides field by field.
    seeded_fields: Mapped[dict | None] = mapped_column(JSONB)
    # What converting an item this way touches (33-IMPACT-ANALYSIS Part D): rules
    # impact-analysis evaluates. Empty: the default rule (app/items/impact_rules.py).
    impact_rules: Mapped[list] = mapped_column(JSONB, nullable=False, server_default=text("'[]'::jsonb"))
    created_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    __table_args__ = (
        CheckConstraint(f"consumer_impact IN {CONSUMER_IMPACT}", name="ck_item_resolutions_consumer_impact"),
        CheckConstraint(f"effort IN {EFFORT}", name="ck_item_resolutions_effort"),
        CheckConstraint(f"status IN {ITEM_STATUS}", name="ck_item_resolutions_status"),
        CheckConstraint("phase IS NULL OR phase BETWEEN 1 AND 6", name="ck_item_resolutions_phase"),
        UniqueConstraint("item_id", "name", name="uq_item_resolutions_item_id_name"),
        # At most one default per item. A soft-deleted default doesn't count.
        # Exactly one is enforced by trg_item_resolutions_one_default, a
        # deferred constraint trigger (migration b3e1c7a2d9f4): an active item
        # with any live, active resolution has exactly one live default, and
        # it is active.
        Index(
            "uq_item_resolutions_one_default",
            "item_id",
            unique=True,
            postgresql_where=text("is_default AND deleted_at IS NULL"),
        ),
        Index("ix_item_resolutions_item_id", "item_id"),
    )


DERIVATION_ACTIONS = ("derive", "not_derived", "subsume", "not_subsumed")
DERIVATION_APPLIES_TO = ("all", "internal_clients")


class ResolutionDerivation(Base):
    """What choosing one resolution of a leading item means for a dependent
    item (28-ITEM Part U). Master catalog data, authored beside the
    resolution in catalog_items.yaml: a new resolution declares its
    derivations as data, not code.

    - derive: the dependent's decision is derived as dependent_resolution_id
      (applies_to 'internal_clients': only on projects whose integration
      edges reach the leader's project).
    - not_derived: the leading decision does not settle the dependent; it
      stays awaiting_decision, and `reason` says why.
    - subsume: the dependent, on the leader's project, is no separate work.
    - not_subsumed: it stays separate work; `reason` says why.
    """

    __tablename__ = "resolution_derivations"

    # The project's tech stack (tech_stacks.id). NULL is a legacy row, which is .NET until the one-time
    # assignment script runs (docs/DATA-MODEL-MULTI-TECH-STACK.html).
    tech_stack_id: Mapped[str | None] = mapped_column(Text, ForeignKey("tech_stacks.id"))

    resolution_id: Mapped[str] = mapped_column(Text, ForeignKey("item_resolutions.id"), primary_key=True)
    dependent_item_id: Mapped[str] = mapped_column(Text, ForeignKey("catalog_items.id"), primary_key=True)
    # The leading item: the resolution's own item, kept for keyed lookups.
    item_id: Mapped[str] = mapped_column(Text, ForeignKey("catalog_items.id"), nullable=False)
    action: Mapped[str] = mapped_column(Text, nullable=False)
    dependent_resolution_id: Mapped[str | None] = mapped_column(Text, ForeignKey("item_resolutions.id"))
    applies_to: Mapped[str] = mapped_column(Text, nullable=False, server_default="all")
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    deleted_at: Mapped[datetime.datetime | None] = mapped_column(DateTime(timezone=True))
    deleted_by: Mapped[str | None] = mapped_column(Text)
    # Hash of the content the seed last wrote (app/items/baseline.py): a
    # reseed never overwrites a row edited since. Null: no baseline.
    seeded_hash: Mapped[str | None] = mapped_column(Text)
    # {field: digest of the value the seed last wrote} (app/items/baseline.py): a reseed decides field by field.
    seeded_fields: Mapped[dict | None] = mapped_column(JSONB)
    created_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    __table_args__ = (
        CheckConstraint(f"action IN {DERIVATION_ACTIONS}", name="ck_resolution_derivations_action"),
        CheckConstraint(f"applies_to IN {DERIVATION_APPLIES_TO}", name="ck_resolution_derivations_applies_to"),
        CheckConstraint("(action = 'derive') = (dependent_resolution_id IS NOT NULL)",
                        name="ck_resolution_derivations_derive_names_resolution"),
        CheckConstraint("dependent_item_id <> item_id", name="ck_resolution_derivations_not_self"),
        Index("ix_resolution_derivations_item_id", "item_id"),
        Index("ix_resolution_derivations_dependent_item_id", "dependent_item_id"),
    )


class CatalogExport(Base):
    """One run of the item catalog export into the repository's
    catalog/items/ (28-ITEM Part W). What was exported, item by item, so the
    UI can show how far the database has drifted from the files in git since
    (`app/items/catalog_export.py` status). Nothing exports automatically: a
    person runs the export and commits."""

    __tablename__ = "catalog_exports"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    exported_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    # SHA-256 over every item's file: equal hashes, identical export.
    catalog_hash: Mapped[str] = mapped_column(Text, nullable=False)
    item_count: Mapped[int] = mapped_column(Integer, nullable=False)
    # {item_id: {"hash": sha256 of the item's file, "deleted": bool}}
    items: Mapped[dict] = mapped_column(JSONB, nullable=False)
    out_dir: Mapped[str] = mapped_column(Text, nullable=False)


class CatalogChangeCounter(Base):
    """One row, bumped by a trigger on every statement that writes
    catalog_items, item_resolutions, resolution_derivations or
    catalog_exports, inside the writer's transaction (migration
    d3b8e5f07a29). The catalog export status cache is keyed on it. Never
    written by application code."""

    __tablename__ = "catalog_change_counter"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    version: Mapped[int] = mapped_column(BigInteger, nullable=False)

    __table_args__ = (CheckConstraint("id = 1", name="catalog_change_counter_id_check"),)


class EngagementDecision(Base):
    """An engagement's chosen resolution for one item (Part F). Engagement
    data: never written by, or into, the master catalog tables."""

    __tablename__ = "engagement_decisions"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid()
    )
    engagement_id: Mapped[str] = mapped_column(Text, ForeignKey("engagements.id"), nullable=False)
    item_id: Mapped[str] = mapped_column(Text, ForeignKey("catalog_items.id"), nullable=False)
    # The one tech stack this decision covers (tech_stacks.id). NULL: every tech stack the item is bound to, which is what
    # every decision from before tech stacks means (docs/DATA-MODEL-MULTI-TECH-STACK.html, section 6).
    tech_stack_id: Mapped[str | None] = mapped_column(Text, ForeignKey("tech_stacks.id"))
    # Nullable: a pending decision may not have chosen yet. Approval requires it.
    resolution_id: Mapped[str | None] = mapped_column(Text, ForeignKey("item_resolutions.id"))
    # What was on the menu when the decision was taken. The menu grows
    # across engagements, so this is history; validation uses the full menu.
    candidates_considered: Mapped[list | None] = mapped_column(JSONB)
    rationale: Mapped[str | None] = mapped_column(Text)
    # A pair, per 25-STANDARDS-AND-VIEWPOINTS.md A1: the quality concern
    # that forced a higher-impact choice, and why.
    forcing_perspective: Mapped[str | None] = mapped_column(Text)
    forcing_rationale: Mapped[str | None] = mapped_column(Text)
    evaluation_notes: Mapped[str | None] = mapped_column(Text)
    approver_name: Mapped[str | None] = mapped_column(Text)
    approver_role: Mapped[str | None] = mapped_column(Text)
    decision_date: Mapped[datetime.date | None] = mapped_column(Date)
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default="pending")
    # 'resolve': the decision chooses a resolution. 'not_applicable': the item does not apply to this engagement; its
    # findings are kept and marked, and it is no work (app.items.applicability). Chooses no resolution.
    outcome: Mapped[str] = mapped_column(Text, nullable=False, server_default="resolve")
    # Part U: 'derived' — this decision follows another item's decision
    # (derived_from_decision_id) by the catalog's resolution_derivations row
    # for that decision's resolution (app/items/coupling.py). A derived
    # decision overridden by hand becomes 'manual', keeps the link, and sets
    # overrides_derivation.
    source: Mapped[str] = mapped_column(Text, nullable=False, server_default="manual")
    derived_from_decision_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("engagement_decisions.id", ondelete="SET NULL", name="fk_engagement_decisions_derived_from")
    )
    # The leader's resolution this decision was derived from or, for an
    # override, overridden against. When the leader's decision no longer
    # matches it, an override is flagged needs_review (review_note names the
    # old and new leading decisions); any write to the decision clears it.
    derived_against_resolution_id: Mapped[str | None] = mapped_column(
        Text, ForeignKey("item_resolutions.id", ondelete="SET NULL", name="fk_engagement_decisions_derived_against")
    )
    overrides_derivation: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")
    needs_review: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")
    review_note: Mapped[str | None] = mapped_column(Text)
    # One item plus one category is one decision (38-PATH-CLASSIFICATION.md Part I): the category of the item
    # (catalog_items.categories) this decision is for; null for the item's own decision. With path_file and
    # path_value, the decision for one path (an exception to its category's decision).
    category: Mapped[str | None] = mapped_column(Text)
    path_file: Mapped[str | None] = mapped_column(Text)
    path_value: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    # Bumped on every edit: an edit from a stale copy is refused (app.auth.versions).
    version: Mapped[int] = mapped_column(Integer, nullable=False, server_default="1")

    __table_args__ = (
        CheckConstraint(f"status IN {ENGAGEMENT_DECISION_STATUS}", name="ck_engagement_decisions_status"),
        CheckConstraint("(path_file IS NULL) = (path_value IS NULL)", name="ck_engagement_decisions_path"),
        CheckConstraint("source IN ('manual', 'derived')", name="ck_engagement_decisions_source"),
        CheckConstraint(f"outcome IN {ENGAGEMENT_DECISION_OUTCOME}", name="ck_engagement_decisions_outcome"),
        CheckConstraint("outcome <> 'not_applicable' OR resolution_id IS NULL",
                        name="ck_engagement_decisions_not_applicable_no_resolution"),
        CheckConstraint(
            f"forcing_perspective IS NULL OR forcing_perspective IN {FORCING_PERSPECTIVE}",
            name="ck_engagement_decisions_forcing_perspective",
        ),
        Index(
            "uq_engagement_decisions_live",
            "engagement_id",
            "item_id",
            "tech_stack_id",
            "category",
            "path_file",
            "path_value",
            unique=True,
            postgresql_nulls_not_distinct=True,
            postgresql_where=text("status <> 'superseded'"),
        ),
        Index("ix_engagement_decisions_engagement_id", "engagement_id"),
    )


class EngagementItemScope(Base):
    """The client-scoped overlay on a catalog item: `engagement_patterns`
    renamed (Part Q). Lazy: no row means active and not deleted."""

    __tablename__ = "engagement_item_scope"

    engagement_id: Mapped[str] = mapped_column(Text, ForeignKey("engagements.id"), primary_key=True)
    item_id: Mapped[str] = mapped_column(Text, ForeignKey("catalog_items.id"), primary_key=True)
    scope_status: Mapped[str] = mapped_column(Text, nullable=False, server_default="active")
    deferred_reason: Mapped[str | None] = mapped_column(Text)
    deleted_at: Mapped[datetime.datetime | None] = mapped_column(DateTime(timezone=True))
    deleted_by: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    __table_args__ = (
        CheckConstraint(f"scope_status IN {SCOPE_STATUS}", name="ck_engagement_item_scope_scope_status"),
        Index("ix_engagement_item_scope_engagement_id", "engagement_id"),
    )


class ItemOccurrence(Base):
    """The work list's raw rows (Part G). Written by item-detection,
    replaced per repository on rescan. `signal_registry_version` records what
    was true when detected, so a row survives its signal's extractor being
    removed later."""

    __tablename__ = "item_occurrences"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid()
    )
    repository_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("repositories.id", ondelete="CASCADE"), nullable=False
    )
    project_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    item_id: Mapped[str] = mapped_column(Text, ForeignKey("catalog_items.id"), nullable=False)
    scope: Mapped[str] = mapped_column(Text, nullable=False)
    file_path: Mapped[str | None] = mapped_column(Text)
    # Set for a `group_by: source_path_and_value` item, where one file holds
    # several occurrences (one per connection string, one per secret key).
    value: Mapped[str | None] = mapped_column(Text)
    evidence: Mapped[list | None] = mapped_column(JSONB)
    signal_registry_version: Mapped[str] = mapped_column(Text, nullable=False)
    detection_state: Mapped[str] = mapped_column(Text, nullable=False)
    # 'possible' when every piece of evidence is ambiguous (a call site an
    # unchanged overload could equally take): shown apart in the work list
    # and left out of work totals by default. Otherwise 'confirmed'.
    certainty: Mapped[str] = mapped_column(Text, nullable=False, server_default="confirmed")
    step_execution_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    detected_at: Mapped[datetime.datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        CheckConstraint(f"scope IN {ITEM_SCOPE}", name="ck_item_occurrences_scope"),
        CheckConstraint("certainty IN ('confirmed', 'possible')", name="ck_item_occurrences_certainty"),
        CheckConstraint(f"detection_state IN {DETECTION_STATE}", name="ck_item_occurrences_detection_state"),
        # A location only ever sits on a found occurrence-scope row. Such a
        # row may still have none (found on a signal that locates nothing);
        # application scope, checked_absent and not_checked rows are per
        # project, file_path null.
        CheckConstraint(
            "file_path IS NULL OR (scope = 'occurrence' AND detection_state = 'found')",
            name="ck_item_occurrences_file_path",
        ),
        Index(
            "uq_item_occurrences_located",
            "project_id",
            "item_id",
            "file_path",
            "value",
            unique=True,
            postgresql_where=text("file_path IS NOT NULL"),
            postgresql_nulls_not_distinct=True,
        ),
        Index(
            "uq_item_occurrences_project",
            "project_id",
            "item_id",
            unique=True,
            postgresql_where=text("file_path IS NULL"),
        ),
        Index("ix_item_occurrences_repository_id", "repository_id"),
        Index("ix_item_occurrences_item_id", "item_id"),
    )


# entry-point-inventory — 29-ENTRY-POINT-AND-OUTBOUND-INVENTORIES.md Part B1.
ENTRY_POINT_KIND = (
    "http_controller_action",
    "http_minimal_api",
    "wcf_operation",
    "asmx_web_method",
    "grpc_service_method",
    "signalr_hub_method",
    "message_consumer",
    "hosted_service",
    "scheduled_job",
    "console_main",
    "webforms_page",
    # entry-point-inventory 1.1.0.
    "razor_page",
    # 2.0.0.
    "windows_service",
    "http_handler",
    "global_asax",
    "owin_startup",
    "blazor_component",
    "azure_function",
    "desktop_app",
)
AUTH_DECLARED = ("declared", "none_declared", "not_assessed")
# 2.1.0: framework = a registered type no project in the repository declares;
# lifecycle = bootstrap and wiring, not a place external work enters.
ENTRY_POINT_ORIGIN = ("application", "framework")
ENTRY_CLASS = ("request", "lifecycle")


class EntryPoint(Base):
    """One row per entry point — what can call an application. Written by
    entry-point-inventory, replaced per repository on rescan. See
    29-ENTRY-POINT-AND-OUTBOUND-INVENTORIES.md Part B4.

    `id` is derived, not random (sha256 over repository, project, kind,
    handler, route and verb, truncated), so it is stable across rescans and
    anything keyed to an entry point survives one. `detail` is the
    kind-specific block (`http`, `wcf`, `grpc`, ...), camelCase as in the
    artifact. `auth_declared` (declared | none_declared | not_assessed; null
    where it does not apply) is an addition to Part B4's column list, kept
    as a column so the per-project count is a query. It reports
    authentication declared in source and config only: gateway, proxy and
    header-based authentication are invisible to static analysis, so
    none_declared is a review prompt, not a security finding."""

    __tablename__ = "entry_points"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    repository_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("repositories.id", ondelete="CASCADE"), nullable=False
    )
    project_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    kind: Mapped[str] = mapped_column(Text, nullable=False)
    handler_type: Mapped[str] = mapped_column(Text, nullable=False)
    handler_member: Mapped[str | None] = mapped_column(Text)
    file_path: Mapped[str] = mapped_column(Text, nullable=False)
    line_start: Mapped[int] = mapped_column(Integer, nullable=False)
    line_end: Mapped[int] = mapped_column(Integer, nullable=False)
    detail: Mapped[dict] = mapped_column(JSONB, nullable=False)
    confidence: Mapped[float] = mapped_column(Numeric(3, 2), nullable=False)
    confidence_reasons: Mapped[list] = mapped_column(JSONB, nullable=False, server_default=text("'[]'::jsonb"))
    auth_declared: Mapped[str | None] = mapped_column(Text)
    origin: Mapped[str] = mapped_column(Text, nullable=False, server_default="application")
    entry_class: Mapped[str] = mapped_column(Text, nullable=False, server_default="request")
    step_execution_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    detected_at: Mapped[datetime.datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        CheckConstraint(f"kind IN {ENTRY_POINT_KIND}", name="ck_entry_points_kind"),
        CheckConstraint("confidence >= 0 AND confidence <= 1", name="ck_entry_points_confidence"),
        CheckConstraint(f"auth_declared IS NULL OR auth_declared IN {AUTH_DECLARED}", name="ck_entry_points_auth_declared"),
        CheckConstraint(f"origin IN {ENTRY_POINT_ORIGIN}", name="ck_entry_points_origin"),
        CheckConstraint(f"entry_class IN {ENTRY_CLASS}", name="ck_entry_points_entry_class"),
        # Authentication is a question about requests.
        CheckConstraint("entry_class = 'request' OR auth_declared IS NULL", name="ck_entry_points_lifecycle_auth"),
        Index("ix_entry_points_project_id_kind", "project_id", "kind"),
        Index("ix_entry_points_repository_id_kind", "repository_id", "kind"),
    )


class EntryPointScan(Base):
    """1:1 with `repositories` — entry-point-inventory's repository-level summary, as
    `fingerprint_scans` is application-fingerprinting's. Carries what the rows alone cannot:
    per-project counts including skipped projects, the project-wide
    authorisation written in source, and the conventional route tables."""

    __tablename__ = "entry_point_scans"

    repository_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("repositories.id", ondelete="CASCADE"), primary_key=True
    )
    scanner_version: Mapped[str] = mapped_column(Text, nullable=False)
    skip_source: Mapped[str] = mapped_column(Text, nullable=False)
    summary: Mapped[dict] = mapped_column(JSONB, nullable=False)
    project_summaries: Mapped[list] = mapped_column(JSONB, nullable=False)
    # {manifestVersion, kinds}: what the scan looked for (2.0.0 onwards).
    capabilities: Mapped[dict | None] = mapped_column(JSONB)
    warnings: Mapped[list | None] = mapped_column(JSONB)
    step_execution_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    scanned_at: Mapped[datetime.datetime | None] = mapped_column(DateTime(timezone=True))


# ---------- outbound-invocation-inventory ----------

OUTBOUND_MECHANISM = (
    "http_client", "soap_client", "grpc_client", "database", "message_producer", "message_consumer",
    "cache", "secret_store", "file_share", "smtp", "ldap",
)
LINUX_VERDICT = ("incompatible", "requires_change", "unknown", "compatible")
# 1.4.0: the WCF client runtime verdict of a SOAP client, worst first.
RUNTIME_VERDICT = ("unsupported", "unknown", "supported_with_caveat", "supported")
ENDPOINT_RESOLUTION = ("resolved", "partial", "unresolved")
OUTBOUND_USAGE = ("used", "unused")


class OutboundInvocation(Base):
    """One row per outbound dependency of a project — what an application
    calls. Written by outbound-invocation-inventory, replaced per
    repository on rescan. See 29-ENTRY-POINT-AND-OUTBOUND-INVENTORIES.md Part C8.

    `id` is derived (sha256 over repository, project, mechanism, normalised
    endpoint and contract, truncated), so it is stable across rescans. The
    endpoint columns hold the normalised endpoint only — userinfo, query and
    fragment are stripped before storage (Part C5). `detail` is
    {endpoint, block} with the mechanism's block (`soap`, `database`, ...)
    camelCase as in the artifact. `credentials` is kind and key path only,
    never a value. `endpoint_host` is what dependency-and-context-map's register aggregates on.

    `usage` is 'used' or 'unused'. An unused client (constructed nowhere,
    configured nowhere) makes no outbound call: the row is kept, but
    dependency-and-context-map's register reads usage = 'used' only. Each environment binding in
    `environment_bindings` carries its own `linuxVerdict`; `linux_verdict`
    is the worst of them."""

    __tablename__ = "outbound_invocations"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    repository_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("repositories.id", ondelete="CASCADE"), nullable=False
    )
    project_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    mechanism: Mapped[str] = mapped_column(Text, nullable=False)
    usage: Mapped[str] = mapped_column(Text, nullable=False, server_default="used")
    endpoint_scheme: Mapped[str | None] = mapped_column(Text)
    endpoint_host: Mapped[str | None] = mapped_column(Text)
    endpoint_port: Mapped[int | None] = mapped_column(Integer)
    endpoint_path: Mapped[str | None] = mapped_column(Text)
    resolution: Mapped[str] = mapped_column(Text, nullable=False)
    placeholder: Mapped[str | None] = mapped_column(Text)
    detail: Mapped[dict] = mapped_column(JSONB, nullable=False)
    environment_bindings: Mapped[list] = mapped_column(JSONB, nullable=False, server_default=text("'[]'::jsonb"))
    call_sites: Mapped[list] = mapped_column(JSONB, nullable=False, server_default=text("'[]'::jsonb"))
    # 1.2.0: what each call site invokes — {operation, verb, path, member,
    # resolution, reason, callSite} as in the artifact.
    operations: Mapped[list] = mapped_column(JSONB, nullable=False, server_default=text("'[]'::jsonb"))
    # 1.3.0: where the client is created, when that differs from call_sites
    # (now where it is invoked).
    construction_sites: Mapped[list] = mapped_column(JSONB, nullable=False, server_default=text("'[]'::jsonb"))
    credentials: Mapped[list] = mapped_column(JSONB, nullable=False, server_default=text("'[]'::jsonb"))
    auth_declared: Mapped[str | None] = mapped_column(Text)
    linux_verdict: Mapped[str] = mapped_column(Text, nullable=False)
    linux_reasons: Mapped[list] = mapped_column(JSONB, nullable=False, server_default=text("'[]'::jsonb"))
    # 1.4.0, SOAP clients only: does the target .NET's WCF client support the
    # binding, security mode and credential type — the worst environment's
    # verdict (each binding in environment_bindings has its own), from the
    # WCF client support matrix (29-ENTRY-POINT-AND-OUTBOUND-INVENTORIES C10).
    runtime_verdict: Mapped[str | None] = mapped_column(Text)
    runtime_reasons: Mapped[list | None] = mapped_column(JSONB)
    confidence: Mapped[float] = mapped_column(Numeric(3, 2), nullable=False)
    confidence_reasons: Mapped[list] = mapped_column(JSONB, nullable=False, server_default=text("'[]'::jsonb"))
    step_execution_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    detected_at: Mapped[datetime.datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        CheckConstraint(f"mechanism IN {OUTBOUND_MECHANISM}", name="ck_outbound_invocations_mechanism"),
        CheckConstraint(f"linux_verdict IN {LINUX_VERDICT}", name="ck_outbound_invocations_linux_verdict"),
        CheckConstraint(f"runtime_verdict IS NULL OR runtime_verdict IN {RUNTIME_VERDICT}", name="ck_outbound_invocations_runtime_verdict"),
        CheckConstraint(f"resolution IN {ENDPOINT_RESOLUTION}", name="ck_outbound_invocations_resolution"),
        CheckConstraint(f"auth_declared IS NULL OR auth_declared IN {AUTH_DECLARED}", name="ck_outbound_invocations_auth_declared"),
        CheckConstraint("confidence >= 0 AND confidence <= 1", name="ck_outbound_invocations_confidence"),
        CheckConstraint(f"usage IN {OUTBOUND_USAGE}", name="ck_outbound_invocations_usage"),
        Index("ix_outbound_invocations_repository_id_mechanism", "repository_id", "mechanism"),
        Index("ix_outbound_invocations_usage_endpoint_host", "usage", "endpoint_host"),
        Index("ix_outbound_invocations_endpoint_host", "endpoint_host"),
        Index("ix_outbound_invocations_linux_verdict", "linux_verdict"),
    )


class OutboundScan(Base):
    """1:1 with `repositories` — outbound-invocation-inventory's repository-level summary, as
    `entry_point_scans` is entry-point-inventory's: per-project counts by mechanism and
    verdict, skipped projects included, and each project's incompatible list."""

    __tablename__ = "outbound_scans"

    repository_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("repositories.id", ondelete="CASCADE"), primary_key=True
    )
    scanner_version: Mapped[str] = mapped_column(Text, nullable=False)
    skip_source: Mapped[str] = mapped_column(Text, nullable=False)
    summary: Mapped[dict] = mapped_column(JSONB, nullable=False)
    project_summaries: Mapped[list] = mapped_column(JSONB, nullable=False)
    warnings: Mapped[list | None] = mapped_column(JSONB)
    step_execution_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    scanned_at: Mapped[datetime.datetime | None] = mapped_column(DateTime(timezone=True))


# ---------- dependency-assessment ----------

# framework_provided (dependency-assessment 1.4.0): the target's shared framework already
# provides the package, so the reference is removed rather than upgraded.
PACKAGE_OUTCOME = ("current", "upgrade_safe", "upgrade_breaking", "no_compatible_version", "framework_provided", "unknown")


class PackageAssessment(Base):
    """One row per project per direct package — whether it can move to the
    engagement's target framework, to what, and which call sites break.
    Written by dependency-assessment, replaced per repository on
    rescan. See 30-DEPENDENCY-ASSESSMENT.md Part F. `id` is derived
    (sha256 over repository, project and package id). `feed_url` is
    normalised: nothing derived from a feed credential is stored (Part B4)."""

    __tablename__ = "package_assessments"

    # The project's tech stack (tech_stacks.id). NULL is a legacy row, which is .NET until the one-time
    # assignment script runs (docs/DATA-MODEL-MULTI-TECH-STACK.html).
    tech_stack_id: Mapped[str | None] = mapped_column(Text, ForeignKey("tech_stacks.id"))

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    repository_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("repositories.id", ondelete="CASCADE"), nullable=False
    )
    project_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    package_id: Mapped[str] = mapped_column(Text, nullable=False)
    current_version: Mapped[str | None] = mapped_column(Text)
    recommended_version: Mapped[str | None] = mapped_column(Text)
    outcome: Mapped[str] = mapped_column(Text, nullable=False)
    outcome_reason: Mapped[str | None] = mapped_column(Text)
    classification_method: Mapped[str | None] = mapped_column(Text)
    deprecated: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    deprecation_replacement: Mapped[str | None] = mapped_column(Text)
    # dependency-assessment 1.3.0: "package" (retired: replace it) or "version" (this release only: an upgrade
    # resolves it). Null where not deprecated.
    deprecation_scope: Mapped[str | None] = mapped_column(Text)
    vulnerable: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    vulnerability_max_severity: Mapped[str | None] = mapped_column(Text)
    vulnerabilities_resolved_by_upgrade: Mapped[bool | None] = mapped_column(Boolean)
    not_in_client_feed: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    latest_public_version: Mapped[str | None] = mapped_column(Text)
    feed_source: Mapped[str | None] = mapped_column(Text)
    feed_name: Mapped[str | None] = mapped_column(Text)
    feed_url: Mapped[str | None] = mapped_column(Text)
    confidence: Mapped[float] = mapped_column(Numeric(3, 2), nullable=False)
    breaking_members: Mapped[list] = mapped_column(JSONB, nullable=False, server_default=text("'[]'::jsonb"))
    call_sites: Mapped[list] = mapped_column(JSONB, nullable=False, server_default=text("'[]'::jsonb"))
    step_execution_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    assessed_at: Mapped[datetime.datetime | None] = mapped_column(DateTime(timezone=True))
    # Artifact 1.1.0: what the package puts into the project, what a breaking
    # outcome rests on, the content-package risk flag and version drift.
    package_kind: Mapped[str | None] = mapped_column(Text)
    breaking_evidence: Mapped[str | None] = mapped_column(Text)
    content_breaking_possible: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    version_drift: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))

    __table_args__ = (
        CheckConstraint(f"outcome IN {PACKAGE_OUTCOME}", name="ck_package_assessments_outcome"),
        CheckConstraint("deprecation_scope IS NULL OR deprecation_scope IN ('package', 'version')",
                        name="ck_package_assessments_deprecation_scope"),
        CheckConstraint(
            "classification_method IS NULL OR classification_method IN ('api_diff', 'semver_heuristic', 'package_kind')",
            name="ck_package_assessments_method",
        ),
        CheckConstraint(
            "package_kind IS NULL OR package_kind IN ('runtime', 'build', 'tools', 'analyzer', 'content')",
            name="ck_package_assessments_kind",
        ),
        CheckConstraint(
            "breaking_evidence IS NULL OR breaking_evidence IN ('confirmed_call_sites', 'ambiguous_call_sites_only', 'semver_presumed')",
            name="ck_package_assessments_breaking_evidence",
        ),
        CheckConstraint(
            "feed_source IS NULL OR feed_source IN ('client_feed', 'nuget_org_fallback', 'npm_registry')",
            name="ck_package_assessments_feed_source",
        ),
        CheckConstraint("confidence >= 0 AND confidence <= 1", name="ck_package_assessments_confidence"),
        Index("ix_package_assessments_repository_id_outcome", "repository_id", "outcome"),
        Index("ix_package_assessments_package_id", "package_id"),
    )


class PackageLookupCache(Base):
    """What one feed said about one package, and when (Part B6). Shared by
    every repository, reused within its TTL — not client data, and not
    cleared by the demo reset."""

    __tablename__ = "package_lookup_cache"

    # The project's tech stack (tech_stacks.id). NULL is a legacy row, which is .NET until the one-time
    # assignment script runs (docs/DATA-MODEL-MULTI-TECH-STACK.html).
    tech_stack_id: Mapped[str | None] = mapped_column(Text, ForeignKey("tech_stacks.id"))

    feed_url_normalised: Mapped[str] = mapped_column(Text, primary_key=True)
    package_id: Mapped[str] = mapped_column(Text, primary_key=True)
    versions: Mapped[list] = mapped_column(JSONB, nullable=False)
    metadata_: Mapped[dict] = mapped_column("metadata", JSONB, nullable=False)
    fetched_at: Mapped[datetime.datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    # The rule the answer was asked under (PackageLookup.AnswerRule): 1, listed versions only (every row written before
    # the column existed); 2, every version, unlisted ones marked. A lookup asks a row under an older rule again.
    lookup_rule: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("1"))



# ---------- dependency-hierarchy (37-DEPENDENCY-HIERARCHY.md Part D) ----------
#
# Each repository's dependency graph, replaced wholesale by each run of the step. `detail` holds the artifact's node
# or edge as written; the columns beside it are what the repository page's queries filter and join on.

HIERARCHY_NODE_TYPE = ("project", "package", "assembly")
HIERARCHY_EDGE_KIND = ("project_reference", "package_reference", "central_package_version", "packages_config",
                       "assembly_reference", "package_dependency")


class HierarchyNode(Base):
    """A project, package or assembly reference in one repository's graph: once, however many parents it has."""

    __tablename__ = "hierarchy_nodes"

    repository_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("repositories.id", ondelete="CASCADE"), primary_key=True
    )
    node_id: Mapped[str] = mapped_column(Text, primary_key=True)
    node_type: Mapped[str] = mapped_column(Text, nullable=False)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False)
    is_root: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    project_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("projects.id", ondelete="SET NULL"))
    detail: Mapped[dict] = mapped_column(JSONB, nullable=False)
    step_execution_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))

    __table_args__ = (
        CheckConstraint(f"node_type IN {HIERARCHY_NODE_TYPE}", name="ck_hierarchy_nodes_type"),
        CheckConstraint("status IN ('checked', 'not_checked')", name="ck_hierarchy_nodes_status"),
        Index("ix_hierarchy_nodes_name", "repository_id", text("lower(name)")),
    )


class HierarchyEdge(Base):
    """One dependency in one repository's graph, recorded once."""

    __tablename__ = "hierarchy_edges"

    repository_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("repositories.id", ondelete="CASCADE"), primary_key=True
    )
    from_node: Mapped[str] = mapped_column(Text, primary_key=True)
    to_node: Mapped[str] = mapped_column(Text, primary_key=True)
    kind: Mapped[str] = mapped_column(Text, primary_key=True)
    resolution: Mapped[str] = mapped_column(Text, nullable=False)
    closes_cycle: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    detail: Mapped[dict] = mapped_column(JSONB, nullable=False)

    __table_args__ = (
        CheckConstraint(f"kind IN {HIERARCHY_EDGE_KIND}", name="ck_hierarchy_edges_kind"),
        Index("ix_hierarchy_edges_to", "repository_id", "to_node"),
    )

# ---------- dependency-and-context-map: estate dependency map (31-DEPENDENCY-AND-CONTEXT-MAP.md) ----------
#
# Engagement-scoped. Every table but endpoint_annotations is replaced by each
# run of dependency-and-context-map for its engagement; endpoint_annotations is human data and a
# run never writes it.

CONVERSATION_STATUS = ("not_started", "in_progress", "agreed", "resolved", "not_required")
ENDPOINT_CLASSIFICATION = ("internal", "external")
DEPENDENCY_EDGE_KIND = ("project_reference", "internal_package")


class EstateSource(Base):
    """Lineage (Part B1): per repository, which step execution's rows
    dependency-and-context-map read, for each per-repository step it reads from."""

    __tablename__ = "estate_sources"

    engagement_id: Mapped[str] = mapped_column(Text, ForeignKey("engagements.id", ondelete="CASCADE"), primary_key=True)
    repository_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("repositories.id", ondelete="CASCADE"), primary_key=True
    )
    step_name: Mapped[str] = mapped_column(Text, primary_key=True)
    step_execution_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    estate_step_execution_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))


class EndpointRegisterHost(Base):
    """One row per host per engagement (Part C2). `host` is the register key:
    a normalised real host, or for a development address 'localhost@<repo>'
    (served by that repository) or 'localhost:<port>'. A host only annotations
    remember is kept with no_longer_called."""

    __tablename__ = "endpoint_register"

    engagement_id: Mapped[str] = mapped_column(Text, ForeignKey("engagements.id", ondelete="CASCADE"), primary_key=True)
    host: Mapped[str] = mapped_column(Text, primary_key=True)
    classification: Mapped[str] = mapped_column(Text, nullable=False)
    loopback: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")
    no_longer_called: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")
    calling_repository_count: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    calling_repositories: Mapped[list] = mapped_column(JSONB, nullable=False, server_default=text("'[]'::jsonb"))
    calling_project_count: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    calling_projects: Mapped[list] = mapped_column(JSONB, nullable=False, server_default=text("'[]'::jsonb"))
    mechanisms: Mapped[list] = mapped_column(JSONB, nullable=False, server_default=text("'[]'::jsonb"))
    bindings: Mapped[list] = mapped_column(JSONB, nullable=False, server_default=text("'[]'::jsonb"))
    ports: Mapped[list] = mapped_column(JSONB, nullable=False, server_default=text("'[]'::jsonb"))
    worst_verdict: Mapped[str | None] = mapped_column(Text)
    verdict_by_environment: Mapped[dict] = mapped_column(JSONB, nullable=False, server_default=text("'{}'::jsonb"))
    requires_backend_change: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")
    backend_change_reasons: Mapped[list] = mapped_column(JSONB, nullable=False, server_default=text("'[]'::jsonb"))
    invocation_count: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    # 'production_environment': keyed by the production environment's host,
    # other environments' hosts in other_hosts. 'host': no production binding,
    # keyed by the host as found.
    grouped_by: Mapped[str] = mapped_column(Text, nullable=False, server_default="host")
    other_hosts: Mapped[list] = mapped_column(JSONB, nullable=False, server_default=text("'[]'::jsonb"))
    # Annotated hosts carried to this row when the production grouping moved
    # their calls here (C4). The annotation rows themselves are untouched.
    annotation_carried_from: Mapped[list] = mapped_column(JSONB, nullable=False, server_default=text("'[]'::jsonb"))
    step_execution_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))

    __table_args__ = (
        CheckConstraint(f"classification IN {ENDPOINT_CLASSIFICATION}", name="ck_endpoint_register_classification"),
        CheckConstraint("grouped_by IN ('production_environment', 'host')", name="ck_endpoint_register_grouped_by"),
    )


class EndpointRegisterService(Base):
    """Path and contract groups beneath a host (C1), with the entry points
    that serve them when the host is internal (C3)."""

    __tablename__ = "endpoint_register_services"

    engagement_id: Mapped[str] = mapped_column(Text, ForeignKey("engagements.id", ondelete="CASCADE"), primary_key=True)
    host: Mapped[str] = mapped_column(Text, primary_key=True)
    path: Mapped[str] = mapped_column(Text, primary_key=True)
    contract: Mapped[str] = mapped_column(Text, primary_key=True, server_default="")
    ports: Mapped[list] = mapped_column(JSONB, nullable=False, server_default=text("'[]'::jsonb"))
    mechanisms: Mapped[list] = mapped_column(JSONB, nullable=False, server_default=text("'[]'::jsonb"))
    bindings: Mapped[list] = mapped_column(JSONB, nullable=False, server_default=text("'[]'::jsonb"))
    calling_repositories: Mapped[list] = mapped_column(JSONB, nullable=False, server_default=text("'[]'::jsonb"))
    calling_projects: Mapped[list] = mapped_column(JSONB, nullable=False, server_default=text("'[]'::jsonb"))
    worst_verdict: Mapped[str | None] = mapped_column(Text)
    requires_backend_change: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")
    internal: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")
    internal_targets: Mapped[list] = mapped_column(JSONB, nullable=False, server_default=text("'[]'::jsonb"))


class EndpointAnnotation(Base):
    """A human's record of the conversation about one host (C4). Keyed by
    the register's host, never an invocation id, and never written by a run:
    rescans regenerate invocations, this survives them."""

    __tablename__ = "endpoint_annotations"

    engagement_id: Mapped[str] = mapped_column(Text, ForeignKey("engagements.id", ondelete="CASCADE"), primary_key=True)
    host: Mapped[str] = mapped_column(Text, primary_key=True)
    owning_team: Mapped[str | None] = mapped_column(Text)
    contact: Mapped[str | None] = mapped_column(Text)
    conversation_status: Mapped[str] = mapped_column(Text, nullable=False, server_default="not_started")
    target_date: Mapped[datetime.date | None] = mapped_column(Date)
    notes: Mapped[str | None] = mapped_column(Text)
    # A human's statement that one of the estate's repositories serves this
    # host: HTTP calls to it are matched against that repository's routes.
    served_by_repository_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("repositories.id", ondelete="SET NULL", name="fk_endpoint_annotations_served_by_repository")
    )
    updated_by: Mapped[str | None] = mapped_column(Text)
    updated_at: Mapped[datetime.datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())

    __table_args__ = (
        CheckConstraint(f"conversation_status IN {CONVERSATION_STATUS}", name="ck_endpoint_annotations_status"),
    )


class PackageEstateRow(Base):
    """One row per package per engagement (Part D)."""

    __tablename__ = "package_estate"

    engagement_id: Mapped[str] = mapped_column(Text, ForeignKey("engagements.id", ondelete="CASCADE"), primary_key=True)
    package_id: Mapped[str] = mapped_column(Text, primary_key=True)
    repository_count: Mapped[int] = mapped_column(Integer, nullable=False)
    repositories: Mapped[list] = mapped_column(JSONB, nullable=False)
    project_count: Mapped[int] = mapped_column(Integer, nullable=False)
    projects: Mapped[list] = mapped_column(JSONB, nullable=False)
    versions_in_use: Mapped[dict] = mapped_column(JSONB, nullable=False)
    estate_drift: Mapped[bool] = mapped_column(Boolean, nullable=False)
    # Versions differ between repositories, not only within one.
    cross_repository_drift: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")
    recommended_version: Mapped[str | None] = mapped_column(Text)
    outcomes: Mapped[dict] = mapped_column(JSONB, nullable=False)
    breaking_members: Mapped[list] = mapped_column(JSONB, nullable=False)
    flags: Mapped[dict] = mapped_column(JSONB, nullable=False)


class DependencyEdge(Base):
    """A project depending on another (E1)."""

    __tablename__ = "dependency_edges"

    engagement_id: Mapped[str] = mapped_column(Text, ForeignKey("engagements.id", ondelete="CASCADE"), primary_key=True)
    from_project_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("projects.id", ondelete="CASCADE"), primary_key=True)
    to_project_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("projects.id", ondelete="CASCADE"), primary_key=True)
    edge_kind: Mapped[str] = mapped_column(Text, primary_key=True)
    cross_repository: Mapped[bool] = mapped_column(Boolean, nullable=False)
    via_package: Mapped[str | None] = mapped_column(Text)
    client_feed: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")

    __table_args__ = (CheckConstraint(f"edge_kind IN {DEPENDENCY_EDGE_KIND}", name="ck_dependency_edges_kind"),)


class SharedLibrary(Base):
    """A project depended on from two or more repositories (E2)."""

    __tablename__ = "shared_libraries"

    engagement_id: Mapped[str] = mapped_column(Text, ForeignKey("engagements.id", ondelete="CASCADE"), primary_key=True)
    project_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("projects.id", ondelete="CASCADE"), primary_key=True)
    consumer_repository_count: Mapped[int] = mapped_column(Integer, nullable=False)
    consumer_project_count: Mapped[int] = mapped_column(Integer, nullable=False)
    consumers: Mapped[list] = mapped_column(JSONB, nullable=False)


class DependencyCycle(Base):
    """Projects that depend on each other (E3): wave planning treats a cycle
    as one unit."""

    __tablename__ = "dependency_cycles"

    engagement_id: Mapped[str] = mapped_column(Text, ForeignKey("engagements.id", ondelete="CASCADE"), primary_key=True)
    cycle_id: Mapped[str] = mapped_column(Text, primary_key=True)
    member_project_ids: Mapped[list] = mapped_column(JSONB, nullable=False)
    cross_repository: Mapped[bool] = mapped_column(Boolean, nullable=False)


class OriginReconciliation(Base):
    """entry-point-inventory's origin, corrected with the estate in view (E4). Its own
    rows are never rewritten — its next rescan would revert them; consumers
    apply this overlay."""

    __tablename__ = "origin_reconciliations"

    engagement_id: Mapped[str] = mapped_column(Text, ForeignKey("engagements.id", ondelete="CASCADE"), primary_key=True)
    entry_point_id: Mapped[str] = mapped_column(Text, primary_key=True)
    original_origin: Mapped[str] = mapped_column(Text, nullable=False)
    reconciled_origin: Mapped[str] = mapped_column(Text, nullable=False)
    declaring_repository_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("repositories.id", ondelete="CASCADE"), nullable=False)
    declaring_project_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)


class IntegrationEdge(Base):
    """One invoked operation of a call site matched to the entry point that
    serves it (31-DEPENDENCY-AND-CONTEXT-MAP Part I): SOAP by contract and operation, HTTP by
    verb and route template, gRPC by service and method. Same-repository
    edges are kept, flagged. Replaced per run."""

    __tablename__ = "integration_edges"

    engagement_id: Mapped[str] = mapped_column(Text, ForeignKey("engagements.id", ondelete="CASCADE"), primary_key=True)
    edge_id: Mapped[str] = mapped_column(Text, primary_key=True)
    mechanism: Mapped[str] = mapped_column(Text, nullable=False)
    caller_repository_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    caller_project_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    invocation_id: Mapped[str] = mapped_column(Text, nullable=False)
    call_site_file: Mapped[str] = mapped_column(Text, nullable=False)
    call_site_line: Mapped[int] = mapped_column(Integer, nullable=False)
    operation: Mapped[str] = mapped_column(Text, nullable=False)
    callee_repository_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    callee_project_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    entry_point_id: Mapped[str] = mapped_column(Text, nullable=False)
    match_method: Mapped[str] = mapped_column(Text, nullable=False)
    confidence: Mapped[float] = mapped_column(Numeric(3, 2), nullable=False)
    same_repository: Mapped[bool] = mapped_column(Boolean, nullable=False)

    __table_args__ = (Index("ix_integration_edges_entry_point", "engagement_id", "entry_point_id"),)


class IntegrationEntryPoint(Base):
    """Per matchable entry point: whether an internal caller was found. Never
    'unused' — an operation no estate code calls may be called from outside
    the estate."""

    __tablename__ = "integration_entry_points"

    engagement_id: Mapped[str] = mapped_column(Text, ForeignKey("engagements.id", ondelete="CASCADE"), primary_key=True)
    entry_point_id: Mapped[str] = mapped_column(Text, primary_key=True)
    repository_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    project_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    kind: Mapped[str] = mapped_column(Text, nullable=False)
    operation: Mapped[str] = mapped_column(Text, nullable=False)
    matchable: Mapped[bool] = mapped_column(Boolean, nullable=False)
    internal_caller: Mapped[str] = mapped_column(Text, nullable=False)
    caller_count: Mapped[int] = mapped_column(Integer, nullable=False)
    cross_repository_caller_count: Mapped[int] = mapped_column(Integer, nullable=False)

    __table_args__ = (
        CheckConstraint("internal_caller IN ('internal_caller_found', 'no_internal_caller_found')",
                        name="ck_integration_entry_points_internal_caller"),
    )


class EntryPointBackend(Base):
    """Per entry-point-inventory entry point, the outbound call sites it reaches
    (outbound-invocation-inventory 1.3.0): status yes/no/unresolved, each call with its depth, the methods
    walked and whether it is conditional or in a loop, and the paths not
    followed (another class, an injected dependency, too deep). Written by
    outbound-invocation-inventory and replaced per repository with its other rows."""

    __tablename__ = "entry_point_backend"

    repository_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("repositories.id", ondelete="CASCADE"), primary_key=True
    )
    entry_point_id: Mapped[str] = mapped_column(Text, primary_key=True)
    project_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False)
    calls: Mapped[list] = mapped_column(JSONB, nullable=False, server_default=text("'[]'::jsonb"))
    unresolved: Mapped[list] = mapped_column(JSONB, nullable=False, server_default=text("'[]'::jsonb"))
    # 1.6.0: the methods walked from the handler (at most 40), reaching a call site or not.
    flow: Mapped[list] = mapped_column(JSONB, nullable=False, server_default=text("'[]'::jsonb"))
    flow_truncated: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    step_execution_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))

    __table_args__ = (CheckConstraint("status IN ('yes', 'no', 'unresolved')", name="ck_entry_point_backend_status"),)


# ---------- test-coverage-assessment (32-TEST-COVERAGE-ASSESSMENT) ----------
#
# Phase 1 (Part L): written by the step's own process
# (steps/step-003-fingerprinting/src/Fingerprinting.TestCoverage.Cli), replaced
# per repository on every run. test_execution_decisions and llm_calls (Part J)
# belong to phases 3 and 2 and are created with them.

TEST_TYPES = ("unit", "integration", "functional", "smoke", "unclassified")
TEST_BUCKETS = ("has_tests", "missing_tests", "no_testable_logic")
COVERAGE_SOURCES = ("existing_report", "executed", "not_measured")
MAPPING_METHODS = ("type_reference", "type_reference+naming", "naming_only")
COVERAGE_CACHE_STATES = ("computed", "reused", "no_commit", "uncommitted_changes")


class TestClass(Base):
    """A test class and its type (Part B). One project can mix types."""

    __tablename__ = "test_classes"
    __test__ = False   # not a test, whatever its name says to pytest-style collectors

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid())
    repository_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("repositories.id", ondelete="CASCADE"), nullable=False
    )
    project_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("projects.id", ondelete="CASCADE"))
    project_path: Mapped[str] = mapped_column(Text, nullable=False)
    file_path: Mapped[str] = mapped_column(Text, nullable=False)
    class_name: Mapped[str] = mapped_column(Text, nullable=False)
    namespace: Mapped[str | None] = mapped_column(Text)
    line_start: Mapped[int] = mapped_column(Integer, nullable=False)
    test_type: Mapped[str] = mapped_column(Text, nullable=False)
    classification_reason: Mapped[str] = mapped_column(Text, nullable=False)
    evidence: Mapped[list] = mapped_column(JSONB, nullable=False, server_default=text("'[]'::jsonb"))
    test_count: Mapped[int] = mapped_column(Integer, nullable=False)
    step_execution_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    scanned_at: Mapped[datetime.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    __table_args__ = (
        CheckConstraint(f"test_type IN {TEST_TYPES}", name="ck_test_classes_test_type"),
        Index("ix_test_classes_repository_id", "repository_id"),
    )


class TestMappingRow(Base):
    """A test class exercising a production type in a source file (Part C)."""

    __tablename__ = "test_mappings"
    __test__ = False

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid())
    repository_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("repositories.id", ondelete="CASCADE"), nullable=False
    )
    source_file: Mapped[str] = mapped_column(Text, nullable=False)
    production_type: Mapped[str] = mapped_column(Text, nullable=False)
    test_file: Mapped[str] = mapped_column(Text, nullable=False)
    test_class: Mapped[str] = mapped_column(Text, nullable=False)
    test_type: Mapped[str] = mapped_column(Text, nullable=False)
    test_methods: Mapped[list] = mapped_column(JSONB, nullable=False, server_default=text("'[]'::jsonb"))
    mapping_method: Mapped[str] = mapped_column(Text, nullable=False)
    confidence: Mapped[float] = mapped_column(Numeric(3, 2), nullable=False)
    evidence: Mapped[list] = mapped_column(JSONB, nullable=False, server_default=text("'[]'::jsonb"))
    step_execution_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))

    __table_args__ = (
        CheckConstraint(f"mapping_method IN {MAPPING_METHODS}", name="ck_test_mappings_mapping_method"),
        CheckConstraint(f"test_type IN {TEST_TYPES}", name="ck_test_mappings_test_type"),
        CheckConstraint("confidence > 0 AND confidence < 1", name="ck_test_mappings_confidence"),
        Index("ix_test_mappings_repository_id", "repository_id"),
    )


class SourceFileCoverage(Base):
    """One non-generated source file in a non-test project: its bucket
    (Part D) and coverage (Part E). Unknown is never stored as 0: a figure
    that is not measured has no percentage and always a reason."""

    __tablename__ = "source_file_coverage"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid())
    repository_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("repositories.id", ondelete="CASCADE"), nullable=False
    )
    project_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("projects.id", ondelete="CASCADE"))
    project_path: Mapped[str] = mapped_column(Text, nullable=False)
    file_path: Mapped[str] = mapped_column(Text, nullable=False)
    bucket: Mapped[str] = mapped_column(Text, nullable=False)
    testable_members: Mapped[int] = mapped_column(Integer, nullable=False)
    test_files: Mapped[list] = mapped_column(JSONB, nullable=False, server_default=text("'[]'::jsonb"))
    test_types: Mapped[list] = mapped_column(JSONB, nullable=False, server_default=text("'[]'::jsonb"))
    coverage_source: Mapped[str] = mapped_column(Text, nullable=False)
    line_pct: Mapped[float | None] = mapped_column(Numeric(4, 1))
    branch_pct: Mapped[float | None] = mapped_column(Numeric(4, 1))
    not_measured_reason: Mapped[str | None] = mapped_column(Text)
    unit_line_pct: Mapped[float | None] = mapped_column(Numeric(4, 1))
    unit_not_measured_reason: Mapped[str | None] = mapped_column(Text)
    integration_line_pct: Mapped[float | None] = mapped_column(Numeric(4, 1))
    integration_not_measured_reason: Mapped[str | None] = mapped_column(Text)
    step_execution_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))

    __table_args__ = (
        CheckConstraint(f"bucket IN {TEST_BUCKETS}", name="ck_source_file_coverage_bucket"),
        CheckConstraint(f"coverage_source IN {COVERAGE_SOURCES}", name="ck_source_file_coverage_coverage_source"),
        # Part E1: not measured never shows as a percentage, and always says why.
        CheckConstraint("(coverage_source = 'not_measured') = (line_pct IS NULL)", name="ck_source_file_coverage_measured_has_pct"),
        CheckConstraint("coverage_source <> 'not_measured' OR not_measured_reason IS NOT NULL", name="ck_source_file_coverage_not_measured_reason"),
        CheckConstraint("(unit_line_pct IS NULL) = (unit_not_measured_reason IS NOT NULL)", name="ck_source_file_coverage_unit_reason"),
        CheckConstraint("(integration_line_pct IS NULL) = (integration_not_measured_reason IS NOT NULL)", name="ck_source_file_coverage_integration_reason"),
        Index("ix_source_file_coverage_repository_id", "repository_id"),
    )


class CiMaturity(Base):
    """Part H, per repository."""

    __tablename__ = "ci_maturity"

    repository_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("repositories.id", ondelete="CASCADE"), primary_key=True
    )
    has_pipeline: Mapped[bool] = mapped_column(Boolean, nullable=False)
    runs_tests: Mapped[bool] = mapped_column(Boolean, nullable=False)
    collects_coverage: Mapped[bool] = mapped_column(Boolean, nullable=False)
    publishes_coverage: Mapped[bool] = mapped_column(Boolean, nullable=False)
    enforces_coverage_gate: Mapped[bool] = mapped_column(Boolean, nullable=False)
    pipelines: Mapped[list] = mapped_column(JSONB, nullable=False, server_default=text("'[]'::jsonb"))
    evidence: Mapped[list] = mapped_column(JSONB, nullable=False, server_default=text("'[]'::jsonb"))
    step_execution_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    scanned_at: Mapped[datetime.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class CoverageScan(Base):
    """One run of test-coverage-assessment for a repository, and its cache (Part I): a run at
    a commit already computed, with no uncommitted changes to the files that
    matter, reuses that result. `result` is the artifact, kept on every row
    that computed it (null on a reused row, which points at its source); only
    a 'computed' row is ever reused."""

    __tablename__ = "coverage_scans"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid())
    repository_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("repositories.id", ondelete="CASCADE"), nullable=False
    )
    commit_sha: Mapped[str | None] = mapped_column(Text)
    cache_key: Mapped[str] = mapped_column(Text, nullable=False)
    cache_state: Mapped[str] = mapped_column(Text, nullable=False)
    cache_note: Mapped[str | None] = mapped_column(Text)
    reused_from_scan_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("coverage_scans.id", ondelete="SET NULL")
    )
    report_sources: Mapped[list] = mapped_column(JSONB, nullable=False, server_default=text("'[]'::jsonb"))
    result: Mapped[dict | None] = mapped_column(JSONB)
    result_checksum: Mapped[str] = mapped_column(Text, nullable=False)
    step_execution_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    scanned_at: Mapped[datetime.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    __table_args__ = (
        CheckConstraint(f"cache_state IN {COVERAGE_CACHE_STATES}", name="ck_coverage_scans_cache_state"),
        Index("ix_coverage_scans_repository_commit", "repository_id", "commit_sha", "cache_key"),
    )


# ---------- impact-analysis (33-IMPACT-ANALYSIS) ----------
#
# Written by the step's own process (Fingerprinting.Impact.Cli), replaced per
# repository on every run; dependency-and-context-map adds the
# `client` rows at the end of each estate run and recomputes the rollup.

IMPACT_ACTIONS = ("update", "rewrite", "delete", "create", "review")
IMPACT_CERTAINTIES = ("confirmed", "possible")
IMPACT_SOURCES = ("structural", "client")


class WorkItemImpact(Base):
    """One file a work item's conversion touches under one resolution — or,
    for `create`, a file it would add. One row per file per work item per
    resolution per source: the strongest action, every reason, every
    traversal path back to the seed (Part F)."""

    __tablename__ = "work_item_impacts"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid())
    repository_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("repositories.id", ondelete="CASCADE"), nullable=False
    )
    engagement_id: Mapped[str] = mapped_column(Text, ForeignKey("engagements.id", ondelete="CASCADE"), nullable=False)
    item_id: Mapped[str] = mapped_column(Text, ForeignKey("catalog_items.id"), nullable=False)
    project_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("projects.id", ondelete="CASCADE"))
    project_path: Mapped[str] = mapped_column(Text, nullable=False)
    resolution_id: Mapped[str] = mapped_column(Text, ForeignKey("item_resolutions.id"), nullable=False)
    # The repository the file is in: the work item's own for structural rows;
    # for a client row, the calling repository (possibly another one).
    file_repository_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("repositories.id", ondelete="CASCADE"), nullable=False
    )
    file_path: Mapped[str | None] = mapped_column(Text)
    proposed_path: Mapped[str | None] = mapped_column(Text)
    description: Mapped[str | None] = mapped_column(Text)
    action: Mapped[str] = mapped_column(Text, nullable=False)
    certainty: Mapped[str] = mapped_column(Text, nullable=False)
    reasons: Mapped[list] = mapped_column(JSONB, nullable=False, server_default=text("'[]'::jsonb"))
    rule_ids: Mapped[list] = mapped_column(JSONB, nullable=False, server_default=text("'[]'::jsonb"))
    traversal_paths: Mapped[list] = mapped_column(JSONB, nullable=False, server_default=text("'[]'::jsonb"))
    # What happens within the file: the config element an update edits, the
    # types a file loses when it is not deleted whole. The action is always
    # what happens to the file; delete means the whole file goes.
    details: Mapped[list] = mapped_column(JSONB, nullable=False, server_default=text("'[]'::jsonb"))
    source: Mapped[str] = mapped_column(Text, nullable=False)
    step_execution_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))

    __table_args__ = (
        CheckConstraint(f"action IN {IMPACT_ACTIONS}", name="ck_work_item_impacts_action"),
        CheckConstraint(f"certainty IN {IMPACT_CERTAINTIES}", name="ck_work_item_impacts_certainty"),
        CheckConstraint(f"source IN {IMPACT_SOURCES}", name="ck_work_item_impacts_source"),
        # A file that exists has a path; a file to create has a description and a proposed path instead.
        CheckConstraint("(action = 'create') = (file_path IS NULL)", name="ck_work_item_impacts_create_has_no_path"),
        CheckConstraint("action <> 'create' OR (proposed_path IS NOT NULL AND description IS NOT NULL)",
                        name="ck_work_item_impacts_create_described"),
        Index("ix_work_item_impacts_repository_id", "repository_id"),
        Index("ix_work_item_impacts_file", "file_repository_id", "file_path"),
    )


class ImpactSummary(Base):
    """Per work item per computed resolution: counts by action, certainty,
    and whether it is stale — computed for a decision that has since
    changed (Part C)."""

    __tablename__ = "impact_summaries"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid())
    repository_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("repositories.id", ondelete="CASCADE"), nullable=False
    )
    engagement_id: Mapped[str] = mapped_column(Text, ForeignKey("engagements.id", ondelete="CASCADE"), nullable=False)
    item_id: Mapped[str] = mapped_column(Text, ForeignKey("catalog_items.id"), nullable=False)
    project_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("projects.id", ondelete="CASCADE"))
    project_path: Mapped[str] = mapped_column(Text, nullable=False)
    resolution_id: Mapped[str] = mapped_column(Text, ForeignKey("item_resolutions.id"), nullable=False)
    # default, chosen, or both; "presumptive" stands in for default on an item with none.
    roles: Mapped[list] = mapped_column(JSONB, nullable=False)
    effective: Mapped[bool] = mapped_column(Boolean, nullable=False)
    counts: Mapped[dict] = mapped_column(JSONB, nullable=False)
    # Three figures, never added together: existing files changed (update,
    # rewrite, delete), new files (create), files to review. Structural.
    changed: Mapped[int] = mapped_column(Integer, nullable=False)
    created: Mapped[int] = mapped_column(Integer, nullable=False)
    to_review: Mapped[int] = mapped_column(Integer, nullable=False)
    confirmed: Mapped[int] = mapped_column(Integer, nullable=False)
    possible: Mapped[int] = mapped_column(Integer, nullable=False)
    # Client files (dependency-and-context-map), changed and to review, apart.
    client_changed: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    client_review: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    rules_source: Mapped[str] = mapped_column(Text, nullable=False)
    known_limits: Mapped[list] = mapped_column(JSONB, nullable=False, server_default=text("'[]'::jsonb"))
    # The live decision's resolution when this was computed (null: none).
    decision_resolution_id: Mapped[str | None] = mapped_column(Text)
    stale: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")
    stale_reason: Mapped[str | None] = mapped_column(Text)
    step_execution_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))

    __table_args__ = (
        CheckConstraint("rules_source IN ('explicit', 'default')", name="ck_impact_summaries_rules_source"),
        CheckConstraint("NOT stale OR stale_reason IS NOT NULL", name="ck_impact_summaries_stale_reason"),
        Index("ix_impact_summaries_repository_id", "repository_id"),
        Index("ix_impact_summaries_engagement_item", "engagement_id", "item_id"),
    )


class FileImpactRollup(Base):
    """Per file: every work item touching it under its effective resolution,
    whether it is a hotspot (three or more), and its conflicts (Part G)."""

    __tablename__ = "file_impact_rollup"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid())
    repository_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("repositories.id", ondelete="CASCADE"), nullable=False
    )
    # The file's path, or for a planned new file "create:" + its proposed path.
    file_key: Mapped[str] = mapped_column(Text, nullable=False)
    work_items: Mapped[list] = mapped_column(JSONB, nullable=False)
    hotspot: Mapped[bool] = mapped_column(Boolean, nullable=False)
    conflicts: Mapped[list] = mapped_column(JSONB, nullable=False, server_default=text("'[]'::jsonb"))
    includes_client: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")

    __table_args__ = (
        UniqueConstraint("repository_id", "file_key", name="uq_file_impact_rollup_file"),
    )


class ImpactRuleConflict(Base):
    """A catalog rule conflict, estate-wide (app/impact/conflicts.py): one
    rule-pair key — kind, and each side's item, resolution and rule ids —
    producing conflicts on more than one pair of work items across the
    engagement's repositories. Replaced per engagement at the end of each
    dependency-and-context-map run. Engagement data: the key names catalog
    rules, the instances name this client's files."""

    __tablename__ = "impact_rule_conflicts"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid())
    engagement_id: Mapped[str] = mapped_column(Text, ForeignKey("engagements.id", ondelete="CASCADE"), nullable=False)
    # kind|item:resolution:rules|item:resolution:rules, sides in key order.
    rule_key: Mapped[str] = mapped_column(Text, nullable=False)
    kind: Mapped[str] = mapped_column(Text, nullable=False)
    # {itemId, resolutionId, ruleIds, action}
    first: Mapped[dict] = mapped_column(JSONB, nullable=False)
    second: Mapped[dict] = mapped_column(JSONB, nullable=False)
    work_items: Mapped[int] = mapped_column(Integer, nullable=False)
    repositories: Mapped[int] = mapped_column(Integer, nullable=False)
    # [{repository_id, file_key, kind, first, second}]
    instances: Mapped[list] = mapped_column(JSONB, nullable=False)
    computed_at: Mapped[datetime.datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    step_execution_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))

    __table_args__ = (
        CheckConstraint("kind IN ('delete_with_change', 'create_same_path')", name="ck_impact_rule_conflicts_kind"),
        UniqueConstraint("engagement_id", "rule_key", name="uq_impact_rule_conflicts_key"),
    )


# ---------- Conversion: recipes, plans and units (34-CONVERSION-ARCHITECTURE.md C1, C4, E, F) ----------
#
# The minimum of document 34's model, proven on a version bump. Recipes are
# client-agnostic: which approaches carry out a resolution. Plans and units
# are engagement data: one repository's conversion, unit by unit, each with
# its commit and its evidence.

RECIPE_STATUS = ("draft", "certified", "active", "deprecated")
TARGET_LAYOUT = ("in_place", "side_by_side")
AUTOMATION_CLASS = ("deterministic", "assisted", "manual")
# `partial`: every unit was tried or stood down, and some failed, are blocked,
# or wait for assisted work. `stopped`: what invalidates every unit — a failed
# baseline, or a change to the checked-out working tree (Part E).
PLAN_STATUS = ("planned", "running", "completed", "partial", "stopped")
# Part C4's statuses, plus `blocked`: a unit that depends, transitively, on one
# that failed or has not been done, so it was not applied (Part E, "Failure
# policy"). `excluded` is history: the first proof's plan, before the policy
# that nobody excludes a unit; nothing sets it now.
UNIT_STATUS = ("planned", "applied", "verified", "committed", "not_applicable", "failed", "blocked", "stale",
               "awaiting_review", "awaiting_human", "excluded")


class ConversionRecipe(Base):
    """C1: the ordered approaches that carry out one resolution. A plain item
    converts as a one-step recipe wrapping its approach."""

    __tablename__ = "conversion_recipes"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    version: Mapped[str] = mapped_column(Text, nullable=False)
    item_id: Mapped[str] = mapped_column(Text, ForeignKey("catalog_items.id"), nullable=False)
    resolution_id: Mapped[str] = mapped_column(Text, ForeignKey("item_resolutions.id"), nullable=False)
    supported_layouts: Mapped[list] = mapped_column(JSONB, nullable=False)
    blockers: Mapped[list] = mapped_column(JSONB, nullable=False, server_default=text("'[]'::jsonb"))
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default="draft")
    owner_team: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    __table_args__ = (
        CheckConstraint(f"status IN {RECIPE_STATUS}", name="ck_conversion_recipes_status"),
        Index("uq_conversion_recipes_active", "item_id", "resolution_id", unique=True, postgresql_where=text("status = 'active'")),
    )


class ConversionRecipeStep(Base):
    """C1: one step of a recipe — the approach that does the work, what it
    iterates over, and its automation class (Part F), which every unit
    inherits. Approaches are code (app/conversion/approaches.py), named by id
    and version; the approach registry of 28 Part J is not built."""

    __tablename__ = "conversion_recipe_steps"

    recipe_id: Mapped[str] = mapped_column(Text, ForeignKey("conversion_recipes.id", ondelete="CASCADE"), primary_key=True)
    step_id: Mapped[str] = mapped_column(Text, primary_key=True)
    phase: Mapped[str] = mapped_column(Text, nullable=False)
    approach_id: Mapped[str] = mapped_column(Text, nullable=False)
    approach_version: Mapped[str] = mapped_column(Text, nullable=False)
    automation_class: Mapped[str] = mapped_column(Text, nullable=False)
    targets: Mapped[dict] = mapped_column(JSONB, nullable=False)
    depends_on: Mapped[list] = mapped_column(JSONB, nullable=False, server_default=text("'[]'::jsonb"))
    optional_when: Mapped[str | None] = mapped_column(Text)

    __table_args__ = (
        CheckConstraint("phase IN ('foundation', 'slice')", name="ck_conversion_recipe_steps_phase"),
        CheckConstraint(f"automation_class IN {AUTOMATION_CLASS}", name="ck_conversion_recipe_steps_automation_class"),
    )


class ConversionPlan(Base):
    """C4: one repository's conversion — the recipes expanded into units, the
    legacy commit they start from, the layout, and the baseline that is the
    precondition for every unit (Part E)."""

    __tablename__ = "conversion_plans"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid())
    repository_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("repositories.id", ondelete="CASCADE"), nullable=False)
    engagement_id: Mapped[str] = mapped_column(Text, ForeignKey("engagements.id", ondelete="CASCADE"), nullable=False)
    legacy_commit: Mapped[str] = mapped_column(Text, nullable=False)
    target_layout: Mapped[str] = mapped_column(Text, nullable=False)
    target_framework: Mapped[str] = mapped_column(Text, nullable=False)
    # [{id, version}]
    recipes: Mapped[list] = mapped_column(JSONB, nullable=False)
    # What the plan leaves out and why: [{package_id, reason}].
    exclusions: Mapped[list] = mapped_column(JSONB, nullable=False, server_default=text("'[]'::jsonb"))
    # The ordering decision, recorded with the plan: why units sit where they do.
    ordering: Mapped[dict] = mapped_column(JSONB, nullable=False, server_default=text("'{}'::jsonb"))
    branch: Mapped[str] = mapped_column(Text, nullable=False)
    worktree_path: Mapped[str] = mapped_column(Text, nullable=False)
    # The baseline result record (Part E): build and tests at the legacy
    # commit, each with its evidence path and sha256. Null until it has run.
    baseline: Mapped[dict | None] = mapped_column(JSONB)
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default="planned")
    status_reason: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    approved_at: Mapped[datetime.datetime | None] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime.datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        CheckConstraint(f"target_layout IN {TARGET_LAYOUT}", name="ck_conversion_plans_target_layout"),
        CheckConstraint(f"status IN {PLAN_STATUS}", name="ck_conversion_plans_status"),
        Index("ix_conversion_plans_repository_id", "repository_id"),
    )


class ConversionUnit(Base):
    """C4: one unit of a plan — a recipe step applied to one target, in a
    total order. Committed only after its checks, build and tests pass in a
    scratch worktree (Part E); `evidence` holds result records, each naming
    its evidence file and that file's sha256, so a claim is never evidence."""

    __tablename__ = "conversion_units"

    unit_id: Mapped[str] = mapped_column(Text, primary_key=True)
    plan_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("conversion_plans.id", ondelete="CASCADE"), nullable=False)
    slice_id: Mapped[str] = mapped_column(Text, nullable=False, server_default="foundation")
    recipe_id: Mapped[str] = mapped_column(Text, ForeignKey("conversion_recipes.id"), nullable=False)
    step_id: Mapped[str] = mapped_column(Text, nullable=False)
    approach_id: Mapped[str] = mapped_column(Text, nullable=False)
    approach_version: Mapped[str] = mapped_column(Text, nullable=False)
    occurrence_ids: Mapped[list] = mapped_column(JSONB, nullable=False, server_default=text("'[]'::jsonb"))
    # What the approach edits: for a package, its id, versions, project and
    # declaration; for a retarget, the framework declarations.
    target: Mapped[dict] = mapped_column(JSONB, nullable=False)
    sequence: Mapped[int] = mapped_column(Integer, nullable=False)
    order_reason: Mapped[str] = mapped_column(Text, nullable=False)
    # The units this one needs committed first, each with why:
    # [{sequence, reason}]. Always earlier in `sequence`. A failure blocks
    # exactly the units that depend on it, transitively (Part E).
    depends_on: Mapped[list] = mapped_column(JSONB, nullable=False, server_default=text("'[]'::jsonb"))
    automation_class: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default="planned")
    status_reason: Mapped[str | None] = mapped_column(Text)
    commit_sha: Mapped[str | None] = mapped_column(Text)
    execution_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    evidence: Mapped[list] = mapped_column(JSONB, nullable=False, server_default=text("'[]'::jsonb"))
    started_at: Mapped[datetime.datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime.datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        CheckConstraint(f"automation_class IN {AUTOMATION_CLASS}", name="ck_conversion_units_automation_class"),
        CheckConstraint(f"status IN {UNIT_STATUS}", name="ck_conversion_units_status"),
        CheckConstraint("status <> 'committed' OR commit_sha IS NOT NULL", name="ck_conversion_units_committed_has_commit"),
        UniqueConstraint("plan_id", "sequence", name="uq_conversion_units_sequence"),
    )


# ---------- engine runs (36-COPILOT-ENHANCED-CONVERSION Parts D and I) ----------

ENGINE_RUN_OUTCOMES = ("completed", "stopped", "abandoned")


class EngineRun(Base):
    """One person-executed run of a conversion engine on one branch. Recorded at the start, after
    app.engine.boundary has checked the engagement's allowlist: who was signed in to the engine
    and under which organisation, as the engine reports them, the model and engine version, and
    a sha256 per input file the engine was given. The platform never holds the engine's
    credential; nothing here is one (app.engine.boundary.refuse_credential)."""

    __tablename__ = "engine_runs"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid())
    engagement_id: Mapped[str] = mapped_column(Text, ForeignKey("engagements.id"), nullable=False)
    repository_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("repositories.id"))
    label: Mapped[str] = mapped_column(Text, nullable=False)
    provider: Mapped[str] = mapped_column(Text, nullable=False)
    organisation: Mapped[str] = mapped_column(Text, nullable=False)
    signed_in_identity: Mapped[str] = mapped_column(Text, nullable=False)
    model: Mapped[str] = mapped_column(Text, nullable=False)
    engine_version: Mapped[str] = mapped_column(Text, nullable=False)
    host: Mapped[str | None] = mapped_column(Text)
    worktree_path: Mapped[str | None] = mapped_column(Text)
    branch: Mapped[str | None] = mapped_column(Text)
    base_commit: Mapped[str | None] = mapped_column(Text)
    # [{path, sha256}] for every input file present at the start, sorted by path.
    inputs: Mapped[list] = mapped_column(JSONB, nullable=False, server_default=text("'[]'::jsonb"))
    started_at: Mapped[datetime.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    finished_at: Mapped[datetime.datetime | None] = mapped_column(DateTime(timezone=True))
    outcome: Mapped[str | None] = mapped_column(Text)
    head_commit: Mapped[str | None] = mapped_column(Text)
    elapsed_minutes: Mapped[int | None] = mapped_column(Integer)
    premium_requests: Mapped[int | None] = mapped_column(Integer)
    # [{at, stage, what}]: each time the person had to step in beyond the runbook's wording.
    interventions: Mapped[list] = mapped_column(JSONB, nullable=False, server_default=text("'[]'::jsonb"))
    # The engine's session transcript: a record of the run, never evidence (Part F).
    transcript: Mapped[dict | None] = mapped_column(JSONB)
    notes: Mapped[str | None] = mapped_column(Text)
    # [{at, action, why}]: steps the runbook prescribes, identically in both arms (Ctrl+C on a stuck terminal):
    # part of the protocol, so never counted as interventions (36-COPILOT-ENHANCED-CONVERSION Part M).
    protocol_actions: Mapped[list] = mapped_column(JSONB, nullable=False, server_default=text("'[]'::jsonb"))
    # comparison: counted in the experiment's report; pilot: kept, verified, and excluded from the comparison.
    role: Mapped[str] = mapped_column(Text, nullable=False, server_default="comparison")
    role_reason: Mapped[str | None] = mapped_column(Text)

    __table_args__ = (
        CheckConstraint(f"outcome IS NULL OR outcome IN {ENGINE_RUN_OUTCOMES}", name="ck_engine_runs_outcome"),
        CheckConstraint("role IN ('comparison', 'pilot')", name="ck_engine_runs_role"),
        UniqueConstraint("engagement_id", "label", name="uq_engine_runs_label"),
    )


class PlatformHeartbeat(Base):
    """The one platform running on this schema (app.heartbeat): who, where and when it last beat. A second platform
    started on the same schema refuses to start while this is fresh (docs/VDI-SETUP.md: More than one person)."""

    __tablename__ = "platform_heartbeat"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    instance_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    host: Mapped[str] = mapped_column(Text, nullable=False)
    os_user: Mapped[str] = mapped_column(Text, nullable=False)
    pid: Mapped[int] = mapped_column(Integer, nullable=False)
    platform_root: Mapped[str] = mapped_column(Text, nullable=False)
    api_port: Mapped[int | None] = mapped_column(Integer)
    started_at: Mapped[datetime.datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    beat_at: Mapped[datetime.datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    __table_args__ = (CheckConstraint("id = 1", name="ck_platform_heartbeat_single_row"),)


class DeletionAudit(Base):
    """One hard delete of a repository or an engagement (app.deletion): what, by whom, when. Kept apart from the data
    it describes — no foreign key — so it survives the deletion."""

    __tablename__ = "deletion_audit"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    deleted_at: Mapped[datetime.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    deleted_by: Mapped[str] = mapped_column(Text, nullable=False)
    via: Mapped[str] = mapped_column(Text, nullable=False)          # ui or command line
    kind: Mapped[str] = mapped_column(Text, nullable=False)         # repository or engagement
    engagement_id: Mapped[str] = mapped_column(Text, nullable=False)
    repository_slug: Mapped[str | None] = mapped_column(Text)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    summary: Mapped[dict] = mapped_column(JSONB, nullable=False, server_default=text("'{}'::jsonb"))

    __table_args__ = (CheckConstraint("kind IN ('repository', 'engagement')", name="ck_deletion_audit_kind"),)


class StepTimeLimit(Base):
    """A time or stall limit overriding the defaults (STEP_TIMEOUT_SECONDS, STEP_STALL_SECONDS): for one step, for
    one repository's every step, or for one step of one repository (app.workflow.time_limits)."""

    __tablename__ = "step_time_limits"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    step_name: Mapped[str | None] = mapped_column(Text)
    repository_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("repositories.id", ondelete="CASCADE"))
    timeout_seconds: Mapped[int | None] = mapped_column(Integer)
    stall_seconds: Mapped[int | None] = mapped_column(Integer)
    note: Mapped[str | None] = mapped_column(Text)
    updated_at: Mapped[datetime.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class User(Base):
    """A person who may sign in (app.auth): their Windows account and the machines they sign in from must match the
    backend's own, and their password is stored only as a salted scrypt hash. Admins register users."""

    __tablename__ = "users"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid())
    login: Mapped[str] = mapped_column(Text, nullable=False)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    windows_account: Mapped[str] = mapped_column(Text, nullable=False)
    role: Mapped[str] = mapped_column(Text, nullable=False)
    password_hash: Mapped[str] = mapped_column(Text, nullable=False)
    must_change_password: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")
    created_at: Mapped[datetime.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    deactivated_at: Mapped[datetime.datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        CheckConstraint("role IN ('admin', 'developer')", name="ck_users_role"),
        Index("uq_users_login", text("lower(login)"), unique=True),
        Index("uq_users_windows_account", text("lower(windows_account)"), unique=True),
    )


class UserHost(Base):
    """A machine a user may sign in from, by its hostname."""

    __tablename__ = "user_hosts"

    user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    hostname: Mapped[str] = mapped_column(Text, primary_key=True)

    __table_args__ = (Index("uq_user_hosts_hostname", "user_id", text("lower(hostname)"), unique=True),)


class UserSession(Base):
    """A signed-in session, known by a hash of its cookie. Ends at sign-out, or after SESSION_IDLE_MINUTES unused."""

    __tablename__ = "user_sessions"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid())
    token_hash: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    hostname: Mapped[str] = mapped_column(Text, nullable=False)
    windows_account: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    last_seen_at: Mapped[datetime.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    ended_at: Mapped[datetime.datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (Index("ix_user_sessions_user_id", "user_id"),)


class ActivityRecord(Base):
    """Who did what, from which machine (app.auth.activity). Actions from before sign-in existed carry the actor
    'before sign-in' and no machine."""

    __tablename__ = "activity_records"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    at: Mapped[datetime.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    user_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"))
    actor: Mapped[str] = mapped_column(Text, nullable=False)
    hostname: Mapped[str | None] = mapped_column(Text)
    action: Mapped[str] = mapped_column(Text, nullable=False)
    subject_type: Mapped[str | None] = mapped_column(Text)
    subject_id: Mapped[str | None] = mapped_column(Text)
    summary: Mapped[str | None] = mapped_column(Text)

    __table_args__ = (
        Index("ix_activity_records_subject", "subject_type", "subject_id"),
        Index("ix_activity_records_at", "at"),
    )


class PlatformBackend(Base):
    """One running backend per machine (app.heartbeat): backends on different machines share the database side by
    side; a second backend on the same machine refuses to start while this one is fresh."""

    __tablename__ = "platform_backends"

    host: Mapped[str] = mapped_column(Text, primary_key=True)
    instance_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    os_user: Mapped[str] = mapped_column(Text, nullable=False)
    pid: Mapped[int] = mapped_column(Integer, nullable=False)
    platform_root: Mapped[str] = mapped_column(Text, nullable=False)
    api_port: Mapped[int | None] = mapped_column(Integer)
    started_at: Mapped[datetime.datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    beat_at: Mapped[datetime.datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class ResultContent(Base):
    """One result artifact's JSON, stored once per checksum (app.results): what every view on another machine reads.
    `head` is its top-level fields other than lists."""

    __tablename__ = "result_contents"

    checksum: Mapped[str] = mapped_column(Text, primary_key=True)
    content: Mapped[dict] = mapped_column(JSONB, nullable=False)
    head: Mapped[dict] = mapped_column(JSONB, nullable=False)
    size_bytes: Mapped[int | None] = mapped_column(BigInteger)
    stored_at: Mapped[datetime.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class ResultArtifact(Base):
    """A result artifact whose content is in the database (app.results): the newest RESULTS_KEEP of each kind, per
    repository, and per engagement for the estate's."""

    __tablename__ = "result_artifacts"

    artifact_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("wf_artifacts.id", ondelete="CASCADE"),
                                                   primary_key=True)
    checksum: Mapped[str] = mapped_column(Text, ForeignKey("result_contents.checksum"), nullable=False)
    artifact_type: Mapped[str] = mapped_column(Text, nullable=False)
    repository_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    engagement_id: Mapped[str | None] = mapped_column(Text)
    job_execution_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    created_at: Mapped[datetime.datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    stored_by_host: Mapped[str | None] = mapped_column(Text)
    stored_at: Mapped[datetime.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    __table_args__ = (
        Index("ix_result_artifacts_repository", "repository_id", "artifact_type", "created_at"),
        Index("ix_result_artifacts_engagement", "engagement_id", "artifact_type", "created_at"),
        Index("ix_result_artifacts_checksum", "checksum"),
    )


class ConversionResult(Base):
    """A repository's conversions as one machine last saw them (app.results.conversions), with each one's runbook and
    VERIFICATION.md: what the Conversion tab shows on every other machine. One row per machine: each owner's machine
    publishes its own conversions."""

    __tablename__ = "conversion_results"

    repository_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("repositories.id", ondelete="CASCADE"),
                                                     primary_key=True)
    conversions: Mapped[dict] = mapped_column(JSONB, nullable=False)
    last_prepare: Mapped[dict | None] = mapped_column(JSONB)
    published_host: Mapped[str] = mapped_column(Text, primary_key=True, server_default="")
    published_at: Mapped[datetime.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class ConversionStage(Base):
    """One stage of one conversion (app.engine.stages; 36-COPILOT-ENHANCED-CONVERSION "Stages before the conversion"):
    review, external preparation (only when enabled) and conversion, in that order. Its status comes from evidence in
    the conversion's worktree (a start marker, an output file that passes the platform's checks), never from the agent
    saying so; a skip is a person's, with a reason. Engagement data: deleted with its repository. A preparation that
    makes the conversion again (`prepared_at` differs from the conversion record's) resets it to waiting."""

    __tablename__ = "conversion_stages"
    __table_args__ = (
        UniqueConstraint("repository_id", "conversion_number", "stage", name="uq_conversion_stages_stage"),
        CheckConstraint("stage IN ('review', 'external', 'conversion')", name="ck_conversion_stages_stage"),
        CheckConstraint("status IN ('waiting', 'in_progress', 'completed', 'refused', 'skipped')",
                        name="ck_conversion_stages_status"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid())
    repository_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("repositories.id", ondelete="CASCADE"),
                                                     nullable=False, index=True)
    conversion_number: Mapped[int] = mapped_column(Integer, nullable=False)
    stage: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default="waiting")
    # Why it was refused or skipped, in a sentence; `details`: the full list behind it.
    reason: Mapped[str | None] = mapped_column(Text)
    details: Mapped[list | None] = mapped_column(JSONB)
    # The preparation these stages belong to: the conversion record's preparedAt.
    prepared_at: Mapped[str | None] = mapped_column(Text)
    # What the status was read from: the marker's time, the output's sha256, when it was checked.
    evidence: Mapped[dict | None] = mapped_column(JSONB)
    # What the stage produced, as the views read it: the review's moves (each accepted or rejected, with the rule) and
    # findings; the external preparation's skill, prompt checksums, time and files kept.
    result: Mapped[dict | None] = mapped_column(JSONB)
    # Bumped on every change: a skip from a stale copy is refused (app.auth.versions).
    version: Mapped[int] = mapped_column(Integer, nullable=False, server_default="1")
    updated_by: Mapped[str | None] = mapped_column(Text)
    updated_at: Mapped[datetime.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class AccessRequest(Base):
    """A person's request for access, from the sign-in page of their own platform (app.auth.requests): 'access' from
    someone not registered, with their name and a chosen password (its salted hash only); 'machine' from a registered
    user, to add the machine they are on. Pending until an admin approves or rejects it."""

    __tablename__ = "access_requests"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid())
    kind: Mapped[str] = mapped_column(Text, nullable=False)
    windows_account: Mapped[str] = mapped_column(Text, nullable=False)
    hostname: Mapped[str] = mapped_column(Text, nullable=False)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    login: Mapped[str] = mapped_column(Text, nullable=False)
    password_hash: Mapped[str | None] = mapped_column(Text)
    user_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"))
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default="pending")
    reason: Mapped[str | None] = mapped_column(Text)
    requested_at: Mapped[datetime.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    decided_at: Mapped[datetime.datetime | None] = mapped_column(DateTime(timezone=True))
    decided_by_user_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"))

    __table_args__ = (
        CheckConstraint("kind IN ('access', 'machine')", name="ck_access_requests_kind"),
        CheckConstraint("status IN ('pending', 'approved', 'rejected')", name="ck_access_requests_status"),
        Index("uq_access_requests_pending", text("lower(windows_account)"), unique=True,
              postgresql_where=text("status = 'pending'")),
        Index("ix_access_requests_account", text("lower(windows_account)"), "requested_at"),
    )

class RepositoryOwner(Base):
    """One owner of a repository (app.repositories.owners): an owner rescans it, saves their own scope and prepares
    their own conversions, from their own clone on their own machine. Admins add and remove owners; a repository with
    none is read-only until an admin adds one."""

    __tablename__ = "repository_owners"

    repository_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("repositories.id", ondelete="CASCADE"),
                                                     primary_key=True)
    user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"),
                                               primary_key=True)
    added_by: Mapped[str | None] = mapped_column(Text)
    added_on: Mapped[str | None] = mapped_column(Text)
    added_at: Mapped[datetime.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class RepositoryConversion(Base):
    """One conversion's number, owner and machine (app.engine.numbers): numbers are allocated here, unique across a
    repository's owners and machines. Its files are on `hostname`, under that machine's RUNS_DIR."""

    __tablename__ = "repository_conversions"

    repository_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("repositories.id", ondelete="CASCADE"),
                                                     primary_key=True)
    number: Mapped[int] = mapped_column(Integer, primary_key=True)
    owner_user_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"))
    hostname: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class RepositoryClone(Base):
    """Where one person's clone of a repository is, on one of their machines (app.repositories.clones). File
    locations are stored relative to the repository; an editor link joins the viewer's own clone with them. The owner's
    is the folder the repository was registered from. Recorded only after checking the folder is a clone of the same
    repository: the same remote URL."""

    __tablename__ = "repository_clones"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid())
    repository_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("repositories.id", ondelete="CASCADE"),
                                                     nullable=False)
    user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    hostname: Mapped[str] = mapped_column(Text, nullable=False)
    local_path: Mapped[str] = mapped_column(Text, nullable=False)
    recorded_at: Mapped[datetime.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    __table_args__ = (
        Index("uq_repository_clones_person_machine", "repository_id", "user_id", text("lower(hostname)"), unique=True),
    )


class PlatformVersion(Base):
    """The platform version the database is at (app.platform_version): recorded by an admin's bootstrap, after its
    migration and seed. The newest row is the current one; every backend and every developer's bootstrap must match
    it."""

    __tablename__ = "platform_version"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    commit: Mapped[str] = mapped_column(Text, nullable=False)
    committed_at: Mapped[datetime.datetime | None] = mapped_column(DateTime(timezone=True))
    migration: Mapped[str | None] = mapped_column(Text)
    # What the database depends on: {"migration", "steps": {slug: version}, "seed"} (app.platform_version.fingerprint).
    fingerprint: Mapped[dict | None] = mapped_column(JSONB)
    recorded_at: Mapped[datetime.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    recorded_by: Mapped[str] = mapped_column(Text, nullable=False)
    hostname: Mapped[str | None] = mapped_column(Text)


class ConversionScope(Base):
    """Which of a repository's projects its conversions cover (app.scope; 36-COPILOT-ENHANCED-CONVERSION.md Part O). The
    project is the unit of scope, named by its path relative to the repository, so a rescan keeps the scope. Lazy: no
    row means every project is in scope, as before scope existed. Only exclusions are stored, so a project discovered
    later is in scope by default, and a project that no longer exists drops out; `known_projects` is every project at
    the last save, which tells a new one apart."""

    __tablename__ = "conversion_scopes"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid())
    repository_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("repositories.id", ondelete="CASCADE"),
                                                     nullable=False)
    # Whose scope it is (2026-12-18): each owner has their own. Null only for a repository that had no owner then.
    owner_user_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"))
    excluded_projects: Mapped[list] = mapped_column(JSONB, nullable=False, server_default=text("'[]'::jsonb"))
    known_projects: Mapped[list] = mapped_column(JSONB, nullable=False, server_default=text("'[]'::jsonb"))
    # What happens to an excluded project: only "leave_untouched" for now.
    treatment: Mapped[str] = mapped_column(Text, nullable=False, server_default="leave_untouched")
    reason: Mapped[str | None] = mapped_column(Text)
    saved_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"))
    saved_by_name: Mapped[str] = mapped_column(Text, nullable=False)
    saved_on: Mapped[str | None] = mapped_column(Text)
    saved_at: Mapped[datetime.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False, server_default="1")

    __table_args__ = (
        CheckConstraint("treatment IN ('leave_untouched')", name="ck_conversion_scopes_treatment"),
        Index("uq_conversion_scopes_repository_owner", "repository_id", "owner_user_id", unique=True,
              postgresql_nulls_not_distinct=True),
    )


class ToolchainCheck(Base):
    """Whether the machine a repository is registered on can build and test its baseline on its own frameworks
    (app.toolchain; 36-COPILOT-ENHANCED-CONVERSION.md Part P): checked on that machine after discovery and whenever its
    page is read there, and kept here so everyone sees it. `result` is app.toolchain.needs.check's: the summary, and each missing
    and present runtime or build tool with the projects that need it."""

    __tablename__ = "toolchain_checks"

    repository_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("repositories.id", ondelete="CASCADE"),
                                                     primary_key=True)
    host: Mapped[str] = mapped_column(Text, nullable=False)
    checked_at: Mapped[datetime.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    ready: Mapped[bool] = mapped_column(Boolean, nullable=False)
    result: Mapped[dict] = mapped_column(JSONB, nullable=False)


class ItemTechStackBinding(Base):
    """An item's detection, excluded roles and engine guidance on one tech stack
    (docs/DATA-MODEL-MULTI-TECH-STACK.html, "New tables"). An item with no binding keeps the detection on
    `catalog_items` and behaves as before. Soft delete and deprecate stay separate (CLAUDE.md rule 7)."""

    __tablename__ = "item_tech_stack_bindings"

    item_id: Mapped[str] = mapped_column(Text, ForeignKey("catalog_items.id"), primary_key=True)
    tech_stack_id: Mapped[str] = mapped_column(Text, ForeignKey("tech_stacks.id"), primary_key=True)
    detection: Mapped[dict] = mapped_column(JSONB, nullable=False)
    excluded_roles: Mapped[list] = mapped_column(JSONB, nullable=False, server_default=text("'[]'::jsonb"))
    engine_guidance: Mapped[str | None] = mapped_column(Text)
    state: Mapped[str] = mapped_column(Text, nullable=False, server_default="not_ready")
    state_reason: Mapped[dict | None] = mapped_column(JSONB)
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default="active")
    deleted_at: Mapped[datetime.datetime | None] = mapped_column(DateTime(timezone=True))
    deleted_by: Mapped[str | None] = mapped_column(Text)
    seeded_hash: Mapped[str | None] = mapped_column(Text)
    edit_version: Mapped[int] = mapped_column(Integer, nullable=False, server_default="1")

    __table_args__ = (
        CheckConstraint(f"state IN {READINESS_STATE}", name="ck_item_tech_stack_bindings_state"),
        CheckConstraint(f"status IN {ITEM_STATUS}", name="ck_item_tech_stack_bindings_status"),
    )


class ResolutionTechStackVariant(Base):
    """One tech stack's form of a resolution: its guidance, impact rules and flags. A resolution with no variant for a
    stack is not offered for it (docs/DATA-MODEL-MULTI-TECH-STACK.html, "New tables")."""

    __tablename__ = "resolution_tech_stack_variants"

    resolution_id: Mapped[str] = mapped_column(Text, ForeignKey("item_resolutions.id"), primary_key=True)
    tech_stack_id: Mapped[str] = mapped_column(Text, ForeignKey("tech_stacks.id"), primary_key=True)
    # The resolution's own item, kept for keyed lookups.
    item_id: Mapped[str] = mapped_column(Text, ForeignKey("catalog_items.id"), nullable=False)
    is_default: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")
    target_description: Mapped[str | None] = mapped_column(Text)
    engine_guidance: Mapped[str | None] = mapped_column(Text)
    impact_rules: Mapped[list] = mapped_column(JSONB, nullable=False, server_default=text("'[]'::jsonb"))
    effort: Mapped[str | None] = mapped_column(Text)
    consumer_impact: Mapped[str | None] = mapped_column(Text)
    linux_compatible: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="true")
    container_ready: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="true")
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default="active")
    deleted_at: Mapped[datetime.datetime | None] = mapped_column(DateTime(timezone=True))
    deleted_by: Mapped[str | None] = mapped_column(Text)
    seeded_hash: Mapped[str | None] = mapped_column(Text)

    __table_args__ = (
        CheckConstraint("effort IS NULL OR effort IN " + str(EFFORT), name="ck_resolution_tech_stack_variants_effort"),
        CheckConstraint("consumer_impact IS NULL OR consumer_impact IN " + str(CONSUMER_IMPACT),
                        name="ck_resolution_tech_stack_variants_consumer_impact"),
        CheckConstraint(f"status IN {ITEM_STATUS}", name="ck_resolution_tech_stack_variants_status"),
        # At most one live default per item and tech stack. Exactly one is a later, additive trigger.
        Index("uq_resolution_variants_one_default", "item_id", "tech_stack_id", unique=True,
              postgresql_where=text("is_default AND deleted_at IS NULL")),
    )


class SignalTechStackSupport(Base):
    """Whether one tech stack's scan can see a signal, and which extractor claims it
    (docs/DATA-MODEL-MULTI-TECH-STACK.html, "New tables")."""

    __tablename__ = "signal_tech_stack_support"

    signal_name: Mapped[str] = mapped_column(Text, ForeignKey("signal_registry_entries.name"), primary_key=True)
    tech_stack_id: Mapped[str] = mapped_column(Text, ForeignKey("tech_stacks.id"), primary_key=True)
    extractor_name: Mapped[str] = mapped_column(Text, ForeignKey("extractors.name"), nullable=False)
    state: Mapped[str] = mapped_column(Text, nullable=False, server_default="not_ready")
    state_reason: Mapped[dict | None] = mapped_column(JSONB)
    introduced_in_version: Mapped[str] = mapped_column(Text, nullable=False)
    seeded_hash: Mapped[str | None] = mapped_column(Text)

    __table_args__ = (
        CheckConstraint(f"state IN {READINESS_STATE}", name="ck_signal_tech_stack_support_state"),
    )


HARDCODED_PATH_METHOD = ("rule", "llm", "review", "pending")


class HardcodedPath(Base):
    """One hardcoded path a repository's code or configuration holds (app.paths; 38-PATH-CLASSIFICATION.md): where it
    is, its path type (how it is written) and its category (what the application uses it for). The rules detect the
    path and its uses; the category is the LLM's (method `llm`), `PENDING` with method `pending` until the LLM step
    has run; the rules' own category is kept in rule_category for comparison only. Also its actual usage, status
    (PASS / FAIL / REVIEW) and recommendation, which scanner found it (`detected_by`), and the LLM's finding,
    explanation and recommended action (`llm_*`). Written by path-classification and replaced per repository on each
    scan; the LLM's answer is kept for a path still there (same file and value). `original_value` is as shown: a
    URI's user name, password and query string removed."""

    __tablename__ = "hardcoded_paths"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid())
    repository_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("repositories.id", ondelete="CASCADE"), nullable=False)
    project_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("projects.id", ondelete="SET NULL"))
    file_path: Mapped[str] = mapped_column(Text, nullable=False)
    line: Mapped[int | None] = mapped_column(Integer)
    original_value: Mapped[str] = mapped_column(Text, nullable=False)
    path_type: Mapped[str] = mapped_column(Text, nullable=False)
    resolution: Mapped[str] = mapped_column(Text, nullable=False)
    detected_by: Mapped[str] = mapped_column(Text, nullable=False, server_default="pattern")
    config_key: Mapped[str | None] = mapped_column(Text)
    code_name: Mapped[str | None] = mapped_column(Text)
    access: Mapped[str] = mapped_column(Text, nullable=False)
    uses: Mapped[list] = mapped_column(JSONB, nullable=False, server_default=text("'[]'::jsonb"))
    category: Mapped[str] = mapped_column(Text, nullable=False)
    method: Mapped[str] = mapped_column(Text, nullable=False)
    actual_usage: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default="REVIEW")
    recommendation: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    rule_category: Mapped[str] = mapped_column(Text, nullable=False)
    rule_reason: Mapped[str] = mapped_column(Text, nullable=False)
    llm_at: Mapped[datetime.datetime | None] = mapped_column(DateTime(timezone=True))
    llm_finding: Mapped[str | None] = mapped_column(Text)
    llm_explanation: Mapped[str | None] = mapped_column(Text)
    llm_action: Mapped[str | None] = mapped_column(Text)
    # The target decision the LLM recommends (a resolution of the decision item) and why; a recommendation only.
    llm_target_decision: Mapped[str | None] = mapped_column(Text)
    llm_target_decision_reason: Mapped[str | None] = mapped_column(Text)
    # Why the LLM chose the category.
    llm_category_reason: Mapped[str | None] = mapped_column(Text)
    step_execution_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    classified_at: Mapped[datetime.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(),
                                                             nullable=False)

    __table_args__ = (
        CheckConstraint(f"method IN {HARDCODED_PATH_METHOD}", name="ck_hardcoded_paths_method"),
        CheckConstraint("status IN ('PASS', 'FAIL', 'REVIEW')", name="ck_hardcoded_paths_status"),
        Index("uq_hardcoded_paths_place", "repository_id", "file_path", "line", "original_value", "path_type",
              unique=True, postgresql_nulls_not_distinct=True),
        Index("ix_hardcoded_paths_repository", "repository_id", "category"),
    )


class HardcodedPathScan(Base):
    """When path-classification last scanned a repository, so the UI can tell "no hardcoded path" from "not scanned
    yet"."""

    __tablename__ = "hardcoded_path_scans"

    repository_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("repositories.id", ondelete="CASCADE"),
                                                     primary_key=True)
    scanned_at: Mapped[datetime.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(),
                                                          nullable=False)
    paths_found: Mapped[int] = mapped_column(Integer, nullable=False)
