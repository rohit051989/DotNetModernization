import { useEffect, useMemo, useState } from 'react'
import { ApiError } from '../../api/client'
import { entryPointProjects, entryPoints, getEntryPointSummary } from '../../api/results'
import { CollapsibleSection, GroupedItems, SectionGroup } from '../../components/CollapsibleSection'
import { LimitedList } from '../../components/LimitedList'
import { PagedList, localPages, type PageLoader } from '../../components/PagedList'
import type { EntryPointSummary, KindCount } from '../../types/results'
import { RepositoryBackendReachPanel } from './RepositoryBackendReachPanel'
import { RepositoryOutboundPanel } from './RepositoryOutboundPanel'
import { SourceLink } from './SourceLink'
import { HardcodedPathsSection } from './structure/HardcodedPaths'
import { counted } from './repositoryTabs'
import { SURFACE_SECTIONS, surfaceSectionId } from './surfaceSections'
import type { EntryClass, EntryPoint, EntryPointKind, HttpDetail, HttpParameter, ProjectEntryPoints, WcfEndpoint } from '../../types/surface'

interface RepositorySurfaceSectionProps {
  repositoryId: string
  /** The repository's path on this machine — source links open the
   * handler in the person's editor, which only works on the machine that registered it
   * (the single-operator model; CLAUDE.md "Operating model"). */
  localPath: string
  refreshToken: number
  /** A React repository has no inbound entry points and no backend reach: only what its code calls, without Linux
   * verdicts, since those calls run in the user's browser. */
  outboundOnly?: boolean
}

const KIND_LABEL: Record<EntryPointKind, string> = {
  http_controller_action: 'HTTP — controller actions',
  http_minimal_api: 'HTTP — minimal APIs',
  razor_page: 'HTTP — Razor Pages',
  blazor_component: 'Blazor routable components',
  azure_function: 'Azure Functions',
  http_handler: 'HTTP handlers and modules',
  global_asax: 'Global.asax events',
  owin_startup: 'OWIN startup',
  windows_service: 'Windows services',
  desktop_app: 'Desktop applications',
  wcf_operation: 'WCF operations',
  asmx_web_method: 'ASMX web methods',
  grpc_service_method: 'gRPC service methods',
  signalr_hub_method: 'SignalR hub methods',
  message_consumer: 'Message consumers',
  hosted_service: 'Hosted services',
  scheduled_job: 'Scheduled jobs',
  console_main: 'Console / desktop mains',
  webforms_page: 'WebForms pages',
}

const KIND_ORDER = Object.keys(KIND_LABEL) as EntryPointKind[]

const VERB_STYLE: Record<string, string> = {
  GET: 'bg-sky-50 text-sky-700 border-sky-200',
  POST: 'bg-emerald-50 text-emerald-700 border-emerald-200',
  PUT: 'bg-amber-50 text-amber-700 border-amber-200',
  PATCH: 'bg-amber-50 text-amber-700 border-amber-200',
  DELETE: 'bg-red-50 text-red-700 border-red-200',
}

function isHttpKind(kind: string): boolean {
  return kind === 'http_controller_action' || kind === 'http_minimal_api' || kind === 'razor_page'
}

function isHttp(entry: EntryPoint): boolean {
  return isHttpKind(entry.kind)
}

/** A project of the inbound list, without its entry points: its counts, and the kinds its entry points are grouped
 * in, each listed a page at a time. */
export type InboundProject = Omit<ProjectEntryPoints, 'entry_points'> & { kinds: KindCount[] }

/** Where the inbound lists come from: the server, a page at a time (the repository page), or a whole artifact in hand
 * (an execution's artifact viewer). `key` names what they are of, so they start again when it changes. */
export interface InboundSource {
  key: string
  projects: PageLoader<InboundProject>
  noRequestProjects: PageLoader<InboundProject>
  entries: (projectId: string, entryClass: EntryClass, kind: string) => PageLoader<EntryPoint>
}

export function serverInboundSource(repositoryId: string, refreshToken: number): InboundSource {
  return {
    key: `${repositoryId}|${refreshToken}`,
    projects: entryPointProjects(repositoryId, true),
    noRequestProjects: entryPointProjects(repositoryId, false),
    entries: (projectId, entryClass, kind) => entryPoints(repositoryId, projectId, entryClass, kind),
  }
}

