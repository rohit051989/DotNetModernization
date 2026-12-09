import { Fragment, type ReactNode } from 'react'
import type { CodeFileFindings, FileFinding } from '../../api/results'
import { Table } from '../workflow/artifacts/renderers'
import { percent } from './codeAnalysisCounts'
import { SourceLink } from './SourceLink'

// The Unused code & vulnerabilities tab's shared parts (38-UNUSED-CODE-AND-VULNERABILITY-ANALYSIS.md Part O): a section's small dashboard of
// figures, and its findings grouped by file.

/** One figure of a section's dashboard. */
export function Stat({ label, value, detail, tone }: { label: string; value: ReactNode; detail?: ReactNode; tone?: 'amber' | 'red' | 'teal' }) {
  const border =
    tone === 'red' ? 'border-red-200 bg-red-50' : tone === 'amber' ? 'border-amber-200 bg-amber-50' : tone === 'teal' ? 'border-teal-200 bg-teal-50' : 'border-neutral-200 bg-white'
  return (
    <div className={`min-w-0 rounded border px-3 py-2 ${border}`}>
      <span className="block text-[11px] font-medium uppercase tracking-wide text-neutral-400">{label}</span>
      <span className="block truncate text-lg font-semibold text-neutral-900">{value}</span>
      {detail && <span className="block text-xs text-neutral-500">{detail}</span>}
    </div>
  )
}

/** A thin bar for a share: how much of a file is unused. */
export function ShareBar({ part, whole }: { part: number; whole: number }) {
  const width = whole > 0 ? Math.min(100, Math.max(part > 0 ? 2 : 0, (part / whole) * 100)) : 0
  return (
    <span className="inline-block h-1.5 w-16 overflow-hidden rounded bg-neutral-100 align-middle" aria-hidden="true">
      <span className="block h-full bg-amber-400" style={{ width: `${width}%` }} />
    </span>
  )
}

interface FileGroupsProps {
  rows: CodeFileFindings[]
  localPath: string | null
  /** The columns of a finding after its lines: kind, rule, ... */
  head: string[]
  finding: (f: FileFinding, file: CodeFileFindings) => ReactNode
  /** Whether each file shows its size (the Unused code section). */
  sized?: boolean
}

/** Findings grouped by file: a row per file, its findings beneath it. */
export function FileGroups({ rows, localPath, head, finding, sized = false }: FileGroupsProps) {
  return (
    <Table head={['Lines', ...head]} minWidth={760}>
      {rows.map((file) => (
        <Fragment key={`${file.project}|${file.path}`}>
          <tr className="border-b border-neutral-200 bg-neutral-50">
            <td colSpan={head.length + 1} className="py-1.5 pr-3">
              <div className="flex flex-wrap items-center gap-x-3 gap-y-0.5">
                <SourceLink localPath={localPath} filePath={file.path} line={file.findings[0]?.line ?? 1} className="break-all font-mono text-[11px] font-medium text-violet-700">
                  {file.path}
                </SourceLink>
                <span className="text-[11px] text-neutral-500">
                  {file.findings.length} finding{file.findings.length === 1 ? '' : 's'}
                </span>
                {sized &&
                  (file.codeLines !== null && file.codeLines !== undefined && file.unusedLines !== null && file.unusedLines !== undefined ? (
                    <span className="flex items-center gap-1.5 text-[11px] text-neutral-600" title="Lines of code inside unused or unreferenced members, of the file's lines of code">
                      <ShareBar part={file.unusedLines} whole={file.codeLines} />
                      <span className="font-medium">{percent(file.unusedLines, file.codeLines)} unused</span>
                      <span className="text-neutral-400">
                        {file.unusedLines} of {file.codeLines} lines
                      </span>
                    </span>
                  ) : (
                    <span className="text-[11px] text-neutral-400">size not measured: rescan</span>
                  ))}
                <span className="font-mono text-[11px] text-neutral-400">{file.project.split('/').pop()}</span>
              </div>
            </td>
          </tr>
          {file.findings.map((f) => (
            <tr key={`${file.path}|${f.line}|${f.ruleId}|${f.member ?? ''}`} className="border-b border-neutral-100 align-top last:border-0">
              <td className="whitespace-nowrap py-1 pl-3 pr-3 font-mono text-[11px]">
                <SourceLink localPath={localPath} filePath={file.path} line={f.line} className="text-violet-700">
                  {f.endLine && f.endLine > f.line ? `${f.line}–${f.endLine}` : f.line}
                </SourceLink>
              </td>
              {finding(f, file)}
            </tr>
          ))}
        </Fragment>
      ))}
    </Table>
  )
}
