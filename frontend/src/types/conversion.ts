import type { ConversionEngine } from './catalog'
/** A repository's conversion plan and its units — 34-CONVERSION-ARCHITECTURE.md
 * C4 and Part E, served by GET /api/repositories/{id}/conversion. */

export type PlanStatus = 'planned' | 'running' | 'completed' | 'partial' | 'stopped'

export type UnitStatus =
  | 'planned'
  | 'applied'
  | 'verified'
  | 'committed'
  | 'not_applicable'
  | 'failed'
  | 'blocked'
  | 'stale'
  | 'awaiting_review'
  | 'awaiting_human'
  | 'excluded'

export type AutomationClass = 'deterministic' | 'assisted' | 'manual'

/** One evidence file: where it is, its sha256 when it was recorded, and a
 * link that serves it only while the file still has that hash. */
export interface EvidenceLink {
  kind: string
  path: string
  sha256: string
  url: string
  project: string | null
  /** The file is on another machine: where, instead of a link that cannot work. */
  held_on?: string | null
}

/** Set when the conversions are on another machine: what is shown is what that machine last published. */
export interface ConversionsHeld {
  held_on: string
  as_of: string | null
}

/** One unit-test project's results: counts and the names of failing tests. */
export interface TestTotals {
  total: number
  passed: number
  failed: number
  skipped: number
  failed_tests: string[]
}

export interface TestRun {
  /** The commit the tests ran at: the legacy commit for the baseline, the
   * branch tip for the latest results. */
  commit: string | null
  /** The unit whose run this is; null for the baseline. */
  sequence: number | null
  framework: string | null
  tests: Record<string, TestTotals>
  total: number
  passed: number
  evidence: EvidenceLink[]
}

export interface UnitDependency {
  sequence: number
  reason: string
}

export interface ConversionUnit {
  sequence: number
  unit_id: string
  recipe_id: string
  step_id: string
  approach_id: string
  approach_version: string
  automation_class: AutomationClass
  /** What the unit does, in a line: "Ardalis.GuardClauses 4.0.1 -> 5.0.0". */
  title: string
  /** For packages that move as one unit: why they only resolve together. */
  together_because: string | null
  status: UnitStatus
  status_reason: string | null
  order_reason: string
  depends_on: UnitDependency[]
  commit_sha: string | null
  /** passed/total per test project, for a unit that ran its tests. */
  tests: Record<string, string> | null
  evidence: EvidenceLink[]
}

export interface ConversionPlanSummary {
  id: string
  status: PlanStatus
  created_at: string
}

export interface RepositoryConversion {
  plan: {
    id: string
    status: PlanStatus
    status_reason: string | null
    branch: string
    worktree_path: string
    legacy_commit: string
    from_framework: string | null
    target_framework: string
    /** The framework the branch tip builds for: target_framework once the retarget is committed. */
    tip_framework: string | null
    tip_commit: string | null
    created_at: string
    completed_at: string | null
    exclusions: { package_id: string; reason: string }[]
  }
  counts: Partial<Record<UnitStatus, number>>
  automation: Partial<Record<AutomationClass, number>>
  baseline: (TestRun & { passed_baseline: boolean; failure: string | null }) | null
  /** The latest committed unit's test run: the "after". Null until a unit commits. */
  latest: TestRun | null
  units: ConversionUnit[]
  /** Every plan for this repository, newest first. */
  plans: ConversionPlanSummary[]
}

/** The repository's current conversion (36-COPILOT-ENHANCED-CONVERSION Part N). */
/** removed: a superseded conversion nobody ran, whose worktree and branch were deleted (its record stays). */
export type ConversionState = 'prepared' | 'run' | 'verified' | 'removed'

export interface JobRef {
  job_execution_id: string
  batch_status: string
  exit_status: string | null
  exit_message: string | null
}

