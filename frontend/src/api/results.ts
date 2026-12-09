import { api, apiUrl } from './client'
import type { Page, PageLoader } from '../components/PagedList'
import type { ContextMapArtifact, SoapBackendHost } from '../types/estate'
import type { CompatibilityFinding, CompatibilitySummary } from '../types/compatibility'
import type { BackendSummary, EntryPointSummary, ImpactSummary, OutboundSummary, RepositoryResults, SoapSummary, TestsSummary } from '../types/results'

/** A paged list's loader: `path` with the filter box's text, the offset and limit, and the list's own parameters.
 * Untyped (never) unless named: the list that uses it says what its items are. */
export function pages<T = never>(path: string, params: Record<string, string | number | boolean | null | undefined> = {}): PageLoader<T> {
  return (q, offset, limit) => {
    const query = new URLSearchParams({ q, offset: String(offset), limit: String(limit) })
    for (const [key, value] of Object.entries(params)) if (value !== null && value !== undefined) query.set(key, String(value))
    return api.get<Page<T>>(`${path}?${query}`)
  }
}

const repo = (repositoryId: string) => `/api/repositories/${encodeURIComponent(repositoryId)}`
const result = (artifactId: string) => `/api/results/${encodeURIComponent(artifactId)}`
const estate = (engagementId: string) => `/api/engagements/${encodeURIComponent(engagementId)}/estate`

/** The newest stored result of each kind the repository page reads, without its lists (app.results). */
export function getRepositoryResults(repositoryId: string) {
  return api.get<RepositoryResults>(`${repo(repositoryId)}/results`)
}

// ---------- stored results: fingerprint, dependencies, work list ----------

export function getFingerprintOverview(artifactId: string) {
  return api.get<{ status_counts: Record<string, number>; categories: { category: string; signals: number; distinct: number }[] }>(
    `${result(artifactId)}/fingerprint`,
  )
}
export const fingerprintSignals = (artifactId: string, category: string) => pages(`${result(artifactId)}/fingerprint/signals`, { category })

export function listDependencyFeeds(artifactId: string) {
  return api.get<Record<string, unknown>[]>(`${result(artifactId)}/dependencies/feeds`)
}
/** Internal: internal, unresolved and not classified packages; external: the public ones (needs dependency-hierarchy). */
export type DependencyPart = 'all' | 'internal' | 'external'
export const dependencyPackages = (artifactId: string, showCurrent: boolean, part: DependencyPart = 'all') =>
  pages(`${result(artifactId)}/dependencies/packages`, { show_current: showCurrent, part })

/** How many package ids are in each part, whatever the list's filters; none until dependency-hierarchy has run. */
export interface DependencyOrigins {
  hierarchy_scanned: boolean
  /** `internal` includes `unresolved` (no artifactory could say where it comes from) and `not_classified` (not in the graph). */
  origin_counts: { internal: number; external: number; unresolved: number; not_classified: number }
}
export function getDependencyOrigins(artifactId: string) {
  return api.get<DependencyOrigins>(`${result(artifactId)}/dependencies/origins`)
}
/** One version's projects; version null: every version's. */
export const dependencyUses = (artifactId: string, packageId: string, version: string | null) =>
  pages(`${result(artifactId)}/dependencies/uses`, { package_id: packageId, version })
export function getDependencyProject(artifactId: string, path: string) {
  return api.get<Record<string, unknown> | null>(`${result(artifactId)}/dependencies/project?${new URLSearchParams({ path })}`)
}

// ---------- stored results: unused code (unused-code-and-vulnerability-analysis) ----------

