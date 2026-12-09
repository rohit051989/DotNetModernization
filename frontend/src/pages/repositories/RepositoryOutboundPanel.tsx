import { Fragment, useEffect, useMemo, useState } from 'react'
import { ApiError } from '../../api/client'
import { getOutboundSummary, outboundInvocations, outboundProjects } from '../../api/results'
import { CollapsibleSection, GroupedItems } from '../../components/CollapsibleSection'
import { PagedList, localPages, type PageLoader } from '../../components/PagedList'
import type { MechanismCount, OutboundSummary } from '../../types/results'
import type { LinuxVerdict, OutboundInvocation, OutboundMechanism, ProjectOutbound } from '../../types/surface'
import { SourceLink } from './SourceLink'
import { counted } from './repositoryTabs'
import { surfaceSectionId } from './surfaceSections'
import { LimitedList } from '../../components/LimitedList'

interface RepositoryOutboundPanelProps {
  repositoryId: string
  localPath: string
  refreshToken: number
  /** Linux verdicts: off for a React repository, whose calls run in the user's browser, not on the platform it moves to. */
  showLinux?: boolean
}

/** What to call a project. A React project is its package.json, which says nothing of what the project is: it is named by its
 * folder, and a package.json at the repository's root by the repository's own folder. Any other project keeps its path. */
export function projectLabel(path: string, localPath: string | null): { label: string; path: string | null } {
  const parts = path.split('/')
  if (parts[parts.length - 1].toLowerCase() !== 'package.json') return { label: path, path: null }
  if (parts.length > 1) return { label: parts[parts.length - 2], path }
  const folder = (localPath ?? '').split(/[\\/]/).filter(Boolean).pop()
  return { label: folder ? `${folder} (root)` : 'Repository root', path }
}

const MECHANISM_LABEL: Record<OutboundMechanism, string> = {
  soap_client: 'SOAP / WCF clients',
  http_client: 'HTTP clients',
  grpc_client: 'gRPC clients',
  database: 'Databases',
  message_producer: 'Message producers',
  message_consumer: 'Message consumers',
  cache: 'Caches',
  secret_store: 'Secret stores',
  file_share: 'File shares',
  smtp: 'SMTP',
  ldap: 'LDAP / directory',
}

const VERDICT_RANK: Record<LinuxVerdict, number> = { incompatible: 0, requires_change: 1, unknown: 2, compatible: 3 }

/** Unused clients sort after every used invocation and never set a group's or project's rank. */
function rank(i: OutboundInvocation): number {
  return i.usage === 'unused' ? 9 : VERDICT_RANK[i.linux_verdict]
}

const VERDICT_LABEL: Record<LinuxVerdict, string> = {
  incompatible: 'incompatible',
  requires_change: 'requires change',
  unknown: 'unknown',
  compatible: 'compatible',
}

// Part D: incompatible red, requires_change amber, unknown grey, compatible teal.
const VERDICT_STYLE: Record<LinuxVerdict, string> = {
  incompatible: 'border-red-200 bg-red-50 text-red-700',
  requires_change: 'border-amber-200 bg-amber-50 text-amber-800',
  unknown: 'border-neutral-200 bg-neutral-100 text-neutral-600',
  compatible: 'border-teal-200 bg-teal-50 text-teal-700',
}

function VerdictBadge({ verdict, reasons }: { verdict: LinuxVerdict; reasons: string[] }) {
  return (
    <span
      className={`whitespace-nowrap rounded border px-1.5 py-0.5 text-[10px] font-semibold ${VERDICT_STYLE[verdict]}`}
      title={reasons.join('\n')}
    >
      {VERDICT_LABEL[verdict]}
    </span>
  )
}

function endpointText(i: OutboundInvocation): string {
  const e = i.detail.endpoint
  if (e.resolution === 'unresolved') return e.placeholder ?? 'dynamic'
  // A path with no host (a React call to its own origin), or an endpoint known only in pieces.
  if (e.scheme === null && e.host === null) return e.fragments?.join(' … ') ?? e.path ?? ''
  const port = e.port !== null ? `:${e.port}` : ''
  return `${e.scheme ?? '?'}://${e.host ?? '?'}${port}${e.path ?? ''}`
}

