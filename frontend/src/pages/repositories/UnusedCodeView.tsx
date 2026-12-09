import { useEffect, useState } from 'react'
import {
  codeAnalysisReportUrl,
  getUnusedCodeOverview,
  unusedCodeDropped,
  unusedCodeFiles,
  unusedCodeProjects,
  type CodeFileFindings,
  type FileFinding,
  type UnusedCodeDropped,
  type UnusedCodeOverview,
  type UnusedCodeProject,
  type UnusedCodeStatus,
} from '../../api/results'
import { PagedList } from '../../components/PagedList'
import { num, obj, type Json } from '../workflow/artifacts/adapters'
import { Chip, Table } from '../workflow/artifacts/renderers'
import { FileGroups, Stat } from './CodeAnalysisParts'
import { codeSize, grouped, percent, unusedCounts } from './codeAnalysisCounts'
import { SourceLink } from './SourceLink'

// The Unused code section of the Unused code & vulnerabilities tab (38-UNUSED-CODE-AND-VULNERABILITY-ANALYSIS.md Parts J, N and O): a small
// dashboard of how much of the repository's own code is unused, then the findings grouped by file, the projects in a
// small table with the detailed report to download, and the dropped false alarms behind a toggle. Read from the stored
// result a page at a time. Findings are the Work list's "Unused code & vulnerabilities" item, which covers this
// section and the Vulnerabilities one alike: one occurrence per file.

/** What each rule finds, in plain words. */
export const RULE_MEANING: Record<string, string> = {
  IDE0051: 'private member never used',
  IDE0052: 'private member assigned but never read',
  CS0169: 'private field never used',
  CS0414: 'private field assigned but never read',
  CA1823: 'unused private field',
  MPU001: 'public method with no reference in the solution',
  MPU002: 'public type with no reference in the solution',
}

const PUBLIC_SIGNAL = 'UNREFERENCED_PUBLIC_CODE'

/** What a finding is, in a word or two, with what to keep in mind. */
function Kind({ f }: { f: FileFinding }) {
  if (f.signal === PUBLIC_SIGNAL) {
    return (
      <span className="flex flex-wrap gap-1">
        <span
          className="rounded bg-amber-100 px-1 text-[10px] text-amber-800"
          title="Public: no reference found in the solution. Reflection, a framework or code outside this repository may still use it"
        >
          public · no reference found in the solution
        </span>
        {f.library && (
          <span className="rounded bg-sky-100 px-1 text-[10px] text-sky-800" title="In a library: may be called from outside this repository">
            library
          </span>
        )}
      </span>
    )
  }
  if (f.signal === 'SERIALIZATION_METHOD_WITHOUT_PROPERTY') {
    return <span className="rounded bg-amber-100 px-1 text-[10px] text-amber-800">no such property</span>
  }
  return <span className="rounded bg-teal-100 px-1 text-[10px] text-teal-800">unused private</span>
}

const STATUS_LABEL: Record<string, string> = {
  checked: 'checked',
  checked_with_errors: 'checked with errors',
  not_checked: 'not checked',
}

const LANGUAGE_LABEL: Record<string, string> = { csharp: 'C#', visual_basic: 'VB.NET', other: 'other' }

/** The member's own name and its type, parameter types without their namespaces:
 * `Shop.Orders.Merge(System.Collections.Generic.List<Shop.Models.Item>)` → `Orders.Merge(List<Item>)`. The full name is
 * the cell's title. */
export function shortMember(member: string | null): string {
  if (!member) return '—'
  const paren = member.indexOf('(')
  const head = paren >= 0 ? member.slice(0, paren) : member
  const parameters = paren >= 0 ? member.slice(paren).replace(/(?:[A-Za-z_]\w*\.)+([A-Za-z_]\w*)/g, '$1') : ''
  return head.split('.').slice(-2).join('.') + parameters
}

interface Props {
  artifactId: string
  /** The artifact without its lists: summary, passes, limits. */
  head: Json
  localPath: string | null
}

const EMPTY: UnusedCodeOverview = { by_rule: [], by_signal: [], dropped_by_kind: [], projects_by_status: {}, rules: [], analyzers: [], warnings: [] }

