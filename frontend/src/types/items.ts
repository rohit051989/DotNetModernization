// Item catalog — 28-ITEM-AND-CONVERSION-MODEL.md Parts C to H.
// Mirrors backend/app/items/schemas.py and the detection grammar in
// backend/app/items/detection.py. `state` / `state_reason` are computed by the
// API and only ever appear on responses — never send them.

import type { ConsumerImpact, EffortLevel, ForcingPerspective } from './catalog'

export type ItemScope = 'application' | 'occurrence'
export type ReadinessState = 'ready' | 'not_ready'
export type ItemStatus = 'active' | 'deprecated'
export type ExtractorStatus = 'implemented' | 'planned'
export type ProjectRole = 'TEST' | 'DEPLOYMENT' | 'DATABASE' | 'APPLICATION' | 'LIBRARY' | 'UNKNOWN'
export type ItemReasonCode = 'signal_mapping_pending' | 'signal_not_ready'
export type BlockingReasonCode = 'extractor_not_implemented' | 'signal_not_registered'
export type EngagementDecisionStatus = 'pending' | 'in_review' | 'approved' | 'superseded'
export type EditableDecisionStatus = Exclude<EngagementDecisionStatus, 'superseded'>
/** What a decision decides: a resolution, or that the item is not applicable to the engagement (no work, findings kept). */
export type EngagementDecisionOutcome = 'resolve' | 'not_applicable'
export type OccurrenceGroupBy = 'source_path' | 'source_path_and_value'

export const ITEM_CATEGORIES = [
  'hosting',
  'logging',
  'configuration',
  'security',
  'data-access',
  'integration',
  'packaging',
  'dependencies',
  'framework',
  'code-quality',
] as const
export type ItemCategory = (typeof ITEM_CATEGORIES)[number]

export const PROJECT_ROLES: ProjectRole[] = ['TEST', 'DEPLOYMENT', 'DATABASE', 'APPLICATION', 'LIBRARY', 'UNKNOWN']

export const FORCING_PERSPECTIVES: ForcingPerspective[] = [
  'SECURITY',
  'EVOLUTION',
  'REGULATION',
  'PERFORMANCE_SCALABILITY',
  'AVAILABILITY_RESILIENCE',
  'LOCATION',
  'DEVELOPMENT_RESOURCE',
]

export const CONSUMER_IMPACT_RANK: Record<ConsumerImpact, number> = { none: 0, low: 1, medium: 2, high: 3 }

// ---------- detection grammar (Part E) ----------

export interface ItemValueMatch {
  equals?: string
  in?: string[]
  startsWith?: string
  contains?: string
  regex?: string
}

export interface ItemSignalCondition {
  name: string
  category?: string
  type?: string
  sourceType?: string
  value?: ItemValueMatch
  minimumOccurrences?: number
  maximumOccurrences?: number
  minimumDistinctValues?: number
  minimumDistinctSourceFiles?: number
  minimumExtractionConfidence?: number
}

export interface ItemRuleCondition {
  id?: string
  signal: ItemSignalCondition
}

export interface ItemAtLeastGroup {
  id?: string
  count: number
  of: ItemRuleCondition[]
}

export interface ItemMetadataCondition extends ItemValueMatch {
  id?: string
  field: string
  notEquals?: string
  notIn?: string[]
}

export interface ItemMatch {
  all?: ItemRuleCondition[]
  any?: ItemRuleCondition[]
  atLeast?: ItemAtLeastGroup[]
  none?: ItemRuleCondition[]
  metadata?: ItemMetadataCondition[]
}

export interface OccurrenceSource {
  signal: string
  group_by?: OccurrenceGroupBy
  /** Further signals that locate occurrences the same way. */
  also?: string[]
  /** Signals looked for in each occurrence's own file: '<label>: present' / '<label>: missing'. */
  context?: { label: string; signals: string[] }
}

export interface ItemDetection {
  match: ItemMatch
  occurrence_source?: OccurrenceSource
}

// ---------- readiness (Part C) ----------

export interface BlockingSignal {
  signal: string
  reason_code: BlockingReasonCode
  expected_extractor: string | null
}

export interface ItemStateReason {
  state: ReadinessState
  reason_code: ItemReasonCode
  blocking_signals: BlockingSignal[]
}

// ---------- catalog items (Part D) ----------

