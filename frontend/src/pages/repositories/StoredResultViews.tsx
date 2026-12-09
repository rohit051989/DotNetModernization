import { Fragment, useEffect, useState, type ReactNode } from 'react'
import {
  dependencyPackages,
  dependencyUses,
  fingerprintSignals,
  getDependencyOrigins,
  getFingerprintOverview,
  getWorkItemTotals,
  type DependencyOrigins,
  type DependencyPart,
  type WorkItemTotals,
  listDependencyFeeds,
  workItemFiles,
  workItems,
} from '../../api/results'
import { LimitedList } from '../../components/LimitedList'
import { PagedList, type Page } from '../../components/PagedList'
import { openTab } from '../../navigation'
import type { WorkListDecisions } from '../../types/items'
import { list, num, obj, str, type Json } from '../workflow/artifacts/adapters'
import {
  CertaintyTag,
  Chip,
  ItemDecisionCell,
  OutcomeBadge,
  ProjectUseDetail,
  STATE_STYLE,
  Table,
  packageReasons,
  shortProjectPath,
  type ProjectUse,
  type WorkFile,
} from '../workflow/artifacts/renderers'
import { SourceLink } from './SourceLink'
import { getHardcodedPathSummary, getPathCategoryDecisions } from '../../api/paths'
import { DecisionStatus } from './structure/PathDecisions'
import type { CategoryDecision } from '../../types/paths'
import { workItemFigures, workItemsLine } from './workItemFigures'
import { feedOrigin } from '../workflow/artifacts/feedOrigin'
import { FeedListing } from '../workflow/artifacts/FeedListing'

// The repository page's fingerprint, dependencies and work list, read from the stored result (backend app.results)
// a page at a time: the header from the artifact's summary, each list from the database 20 at a time, filtered there.
// An execution's own artifact viewer still renders a whole artifact (renderers.tsx).

interface StoredViewProps {
  artifactId: string
  /** The artifact without its lists: summary, versions. */
  head: Json
  localPath: string | null
}

// ---------- application-fingerprint ----------

interface SignalRow {
  name: string
  value: string | null
  project: string
  sourcePath: string | null
  occurrences: number
  confidence: number
}

export function StoredFingerprintView({ artifactId, head }: StoredViewProps) {
  const [open, setOpen] = useState<Record<string, boolean>>({})
  const [overview, setOverview] = useState<Awaited<ReturnType<typeof getFingerprintOverview>> | null>(null)
  const summary = obj(head.summary)

  useEffect(() => {
    let live = true
    getFingerprintOverview(artifactId).then((r) => live && setOverview(r), () => live && setOverview({ status_counts: {}, categories: [] }))
    return () => {
      live = false
    }
  }, [artifactId])

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap gap-1.5">
        <Chip>{Math.max(num(summary.totalSignals), overview ? overview.categories.reduce((n, c) => n + num(c.signals), 0) : 0)} signals</Chip>
        {num(summary.totalEvidence) > 0 && <Chip>{num(summary.totalEvidence)} evidence</Chip>}
        {Object.entries(overview?.status_counts ?? {}).map(([status, count]) => (
          <Chip key={status} tone={status === 'FAILED' ? 'red' : 'neutral'} title="Projects by fingerprint status">
            {count} {status.toLowerCase()}
          </Chip>
        ))}
        {str(head.signalRegistryVersion) && <Chip>registry {str(head.signalRegistryVersion)}</Chip>}
      </div>
      {!overview ? (
        <p className="text-xs text-neutral-400">Loading…</p>
      ) : (
        <LimitedList
          items={overview.categories}
          name={(c) => c.category.replace(/_/g, ' ').toLowerCase()}
          noun="signal categories"
          empty={<p className="text-xs text-neutral-400">No signals.</p>}
        >
          {(visibleCategories) => (
            <ul className="divide-y divide-neutral-100 rounded border border-neutral-200">
              {visibleCategories.map(({ category, signals, distinct }) => (
                <li key={category}>
                  <button
                    type="button"
                    onClick={() => setOpen((o) => ({ ...o, [category]: !o[category] }))}
                    className="flex w-full items-center gap-2 px-3 py-1.5 text-left text-xs hover:bg-neutral-50"
                  >
                    <span className="text-neutral-400">{open[category] ? '▾' : '▸'}</span>
                    <span className="font-medium text-neutral-800">{category.replace(/_/g, ' ').toLowerCase()}</span>
                    <span className="text-neutral-400">
                      {signals} signal{signals === 1 ? '' : 's'} · {distinct} distinct
                    </span>
                  </button>
                  {open[category] && (
                    <PagedList<SignalRow> load={fingerprintSignals(artifactId, category)} resetKey={`${artifactId}|${category}`} noun="signals" className="px-3 pb-2">
                      {(visibleRows) => (
                        <Table head={['Signal', 'Value', 'Project', 'Occurrences']} minWidth={520}>
                          {visibleRows.map((r, i) => (
                            <tr key={`${r.name}|${r.project}|${r.value}|${i}`} className="border-b border-neutral-100 align-top last:border-0">
                              <td className="py-1 pr-3 font-mono text-[11px] text-neutral-800">{r.name}</td>
                              <td className="max-w-[16rem] break-all py-1 pr-3 font-mono text-[11px] text-neutral-500">{r.value ?? '—'}</td>
                              <td className="break-all py-1 pr-3 font-mono text-[11px] text-neutral-500" title={r.sourcePath ?? undefined}>
                                {r.project.split('/').pop()}
                              </td>
                              <td className="py-1 pr-3 text-neutral-600">
                                {r.occurrences}
                                {r.confidence < 1 && <span className="ml-1 text-neutral-400">({Number(r.confidence).toFixed(2)})</span>}
                              </td>
                            </tr>
                          ))}
                        </Table>
                      )}
                    </PagedList>
                  )}
                </li>
              ))}
            </ul>
          )}
        </LimitedList>
      )}
    </div>
  )
}

