import { useState } from 'react'
import { ApiError } from '../../api/client'
import { checkConversionStages, redactExternalOutput, reviewAmendmentsCsvHref, skipConversionStage } from '../../api/conversion'
import { LimitedList } from '../../components/LimitedList'
import { ENGINE_NAMES, type ConversionEngine } from '../../types/catalog'
import type { ConversionEntry, ConversionStage, ReviewAmendment, StageStatus, SuggestedFix } from '../../types/conversion'

/** A conversion's stages (36-COPILOT-ENHANCED-CONVERSION "Stages before the conversion"): review, the external
 * preparation when enabled, and conversion, each with its status as the platform read it from the evidence in the
 * worktree. "Check result" asks the platform to read it again; "Skip" leaves a stage out, with a reason. The review's
 * findings and moves are shown here, never applied by hand. Only the current stage's runbook is shown: the review's for
 * the assistant chosen above, or the external preparation's; the conversion's own runbook follows in the card once the
 * stages before it are completed or skipped. */

const STATUS_STYLE: Record<StageStatus, string> = {
  waiting: 'border-neutral-200 bg-neutral-50 text-neutral-600',
  in_progress: 'border-sky-200 bg-sky-50 text-sky-800',
  completed: 'border-emerald-200 bg-emerald-50 text-emerald-800',
  refused: 'border-red-200 bg-red-50 text-red-800',
  skipped: 'border-neutral-300 bg-neutral-100 text-neutral-600',
}

const STATUS_LABEL: Record<StageStatus, string> = {
  waiting: 'waiting',
  in_progress: 'in progress',
  completed: 'completed',
  refused: 'refused',
  skipped: 'skipped',
}

function Pre({ text }: { text: string }) {
  return (
    <pre className="max-h-[32rem] overflow-auto whitespace-pre-wrap break-words rounded border border-neutral-200 bg-neutral-50 p-2 font-mono text-[11px] leading-snug text-neutral-800">
      {text}
    </pre>
  )
}

function Details({ items }: { items: string[] }) {
  if (items.length === 0) return null
  return (
    <details className="mt-1">
      <summary className="cursor-pointer select-none text-[11px] underline decoration-dotted">details ({items.length})</summary>
      <ul className="mt-1 list-disc space-y-0.5 pl-4 font-mono text-[11px]">
        {items.map((d, i) => <li key={i} className="break-all">{d}</li>)}
      </ul>
    </details>
  )
}

const AMENDMENT_LABEL: Record<string, string> = {
  instruction: 'Correct a work item’s instruction',
  'remove-file': 'Take a file out of a work item',
  'add-work-item': 'Add a work item for uncovered places',
  reorder: 'Move a work item',
}

const FIX_LABEL: Record<SuggestedFix['kind'], string> = {
  guidance: 'engine guidance',
  generator: 'generator',
  catalog: 'catalog',
}

function amendmentTarget(a: ReviewAmendment): string {
  if (a.kind === 'instruction') return a.workItem ?? ''
  if (a.kind === 'remove-file') return `${a.file ?? ''} from ${a.workItem ?? ''}`
  if (a.kind === 'add-work-item') {
    const places = (a.places ?? []).map((p) => (p.line ? `${p.file}:${p.line}` : p.file))
    return `applying-${a.resolution ?? ''} at ${places.slice(0, 5).join(', ')}${places.length > 5 ? ` and ${places.length - 5} more` : ''}`
  }
  if (a.kind === 'reorder') return `${a.move ?? ''} ${a.before ? 'before' : 'after'} ${a.before ?? a.after ?? ''}`
  return ''
}

function Amendments({ amendments }: { amendments: ReviewAmendment[] }) {
  return (
    <div className="space-y-1" data-testid="review-amendments">
      <p className="flex flex-wrap items-center gap-2 text-xs font-medium text-neutral-700">
        <span>Amendments ({amendments.length}) — each agreed in the review; the accepted ones are in this conversion’s inputs only</span>
        <a href={reviewAmendmentsCsvHref()} className="font-normal text-violet-700 underline decoration-dotted"
          title="Every review's amendments, with the platform fix each suggests (CSV)">
          export suggested platform fixes
        </a>
      </p>
      <ul className="space-y-1 text-xs">
        {amendments.map((a) => (
          <li key={a.n} className={`rounded border px-2 py-1 ${a.outcome === 'accepted' ? 'border-emerald-200 bg-emerald-50' : 'border-red-200 bg-red-50'}`}>
            <p>
              <span className="font-medium">{AMENDMENT_LABEL[a.kind ?? ''] ?? 'Amendment'}</span>{' '}
              <span className="font-mono text-[11px]">{amendmentTarget(a)}</span>:{' '}
              <span className={a.outcome === 'accepted' ? 'text-emerald-700' : 'text-red-700'}>
                {a.outcome}{a.why ? `, ${a.why}` : ''}
              </span>
            </p>
            <p className="text-neutral-600">
              {a.agreedBy ? `Agreed with ${a.agreedBy}. ` : ''}{a.reason ? `Reason: ${a.reason}` : ''}
            </p>
            {a.fix && (
              <p className="text-neutral-700">
                Suggested platform fix ({FIX_LABEL[a.fix.kind]}): {a.fix.subject}: {a.fix.detail}
              </p>
            )}
          </li>
        ))}
      </ul>
    </div>
  )
}