export interface CatalogItem {
  id: string
  name: string
  description: string | null
  /** The tech stacks the item has a live binding for (computed from its bindings). Empty or absent: no binding, which is
   * every item from before tech stacks, and applies to .NET. */
  tech_stacks?: string[]
  scope: ItemScope
  category: string
  detection: ItemDetection
  excluded_roles: string[]
  state: ReadinessState
  state_reason: ItemStateReason | null
  version: number
  /** Goes up with every edit of the item or its resolutions: sent back as If-Match, so a stale copy is refused. */
  edit_version: number
  owner_team: string | null
  status: ItemStatus
  /** The item's categories: one item plus one category is one decision (38-PATH-CLASSIFICATION.md Part I). */
  categories?: PathCategoryOfItem[] | null
  /** Engine-facing guidance: what the change is and why, for a conversion engine. Never shown to it otherwise. */
  engine_guidance?: string | null
  deleted_at: string | null
  deleted_by: string | null
  created_at: string
  updated_at: string
}

export interface PathCategoryOfItem {
  id: string
  name: string
  description: string
  recommendation: string
  /** The item's resolutions a decision for this category may choose; empty or absent: all its live ones. */
  resolutions?: string[]
  /** False: no choice to make, the finding stays as it is; no decision is recorded for the category. */
  decision_needed?: boolean
  /** The decision taken by default for the category (its one right answer), with no one to choose. */
  default_resolution?: string | null
}

export interface CatalogItemWriteInput {
  name: string
  description: string | null
  scope: ItemScope
  category: ItemCategory
  detection: ItemDetection
  excluded_roles: ProjectRole[]
  owner_team: string | null
  status: ItemStatus
  engine_guidance?: string | null
}

export interface CatalogItemCreateInput extends CatalogItemWriteInput {
  id: string
}

export interface CatalogItemWriteResult {
  item: CatalogItem
  warnings: string[]
}

export interface SoftDeleteResult {
  id: string
  deleted_at: string | null
}

// ---------- resolutions (Part F) ----------

export interface ItemResolution {
  id: string
  item_id: string
  name: string
  description: string | null
  target_description: string | null
  consumer_impact: ConsumerImpact
  effort: EffortLevel
  is_default: boolean
  linux_compatible: boolean
  container_ready: boolean
  /** Changes the design or the architecture: a conversion's engine asks the developer how to implement it first. */
  confirm_design?: boolean
  /** Asks for a report and changes no code: a conversion lists its places for reference and asks for a report. */
  report_only?: boolean
  /** Where its work item stands in a conversion's plan, 1 to 6 (RESOLUTION_PHASES). Null: not set. */
  phase?: number | null
  /** Engine-facing guidance: what a conversion engine does to apply this resolution. None: it is not applied. */
  engine_guidance?: string | null
  notes: string | null
  status: ItemStatus
  deleted_at: string | null
  created_at: string
  updated_at: string
  /** Part U: what choosing this resolution means for each dependent item. */
  derivations?: ResolutionDerivation[]
}

export type DerivationAction = 'derive' | 'not_derived' | 'subsume' | 'not_subsumed'

/** One row of `resolution_derivations`: master catalog data. */
export interface ResolutionDerivation {
  dependent_item_id: string
  action: DerivationAction
  dependent_resolution_id: string | null
  applies_to: 'all' | 'internal_clients'
  reason: string
}

export interface ResolutionWriteInput {
  name: string
  description: string | null
  target_description: string | null
  consumer_impact: ConsumerImpact
  effort: EffortLevel
  is_default: boolean
  linux_compatible: boolean
  container_ready: boolean
  confirm_design?: boolean
  report_only?: boolean
  phase?: number | null
  engine_guidance?: string | null
  notes: string | null
  status: ItemStatus
}

/** The phases of a conversion's plan (backend render.PHASES): work items are applied by phase, and within a phase each
 * project's referenced projects first. */
export const RESOLUTION_PHASES: Record<number, string> = {
  1: 'Project format',
  2: 'Libraries',
  3: 'Replace framework-only dependencies',
  4: 'Retarget and host applications',
  5: 'Platform and deployment',
  6: 'Decisions a person still has to make',
}

export interface ResolutionCreateInput extends ResolutionWriteInput {
  id: string
}

// ---------- engagement decisions (Part F) ----------