// ---------- dependency-assessment ----------

interface StoredVersion {
  version: string
  useCount: number
  outcomes: string[]
  /** The project whose assessment blocks first: what the row's columns show. */
  worst: ProjectUse
  /** The first project, by path, for the package's link to where it is declared. */
  first: { project: string; declaredAt: Json | null }
  /** The first 20 projects, by path. */
  projects: string[]
}

interface StoredPackage {
  /** From dependency-hierarchy: internal, external or unknown (unresolved); null when the graph does not hold it. */
  origin: string | null
  originBasis: string | null
  producer: { repositoryName?: string; projectPath?: string } | null
  packageId: string
  drift: boolean
  projectCount: number
  versions: StoredVersion[]
}

// Why a package is unknown, as the assessment records it (artifact 1.7.0, 38-PACKAGE-ACCESS.md): what the cause means and
// what the developer can do. Nothing is guessed from the reason text; a result from before 1.7.0 has no cause.
const CAUSE: Record<string, { title: string; hint: string }> = {
  feed_auth: { title: 'Artifactory needs a login', hint: 'Log in to the artifactory on this machine (a credential provider, or a NuGet source with your token), then rescan.' },
  feed_unreachable: { title: 'Artifactory could not be reached', hint: 'Check the network or VPN to the artifactory, then rescan.' },
  not_on_feed: { title: 'On no consulted artifactory', hint: 'A "not found" answer from an artifactory already asked is cached for 24 hours.' },
  version_unresolved: { title: 'Version could not be read', hint: 'The PackageReference version comes from a property or file the scan could not read.' },
  // artifact 1.9.0: the package is on the artifactory, but only as unlisted versions, and not the one referenced.
  only_unlisted: {
    title: 'Only unlisted versions, not this one',
    hint: 'The artifactory holds the package, but every version it holds is unlisted, and the referenced version is not among them. An unlisted version still restores by exact version: reference one of them, or publish the referenced version.',
  },
}

/** The amber note that sends a person to the Artifactory tab (docs/39-ARTIFACTORY.md). */
function ArtifactoryNote({ children }: { children: ReactNode }) {
  return <span className="mt-1 block rounded border border-amber-300 bg-amber-50 px-2 py-1 text-amber-800">{children}</span>
}

function ArtifactoryLink() {
  return (
    <button type="button" onClick={() => openTab('artifactory')} className="font-medium text-violet-700 underline hover:text-violet-900">
      Artifactory tab
    </button>
  )
}

/**
 * Why an unknown package is unknown. `engagementListed`: the scan asked an artifactory listed on the engagement's
 * Artifactory tab. A package on no consulted artifactory is sent to that tab only when the engagement lists none, or a
 * consulted artifactory failed: with one listed and every one answering, another URL is not the likely fix.
 */
function UnknownCause({ pkg, engagementListed }: { pkg: Json; engagementListed: boolean }) {
  if (pkg.outcome !== 'unknown') return null
  const cause = str(pkg.unknownCause)
  const known = cause ? CAUSE[cause] : undefined
  const feeds = list<Json>(pkg.failedFeeds ?? pkg.consultedFeeds)
  const suggestArtifactory = !engagementListed || list(pkg.failedFeeds).length > 0
  return (
    <span className="mt-1 block text-[11px]">
      <span className="font-medium text-amber-800">{known?.title ?? (cause ? 'Not answered (offline lookup)' : 'Cause not recorded: rescan to classify')}</span>
      {known && <span className="block text-neutral-500">{known.hint}</span>}
      {cause === 'feed_auth' && (
        <ArtifactoryNote>
          Set the artifactory&apos;s login (ARTIFACTORY_TOKEN, or ARTIFACTORY_USERNAME and ARTIFACTORY_PASSWORD, in <code>backend/.env</code>) and add the artifactory url in the{' '}
          <ArtifactoryLink />, then rescan. If the artifactory url is already in NuGet.config with its credentials, you can ignore this.
        </ArtifactoryNote>
      )}
      {cause === 'not_on_feed' && suggestArtifactory && (
        <ArtifactoryNote>
          It may be on a private artifactory this engagement does not list yet: add the artifactory URL in the <ArtifactoryLink />, then rescan.
        </ArtifactoryNote>
      )}
      {list<Json>(pkg.unlistedFeeds).map((f, i) => (
        <span key={`unlisted-${i}`} className="block text-neutral-400" title={str(f.url) ?? undefined}>
          {str(f.name)} · unlisted: {list<string>(f.versions).join(', ')}
        </span>
      ))}
      {feeds.map((f, i) => (
        <span key={i} className="block text-neutral-400" title={str(f.url) ?? undefined}>
          {str(f.name)}
          {str(f.failure) && ` · ${str(f.failure) === 'auth' ? 'login needed' : 'unreachable'}${f.httpStatus ? ` (${num(f.httpStatus)})` : ''}`}
        </span>
      ))}
    </span>
  )
}