export interface PrepareAttempt {
  at: string | null
  status: string | null
  /** A short summary: what was refused, and in how many files. */
  message: string | null
  /** The full list behind the summary; absent from attempts recorded before it was kept apart. */
  details?: string[]
  /** Prepared, with secret values named by file, key and line instead of quoted. */
  warnings?: { summary: string; details: string[] } | null
  /** Prepared, but some changes, or a default answer, have no instruction yet: the engine is told not to change them,
   * and a person supplies the instruction. Each one named in `details`. */
  incomplete?: { summary: string; details: string[] } | null
  number: number | null
  jobExecutionId: string | null
  /** A kept conversion's cause: 'run' (commits beyond its inputs), 'tracked changes' or 'collision'; `details` names
   * the files. */
  keptBecause?: string | null
  /** A preparation after a scope change (conversion-rescope): the scope change it was asked for. */
  scopeChange?: ScopeChange | null
}

/** A scope change that created a conversion (36-COPILOT-ENHANCED-CONVERSION.md Part O, "A scope change"). */
export interface ScopeChange {
  version: number
  by: string | null
  on: string | null
  at: string | null
  reason: string | null
  excluded: number
  /** The conversion it superseded, kept as it is; absent for the first one. */
  supersedes?: number | null
}

/** A superseded conversion nobody ran, removed from the Conversion tab: who, from which machine, when, and what went. */
export interface ConversionRemoved {
  by: string | null
  on: string | null
  at: string
  worktree: string
  branch: string
  /** Set when git could not delete the branch: delete it by hand. */
  branchKept?: string
}

/** A change of conversion mode: from and to, by id and name, who chose the new one, from which machine and when. */
export interface ModeChange {
  from: string
  fromName: string | null
  to: string
  toName: string | null
  by: string | null
  on: string | null
  at: string | null
  supersedes?: number | null
}

/** The later conversion that superseded this one, and why (`reasons`): its scope changed ("scope", scopeVersion), its
 * conversion mode changed ("mode", with the change), both, or a person started a new conversion ("started"). A record
 * from before reasons has only `reason` "scope changed". */
export interface SupersededBy {
  number: number
  reason: string
  reasons?: ('scope' | 'mode' | 'started')[]
  scopeVersion?: number | null
  mode?: ModeChange | null
  by: string | null
  on: string | null
  at: string | null
}

/** One conversion mode this installation offers (CONVERSION_MODES): ai-assistant (GitHub Copilot and Claude Code) or an
 * extension's, by display name. */
export interface ConversionMode {
  id: string
  name: string
}

/** The modes configured, and whether actions ask for one (several configured). */
export interface ConversionModes {
  modes: ConversionMode[]
  asks: boolean
  /** Given a repository: its last chosen mode, offered first. */
  last?: ConversionModeChoice | null
}

/** The repository's last chosen mode: offered first the next time an action asks. */
export interface ConversionModeChoice {
  mode: string
  name: string | null
  by: string | null
  on: string | null
  at: string | null
}

export interface ConversionVerification {
  verdict: string
  reasons: string[]
  verifiedAt: string
  tip: string
  markdown: string
  current: boolean
}

export interface CurrentConversion {
  number: number | null
  state: ConversionState | null
  branch: string | null
  worktree: string | null
  baseline: string | null
  head: string | null
  commits_beyond_inputs: number
  uncommitted: string[]
  runbook_path: string | null
  runbook: string | null
  opening_message: string | null
  prepared_at: string | null
  package_step: { seconds?: number; cycles?: number; skipped?: string; flaky?: { test: string; project: string }[] }
  left_for_agent: { items?: { item: string; resolution: string | null; places: number }[] }
  verify_refusal: string | null
  verification: ConversionVerification | null
  verification_job: JobRef | null
  last_prepare: PrepareAttempt | null
  discovery_job: JobRef | null
}

export interface PlanRef {
  id: string
  status: PlanStatus
  created_at: string
}