function EndpointCell({ invocation }: { invocation: OutboundInvocation }) {
  const e = invocation.detail.endpoint
  return (
    <span className="flex flex-wrap items-center gap-1">
      <span className={`break-all font-mono ${e.resolution === 'unresolved' ? 'text-neutral-500' : 'text-neutral-800'}`}>{endpointText(invocation)}</span>
      {e.resolution !== 'resolved' && (
        <span
          className="rounded bg-neutral-100 px-1 text-[10px] font-medium text-neutral-500"
          title={
            e.resolution === 'unresolved'
              ? 'Waits on a placeholder, environment variable or configuration key that no file supplies. Not guessed.'
              : 'Built from literal fragments and values this step could not resolve.'
          }
        >
          {e.resolution}
        </span>
      )}
      {e.source && (
        <span className="font-mono text-[10px] text-neutral-400" title={e.source.sourceFile}>
          {e.source.keyPath}
        </span>
      )}
    </span>
  )
}

/** What kind of client, in the mechanism's own terms. */
function describe(i: OutboundInvocation): string {
  const b = i.detail.block
  switch (i.mechanism) {
    case 'soap_client':
      return [b.contract, b.binding, b.securityMode && `security ${b.securityMode}`, b.clientCredentialType && `client credential ${b.clientCredentialType}`]
        .filter(Boolean)
        .join(' · ')
    case 'http_client':
      return [b.library, b.clientName && `named "${b.clientName}"`, b.typedClient && `typed ${b.typedClient}`].filter(Boolean).join(' · ')
    case 'grpc_client':
      return b.contract ? `contract ${b.contract}` : 'contract not identified'
    case 'database':
      return [b.name ?? '(unnamed)', b.provider, `auth ${b.authentication}`, b.localDb && 'LocalDB'].filter(Boolean).join(' · ')
    case 'message_producer':
    case 'message_consumer':
      return [
        b.transport,
        b.topics && b.topics.length > 0 && `topics ${b.topics.join(', ')}`,
        b.transport === 'kafka' ? `SASL ${b.authentication}` : `auth ${b.authentication}`,
      ]
        .filter(Boolean)
        .join(' · ')
    case 'cache':
    case 'secret_store':
      return b.provider ?? ''
    case 'file_share':
      return b.share ?? ''
    case 'smtp':
      return b.usesDefaultCredentials ? 'default (Windows) credentials' : ''
    case 'ldap':
      return b.api ?? ''
  }
}

function SubLine({ invocation }: { invocation: OutboundInvocation }) {
  const b = invocation.detail.block
  const notes: string[] = []
  if (b.bindingSource) notes.push(`binding from ${b.bindingSource.replace('_', ' ')}`)
  if (b.clientSource === 'generated') notes.push('generated proxy')
  if (b.clientSource === 'config_only') notes.push('declared in config only')
  if (b.via) notes.push(`built in ${b.via}`)
  if (b.authenticationSource) notes.push(`SASL from ${b.authenticationSource}`)
  return (
    <>
      {notes.length > 0 && <p className="text-[11px] text-neutral-400">{notes.join(' · ')}</p>}
      {b.condition && <p className="text-[11px] text-neutral-400">only if {b.condition}</p>}
    </>
  )
}