/** Where a package in the Internal part comes from: flagged when no artifactory could say, or the graph does not hold it. */
function OriginTag({ group }: { group: StoredPackage }) {
  if (group.origin === 'unknown') {
    return (
      <Chip tone="amber" title="No artifactory could resolve this package, so it is not known to be public">
        Unresolved
      </Chip>
    )
  }
  if (group.origin === null) {
    return <Chip title="The dependency graph does not hold this package: it caps its packages, or was run separately">Not classified</Chip>
  }
  return (
    <span className="block text-[11px] text-neutral-500" title={group.originBasis ?? undefined}>
      {group.producer?.repositoryName ? `built in ${group.producer.repositoryName}` : group.originBasis}
    </span>
  )
}

export function StoredDependenciesView({ artifactId, head, localPath }: StoredViewProps) {
  const [showCurrent, setShowCurrent] = useState(false)
  const [part, setPart] = useState<DependencyPart>('internal')
  const [origins, setOrigins] = useState<DependencyOrigins | null>(null)
  const [open, setOpen] = useState<Record<string, boolean>>({})
  const [feeds, setFeeds] = useState<Json[]>([])
  const summary = obj(head.summary)
  const outcomes = obj(summary.countByOutcome) as Record<string, number>
  const sources = obj(summary.countByFeedSource) as Record<string, number>
  const targetFramework = str(head.targetFramework)
  const engagementListed = feeds.some((f) => str(f.declaredIn) === 'engagement')

  useEffect(() => {
    let live = true
    listDependencyFeeds(artifactId).then((r) => live && setFeeds(r as Json[]), () => live && setFeeds([]))
    return () => {
      live = false
    }
  }, [artifactId])

  useEffect(() => {
    let live = true
    getDependencyOrigins(artifactId).then((r) => live && setOrigins(r), () => live && setOrigins(null))
    return () => {
      live = false
    }
  }, [artifactId])

  // Until dependency-hierarchy has run, the packages are one list.
  const split = origins?.hierarchy_scanned === true
  const shownPart: DependencyPart = split ? part : 'all'

  return (
    <div className="space-y-2">
      {origins && !split && (
        <p className="text-[11px] text-amber-700">Run dependency-hierarchy to split internal and external packages.</p>
      )}
      {split && origins && (
        <div className="flex items-center gap-1" role="group" aria-label="Packages by origin">
          {(['internal', 'external'] as const).map((choice) => (
            <button
              key={choice}
              type="button"
              aria-pressed={part === choice}
              onClick={() => setPart(choice)}
              className={`rounded border px-2.5 py-1 text-xs ${
                part === choice ? 'border-violet-300 bg-violet-50 font-medium text-violet-800' : 'border-neutral-200 text-neutral-600 hover:bg-neutral-50'
              }`}
            >
              {choice === 'internal' ? 'Internal' : 'External'} ({origins.origin_counts[choice]})
            </button>
          ))}
          {part === 'internal' && origins.origin_counts.unresolved + origins.origin_counts.not_classified > 0 && (
            <span className="ml-2 text-[11px] text-neutral-500">
              {origins.origin_counts.unresolved > 0 && `${origins.origin_counts.unresolved} unresolved`}
              {origins.origin_counts.unresolved > 0 && origins.origin_counts.not_classified > 0 && ' · '}
              {origins.origin_counts.not_classified > 0 && `${origins.origin_counts.not_classified} not classified`}
            </span>
          )}
        </div>
      )}
      <div className="flex flex-wrap items-center gap-1.5">
        <Chip>{num(summary.packageCount)} package references</Chip>
        {(outcomes.no_compatible_version ?? 0) > 0 && <Chip tone="red">{outcomes.no_compatible_version} no compatible version</Chip>}
        {(outcomes.upgrade_breaking ?? 0) > 0 && <Chip tone="amber">{outcomes.upgrade_breaking} breaking</Chip>}
        {(outcomes.framework_provided ?? 0) > 0 && <Chip>{outcomes.framework_provided} provided by framework</Chip>}
        {(outcomes.unknown ?? 0) > 0 && <Chip>{outcomes.unknown} unknown</Chip>}
        {(outcomes.upgrade_safe ?? 0) > 0 && <Chip tone="teal">{outcomes.upgrade_safe} safe</Chip>}
        {(outcomes.current ?? 0) > 0 && <Chip>{outcomes.current} current</Chip>}
        <span className="mx-1 text-neutral-300">|</span>
        {num(summary.vulnerableCount) > 0 && <Chip tone="red">{num(summary.vulnerableCount)} vulnerable</Chip>}
        {num(summary.deprecatedCount) > 0 && <Chip tone="amber">{num(summary.deprecatedCount)} deprecated</Chip>}
        {num(summary.notInClientFeedCount) > 0 && <Chip tone="amber">{num(summary.notInClientFeedCount)} not in private artifactory</Chip>}
        {num(summary.versionDriftCount) > 0 && (
          <Chip tone="amber" title="Packages referenced at more than one version across projects: consolidate before upgrading">
            {num(summary.versionDriftCount)} version drift
          </Chip>
        )}
        {num(summary.contentBreakingPossibleCount) > 0 && (
          <Chip title="Content packages (scripts, CSS) moving a major version: markup or CSS may break, which this step cannot see">
            {num(summary.contentBreakingPossibleCount)} content breaking possible
          </Chip>
        )}
        <label className="ml-auto flex items-center gap-1.5 text-[11px] text-neutral-500">
          <input type="checkbox" checked={showCurrent} onChange={(e) => setShowCurrent(e.target.checked)} />
          Show current packages
        </label>
      </div>
      <div className="text-[11px] text-neutral-500">
        Target <span className="font-mono">{targetFramework}</span> · answered by{' '}
        {(sources.client_feed ?? 0) > 0 && <span className="font-medium text-teal-700">private artifactory ×{sources.client_feed} </span>}
        {(sources.nuget_org_fallback ?? 0) > 0 && <span className="font-medium text-neutral-700">public artifactory (nuget.org) ×{sources.nuget_org_fallback} </span>}
        {(sources.none ?? 0) > 0 && <span className="text-neutral-500">no artifactory ×{sources.none}</span>}
        <LimitedList items={feeds} name={(f) => [str(f.name), str(f.url)]} noun="artifactories">
          {(visibleFeeds) => (
            <span className="block text-neutral-400">
              Artifactories:{' '}
              {visibleFeeds.map((f, i) => (
                <span key={i} title={`${str(f.url)} — from ${feedOrigin(str(f.declaredIn))}`}>
                  {i > 0 && ' · '}
                  {str(f.name)} <span className="text-neutral-300">({str(f.role) === 'client_feed' ? 'private artifactory' : str(f.role) === 'nuget_org' ? 'public artifactory' : str(f.role)?.replace(/_/g, ' ')})</span>
                </span>
              ))}
            </span>
          )}
        </LimitedList>
        <FeedListing summary={summary} />
      </div>
      <p className="text-[11px] text-neutral-500">
        <span className="font-medium text-neutral-700">Version in use</span> is what the project references now;{' '}
        <span className="font-medium text-neutral-700">Recommended version</span> is the newest that supports {targetFramework} and has no known advisory.{' '}
        <span className="font-medium text-neutral-700">Vulnerable</span> always refers to the version in use.
      </p>
      <PagedList<StoredPackage>
        load={dependencyPackages(artifactId, showCurrent, shownPart)}
        resetKey={`${artifactId}|${showCurrent}|${shownPart}`}
        noun="packages"
        empty={<p className="text-xs text-neutral-400">No packages to show.</p>}
      >
        {(visibleGroups) => (
          <Table head={['Package', 'Projects', 'Version in use', 'Recommended version', 'Outcome', 'Flags', 'Reason', 'Artifactory']} minWidth={1200}>
            {visibleGroups.map((group) => (
              <Fragment key={group.packageId}>
                {group.drift && (
                  <tr className="border-b border-neutral-100 bg-amber-50/40 align-top">
                    <td className="py-1.5 pr-3 font-medium text-neutral-800">{group.packageId}</td>
                    <td colSpan={7} className="py-1.5 pr-3">
                      {shownPart === 'internal' && <OriginTag group={group} />}{' '}
                      <Chip tone="amber" title="One package at different versions across projects. Consolidating first is usually the sensible order before upgrading.">
                        version drift: {group.versions.length} versions across {group.projectCount} projects
                      </Chip>
                    </td>
                  </tr>
                )}
                {group.versions.map((version) => {
                  const key = `${group.packageId}|${version.version}`
                  return (
                    <StoredVersionRow
                      key={key}
                      artifactId={artifactId}
                      group={group}
                      version={version}
                      localPath={localPath}
                      targetFramework={targetFramework}
                      expanded={!!open[key]}
                      engagementListed={engagementListed}
                      showOrigin={shownPart === 'internal'}
                      onToggle={() => setOpen((o) => ({ ...o, [key]: !o[key] }))}
                    />
                  )
                })}
              </Fragment>
            ))}
          </Table>
        )}
      </PagedList>
    </div>
  )
}