/** One conversion of the repository, as the Conversion section lists it. */
export interface ConversionEntry {
  number: number
  branch: string
  state: ConversionState
  baseline: string
  baseline_from: string | null
  scanned_at: string | null
  head: string | null
  commits_beyond_inputs: number
  uncommitted: string[]
  /** Untracked files a person left in the worktree: listed, never a reason it counts as run. */
  untracked?: string[]
  /** Why it counts as run; null when it has not been run. */
  run_because?: string | null
  /** Prepared before both engines: the engine it has, the one it lacks, and how to add it. */
  one_engine?: { engine: ConversionEngine; missing: ConversionEngine; how: string } | null
  worktree: string
  prepared_at: string | null
  runbook_path: string
  runbook: string | null
  opening_message: string | null
  package_step: CurrentConversion['package_step']
  left_for_agent: CurrentConversion['left_for_agent']
  verify_refusal: string | null
  verification: ConversionVerification | null
  verifying: boolean
  plan: PlanRef | null
  superseded_plans: PlanRef[]
  /** The scope it was prepared with: how many projects it left out, the solution it builds (in-scope.sln), and the
   * projects this track does not convert (never in it). */
  scope?: { left_out: number; projects: number | null; build: string | null; not_converted?: string[] }
  /** A conversion from before both engines: the one it was prepared for (GitHub Copilot when absent). */
  engine?: ConversionEngine
  /** Both engines (36-COPILOT-ENHANCED-CONVERSION Part Q): whether each was prepared and is usable on this machine, its
   * first message and its runbook (the shared header and its section). */
  engines?: Partial<Record<ConversionEngine, EngineInputs>>
  /** Which assistant did the conversion, as Verify recorded it: an engine, or 'external' (the external tool). */
  assistant?: string | null
  /** Its name: an engine's, or the external tool's display name. */
  assistant_name?: string | null
  /** The stages (36-COPILOT-ENHANCED-CONVERSION "Stages before the conversion"): review, the external preparation when
   * the repository's machine enables it, and conversion. The first not completed or skipped is current. */
  stages?: ConversionStage[]
  current_stage?: StageName | null
  /** The current stage's runbook only: the review's for each engine, or the external preparation's. */
  stage_runbooks?: { review?: Partial<Record<ConversionEngine, string>>; external?: string | null }
  /** The external tool's conversion section, under its display name, once the conversion is current. */
  external_conversion?: { name: string; runbook: string } | null
  /** An installation-specific extension's path, when one is enabled on the repository's machine: its runbook section,
   * offered straight after preparation whatever the stage, and its post-check's last result. Empty without one. */
  extensions?: ConversionExtension[]
  /** The scope change that created this conversion, if one did. */
  scope_change?: ScopeChange | null
  /** The later conversion that superseded this one after a scope change: kept, listed with the superseded ones. */
  superseded_by?: SupersededBy | null
  /** Removed (its worktree and branch deleted, its record kept); only a superseded one nobody ran. */
  removed?: ConversionRemoved | null
  /** The conversion mode it was prepared with: only its inputs, runbook sections and review stage. "mixed": every
   * input set (prepared before modes, or with them off). */
  mode?: string
  mode_name?: string | null
  /** The change of mode that created this conversion, if one did. */
  mode_change?: ModeChange | null
  /** The repository's own CLAUDE.md, CLAUDE.local.md or .claude/ that Claude Code reads during the run, when the mode is
   * an extension's that runs in Claude Code. */
  own_claude_context?: string[]
  /** {assistant: name} Verify offers for this conversion: its mode's, and the external tool's while enabled. */
  assistants?: Record<string, string>
  /** Whose it is, and the machine its files are on. */
  owner_user_id?: string | null
  owner_name?: string | null
  machine?: string | null
  /** Set for a conversion on another machine ("on Ann's machine (PC-17)"): shown as that machine last published it,
   * read-only here. */
  held_on?: string | null
  published_at?: string | null
}

/** One installation-specific extension's path of a conversion. */
export interface ConversionExtension {
  id: string
  name: string
  prepared?: boolean
  notPrepared?: string | null
  /** Its work items that need a design decision, for the developer to answer. */
  needsDecision?: string[]
  runbook: string
  check?: ExtensionCheck | null
  /** The name of the button that runs its post-check ("Check result" when the extension names none). */
  checkLabel?: string
  /** When its path was started in the conversion's worktree (its start marker), or null. */
  started?: string | null
}

/** An extension's post-check: what it found, never fixed, and the answers read back for the work items that needed a
 * design decision. */
export interface ExtensionCheck {
  at?: string
  passed: boolean
  problems: string[]
  answers: { workItem: string; change: string; answer: string; how?: string }[]
  goals: { file: string; directory: string; tasks: number; checked: boolean }[]
}

