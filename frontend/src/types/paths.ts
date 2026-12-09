// Hardcoded paths (backend app.routers.paths; docs/38-PATH-CLASSIFICATION.md).

export type PathStatus = 'PASS' | 'FAIL' | 'REVIEW'

/** One detected path with the seven agreed fields. */
export interface HardcodedPath {
  id: string
  sourceFile: string
  /** Where the path is written, for the link to the code. */
  line: number | null
  /** As written, without any user name, password or query string. */
  detectedPath: string
  pathType: string
  pathTypeName: string
  /** The LLM's category id, or PENDING until the LLM step has run. */
  category: string
  /** The category's name, or "Not categorised yet". */
  categoryName: string
  actualUsage: string
  status: PathStatus
  recommendation: string
  /** llm when the LLM has categorised the path, pending until then. */
  method: 'llm' | 'pending' | 'rule' | 'review'
  /** Where the code uses the path: the locations the LLM step reads (besides the path's own file and line). */
  codeLocations: { file: string; line: number | null; inClass: string | null; inMethod?: string | null; usedBy?: string | null }[]
  /** The engagement's decision for the path's category, or none yet. */
  targetDecision: TargetDecision
  /** GitHub Copilot's finding, explanation and recommended action, or null if the LLM step has not run. */
  llmSuggestion: LlmSuggestion | null
}

export interface TargetDecision {
  /** Null when not decided yet. */
  resolutionId: string | null
  name: string | null
  /** path: the path's own decision; category: its category's; none: not decided yet. */
  source: 'path' | 'category' | 'default' | 'none'
  status?: 'pending' | 'in_review' | 'approved' | null
  decisionId?: string | null
}

/** One catalog item plus one category is one decision (38-PATH-CLASSIFICATION.md Part I). */
export interface CategoryDecision {
  category: string
  categoryName: string
  description: string
  /** Null until the engagement records one: there is no default. */
  resolutionId: string | null
  resolutionName: string | null
  /** default: the catalog's decision by default for the category (its one right answer), with no one to choose. */
  source: 'category' | 'default' | 'none'
  status: 'pending' | 'in_review' | 'approved' | null
  /** The usual item decision holding it. */
  decisionId: string | null
  rationale: string | null
  approverName: string | null
  approverRole: string | null
  decisionDate: string | null
  /** 0 when the engagement has no decision for the category. */
  version: number
  /** How many of the engagement's paths have this category, and how many of them have their own decision. */
  paths: number
  pathExceptions: number
  /** The options (resolution ids) a decision for the category may choose, in order. */
  allowed: string[]
  /** False: no choice to make, the paths stay as they are; no decision is recorded. */
  decisionNeeded: boolean
  /** The decision the category takes by default, or null: a person decides. */
  defaultResolution?: string | null
  /** The target decisions the LLM recommends for this category's paths in the engagement, most paths first. */
  llmRecommendations: { resolutionId: string; name: string; paths: number }[]
}

export interface CategoryDecisions {
  engagementId: string
  itemId: string
  options: { id: string; name: string; description: string | null; targetDescription: string | null }[]
  categories: CategoryDecision[]
}

export interface LlmSuggestion {
  finding: string
  explanation: string
  recommendedAction: string
  /** The target decision the LLM recommends (a recommendation only); null for an answer made before it was asked. */
  recommendedTargetDecision: string | null
  recommendedTargetDecisionName: string | null
  targetDecisionReason: string | null
  /** Why the LLM chose the category. */
  categoryReason: string | null
  at: string
}

export interface HardcodedPathSummary {
  scanned: boolean
  /** The repository's engagement, whose decisions per category apply. */
  engagementId: string
  scannedAt: string | null
  total: number
  byCategory: Record<string, number>
  byStatus: Record<string, number>
}

export interface PathCategory {
  id: string
  name: string
  description: string
  recommendation: string
  resolutions?: string[]
  /** False: no choice to make (the path stays as it is). */
  decision_needed?: boolean
  default_resolution?: string | null
}

/** Where a repository's LLM category mapping stands (38-PATH-CLASSIFICATION.md Part F): the platform prepares a pack,
 * a person runs it in GitHub Copilot or Claude Code, the agent writes answers.json, the platform reads it. */
export type LlmState = 'not-allowed' | 'all-mapped' | 'not-prepared' | 'waiting' | 'answers-new' | 'refused'

export interface LlmStatus {
  state: LlmState
  /** Paths used in the code and not answered by the LLM yet. */
  waiting: number
  /** Paths used in the code that the LLM has answered. */
  mapped: number
  packId: string | null
  /** The engines the engagement allows. */
  engines: ('github-copilot' | 'claude-code')[]
  folder: string
  /** The copy of the repository's code the LLM works in: the one folder to open. */
  codeFolder?: string | null
  answersFile: string
  answersPresent: boolean
  /** The runbook per engine, while there is something to run. */
  runbooks: Partial<Record<'github-copilot' | 'claude-code', string>>
  prompt: string | null
  lastImport: { packId?: string | null; engine?: string | null; model?: string | null; at?: string | null; paths?: number | null; outputTokens?: number | null } | null
  lastCheck: { ok: boolean; message?: string | null; at?: string | null } | null
  registeredHost: string | null
  /** The discovery execution paused at the LLM step (path-category-llm) for this repository, if any. */
  waitingExecutionId?: string | null
}

export interface LlmSync {
  result: 'no-answers' | 'unchanged' | 'imported' | 'refused'
  message: string | null
  counts?: Record<string, number> | null
  status: LlmStatus
}