function StoredVersionRow({
  artifactId,
  group,
  version,
  localPath,
  targetFramework,
  expanded,
  engagementListed,
  showOrigin,
  onToggle,
}: {
  artifactId: string
  group: StoredPackage
  /** The scan asked an artifactory listed on the engagement's Artifactory tab. */
  engagementListed: boolean
  /** The Internal part: each package says where it comes from. */
  showOrigin: boolean
  version: StoredVersion
  localPath: string | null
  targetFramework: string | null
  expanded: boolean
  onToggle: () => void
}) {
  const pkg = version.worst.pkg
  const deprecated = pkg.deprecated ? obj(pkg.deprecated) : null
  const vulnerable = pkg.vulnerable ? obj(pkg.vulnerable) : null
  const gap = pkg.notInClientFeed ? obj(pkg.notInClientFeed) : null
  const recommended = str(pkg.recommendedVersion)
  const latest = str(pkg.latestVersion)
  const kind = str(pkg.packageKind)
  const declaredAt = obj(version.first.declaredAt)
  // The first page of projects came with the row; the rest, with their assessments, from the server.
  const firstProjects: Page<ProjectUse> = {
    total: version.useCount,
    matching: version.useCount,
    offset: 0,
    items: version.projects.map((project) => ({ project, pkg: {} })),
  }
  const uses = dependencyUses(artifactId, group.packageId, version.version)

  return (
    <Fragment>
      <tr className="border-b border-neutral-100 align-top last:border-0">
        <td className={`py-1.5 pr-3 ${group.drift ? 'pl-4' : ''}`}>
          <button type="button" onClick={onToggle} className="mr-1 text-neutral-400 hover:text-violet-700" aria-expanded={expanded} title="Show details">
            {expanded ? '▾' : '▸'}
          </button>
          {group.drift ? (
            <span className="font-mono text-neutral-500">{version.version}</span>
          ) : (
            <SourceLink localPath={localPath} filePath={str(declaredAt.filePath) ?? ''} line={num(declaredAt.line, 1)} className="font-medium text-neutral-800">
              {group.packageId}
            </SourceLink>
          )}
          {kind && kind !== 'runtime' && <span className="ml-1.5 text-[10px] uppercase tracking-wide text-neutral-400">{kind}</span>}
          {showOrigin && !group.drift && <OriginTag group={group} />}
        </td>
        <td className="py-1.5 pr-3 font-mono text-[11px] text-neutral-600">
          <PagedList<ProjectUse> load={uses} resetKey={`${artifactId}|${group.packageId}|${version.version}`} initial={firstProjects} noun="projects">
            {(visibleUses) =>
              visibleUses.map((u) => (
                <span key={u.project} className="block max-w-[15rem] truncate" title={u.project}>
                  {shortProjectPath(u.project)}
                </span>
              ))
            }
          </PagedList>
        </td>
        <td className="py-1.5 pr-3 font-mono text-neutral-700">{version.version}</td>
        <td className="py-1.5 pr-3 font-mono">
          {gap ? (
            <span className="text-amber-800" title={`Newest compatible on nuget.org vs newest in ${str(gap.clientFeedName)}`}>
              client {str(gap.latestInClientFeed) ?? 'none'} · public {str(gap.latestPublicVersion)}
            </span>
          ) : (
            <span className="text-neutral-800">{recommended ?? '—'}</span>
          )}
          {latest && latest !== recommended && !gap && (
            <span className="block text-[11px] text-neutral-400" title="The newest version on the artifactory, which does not support the target framework">
              latest {latest}
            </span>
          )}
        </td>
        <td className="py-1.5 pr-3">
          <OutcomeBadge pkg={pkg} />
          {version.outcomes.length > 1 && <span className="block text-[11px] text-amber-700">varies by project</span>}
          {str(pkg.classificationMethod) && (
            <span className="block text-[11px] text-neutral-400">
              {{ api_diff: 'API diff', semver_heuristic: 'semver heuristic', package_kind: 'by package kind' }[str(pkg.classificationMethod) ?? ''] ??
                str(pkg.classificationMethod)}
            </span>
          )}
        </td>
        <td className="py-1.5 pr-3">
          <div className="flex flex-wrap gap-1">
            {vulnerable && (
              <Chip
                tone="red"
                title={`${list(vulnerable.advisories).length} advisory(ies)${vulnerable.resolvedByUpgrade === true ? '; the recommended version resolves them' : vulnerable.resolvedByUpgrade === false ? '; the recommended version does not resolve them' : ''}`}
              >
                vulnerable (in use): {str(vulnerable.maxSeverity)}
              </Chip>
            )}
            {deprecated && (
              <Chip tone="amber" title={str(deprecated.message) ?? list<string>(deprecated.reasons).join(', ')}>
                deprecated{str(deprecated.replacementId) ? ` → ${str(deprecated.replacementId)}` : ''}
              </Chip>
            )}
            {gap && <Chip tone="amber">not in private artifactory</Chip>}
            {pkg.contentBreakingPossible === true && (
              <Chip title="Content package moving a major version: markup or CSS may break. Not analysed by this step, and not counted as breaking.">
                content breaking possible
              </Chip>
            )}
          </div>
        </td>
        <td className="max-w-[22rem] py-1.5 pr-3 text-[11px] text-neutral-700">
          {packageReasons(pkg, targetFramework).map((line) => (
            <span key={line} className="block">
              {line}
            </span>
          ))}
          <UnknownCause pkg={pkg} engagementListed={engagementListed} />
        </td>
        <td className="py-1.5 pr-3 text-[11px]">
          {str(pkg.feedSource) ? (
            <>
              <span className={str(pkg.feedSource) === 'client_feed' ? 'font-medium text-teal-700' : 'text-neutral-600'}>
                {str(pkg.feedSource) === 'client_feed' ? 'private artifactory' : 'public artifactory (nuget.org)'}
              </span>
              <span className="block text-neutral-400" title={str(pkg.feedUrl) ?? undefined}>
                {str(pkg.feedName)}
              </span>
            </>
          ) : (
            <span className="text-neutral-300">no artifactory answered</span>
          )}
        </td>
      </tr>
      {expanded && (
        <tr className="border-b border-neutral-100 bg-neutral-50/60">
          <td colSpan={8} className="px-6 py-2">
            <PagedList<ProjectUse> load={uses} resetKey={`${artifactId}|${group.packageId}|${version.version}|detail`} noun="projects">
              {(visibleUses) => (
                <div className="space-y-2">
                  {visibleUses.map((use) => (
                    <ProjectUseDetail key={use.project} use={use} localPath={localPath} />
                  ))}
                </div>
              )}
            </PagedList>
          </td>
        </tr>
      )}
    </Fragment>
  )
}