export type StageName = 'review' | 'external' | 'conversion'
export type StageStatus = 'waiting' | 'in_progress' | 'completed' | 'refused' | 'skipped'

export interface ReviewMove {
  move: string
  before?: string
  after?: string
  reason: string
  outcome: 'accepted' | 'rejected'
  rule: string | null
}

export interface ReviewFinding {
  summary: string
  evidence: string
  files: string[]
}

/** The platform fix an accepted amendment suggests, so a correction that recurs is fixed once for every repository. */
export interface SuggestedFix {
  kind: 'guidance' | 'generator' | 'catalog'
  item: string | null
  resolution: string | null
  subject: string
  detail: string
}

/** One amendment of the review (app.engine.inputs.amend), agreed with the person named, with its outcome. */
export interface ReviewAmendment {
  n: number
  kind: 'instruction' | 'remove-file' | 'add-work-item' | 'reorder' | null
  outcome: 'accepted' | 'refused'
  why?: string
  agreedBy?: string
  reason?: string
  workItem?: string
  text?: string
  file?: string
  item?: string | null
  resolution?: string
  places?: { file: string; line: number | null }[]
  move?: string
  before?: string
  after?: string
  fix?: SuggestedFix
}

/** One secret Redact and keep replaced in the external preparation's output: where, never the value. */
export interface Redaction {
  file: string
  line: number
  check: string
  replacedBy: string
}

export interface ConversionStage {
  stage: StageName
  name: string
  status: StageStatus
  reason: string | null
  details: string[]
  evidence: Record<string, unknown>
  /** The review's: its moves and amendments with their outcome, and its findings; the external preparation's: the
   * skill, the prompt files' checksums, the time, the files kept and what was redacted. */
  result: {
    reorders?: ReviewMove[]
    amendments?: ReviewAmendment[]
    amendmentsAccepted?: number
    amendmentsRefused?: number
    checkedBy?: string
    findings?: ReviewFinding[]
    applied?: boolean
    notApplied?: string | null
    accepted?: number
    rejected?: number
    skill?: string
    name?: string
    promptChecksums?: Record<string, string | null>
    at?: string
    files?: string[]
    redacted?: Redaction[]
  }
  version: number
  updatedBy: string | null
  updatedAt: string | null
}

/** One instruction file the engine follows: one per change, e.g. the hardcoded paths under their categories' decisions. */
export interface ConversionInstruction {
  name: string
  /** Its full path in the worktree on this machine; null for a conversion on another machine (held_on). */
  path: string | null
  title: string
  text: string
  /** Whose machine has the file, when it is another machine: the text is as that machine last published it. */
  held_on: string | null
}

export interface EngineInputs {
  prepared: boolean
  usable: boolean
  /** Why Claude Code's inputs are not safe to use here: the instruction files above the worktree, named. */
  unsafe?: string | null
  notPrepared?: string | null
  opening?: string
  runbook?: string
}

export interface NextConversion {
  number: number
  branch: string
  starts_from: string | null
  starts_from_subject: string | null
  last_scanned: string | null
  last_scanned_at: string | null
}

export interface Conversions {
  conversions: ConversionEntry[]
  next: NextConversion
  last_prepare: PrepareAttempt | null
  discovery_job: JobRef | null
  /** The latest preparation after a scope change (conversion-rescope): no discovery, only conversion-preparation. */
  preparation_job?: JobRef | null
  verification_job: JobRef | null
  other_plans: PlanRef[]
  /** The conversions a scope change superseded, and how many of them were never run. */
  superseded?: { count: number; never_run: number; removed?: number }
  held?: ConversionsHeld | null
  /** The assistants Verify offers here: both engines, and the external tool while this machine enables it. */
  assistants?: Record<string, string>
  /** The conversion modes configured; empty with the feature off. Start the next conversion asks with several. */
  modes?: ConversionMode[]
  /** The repository's last chosen mode, offered first; null when none was chosen. */
  mode_choice?: ConversionModeChoice | null
  /** The owner the reader acts as, this machine, and whether that owner has a conversion on it: without one, a rescan,
   * a scope change and Start the next conversion all run discovery and prepare the next number. */
  acting_owner?: string | null
  here?: string | null
  has_conversion_here?: boolean
}