export interface EngagementDecision {
  id: string
  engagement_id: string
  item_id: string
  item_name: string
  /** The one tech stack the decision covers; null or absent: every tech stack the item is bound to. */
  tech_stack_id?: string | null
  /** The item's category this decision is for; null for the item's own decision. */
  category?: string | null
  /** With path_value: the decision for one path, an exception to its category's. */
  path_file?: string | null
  path_value?: string | null
  resolution_id: string | null
  resolution_name: string | null
  candidates_considered: string[] | null
  rationale: string | null
  forcing_perspective: ForcingPerspective | null
  forcing_rationale: string | null
  evaluation_notes: string | null
  approver_name: string | null
  approver_role: string | null
  decision_date: string | null
  status: EngagementDecisionStatus
  /** 'not_applicable': the item does not apply to this engagement; once approved, its findings are kept, marked and
   * counted apart, and it is no work. Absent from a server before the outcome existed: 'resolve'. */
  outcome?: EngagementDecisionOutcome
  warnings: string[]
  /** Part U: 'derived' — follows another item's decision (derived_from). */
  source?: 'manual' | 'derived'
  derived_from?: DecisionLink | null
  /** Decided by hand where a derivation applies; what it would give is derived_from.would_derive. */
  overrides_derivation?: boolean
  /** An override made against a leading decision that has since changed. */
  needs_review?: boolean
  review_note?: string | null
  followers?: DecisionLink[]
  created_at: string
  updated_at: string
  /** Goes up with each edit: sent back as If-Match, so a stale copy is refused. */
  version?: number
}

/** One end of a Part U dependency between two decisions. */
export interface DecisionLink {
  decision_id: string
  item_id: string
  item_name: string
  resolution_id: string | null
  resolution_name: string | null
  status: string
  source: 'manual' | 'derived'
  /** The leading resolution the dependent was derived from or overridden against. */
  derived_against_resolution_id: string | null
  derivation_reason: string | null
  would_derive: string | null
  overrides_derivation: boolean
  needs_review: boolean
}

export interface WorkListItemNote {
  subsumed_by: { item_id: string; decision_id: string; resolution_id: string; resolution_name: string; reason: string } | null
  /** The leading item this one depends on. */
  follows: string | null
  action: DerivationAction | null
  /** Whether the leading decision settles this item here; null while the leader is undecided. */
  applies: boolean | null
  note: string | null
}

export interface WorkListDecisions {
  engagement_id: string
  decisions: Record<string, EngagementDecision>
  projects: { project_id: string; items: Record<string, WorkListItemNote> }[]
}

/** Partial-update semantics: an OMITTED field keeps its current value; a
 * field sent as an explicit `null` is cleared. The result is validated as a
 * whole (e.g. clearing something an approval needs is a 422). `status` can
 * be omitted but never null. */
export interface EngagementDecisionUpsertInput {
  /** Names which decision this is: send it to create or change a decision for one tech stack; omit it for the one that
   * covers every tech stack the item is bound to. */
  tech_stack_id?: string | null
  outcome?: EngagementDecisionOutcome
  resolution_id?: string | null
  candidates_considered?: string[] | null
  rationale?: string | null
  forcing_perspective?: ForcingPerspective | null
  forcing_rationale?: string | null
  evaluation_notes?: string | null
  approver_name?: string | null
  approver_role?: string | null
  decision_date?: string | null
  status?: EditableDecisionStatus
}

// ---------- signals and coverage (Parts C and H) ----------

export interface CatalogSignal {
  name: string
  category: string
  type: string
  description: string | null
  expected_extractor: string
  evidence_kind: string
  value_semantics: string | null
  signal_introduced_in_version: string
  state: ReadinessState
  state_reason: Record<string, unknown> | null
  updated_at: string
}

export interface ExtractorBacklogEntry {
  expected_extractor: string | null
  extractor_status: ExtractorStatus | null
  signals: string[]
  items_blocked: string[]
  items_unblocked: string[]
}

export interface ExtractorBacklog {
  entries: ExtractorBacklogEntry[]
}

export interface ItemCoverageEntry {
  item_id: string
  name: string
  scope: ItemScope
  reason_code: string
  blocking_by_extractor: Record<string, string[]>
}

export interface ItemCoverage {
  ready_count: number
  not_ready_count: number
  not_ready: ItemCoverageEntry[]
}

export interface UnreferencedSignal {
  name: string
  category: string
  expected_extractor: string
}