// ---------- item-occurrences: the work list ----------

type ItemDecision = WorkListDecisions['decisions'][string]
type ItemNote = WorkListDecisions['projects'][number]['items'][string]

/** One row of the work list, as the server shapes it: one item in one project, with the first page of its files. */
interface StoredWorkRow {
  itemId: string
  name: string | null
  groupBy: string
  scope: string
  project: string
  projectId: string
  attribute: string | null
  state: string
  reason: string | null
  fileCount: number
  possibleCount: number
  distinctFiles: number
  files: Page<WorkFile> | Page<FileValues>
  evidencePaths: string[]
  decision: ItemDecision | null
  note: ItemNote | null
  /** Its project is left out of the conversion's scope: kept in the list, marked. */
  outOfScope?: boolean
  /** The engagement decided the item is not applicable: kept in the list, marked, never open work. */
  notApplicable?: boolean
}

/** A value-grouped item's file, with its values. A hardcoded path's value also carries its category (the LLM's) and
 * that category's decision for the engagement (38-PATH-CLASSIFICATION.md Part I). */
interface FileValues {
  filePath: string
  values: {
    value: string | null
    line: number | null
    certainty: string
    category?: string
    categoryName?: string
    decision?: string | null
    decisionSource?: string
    decisionStatus?: string | null
    /** The LLM's Recommended Target Decision for the path. */
    recommendedDecision?: string | null
    /** The code elements using the path: `Class.Method()`. */
    elements?: string[]
    /** Where the code uses the path, each place linked to the code (a config value used in code: both, one entry). */
    codeLocations?: { file: string; line: number | null; element: string | null }[]
  }[]
}