export interface CodeCount {
  key: string
  count: number
}
/** The Unused code tab's header (38-UNUSED-CODE-AND-VULNERABILITY-ANALYSIS.md Part J): bounded totals, whatever the repository's size. */
export interface UnusedCodeOverview {
  by_rule: CodeCount[]
  by_signal: CodeCount[]
  dropped_by_kind: CodeCount[]
  projects_by_status: Record<string, number>
  /** Public code with no reference in the solution (Part N), and of it, findings in a library. */
  public?: number
  library?: number
  rules: string[]
  analyzers: { name: string; version: string }[]
  warnings: { code: string; message: string; severity: string }[]
}
export function getUnusedCodeOverview(artifactId: string) {
  return api.get<UnusedCodeOverview>(`${result(artifactId)}/unused-code`)
}
export type UnusedCodeStatus = 'all' | 'checked' | 'checked_with_errors' | 'not_checked'
export const unusedCodeProjects = (artifactId: string, status: UnusedCodeStatus) =>
  pages<UnusedCodeProject>(`${result(artifactId)}/unused-code/projects`, { status })
export const unusedCodeFindings = (artifactId: string, rule: string | null) =>
  pages<UnusedCodeFinding>(`${result(artifactId)}/unused-code/findings`, { rule })
export const unusedCodeDropped = (artifactId: string) => pages<UnusedCodeDropped>(`${result(artifactId)}/unused-code/dropped`)
/** Part O: the Unused code section's findings grouped by file, most unused lines first. */
export const unusedCodeFiles = (artifactId: string, hideLibrary: boolean) =>
  pages<CodeFileFindings>(`${result(artifactId)}/unused-code/files`, { hide_library: hideLibrary })
/** Part O: the Vulnerabilities section's findings grouped by file, most findings first. */
export const securityFiles = (artifactId: string, signal: string | null) =>
  pages<CodeFileFindings>(`${result(artifactId)}/security/files`, { signal })
/** Part O: every kept finding of both sections, as CSV, for a download link. */
export const codeAnalysisReportUrl = (artifactId: string) => apiUrl(`${result(artifactId)}/unused-code-and-vulnerability-analysis.csv`)

/** One finding inside a file's group (Part O). endLine: the declaration's last line, for unused code. */
export interface FileFinding {
  line: number
  endLine: number | null
  column: number
  member: string | null
  ruleId: string
  signal: string | null
  severity: string
  message: string
  library: boolean
}
/** A file and its findings. codeLines and unusedLines: its lines of code and, of them, unused; null before 1.2.0, and
 * absent in the Vulnerabilities section. */
export interface CodeFileFindings {
  project: string
  path: string
  codeLines?: number | null
  unusedLines?: number | null
  findings: FileFinding[]
}

export interface UnusedCodeProject {
  path: string
  language: string
  status: 'checked' | 'checked_with_errors' | 'not_checked'
  notCheckedReason: string | null
  compileErrorCount: number
  compileErrors: { id: string; count: number; example: string }[]
  findings: number
  /** Part N and O (1.2.0): public code with no reference, security findings, and the size of the code (null before). */
  publicFindings?: number
  securityFindings?: number
  codeFileCount?: number | null
  codeLineCount?: number | null
  unusedLineCount?: number | null
  securityNotCheckedReason?: string | null
  publicNotCheckedReason?: string | null
  dropped: number
  timedOutFiles: string[]
}
export interface UnusedCodeFinding {
  project: string
  path: string
  line: number
  column: number
  member: string | null
  ruleId: string
  signal: string | null
  message: string
}
export interface UnusedCodeDropped {
  project: string
  path: string
  line: number
  member: string | null
  ruleId: string
  reason: string
  kind: string
  detail: string
}

// ---------- stored results: security (unused-code-and-vulnerability-analysis's security pass) ----------

/** The Code analysis tab's Security section header (38-UNUSED-CODE-AND-VULNERABILITY-ANALYSIS.md Part J): bounded totals. */
export interface SecurityOverview {
  by_signal: CodeCount[]
  by_rule: CodeCount[]
  /** Files with at least one finding: the "Security issue in code" item's occurrences. */
  files: number
  already_reported: number
  /** Dropped as not the issue they name: input written to a control that HTML-encodes it. */
  false_alarms: number
  not_finished: number
  rules: string[]
}
export function getSecurityOverview(artifactId: string) {
  return api.get<SecurityOverview>(`${result(artifactId)}/security`)
}
export const securityFindings = (artifactId: string, signal: string | null) =>
  pages<SecurityFinding>(`${result(artifactId)}/security/findings`, { signal })
