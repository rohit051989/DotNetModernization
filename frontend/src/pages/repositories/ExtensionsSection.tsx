import { useState } from 'react'
import { ApiError } from '../../api/client'
import { checkConversionExtension, skipConversionStage } from '../../api/conversion'
import { MarkdownDocument } from '../../components/Markdown'
import type { ConversionEntry, ConversionExtension, ExtensionCheck } from '../../types/conversion'

/** An installation-specific extension's path of a conversion, when the repository's machine enables one.
 *
 * In a conversion of the extension's own mode (ExtensionModeCard) it is the whole path: one card with its runbook
 * section, its post-check button (named by the extension) with the result shown in the card, and Skip, with a reason,
 * which finishes the conversion's workflow. Its status reads waiting, in progress, checked (passed or with problems) or
 * skipped. Nothing of the ai-assistant mode is shown with it.
 *
 * In a "mixed" conversion (prepared before modes, with every input set: ExtensionsSection) it is shown as it always was,
 * beside both engines' stages and sections: its runbook section, offered straight after preparation whatever the stage,
 * and "Check result". The check reports, never fixes; the answers read back for the work items that needed a design
 * decision are listed. Nothing is shown on an installation without an extension. */

function CheckResult({ check, testId = 'extension-check' }: { check: ExtensionCheck; testId?: string }) {
  return (
    <div className="space-y-1 text-xs" data-testid={testId}>
      <p className={check.passed ? 'text-emerald-800' : 'text-red-800'}>
        {check.passed ? 'Check passed' : `Check found ${check.problems.length} problem(s)`}
        {check.at ? ` (${check.at})` : ''}; {check.goals.length} goal(s) created.
      </p>
      {check.problems.length > 0 && (
        <ul className="list-disc space-y-0.5 pl-4 font-mono text-[11px] text-red-800">
          {check.problems.map((p, i) => <li key={i} className="break-all">{p}</li>)}
        </ul>
      )}
      {check.answers.length > 0 && (
        <div data-testid="extension-answers">
          <p className="font-medium text-neutral-700">Answers given for the work items that needed a design decision</p>
          <ul className="list-disc space-y-0.5 pl-4">
            {check.answers.map((a) => (
              <li key={a.workItem}>
                <span className="font-mono">{a.workItem}</span> {a.change}: {a.answer}
                {a.how ? <span className="text-neutral-500"> ({a.how})</span> : null}
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  )
}

function NeedsDecision({ extension }: { extension: ConversionExtension }) {
  const items = extension.needsDecision ?? []
  if (items.length === 0) return null
  return (
    <p className="text-xs text-amber-800">
      Needs a design decision, asked during goal creation: {items.join(', ')}
    </p>
  )
}

function Extension({ repositoryId, number, extension, refusal, onChanged }: {
  repositoryId: string
  number: number
  extension: ConversionExtension
  refusal: string | null
  onChanged: () => void
}) {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const check = extension.check ?? null

  async function run() {
    setBusy(true)
    setError(null)
    try {
      await checkConversionExtension(repositoryId, number, extension.id)
      onChanged()
    } catch (e) {
      setError(e instanceof ApiError ? e.message : String(e))
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="space-y-2 rounded border border-indigo-200 p-2" data-testid={`extension-${extension.id}`}>
      <div className="flex flex-wrap items-center gap-2">
        <span className="text-xs font-medium text-neutral-800">{extension.name}</span>
        <span className="text-[11px] text-neutral-500">no review stage: available straight after preparation</span>
        {extension.prepared !== false && (
          <button
            type="button"
            onClick={run}
            disabled={busy || !!refusal}
            title={refusal ?? `Check what ${extension.name} created in the worktree`}
            className="rounded border border-indigo-300 bg-indigo-50 px-2 py-0.5 text-xs font-medium text-indigo-800 hover:bg-indigo-100 disabled:opacity-50"
          >
            {busy ? 'Checking…' : 'Check result'}
          </button>
        )}
      </div>
      {extension.prepared === false && (
        <p className="text-xs text-neutral-500" data-testid="extension-not-prepared">
          Not prepared for {extension.name}: {extension.notPrepared}.
        </p>
      )}
      {error && <p className="text-xs text-red-700">{error}</p>}
      <NeedsDecision extension={extension} />
      {check && <CheckResult check={check} />}
      <details className="rounded border border-neutral-200">
        <summary className="cursor-pointer px-2 py-1 text-xs font-medium text-neutral-700">Runbook for {extension.name}</summary>
        <div className="p-2">
          <MarkdownDocument text={extension.runbook} testId={`extension-runbook-${extension.id}`} />
        </div>
      </details>
    </div>
  )
}

/** A "mixed" conversion's extension paths, beside both engines'. */
export function ExtensionsSection({ repositoryId, entry, refusal, onChanged }: {
  repositoryId: string
  entry: ConversionEntry
  refusal: string | null
  onChanged: () => void
}) {
  const extensions = entry.extensions ?? []
  if (extensions.length === 0) return null
  return (
    <div className="space-y-2">
      {extensions.map((x) => (
        <Extension key={x.id} repositoryId={repositoryId} number={entry.number} extension={x} refusal={refusal} onChanged={onChanged} />
      ))}
    </div>
  )
}

type ExtensionStatus = 'waiting' | 'in progress' | 'checked, passed' | 'checked, with problems' | 'skipped'

/** Skipped once its conversion stage was skipped; checked once its post-check ran (passed or with problems); in
 * progress once its start marker is in the worktree or the branch has the assistant's work; waiting before. */
function extensionStatus(entry: ConversionEntry, extension: ConversionExtension | null): ExtensionStatus {
  const stage = (entry.stages ?? []).find((s) => s.stage === 'conversion')
  if (stage?.status === 'skipped') return 'skipped'
  if (extension?.check) return extension.check.passed ? 'checked, passed' : 'checked, with problems'
  if (extension?.started || stage?.status === 'in_progress' || entry.state === 'run' || entry.state === 'verified') return 'in progress'
  return 'waiting'
}

const STATUS_STYLE: Record<ExtensionStatus, string> = {
  waiting: 'border-neutral-200 bg-neutral-50 text-neutral-600',
  'in progress': 'border-sky-200 bg-sky-50 text-sky-800',
  'checked, passed': 'border-emerald-200 bg-emerald-50 text-emerald-800',
  'checked, with problems': 'border-red-200 bg-red-50 text-red-800',
  skipped: 'border-neutral-300 bg-neutral-100 text-neutral-600',
}

/** A conversion of an extension's own mode: its one card. */
export function ExtensionModeCard({ repositoryId, entry, refusal, onChanged }: {
  repositoryId: string
  entry: ConversionEntry
  refusal: string | null
  onChanged: () => void
}) {
  const [busy, setBusy] = useState(false)
  const [message, setMessage] = useState<string | null>(null)
  const [skipping, setSkipping] = useState(false)
  const [reason, setReason] = useState('')
  const extension = (entry.extensions ?? []).find((x) => x.id === entry.mode) ?? (entry.extensions ?? [])[0] ?? null
  const name = extension?.name ?? entry.mode_name ?? entry.mode ?? ''
  const stage = (entry.stages ?? []).find((s) => s.stage === 'conversion') ?? null
  const status = extensionStatus(entry, extension)
  const finished = status === 'skipped' || stage?.status === 'completed'
  const checkLabel = extension?.checkLabel ?? 'Check result'

  async function act(action: () => Promise<unknown>, done: string) {
    setBusy(true)
    setMessage(null)
    try {
      await action()
      setMessage(done)
      onChanged()
    } catch (e) {
      setMessage(e instanceof ApiError ? e.message : String(e))
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="space-y-2 rounded border border-indigo-200 p-2" data-testid="extension-mode-card">
      <div className="flex flex-wrap items-center gap-2">
        <span className="text-xs font-medium text-neutral-800">{name}</span>
        <span className={`rounded border px-1.5 text-[11px] ${STATUS_STYLE[status]}`} data-testid="extension-status">{status}</span>
        {extension && extension.prepared !== false && !finished && (
          <button
            type="button"
            onClick={() => act(() => checkConversionExtension(repositoryId, entry.number, extension.id), 'Checked.')}
            disabled={busy || !!refusal}
            title={refusal ?? `Check what ${name} created in the worktree`}
            data-testid="extension-check-button"
            className="rounded border border-indigo-300 bg-indigo-50 px-2 py-0.5 text-xs font-medium text-indigo-800 hover:bg-indigo-100 disabled:opacity-50"
          >
            {busy ? 'Checking…' : checkLabel}
          </button>
        )}
        {stage && !finished && !refusal && !skipping && (
          <button type="button" onClick={() => setSkipping(true)} disabled={busy} data-testid="extension-skip"
            className="text-[11px] text-neutral-600 underline decoration-dotted hover:text-neutral-800 disabled:opacity-50">
            Skip
          </button>
        )}
        {stage && skipping && (
          <span className="flex flex-wrap items-center gap-1" data-testid="extension-skip-form">
            <input value={reason} onChange={(e) => setReason(e.target.value)} placeholder="Why skip it?"
              aria-label={`Why skip ${name}`} className="w-64 rounded border border-neutral-300 px-1 py-0.5 text-xs" />
            <button type="button" disabled={busy || !reason.trim()}
              onClick={() => {
                const why = reason.trim()
                setSkipping(false)
                setReason('')
                void act(() => skipConversionStage(repositoryId, entry.number, 'conversion', why, stage.version), `${name} skipped.`)
              }}
              className="rounded border border-neutral-300 px-1.5 py-0.5 text-xs hover:bg-neutral-50 disabled:opacity-50">
              Skip {name}
            </button>
            <button type="button" onClick={() => setSkipping(false)} className="text-xs text-neutral-500">Cancel</button>
          </span>
        )}
        {message && <span className="text-xs text-neutral-600">{message}</span>}
      </div>
      {status === 'skipped' && stage?.reason && (
        <p className="text-xs text-neutral-600" data-testid="extension-skipped">Skipped: {stage.reason}</p>
      )}
      {!extension && (
        <p className="text-xs text-neutral-500">{name} is not enabled on this machine: its runbook section and check are not available here.</p>
      )}
      {extension?.prepared === false && (
        <p className="text-xs text-neutral-500" data-testid="extension-not-prepared">
          Not prepared for {name}: {extension.notPrepared}.
        </p>
      )}
      {extension && <NeedsDecision extension={extension} />}
      {extension?.check && <CheckResult check={extension.check} />}
      {extension && (
        <details open={!finished} className="rounded border border-neutral-200">
          <summary className="cursor-pointer px-2 py-1 text-xs font-medium text-neutral-700">
            Runbook for {name} <span className="font-mono font-normal text-neutral-500">{entry.runbook_path}</span>
          </summary>
          <div className="p-2">
            <MarkdownDocument text={extension.runbook} testId="extension-runbook" />
          </div>
        </details>
      )}
    </div>
  )
}