export function StoredWorkListView({ artifactId, head, localPath, withDecisions = true }: StoredViewProps & { withDecisions?: boolean }) {
  const [showAll, setShowAll] = useState(false)
  const [totals, setTotals] = useState<WorkItemTotals | null>(null)
  const summary = obj(head.summary)

  useEffect(() => {
    let live = true
    getWorkItemTotals(artifactId).then((r) => live && setTotals(r), () => live && setTotals(null))
    return () => {
      live = false
    }
  }, [artifactId])

  const occurrences = totals?.occurrence_rows ?? 0
  const possibleRows = totals?.possible_rows ?? 0
  const { workItems: found, possible } = workItemFigures(summary)
  // An item the engagement decided is not applicable is no open work: counted apart.
  const notApplicable = totals?.not_applicable_items ?? 0
  const counted = Math.max(found - notApplicable, 0)

  return (
    <div className="space-y-2">
      <div className="flex flex-wrap items-center gap-1.5">
        <Chip tone="teal" title="Item and project pairs where the item was found: the same figures as the Impact tab's">
          {workItemsLine(counted, possible)}
        </Chip>
        <Chip title="Found occurrences, one per file">
          {occurrences - possibleRows} occurrences{possibleRows > 0 ? `, plus ${possibleRows} possible` : ''}
        </Chip>
        {num(summary.not_checked) > 0 && <Chip tone="amber">{num(summary.not_checked)} not checked</Chip>}
        <Chip>{num(summary.checked_absent)} checked absent</Chip>
        {num(summary.excluded) > 0 && <Chip>{num(summary.excluded)} excluded by role</Chip>}
        {(totals?.out_of_scope_items ?? 0) > 0 && (
          <Chip tone="amber" title="Found in projects left out of the conversion's scope (the Scope tab): listed, marked, and not converted">
            {totals!.out_of_scope_items} out of scope, in {totals!.out_of_scope_projects} project{totals!.out_of_scope_projects === 1 ? '' : 's'}
          </Chip>
        )}
        {notApplicable > 0 && (
          <Chip title="Found, but the engagement decided the item is not applicable (its decision): listed, marked, and neither converted nor counted as work">
            {notApplicable} not applicable for this engagement
          </Chip>
        )}
        <div className="ml-auto flex flex-wrap items-center gap-3">
          <label className="flex items-center gap-1.5 text-[11px] text-neutral-500">
            <input type="checkbox" checked={showAll} onChange={(e) => setShowAll(e.target.checked)} />
            Show checked-absent and excluded
          </label>
        </div>
      </div>
      <PagedList<StoredWorkRow>
        load={workItems(artifactId, showAll)}
        resetKey={`${artifactId}|${showAll}`}
        noun="work items"
        placeholder="Filter by item, project or method…"
        empty={<p className="text-xs text-neutral-400">Nothing found — no work items for this repository.</p>}
      >
        {(visibleRows) => (
          <Table head={['Item', 'Scope', 'Project', 'Files', 'Detection', ...(withDecisions ? ['Decision'] : [])]} minWidth={withDecisions ? 900 : 680}>
            {visibleRows.map((row) => (
              <StoredWorkRowView
                key={`${row.itemId}|${row.project}`}
                artifactId={artifactId}
                row={row}
                localPath={localPath}
                withDecisions={withDecisions}
                repositoryId={str(head.repositoryId)}
              />
            ))}
          </Table>
        )}
      </PagedList>
    </div>
  )
}

/** The engagement a repository belongs to, for a work-list row whose paths carry categories (hardcoded paths). */
function useEngagementOf(repositoryId: string | null, wanted: boolean): string | null {
  const [engagementId, setEngagementId] = useState<string | null>(null)
  useEffect(() => {
    if (!wanted || !repositoryId) return
    let live = true
    getHardcodedPathSummary(repositoryId).then((s) => live && setEngagementId(s.engagementId), () => undefined)
    return () => {
      live = false
    }
  }, [repositoryId, wanted])
  return engagementId
}