export interface SignalCoverage {
  ready_signal_count: number
  referenced_ready_count: number
  unreferenced: UnreferencedSignal[]
}

// ---------- signal index ----------

/** How an item's detection uses a signal: in `match` (all/any/atLeast), in a
 * `none` condition (exclusion), or as `occurrence_source`. */
export type SignalUsage = 'match' | 'none' | 'occurrence_source' | 'context'

export interface SignalReference {
  item_id: string
  item_name: string
  item_scope: ItemScope
  item_status: ItemStatus
  usages: SignalUsage[]
}

/** GET /api/catalog/signal-index — one entry per signal. `registered` is
 * false for a name an item references that the registry does not have; its
 * registry fields are then null. */
export interface SignalIndexEntry {
  name: string
  registered: boolean
  type: string | null
  category: string | null
  expected_extractor: string | null
  state: ReadinessState | null
  signal_introduced_in_version: string | null
  description: string | null
  referenced: boolean
  /** Union of usages across all referencing items. */
  usages: SignalUsage[]
  /** Referenced, but only ever in `none`: exclusion work, not detection. */
  exclusion_only: boolean
  referenced_by: SignalReference[]
}

/** GET /api/catalog/items/{item_id}/signals — the reverse of the index. */
export interface ItemSignal {
  name: string
  registered: boolean
  type: string | null
  category: string | null
  expected_extractor: string | null
  state: ReadinessState | null
  usages: SignalUsage[]
}

// ---------- catalog export staleness (28-ITEM Part W) ----------

export interface CatalogExportChange {
  item_id: string
  /** Null when the item is no longer in the database at all. */
  item_name: string | null
  change: 'added' | 'edited' | 'deleted'
}

/** Which items in the database differ from the content of the export files
 * in catalog/items/. Nothing exports automatically. */
export interface CatalogExportStatus {
  /** The last export recorded into the repository, for its time. Changes are measured against the files. */
  last_export: { exported_at: string; catalog_hash: string; item_count: number } | null
  current_hash: string
  is_current: boolean
  changed: number
  changes: CatalogExportChange[]
  /** An installation (PLATFORM_SOURCE.json in the platform folder): its files change only through updates, so the
   * changes are local edits, never exported into the platform folder or committed. */
  installation: boolean
  /** Our repository: export into catalog/items, then commit. An installation: export the local edits outside the
   * platform folder, to send upstream. */
  command: string
}

// ---------- tech stacks: an item's bindings, variants and signal support (docs/DATA-MODEL-MULTI-TECH-STACK.html) ----------

/** A tech stack and whether it is switched on for this platform (ENABLED_TECH_STACKS). */
export interface TechStack {
  id: string
  display_name: string
  status: string
  enabled: boolean
  /** The runtime an engagement sets a target version for (for example 'node'); null: none of its own. */
  runtime?: string | null
}

/** One tech stack's form of a resolution: its guidance and flags. A resolution with none is not offered for the stack. */
export interface TechStackVariant {
  resolution_id: string
  tech_stack_id: string
  item_id: string
  is_default: boolean
  target_description: string | null
  engine_guidance: string | null
  effort: EffortLevel | null
  consumer_impact: ConsumerImpact | null
  linux_compatible: boolean
  container_ready: boolean
  status: ItemStatus
  deleted_at: string | null
  deleted_by: string | null
}

/** Whether a tech stack's scan can see a signal. */
export interface SignalSupport {
  signal_name: string
  tech_stack_id: string
  extractor_name: string
  state: ReadinessState
  state_reason: Record<string, unknown> | null
  introduced_in_version: string
}

/** An item's detection on one tech stack, with its readiness (computed from the support of the signals it reads). */
export interface TechStackBinding {
  item_id: string
  tech_stack_id: string
  detection: Record<string, unknown>
  engine_guidance: string | null
  state: ReadinessState
  state_reason: Record<string, unknown> | null
  status: ItemStatus
  deleted_at: string | null
  deleted_by: string | null
  edit_version: number
  variants: TechStackVariant[]
  signal_support: SignalSupport[]
}

export interface TechStackBindingInput {
  detection: Record<string, unknown>
  excluded_roles?: ProjectRole[]
  /** Omit to leave the stored guidance unchanged. */
  engine_guidance?: string | null
  status?: ItemStatus
}

export interface TechStackVariantInput {
  is_default?: boolean
  target_description?: string | null
  engine_guidance?: string | null
}
