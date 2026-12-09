import { useEffect, useState } from 'react'
import { getHardcodedPathSummary, getLlmStatus, getPathCategories, hardcodedPathsPage, syncLlm } from '../../../api/paths'
import { CollapsibleSection } from '../../../components/CollapsibleSection'
import { PagedList } from '../../../components/PagedList'
import { openExecution } from '../../../navigation'
import { ENGINE_NAMES, type ConversionEngine } from '../../../types/catalog'
import { SourceLink } from '../SourceLink'
import { counted } from '../repositoryTabs'
import { surfaceSectionId } from '../surfaceSections'
import { CategoryDecisionList, DecisionStatus } from './PathDecisions'
import type {
  HardcodedPath,
  HardcodedPathSummary,
  LlmStatus,
  LlmSuggestion,
  PathCategory,
  TargetDecision,
} from '../../../types/paths'

/** A path the LLM has not categorised yet (path_categories.json "pending"). */
const PENDING = 'PENDING'

interface HardcodedPathsProps {
  repositoryId: string
  refreshToken: number
}

/** The Surface tab's Hardcoded paths section: collapsible, with its count on its jump link (reviewer, 27 Nov: moved
 * here from Projects & fingerprint). */
export function HardcodedPathsSection({ repositoryId, refreshToken }: HardcodedPathsProps) {
  const [summary, setSummary] = useState<HardcodedPathSummary | null | undefined>(undefined)

  useEffect(() => {
    let live = true
    setSummary(undefined)
    getHardcodedPathSummary(repositoryId).then((s) => live && setSummary(s), () => live && setSummary(null))
    return () => {
      live = false
    }
  }, [repositoryId, refreshToken])

  const known = summary && summary.scanned ? summary : null
  const line =
    summary === undefined
      ? 'loading…'
      : summary === null
        ? 'could not be loaded'
        : !summary.scanned
          ? 'not scanned yet'
          : `${counted(summary.total, 'path')} used in the code`

  return (
    <CollapsibleSection
      id={surfaceSectionId(repositoryId, 'paths')}
      title="Hardcoded paths"
      count={known ? counted(known.total, 'hardcoded path') : undefined}
      summary={line}
      rowCount={known ? known.total : undefined}
      persist="browser"
      variant="nested"
    >
      <p className="mb-2 text-xs text-neutral-500">
        Every hardcoded file, network, URI or device path the code uses: what the application uses it for, and the recommended
        correction.
      </p>
      <HardcodedPaths repositoryId={repositoryId} refreshToken={refreshToken} />
    </CollapsibleSection>
  )
}

/** Every hardcoded path the repository's code uses (path-classification; a path with no use in the code is not shown):
 * source file (a link to the code), path type, usage (where the code uses it), category (the LLM's, "Not categorised
 * yet" until it has run), actual usage,
 * the engagement's decision for its category (none until chosen), and the LLM's finding, explanation and recommended action;
 * above them, the engagement's decision per category (38-PATH-CLASSIFICATION.md Parts H and I). */