function StoredWorkRowView({
  artifactId,
  row: g,
  localPath,
  withDecisions,
  repositoryId,
}: {
  artifactId: string
  row: StoredWorkRow
  localPath: string | null
  withDecisions: boolean
  repositoryId?: string | null
}) {
  const byValue = g.groupBy === 'source_path_and_value'
  const allPossible = g.fileCount > 0 && g.possibleCount === g.fileCount
  const mixed = g.possibleCount > 0 && !allPossible
  const fileWord = `${g.distinctFiles} file${g.distinctFiles === 1 ? '' : 's'}`
  const countLabel = byValue
    ? `${g.fileCount} value${g.fileCount === 1 ? '' : 's'} in ${fileWord}`
    : g.distinctFiles === g.fileCount
      ? `${g.fileCount} files`
      : `${g.fileCount} occurrences in ${fileWord}`
  const [decided] = useState(0)
  const files = workItemFiles(artifactId, g.projectId, g.itemId, byValue)
  const key = `${artifactId}|${g.projectId}|${g.itemId}|${decided}`
  // Hardcoded paths carry their category: the decision is taken per category (38-PATH-CLASSIFICATION.md Part I).
  const firstValues = byValue ? ((g.files as Page<FileValues>).items ?? []).flatMap((f) => f.values) : []
  const perCategory = firstValues.some((v) => v.category)
  const engagementId = useEngagementOf(repositoryId ?? null, withDecisions && perCategory)
  return (
    <Fragment>
    <tr className={`border-b border-neutral-100 align-top last:border-0 ${g.outOfScope || g.notApplicable ? 'bg-neutral-50 text-neutral-500' : ''}`}>
      <td className="min-w-[9rem] py-1.5 pr-3">
        <span className="font-medium text-neutral-800">{g.name ?? g.itemId}</span>
        {g.outOfScope && (
          <span className="ml-1.5 rounded bg-neutral-200 px-1.5 text-[11px] text-neutral-700" title="Its project is left out of the conversion's scope (the Scope tab): not converted">
            out of scope
          </span>
        )}
        {g.notApplicable && (
          <span className="ml-1.5 rounded bg-neutral-200 px-1.5 text-[11px] text-neutral-700" title="The engagement decided this item is not applicable (its decision): not converted, not counted as work">
            not applicable for this engagement
          </span>
        )}
        {g.name && <span className="block font-mono text-[11px] text-neutral-400">{g.itemId}</span>}
        {g.attribute && <span className="block text-[11px] text-neutral-500">{g.attribute}</span>}
      </td>
      <td className="py-1.5 pr-3 text-neutral-500">{g.scope}</td>
      <td className="min-w-[11rem] break-all py-1.5 pr-3 font-mono text-[11px] text-neutral-600" title={g.project}>
        {g.project.split('/').pop()}
      </td>
      <td className="break-all py-1.5 pr-3 font-mono text-[11px]">
        {g.fileCount > 0 ? (
          <>
            {g.fileCount > 1 && <span className="block text-neutral-400">{countLabel}</span>}
            {byValue ? (
              <PagedList<FileValues> load={files} resetKey={key} initial={g.files as Page<FileValues>} noun="files">
                {(visibleFiles) =>
                  visibleFiles.map(({ filePath, values }) => (
                    <div key={filePath}>
                      <SourceLink localPath={localPath} filePath={filePath} line={1} className="text-violet-700">
                        {filePath}
                      </SourceLink>
                      <LimitedList items={values} name={(v) => v.value} noun="values">
                        {(visibleValues) =>
                          visibleValues.map((v, i) => (
                            <span key={`${v.value}|${i}`} className="block pl-3 text-neutral-600">
                              <SourceLink localPath={localPath} filePath={filePath} line={v.line ?? 1} className="text-neutral-700" title={`${filePath}${v.line ? `:${v.line}` : ''}`}>
                                {perCategory ? shortValue(v.value) : (v.value ?? '(no value)')}
                              </SourceLink>
                              {v.line ? <span className="text-neutral-400">:{v.line}</span> : null}
                              {(mixed || allPossible) && <CertaintyTag certainty={v.certainty} />}
                              {v.categoryName && (
                                <span className="ml-2 font-sans text-[11px] text-neutral-500" data-testid="work-path-category">
                                  {v.categoryName}
                                </span>
                              )}
                              {perCategory && (
                                <CodeUses localPath={localPath} filePath={filePath} line={v.line} locations={v.codeLocations} />
                              )}
                            </span>
                          ))
                        }
                      </LimitedList>
                    </div>
                  ))
                }
              </PagedList>
            ) : (
              <PagedList<WorkFile> load={files} resetKey={key} initial={g.files as Page<WorkFile>} noun="occurrences">
                {(visibleFiles) =>
                  visibleFiles.map((f, i) => (
                    <span key={`${f.filePath}|${f.value}|${i}`} className="block">
                      <SourceLink localPath={localPath} filePath={f.filePath} line={f.line ?? 1} className="text-violet-700">
                        {f.filePath}
                        {f.line ? `:${f.line}` : ''}
                      </SourceLink>
                      {(mixed || allPossible) && <CertaintyTag certainty={f.certainty} />}
                      {f.value && <span className="block text-neutral-400">{f.value}</span>}
                    </span>
                  ))
                }
              </PagedList>
            )}
          </>
        ) : g.evidencePaths.length > 0 ? (
          <LimitedList items={g.evidencePaths} name={(path) => path} noun="files" className="text-neutral-500">
            {(visiblePaths) => (
              <span title="Application scope: the files whose signals made this item apply">
                {visiblePaths.map((path) => (
                  <span key={path} className="block">
                    <SourceLink localPath={localPath} filePath={path} line={1} className="text-violet-700">
                      {path}
                    </SourceLink>
                  </span>
                ))}
              </span>
            )}
          </LimitedList>
        ) : (
          <span className="text-neutral-300">{g.scope === 'application' ? 'whole project' : '—'}</span>
        )}
      </td>
      <td className="py-1.5 pr-3">
        {allPossible ? (
          <span
            className="whitespace-nowrap rounded border border-dashed border-violet-300 bg-white px-1.5 py-0.5 text-[10px] font-semibold text-violet-600"
            title="Every piece of evidence is ambiguous: the code may not use what changed. Not counted in totals by default."
          >
            possible
          </span>
        ) : (
          <span className={`whitespace-nowrap rounded border px-1.5 py-0.5 text-[10px] font-semibold ${STATE_STYLE[g.state] ?? STATE_STYLE.excluded}`}>
            {g.state.replace('_', ' ')}
          </span>
        )}
        {allPossible && <span className="block text-[11px] text-neutral-400">ambiguous evidence only</span>}
        {mixed && (
          <span className="block text-[11px] text-neutral-400">
            {g.possibleCount} of {g.fileCount} possible
          </span>
        )}
        {g.reason && <span className="block text-[11px] text-neutral-400">{g.reason}</span>}
      </td>
      {withDecisions && (perCategory ? (
        <CategoryDecisionCell values={firstValues} engagementId={engagementId} refreshToken={decided} />
      ) : (
        <ItemDecisionCell decision={g.decision} note={g.note} />
      ))}
    </tr>
    </Fragment>
  )
}

