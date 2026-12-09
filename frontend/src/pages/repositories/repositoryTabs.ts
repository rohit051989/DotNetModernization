/**
 * The repository page's tabs, in groups (04-FRONTEND-SPEC.md "Repository page"). Only the selected tab's content is
 * shown; each tab has its own address, /repositories/<id>/<tab>, so a refresh stays on it, Back and Forward move between
 * tabs, and a link can open a repository on a tab.
 */

export const TABS = [
  { slug: 'overview', label: 'Overview', group: 'overview' },
  { slug: 'surface', label: 'Surface', group: 'discovery' },
  { slug: 'compatibility', label: 'Compatibility', group: 'discovery' },
  { slug: 'projects', label: 'Projects & fingerprint', group: 'discovery' },
  { slug: 'dependencies', label: 'Dependencies', group: 'discovery' },
  { slug: 'unused-code-and-vulnerability-analysis', label: 'Unused code & vulnerabilities', group: 'discovery' },
  { slug: 'dependency-graph', label: 'Dependency graph', group: 'discovery' },
  { slug: 'impact', label: 'Impact', group: 'discovery' },
  { slug: 'tests', label: 'Tests', group: 'discovery' },
  { slug: 'scope', label: 'Scope', group: 'modernization' },
  { slug: 'work-list', label: 'Work list', group: 'modernization' },
  { slug: 'conversion', label: 'Conversion', group: 'modernization' },
  { slug: 'executions', label: 'Executions', group: 'activity' },
  { slug: 'details', label: 'Details', group: 'activity' },
] as const

export type TabSlug = (typeof TABS)[number]['slug']

/** The discovery steps whose results each tab shows. A tab whose step did not complete in a failed run shows an
 * earlier run's results, and says so. */
export const TAB_STEPS: Partial<Record<TabSlug, string[]>> = {
  surface: ['entry-point-inventory', 'outbound-invocation-inventory', 'path-classification'],
  compatibility: ['entry-point-inventory', 'outbound-invocation-inventory'],
  projects: ['solution-discovery', 'application-fingerprinting'],
  dependencies: ['dependency-assessment'],
  'dependency-graph': ['dependency-hierarchy'],
  impact: ['impact-analysis'],
  tests: ['test-coverage-assessment'],
  scope: ['solution-discovery', 'item-detection'],
  'work-list': ['item-detection'],
  conversion: ['conversion-preparation'],
}

/** A count that says what it counts: "1 project", "12 projects". Every count on a tab label or a section bar is one. */
export function counted(n: number, noun: string, nouns = `${noun}s`): string {
  return `${n} ${n === 1 ? noun : nouns}`
}

export const GROUPS = [
  { key: 'overview', label: 'Overview' },
  { key: 'discovery', label: 'Discovery' },
  { key: 'modernization', label: 'Modernization' },
  { key: 'activity', label: 'Activity' },
] as const

export type GroupKey = (typeof GROUPS)[number]['key']

export const DEFAULT_TAB: TabSlug = 'overview'

export function isTab(value: string | null | undefined): value is TabSlug {
  return TABS.some((t) => t.slug === value)
}

export function groupOf(tab: TabSlug): GroupKey {
  return TABS.find((t) => t.slug === tab)!.group
}

export function tabsOf(group: GroupKey, hidden: readonly TabSlug[] = []): (typeof TABS)[number][] {
  return TABS.filter((t) => t.group === group && !hidden.includes(t.slug))
}

/** The tech stack ids the repository pages know by name. */
export const DOTNET_STACK = 'dotnet'
export const NPM_STACK = 'npm'

/** How a tech stack id is shown, everywhere on the repository pages. A stack with no entry is shown by its id. */
export const STACK_LABELS: Record<string, string> = { [DOTNET_STACK]: '.NET', [NPM_STACK]: 'React / npm' }

export function stackLabel(stack: string): string {
  return STACK_LABELS[stack] ?? stack
}

/** Whether a repository has a tech stack other than .NET. A repository with no recorded stacks is a legacy one, which
 * is .NET. */
export function hasOtherStack(techStacks: readonly string[] | null | undefined): boolean {
  return !!techStacks?.some((stack) => stack !== DOTNET_STACK)
}