export function UnusedCodeView({ artifactId, head, localPath }: Props) {
  const [overview, setOverview] = useState<UnusedCodeOverview | null>(null)
  const [hideLibrary, setHideLibrary] = useState(false)
  const [projectStatus, setProjectStatus] = useState<UnusedCodeStatus>('all')
  const [showDropped, setShowDropped] = useState(false)
  const summary = obj(head.summary)
  const passes = obj(head.passes)

  useEffect(() => {
    let live = true
    getUnusedCodeOverview(artifactId).then(
      (r) => live && setOverview(r),
      () => live && setOverview(EMPTY),
    )
    return () => {
      live = false
    }
  }, [artifactId])

  if (passes.unusedCode === false) {
    return (
      <p className="text-sm text-neutral-500">
        Unused code & vulnerability analysis is turned off (UNUSED_CODE_AND_VULNERABILITY_ANALYSIS_ENABLED=false): every project is listed as not checked, and nothing is reported as unused.
      </p>
    )
  }

  const statuses = overview?.projects_by_status ?? {}
  const counts = unusedCounts(summary)
  const size = codeSize(summary)
  const publicFindings = overview?.public ?? num(summary.unreferencedPublicCount)
  const library = overview?.library ?? 0
  const privateFindings = Math.max(0, counts.findings - publicFindings)
  const withoutProperty = overview?.by_signal.find((s) => s.key === 'SERIALIZATION_METHOD_WITHOUT_PROPERTY')?.count ?? 0
  const checked = num(statuses.checked) + num(statuses.checked_with_errors)
  const notChecked = num(statuses.not_checked)

  return (
    <div className="space-y-4">
      <section aria-label="Unused code summary" className="grid grid-cols-2 gap-2">
        <Stat
          label="Unused code"
          value={size ? percent(size.unusedLines, size.lines) : '—'}
          detail={
            size
              ? `${grouped(size.unusedLines)} of ${grouped(size.lines)} lines of code` +
                (size.publicLines > 0 ? ` · ${grouped(size.publicLines)} of them public, no reference` : '')
              : 'rescan to measure'
          }
          tone={size && size.unusedLines > 0 ? 'amber' : 'teal'}
        />
        <Stat
          label="Files with unused code"
          value={size ? `${grouped(size.filesWithUnused)} of ${grouped(size.files)}` : '—'}
          detail={size ? `${percent(size.filesWithUnused, size.files)} of the C# and VB.NET files` : 'rescan to measure'}
        />
        <Stat
          label="Findings"
          value={counts.findings}
          detail={
            `${privateFindings} unused private · ${publicFindings} public, no reference` +
            (library > 0 ? ` (${library} in a library)` : '') +
            (withoutProperty > 0 ? ` · ${withoutProperty} serialization method${withoutProperty === 1 ? '' : 's'} without a property` : '')
          }
        />
        <Stat
          label="Projects"
          value={`${checked} checked`}
          detail={
            notChecked > 0 || num(statuses.checked_with_errors) > 0
              ? [notChecked > 0 && `${notChecked} not checked`, num(statuses.checked_with_errors) > 0 && `${num(statuses.checked_with_errors)} with compile errors`]
                  .filter(Boolean)
                  .join(' · ')
              : 'every project checked'
          }
          tone={notChecked > 0 ? 'red' : undefined}
        />
      </section>

      <div className="flex flex-wrap items-center gap-1.5">
        {passes.unreferencedPublic !== true && (
          <Chip title="Public code with no reference in the solution is found by the public-code pass (UNUSED_CODE_AND_VULNERABILITY_ANALYSIS_PUBLIC)">public code not checked in this scan</Chip>
        )}
        <Chip title="Findings that are not unused code: generated files, designer code, names used in markup, configuration or strings">
          {counts.dropped} false alarm{counts.dropped === 1 ? '' : 's'} dropped
        </Chip>
        {num(summary.publicNotCheckedCount) > 0 && (
          <Chip tone="amber" title="The public-code pass ran out of time before these projects: their public code was not checked">
            public code not checked in {num(summary.publicNotCheckedCount)} project{num(summary.publicNotCheckedCount) === 1 ? '' : 's'}
          </Chip>
        )}
        {num(summary.timedOutFileCount) > 0 && <Chip tone="amber">{num(summary.timedOutFileCount)} over the time limit</Chip>}
      </div>

      {overview && overview.warnings.length > 0 && (
        <ul className="space-y-1 rounded border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-800">
          {overview.warnings.map((w, i) => (
            <li key={`${w.code}|${i}`}>
              <span className="font-mono text-[11px]">{w.code}</span> {w.message}
            </li>
          ))}
        </ul>
      )}

      <section className="space-y-2">
        <div className="flex flex-wrap items-center gap-3">
          <h3 className="text-sm font-semibold text-neutral-900">Findings by file</h3>
          {library > 0 && (
            <label className="flex items-center gap-1.5 text-xs text-neutral-600">
              <input type="checkbox" checked={hideLibrary} onChange={(e) => setHideLibrary(e.target.checked)} />
              Hide the {library} finding{library === 1 ? '' : 's'} in libraries
            </label>
          )}
        </div>
        <PagedList<CodeFileFindings>
          load={unusedCodeFiles(artifactId, hideLibrary)}
          resetKey={`${artifactId}|${hideLibrary}`}
          noun="files"
          empty={<p className="text-xs text-neutral-400">No unused code found in the projects that were checked.</p>}
        >
          {(rows) => (
            <FileGroups
              rows={rows}
              localPath={localPath}
              sized
              head={['Member', 'Kind', 'Rule']}
              finding={(f) => (
                <>
                  <td className="break-all py-1 pr-3 font-mono text-[11px] text-neutral-800" title={f.member ?? undefined}>
                    {shortMember(f.member)}
                  </td>
                  <td className="py-1 pr-3 text-[11px]" title={f.message}>
                    <Kind f={f} />
                  </td>
                  <td className="py-1 pr-3 text-[11px] text-neutral-600" title={f.message}>
                    <span className="font-mono">{f.ruleId}</span>
                    {RULE_MEANING[f.ruleId] && <span className="ml-1 text-neutral-400">{RULE_MEANING[f.ruleId]}</span>}
                  </td>
                </>
              )}
            />
          )}
        </PagedList>
      </section>

      <section className="space-y-2">
        <div className="flex flex-wrap items-center gap-2">
          <h3 className="text-sm font-semibold text-neutral-900">Projects</h3>
          <select
            aria-label="Project status"
            value={projectStatus}
            onChange={(e) => setProjectStatus(e.target.value as UnusedCodeStatus)}
            className="rounded border border-neutral-300 px-1.5 py-0.5 text-xs"
          >
            <option value="all">every status</option>
            <option value="not_checked">not checked</option>
            <option value="checked_with_errors">checked with errors</option>
            <option value="checked">checked</option>
          </select>
          <a
            href={codeAnalysisReportUrl(artifactId)}
            download
            className="ml-auto rounded border border-violet-300 px-2 py-0.5 text-xs font-medium text-violet-700 hover:bg-violet-50"
            title="Every finding of both sections, one row each, with its file, lines, kind and rule: opens in Excel"
          >
            Download detailed report (CSV)
          </a>
        </div>
        <PagedList<UnusedCodeProject>
          load={unusedCodeProjects(artifactId, projectStatus)}
          resetKey={`${artifactId}|${projectStatus}`}
          noun="projects"
          empty={<p className="text-xs text-neutral-400">No C# or VB.NET project.</p>}
        >
          {(rows) => (
            <Table head={['Project', 'Status', 'Lines of code', 'Unused', 'Unused code', 'Vulnerabilities', 'Note']} minWidth={820}>
              {rows.map((p) => {
                const measured = p.codeLineCount !== null && p.codeLineCount !== undefined
                return (
                  <tr key={p.path} className="border-b border-neutral-100 align-top last:border-0">
                    <td className="break-all py-1 pr-3 font-mono text-[11px] text-neutral-800" title={`${p.path} (${LANGUAGE_LABEL[p.language] ?? p.language})`}>
                      {p.path}
                    </td>
                    <td className="py-1 pr-3 text-[11px]">
                      <span className={p.status === 'not_checked' ? 'text-red-700' : p.status === 'checked_with_errors' ? 'text-amber-700' : 'text-neutral-600'}>
                        {STATUS_LABEL[p.status] ?? p.status}
                      </span>
                    </td>
                    <td className="py-1 pr-3 text-[11px] text-neutral-600">
                      {measured ? `${grouped(num(p.codeLineCount))} in ${num(p.codeFileCount)} file${num(p.codeFileCount) === 1 ? '' : 's'}` : '—'}
                    </td>
                    <td className="py-1 pr-3 text-[11px] font-medium text-neutral-800">{measured ? percent(num(p.unusedLineCount), num(p.codeLineCount)) : '—'}</td>
                    <td className="py-1 pr-3 text-[11px] text-neutral-600">
                      {p.status === 'not_checked' ? '—' : p.findings}
                      {num(p.publicFindings) > 0 && <span className="ml-1 text-neutral-400">({num(p.publicFindings)} public)</span>}
                    </td>
                    <td className="py-1 pr-3 text-[11px] text-neutral-600">{p.status === 'not_checked' ? '—' : num(p.securityFindings)}</td>
                    <td className="py-1 pr-3 text-[11px] text-neutral-500">
                      {p.status === 'not_checked' && p.notCheckedReason}
                      {p.status === 'checked_with_errors' && (
                        <span title={p.compileErrors.map((e) => `${e.id} × ${e.count}: ${e.example}`).join('\n')}>
                          {p.compileErrorCount} compile error{p.compileErrorCount === 1 ? '' : 's'}
                        </span>
                      )}
                      {p.publicNotCheckedReason && <span className="block">public code not checked: {p.publicNotCheckedReason}</span>}
                      {p.timedOutFiles.length > 0 && <span className="block">{p.timedOutFiles.length} file(s) over the time limit</span>}
                    </td>
                  </tr>
                )
              })}
            </Table>
          )}
        </PagedList>
      </section>

      <section className="space-y-2">
        <label className="flex items-center gap-1.5 text-xs text-neutral-600">
          <input type="checkbox" checked={showDropped} onChange={(e) => setShowDropped(e.target.checked)} />
          Show the {counts.dropped} dropped false alarm{counts.dropped === 1 ? '' : 's'} and why each was dropped
          {overview && overview.dropped_by_kind.length > 0 && (
            <span className="text-neutral-400">({overview.dropped_by_kind.map((d) => `${d.count} ${d.key}`).join(' · ')})</span>
          )}
        </label>
        {showDropped && (
          <PagedList<UnusedCodeDropped>
            load={unusedCodeDropped(artifactId)}
            resetKey={`${artifactId}|dropped`}
            noun="dropped findings"
            empty={<p className="text-xs text-neutral-400">Nothing was dropped.</p>}
          >
            {(rows) => (
              <Table head={['File', 'Member', 'Rule', 'Why it was dropped']} minWidth={720}>
                {rows.map((d) => (
                  <tr key={`${d.path}|${d.line}|${d.member}`} className="border-b border-neutral-100 align-top last:border-0">
                    <td className="break-all py-1 pr-3 font-mono text-[11px]">
                      <SourceLink localPath={localPath} filePath={d.path} line={d.line} className="text-violet-700">
                        {d.path}:{d.line}
                      </SourceLink>
                    </td>
                    <td className="break-all py-1 pr-3 font-mono text-[11px] text-neutral-700" title={d.member ?? undefined}>
                      {shortMember(d.member)}
                    </td>
                    <td className="py-1 pr-3 font-mono text-[11px] text-neutral-500">{d.ruleId}</td>
                    <td className="py-1 pr-3 text-[11px] text-neutral-600">{d.detail}</td>
                  </tr>
                ))}
              </Table>
            )}
          </PagedList>
        )}
      </section>

      {overview && overview.analyzers.length > 0 && (
        <p className="text-[11px] text-neutral-400">
          Rules {overview.rules.join(', ')}, from the .NET SDK's analyzers:{' '}
          {overview.analyzers.map((a) => `${a.name} ${a.version}`).join(', ')}. Private code nothing uses is unused; public code is reported only
          as having no reference found in the solution, since code outside it may call it. Lines of code count lines with code on them, not
          blank or comment lines, in hand-written files.
        </p>
      )}
    </div>
  )
}
