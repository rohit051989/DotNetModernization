import { useEffect, useState } from 'react'
import {
  getSecurityOverview,
  securityDropped,
  securityFiles,
  securityNotFinished,
  type CodeFileFindings,
  type SecurityDropped,
  type SecurityNotFinished,
  type SecurityOverview,
} from '../../api/results'
import { PagedList } from '../../components/PagedList'
import { num, obj, type Json } from '../workflow/artifacts/adapters'
import { Chip, Table } from '../workflow/artifacts/renderers'
import { FileGroups, Stat } from './CodeAnalysisParts'
import { SourceLink } from './SourceLink'
import { shortMember } from './UnusedCodeView'

// The Vulnerabilities section of the Unused code & vulnerabilities tab (38-UNUSED-CODE-AND-VULNERABILITY-ANALYSIS.md Parts E, J and O): what
// unused-code-and-vulnerability-analysis's security pass found that no other platform item reports, read from the stored result a page at a
// time: a small dashboard, then the findings grouped by file. Findings are the Work list's "Unused code & vulnerabilities" item,
// one occurrence per file; what another item already reports at the same place, and the projects the pass did not
// finish, are listed apart. Report only: the platform changes no code.

/** What each signal means, in plain words. */
export const SIGNAL_MEANING: Record<string, string> = {
  SQL_INJECTION: 'SQL built from input',
  CROSS_SITE_SCRIPTING: 'input written to a page unencoded',
  PATH_TRAVERSAL: 'input used as a file path',
  UNSAFE_XML: 'unsafe XML processing',
  ERROR_DETAILS_EXPOSED: 'error details shown to users',
  WEAK_RANDOM: 'System.Random where it may matter',
  WEBFORMS_CSRF: 'page without CSRF protection (ViewStateUserKey)',
  REQUEST_VALIDATION_DISABLED: 'request validation off',
  VIEWSTATE_UNPROTECTED: 'view state not protected',
  DEBUG_ENABLED: 'debugging on',
  HARDCODED_CREDENTIAL_IN_CODE: 'database login written in code',
}

function signalLabel(signal: string | null): string {
  return signal ? (SIGNAL_MEANING[signal] ?? signal) : '—'
}

interface Props {
  artifactId: string
  /** The artifact without its lists: summary, passes, limits. */
  head: Json
  localPath: string | null
}

const EMPTY: SecurityOverview = { by_signal: [], by_rule: [], files: 0, already_reported: 0, false_alarms: 0, not_finished: 0, rules: [] }