/** The stacks to label a repository with: none for a .NET-only repository, so nothing changes while only .NET is used. */
export function stackLabelsOf(techStacks: readonly string[] | null | undefined): string[] {
  return techStacks && hasOtherStack(techStacks) ? techStacks.map(stackLabel) : []
}

/** A repository is of one tech stack (for now). It is a React repository when its recorded stacks name npm and not .NET;
 * a repository with no recorded stacks is a legacy one, which is .NET. */
export function isReactRepository(techStacks: readonly string[] | null | undefined): boolean {
  return !!techStacks?.includes(NPM_STACK) && !techStacks.includes(DOTNET_STACK)
}

/** The tabs a React repository does not have: what they show exists for .NET only (SOAP and
 * Linux compatibility; the unused code and vulnerability analysis reads C# and VB.NET only). Scope, Tests and Impact apply to a React repository too: its projects are its package.json files. */
export const REACT_HIDDEN_TABS: readonly TabSlug[] = ['compatibility', 'unused-code-and-vulnerability-analysis']

/** The sections the page used to jump to (release 6 and earlier, `#repo-…`), and the tab each now is. A link to an old
 * section opens its tab. */
export const LEGACY_SECTIONS: Record<string, TabSlug> = {
  'repo-overview': 'overview',
  'repo-surface': 'surface',
  'repo-hierarchy': 'dependency-graph',
  'repo-structure': 'projects',
  'repo-dependencies': 'dependencies',
  'repo-worklist': 'work-list',
  'repo-tests': 'tests',
  'repo-impact': 'impact',
  'repo-conversion': 'conversion',
  'repo-executions': 'executions',
  'repo-details': 'details',
}

/** The tab an old `#repo-…` anchor (or a Surface section's own anchor) points at, or null. */
export function tabForLegacyHash(hash: string): TabSlug | null {
  const id = hash.replace(/^#/, '')
  if (LEGACY_SECTIONS[id]) return LEGACY_SECTIONS[id]
  if (id.startsWith('surface:') || id.startsWith('surface-')) return 'surface'
  return null
}

// ---------- remembered in this browser ----------

function storage(kind: 'local' | 'session'): Storage | null {
  try {
    return kind === 'local' ? window.localStorage : window.sessionStorage
  } catch {
    return null
  }
}

/** Each repository's last tab, across visits. */
export function rememberedTab(repositoryId: string): TabSlug | null {
  const value = storage('local')?.getItem(`repo-tab:${repositoryId}`)
  if (isTab(value)) return value
  return value && RENAMED_TABS[value] ? RENAMED_TABS[value] : null
}

export function rememberTab(repositoryId: string, tab: TabSlug): void {
  try {
    storage('local')?.setItem(`repo-tab:${repositoryId}`, tab)
  } catch {
    // Not remembered: the next visit opens on Overview.
  }
}

/** Each tab's scroll position, for this browser tab's session. */
export function rememberedScroll(repositoryId: string, tab: TabSlug): number {
  return Number(storage('session')?.getItem(`repo-scroll:${repositoryId}:${tab}`) ?? 0) || 0
}

export function rememberScroll(repositoryId: string, tab: TabSlug, top: number): void {
  try {
    storage('session')?.setItem(`repo-scroll:${repositoryId}:${tab}`, String(Math.round(top)))
  } catch {
    // Not remembered.
  }
}

/** The tab to open: the one the address names; else an old section anchor's; else the repository's last tab; else Overview. */
/** Tabs that were renamed, by their old address, and the tab each now is: a link or bookmark to the old address opens
 * the new tab (38-UNUSED-CODE-AND-VULNERABILITY-ANALYSIS.md Part J). */
export const RENAMED_TABS: Record<string, TabSlug> = {
  'unused-code': 'unused-code-and-vulnerability-analysis',
  // Named after the step, which was renamed in 17-LIFECYCLE-STEPS.md v2.7.
  'code-analysis': 'unused-code-and-vulnerability-analysis',
}

export function initialTab(repositoryId: string, pathTab: string | null, hash: string): TabSlug {
  if (isTab(pathTab)) return pathTab
  if (pathTab && RENAMED_TABS[pathTab]) return RENAMED_TABS[pathTab]
  return tabForLegacyHash(hash) ?? rememberedTab(repositoryId) ?? DEFAULT_TAB
}