/** The same lists over an inventory in hand, paged in memory. */
export function localInboundSource(projects: ProjectEntryPoints[], key: string): InboundSource {
  const strip = (p: ProjectEntryPoints): InboundProject => {
    const counts = new Map<string, KindCount>()
    for (const e of p.entry_points) {
      const id = `${e.entry_class}|${e.kind}`
      counts.set(id, { entry_class: e.entry_class, kind: e.kind, count: (counts.get(id)?.count ?? 0) + 1 })
    }
    const { entry_points: _entries, ...rest } = p
    void _entries
    return { ...rest, kinds: [...counts.values()] }
  }
  const byId = new Map(projects.map((p) => [p.project_id, p]))
  return {
    key,
    // A project matches by its path or by any of its entry points (an operation, a verb, a route).
    projects: localPages(projects.filter((p) => p.request_entry_point_count > 0).map(strip), (p) => projectNames(byId.get(p.project_id))),
    noRequestProjects: localPages(projects.filter((p) => p.request_entry_point_count === 0).map(strip), (p) => projectNames(byId.get(p.project_id))),
    entries: (projectId, entryClass, kind) =>
      localPages((byId.get(projectId)?.entry_points ?? []).filter((e) => e.entry_class === entryClass && e.kind === kind), entryNames),
  }
}

/** What the project filter matches of a project: its path and what its entry points show. */
function projectNames(project: ProjectEntryPoints | undefined): string[] {
  return project ? [project.project_path, ...project.entry_points.flatMap(entryNames)] : []
}

/** What a person sees of an entry point: its handler, and its route or description. */
function entryNames(entry: EntryPoint): string[] {
  const handler = entry.handler_member ? `${entry.handler_type}.${entry.handler_member}` : entry.handler_type
  const http = isHttp(entry) ? (entry.detail as HttpDetail) : null
  return [handler, http ? `${http.verb} /${http.routeTemplate ?? ''}` : describe(entry)]
}

function HandlerLink({ entry, localPath }: { entry: EntryPoint; localPath: string | null }) {
  const label = entry.handler_member ? `${entry.handler_type}.${entry.handler_member}` : entry.handler_type
  return (
    <SourceLink
      localPath={localPath}
      filePath={entry.file_path}
      line={entry.line_start}
      title={`${entry.file_path}:${entry.line_start}–${entry.line_end}`}
      className="font-mono text-violet-700"
    >
      {label}
    </SourceLink>
  )
}

/** A registered framework or package type: kept for the move to
 * middleware, but it migrates through its package, not by rewriting. */
function OriginMark({ entry }: { entry: EntryPoint }) {
  if (entry.origin !== 'framework') return null
  return (
    <span
      title="Framework or package type the application only registers — migrates through its package's own path, not by rewriting"
      className="ml-1 rounded bg-neutral-100 px-1 text-[10px] font-medium text-neutral-500"
    >
      framework
    </span>
  )
}

function ConfidenceMark({ entry }: { entry: EntryPoint }) {
  if (entry.confidence >= 1) return null
  return (
    <span
      title={entry.confidence_reasons.join('\n')}
      className={`ml-1 cursor-help rounded px-1 text-[10px] font-medium ${
        entry.confidence < 0.7 ? 'bg-amber-100 text-amber-800' : 'bg-neutral-100 text-neutral-500'
      }`}
    >
      {entry.confidence.toFixed(1)}
    </span>
  )
}

/** A review prompt, not a finding: authentication in front of the code —
 * an API gateway, an access manager injecting headers — is invisible here. */
function NoDeclaredAuthFlag() {
  return (
    <span
      title="No authentication declared in source or config, or declared waived ([AllowAnonymous], no WCF client credential). Gateway, proxy and header-based authentication are not visible to static analysis — review how this is protected."
      className="whitespace-nowrap rounded border border-amber-200 bg-amber-50 px-1.5 py-0.5 text-[10px] font-semibold text-amber-800"
    >
      no declared auth
    </span>
  )
}

function Parameters({ parameters }: { parameters: HttpParameter[] }) {
  if (parameters.length === 0) return <span className="text-neutral-300">—</span>
  return (
    <span className="flex flex-wrap gap-1">
      {parameters.map((p) => {
        const source = p.source === 'inferred' ? (p.inferredSource ? `${p.inferredSource}?` : '?') : p.source
        return (
          <span
            key={p.name}
            title={`${p.type ?? 'untyped'} ${p.name} — ${
              p.source === 'inferred'
                ? p.inferredSource
                  ? `inferred from convention: ${p.inferredSource}`
                  : 'binding source not decidable syntactically'
                : `[From${p.source[0].toUpperCase()}${p.source.slice(1)}]`
            }`}
            className="rounded bg-neutral-100 px-1.5 py-0.5 font-mono text-[11px] text-neutral-700"
          >
            {p.name}
            <span className="text-neutral-400">:{source}</span>
          </span>
        )
      })}
    </span>
  )
}

