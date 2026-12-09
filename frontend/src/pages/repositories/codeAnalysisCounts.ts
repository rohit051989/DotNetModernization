import { num, obj, type Json } from '../workflow/artifacts/adapters'

/** The unused-code pass's own counts: the summary's totals include the security pass (unused-code-and-vulnerability-analysis 1.1.0), whose
 * findings and drops belong elsewhere. A 1.0.0 result has neither, so its totals stand; an early 1.1.0 result counted
 * only the security drops already reported. */
export function unusedCounts(summary: Json): { findings: number; dropped: number } {
  return {
    findings: num(summary.findingCount) - num(summary.securityFindingCount),
    dropped: num(summary.droppedCount) - num(summary.securityDroppedCount ?? summary.alreadyReportedCount),
  }
}

/** A count with its thousands grouped, the same on every machine: 12,345. */
export function grouped(n: number): string {
  return n.toLocaleString('en-US')
}

/** A share as the tab shows it: one decimal, "<0.1%" for a little more than nothing, "0%" when there is nothing. */
export function percent(part: number, whole: number): string {
  if (whole <= 0 || part <= 0) return '0%'
  const value = (part / whole) * 100
  if (value < 0.1) return '<0.1%'
  return `${value.toFixed(1).replace(/\.0$/, '')}%`
}

/** The size of the code analysed and of its unused part (38-UNUSED-CODE-AND-VULNERABILITY-ANALYSIS.md Part O, code-analysis 1.2.0); null for an
 * older result, which was never measured. */
export interface CodeSize {
  files: number
  lines: number
  unusedLines: number
  publicLines: number
  filesWithUnused: number
}
export function codeSize(summary: Json): CodeSize | null {
  if (summary.codeLineCount === undefined || summary.codeLineCount === null) return null
  return {
    files: num(summary.codeFileCount),
    lines: num(summary.codeLineCount),
    unusedLines: num(summary.unusedLineCount),
    publicLines: num(summary.unreferencedPublicLineCount),
    filesWithUnused: num(summary.filesWithUnusedCount),
  }
}

/** The Overview's Unused code card (Part O): the % of the lines of code that is unused, from the stored result's head. */
export function unusedCodeFigure(head: Json): { value: string | number; detail?: string; tone?: 'amber' } {
  const passes = obj(head.passes)
  const summary = obj(head.summary)
  if (passes.unusedCode === false) return { value: 'off', detail: 'code analysis is turned off' }
  const size = codeSize(summary)
  const notChecked = num(summary.notCheckedCount)
  const unchecked = notChecked > 0 ? ` · ${notChecked} project${notChecked === 1 ? '' : 's'} not checked` : ''
  if (!size) return { value: unusedCounts(summary).findings, detail: `unused findings · rescan to measure the %${unchecked}` }
  return {
    value: percent(size.unusedLines, size.lines),
    detail: `${grouped(size.unusedLines)} of ${grouped(size.lines)} lines of code${unchecked}`,
    tone: notChecked > 0 ? 'amber' : undefined,
  }
}