export const securityDropped = (artifactId: string) => pages<SecurityDropped>(`${result(artifactId)}/security/dropped`)
export const securityNotFinished = (artifactId: string) => pages<SecurityNotFinished>(`${result(artifactId)}/security/not-finished`)

export type SecurityFinding = UnusedCodeFinding
export interface SecurityDropped {
  project: string
  path: string
  line: number
  member: string | null
  ruleId: string
  reason: 'already_reported' | 'false_alarm'
  detail: string
}
export interface SecurityNotFinished {
  path: string
  reason: string
}

export function getWorkItemTotals(artifactId: string) {
  return api.get<WorkItemTotals>(`${result(artifactId)}/work-items/totals`)
}

/** The work list's totals. `out_of_scope_items`: found work items in projects left out of the conversion's scope. */
export interface WorkItemTotals {
  occurrence_rows: number
  possible_rows: number
  out_of_scope_items?: number
  out_of_scope_projects?: number
  /** Found work items of items the engagement decided are not applicable: kept in the list, marked, never open work. */
  not_applicable_items?: number
}
export const workItems = (artifactId: string, showAll: boolean) => pages(`${result(artifactId)}/work-items`, { show_all: showAll })
export const workItemFiles = (artifactId: string, projectId: string, itemId: string, byFile: boolean) =>
  pages(`${result(artifactId)}/work-items/files`, { project_id: projectId, item_id: itemId, by_file: byFile })

// ---------- Surface ----------

export const getEntryPointSummary = (repositoryId: string) => api.get<EntryPointSummary>(`${repo(repositoryId)}/entry-points/summary`)
export const entryPointProjects = (repositoryId: string, withRequests: boolean) =>
  pages(`${repo(repositoryId)}/entry-points/projects`, { with_requests: withRequests })
export const entryPoints = (repositoryId: string, projectId: string, entryClass: string, kind: string) =>
  pages(`${repo(repositoryId)}/entry-points/list`, { project_id: projectId, entry_class: entryClass, kind })

export const getOutboundSummary = (repositoryId: string) => api.get<OutboundSummary>(`${repo(repositoryId)}/outbound-invocations/summary`)
export const outboundProjects = (repositoryId: string, withInvocations: boolean) =>
  pages(`${repo(repositoryId)}/outbound-invocations/projects`, { with_invocations: withInvocations })
export const outboundInvocations = (repositoryId: string, projectId: string, mechanism: string) =>
  pages(`${repo(repositoryId)}/outbound-invocations/list`, { project_id: projectId, mechanism })

export const getBackendSummary = (repositoryId: string) => api.get<BackendSummary>(`${repo(repositoryId)}/entry-point-backend/summary`)
export const backendApplications = (repositoryId: string) => pages(`${repo(repositoryId)}/entry-point-backend/applications`)
export const backendOperations = (repositoryId: string, projectId: string) =>
  pages(`${repo(repositoryId)}/entry-point-backend/operations`, { project_id: projectId })

export const getSoapSummary = (repositoryId: string) => api.get<SoapSummary>(`${repo(repositoryId)}/soap-compatibility/summary`)
export const soapCalls = (repositoryId: string) => pages(`${repo(repositoryId)}/soap-compatibility/calls`)

export const getCompatibilitySummary = (repositoryId: string) => api.get<CompatibilitySummary>(`${repo(repositoryId)}/compatibility/summary`)
export const linuxCompatibility = (repositoryId: string) => pages<CompatibilityFinding>(`${repo(repositoryId)}/compatibility/linux`)

// ---------- Projects (structure) ----------

export const structureWarnings = (repositoryId: string) => pages(`${repo(repositoryId)}/structure/warnings`)
export const solutionsPage = (repositoryId: string) => pages(`${repo(repositoryId)}/solutions/page`)
export const solutionMembers = (repositoryId: string, solutionId: string) =>
  pages(`${repo(repositoryId)}/solutions/${encodeURIComponent(solutionId)}/members`)
export const projectsPage = (repositoryId: string, standalone?: boolean, techStack?: string) =>
  pages(`${repo(repositoryId)}/projects/page`, { standalone, tech_stack: techStack })