/** A detected value for the table: a long code line shortened (the full one is in the link's tooltip). */
function shortValue(value: string | null): string {
  if (value === null) return '(no value)'
  const v = value.replace(/\s+/g, ' ').trim()
  return v.length > 90 ? `${v.slice(0, 87)}…` : v
}

/** The Decision cell of the hardcoded path item: its decision per category (one item plus one category is one
 * decision, recorded in Catalog → Hardcoded path), one line per category of this row's paths. */
function CategoryDecisionCell({ values, engagementId, refreshToken }: {
  values: FileValues['values']
  engagementId: string | null
  refreshToken: number
}) {
  const [decisions, setDecisions] = useState<CategoryDecision[] | null>(null)
  useEffect(() => {
    if (!engagementId) return
    let live = true
    getPathCategoryDecisions(engagementId).then(
      (d) => live && setDecisions(d.categories),
      () => live && setDecisions([]),
    )
    return () => {
      live = false
    }
  }, [engagementId, refreshToken])
  const order = (decisions ?? []).map((d) => d.category)
  const ids = [...new Set(values.map((v) => v.category).filter((c): c is string => !!c))].sort(
    (a, b) => (order.indexOf(a) < 0 ? 999 : order.indexOf(a)) - (order.indexOf(b) < 0 ? 999 : order.indexOf(b)),
  )
  return (
    <td className="min-w-[9rem] py-1.5 text-[11px] text-neutral-500" data-testid="work-category-decisions" title="Decisions are recorded in Catalog → Hardcoded path">
      {ids.map((id) => {
        const d = decisions?.find((c) => c.category === id)
        const name = d?.categoryName ?? values.find((v) => v.category === id)?.categoryName ?? id
        return (
          <span key={id} className="block">
            <span className="text-neutral-700">{name}</span>:{' '}
            {d?.resolutionName ? (
              <span className="text-neutral-800">
                {d.resolutionName}
                {d.source === 'default' && <span className="text-neutral-400"> · default</span>}
              </span>
            ) : d?.decisionNeeded === false ? (
              'no change needed'
            ) : (
              'not decided'
            )}
            <DecisionStatus status={d?.status} />
          </span>
        )
      })}
    </td>
  )
}


/** Where the code uses a hardcoded path, under it: each code file with its lines, linked. A config value used in
 * code is one entry with both places (the meeting: "a combined single hardcoded entry"); the path's own place is
 * the line above, so it is not repeated. */
function CodeUses({ localPath, filePath, line, locations }: {
  localPath?: string | null
  filePath: string
  line: number | null
  locations?: FileValues['values'][number]['codeLocations']
}) {
  const others = (locations ?? []).filter((l) => !(l.file === filePath && l.line === line))
  if (others.length === 0) return null
  const byFile: { file: string; lines: number[] }[] = []
  for (const l of others) {
    const entry = byFile.find((f) => f.file === l.file)
    const n = l.line ?? 1
    if (entry) entry.lines.push(n)
    else byFile.push({ file: l.file, lines: [n] })
  }
  return (
    <span className="block pl-3 font-sans text-[11px] text-neutral-500" data-testid="work-path-code">
      used in{' '}
      {byFile.map((f, i) => (
        <span key={f.file} className="font-mono">
          {i > 0 && <span className="font-sans">, </span>}
          <SourceLink localPath={localPath} filePath={f.file} line={f.lines[0]} menu={false} className="text-violet-700" title={f.file}>
            {f.file.split('/').pop()}
          </SourceLink>
          {f.lines.map((n) => (
            <SourceLink key={n} localPath={localPath} filePath={f.file} line={n} menu={false} className="ml-1 text-neutral-500 hover:text-violet-700" title={`${f.file}:${n}`}>
              :{n}
            </SourceLink>
          ))}
        </span>
      ))}
    </span>
  )
}