function ReviewResult({ stage }: { stage: ConversionStage }) {
  const moves = stage.result.reorders ?? []
  const amendments = stage.result.amendments ?? []
  const findings = stage.result.findings ?? []
  return (
    <div className="space-y-2 rounded border border-neutral-200 p-2" data-testid="review-result">
      <p className="text-xs text-neutral-700">
        The review: {moves.length} move(s) proposed, {stage.result.accepted ?? 0} accepted and {stage.result.rejected ?? 0} rejected;{' '}
        {amendments.length} amendment(s), {stage.result.amendmentsAccepted ?? 0} accepted and {stage.result.amendmentsRefused ?? 0} refused
        {stage.result.applied ? '; the accepted ones are in both assistants’ inputs and every one is in the decision sheet' : ''}
        {stage.result.notApplied ? `; ${stage.result.notApplied}` : ''}.
      </p>
      {amendments.length > 0 && <Amendments amendments={amendments} />}
      {moves.length > 0 && (
        <ul className="list-disc space-y-0.5 pl-5 text-xs text-neutral-700" data-testid="review-moves">
          {moves.map((m, i) => (
            <li key={i}>
              <span className="font-mono">{m.move}</span> {m.before ? 'before' : 'after'} <span className="font-mono">{m.before ?? m.after}</span>:{' '}
              <span className={m.outcome === 'accepted' ? 'text-emerald-700' : 'text-red-700'}>
                {m.outcome}{m.rule ? `, ${m.rule}` : ''}
              </span>
              {m.reason && <span className="text-neutral-500"> — {m.reason}</span>}
            </li>
          ))}
        </ul>
      )}
      <p className="text-xs font-medium text-neutral-700">Findings ({findings.length}) — for you to act on; none is applied</p>
      <LimitedList items={findings} name={(f) => f.summary} noun="findings"
        empty={<p className="text-xs text-neutral-400">No finding.</p>}>
        {(visible) => (
          <ul className="space-y-1 text-xs" data-testid="review-findings">
            {visible.map((f, i) => (
              <li key={i} className="rounded border border-amber-200 bg-amber-50 px-2 py-1 text-amber-900">
                <p className="font-medium">{f.summary}</p>
                <p className="text-neutral-700">Evidence: {f.evidence}</p>
                {f.files.length > 0 && <p className="font-mono text-[11px] text-neutral-600">{f.files.join(', ')}</p>}
              </li>
            ))}
          </ul>
        )}
      </LimitedList>
    </div>
  )
}

function ExternalResult({ stage }: { stage: ConversionStage }) {
  const r = stage.result
  const redacted = r.redacted ?? []
  return (
    <div className="space-y-1 text-xs text-neutral-700" data-testid="external-result">
      <p>
        {r.name ?? 'The external preparation'} (skill <span className="font-mono">{r.skill}</span>): {r.files?.length ?? 0} file(s)
        kept in the worktree for the conversion, never committed, {r.at ? new Date(r.at).toLocaleString() : ''}. Prompt checksums:{' '}
        <span className="font-mono">
          {Object.entries(r.promptChecksums ?? {}).map(([k, v]) => `${k} ${(v ?? 'unreadable').slice(0, 12)}`).join(', ')}
        </span>
      </p>
      {redacted.length > 0 && (
        <details data-testid="external-redacted">
          <summary className="cursor-pointer select-none underline decoration-dotted">{redacted.length} secret(s) redacted</summary>
          <ul className="mt-1 list-disc space-y-0.5 pl-4 font-mono text-[11px]">
            {redacted.map((d, i) => <li key={i} className="break-all">{d.file}, line {d.line}: {d.check}, now {d.replacedBy}</li>)}
          </ul>
        </details>
      )}
    </div>
  )
}

function SkipControl({ stage, busy, onSkip }: { stage: ConversionStage; busy: boolean; onSkip: (reason: string) => void }) {
  const [open, setOpen] = useState(false)
  const [reason, setReason] = useState('')
  if (!open) {
    return (
      <button type="button" onClick={() => setOpen(true)} disabled={busy}
        className="text-[11px] text-neutral-600 underline decoration-dotted hover:text-neutral-800 disabled:opacity-50">
        Skip
      </button>
    )
  }
  return (
    <span className="flex flex-wrap items-center gap-1" data-testid={`skip-${stage.stage}`}>
      <input value={reason} onChange={(e) => setReason(e.target.value)} placeholder="Why skip it?"
        aria-label={`Why skip the ${stage.name.toLowerCase()} stage`}
        className="w-64 rounded border border-neutral-300 px-1 py-0.5 text-xs" />
      <button type="button" disabled={busy || !reason.trim()} onClick={() => { onSkip(reason.trim()); setOpen(false); setReason('') }}
        className="rounded border border-neutral-300 px-1.5 py-0.5 text-xs hover:bg-neutral-50 disabled:opacity-50">
        Skip {stage.name.toLowerCase()}
      </button>
      <button type="button" onClick={() => setOpen(false)} className="text-xs text-neutral-500">Cancel</button>
    </span>
  )
}

