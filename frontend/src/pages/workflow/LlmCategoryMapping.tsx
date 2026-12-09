import { useEffect, useState } from 'react'
import { getLlmStatus, prepareLlm, syncLlm } from '../../api/paths'
import { CopyButton } from '../../components/CopyButton'
import { ENGINE_NAMES, type ConversionEngine } from '../../types/catalog'
import type { LlmState, LlmStatus } from '../../types/paths'

const STATE_LABEL: Record<LlmState, string> = {
  'not-allowed': 'no engine allowed',
  'all-mapped': 'all mapped',
  'not-prepared': 'prompt not prepared',
  waiting: 'waiting for answers',
  'answers-new': 'answers to check',
  refused: 'answers refused',
}

const STATE_TONE: Record<LlmState, string> = {
  'not-allowed': 'bg-neutral-100 text-neutral-600',
  'all-mapped': 'bg-emerald-50 text-emerald-700',
  'not-prepared': 'bg-amber-50 text-amber-800',
  waiting: 'bg-amber-50 text-amber-800',
  'answers-new': 'bg-violet-50 text-violet-700',
  refused: 'bg-red-50 text-red-700',
}

function Pre({ text }: { text: string }) {
  return (
    <pre className="max-h-80 overflow-auto whitespace-pre-wrap break-words rounded border border-neutral-200 bg-neutral-50 p-2 font-mono text-[11px] leading-snug text-neutral-800">
      {text}
    </pre>
  )
}

/** The LLM step (path-category-llm) inside its workflow execution (38-PATH-CLASSIFICATION.md Part F): the execution
 * waits here while the repository's paths wait for their category. Shows the runbook and prompt to run in GitHub
 * Copilot or Claude Code, the answers file the agent writes, and Check for answers. The platform reads answers.json
 * within a minute of it being written and the execution continues. */
export function LlmStepPanel({ repositoryId }: { repositoryId: string }) {
  const [status, setStatus] = useState<LlmStatus | null>(null)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    let live = true
    getLlmStatus(repositoryId).then(
      (found) => live && setStatus(found),
      (e: Error) => live && setError(e.message),
    )
    return () => {
      live = false
    }
  }, [repositoryId])

  if (error) return <p className="text-xs text-red-600">{error}</p>
  if (!status) return <p className="text-xs text-neutral-400">Loading…</p>
  return (
    <div className="rounded border border-amber-200 bg-amber-50/40 py-2" data-testid="llm-step-panel">
      <p className="mb-2 px-4 text-xs text-neutral-700">
        <span className={`mr-2 rounded px-1.5 py-0.5 text-[11px] font-medium ${STATE_TONE[status.state]}`}>{STATE_LABEL[status.state]}</span>
        {status.waiting} waiting · {status.mapped} mapped
      </p>
      <RepositoryEntry row={status} repositoryId={repositoryId} onStatus={setStatus} />
    </div>
  )
}