function RouteCell({ http }: { http: HttpDetail }) {
  if (http.routeTemplate !== null) {
    return (
      <span className="font-mono text-neutral-800" title={http.pageFile ?? undefined}>
        /{http.routeTemplate}
        {http.pageHandler && <span className="text-neutral-400">?handler={http.pageHandler}</span>}
      </span>
    )
  }
  if (http.routing === 'conventional') {
    return (
      <span className="text-neutral-400" title="No attribute routing: the route comes from the conventional route table, recorded below. Not guessed.">
        conventional
        <span className="font-mono text-neutral-500"> · {http.controller}/{http.action}</span>
      </span>
    )
  }
  return (
    <span className="text-amber-700" title={http.groupPrefix?.expression ? `MapGroup prefix: ${http.groupPrefix.expression}` : undefined}>
      unresolved
      {http.mappedTemplate !== null && <span className="font-mono"> · …/{http.mappedTemplate.replace(/^\//, '')}</span>}
    </span>
  )
}

function HttpRouteTable({ load, resetKey, localPath }: { load: PageLoader<EntryPoint>; resetKey: string; localPath: string | null }) {
  return (
    <PagedList load={load} resetKey={resetKey} noun="routes">
      {(shown) => (
    <div className="overflow-x-auto">
      <table className="w-full text-left text-xs">
        <thead className="text-neutral-400">
          <tr className="border-b border-neutral-200">
            <th className="py-1.5 pr-3 font-medium">Verb</th>
            <th className="py-1.5 pr-3 font-medium">Route</th>
            <th className="py-1.5 pr-3 font-medium">Handler</th>
            <th className="py-1.5 pr-3 font-medium">Parameters</th>
            <th className="py-1.5 font-medium">Authorisation</th>
          </tr>
        </thead>
        <tbody>
          {shown.map((entry) => {
            const http = entry.detail as HttpDetail
            return (
              <tr key={entry.id} className={`border-b border-neutral-100 align-top ${entry.auth_declared === 'none_declared' ? 'bg-amber-50/40' : ''}`}>
                <td className="py-1.5 pr-3">
                  <span className={`rounded border px-1.5 py-0.5 font-mono text-[11px] font-semibold ${VERB_STYLE[http.verb] ?? 'border-neutral-200 bg-neutral-50 text-neutral-600'}`}>
                    {http.verb}
                  </span>
                </td>
                <td className="py-1.5 pr-3">
                  <RouteCell http={http} />
                  <ConfidenceMark entry={entry} />
                </td>
                <td className="py-1.5 pr-3">
                  {entry.handler_member === null && entry.kind === 'razor_page' ? (
                    <span className="font-mono text-neutral-600" title="The page renders on GET with no handler method">
                      <HandlerLink entry={entry} localPath={localPath} />
                      <span className="ml-1 text-[10px] text-neutral-400">(no handler)</span>
                    </span>
                  ) : (
                    <HandlerLink entry={entry} localPath={localPath} />
                  )}
                  {http.handlerForm === 'lambda' && <span className="ml-1 text-[10px] text-neutral-400">(lambda)</span>}
                </td>
                <td className="py-1.5 pr-3">
                  <Parameters parameters={http.parameters} />
                </td>
                <td className="py-1.5">
                  <span className="flex flex-wrap items-center gap-1">
                    {entry.auth_declared === 'none_declared' && <NoDeclaredAuthFlag />}
                    {http.authorisation ? (
                      <span className="font-mono text-[11px] text-neutral-600">{http.authorisation}</span>
                    ) : (
                      entry.auth_declared !== 'none_declared' && <span className="text-neutral-300">—</span>
                    )}
                  </span>
                </td>
              </tr>
            )
          })}
        </tbody>
      </table>
    </div>
      )}
    </PagedList>
  )
}

/** One line describing a non-HTTP entry point's kind-specific block. */
function describe(entry: EntryPoint): string {
  const d = entry.detail as Record<string, unknown>
  const text = (value: unknown) => (value === null || value === undefined ? '' : String(value))
  switch (entry.kind) {
    case 'wcf_operation':
      return `${text(d.contract)}.${text(d.operation)}${d.isOneWay ? ' (one-way)' : ''}${d.hostedBy ? '' : ' · no .svc, ServiceHost or CoreWCF host found'}`
    case 'asmx_web_method':
      return `${text(d.servicePath)} → ${text(d.method)}`
    case 'webforms_page':
      return text(d.pagePath)
    case 'grpc_service_method':
      return text(d.fullMethod) || `${text(d.service)}/${text(d.method)} (no .proto found)`
    case 'signalr_hub_method':
      return `${d.hubRoute ? `/${text(d.hubRoute)}` : text(d.hub)} → ${text(d.method)}`
    case 'message_consumer': {
      const sources = (d.sources as string[] | undefined) ?? []
      return `${text(d.transport)} · ${sources.length > 0 ? sources.join(', ') : 'source unresolved'}${d.hostedService ? ' · in a hosted service' : ''}`
    }
    case 'scheduled_job':
      return [text(d.scheduler), d.jobId ? `"${text(d.jobId)}"` : '', text(d.expression)].filter(Boolean).join(' · ')
    case 'hosted_service':
      return `${text(d.serviceBase)}${d.registered ? ' · registered with AddHostedService' : ''}`
    case 'windows_service':
      return `${d.serviceName ? `"${text(d.serviceName)}" · ` : ''}${((d.hooks as string[]) ?? []).join(', ') || 'no lifecycle overrides'}${d.runAt ? ` · run at ${text(d.runAt)}` : ''}`
    case 'http_handler':
      return `${text(d.role)} ${text(d.typeName)}${d.path ? ` · ${text(d.path)}` : ''}${d.verb ? ` (${text(d.verb)})` : ''}${d.inRepository ? '' : ' · framework/package type'}${d.registeredAt ? ` · registered at ${text(d.registeredAt)}` : ''}`
    case 'global_asax':
      return `${text(d.event)} · ${text(d.scope)} scope`
    case 'owin_startup':
      return `declared by ${text(d.declaredBy).replace('_', ' ')}${((d.middleware as string[]) ?? []).length ? ` · middleware: ${((d.middleware as string[]) ?? []).join(' → ')}` : ''}`
    case 'blazor_component':
      return `${text(d.route)}${d.authorisation ? ` · ${text(d.authorisation)}` : ''}`
    case 'azure_function':
      return `"${text(d.functionName)}" · ${text(d.trigger) || 'trigger unknown'}${d.authorizationLevel ? ` (${text(d.authorizationLevel)})` : ''}${d.route ? ` · /${text(d.route)}` : ''} · ${text(d.model).replace('_', '-')}`
    case 'desktop_app':
      return `${text(d.framework) === 'wpf' ? 'WPF' : 'WinForms'}${d.mainWindow ? ` · ${text(d.mainWindow)}` : ''}`
    case 'console_main':
      return `${d.form === 'top_level_statements' ? 'top-level statements' : 'static Main'}${d.staThread ? ' · [STAThread] (desktop)' : ''}`
    default:
      return ''
  }
}

const HOST_LABEL: Record<WcfEndpoint['hostKind'], string> = { svc: '.svc', service_host: 'ServiceHost', corewcf: 'CoreWCF' }

/** Binding and security per endpoint — the answer that turns a WCF
 * operation from "not assessed" into assessed. */
function WcfEndpoints({ endpoints }: { endpoints: WcfEndpoint[] }) {
  if (endpoints.length === 0) {
    return <p className="mt-0.5 text-[11px] text-neutral-400">No endpoint declared in config or code — security not assessed.</p>
  }
  return (
    <LimitedList items={endpoints} name={(e) => [e.binding, e.declaredAt, e.hostedAt]} noun="endpoints">
      {(shown) => (
    <ul className="mt-1 space-y-0.5">
      {shown.map((e) => (
        <li key={`${e.hostedAt}|${e.declaredAt}`} className="flex flex-wrap items-center gap-1 text-[11px]">
          <span className="rounded bg-neutral-100 px-1 text-neutral-500">{HOST_LABEL[e.hostKind]}</span>
          <span className="font-mono text-neutral-700">{e.binding}</span>
          <span className="text-neutral-500">
            {e.securityMode ?? '?'} / {e.clientCredentialType ?? '?'}
          </span>
          {e.securitySource === 'binding_default' && (
            <span className="text-neutral-400" title="Left out of the config or code; WCF's documented default for this binding">
              (binding default)
            </span>
          )}
          {e.securitySource === 'unresolved' && <span className="text-amber-700">(not determinable)</span>}
          {e.anonymous && <span className="font-semibold text-red-600">anonymous</span>}
          {e.condition && <span className="text-neutral-400" title="Added only when this holds">if {e.condition}</span>}
          <span className="font-mono text-neutral-300" title={`hosted at ${e.hostedAt}`}>{e.declaredAt}</span>
        </li>
      ))}
    </ul>
      )}
    </LimitedList>
  )
}

function OtherKindTable({ load, resetKey, localPath }: { load: PageLoader<EntryPoint>; resetKey: string; localPath: string | null }) {
  return (
    <PagedList load={load} resetKey={resetKey} noun="entry points">
      {(shown) => (
    <div className="overflow-x-auto">
    <table className="w-full min-w-[420px] text-left text-xs">
      <tbody>
        {shown.map((entry) => {
          const authorisation = (entry.detail as Record<string, unknown>).authorisation as string | null | undefined
          return (
            <tr key={entry.id} className={`border-b border-neutral-100 align-top ${entry.auth_declared === 'none_declared' ? 'bg-amber-50/40' : ''}`}>
              <td className="w-2/5 py-1.5 pr-3">
                <HandlerLink entry={entry} localPath={localPath} />
                <OriginMark entry={entry} />
                <ConfidenceMark entry={entry} />
              </td>
              <td className="py-1.5 pr-3 text-neutral-600">
                {describe(entry)}
                {entry.kind === 'wcf_operation' && <WcfEndpoints endpoints={((entry.detail as Record<string, unknown>).endpoints as WcfEndpoint[]) ?? []} />}
              </td>
              <td className="py-1.5 text-right">
                <span className="flex flex-wrap justify-end gap-1">
                  {entry.auth_declared === 'none_declared' && <NoDeclaredAuthFlag />}
                  {authorisation && <span className="font-mono text-[11px] text-neutral-600">{authorisation}</span>}
                </span>
              </td>
            </tr>
          )
        })}
      </tbody>
    </table>
    </div>
      )}
    </PagedList>
  )
}

/** One project's entry points of one class, grouped by kind: each group's count, and its entries a page at a time. */
function KindGroups({ project, entryClass, source, localPath, filter = '' }: { project: InboundProject; entryClass: EntryClass; source: InboundSource; localPath: string | null; filter?: string }) {
  // The project list's filter reaches the entry points: a project that matched by its path shows all of them, one that
  // matched through its entry points shows those.
  const term = filter.trim().toLowerCase()
  const entryFilter = term && !project.project_path.toLowerCase().includes(term) ? term : ''
  const groups = project.kinds
    .filter((k) => k.entry_class === entryClass && k.count > 0)
    .sort((a, b) => KIND_ORDER.indexOf(a.kind as EntryPointKind) - KIND_ORDER.indexOf(b.kind as EntryPointKind))
  return (
    <>
      {groups.map(({ kind, count }) => {
        const own = source.entries(project.project_id, entryClass, kind)
        const load: PageLoader<EntryPoint> = entryFilter ? (q, offset, limit) => own(q || entryFilter, offset, limit) : own
        const key = `${source.key}|${project.project_id}|${entryClass}|${kind}|${entryFilter}`
        return (
          <div key={kind}>
            <h5 className="mb-1 text-[11px] font-semibold uppercase tracking-wide text-neutral-400">
              {KIND_LABEL[kind as EntryPointKind] ?? kind} · {count}
            </h5>
            {isHttpKind(kind) ? <HttpRouteTable load={load} resetKey={key} localPath={localPath} /> : <OtherKindTable load={load} resetKey={key} localPath={localPath} />}
          </div>
        )
      })}
    </>
  )
}

/** One project's entry points: request entry points first, lifecycle hooks
 * collapsed. Shared by the repository Surface panel and the
 * entry-point-inventory artifact renderer. */
export function InboundProjectPanel({ project, source, localPath, defaultOpen = true, filter = '' }: { project: InboundProject; source: InboundSource; localPath: string | null; defaultOpen?: boolean; filter?: string }) {
  const [expanded, setExpanded] = useState(defaultOpen)
  const [showLifecycle, setShowLifecycle] = useState(false)
  // Filtering by an operation opens the projects that hold it, and their lifecycle hooks when it is one of those.
  const term = filter.trim().toLowerCase()
  const matchedByEntries = term !== '' && !project.project_path.toLowerCase().includes(term)
  const lifecycleMatches = matchedByEntries && project.kinds.some((k) => k.entry_class === 'lifecycle')
  useEffect(() => {
    if (term) setExpanded(true)
    setShowLifecycle(lifecycleMatches)
  }, [term, lifecycleMatches])
  const lifecycle = project.lifecycle_hook_count

  return (
    <div className="rounded border border-neutral-200">
      <button
        type="button"
        onClick={() => setExpanded((v) => !v)}
        className="flex w-full flex-wrap items-center justify-between gap-x-3 gap-y-1 px-3 py-2 text-left hover:bg-neutral-50"
      >
        <span className="min-w-0 break-all font-mono text-xs text-neutral-800">{project.project_path}</span>
        <span className="flex flex-wrap items-center gap-2 text-xs text-neutral-400">
          {project.request_entry_point_count} request{project.request_entry_point_count === 1 ? '' : 's'}
          {project.lifecycle_hook_count > 0 && <span> · {project.lifecycle_hook_count} lifecycle</span>}
          {(project.count_by_origin.framework ?? 0) > 0 && <span> · {project.count_by_origin.framework} framework</span>}
          {project.no_declared_authentication_count > 0 && (
            <span className="font-semibold text-amber-700">{project.no_declared_authentication_count} no declared authentication</span>
          )}
          <span>{expanded ? '▲' : '▼'}</span>
        </span>
      </button>
      {expanded && (
        <div className="space-y-3 border-t border-neutral-100 px-3 py-3">
          {project.request_entry_point_count > 0 ? (
            <KindGroups project={project} entryClass="request" source={source} localPath={localPath} filter={filter} />
          ) : (
            <p className="text-xs text-neutral-400">No request entry points.</p>
          )}
          {lifecycle > 0 && (
            <div className="rounded border border-dashed border-neutral-200 px-2 py-1.5">
              <button type="button" onClick={() => setShowLifecycle((v) => !v)} className="text-xs text-violet-600 hover:underline">
                {showLifecycle ? 'Hide' : 'Show'} {lifecycle} lifecycle hook{lifecycle === 1 ? '' : 's'}
              </button>
              <span className="ml-2 text-[11px] text-neutral-400">
                Bootstrap and wiring (Global.asax, OWIN startup, HTTP modules, services, mains) — not where external work enters, so not
                counted as surface or made test targets.
              </span>
              {showLifecycle && (
                <div className="mt-2 space-y-3">
                  <KindGroups project={project} entryClass="lifecycle" source={source} localPath={localPath} filter={filter} />
                </div>
              )}
            </div>
          )}
          {(project.conventional_routes.length > 0 || project.global_authorisation.length > 0) && (
            <div className="space-y-1 rounded bg-neutral-50 px-2 py-1.5 text-[11px] text-neutral-500">
              <LimitedList items={project.conventional_routes} name={(route) => route} noun="routes">
                {(shown) =>
                  shown.map((route) => (
                    <p key={route}>
                      <span className="font-medium text-neutral-600">Conventional route table:</span> <span className="break-all font-mono">{route}</span>
                    </p>
                  ))
                }
              </LimitedList>
              <LimitedList items={project.global_authorisation} name={(text) => text} noun="rules">
                {(shown) =>
                  shown.map((text) => (
                    <p key={text}>
                      <span className="font-medium text-neutral-600">Project-wide authorisation:</span> <span className="break-all font-mono">{text}</span>
                    </p>
                  ))
                }
              </LimitedList>
            </div>
          )}
          {project.authorisation_not_assessed_count > 0 && (
            <p className="text-[11px] text-neutral-400">
              {project.authorisation_not_assessed_count} entry point(s) have no authorisation declared in source or config (no &lt;authorization&gt;
              rules, no WCF endpoint) — not assessed, and not counted as having no declared authentication.
            </p>
          )}
        </div>
      )}
    </div>
  )
}

function Stat({ label, value, tone }: { label: string; value: number; tone?: 'amber' }) {
  return (
    <div className={`rounded border px-3 py-2 ${tone === 'amber' && value > 0 ? 'border-amber-200 bg-amber-50' : 'border-neutral-200 bg-neutral-50'}`}>
      <p className="text-xs font-medium uppercase tracking-wide text-neutral-400">{label}</p>
      <p className={`text-lg font-semibold ${tone === 'amber' && value > 0 ? 'text-amber-800' : 'text-neutral-900'}`}>{value}</p>
    </div>
  )
}

/** Surface — 29-ENTRY-POINT-AND-OUTBOUND-INVENTORIES.md Part D: inbound (the entry-point inventory) and outbound
 * (the outbound-invocation inventory), side by side where the page is wide enough, then SOAP compatibility and the
 * backend calls each inbound operation reaches, then the hardcoded paths the code uses. A bar at the top links to each section and expands or collapses
 * them all. */
export function RepositorySurfaceSection({ repositoryId, localPath, refreshToken, outboundOnly = false }: RepositorySurfaceSectionProps) {
  const sections = outboundOnly ? SURFACE_SECTIONS.filter((s) => s === 'outbound') : SURFACE_SECTIONS
  return (
    <SectionGroup
      label="Surface sections"
      // Just below the repository page's sticky header (its height, --repo-header).
      barClassName="top-[var(--repo-header,0px)]"
      order={sections.map((s) => surfaceSectionId(repositoryId, s))}
    >
      <div className="space-y-4 p-4">
        {!outboundOnly && <RepositoryInboundPanel repositoryId={repositoryId} localPath={localPath} refreshToken={refreshToken} />}
        <RepositoryOutboundPanel repositoryId={repositoryId} localPath={localPath} refreshToken={refreshToken} showLinux={!outboundOnly} />
        {!outboundOnly && (
          <div className="min-w-0">
            <RepositoryBackendReachPanel repositoryId={repositoryId} localPath={localPath} refreshToken={refreshToken} />
          </div>
        )}
        {!outboundOnly && (
          <div className="min-w-0">
            <HardcodedPathsSection repositoryId={repositoryId} refreshToken={refreshToken} />
          </div>
        )}
      </div>
    </SectionGroup>
  )
}

/** A project with no request entry points, in the grouped line: its path, and its lifecycle hooks on demand. */
function NoRequestProject({ project, source, localPath, showAll, filter = '' }: { project: InboundProject; source: InboundSource; localPath: string | null; showAll: boolean; filter?: string }) {
  const lifecycle = project.lifecycle_hook_count
  // A filter that matched through this project's hooks (an operation, a class) shows them.
  const term = filter.trim().toLowerCase()
  const matched = term !== '' && !project.project_path.toLowerCase().includes(term)
  const [show, setShow] = useState(showAll || matched)
  useEffect(() => setShow(showAll || matched), [showAll, matched])
  return (
    <li className="py-0.5">
      <span className="break-all font-mono text-neutral-700">{project.project_path}</span>
      {project.status !== 'SCANNED' && <span className="text-neutral-400"> — {project.skip_reason ?? project.status.toLowerCase()}</span>}
      {lifecycle > 0 && (
        <button type="button" onClick={() => setShow((v) => !v)} className="ml-2 text-violet-600 hover:underline">
          {show ? 'hide' : 'show'} {lifecycle} lifecycle hook{lifecycle === 1 ? '' : 's'}
        </button>
      )}
      {show && lifecycle > 0 && (
        <div className="mt-1 mb-2 space-y-3 border-l-2 border-neutral-100 pl-3">
          <KindGroups project={project} entryClass="lifecycle" source={source} localPath={localPath} filter={filter} />
        </div>
      )}
    </li>
  )
}

/** Every project with no request entry point — lifecycle hooks only, or nothing at all — as one line that opens to
 * list them, a page at a time. Lifecycle hooks can be shown for the whole group or per project. */
export function NoRequestProjects({ source, count, hooks, localPath }: { source: InboundSource; count: number; hooks: number; localPath: string | null }) {
  const [showAll, setShowAll] = useState(false)
  const [term, setTerm] = useState('')
  return (
    <GroupedItems
      label={`${count} project${count === 1 ? '' : 's'} with no request entry points${hooks > 0 ? ` · ${hooks} lifecycle hook${hooks === 1 ? '' : 's'}` : ''}`}
    >
      {hooks > 0 && (
        <button type="button" onClick={() => setShowAll((v) => !v)} className="mb-1 text-xs text-violet-600 hover:underline">
          {showAll ? 'Hide' : 'Show'} all {hooks} lifecycle hook{hooks === 1 ? '' : 's'}
        </button>
      )}
      <PagedList
        load={source.noRequestProjects}
        resetKey={`${source.key}|no-requests`}
        noun="projects"
        alwaysFilter
        placeholder="Filter by project, class or operation…"
        onTermChange={setTerm}
      >
        {(shown: InboundProject[]) => (
          <ul className="space-y-0.5 text-xs">
            {shown.map((project) => (
              <NoRequestProject key={project.project_id} project={project} source={source} localPath={localPath} showAll={showAll} filter={term} />
            ))}
          </ul>
        )}
      </PagedList>
    </GroupedItems>
  )
}

/** The inbound projects: a panel per project with request entry points, a page at a time, then one grouped line for
 * every other project. */
export function InboundProjectList({ source, withRequests, withoutRequests, hooks, localPath }: { source: InboundSource; withRequests: number; withoutRequests: number; hooks: number; localPath: string | null }) {
  const [term, setTerm] = useState('')
  return (
    <div className="space-y-2">
      {withRequests === 0 && <p className="text-sm text-neutral-400">No request entry points found in any project.</p>}
      {withRequests > 0 && (
        <PagedList
          load={source.projects}
          resetKey={`${source.key}|requests`}
          noun="projects"
          alwaysFilter
          placeholder="Filter by project, operation, route or verb…"
          onTermChange={setTerm}
        >
          {(shown: InboundProject[]) => (
            <div className="space-y-2">
              {shown.map((project) => (
                // Open at first only when it is one of a few (release 6): its header line gives its counts.
                <InboundProjectPanel key={project.project_id} project={project} source={source} localPath={localPath} defaultOpen={withRequests <= 3} filter={term} />
              ))}
            </div>
          )}
        </PagedList>
      )}
      {withoutRequests > 0 && <NoRequestProjects source={source} count={withoutRequests} hooks={hooks} localPath={localPath} />}
    </div>
  )
}

/** Inbound — what can call this repository. */
export function RepositoryInboundPanel({ repositoryId, localPath, refreshToken }: RepositorySurfaceSectionProps) {
  const [inventory, setInventory] = useState<EntryPointSummary | null>(null)
  const [notScanned, setNotScanned] = useState(false)
  const [failed, setFailed] = useState(false)
  const [loading, setLoading] = useState(true)
  const source = useMemo(() => serverInboundSource(repositoryId, refreshToken), [repositoryId, refreshToken])

  useEffect(() => {
    let cancelled = false
    setLoading(true)
    setNotScanned(false)
    setFailed(false)
    getEntryPointSummary(repositoryId)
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

  const summary = loading
    ? 'loading…'
    : failed
      ? 'could not be loaded'
      : notScanned || !inventory
        ? 'not scanned yet'
        : `${inventory.project_count} project${inventory.project_count === 1 ? '' : 's'}, ${inventory.projects_with_requests} with request entry points · ` +
          `${inventory.request_entry_point_count} request entry point${inventory.request_entry_point_count === 1 ? '' : 's'}` +
          (inventory.no_declared_authentication_count > 0 ? ` · ${inventory.no_declared_authentication_count} no declared auth` : '')

  return (
    <CollapsibleSection
      id={surfaceSectionId(repositoryId, 'inbound')}
      title="Inbound"
      count={inventory ? counted(inventory.request_entry_point_count, 'request entry point') : undefined}
      summary={summary}
      rowCount={inventory ? inventory.project_count : undefined}
      persist="browser"
      variant="nested"
    >
      <p className="mb-2 text-xs text-neutral-500">What can call this repository.</p>
      {loading ? (
        <p className="text-sm text-neutral-400">Loading entry points…</p>
      ) : failed ? (
        <p className="text-sm text-red-600">Could not load the entry-point inventory.</p>
      ) : notScanned || !inventory ? (
        <div className="rounded border border-dashed border-neutral-200 bg-neutral-50 p-4 text-sm text-neutral-500">
          The entry-point inventory (entry-point-inventory) hasn't run for this repository yet.
        </div>
      ) : (
        <div className="space-y-3">
            <div className="grid grid-cols-2 gap-2 sm:grid-cols-3">
              <Stat label="Request entry points" value={inventory.request_entry_point_count} />
              <Stat label="No declared auth" value={inventory.no_declared_authentication_count} tone="amber" />
              <Stat
                label="HTTP routes"
                value={(inventory.count_by_kind.http_controller_action ?? 0) + (inventory.count_by_kind.http_minimal_api ?? 0) + (inventory.count_by_kind.razor_page ?? 0)}
              />
              <Stat label="Auth not assessed" value={inventory.authorisation_not_assessed_count} />
              <Stat label="Lifecycle hooks" value={inventory.lifecycle_hook_count} />
              <Stat label="Framework-origin" value={inventory.count_by_origin.framework ?? 0} />
            </div>
            <p className="rounded border border-amber-100 bg-amber-50/60 px-2 py-1.5 text-[11px] text-amber-900">
              <span className="font-semibold">About “no declared auth”:</span> {inventory.auth_declared_scope}
            </p>
            <p className="text-[11px] text-neutral-400">
              {inventory.capabilities_manifest_version
                ? `Scanned for ${inventory.capability_kinds.length} entry-point kinds (capability manifest ${inventory.capabilities_manifest_version}); patterns outside it are listed in Workflow Administration → Detection capabilities. `
                : 'Scanned before capability manifests existed — rescan to see which kinds were looked for. '}
              Syntax-only: routes, types and authorisation as written in source and config. A number beside a route or handler is its confidence below 1.0 —
              hover for why. Handler links open the source in your chosen editor; ▾ beside one offers the others and copying its path and line.
            </p>
            <InboundProjectList
              source={source}
              withRequests={inventory.projects_with_requests}
              withoutRequests={inventory.project_count - inventory.projects_with_requests}
              hooks={inventory.lifecycle_hooks_without_requests}
              localPath={localPath}
            />
        </div>
      )}
    </CollapsibleSection>
  )
}
