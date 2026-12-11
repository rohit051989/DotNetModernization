import { useState } from 'react'
import { ApiError } from '../../api/client'
import { checkConversionExtension } from '../../api/conversion'
import type { ConversionEntry, ConversionExtension } from '../../types/conversion'

/** An installation-specific extension's path of a conversion, when the repository's machine enables one: its runbook
 * section, offered straight after preparation whatever the stage, its "Check result" (the extension's post-check of the
 * worktree: it reports, never fixes) with the problems found, and the answers read back for the work items that needed
 * a design decision. Nothing is shown on an installation without an extension. */

function Pre({ text }: { text: string }) {
  return (
    <pre className="max-h-[32rem] overflow-auto whitespace-pre-wrap break-words rounded border border-neutral-200 bg-neutral-50 p-2 font-mono text-[11px] leading-snug text-neutral-800">
      {text}
    </pre>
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
      {(extension.needsDecision ?? []).length > 0 && (
        <p className="text-xs text-amber-800">
          Needs a design decision, asked during goal creation: {(extension.needsDecision ?? []).join(', ')}
        </p>
      )}
      {check && (
        <div className="space-y-1 text-xs" data-testid="extension-check">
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
      )}
      <details className="rounded border border-neutral-200">
        <summary className="cursor-pointer px-2 py-1 text-xs font-medium text-neutral-700">Runbook for {extension.name}</summary>
        <div className="p-2">
          <Pre text={extension.runbook} />
        </div>
      </details>
    </div>
  )
}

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