export function SecurityView({ artifactId, head, localPath }: Props) {
  const [overview, setOverview] = useState<SecurityOverview | null>(null)
  const [signal, setSignal] = useState<string | null>(null)
  const [showDropped, setShowDropped] = useState(false)
  const passes = obj(head.passes)
  const summary = obj(head.summary)

  useEffect(() => {
    let live = true
    getSecurityOverview(artifactId).then(
      (r) => live && setOverview(r),
      () => live && setOverview(EMPTY),
    )
    return () => {
      live = false
    }
  }, [artifactId])

  if (passes.unusedCode === false) {
    return <p className="text-sm text-neutral-500">Unused code & vulnerability analysis is turned off (UNUSED_CODE_AND_VULNERABILITY_ANALYSIS_ENABLED=false): nothing was checked for security.</p>
  }
  if (passes.security !== true) {
    return (
      <p className="text-sm text-neutral-500">
        The security pass did not run for this scan (it is off, UNUSED_CODE_AND_VULNERABILITY_ANALYSIS_SECURITY=false, or the scan predates it): the Code vulnerability
        item reads not checked, never absent. Rescan to run it.
      </p>
    )
  }

  const findings = num(summary.securityFindingCount)
  const top = overview?.by_signal.slice(0, 3) ?? []
  return (
    <div className="space-y-4">
      <section aria-label="Vulnerabilities summary" className="grid grid-cols-2 gap-2">
        <Stat
          label="Vulnerabilities"
          value={findings}
          detail="issues no other platform item reports"
          tone={findings > 0 ? 'amber' : 'teal'}
        />
        <Stat label="Files" value={overview ? overview.files : '—'} detail="with at least one vulnerability" />
        <Stat
          label="Most found"
          value={top.length > 0 ? signalLabel(top[0].key) : 'none'}
          detail={top.map((t) => `${t.count} ${signalLabel(t.key)}`).join(' · ') || undefined}
        />
        <Stat
          label="Not finished"
          value={overview ? overview.not_finished : '—'}
          detail={overview && overview.not_finished > 0 ? 'projects the pass did not finish: never read as clean' : 'the pass finished everywhere'}
          tone={overview && overview.not_finished > 0 ? 'red' : undefined}
        />
      </section>

      <div className="flex flex-wrap items-center gap-1.5">
        {overview && (
          <Chip title="Dropped because another platform item already reports the same file and line">
            {overview.already_reported} already reported by the platform
          </Chip>
        )}
        {overview && overview.false_alarms > 0 && (
          <Chip title="Dropped as not the issue they name: input written to a control that HTML-encodes it">
            {overview.false_alarms} false alarm{overview.false_alarms === 1 ? '' : 's'} dropped
          </Chip>
        )}
      </div>

      {overview && overview.not_finished > 0 && (
        <section className="space-y-1">
          <h3 className="text-sm font-semibold text-neutral-900">Not finished</h3>
          <PagedList<SecurityNotFinished>
            load={securityNotFinished(artifactId)}
            resetKey={`${artifactId}|not-finished`}
            noun="projects"
            empty={<p className="text-xs text-neutral-400">Every project analysed was checked for security.</p>}
          >
            {(rows) => (
              <ul className="space-y-0.5 text-[11px]">
                {rows.map((p) => (
                  <li key={p.path}>
                    <span className="break-all font-mono text-neutral-800">{p.path}</span>
                    <span className="ml-1 text-red-700">{p.reason}</span>
                  </li>
                ))}
              </ul>
            )}
          </PagedList>
        </section>
      )}

      <section className="space-y-2">
        <h3 className="text-sm font-semibold text-neutral-900">Findings by file</h3>
        {overview && overview.by_signal.length > 0 && (
          <div className="flex flex-wrap items-center gap-1.5 text-[11px]">
            <span className="text-neutral-500">Issue:</span>
            <button
              type="button"
              onClick={() => setSignal(null)}
              className={`rounded px-2 py-0.5 ${signal === null ? 'bg-violet-100 text-violet-800' : 'text-neutral-600 hover:bg-violet-50'}`}
            >
              all
            </button>
            {overview.by_signal.map((s) => (
              <button
                key={s.key}
                type="button"
                title={s.key}
                onClick={() => setSignal(s.key)}
                className={`rounded px-2 py-0.5 ${signal === s.key ? 'bg-violet-100 text-violet-800' : 'text-neutral-600 hover:bg-violet-50'}`}
              >
                {signalLabel(s.key)} · {s.count}
              </button>
            ))}
          </div>
        )}
        <PagedList<CodeFileFindings>
          load={securityFiles(artifactId, signal)}
          resetKey={`${artifactId}|${signal ?? ''}`}
          noun="files"
          empty={<p className="text-xs text-neutral-400">No vulnerability found in the projects that were checked.</p>}
        >
          {(rows) => (
            <FileGroups
              rows={rows}
              localPath={localPath}
              head={['Issue', 'Where', 'Rule']}
              finding={(f) => (
                <>
                  <td className="py-1 pr-3 text-[11px] text-neutral-800" title={f.message}>
                    {signalLabel(f.signal)}
                  </td>
                  <td className="break-all py-1 pr-3 font-mono text-[11px] text-neutral-600" title={f.member ?? undefined}>
                    {f.member ? shortMember(f.member) : 'page or configuration'}
                  </td>
                  <td className="py-1 pr-3 font-mono text-[11px] text-neutral-500" title={f.message}>
                    {f.ruleId}
                  </td>
                </>
              )}
            />
          )}
        </PagedList>
      </section>

      {overview && overview.already_reported + overview.false_alarms > 0 && (
        <section className="space-y-2">
          <label className="flex items-center gap-1.5 text-xs text-neutral-600">
            <input type="checkbox" checked={showDropped} onChange={(e) => setShowDropped(e.target.checked)} />
            Show the {overview.already_reported + overview.false_alarms} dropped finding
            {overview.already_reported + overview.false_alarms === 1 ? '' : 's'} and why each was dropped
          </label>
          {showDropped && (
            <PagedList<SecurityDropped>
              load={securityDropped(artifactId)}
              resetKey={`${artifactId}|security-dropped`}
              noun="dropped findings"
              empty={<p className="text-xs text-neutral-400">Nothing was dropped.</p>}
            >
              {(rows) => (
                <Table head={['File', 'Rule', 'Why it was dropped']} minWidth={640}>
                  {rows.map((d) => (
                    <tr key={`${d.path}|${d.line}|${d.ruleId}`} className="border-b border-neutral-100 align-top last:border-0">
                      <td className="break-all py-1 pr-3 font-mono text-[11px]">
                        <SourceLink localPath={localPath} filePath={d.path} line={d.line} className="text-violet-700">
                          {d.path}:{d.line}
                        </SourceLink>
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
      )}

      {overview && overview.rules.length > 0 && (
        <p className="text-[11px] text-neutral-400">
          Rules {overview.rules.join(', ')}: Microsoft's security analyzers (CA) and the platform's own checks of pages, web.config and logins
          written in code (MPS). Only issues no other platform item reports; report only, no code is changed.
        </p>
      )}
    </div>
  )
}
