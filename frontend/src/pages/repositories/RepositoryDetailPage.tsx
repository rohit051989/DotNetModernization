import { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react'
import { deleteRepositoryHard, getRepositoryDeletionPlan } from '../../api/deletion'
import { HardDeleteDialog } from '../../components/HardDeleteDialog'
import {
  getRepository,
  listRepositoryExecutions,
  rescanRepository,
  restoreRepository,
  updateRepository,
  verifyRepositoryPath,
} from '../../api/repositories'
import type { Criticality, HostingOs, RepositoryDetail, RetirementStatus } from '../../types/repositories'
import { HOSTING_LABEL, showsLinux } from './hosting'
import type { JobExecution } from '../../types/workflow'
import { ApiError } from '../../api/client'
import { CollapsibleSection, SectionGroup } from '../../components/CollapsibleSection'
import { EmptyState } from '../../components/EmptyState'
import { LimitedList } from '../../components/LimitedList'
import { Field, inputClass } from '../../components/FormField'
import { TagInput } from '../../components/TagInput'
import { useToast } from '../../components/Toast'
import { CriticalityBadge, CloneUrlVerificationBadge, IngestStatusBadge, RetirementBadge } from '../../components/RepositoryBadges'
import { BatchStatusBadge, ExitStatusBadge } from '../../components/WorkflowBadges'
import { formatBytes } from '../workflow/artifacts/renderers'
import { StackPackagesView } from './StackPackagesView'
import { StoredDependenciesView, StoredFingerprintView, StoredWorkListView } from './StoredResultViews'
import { unusedCounts } from './codeAnalysisCounts'
import { UnusedCodeView } from './UnusedCodeView'
import { SecurityView } from './SecurityView'
import { RepositoryFiles, useAskForClone } from './SourceLink'
import { num, obj } from '../workflow/artifacts/adapters'
import { RepositoryScopeSection } from './RepositoryScopeSection'
import { RepositoryStructureSection } from './RepositoryStructureSection'
import { RepositoryCompatibilityPanel } from './RepositoryCompatibilityPanel'
import { RepositorySurfaceSection } from './RepositorySurfaceSection'
import { RepositoryImpactSection } from './RepositoryImpactSection'
import { RepositoryTestsSection } from './RepositoryTestsSection'
import { ConversionsPanel } from './ConversionsPanel'
import { ModePicker } from './ConversionModeChoice'
import { preselected, useConversionModes } from './conversionModes'
import { ConfirmDialog } from '../../components/ConfirmDialog'
import { ToolchainNotice } from './ToolchainNotice'
import { StackToolchainNotice } from './StackToolchainNotice'
import { StackBaselinePanel } from './StackBaselinePanel'
import { getToolchain } from '../../api/toolchain'
import type { Toolchain } from '../../types/toolchain'
import { RepositoryOwner } from './RepositoryOwner'
import { ADMIN_ONLY, useIsAdmin } from '../../auth/AuthContext'
import { StructureSection } from './structure/StructureSection'
import { useLatestArtifacts, type LatestArtifact } from './useLatestArtifacts'
import { FailedScanBanner, OlderResultsNotice, WaitingScanBanner } from './FailedScanNotice'
import { RepositoryOverview } from './RepositoryOverview'
import { useRepositorySummary } from './useRepositorySummary'
import { workItemFigures, workItemsLine } from './workItemFigures'
import { parseRepositoryRoute, setRepositoryTabRoute } from '../../routing'
import { usePolling } from '../../hooks/usePolling'
import {
  GROUPS,
  REACT_HIDDEN_TABS,
  TABS,
  counted,
  groupOf,
  initialTab,
  NPM_STACK,
  isReactRepository,
  stackLabel,
  stackLabelsOf,
  rememberScroll,
  rememberTab,
  rememberedScroll,
  tabsOf,
  type GroupKey,
  type TabSlug,
} from './repositoryTabs'

// A React repository's header notice of this machine's Node and npm, and its "Build and test" run (baseline-verification).
// Off for now: the application is taken as already tested. The job and its API stay; set this to true to show them again.
const SHOW_REACT_BASELINE = false

interface RepositoryDetailPageProps {
  repositoryId: string
  refreshToken: number
  onBack: () => void
  onChanged: () => void
  onDeleted: () => void
  onNavigateToExecution: (executionId: string) => void
  /** Opens a SOAP call's row in the Estate tab's SOAP compatibility report. */
  onOpenEstateSoap?: (invocationId: string) => void
}

function formatRelative(iso: string | null): string {
  if (!iso) return 'never'
  const minutes = Math.round((Date.now() - new Date(iso).getTime()) / 60_000)
  if (minutes < 1) return 'just now'
  if (minutes < 60) return `${minutes}m ago`
  const hours = Math.round(minutes / 60)
  if (hours < 24) return `${hours}h ago`
  return `${Math.round(hours / 24)}d ago`
}

function Tile({ label, value, hint, tone }: { label: string; value: React.ReactNode; hint?: string; tone?: 'red' | 'amber' }) {
  const style = tone === 'red' ? 'border-red-200 bg-red-50' : tone === 'amber' ? 'border-amber-200 bg-amber-50' : 'border-neutral-200 bg-white'
  return (
    <div className={`min-w-0 rounded border px-3 py-2 ${style}`} title={hint}>
      <p className="truncate text-[11px] font-medium uppercase tracking-wide text-neutral-400">{label}</p>
      <p className="truncate text-lg font-semibold text-neutral-900">{value}</p>
    </div>
  )
}

/** Where a section drawn from an artifact came from. */
function Provenance({ artifact, onNavigateToExecution }: { artifact: LatestArtifact; onNavigateToExecution: (id: string) => void }) {
  return (
    <p className="text-[11px] text-neutral-400">
      From the scan of {new Date(artifact.createdAt).toLocaleString()} ·{' '}
      <button type="button" onClick={() => onNavigateToExecution(artifact.executionId)} className="text-violet-600 hover:underline">
        view execution
      </button>
    </p>
  )
}

/** A repository's own page — full width, opened in place of the list (like an execution). A slim header and two rows of
 * tabs in groups; only the selected tab is shown, each at its own address (release 7; 04-FRONTEND-SPEC.md). */
export function RepositoryDetailPage({
  repositoryId,
  refreshToken,
  onBack,
  onChanged,
  onDeleted,
  onNavigateToExecution,
  onOpenEstateSoap,
}: RepositoryDetailPageProps) {
  const { showToast } = useToast()
  const [repo, setRepo] = useState<RepositoryDetail | null>(null)
  const isAdmin = useIsAdmin()
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [editing, setEditing] = useState(false)
  const [showDeleteConfirm, setShowDeleteConfirm] = useState(false)
  const [busy, setBusy] = useState(false)
  // With several conversion modes configured, a rescan asks which, offering the repository's last choice first.
  const [rescanMode, setRescanMode] = useState<string | null>(null)
  const [askingRescan, setAskingRescan] = useState(false)

  const [localRefresh, setLocalRefresh] = useState(0)
  // The newest stored result of each kind, without its lists: each view asks for its own, a page at a time.
  const { artifacts, results } = useLatestArtifacts(repositoryId, refreshToken + localRefresh)
  const modes = useConversionModes(repositoryId, refreshToken + localRefresh)

  useEffect(() => {
    let cancelled = false
    setLoading(true)
    setError(null)
    getRepository(repositoryId)
      .then((result) => {
        if (!cancelled) setRepo(result)
      })
      .catch(() => {
        if (!cancelled) setError('Could not load this repository.')
      })
      .finally(() => {
        if (!cancelled) setLoading(false)
      })
    return () => {
      cancelled = true
    }
  }, [repositoryId, refreshToken, localRefresh])

  function refreshLocal() {
    setLocalRefresh((token) => token + 1)
  }

  // While git clones or fetches, only reload the repository until its status changes.
  const cloning = repo?.ingest_status === 'cloning'
  const currentRepository = useRef(repositoryId)
  currentRepository.current = repositoryId
  usePolling(async () => {
    try {
      const result = await getRepository(repositoryId)
      if (currentRepository.current !== repositoryId) return
      setRepo(result)
      setError(null)
      if (result.ingest_status !== 'cloning') refreshLocal()
    } catch {
      if (currentRepository.current === repositoryId) setError('Could not load this repository.')
    }
  }, 3000, cloning)

  function askRescan() {
    if (!modes?.asks) {
      void handleRescan(null)
      return
    }
    setRescanMode(preselected(modes))
    setAskingRescan(true)
  }

  async function handleRescan(mode: string | null) {
    setAskingRescan(false)
    setBusy(true)
    try {
      await rescanRepository(repositoryId, mode)
      showToast('success', 'Rescan launched.')
      refreshLocal()
      onChanged()
    } catch (err) {
      // A rescan scans the person's own clone on this machine: without one recorded, the server says how to record it.
      showToast('error', err instanceof ApiError ? err.message : 'Could not launch a rescan.')
    } finally {
      setBusy(false)
    }
  }

  async function handleVerifyPath() {
    setBusy(true)
    try {
      const result = await verifyRepositoryPath(repositoryId)
      showToast(result.exists ? 'success' : 'error', result.exists ? 'Path confirmed.' : 'Path is missing.')
      refreshLocal()
    } catch {
      showToast('error', 'Could not verify the path.')
    } finally {
      setBusy(false)
    }
  }

  const loadDeletionPlan = useCallback(() => getRepositoryDeletionPlan(repositoryId), [repositoryId])

  async function handleRestore() {
    setBusy(true)
    try {
      await restoreRepository(repositoryId)
      showToast('success', 'Repository restored.')
      refreshLocal()
      onChanged()
    } catch {
      showToast('error', 'Could not restore this repository.')
    } finally {
      setBusy(false)
    }
  }

  // ---------- tabs (release 7): only the selected tab is shown; each has its own address ----------

  const [tab, setTab] = useState<TabSlug>(() => {
    const route = parseRepositoryRoute()
    return initialTab(repositoryId, route?.repositoryId === repositoryId ? route.tab : null, window.location.hash)
  })
  // A tab's content is loaded the first time its tab is opened, and kept (hidden) after that.
  const [visited, setVisited] = useState<ReadonlySet<TabSlug>>(() => new Set([tab]))
  const rootRef = useRef<HTMLDivElement>(null)
  const tabRef = useRef(tab)
  tabRef.current = tab
  // Each group's last tab, so choosing a group reopens it.
  const lastInGroup = useRef<Partial<Record<GroupKey, TabSlug>>>({ [groupOf(tab)]: tab })

  const scroller = useCallback((): HTMLElement | null => {
    for (let node = rootRef.current?.parentElement ?? null; node; node = node.parentElement) {
      const overflow = getComputedStyle(node).overflowY
      if (overflow === 'auto' || overflow === 'scroll') return node
    }
    return (document.scrollingElement as HTMLElement | null) ?? null
  }, [])

  // The Scope tab's draft: leaving the tab with unsaved changes asks first, and discards them when confirmed.
  const scopeDirty = useRef(false)
  const [scopeDiscards, setScopeDiscards] = useState(0)
  const setScopeDirty = useCallback((dirty: boolean) => {
    scopeDirty.current = dirty
  }, [])
  const mayLeaveScope = useCallback((): boolean => {
    if (!scopeDirty.current) return true
    if (!window.confirm('The scope has unsaved changes. Leave the Scope tab and discard them?')) return false
    scopeDirty.current = false
    setScopeDiscards((n) => n + 1)
    return true
  }, [])
  useEffect(() => {
    const onBeforeUnload = (event: BeforeUnloadEvent) => {
      if (scopeDirty.current) event.preventDefault()
    }
    window.addEventListener('beforeunload', onBeforeUnload)
    return () => window.removeEventListener('beforeunload', onBeforeUnload)
  }, [])

  const show = useCallback(
    (next: TabSlug, push: boolean) => {
      if (tabRef.current === 'scope' && next !== 'scope' && !mayLeaveScope()) {
        if (!push) setRepositoryTabRoute(repositoryId, 'scope', false)   // Back or Forward: stay, and say so in the address
        return
      }
      const element = scroller()
      if (element) rememberScroll(repositoryId, tabRef.current, element.scrollTop)
      setTab(next)
      lastInGroup.current[groupOf(next)] = next
      setVisited((current) => (current.has(next) ? current : new Set([...current, next])))
      rememberTab(repositoryId, next)
      if (push) setRepositoryTabRoute(repositoryId, next, false)
    },
    [repositoryId, scroller, mayLeaveScope],
  )

  // The address names the tab shown: a bare /repositories/<id>, or an old #repo-… link, is replaced, not added to.
  useEffect(() => {
    setRepositoryTabRoute(repositoryId, tabRef.current, true)
    rememberTab(repositoryId, tabRef.current)
  }, [repositoryId])

  // Back and Forward move between tabs.
  useEffect(() => {
    function onPopState() {
      const route = parseRepositoryRoute()
      if (route?.repositoryId !== repositoryId) return
      const next = initialTab(repositoryId, route.tab, window.location.hash)
      if (next !== tabRef.current) show(next, false)
      if (!route.tab) setRepositoryTabRoute(repositoryId, next, true)
    }
    window.addEventListener('popstate', onPopState)
    return () => window.removeEventListener('popstate', onPopState)
  }, [repositoryId, show])

  // Each tab's scroll position: restored when the tab is shown, kept as it scrolls.
  useLayoutEffect(() => {
    const element = scroller()
    if (element) element.scrollTop = rememberedScroll(repositoryId, tab)
  }, [repositoryId, tab, scroller, loading])
  useEffect(() => {
    const element = scroller()
    if (!element) return
    let frame = 0
    const onScroll = () => {
      cancelAnimationFrame(frame)
      frame = requestAnimationFrame(() => rememberScroll(repositoryId, tabRef.current, element.scrollTop))
    }
    element.addEventListener('scroll', onScroll, { passive: true })
    return () => {
      cancelAnimationFrame(frame)
      element.removeEventListener('scroll', onScroll)
    }
  }, [repositoryId, scroller, loading])

  // Whether the repository moves from Windows to Linux hosting: only then is there a Linux list to show or count.
  const linuxApplies = repo ? showsLinux(repo) : true
  // A repository is of one tech stack: a React repository has no .NET-only tab (compatibility, impact, scope), and none
  // of the .NET figures.
  // Undefined until the repository has loaded, so nothing is read for the wrong stack first.
  const reactOrUnknown = repo ? isReactRepository(repo.tech_stacks) : undefined
  const react = reactOrUnknown === true
  const hiddenTabs = react ? REACT_HIDDEN_TABS : []
  const summary = useRepositorySummary(repositoryId, artifacts, refreshToken + localRefresh, linuxApplies, reactOrUnknown)
  useEffect(() => {
    // A link, a remembered tab or Back that names a tab this repository does not have opens Overview instead.
    if (react && REACT_HIDDEN_TABS.includes(tabRef.current)) {
      show('overview', false)
      setRepositoryTabRoute(repositoryId, 'overview', true)
    }
  }, [react, repositoryId, show])

  // Whether the repository's machine can build and test its baseline (Part P): in the header when it cannot, and
  // beside "Start the next conversion".
  // The .NET SDK and runtimes only: not read for a React repository, nor before the repository's stack is known.
  const [toolchain, setToolchain] = useState<Toolchain | null>(null)
  useEffect(() => {
    if (reactOrUnknown !== false) return
    let live = true
    getToolchain(repositoryId)
      .then((found) => live && setToolchain(found))
      .catch(() => live && setToolchain(null))
    return () => {
      live = false
    }
  }, [repositoryId, refreshToken, localRefresh, reactOrUnknown])

  // The sticky header's height, as --repo-header, so a tab's own sticky bar (Surface's) sits just below it.
  const headerRef = useRef<HTMLDivElement>(null)
  useEffect(() => {
    const header = headerRef.current
    const root = rootRef.current
    if (!header || !root || typeof ResizeObserver === 'undefined') return
    const observer = new ResizeObserver(() => root.style.setProperty('--repo-header', `${header.offsetHeight}px`))
    observer.observe(header)
    return () => observer.disconnect()
  }, [loading])

  const back = (
    <button type="button" onClick={() => (tabRef.current !== 'scope' || mayLeaveScope()) && onBack()} className="text-sm text-violet-600 hover:underline">
      ← Back to repositories
    </button>
  )

  if (loading && !repo) return <div className="p-6 text-sm text-neutral-400">Loading…</div>
  if (error || !repo) {
    return (
      <div className="space-y-4 p-6">
        {back}
        <EmptyState title="Could not load repository" description={error ?? undefined} />
      </div>
    )
  }

  // Summary tiles: the repository row, plus the newest artifact of each kind.
  const structure = obj(artifacts['solution-project-inventory']?.data.summary)
  const inbound = obj(artifacts['entry-point-inventory']?.data.summary)
  const outbound = obj(artifacts['outbound-invocation-inventory']?.data.summary)
  const verdicts = obj(outbound.countByVerdict)
  const work = obj(artifacts['item-occurrences']?.data.summary)
  const workFigures = workItemFigures(work)
  const dependencies = artifacts['dependency-assessment']
  const dependencySummary = obj(dependencies?.data.summary)
  const dependencyOutcomes = obj(dependencySummary.countByOutcome)
  const codeAnalysis = artifacts['unused-code-and-vulnerability-analysis']
  const codeAnalysisSummary = obj(codeAnalysis?.data.summary)
  const codeAnalysisOn = obj(codeAnalysis?.data.passes).unusedCode !== false
  const unused = unusedCounts(codeAnalysisSummary)
  const securityRan = obj(codeAnalysis?.data.passes).security === true
  const securityFindings = num(codeAnalysisSummary.securityFindingCount)
  const dash = <span className="text-neutral-300">—</span>
  const topLanguage = repo.primary_languages?.[0]

  const fingerprint = artifacts['application-fingerprint']
  const occurrences = artifacts['item-occurrences']
  const fingerprintSummary = obj(fingerprint?.data.summary)

  // Tab labels carry a state, or a count that says what it counts: "Work list · 28 work items", "Conversion · ready".
  // A tab whose content counts several things (Surface, Compatibility) has no count on its label; Surface's section bar and
  // Compatibility's inner tabs have one per section.
  const badge: Partial<Record<TabSlug, string>> = {
    projects: summary.projects !== undefined ? counted(summary.projects, 'project') : undefined,
    dependencies: summary.dependenciesNeedingChange ? `${summary.dependenciesNeedingChange.value} packages to change` : undefined,
    'unused-code-and-vulnerability-analysis':
      codeAnalysis && codeAnalysisOn
        ? securityRan
          ? `${unused.findings} unused · ${securityFindings} vulnerabilit${securityFindings === 1 ? 'y' : 'ies'}`
          : counted(unused.findings, 'unused finding')
        : undefined,
    'work-list': summary.workItems ? counted(Number(summary.workItems.value), 'work item') : undefined,
    conversion: summary.conversion && !summary.conversion.loading ? String(summary.conversion.value) : undefined,
    executions: summary.executions !== undefined ? counted(summary.executions, 'run') : undefined,
    scope: summary.scope && summary.scope.excluded > 0 ? `${counted(summary.scope.excluded, 'project')} excluded` : undefined,
  }
  const group = groupOf(tab)

  const content: Record<TabSlug, () => React.ReactNode> = {
    overview: () => (
      <RepositoryOverview
        repo={repo}
        summary={summary}
        tiles={
          <div className="grid grid-cols-2 gap-2 sm:grid-cols-3 xl:grid-cols-9">
            <Tile label="Size" value={repo.size_bytes !== null ? formatBytes(repo.size_bytes) : dash} />
            <Tile label="Files" value={repo.file_count ?? dash} />
            <Tile label="Main language" value={topLanguage ? `${topLanguage.language} ${topLanguage.percentage}%` : dash} />
            {stackLabelsOf(repo.tech_stacks).length > 0 && (
              <Tile label="Tech stacks" value={stackLabelsOf(repo.tech_stacks).join(', ')} />
            )}
            <Tile
              label="Projects"
              value={react ? (summary.projects ?? dash) : artifacts['solution-project-inventory'] ? num(structure.project_file_count) : dash}
            />
            {react && <Tile label="Packages to change" value={summary.dependenciesNeedingChange?.value ?? dash} tone={num(summary.dependenciesNeedingChange?.value) > 0 ? 'amber' : undefined} hint="npm packages whose assessment says upgrade, replace or deprecated" />}
            {!react && (
              <>
                <Tile
                  label="Request entry points"
                  value={artifacts['entry-point-inventory'] ? num(inbound.requestEntryPointCount) : dash}
                  hint="Inbound: what can call this repository"
                />
                <Tile
                  label="Linux incompatible"
                  value={artifacts['outbound-invocation-inventory'] ? num(verdicts.incompatible) : dash}
                  tone={num(verdicts.incompatible) > 0 ? 'red' : undefined}
                  hint="Outbound invocations whose Linux verdict is incompatible"
                />
                <Tile
                  label="Version drift"
                  value={dependencies ? num(dependencySummary.versionDriftCount) : dash}
                  tone={num(dependencySummary.versionDriftCount) > 0 ? 'amber' : undefined}
                  hint="Packages referenced at more than one version across projects (dependency-assessment): consolidate before upgrading"
                />
              </>
            )}
            <Tile
              label="Item findings"
              value={occurrences ? num(work.found) - num(work.possible_only_found) : dash}
              hint="Catalog items found by item-detection, counted once per project (the repository list counts each item once). Findings resting only on ambiguous evidence (possible) are not counted."
            />
            <Tile label="Last scanned" value={formatRelative(repo.last_scanned_at)} />
          </div>
        }
        onOpenTab={(next) => show(next, true)}
        react={react}
      />
    ),
    surface: () => (
      <Panel
        summary={
          // A React repository's calls are written by its stack's hook, not the step's artifact (which finds no .NET
          // project there): the Outbound section counts them itself.
          react
            ? undefined
            : artifacts['entry-point-inventory'] || artifacts['outbound-invocation-inventory']
              ? `${num(inbound.requestEntryPointCount)} request entry points · ${num(outbound.invocationCount) - num(outbound.unusedCount)} outbound invocations${num(verdicts.incompatible) > 0 ? ` · ${num(verdicts.incompatible)} incompatible` : ''}`
              : 'inbound and outbound'
        }
        bare
      >
        <RepositorySurfaceSection repositoryId={repo.id} localPath={repo.local_path} refreshToken={localRefresh} outboundOnly={react} />
      </Panel>
    ),
    compatibility: () => (
      <Panel summary={linuxApplies ? 'SOAP and Linux compatibility for the modern stack on Linux' : 'SOAP compatibility for the modern stack'} bare>
        <RepositoryCompatibilityPanel
          repositoryId={repo.id}
          localPath={repo.local_path}
          refreshToken={localRefresh}
          showLinux={linuxApplies}
          onOpenEstateSoap={onOpenEstateSoap}
        />
      </Panel>
    ),
    projects: () => (
      <Panel
        summary={
          react
            ? summary.projects !== undefined
              ? counted(summary.projects, 'project')
              : undefined
            : artifacts['solution-project-inventory']
              ? `${num(structure.solution_count)} solution(s) · ${num(structure.project_file_count)} project(s)${fingerprint ? ` · ${num(fingerprintSummary.totalSignals)} signals` : ''}`
              : undefined
        }
      >
        <div className="grid gap-6 xl:grid-cols-2">
          <div className="min-w-0">
            <RepositoryStructureSection repositoryId={repo.id} refreshToken={localRefresh} react={react} />
          </div>
          <div className="min-w-0 space-y-2">
            <h3 className="text-sm font-semibold text-neutral-900">Fingerprint</h3>
            {fingerprint ? (
              <>
                <Provenance artifact={fingerprint} onNavigateToExecution={onNavigateToExecution} />
                <StoredFingerprintView artifactId={fingerprint.artifactId} head={fingerprint.data} localPath={repo.local_path} />
              </>
            ) : (
              <p className="text-sm text-neutral-400">Application fingerprinting (application-fingerprinting) hasn't run for this repository yet.</p>
            )}
          </div>
        </div>
      </Panel>
    ),
    dependencies: () => (
      <Panel
        summary={
          react
            ? summary.dependenciesNeedingChange
              ? `${summary.dependenciesNeedingChange.value} packages to change ${summary.dependenciesNeedingChange.detail ?? ''}`.trim()
              : undefined
            : dependencies
            ? `${num(dependencySummary.packageCount)} package references · ${num(dependencyOutcomes.no_compatible_version)} no compatible version · ${num(dependencyOutcomes.upgrade_breaking)} breaking · ${num(dependencySummary.vulnerableCount)} vulnerable · ${num(dependencySummary.versionDriftCount)} version drift`
            : undefined
        }
      >
        {react ? null : dependencies ? (
          <div className="space-y-2">
            <Provenance artifact={dependencies} onNavigateToExecution={onNavigateToExecution} />
            <StoredDependenciesView artifactId={dependencies.artifactId} head={dependencies.data} localPath={repo.local_path} />
          </div>
        ) : (
          <p className="text-sm text-neutral-400">Dependency assessment (dependency-assessment) hasn't run for this repository yet.</p>
        )}
        {react && (
          <div className="mt-4">
            <StackPackagesView repositoryId={repo.id} stack={NPM_STACK} label={stackLabel(NPM_STACK)} refreshToken={localRefresh} />
          </div>
        )}
      </Panel>
    ),
    'unused-code-and-vulnerability-analysis': () => (
      <Panel
        summary={
          codeAnalysis
            ? `${num(codeAnalysisSummary.projectCount)} projects analysed · ${num(codeAnalysisSummary.notCheckedCount)} not checked · ${unused.findings} unused code findings` +
              (securityRan ? ` · ${securityFindings} vulnerabilities` : '')
            : undefined
        }
      >
        {codeAnalysis ? (
          <div className="space-y-3">
            <Provenance artifact={codeAnalysis} onNavigateToExecution={onNavigateToExecution} />
            {/* Side by side where the page is wide enough, as Surface's Inbound and Outbound (38-UNUSED-CODE-AND-VULNERABILITY-ANALYSIS.md Part O). */}
            <SectionGroup label="Unused code and vulnerabilities sections" barClassName="top-[var(--repo-header,0px)]"
              order={[`unused-code-and-vulnerability-analysis:${repo.id}:unused`, `unused-code-and-vulnerability-analysis:${repo.id}:vulnerabilities`]}>
              <div className="grid items-start gap-4 xl:grid-cols-2">
                <div className="min-w-0">
                  <CollapsibleSection
                    id={`unused-code-and-vulnerability-analysis:${repo.id}:unused`}
                    title="Unused code"
                    count={codeAnalysisOn ? counted(unused.findings, 'finding') : undefined}
                    summary="Code nothing in the repository uses"
                    persist="browser"
                    variant="nested"
                  >
                    <UnusedCodeView artifactId={codeAnalysis.artifactId} head={codeAnalysis.data} localPath={repo.local_path} />
                  </CollapsibleSection>
                </div>
                <div className="min-w-0">
                  <CollapsibleSection
                    id={`unused-code-and-vulnerability-analysis:${repo.id}:vulnerabilities`}
                    title="Vulnerabilities"
                    count={securityRan ? counted(securityFindings, 'finding') : undefined}
                    summary="Security issues no other platform item reports"
                    persist="browser"
                    variant="nested"
                  >
                    <SecurityView artifactId={codeAnalysis.artifactId} head={codeAnalysis.data} localPath={repo.local_path} />
                  </CollapsibleSection>
                </div>
              </div>
            </SectionGroup>
          </div>
        ) : (
          <p className="text-sm text-neutral-400">
            Unused code & vulnerability analysis (unused-code-and-vulnerability-analysis) hasn't run for this repository yet: rescan it to see its unused code and vulnerabilities.
          </p>
        )}
      </Panel>
    ),
    'dependency-graph': () => (
      <Panel summary={react ? 'projects and packages, from the roots down' : 'projects, packages and assembly references, from the roots down'}>
        <StructureSection repositoryId={repo.id} localPath={repo.local_path} refreshToken={localRefresh} assessmentId={dependencies?.artifactId ?? null} />
      </Panel>
    ),
    impact: () => (
      <Panel>
        <RepositoryImpactSection repositoryId={repo.id} localPath={repo.local_path} refreshToken={localRefresh} react={react} />
      </Panel>
    ),
    tests: () => (
      <Panel>
        <RepositoryTestsSection repositoryId={repo.id} localPath={repo.local_path} refreshToken={localRefresh} react={react} />
      </Panel>
    ),
    scope: () => (
      <Panel>
        <RepositoryScopeSection
          repositoryId={repo.id}
          refreshToken={localRefresh}
          refusal={refusal}
          onDirtyChange={setScopeDirty}
          discardToken={scopeDiscards}
          onSaved={refreshLocal}
        />
      </Panel>
    ),
    'work-list': () => (
      <Panel
        summary={
          occurrences
            ? `${workItemsLine(workFigures.workItems, workFigures.possible)} · ${num(work.not_checked)} not checked` +
              (summary.scope?.excluded ? ` · ${summary.scope.workItemsOutOfScope} out of scope` : '')
            : undefined
        }
      >
        {occurrences ? (
          <div className="space-y-2">
            <Provenance artifact={occurrences} onNavigateToExecution={onNavigateToExecution} />
            <StoredWorkListView artifactId={occurrences.artifactId} head={occurrences.data} localPath={repo.local_path} />
          </div>
        ) : (
          <p className="text-sm text-neutral-400">Item detection (item-detection) hasn't run for this repository yet.</p>
        )}
      </Panel>
    ),
    conversion: () => (
      <Panel>
        <div className="space-y-4">
          <ConversionsPanel repositoryId={repo.id} refreshToken={localRefresh} refusal={refusal} toolchain={toolchain} />
        </div>
      </Panel>
    ),
    executions: () => (
      <Panel summary="discovery runs of this repository, newest first">
        <ExecutionHistory repositoryId={repo.id} refreshToken={localRefresh} onNavigateToExecution={onNavigateToExecution} />
      </Panel>
    ),
    details: () => (
      <Panel summary={repo.technical_owner ? `owner ${repo.technical_owner}` : undefined}>
        {editing ? (
          <EditForm
            repo={repo}
            onCancel={() => setEditing(false)}
            onSaved={() => {
              setEditing(false)
              refreshLocal()
              onChanged()
            }}
          />
        ) : (
          <dl className="grid grid-cols-1 gap-x-6 gap-y-3 text-sm sm:grid-cols-2 xl:grid-cols-3">
            <Metadata label="Root folder">{repo.root_folder_name}</Metadata>
            {/* The folder it was registered from: its owner's, on their machine. Each person's own is "your clone". */}
            <Metadata label={repo.registered_host ? `Registered folder (on ${repo.registered_host})` : 'Registered folder'}>
              <span className="break-all font-mono text-xs">{repo.local_path}</span>
            </Metadata>
            <Metadata label="Clone URL">
              {repo.clone_url ? <span className="break-all font-mono text-xs">{repo.clone_url}</span> : <span className="text-neutral-400">Not under source control</span>}
            </Metadata>
            <Metadata label="Detected remote">
              {repo.detected_clone_url ? <span className="break-all font-mono text-xs">{repo.detected_clone_url}</span> : '—'}
            </Metadata>
            <Metadata label="Hosting">
              {HOSTING_LABEL[repo.current_hosting_os]} → {HOSTING_LABEL[repo.target_hosting_os]}
            </Metadata>
            <Metadata label="Provider">{repo.provider ?? '—'}</Metadata>
            <Metadata label="Organization">{repo.organization ?? '—'}</Metadata>
            <Metadata label="Default branch">{repo.default_branch ?? '—'}</Metadata>
            <Metadata label="Commit SHA">
              {repo.has_git_history ? <span className="font-mono text-xs">{repo.ingest_commit_sha?.slice(0, 12)}</span> : 'no git history'}
            </Metadata>
            <Metadata label="Last commit">{repo.last_commit_date ? new Date(repo.last_commit_date).toLocaleString() : '—'}</Metadata>
            <Metadata label="Primary languages">
              {repo.primary_languages && repo.primary_languages.length > 0
                ? repo.primary_languages.map((entry) => `${entry.language} (${entry.percentage}%)`).join(', ')
                : '—'}
            </Metadata>
            <Metadata label="Source status">{repo.source_status ?? '—'}</Metadata>
            <Metadata label="Technical owner">{repo.technical_owner ?? '—'}</Metadata>
            <Metadata label="Description">{repo.description ?? '—'}</Metadata>
            <Metadata label="Tags">{repo.tags.length ? repo.tags.join(', ') : '—'}</Metadata>
            <Metadata label="Notes">{repo.notes ?? '—'}</Metadata>
            <Metadata label="First registered">{repo.first_registered_at ? new Date(repo.first_registered_at).toLocaleString() : '—'}</Metadata>
            <Metadata label="Last scanned">{repo.last_scanned_at ? new Date(repo.last_scanned_at).toLocaleString() : 'never'}</Metadata>
            <Metadata label="Repository id">
              <span className="break-all font-mono text-xs">{repo.id}</span>
            </Metadata>
          </dl>
        )}
      </Panel>
    ),
  }

  const actionClass =
    'rounded border border-neutral-300 px-2.5 py-1 text-xs text-neutral-700 hover:bg-neutral-50 disabled:cursor-not-allowed disabled:opacity-50'
  // Read-only unless this person owns it (or is an admin), on the machine it was registered on: the backend's words.
  const refusal = repo.can_act === false ? (repo.cannot_act_reason ?? 'Only its owner or an admin may do this.') : null
  // Deleting is an admin's, and only once the repository has no owner (app.repositories.owners).
  const deleteRefusal = !isAdmin ? ADMIN_ONLY : (repo.owners ?? []).length > 0
    ? 'Remove every owner first: a repository with an owner cannot be deleted.' : null
  const ownerRefusal = repo.cannot_edit_reason ?? null

  return (
    <div ref={rootRef} className="space-y-3 px-4 pb-10 pt-3 sm:px-6">
      {back}

      {/* The slim header: name, status chips and actions, on every tab, above the tab rows. */}
      <div ref={headerRef} className="sticky top-0 z-20 -mx-4 border-b border-neutral-200 bg-white/95 px-4 pt-2 backdrop-blur sm:-mx-6 sm:px-6">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex min-w-0 flex-wrap items-center gap-2">
            <h2 className="truncate text-lg font-semibold text-neutral-900" title={repo.local_path}>
              {repo.name}
            </h2>
            <IngestStatusBadge status={repo.ingest_status} />
            <CriticalityBadge criticality={repo.criticality} />
            <CloneUrlVerificationBadge verification={repo.clone_url_verification} />
            <RetirementBadge status={repo.retirement_status} />
            <RepositoryOwner repo={repo} onChanged={refreshLocal} />
          </div>
          <div className="flex flex-wrap gap-1.5">
            {repo.deleted_at ? (
              <button type="button" onClick={handleRestore} disabled={busy || !isAdmin} title={isAdmin ? undefined : ADMIN_ONLY} className={actionClass}>
                Restore
              </button>
            ) : (
              <>
                <button type="button" onClick={handleVerifyPath} disabled={busy || !!refusal} title={refusal ?? undefined} className={actionClass}>
                  Verify path
                </button>
                <button type="button" onClick={askRescan} disabled={busy || !!refusal} title={refusal ?? undefined} className={actionClass}>
                  Rescan
                </button>
                <button
                  type="button"
                  onClick={() => {
                    setEditing((value) => !value)
                    show('details', true)
                  }}
                  disabled={!!ownerRefusal}
                  title={ownerRefusal ?? undefined}
                  className={actionClass}
                >
                  {editing ? 'Cancel edit' : 'Edit'}
                </button>
                <button
                  type="button"
                  onClick={() => setShowDeleteConfirm(true)}
                  disabled={busy || !!deleteRefusal}
                  title={deleteRefusal ?? undefined}
                  className="rounded border border-red-300 px-2.5 py-1 text-xs text-red-700 hover:bg-red-50 disabled:cursor-not-allowed disabled:opacity-50"
                >
                  Delete
                </button>
              </>
            )}
          </div>
        </div>
        {refusal && !repo.deleted_at && (
          <p className="mt-1 text-xs text-neutral-500" data-testid="read-only-note">
            Read-only for you: {refusal}
          </p>
        )}
        {!repo.deleted_at && !react && <ToolchainNotice toolchain={toolchain} compact />}
        {!repo.deleted_at && react && SHOW_REACT_BASELINE && <StackToolchainNotice repositoryId={repo.id} stack={NPM_STACK} />}
        {!repo.deleted_at && react && SHOW_REACT_BASELINE && (
          <StackBaselinePanel repositoryId={repo.id} stack={NPM_STACK} label={stackLabel(NPM_STACK)} artifactId={artifacts['baseline-verification']?.artifactId ?? null}
            summary={(artifacts['baseline-verification']?.data as Record<string, unknown> | undefined) ?? null} onStarted={refreshLocal} />
        )}
        <div>
        </div>

        <nav aria-label="Tab groups" className="mt-2 flex gap-1 overflow-x-auto" role="tablist">
          {GROUPS.map((g) => (
            <button
              key={g.key}
              type="button"
              role="tab"
              aria-selected={group === g.key}
              onClick={() => {
                if (g.key !== group) show(g.key === 'overview' ? 'overview' : lastTabIn(g.key), true)
              }}
              className={`shrink-0 whitespace-nowrap border-b-2 px-3 py-1.5 text-sm font-medium ${
                group === g.key ? 'border-violet-600 text-neutral-900' : 'border-transparent text-neutral-500 hover:text-neutral-800'
              }`}
            >
              {g.label}
            </button>
          ))}
        </nav>
        {group !== 'overview' && (
          <nav aria-label="Tabs" className="-mx-1 flex gap-1 overflow-x-auto border-t border-neutral-100 py-1.5" role="tablist">
            {tabsOf(group, hiddenTabs).map((t) => (
              <button
                key={t.slug}
                type="button"
                role="tab"
                aria-selected={tab === t.slug}
                aria-controls={`repo-panel-${t.slug}`}
                onClick={() => tab !== t.slug && show(t.slug, true)}
                className={`shrink-0 whitespace-nowrap rounded px-2.5 py-1 text-xs font-medium ${
                  tab === t.slug ? 'bg-violet-100 text-violet-800' : 'text-neutral-600 hover:bg-violet-50 hover:text-violet-700'
                }`}
              >
                {t.label}
                {badge[t.slug] !== undefined && <span className="text-neutral-400"> · {badge[t.slug]}</span>}
              </button>
            ))}
          </nav>
        )}
      </div>

      {repo.deleted_at && (
        <p className="rounded bg-neutral-100 px-3 py-2 text-sm text-neutral-600">Soft-deleted at {new Date(repo.deleted_at).toLocaleString()}.</p>
      )}
      {repo.ingest_status === 'cloning' && (
        <p className="rounded border border-sky-200 bg-sky-50 px-3 py-2 text-sm text-sky-800">
          git is working: <span className="font-mono text-xs">{repo.clone_progress ?? 'starting'}</span>
        </p>
      )}
      {repo.ingest_status === 'scan_failed' && repo.ingest_error && (
        <p className="whitespace-pre-wrap rounded border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-800">{repo.ingest_error}</p>
      )}
      <LimitedList items={repo.warnings} name={(warning) => warning} noun="warnings">
        {(visible) => (
          <div className="space-y-2">
            {visible.map((warning) => (
              <p key={warning} className="rounded border border-amber-200 bg-amber-50 px-3 py-2 text-sm text-amber-800">
                {warning}
              </p>
            ))}
          </div>
        )}
      </LimitedList>
      {repo.ingest_status === 'path_missing' && (
        <p className="rounded border border-amber-200 bg-amber-50 px-3 py-2 text-sm text-amber-800">
          The registered folder is currently missing at <code className="font-mono">{repo.local_path}</code>.
        </p>
      )}

      {results?.failed_scan && <FailedScanBanner failed={results.failed_scan} onOpenActivity={() => show('executions', true)} />}
      {results?.waiting_scan && <WaitingScanBanner waiting={results.waiting_scan} />}
      {results?.not_copied_note && (
        <p className="rounded border border-amber-200 bg-amber-50 px-3 py-2 text-sm text-amber-800" data-testid="not-copied-note">
          {results.not_copied_note}
        </p>
      )}
      <RepositoryFiles repository={repo} onRecorded={setRepo}>
        {repo.files_held_on && (
          <p className="rounded border border-neutral-200 bg-neutral-50 px-3 py-2 text-xs text-neutral-600" data-testid="files-held-on">
            Scanned {repo.files_held_on}: its results are read from the database. Its worktrees, logs and evidence stay there.
          </p>
        )}
        <YourClone path={repo.my_clone_path ?? null} />

        {TABS.filter((t) => visited.has(t.slug)).map((t) => (
          <div key={t.slug} id={`repo-panel-${t.slug}`} role="tabpanel" aria-label={t.label} hidden={t.slug !== tab}>
            <OlderResultsNotice failed={results?.failed_scan} tab={t.slug} />
            {content[t.slug]()}
          </div>
        ))}
      </RepositoryFiles>

      <ConfirmDialog
        open={askingRescan && !!modes}
        title={`Rescan ${repo.name}?`}
        message={'Discovery runs again. In the conversion mode of the current conversion, an unrun one is refreshed in place ' +
          'and a run one kept; in another mode, the next conversion is prepared and the current one kept as it is, superseded.'}
        confirmLabel="Rescan"
        confirmDisabled={!rescanMode}
        onConfirm={() => void handleRescan(rescanMode)}
        onCancel={() => setAskingRescan(false)}
      >
        {modes && (
          <ModePicker modes={modes} value={rescanMode} onChange={setRescanMode} name={`rescan-mode-${repositoryId}`}
            testId="rescan-conversion-mode" />
        )}
      </ConfirmDialog>

      {showDeleteConfirm && (
        <HardDeleteDialog
          title={`Delete repository ${repo.name}`}
          loadPlan={loadDeletionPlan}
          onDelete={(typed) => deleteRepositoryHard(repositoryId, typed)}
          onClose={() => setShowDeleteConfirm(false)}
          onDeleted={() => {
            showToast('success', `${repo.name} deleted.`)
            setShowDeleteConfirm(false)
            onDeleted()
          }}
        />
      )}
    </div>
  )

  /** A group's tab to open: the last one shown in it, else its first. */
  function lastTabIn(key: GroupKey): TabSlug {
    const last = lastInGroup.current[key]
    return last && !hiddenTabs.includes(last) ? last : tabsOf(key, hiddenTabs)[0].slug
  }
}

/** One tab's content, with its one-line summary. `bare`: content that draws its own sections (Surface). */
function Panel({ summary, bare = false, children }: { summary?: string; bare?: boolean; children: React.ReactNode }) {
  return (
    <section className={bare ? 'min-w-0 space-y-2' : 'min-w-0 space-y-3 rounded border border-neutral-200 bg-white p-4'}>
      {summary && <p className="text-xs text-neutral-500">{summary}</p>}
      {children}
    </section>
  )
}

function ExecutionHistory({
  repositoryId,
  refreshToken,
  onNavigateToExecution,
}: {
  repositoryId: string
  refreshToken: number
  onNavigateToExecution: (executionId: string) => void
}) {
  const [executions, setExecutions] = useState<JobExecution[]>([])
  const [loading, setLoading] = useState(true)

  useEffect(() => {
    let cancelled = false
    setLoading(true)
    listRepositoryExecutions(repositoryId)
      .then((result) => {
        if (!cancelled) setExecutions(result)
      })
      .catch(() => {
        if (!cancelled) setExecutions([])
      })
      .finally(() => {
        if (!cancelled) setLoading(false)
      })
    return () => {
      cancelled = true
    }
  }, [repositoryId, refreshToken])

  if (loading) return <p className="text-sm text-neutral-400">Loading…</p>
  if (executions.length === 0) return <p className="text-sm text-neutral-400">Discovery has not run yet.</p>

  return (
    <LimitedList
      items={executions}
      name={(execution) => [execution.batch_status, execution.exit_status, execution.triggered_by]}
      noun="executions"
    >
      {(visible) => (
    <div className="overflow-x-auto">
    <table className="w-full min-w-[560px] text-left text-sm">
      <thead className="text-xs uppercase tracking-wide text-neutral-500">
        <tr>
          <th className="py-1.5 pr-3 font-medium">Batch status</th>
          <th className="py-1.5 pr-3 font-medium">Exit status</th>
          <th className="py-1.5 pr-3 font-medium">Steps</th>
          <th className="py-1.5 pr-3 font-medium">Started</th>
          <th className="py-1.5 font-medium">Triggered by</th>
        </tr>
      </thead>
      <tbody>
        {visible.map((execution) => (
          <tr
            key={execution.id}
            onClick={() => onNavigateToExecution(execution.id)}
            className="cursor-pointer border-t border-neutral-100 hover:bg-neutral-50"
          >
            <td className="py-1.5 pr-3">
              <BatchStatusBadge status={execution.batch_status} />
            </td>
            <td className="py-1.5 pr-3">
              <ExitStatusBadge status={execution.exit_status} />
            </td>
            <td className="py-1.5 pr-3 text-neutral-500">
              {execution.step_summary.completed + execution.step_summary.not_implemented}/{execution.step_summary.total}
            </td>
            <td className="py-1.5 pr-3 whitespace-nowrap text-neutral-500">
              {execution.started_at ? new Date(execution.started_at).toLocaleString() : '—'}
            </td>
            <td className="py-1.5 text-neutral-500">{execution.triggered_by ?? '—'}</td>
          </tr>
        ))}
      </tbody>
    </table>
    </div>
      )}
    </LimitedList>
  )
}

function Metadata({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div>
      <dt className="text-xs font-medium uppercase tracking-wide text-neutral-400">{label}</dt>
      <dd className="mt-0.5 text-neutral-800">{children}</dd>
    </div>
  )
}

function EditForm({
  repo,
  onCancel,
  onSaved,
}: {
  repo: RepositoryDetail
  onCancel: () => void
  onSaved: () => void
}) {
  const { showToast } = useToast()
  // Where it is hosted now and where it is going: an admin's to change; the backend refuses anyone else.
  const isAdmin = useIsAdmin()
  const [currentHostingOs, setCurrentHostingOs] = useState<HostingOs>(repo.current_hosting_os)
  const [targetHostingOs, setTargetHostingOs] = useState<HostingOs>(repo.target_hosting_os)
  const [name, setName] = useState(repo.name)
  const [description, setDescription] = useState(repo.description ?? '')
  const [technicalOwner, setTechnicalOwner] = useState(repo.technical_owner ?? '')
  const [criticality, setCriticality] = useState<Criticality>(repo.criticality)
  const [retirementStatus, setRetirementStatus] = useState<RetirementStatus>(repo.retirement_status)
  const [defaultBranch, setDefaultBranch] = useState(repo.default_branch ?? '')
  const [tags, setTags] = useState<string[]>(repo.tags)
  const [notes, setNotes] = useState(repo.notes ?? '')
  const [saving, setSaving] = useState(false)

  async function handleSubmit() {
    setSaving(true)
    try {
      await updateRepository(repo.id, {
        name,
        description: description.trim() || null,
        technical_owner: technicalOwner.trim() || null,
        criticality,
        retirement_status: retirementStatus,
        tags,
        notes: notes.trim() || null,
        default_branch: defaultBranch.trim() || null,
        ...(isAdmin ? { current_hosting_os: currentHostingOs, target_hosting_os: targetHostingOs } : {}),
      })
      showToast('success', 'Repository updated.')
      onSaved()
    } catch (err) {
      showToast('error', err instanceof ApiError ? err.message : 'Could not update this repository.')
    } finally {
      setSaving(false)
    }
  }

  return (
    <div className="space-y-3 rounded border border-neutral-200 p-4">
      <Field label="Name">
        <input value={name} onChange={(event) => setName(event.target.value)} className={inputClass(false)} />
      </Field>
      <Field label="Description">
        <textarea value={description} onChange={(event) => setDescription(event.target.value)} rows={2} className={inputClass(false)} />
      </Field>
      <Field label="Technical owner">
        <input value={technicalOwner} onChange={(event) => setTechnicalOwner(event.target.value)} className={inputClass(false)} />
      </Field>
      <Field label="Criticality">
        <select value={criticality} onChange={(event) => setCriticality(event.target.value as Criticality)} className={inputClass(false)}>
          <option value="low">Low</option>
          <option value="medium">Medium</option>
          <option value="high">High</option>
          <option value="critical">Critical</option>
        </select>
      </Field>
      <Field label="Retirement status">
        <select
          value={retirementStatus}
          onChange={(event) => setRetirementStatus(event.target.value as RetirementStatus)}
          className={inputClass(false)}
        >
          <option value="active">Active</option>
          <option value="slated_for_retirement">Slated for retirement</option>
          <option value="decommissioned">Decommissioned</option>
        </select>
      </Field>
      {isAdmin && (
        <>
          <Field label="Current hosting">
            <select value={currentHostingOs} onChange={(event) => setCurrentHostingOs(event.target.value as HostingOs)} className={inputClass(false)}>
              <option value="windows">Windows</option>
              <option value="linux">Linux</option>
            </select>
          </Field>
          <Field label="Target hosting">
            <select value={targetHostingOs} onChange={(event) => setTargetHostingOs(event.target.value as HostingOs)} className={inputClass(false)}>
              <option value="windows">Windows</option>
              <option value="linux">Linux</option>
            </select>
            <p className="mt-1 text-xs text-neutral-400">The Compatibility tab shows its Linux list only for a move from Windows to Linux.</p>
          </Field>
        </>
      )}
      <Field label="Default branch">
        <input value={defaultBranch} onChange={(event) => setDefaultBranch(event.target.value)} className={inputClass(false)} />
      </Field>
      <TagInput label="Tags" values={tags} onChange={setTags} />
      <Field label="Notes">
        <textarea value={notes} onChange={(event) => setNotes(event.target.value)} rows={2} className={inputClass(false)} />
      </Field>
      <div className="flex justify-end gap-2 pt-2">
        <button type="button" onClick={onCancel} className="rounded border border-neutral-300 px-3 py-1.5 text-sm text-neutral-700 hover:bg-neutral-50">
          Cancel
        </button>
        <button
          type="button"
          onClick={handleSubmit}
          disabled={saving}
          className="rounded bg-violet-600 px-3 py-1.5 text-sm font-medium text-white hover:bg-violet-700 disabled:opacity-50"
        >
          {saving ? 'Saving…' : 'Save'}
        </button>
      </div>
    </div>
  )
}

/** Where this person's file links open from: their own clone on this machine, or an offer to record one. */
function YourClone({ path }: { path: string | null }) {
  const askForClone = useAskForClone()
  return (
    <p className="text-xs text-neutral-500" data-testid="your-clone">
      {path ? (
        <>
          File links open from your clone: <span className="font-mono text-neutral-700">{path}</span>{' '}
        </>
      ) : (
        <>No clone of yours is recorded on this machine: file links offer to record one, or copy the relative path. </>
      )}
      {askForClone && (
        <button type="button" onClick={askForClone} className="text-violet-700 hover:underline">
          {path ? 'Change' : 'Record your clone'}
        </button>
      )}
    </p>
  )
}