export function HardcodedPaths({ repositoryId, refreshToken }: HardcodedPathsProps) {
  const [summary, setSummary] = useState<HardcodedPathSummary | null>(null)
  const [categories, setCategories] = useState<PathCategory[]>([])
  const [llm, setLlm] = useState<LlmStatus | null>(null)
  const [llmNote, setLlmNote] = useState<{ ok: boolean; text: string } | null>(null)
  // Bumped when the LLM's answers were just imported, so the table and its counts load again.
  const [imported, setImported] = useState(0)

  // Opening the table checks for the agent's answers (38-PATH-CLASSIFICATION.md Part F: "once we reload the page"):
  // the owner's check imports a new answers.json; anyone else, or another machine, only reads where it stands.
  useEffect(() => {
    let live = true
    setLlmNote(null)
    syncLlm(repositoryId).then(
      (outcome) => {
        if (!live) return
        setLlm(outcome.status)
        if (outcome.result === 'imported') {
          setLlmNote({ ok: true, text: outcome.message ?? 'Imported' })
          setImported((n) => n + 1)
        }
      },
      () => getLlmStatus(repositoryId).then((s) => live && setLlm(s), () => live && setLlm(null)),
    )
    return () => {
      live = false
    }
  }, [repositoryId, refreshToken])

  useEffect(() => {
    let live = true
    getHardcodedPathSummary(repositoryId).then((s) => live && setSummary(s), () => live && setSummary(null))
    getPathCategories().then((c) => live && setCategories(c.categories), () => live && setCategories([]))
    return () => {
      live = false
    }
  }, [repositoryId, refreshToken, imported])

  if (summary && !summary.scanned) {
    return <p className="text-sm text-neutral-400">Not scanned for hardcoded paths yet: rescan the repository.</p>
  }

  return (
    <div className="space-y-2">
      {summary && summary.total > 0 && (
        <div className="flex flex-wrap gap-1.5 text-[11px]" data-testid="hardcoded-path-counts">
          {categories
            .filter((c) => summary.byCategory[c.id])
            .map((c) => (
              <span key={c.id} title={c.description} className="rounded border border-neutral-200 bg-neutral-50 px-1.5 py-0.5 text-neutral-600">
                {summary.byCategory[c.id]} {c.name}
              </span>
            ))}
          {summary.byCategory[PENDING] > 0 && (
            <span
              title="The LLM decides each path's category: the workflow waits at its LLM step (path-category-llm) for the runbook to be run."
              className="rounded border border-dashed border-neutral-300 px-1.5 py-0.5 italic text-neutral-500"
            >
              {summary.byCategory[PENDING]} not categorised yet
            </span>
          )}
        </div>
      )}
      {summary && summary.total > 0 && llm && <LlmBanner status={llm} note={llmNote} />}
      {summary && summary.total > 0 && (
        <CategoryDecisionsPanel engagementId={summary.engagementId} refreshToken={refreshToken} />
      )}
      <PagedList<HardcodedPath>
        load={hardcodedPathsPage(repositoryId)}
        resetKey={`${repositoryId}|${refreshToken}|${imported}|hardcoded-paths`}
        noun="hardcoded paths"
        empty={<p className="text-sm text-neutral-400">No hardcoded path was found in this repository.</p>}
      >
        {(visible) => (
          // Its own scroll area, so the header stays in view while the rows scroll (reviewer, 27 Nov).
          <div className="max-h-[70vh] overflow-auto rounded border border-neutral-100" data-testid="hardcoded-paths-scroll">
          <table className="w-full min-w-[1100px] table-fixed text-left text-xs">
            <colgroup>
              <col className="w-[15%]" />
              <col className="w-[10%]" />
              <col className="w-[17%]" />
              <col className="w-[10%]" />
              <col className="w-[15%]" />
              <col className="w-[13%]" />
              <col className="w-[20%]" />
            </colgroup>
            <thead className="sticky top-0 z-10 bg-white text-neutral-400 shadow-[0_1px_0_0_#e5e5e5]">
              <tr>
                <th className="py-1.5 pl-2 pr-3 font-medium">Source file</th>
                <th className="py-1.5 pr-3 font-medium">Path type</th>
                <th className="py-1.5 pr-3 font-medium" title="Where the code uses the path: the locations the LLM reads">Usage</th>
                <th className="py-1.5 pr-3 font-medium">Category</th>
                <th className="py-1.5 pr-3 font-medium">Actual usage</th>
                <th className="py-1.5 pr-3 font-medium">Target decision</th>
                <th className="py-1.5 pr-2 font-medium">LLM Suggestion</th>
              </tr>
            </thead>
            <tbody>
              {visible.map((path) => (
                <tr key={path.id} className="border-t border-neutral-100 align-top">
                  <td className="break-all py-1.5 pl-2 pr-3 font-mono" data-testid="path-source">
                    <SourceLink localPath={null} filePath={path.sourceFile} line={path.line ?? 1} className="text-violet-700" title={`${path.sourceFile}${path.line ? `:${path.line}` : ''}`}>
                      {path.sourceFile.split('/').pop()}
                      {path.line ? `:${path.line}` : ''}
                    </SourceLink>
                  </td>
                  <td className="py-1.5 pr-3 text-neutral-600">{path.pathTypeName}</td>
                  <td className="break-all py-1.5 pr-3 font-mono text-[11px]" data-testid="code-locations">
                    {(path.codeLocations ?? []).length === 0 ? (
                      <span className="font-sans text-neutral-400">—</span>
                    ) : (
                      path.codeLocations.map((l) => (
                        <span key={`${l.file}:${l.line}`} className="block">
                          <SourceLink localPath={null} filePath={l.file} line={l.line ?? 1} className="text-violet-700" title={`${l.file}${l.line ? `:${l.line}` : ''}`}>
                            {l.file.split('/').pop()}
                            {l.line ? `:${l.line}` : ''}
                          </SourceLink>
                          {(l.inClass || l.inMethod) && (
                            <span className="block pl-2 font-sans text-neutral-400">
                              in {[l.inClass, l.inMethod ? `${l.inMethod}()` : null].filter(Boolean).join('.')}
                            </span>
                          )}
                          {l.usedBy && (
                            // Used where the C# code does not name it: by IIS, or by a library call.
                            <span className="block pl-2 font-sans text-neutral-500" data-testid="used-by">
                              used by {l.usedBy}
                            </span>
                          )}
                        </span>
                      ))
                    )}
                  </td>
                  <td className={`py-1.5 pr-3 ${path.category === PENDING ? 'italic text-neutral-400' : 'font-medium text-neutral-800'}`}>
                    <span
                      title={path.llmSuggestion?.categoryReason ?? undefined}
                      className={path.llmSuggestion?.categoryReason ? 'cursor-help' : undefined}
                      data-testid="path-category"
                    >
                      {path.categoryName}
                    </span>
                  </td>
                  <td className="py-1.5 pr-3 text-neutral-600">{path.actualUsage}</td>
                  <td className="py-1.5 pr-3" data-testid="target-decision">
                    <Decision
                      decision={path.targetDecision}
                      noneNeeded={categories.find((c) => c.id === path.category)?.decision_needed === false}
                    />
                  </td>
                  <td className="break-words py-1.5 pr-2 text-neutral-600" data-testid="llm-suggestion">
                    <Suggestion suggestion={path.llmSuggestion} executionId={path.method === 'llm' ? null : llm?.waitingExecutionId} />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          </div>
        )}
      </PagedList>
    </div>
  )
}

/** The path's target decision: its own (an exception), else its category's, with its status; or "Not decided yet". */
function Decision({ decision, noneNeeded }: { decision: TargetDecision | undefined; noneNeeded?: boolean }) {
  if (noneNeeded && !decision?.name) return <span className="text-neutral-500">No change needed</span>
  if (!decision || !decision.name) return <span className="italic text-neutral-400">Not decided</span>
  return (
    <span>
      <span className="font-medium text-neutral-800">{decision.name}</span>
      <DecisionStatus status={decision.status} />
      {decision.source === 'path' && <span className="block text-[11px] text-neutral-400">this path only</span>}
      {decision.source === 'default' && <span className="block text-[11px] text-neutral-400">default</span>}
    </span>
  )
}

/** Opens the discovery execution waiting at the LLM step: the runbook and prompt to run there. None without one. */
function RunLlmButton({ executionId, label = 'Run LLM category mapping' }: { executionId: string | null | undefined; label?: string }) {
  if (!executionId) return null
  return (
    <button
      type="button"
      onClick={() => openExecution(executionId)}
      className="rounded border border-violet-300 bg-white px-2 py-0.5 text-[11px] font-medium text-violet-700 hover:bg-violet-50"
      data-testid="run-llm-mapping"
    >
      {label}
    </button>
  )
}

/** Where the LLM category mapping stands, above the table: waiting (with the button), refused (with why), just
 * imported, or not allowed for the engagement. Nothing once every path is mapped and nothing new happened. */
function LlmBanner({ status, note }: { status: LlmStatus; note: { ok: boolean; text: string } | null }) {
  const by = status.lastImport?.engine
    ? ` (${ENGINE_NAMES[status.lastImport.engine as ConversionEngine] ?? status.lastImport.engine}${status.lastImport.model ? `, ${status.lastImport.model}` : ''})`
    : ''
  if (note?.ok) {
    return (
      <p className="rounded border border-emerald-200 bg-emerald-50 px-2 py-1.5 text-xs text-emerald-800" data-testid="llm-banner">
        LLM answers read: {note.text.replace(/^Imported: /, '')}{by}.
      </p>
    )
  }
  if (status.state === 'all-mapped') return null
  if (status.state === 'not-allowed') {
    return (
      <p className="rounded border border-neutral-200 bg-neutral-50 px-2 py-1.5 text-xs text-neutral-600" data-testid="llm-banner">
        The LLM category mapping needs GitHub Copilot or Claude Code allowed for this engagement (an admin:
        python -m app.engine.allowlist).
      </p>
    )
  }
  if (status.state === 'refused') {
    return (
      <div className="rounded border border-red-200 bg-red-50 px-2 py-1.5 text-xs text-red-800" data-testid="llm-banner">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <span className="font-medium">The LLM's answers were refused; nothing was recorded.</span>
          <RunLlmButton executionId={status.waitingExecutionId} label="Open the runbook" />
        </div>
        {status.lastCheck?.message && <pre className="mt-1 whitespace-pre-wrap font-sans">{status.lastCheck.message}</pre>}
      </div>
    )
  }
  return (
    <div className="flex flex-wrap items-center justify-between gap-2 rounded border border-amber-200 bg-amber-50 px-2 py-1.5 text-xs text-amber-900" data-testid="llm-banner">
      <span>
        {counted(status.waiting, 'path')} not categorised yet: the LLM category mapping decides their category and
        suggestion. {status.waitingExecutionId ? 'The workflow waits at the LLM step: run its runbook in GitHub Copilot or Claude Code.' : 'A rescan runs the LLM step.'}
      </span>
      <RunLlmButton executionId={status.waitingExecutionId} />
    </div>
  )
}

/** The LLM's finding, explanation and recommended action; for a path it has not answered yet, the button to run it. */
function Suggestion({ suggestion, executionId }: { suggestion: LlmSuggestion | null; executionId: string | null | undefined }) {
  if (!suggestion) return executionId ? <RunLlmButton executionId={executionId} /> : <span className="text-neutral-400">—</span>
  return (
    <div className="space-y-0.5">
      <p>
        <span className="font-medium text-neutral-700">Finding:</span> {suggestion.finding}
      </p>
      <p>
        <span className="font-medium text-neutral-700">Explanation:</span> {suggestion.explanation}
      </p>
      <p>
        <span className="font-medium text-neutral-700">Recommended Action:</span> {suggestion.recommendedAction}
      </p>
      {suggestion.recommendedTargetDecisionName && (
        <p>
          <span className="font-medium text-neutral-700">Recommended Target Decision:</span>{' '}
          <span title={suggestion.targetDecisionReason ?? undefined} className={suggestion.targetDecisionReason ? 'cursor-help' : undefined}>
            {suggestion.recommendedTargetDecisionName}
          </span>
        </p>
      )}
    </div>
  )
}

/** The engagement's target decision per category, display only (38-PATH-CLASSIFICATION.md Parts H and I). Collapsed
 * until opened. */
function CategoryDecisionsPanel({ engagementId, refreshToken }: { engagementId: string; refreshToken: number }) {
  const [open, setOpen] = useState(false)
  return (
    <div className="rounded border border-neutral-200" data-testid="category-decisions-panel">
      <button type="button" className="w-full px-2 py-1 text-left text-[11px] font-medium text-neutral-600" onClick={() => setOpen((o) => !o)}>
        {open ? '▾' : '▸'} Decision per category (this engagement)
      </button>
      {open && (
        <div className="space-y-1 border-t border-neutral-100 px-2 py-1.5">
          <p className="text-[11px] text-neutral-500">
            One catalog item (hardcoded path) plus one category is one decision.
          </p>
          <CategoryDecisionList engagementId={engagementId} refreshToken={refreshToken} editable={false} />
        </div>
      )}
    </div>
  )
}