function Credentials({ invocation }: { invocation: OutboundInvocation }) {
  if (invocation.credentials.length === 0) {
    return invocation.auth_declared === 'none_declared' ? (
      <span className="text-[11px] text-amber-700" title="Declared as presenting no client credential">none declared</span>
    ) : (
      <span className="text-neutral-300" title="No credential visible in source or config: not assessed">—</span>
    )
  }
  return (
    <LimitedList items={invocation.credentials} name={(c) => [c.kind, c.keyPath]} noun="credentials">
      {(shown) => (
    <span className="flex flex-wrap gap-1">
      {shown.map((c) => (
        <span
          key={`${c.kind}|${c.keyPath ?? ''}|${c.declaredAt ?? ''}`}
          className="rounded bg-neutral-100 px-1.5 py-0.5 text-[11px] text-neutral-700"
          title={[c.keyPath && `key ${c.keyPath}`, c.sourceFile, c.declaredAt && `set at ${c.declaredAt}`].filter(Boolean).join('\n') || undefined}
        >
          {c.kind.replace('_', ' ')}
          {c.keyPath && <span className="font-mono text-neutral-400"> {c.keyPath}</span>}
        </span>
      ))}
    </span>
      )}
    </LimitedList>
  )
}

function CallSites({ invocation, localPath }: { invocation: OutboundInvocation; localPath: string | null }) {
  const sites = invocation.call_sites
  if (sites.length === 0) return null
  const fileName = (path: string) => path.split('/').pop()
  const constructions = invocation.construction_sites ?? []
  return (
    <span className="text-[11px]">
      <LimitedList items={sites} name={(c) => c.filePath} noun="call sites" className="font-sans">
        {(shown) =>
          shown.map((c) => (
            <SourceLink
              key={`${c.filePath}:${c.lineStart}`}
              localPath={localPath}
              filePath={c.filePath}
              line={c.lineStart}
              className="block font-mono text-violet-700"
              title={c.filePath}
            >
              {fileName(c.filePath)}:{c.lineStart}
            </SourceLink>
          ))
        }
      </LimitedList>
      {constructions.length > 0 && (
        <span className="block text-[10px] text-neutral-400">
          created at{' '}
          {constructions.map((c, i) => (
            <Fragment key={`${c.filePath}:${c.lineStart}`}>
              {i > 0 && ', '}
              <SourceLink localPath={localPath} filePath={c.filePath} line={c.lineStart} className="font-mono" title={c.filePath}>
                {fileName(c.filePath) === fileName(sites[0].filePath) ? '' : fileName(c.filePath)}:{c.lineStart}
              </SourceLink>
            </Fragment>
          ))}
        </span>
      )}
    </span>
  )
}