export const stackPackagesPage = (repositoryId: string, techStack: string, needsChange?: boolean) =>
  pages(`${repo(repositoryId)}/stack-packages/page`, { tech_stack: techStack, needs_change: needsChange })
export const artifactsPage = (repositoryId: string) => pages(`${repo(repositoryId)}/artifacts/page`)
/** One tech stack's totals for the repository's summary: projects, package rows and those needing a change. */
export const getStackCounts = (repositoryId: string, techStack: string) =>
  api.get<{ projects: number; packages: number; needs_change: number }>(
    `${repo(repositoryId)}/stack-counts?tech_stack=${encodeURIComponent(techStack)}`,
  )

// ---------- Impact ----------

export const getImpactSummary = (repositoryId: string) => api.get<ImpactSummary>(`${repo(repositoryId)}/impact/summary`)
export const impactFiles = (repositoryId: string, hotspots: boolean) => pages(`${repo(repositoryId)}/impact/files`, { hotspots })
export const impactWorkItems = (repositoryId: string) => pages(`${repo(repositoryId)}/impact/work-items`)
export const impactRuleConflicts = (repositoryId: string) => pages(`${repo(repositoryId)}/impact/rule-conflicts`)
export const impactRuleConflictInstances = (repositoryId: string, ruleKey: string) =>
  pages(`${repo(repositoryId)}/impact/rule-conflicts/instances`, { rule_key: ruleKey })
export const impactWorkItemConflicts = (repositoryId: string) => pages(`${repo(repositoryId)}/impact/work-item-conflicts`)

// ---------- Tests ----------

export const getTestsSummary = (repositoryId: string) => api.get<TestsSummary>(`${repo(repositoryId)}/tests/summary`)
export const testProjects = (repositoryId: string) => pages(`${repo(repositoryId)}/tests/test-projects`)
export const testClasses = (repositoryId: string) => pages(`${repo(repositoryId)}/tests/test-classes`)
export const testCoverageProjects = (repositoryId: string) => pages(`${repo(repositoryId)}/tests/projects`)
export const testSourceFiles = (repositoryId: string, bucket: string | null) => pages(`${repo(repositoryId)}/tests/source-files`, { bucket })

// ---------- Estate ----------

export const registerHosts = (engagementId: string) => pages(`${estate(engagementId)}/register/hosts`)
export const registerUnresolved = (engagementId: string) => pages(`${estate(engagementId)}/register/unresolved`)
export const integrationApplications = (engagementId: string, exposed: 'called' | 'all') =>
  pages(`${estate(engagementId)}/integration/applications`, { exposed })
export const integrationList = (engagementId: string, repositorySlug: string, projectPath: string, which: 'calls' | 'called' | 'uncalled') =>
  pages(`${estate(engagementId)}/integration/lists`, { repository_slug: repositorySlug, project_path: projectPath, which })
export const estatePackages = (engagementId: string, driftOnly: boolean) => pages(`${estate(engagementId)}/packages`, { drift_only: driftOnly })
export const estateDependencies = (engagementId: string, which: 'shared-libraries' | 'cycles' | 'cross-repository' | 'origin-reconciliations') =>
  pages(`${estate(engagementId)}/dependencies/${which}`)
export function getContextMap(engagementId: string) {
  return api.get<ContextMapArtifact>(`${estate(engagementId)}/context-map`)
}
export const soapHosts = (engagementId: string) => pages(`${estate(engagementId)}/soap/hosts`)
export const soapCallers = (engagementId: string, host: string) => pages(`${estate(engagementId)}/soap/callers`, { host })
export function locateSoapCall(engagementId: string, invocationId: string) {
  return api.get<{ host: SoapBackendHost | null; position: number | null }>(
    `${estate(engagementId)}/soap/locate?${new URLSearchParams({ invocation_id: invocationId })}`,
  )
}

// ---------- Baseline verification (build and test of another tech stack's projects) ----------

export const baselineProjects = (artifactId: string) => pages(`/api/results/${encodeURIComponent(artifactId)}/baseline-verification/projects`)