export function StagesSection({ repositoryId, entry, viewed, refusal, onChanged }: {
  repositoryId: string
  entry: ConversionEntry
  viewed: ConversionEngine
  refusal: string | null
  onChanged: () => void
}) {
  const [busy, setBusy] = useState(false)
  const [message, setMessage] = useState<string | null>(null)
  const stages = entry.stages ?? []
  if (stages.length === 0) return null
  const current = entry.current_stage ?? null

  async function run(action: () => Promise<unknown>, done: string) {
    setBusy(true)
    setMessage(null)
    try {
      await action()
      setMessage(done)
      onChanged()
    } catch (err) {
      setMessage(err instanceof ApiError ? err.message : 'Could not reach the platform.')
    } finally {
      setBusy(false)
    }
  }

  const reviewRunbook = current === 'review' ? entry.stage_runbooks?.review?.[viewed] ?? null : null
  const externalRunbook = current === 'external' ? entry.stage_runbooks?.external ?? null : null
  return (
    <div className="space-y-2 rounded border border-neutral-200 p-2" data-testid="conversion-stages">
      <div className="flex flex-wrap items-center gap-2">
        <span className="text-xs font-medium text-neutral-700">Stages</span>
        <button type="button" disabled={busy || !!refusal} title={refusal ?? 'Read each stage’s evidence in the worktree again'}
          onClick={() => run(() => checkConversionStages(repositoryId, entry.number), 'Checked.')}
          className="rounded border border-violet-300 bg-violet-50 px-2 py-0.5 text-xs font-medium text-violet-800 hover:bg-violet-100 disabled:opacity-50">
          Check result
        </button>
        {message && <span className="text-xs text-neutral-600">{message}</span>}
      </div>
      <ol className="space-y-1">
        {stages.map((s, i) => (
          <li key={s.stage} className="text-xs" data-testid={`stage-${s.stage}`}>
            <span className="flex flex-wrap items-center gap-2">
              <span className="text-neutral-500">{i + 1}.</span>
              <span className={s.stage === current ? 'font-semibold text-neutral-800' : 'text-neutral-700'}>{s.name}</span>
              <span className={`rounded border px-1.5 text-[11px] ${STATUS_STYLE[s.status]}`} data-testid={`stage-${s.stage}-status`}>
                {STATUS_LABEL[s.status]}
              </span>
              {s.stage === current && <span className="text-[11px] text-neutral-500">current</span>}
              {s.status !== 'completed' && s.status !== 'skipped' && !refusal && (
                <SkipControl stage={s} busy={busy}
                  onSkip={(reason) => run(() => skipConversionStage(repositoryId, entry.number, s.stage, reason, s.version), `${s.name} skipped.`)} />
              )}
            </span>
            {s.reason && <p className={s.status === 'refused' ? 'text-red-700' : 'text-neutral-600'}>{s.reason}</p>}
            <Details items={s.details} />
            {s.stage === 'external' && s.status === 'refused' && s.evidence.refusedBy === 'secret check' && !refusal && (
              <button type="button" disabled={busy} data-testid="redact-external"
                title="Replace every secret by where it is ([not copied: file, key, line]), check the output again and keep it"
                onClick={() => run(() => redactExternalOutput(repositoryId, entry.number, s.version), 'Redacted and checked again.')}
                className="mt-1 rounded border border-amber-300 bg-amber-50 px-2 py-0.5 text-xs font-medium text-amber-900 hover:bg-amber-100 disabled:opacity-50">
                Redact and keep
              </button>
            )}
            {s.stage === 'review' && s.status === 'completed' && <ReviewResult stage={s} />}
            {s.stage === 'external' && s.status === 'completed' && <ExternalResult stage={s} />}
          </li>
        ))}
      </ol>
      {reviewRunbook && (
        <details open className="rounded border border-neutral-200" data-testid="stage-runbook-review">
          <summary className="cursor-pointer px-2 py-1 text-xs font-medium text-neutral-700">Runbook: review, with {ENGINE_NAMES[viewed]}</summary>
          <div className="p-2"><Pre text={reviewRunbook} /></div>
        </details>
      )}
      {externalRunbook && (
        <details open className="rounded border border-neutral-200" data-testid="stage-runbook-external">
          <summary className="cursor-pointer px-2 py-1 text-xs font-medium text-neutral-700">Runbook: {stages.find((s) => s.stage === 'external')?.name}</summary>
          <div className="p-2"><Pre text={externalRunbook} /></div>
        </details>
      )}
      {current && current !== 'conversion' && (
        <p className="text-xs text-neutral-500" data-testid="conversion-runbook-held">
          The conversion’s runbook appears once the stages before it are completed or skipped.
        </p>
      )}
    </div>
  )
}