function Bindings({ invocation, showLinux }: { invocation: OutboundInvocation; showLinux: boolean }) {
  const [open, setOpen] = useState(false)
  const bindings = invocation.environment_bindings
  if (bindings.length === 0) return null
  const hosts = new Set(bindings.map((b) => `${b.host ?? b.placeholder}:${b.port ?? ''}${b.authentication ?? ''}`))
  const verdicts = new Set(bindings.map((b) => b.linuxVerdict))
  return (
    <div className="mt-1">
      <button type="button" onClick={() => setOpen((v) => !v)} className="text-[11px] text-violet-600 hover:underline">
        {open ? '▾' : '▸'} {bindings.length} environment binding{bindings.length === 1 ? '' : 's'}
        {showLinux && verdicts.size > 1 ? (
          <span className="font-medium text-neutral-600"> — verdicts differ by environment</span>
        ) : (
          hosts.size > 1 && <span className="text-neutral-400"> — values differ</span>
        )}
      </button>
      {open && (
        <LimitedList items={bindings} name={(b) => [b.environment, b.host, b.placeholder, b.sourceFile, b.keyPath]} noun="environment bindings">
          {(shown) => (
        <table className="mt-1 w-full text-left text-[11px]">
          <tbody>
            {shown.map((b) => (
              <tr key={`${b.environment}|${b.sourceFile}|${b.keyPath}`} className="border-t border-neutral-100">
                {showLinux && <td className="py-0.5 pr-2">{b.linuxVerdict && <VerdictBadge verdict={b.linuxVerdict} reasons={b.linuxReasons} />}</td>}
                <td className="py-0.5 pr-2 font-medium text-neutral-600">{b.environment}</td>
                <td className="break-all py-0.5 pr-2 font-mono text-neutral-800">
                  {b.resolution === 'unresolved'
                    ? <span className="text-neutral-500">{b.placeholder ?? 'unresolved'}</span>
                    : `${b.scheme ?? '?'}://${b.host ?? '?'}${b.port !== null ? `:${b.port}` : ''}${b.path ?? ''}`}
                </td>
                <td className="py-0.5 pr-2 text-neutral-500" title={(showLinux && b.linuxReasons.join('\n')) || undefined}>
                  {b.authentication ?? ''}
                </td>
                <td className="break-all py-0.5 font-mono text-neutral-400" title={b.sourceFile}>
                  {b.sourceFile.split('/').pop()} · {b.keyPath}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
          )}
        </LimitedList>
      )}
    </div>
  )
}

function UnusedBadge() {
  return (
    <span
      className="whitespace-nowrap rounded border border-dashed border-neutral-300 px-1.5 py-0.5 text-[10px] font-semibold text-neutral-500"
      title="Constructed nowhere and configured nowhere: dead code making no outbound call. Kept in the inventory, left out of every count, and not a dependency for the endpoint register."
    >
      unused
    </span>
  )
}

function InvocationRow({ invocation, localPath, showLinux }: { invocation: OutboundInvocation; localPath: string | null; showLinux: boolean }) {
  const unused = invocation.usage === 'unused'
  return (
    <tr className={`border-b border-neutral-100 align-top last:border-0 ${unused ? 'opacity-60' : ''}`}>
      {showLinux && (
        <td className="py-1.5 pr-3">
          {unused ? <UnusedBadge /> : <VerdictBadge verdict={invocation.linux_verdict} reasons={invocation.linux_reasons} />}
        </td>
      )}
      <td className="py-1.5 pr-3">
        {!showLinux && unused && <UnusedBadge />}
        <EndpointCell invocation={invocation} />
        <p className="text-[11px] text-neutral-600">
          {describe(invocation)}
          {invocation.confidence < 1 && (
            <span className="ml-1 text-neutral-400" title={invocation.confidence_reasons.join('\n')}>
              ({invocation.confidence.toFixed(2)})
            </span>
          )}
        </p>
        <SubLine invocation={invocation} />
        {showLinux && <p className="text-[11px] text-neutral-500">{invocation.linux_reasons.join(' · ')}</p>}
        <Bindings invocation={invocation} showLinux={showLinux} />
      </td>
      <td className="py-1.5 pr-3">
        <Credentials invocation={invocation} />
      </td>
      <td className="whitespace-nowrap py-1.5 text-right">
        <CallSites invocation={invocation} localPath={localPath} />
      </td>
    </tr>
  )
}

/** A project of the outbound list, without its invocations: its counts and its mechanisms (with how many and the worst
 * verdict among them), each listed a page at a time. */
export type OutboundProject = Omit<ProjectOutbound, 'invocations'> & { invocation_count: number; mechanisms: MechanismCount[] }

/** Where the outbound lists come from: the server a page at a time (the repository page), or a whole artifact in hand
 * (an execution's artifact viewer). */
export interface OutboundSource {
  key: string
  projects: PageLoader<OutboundProject>
  without: PageLoader<OutboundProject>
  invocations: (projectId: string, mechanism: string) => PageLoader<OutboundInvocation>
}

function serverOutboundSource(repositoryId: string, refreshToken: number): OutboundSource {
  return {
    key: `${repositoryId}|${refreshToken}`,
    projects: outboundProjects(repositoryId, true),
    without: outboundProjects(repositoryId, false),
    invocations: (projectId, mechanism) => outboundInvocations(repositoryId, projectId, mechanism),
  }
}

/** The same lists over an inventory in hand, paged in memory, in the server's order. */
export function localOutboundSource(projects: ProjectOutbound[], key: string): OutboundSource {
  const strip = (p: ProjectOutbound): OutboundProject => {
    const groups = new Map<string, MechanismCount>()
    for (const i of p.invocations) {
      const g = groups.get(i.mechanism) ?? { mechanism: i.mechanism, count: 0, worst_rank: 9 }
      groups.set(i.mechanism, { ...g, count: g.count + 1, worst_rank: Math.min(g.worst_rank, rank(i)) })
    }
    const { invocations, ...rest } = p
    return { ...rest, invocation_count: invocations.length, mechanisms: [...groups.values()] }
  }
  const worst = (p: ProjectOutbound) => Math.min(...p.invocations.map(rank))
  const withInvocations = projects
    .filter((p) => p.invocations.length > 0)
    .sort((a, b) => worst(a) - worst(b) || a.project_path.localeCompare(b.project_path))
  const byId = new Map(projects.map((p) => [p.project_id, p]))
  return {
    key,
    projects: localPages(withInvocations.map(strip), (p) => p.project_path),
    without: localPages(projects.filter((p) => p.invocations.length === 0).map(strip), (p) => p.project_path),
    invocations: (projectId, mechanism) =>
      localPages((byId.get(projectId)?.invocations ?? []).filter((i) => i.mechanism === mechanism), (i) => [endpointText(i), describe(i)]),
  }
}

/** Mechanism groups, worst verdict first; within a group the server's order (used before unused, incompatible
 * first), a page at a time. */
function MechanismGroups({ project, source, localPath, showLinux }: { project: OutboundProject; source: OutboundSource; localPath: string | null; showLinux: boolean }) {
  const ordered = [...project.mechanisms].sort(
    (a, b) => a.worst_rank - b.worst_rank || (MECHANISM_LABEL[a.mechanism as OutboundMechanism] ?? a.mechanism).localeCompare(MECHANISM_LABEL[b.mechanism as OutboundMechanism] ?? b.mechanism),
  )
  return (
    <div className="space-y-3">
      {ordered.map(({ mechanism, count }) => (
        <div key={mechanism}>
          <h5 className="mb-1 text-[11px] font-semibold uppercase tracking-wide text-neutral-400">
            {MECHANISM_LABEL[mechanism as OutboundMechanism] ?? mechanism} <span className="font-normal normal-case">({count})</span>
          </h5>
          <PagedList<OutboundInvocation> load={source.invocations(project.project_id, mechanism)} resetKey={`${source.key}|${project.project_id}|${mechanism}`} noun="invocations">
            {(shown) => (
              <div className="overflow-x-auto">
                <table className="w-full text-left text-xs">
                  <thead className="text-neutral-400">
                    <tr className="border-b border-neutral-200">
                      {showLinux && <th className="w-28 py-1 pr-3 font-medium">Linux</th>}
                      <th className="py-1 pr-3 font-medium">Endpoint</th>
                      <th className="py-1 pr-3 font-medium">Credentials</th>
                      <th className="py-1 text-right font-medium">Called from</th>
                    </tr>
                  </thead>
                  <tbody>
                    {shown.map((i) => (
                      <InvocationRow key={i.id} invocation={i} localPath={localPath} showLinux={showLinux} />
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </PagedList>
        </div>
      ))}
    </div>
  )
}

/** One project's invocations grouped by mechanism, incompatible first.
 * Shared by the repository Surface panel and the
 * outbound-invocation-inventory artifact renderer. */
export function OutboundProjectPanel({ project, source, localPath, showLinux = true }: { project: OutboundProject; source: OutboundSource; localPath: string | null; showLinux?: boolean }) {
  const incompatible = showLinux ? (project.count_by_verdict.incompatible ?? 0) : 0
  const requiresChange = showLinux ? (project.count_by_verdict.requires_change ?? 0) : 0
  const used = project.invocation_count - project.unused_count
  const [open, setOpen] = useState(incompatible > 0)
  return (
    <div className="rounded border border-neutral-200">
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        className="flex w-full flex-wrap items-center justify-between gap-x-3 gap-y-1 px-3 py-2 text-left hover:bg-neutral-50"
      >
        <span className="break-all font-mono text-xs text-neutral-800" title={projectLabel(project.project_path, localPath).path ?? undefined}>
          {projectLabel(project.project_path, localPath).label}
        </span>
        <span className="flex flex-wrap items-center gap-2 text-xs text-neutral-400">
          {used} invocation{used === 1 ? '' : 's'}
          {project.unused_count > 0 && <span>{project.unused_count} unused</span>}
          {incompatible > 0 && <span className="font-semibold text-red-700">{incompatible} incompatible</span>}
          {requiresChange > 0 && <span className="font-semibold text-amber-700">{requiresChange} requires change</span>}
          <span>{open ? '▾' : '▸'}</span>
        </span>
      </button>
      {open && (
        <div className="border-t border-neutral-100 px-3 py-3">
          <MechanismGroups project={project} source={source} localPath={localPath} showLinux={showLinux} />
        </div>
      )}
    </div>
  )
}

/** The outbound projects: a panel per project with invocations, the most incompatible first, a page at a time, then
 * one grouped line for every other project. */
export function OutboundProjectList({ source, withInvocations, without, localPath, showLinux = true }: { source: OutboundSource; withInvocations: number; without: number; localPath: string | null; showLinux?: boolean }) {
  return (
    <div className="space-y-2">
      {withInvocations === 0 && <p className="text-sm text-neutral-400">No outbound invocations found in any project.</p>}
      {withInvocations > 0 && (
        <PagedList<OutboundProject> load={source.projects} resetKey={`${source.key}|invocations`} noun="projects">
          {(shown) => (
            <div className="space-y-2">
              {shown.map((project) => (
                <OutboundProjectPanel key={project.project_id} project={project} source={source} localPath={localPath} showLinux={showLinux} />
              ))}
            </div>
          )}
        </PagedList>
      )}
      {without > 0 && (
        <GroupedItems label={`${without} project${without === 1 ? '' : 's'} with no outbound invocations`}>
          <PagedList<OutboundProject> load={source.without} resetKey={`${source.key}|without`} noun="projects">
            {(rows) => (
              <ul className="space-y-0.5 text-xs text-neutral-500">
                {rows.map((w) => (
                  <li key={w.project_id}>
                    <span className="break-all font-mono" title={projectLabel(w.project_path, localPath).path ?? undefined}>{projectLabel(w.project_path, localPath).label}</span>
                    {w.status !== 'SCANNED' && <span className="text-neutral-400"> — {w.skip_reason ?? w.status.toLowerCase()}</span>}
                  </li>
                ))}
              </ul>
            )}
          </PagedList>
        </GroupedItems>
      )}
    </div>
  )
}

function Stat({ label, value, verdict }: { label: string; value: number; verdict?: LinuxVerdict }) {
  const tone = verdict && value > 0 ? VERDICT_STYLE[verdict] : 'border-neutral-200 bg-neutral-50 text-neutral-900'
  return (
    <div className={`rounded border px-3 py-2 ${tone}`}>
      <p className="text-xs font-medium uppercase tracking-wide opacity-70">{label}</p>
      <p className="text-lg font-semibold">{value}</p>
    </div>
  )
}

/** Outbound — 29-ENTRY-POINT-AND-OUTBOUND-INVENTORIES.md Part D: step 5's
 * invocations grouped by mechanism, a verdict badge on each, environment
 * bindings expandable, incompatible first. */
export function RepositoryOutboundPanel({ repositoryId, localPath, refreshToken, showLinux = true }: RepositoryOutboundPanelProps) {
  const [inventory, setInventory] = useState<OutboundSummary | null>(null)
  const [notScanned, setNotScanned] = useState(false)
  const [failed, setFailed] = useState(false)
  const [loading, setLoading] = useState(true)
  const source = useMemo(() => serverOutboundSource(repositoryId, refreshToken), [repositoryId, refreshToken])

  useEffect(() => {
    let cancelled = false
    setLoading(true)
    setNotScanned(false)
    setFailed(false)
    getOutboundSummary(repositoryId)
      .then((result) => {
        if (!cancelled) setInventory(result)
      })
      .catch((err) => {
        if (cancelled) return
        if (err instanceof ApiError && err.status === 409) setNotScanned(true)
        else setFailed(true)
      })
      .finally(() => {
        if (!cancelled) setLoading(false)
      })
    return () => {
      cancelled = true
    }
  }, [repositoryId, refreshToken])

  const used = inventory ? inventory.invocation_count - inventory.unused_count : 0
  const incompatible = showLinux ? (inventory?.count_by_verdict.incompatible ?? 0) : 0
  const requiresChange = showLinux ? (inventory?.count_by_verdict.requires_change ?? 0) : 0
  const summary = loading
    ? 'loading…'
    : failed
      ? 'could not be loaded'
      : notScanned || !inventory
        ? 'not scanned yet'
        : `${inventory.project_count} project${inventory.project_count === 1 ? '' : 's'}, ${inventory.projects_with_invocations} with outbound calls · ` +
          `${used} invocation${used === 1 ? '' : 's'}` +
          (incompatible > 0 ? `, ${incompatible} incompatible` : '') +
          (requiresChange > 0 ? `, ${requiresChange} requires change` : '')

  return (
    <CollapsibleSection
      id={surfaceSectionId(repositoryId, 'outbound')}
      title="Outbound"
      count={inventory ? counted(used, 'invocation') : undefined}
      summary={summary}
      rowCount={inventory ? inventory.project_count : undefined}
      persist="browser"
      variant="nested"
    >
      <p className="mb-2 text-xs text-neutral-500">What this repository calls.</p>
      {loading ? (
        <p className="text-sm text-neutral-400">Loading outbound invocations…</p>
      ) : failed ? (
        <p className="text-sm text-red-600">Could not load the outbound-invocation inventory.</p>
      ) : notScanned || !inventory ? (
        <div className="rounded border border-dashed border-neutral-200 bg-neutral-50 p-4 text-sm text-neutral-500">
          The outbound-invocation inventory (outbound-invocation-inventory) hasn't run for this repository yet.
        </div>
      ) : (
        <div className="space-y-3">
          {showLinux ? (
            <>
              <div className="grid grid-cols-2 gap-2 sm:grid-cols-3">
                <Stat label="Invocations" value={inventory.invocation_count - inventory.unused_count} />
                <Stat label="Incompatible" value={inventory.count_by_verdict.incompatible ?? 0} verdict="incompatible" />
                <Stat label="Requires change" value={inventory.count_by_verdict.requires_change ?? 0} verdict="requires_change" />
                <Stat label="Unknown" value={inventory.count_by_verdict.unknown ?? 0} verdict="unknown" />
                <Stat label="Compatible" value={inventory.count_by_verdict.compatible ?? 0} verdict="compatible" />
                <Stat label="Unused (not counted)" value={inventory.unused_count} />
              </div>
              <p className="text-[11px] text-neutral-400">
                Linux verdict per invocation, the worst of its environments; expand the bindings for each environment's own verdict — the answer for a
                migration target. Hover a badge for its reasons. Unused clients (constructed and configured nowhere) are listed last and counted nowhere. Endpoints are normalised — scheme, host, port, path; credentials in a URL,
                its query and fragment are never stored — and a value from configuration shows its key, with one binding per environment file.
                Credentials are shown by kind and key path only. {inventory.auth_declared_scope}
              </p>
            </>
          ) : (
            <>
              <div className="grid grid-cols-2 gap-2 sm:grid-cols-3">
                <Stat label="Invocations" value={inventory.invocation_count - inventory.unused_count} />
              </div>
              <p className="text-[11px] text-neutral-400">
                Calls the code makes from the user's browser. Endpoints are normalised — scheme, host, port, path; a path with no host is a call
                to the application's own origin.
              </p>
            </>
          )}
          <OutboundProjectList
            source={source}
            withInvocations={inventory.projects_with_invocations}
            without={inventory.project_count - inventory.projects_with_invocations}
            localPath={localPath}
            showLinux={showLinux}
          />
        </div>
      )}
    </CollapsibleSection>
  )
}