function RepositoryEntry({ row, repositoryId, onStatus }: { row: LlmStatus; repositoryId: string; onStatus: (status: LlmStatus) => void }) {
  const engines = Object.keys(row.runbooks) as ConversionEngine[]
  const [engine, setEngine] = useState<ConversionEngine | null>(engines[0] ?? null)
  const [busy, setBusy] = useState(false)
  const [outcome, setOutcome] = useState<{ ok: boolean; text: string; waiting?: boolean } | null>(null)
  const shown = engine && row.runbooks[engine] ? engine : (engines[0] ?? null)

  async function check() {
    setBusy(true)
    setOutcome(null)
    try {
      const result = await syncLlm(repositoryId)
      onStatus(result.status)
      setOutcome(
        result.result === 'no-answers'
          ? { ok: true, waiting: true,
              text: 'No answers yet: nothing is wrong. Run the runbook above; the agent writes answers.json and the workflow '
                + 'continues by itself within a minute.' }
          : { ok: result.result === 'imported' || result.result === 'unchanged',
              text: result.message ?? result.result },
      )
    } catch (e) {
      setOutcome({ ok: false, text: (e as Error).message })
    } finally {
      setBusy(false)
    }
  }

  async function prepare() {
    setBusy(true)
    setOutcome(null)
    try {
      onStatus(await prepareLlm(repositoryId))
    } catch (e) {
      setOutcome({ ok: false, text: (e as Error).message })
    } finally {
      setBusy(false)
    }
  }

  const button = 'rounded border px-2 py-1 text-xs font-medium disabled:opacity-50'
  return (
    <div className="space-y-3 px-4 pb-4 pl-9 text-xs text-neutral-700">
      {row.state === 'not-allowed' && (
        <p>
          The engagement allows neither GitHub Copilot nor Claude Code to read its code. An admin allows one:{' '}
          <span className="font-mono">python -m app.engine.allowlist allow --engagement … --provider github-copilot</span>.
        </p>
      )}
      {row.state === 'all-mapped' && (
        <p>
          Every path the code uses has its category; the workflow continues within a minute.
          {row.lastImport?.engine && (
            <>
              {' '}Last answers: {ENGINE_NAMES[row.lastImport.engine as ConversionEngine] ?? row.lastImport.engine}
              {row.lastImport.model ? `, ${row.lastImport.model}` : ''}
              {row.lastImport.at ? `, ${new Date(row.lastImport.at).toLocaleString()}` : ''}.
            </>
          )}
        </p>
      )}
      {row.state === 'not-prepared' && (
        <div className="flex flex-wrap items-center gap-2">
          <span>{row.waiting} path(s) wait, and their prompt is not prepared yet.</span>
          <button type="button" disabled={busy} onClick={prepare} className={`${button} border-violet-300 text-violet-700 hover:bg-violet-50`}>
            Prepare the prompt
          </button>
        </div>
      )}
      {row.state === 'refused' && row.lastCheck?.message && (
        <div className="rounded border border-red-200 bg-red-50 p-2 text-red-800" data-testid="llm-refusal">
          <p className="font-medium">The answers in answers.json were refused; nothing was recorded. Ask the agent to correct them, then check again.</p>
          <pre className="mt-1 whitespace-pre-wrap font-sans">{row.lastCheck.message}</pre>
        </div>
      )}
      {shown && (
        <>
          <div className="flex flex-wrap items-center gap-2" role="group" aria-label="Which assistant's runbook to show">
            <span className="text-neutral-500">Run it with:</span>
            {engines.map((e) => (
              <button
                key={e}
                type="button"
                onClick={() => setEngine(e)}
                className={`${button} ${e === shown ? 'border-violet-400 bg-violet-50 text-violet-800' : 'border-neutral-200 text-neutral-600 hover:bg-neutral-50'}`}
              >
                {ENGINE_NAMES[e]}
              </button>
            ))}
          </div>
          <div>
            <p className="mb-1 font-medium text-neutral-800">
              Runbook for {ENGINE_NAMES[shown]}{' '}
              <span className="font-normal text-neutral-500">open only</span>{' '}
              <span className="font-mono font-normal text-neutral-500">{row.codeFolder ?? row.folder}</span>{' '}
              <CopyButton value={row.codeFolder ?? row.folder} label="Copy folder" />
            </p>
            <Pre text={row.runbooks[shown] ?? ''} />
          </div>
          {row.prompt && (
            <div>
              <p className="mb-1 font-medium text-neutral-800">
                Prompt <CopyButton value={row.prompt} label="Copy prompt" />
              </p>
              <Pre text={row.prompt} />
            </div>
          )}
          <p>
            The agent writes <span className="font-mono">{row.answersFile}</span> <CopyButton value={row.answersFile} label="Copy path" />
            {row.answersPresent ? ' (it is there).' : ' (not there yet).'}
          </p>
          <div className="flex flex-wrap items-center gap-2">
            <button type="button" disabled={busy} onClick={check} className={`${button} border-violet-500 bg-violet-600 text-white hover:bg-violet-700`}>
              {busy ? 'Checking…' : 'Check for answers'}
            </button>
            <button type="button" disabled={busy} onClick={prepare} className={`${button} border-neutral-200 text-neutral-600 hover:bg-neutral-50`}>
              Prepare the prompt again
            </button>
          </div>
          <p className="text-neutral-500" data-testid="llm-check-help">
            You do not need to click anything: the platform looks for answers.json every minute and continues the workflow
            by itself. <span className="font-medium">Check for answers</span> only reads it now instead of within the
            minute, and shows why answers were refused, if they were.
          </p>
        </>
      )}
      {outcome && (
        <pre
          className={`whitespace-pre-wrap rounded px-2 py-1 font-sans ${outcome.waiting ? 'bg-amber-50 text-amber-900' : outcome.ok ? 'bg-emerald-50 text-emerald-800' : 'bg-red-50 text-red-800'}`}
          data-testid="llm-check-outcome"
        >
          {outcome.text}
        </pre>
      )}
    </div>
  )
}
