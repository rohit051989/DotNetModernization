import { useCallback, useEffect, useRef, useState } from 'react'
import { ApiError } from '../../api/client'
import { listConversionInstructions, listConversions, removeSupersededConversion, startNextConversion, verifyConversion } from '../../api/conversion'
import { CopyButton } from '../../components/CopyButton'
import { ConfirmDialog } from '../../components/ConfirmDialog'
import { LimitedList } from '../../components/LimitedList'
import { ENGINE_NAMES, type ConversionEngine } from '../../types/catalog'
import type { ConversionEntry, ConversionInstruction, ConversionState, Conversions, JobRef, ModeChange, PlanRef } from '../../types/conversion'
import type { Toolchain } from '../../types/toolchain'
import { RepositoryConversionSection } from './RepositoryConversionSection'
import { ModePicker } from './ConversionModeChoice'
import { useIsAdmin, useMyUserId } from '../../auth/AuthContext'
import { ExtensionModeCard, ExtensionsSection } from './ExtensionsSection'
import { MarkdownDocument } from '../../components/Markdown'
import { StagesSection } from './StagesSection'
import { ToolchainNotice } from './ToolchainNotice'
import { setEngineView, useEngineView } from './engineView'

const ENGINES = Object.keys(ENGINE_NAMES) as ConversionEngine[]

/** Every conversion of the repository, newest first (36-COPILOT-ENHANCED-CONVERSION Part N): number, branch, status
 * and verdict; in each, where it starts from, its runbook and opening message, Verify, its verification, and its own
 * package-step plan (earlier plans of a refreshed conversion hidden as superseded). "Start the next conversion" says
 * what it does and which commit it starts from, and, beside it, whether this machine can build and test the baseline
 * (Part P): a repository that cannot is told so before preparation finds out. Polls while a discovery or verification
 * job runs. */

const STATE_STYLE: Record<ConversionState, string> = {
  prepared: 'border-sky-200 bg-sky-50 text-sky-800',
  run: 'border-amber-200 bg-amber-50 text-amber-800',
  verified: 'border-emerald-200 bg-emerald-50 text-emerald-800',
  removed: 'border-neutral-300 bg-neutral-100 text-neutral-600',
}

const STATE_LABEL: Record<ConversionState, string> = {
  prepared: 'prepared — ready for the engine, not run yet',
  run: 'run — the branch has the engine’s commits; not verified',
  verified: 'verified — a verification of the branch’s current head',
  removed: 'removed — superseded and never run; its worktree and branch were deleted, its record kept',
}

const VERDICT_STYLE: Record<string, string> = {
  PROVEN: 'border-emerald-300 bg-emerald-50 text-emerald-800',
  'PARTLY PROVEN': 'border-amber-300 bg-amber-50 text-amber-800',
  'NOT PROVEN': 'border-red-300 bg-red-50 text-red-800',
}

const RUNNING = ['STARTING', 'STARTED']

/** A preparation's problem as a short summary and the full list. An attempt recorded before the two were kept apart
 *  has one long message of "file: check (detail)" findings joined by "; ": summarised here the same way. */
export function preparationProblem(message: string | null, details?: string[]): { summary: string; details: string[] } {
  const text = message ?? ''
  if (details && details.length) return { summary: text, details }
  const parts = text.split('; ')
  if (parts.length < 3) return { summary: text, details: [] }
  const head = /^(\w+): /.exec(parts[0])
  const findings = head ? [parts[0].slice(head[0].length), ...parts.slice(1)] : parts
  const files = new Set(findings.map((f) => f.split(/:(?:\d+:)? /)[0]))
  return { summary: `${head ? `${head[1]}: ` : ''}${findings.length} finding(s) in ${files.size} file(s)`, details: findings }
}

function PreparationNote({ tone, label, summary, details }: { tone: 'failed' | 'kept' | 'warning'; label: string; summary: string; details: string[] }) {
  const style = tone === 'failed' ? 'border-red-200 bg-red-50 text-red-800'
    : tone === 'warning' ? 'border-amber-200 bg-amber-50 text-amber-900' : 'border-neutral-200 bg-neutral-50 text-neutral-600'
  return (
    <div className={`rounded border px-2 py-1 text-xs ${style}`} data-testid={`preparation-${tone}`}>
      <p>{label}: {summary}</p>
      {details.length > 0 && (
        <details className="mt-1">
          <summary className="cursor-pointer select-none underline decoration-dotted">details ({details.length})</summary>
          <ul className="mt-1 list-disc space-y-0.5 pl-4 font-mono text-[11px]">
            {details.map((d, i) => <li key={i} className="break-all">{d}</li>)}
          </ul>
        </details>
      )}
    </div>
  )
}

function running(job: JobRef | null) {
  return !!job && RUNNING.includes(job.batch_status)
}

/** In local time, as every other time on the page: the stored times are UTC. */
function when(iso: string | null | undefined) {
  if (!iso) return ''
  const date = new Date(iso)
  return Number.isNaN(date.getTime()) ? iso : date.toLocaleString(undefined, { dateStyle: 'short', timeStyle: 'short' })
}

function Pre({ text }: { text: string }) {
  return (
    <pre className="max-h-[32rem] overflow-auto whitespace-pre-wrap break-words rounded border border-neutral-200 bg-neutral-50 p-2 font-mono text-[11px] leading-snug text-neutral-800">
      {text}
    </pre>
  )
}

/** `vscode://file/D:/x/y.md`: opens the file in VS Code on this machine. */
function vscodeHref(path: string) {
  return `vscode://file/${path.replace(/\\/g, '/').split('/').map(encodeURIComponent).join('/').replace(/^([A-Za-z])%3A/, '$1:')}`
}

const INSTRUCTION_FOLDERS: Record<ConversionEngine, string> = {
  'github-copilot': '.github/upgrades/skills',
  'claude-code': '.claude/skills',
}

/** The instruction files the selected engine follows, one per change: GitHub Copilot's in .github/upgrades/skills,
 * Claude Code's in .claude/skills (2 Dec review: they follow the Assistant dropdown). Loaded when opened, and again
 * when the engine changes; each one's text on click, and Open in VS Code. */
function Instructions({ repositoryId, number, engine }: { repositoryId: string; number: number; engine: ConversionEngine }) {
  const [loaded, setLoaded] = useState<{ engine: ConversionEngine; files: ConversionInstruction[] } | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [open, setOpen] = useState(false)
  const files = loaded?.engine === engine ? loaded.files : null

  useEffect(() => {
    if (!open || files !== null) return
    let live = true
    setError(null)
    listConversionInstructions(repositoryId, number, engine).then(
      (found) => live && setLoaded({ engine, files: found }),
      (e: Error) => live && setError(e.message),
    )
    return () => {
      live = false
    }
  }, [open, files, repositoryId, number, engine])

  return (
    <details className="rounded border border-neutral-200" onToggle={(e) => setOpen((e.target as HTMLDetailsElement).open)} data-testid="instructions">
      <summary className="cursor-pointer px-2 py-1 text-xs font-medium text-neutral-700">
        Instructions for {ENGINE_NAMES[engine]}{files ? ` (${files.length})` : ''}{' '}
        <span className="font-normal text-neutral-500">{INSTRUCTION_FOLDERS[engine]}: one file per change</span>
      </summary>
      <div className="space-y-1 p-2">
        {error && <p className="text-xs text-red-600">{error}</p>}
        {open && files === null && !error && <p className="text-xs text-neutral-400">Loading…</p>}
        {files && files.length === 0 && <p className="text-xs text-neutral-500">No instruction file in this conversion.</p>}
        {files?.map((file) => (
          <details key={file.name} className="rounded border border-neutral-100" data-testid={`instruction-${file.name}`}>
            <summary className="flex cursor-pointer flex-wrap items-center gap-2 px-2 py-1 text-xs">
              <span className="font-medium text-neutral-800">{file.title}</span>
              <span className="font-mono text-neutral-500">{file.name}</span>
              {file.path ? (
                <a
                  href={vscodeHref(file.path)}
                  onClick={(e) => e.stopPropagation()}
                  className="text-violet-600 hover:underline"
                  title={file.path}
                >
                  Open in VS Code
                </a>
              ) : (
                <span className="text-neutral-500">The file is on {file.held_on ?? 'another machine'}</span>
              )}
            </summary>
            <div className="p-2">
              <Pre text={file.text} />
            </div>
          </details>
        ))}
      </div>
    </details>
  )
}

function SupersededPlans({ repositoryId, plans, refreshToken, label }: { repositoryId: string; plans: PlanRef[]; refreshToken: number; label: string }) {
  const [shown, setShown] = useState(false)
  if (plans.length === 0) return null
  return (
    <div className="space-y-2">
      <button type="button" onClick={() => setShown(!shown)} className="text-xs text-violet-700 hover:underline">
        {shown ? 'Hide' : 'Show'} {plans.length} {label}
      </button>
      {shown && (
        <LimitedList items={plans} name={(p) => p.id.slice(0, 8)} noun="plans">
          {(visible) => (
            <div className="space-y-2">
              {visible.map((p) => (
                <div key={p.id} className="space-y-1 rounded border border-dashed border-neutral-300 p-2 opacity-80">
                  <p className="text-[11px] font-medium uppercase tracking-wide text-neutral-500">
                    Superseded · plan <span className="font-mono">{p.id.slice(0, 8)}</span> of {when(p.created_at)} · {p.status}
                  </p>
                  <RepositoryConversionSection repositoryId={repositoryId} planId={p.id} refreshToken={refreshToken} />
                </div>
              ))}
            </div>
          )}
        </LimitedList>
      )}
    </div>
  )
}

/** "scope changed on <date> by <person>", as the records word it (app.scope.change.describe). */
function scopeChanged(change: { at: string | null; by: string | null }): string {
  const day = change.at ? change.at.slice(0, 10) : 'an unknown date'
  return `scope changed on ${day} by ${change.by ?? 'someone'}`
}

/** "mode changed from <old> to <new>[ on <date> by <person>]", as the records word it (app.engine.convert.supersede). */
function modeChanged(change: ModeChange): string {
  const who = change.by ? ` on ${change.at ? change.at.slice(0, 10) : 'an unknown date'} by ${change.by}` : ''
  return `mode changed from ${change.fromName ?? change.from} to ${change.toName ?? change.to}${who}`
}

/** Why a conversion was superseded: its scope changed, its conversion mode changed, both, or a person started a new
 * conversion. A record from before reasons says only "scope changed". */
function supersededWhy(by: NonNullable<ConversionEntry['superseded_by']>): string {
  const reasons = by.reasons ?? (by.reason === 'scope changed' ? ['scope'] : [])
  const parts: string[] = []
  if (reasons.includes('scope')) parts.push(scopeChanged(by))
  if (reasons.includes('mode') && by.mode) parts.push(modeChanged(by.mode))
  if (reasons.includes('started')) parts.push(`a new conversion started on ${by.at ? by.at.slice(0, 10) : 'an unknown date'}`)
  return parts.join(' and ') || by.reason
}

/** Whose conversions a group holds and where: "Ann's conversions on PC-17". */
function groupLabel(entry: ConversionEntry): string {
  const who = entry.owner_name ? `${entry.owner_name}'s conversions` : 'Conversions'
  return entry.machine ? `${who} on ${entry.machine}` : who
}

/** The acting owner's conversions on this machine first, then each other owner and machine, newest number first. */
function grouped(entries: ConversionEntry[], actingOwner: string | null | undefined): ConversionEntry[] {
  const key = (e: ConversionEntry) => `${e.owner_user_id ?? ''}|${e.machine ?? ''}`
  const newest = new Map<string, number>()
  for (const e of entries) newest.set(key(e), Math.max(newest.get(key(e)) ?? 0, e.number))
  const mine = (e: ConversionEntry) => (!e.held_on && !!actingOwner && e.owner_user_id === actingOwner ? 0 : 1)
  return [...entries].sort((a, b) => mine(a) - mine(b) || (newest.get(key(b)) ?? 0) - (newest.get(key(a)) ?? 0)
    || key(a).localeCompare(key(b)) || b.number - a.number)
}

/** The repository's own Claude Code files, named: "CLAUDE.md and its .claude/ folder (settings, commands, agents,
 * skills)". */
function ownClaudeContext(found: string[]): string {
  const named = found.map((p) => (p === '.claude/' ? '.claude/ folder (settings, commands, agents, skills)' : p))
  return named.length > 1 ? `${named.slice(0, -1).join(', ')} and ${named[named.length - 1]}` : named[0]
}

/** An extension's conversion mode: anything but both engines' (ai-assistant) and every input set (mixed). */
function extensionMode(mode: string | undefined): string | null {
  return mode && mode !== 'mixed' && mode !== 'ai-assistant' ? mode : null
}

function ConversionCard({
  repositoryId,
  entry,
  refreshToken,
  defaultOpen,
  verifyBusy,
  onVerify,
  refusal,
  older = false,
  assistants,
  onChanged,
  onRemove,
  modesOn = false,
}: {
  repositoryId: string
  entry: ConversionEntry
  refreshToken: number
  defaultOpen: boolean
  verifyBusy: boolean
  onVerify: (number: number, assistant: string) => void
  refusal: string | null
  /** The assistants Verify offers: both engines, and the external tool while this machine enables it. */
  assistants: Record<string, string>
  /** After a stage was checked or skipped: load the conversions again. */
  onChanged: () => void
  /** The last preparation failed after this conversion was prepared: what it shows is as an earlier preparation left it. */
  older?: boolean
  /** Offered for a superseded conversion nobody ran: asks to confirm, then removes its worktree and branch. */
  onRemove?: (entry: ConversionEntry) => void
  /** Conversion modes are configured: every conversion's mode is shown, "mixed" included. */
  modesOn?: boolean
}) {
  const remembered = useEngineView()
  // A conversion of an extension's mode shows only the extension's section; every other shows the engine chosen in this
  // browser (ai-assistant and mixed both have both engines').
  const extensionOption = extensionMode(entry.mode)
  const viewed = remembered
  const showMode = !!entry.mode && (modesOn || entry.mode !== 'mixed')
  // A conversion from before both engines: its one engine. The server says which are prepared.
  const state = extensionOption ? undefined : entry.engines?.[viewed]
  const opening = extensionOption ? null : state ? (state.opening ?? null) : viewed === (entry.engine ?? 'github-copilot') ? entry.opening_message : null
  const runbook = extensionOption ? null : state ? (state.runbook ?? null) : viewed === (entry.engine ?? 'github-copilot') ? entry.runbook : null
  const offered = entry.assistants && Object.keys(entry.assistants).length > 0 ? entry.assistants : assistants
  const [assistant, setAssistant] = useState<string | null>(null)
  const step = entry.package_step ?? {}
  const items = entry.left_for_agent?.items ?? []
  const verifiable = entry.state === 'run' || entry.state === 'verified'
  return (
    <details open={defaultOpen} className="rounded border border-neutral-200" data-testid={`conversion-${entry.number}`}>
      <summary className="flex cursor-pointer flex-wrap items-center gap-2 px-3 py-2">
        <span className="font-medium text-neutral-800">Conversion {entry.number}</span>
        <span className="font-mono text-xs text-neutral-600">{entry.branch}</span>
        <span className={`rounded border px-1.5 text-[11px] ${STATE_STYLE[entry.state]}`} title={STATE_LABEL[entry.state]}>
          {entry.state}
        </span>
        {entry.verification && (
          <span className={`rounded border px-1.5 text-[11px] font-semibold ${VERDICT_STYLE[entry.verification.verdict] ?? ''}`}>
            {entry.verification.verdict}
            {!entry.verification.current && ' (older head)'}
          </span>
        )}
        {entry.verifying && <span className="text-[11px] text-sky-700">verifying…</span>}
        {showMode && (
          <span className="rounded border border-violet-200 bg-violet-50 px-1.5 text-[11px] text-violet-800" data-testid="conversion-mode-badge"
            title="The conversion mode it was prepared with">
            {entry.mode_name ?? entry.mode}
          </span>
        )}
        {entry.superseded_by && (
          <span className="rounded border border-neutral-300 bg-neutral-50 px-1.5 text-[11px] text-neutral-700" data-testid="conversion-superseded">
            superseded by conversion {entry.superseded_by.number}, {supersededWhy(entry.superseded_by)}
          </span>
        )}
        {entry.removed && (
          <span className="rounded border border-neutral-300 bg-neutral-100 px-1.5 text-[11px] text-neutral-600" data-testid="conversion-removed">
            removed on {entry.removed.at.slice(0, 10)} by {entry.removed.by ?? 'someone'}
          </span>
        )}
        {older && (
          <span className="rounded border border-red-200 bg-red-50 px-1.5 text-[11px] text-red-800" data-testid="conversion-older"
            title="The last preparation failed: this conversion is as an earlier preparation left it.">
            older: the last preparation failed
          </span>
        )}
        <span className="text-xs text-neutral-500">
          from <span className="font-mono">{entry.baseline.slice(0, 8)}</span> · prepared {when(entry.prepared_at)}
        </span>
      </summary>

      <div className="space-y-3 border-t border-neutral-100 p-3">
        <dl className="grid grid-cols-[9rem_1fr] gap-x-3 gap-y-1 text-xs">
          <dt className="text-neutral-500">Starts from</dt>
          <dd>
            <span className="font-mono">{entry.baseline.slice(0, 10)}</span>
            {entry.baseline_from && <span className="text-neutral-500"> — {entry.baseline_from}</span>}
            {entry.scanned_at && <span className="text-neutral-500"> ({when(entry.scanned_at)})</span>}
          </dd>
          <dt className="text-neutral-500">Inputs</dt>
          <dd data-testid="conversion-engines">
            {extensionOption ? (
              <span className="mr-3" data-testid="conversion-prepared-with">
                {entry.mode_name ?? entry.mode} only: its mode’s inputs and runbook section; no generated .claude/ or Copilot files
              </span>
            ) : ENGINES.map((e) => {
              const s = entry.engines?.[e]
              const said = !s ? (e === (entry.engine ?? 'github-copilot') ? 'prepared' : 'not prepared') : !s.prepared ? 'not prepared' : s.usable ? 'prepared' : 'not safe to use here'
              return (
                <span key={e} className="mr-3">
                  {ENGINE_NAMES[e]}: <span className={said === 'prepared' ? 'text-emerald-700' : 'text-amber-700'}>{said}</span>
                </span>
              )
            })}
            {entry.assistant && (
              <span className="text-neutral-500">
                · done with {entry.assistant_name ?? ENGINE_NAMES[entry.assistant as ConversionEngine] ?? entry.assistant}
              </span>
            )}
          </dd>
          {entry.mode_change && (
            <>
              <dt className="text-neutral-500">Created by</dt>
              <dd data-testid="conversion-created-by-mode">
                a change of mode: {modeChanged(entry.mode_change)}
                {entry.mode_change.supersedes ? `; supersedes conversion ${entry.mode_change.supersedes}` : ''}.
              </dd>
            </>
          )}
          {entry.scope_change && (
            <>
              <dt className="text-neutral-500">Created by</dt>
              <dd data-testid="conversion-created-by">
                a scope change: version {entry.scope_change.version}, {scopeChanged(entry.scope_change)}
                {entry.scope_change.reason ? ` (“${entry.scope_change.reason}”)` : ''}
                {entry.scope_change.supersedes ? `; supersedes conversion ${entry.scope_change.supersedes}` : ''}. Prepared from the
                latest discovery results, without discovery running again.
              </dd>
            </>
          )}
          <dt className="text-neutral-500">Scope</dt>
          <dd data-testid="conversion-scope">
            {entry.scope?.left_out
              ? `${entry.scope.left_out} of ${entry.scope.projects ?? '?'} projects left out, untouched; builds ${entry.scope.build ?? 'the solution'}`
              : 'every project'}
            {entry.state !== 'prepared' && entry.scope?.left_out ? ' (kept since it was run)' : ''}
          </dd>
          <dt className="text-neutral-500">Worktree</dt>
          {entry.removed ? (
            <dd className="break-all" data-testid="conversion-removed-details">
              <span className="font-mono">{entry.worktree}</span> and branch <span className="font-mono">{entry.removed.branch}</span>{' '}
              deleted on {when(entry.removed.at)} by {entry.removed.by ?? 'someone'}
              {entry.removed.on ? ` from ${entry.removed.on}` : ''}. Its record and runbook are kept.
              {entry.removed.branchKept && <span className="block text-amber-700">{entry.removed.branchKept}.</span>}
            </dd>
          ) : (
            <dd className="flex items-center gap-2 break-all font-mono">
              {entry.worktree} <CopyButton value={entry.worktree} />
            </dd>
          )}
          <dt className="text-neutral-500">Engine’s commits</dt>
          <dd>
            {entry.commits_beyond_inputs} beyond its inputs
            {entry.uncommitted.length > 0 && ` · ${entry.uncommitted.length} uncommitted change(s)`}
            {entry.run_because && <span className="block text-neutral-500" data-testid="run-because">Counts as run: {entry.run_because}.</span>}
            {entry.untracked && entry.untracked.length > 0 && (
              <span className="block text-neutral-500" data-testid="conversion-untracked" title={entry.untracked.join('\n')}>
                {entry.untracked.length} untracked file(s) a person left ({entry.untracked.slice(0, 3).join(', ')}
                {entry.untracked.length > 3 ? ', …' : ''}): not the platform’s, never committed by it, and not a reason it counts as run.
              </span>
            )}
          </dd>
          <dt className="text-neutral-500">Package step</dt>
          <dd>
            {step.skipped ? `skipped: ${step.skipped}` : `${step.cycles ?? 0} build-and-test cycle(s), ${step.seconds ?? 0} s`}
            {step.flaky && step.flaky.length > 0 && ` · flaky: ${step.flaky.map((f) => f.test).join(', ')}`}
          </dd>
          <dt className="text-neutral-500">Left for the engine</dt>
          <dd>{items.length === 0 ? 'nothing' : items.map((i) => `${i.item} (${i.places})`).join(', ')}</dd>
        </dl>

        {!extensionOption && (
          <label className="flex items-center gap-2 text-xs text-neutral-700">
            <span className="font-medium">Assistant</span>
            <select
              value={viewed}
              onChange={(e) => setEngineView(e.target.value as ConversionEngine)}
              aria-label="Which assistant's inputs and runbook to show"
              title="This conversion was prepared for both. Shown: the one installed on this machine; remembered in this browser."
              className="rounded border border-neutral-300 px-1 py-0.5 text-xs"
            >
              {ENGINES.map((e) => (
                <option key={e} value={e}>
                  {ENGINE_NAMES[e]}
                </option>
              ))}
            </select>
          </label>
        )}
        {entry.own_claude_context && entry.own_claude_context.length > 0 && (
          <p className="rounded border border-amber-300 bg-amber-50 px-2 py-1 text-xs text-amber-800" data-testid="own-claude-context">
            The repository has its own {ownClaudeContext(entry.own_claude_context)}: kept unchanged, and Claude Code reads
            {entry.own_claude_context.length > 1 ? ' them' : ' it'} during the run of {entry.mode_name ?? entry.mode}. Check
            {entry.own_claude_context.length > 1 ? ' they say' : ' it says'} nothing that contradicts the conversion’s inputs.
          </p>
        )}
        {entry.one_engine && (
          <p className="rounded border border-amber-300 bg-amber-50 px-2 py-1 text-xs text-amber-800" data-testid="one-engine">
            Prepared for one engine only ({ENGINE_NAMES[entry.one_engine.engine]}). {entry.one_engine.how}
          </p>
        )}
        {state?.unsafe && (
          <p className="rounded border border-amber-300 bg-amber-50 px-2 py-1 text-xs text-amber-800" data-testid="engine-unsafe">
            {ENGINE_NAMES[viewed]}’s inputs are {state.unsafe}.
          </p>
        )}
        {state && !state.prepared && (
          <p className="text-xs text-neutral-500" data-testid="engine-not-prepared">
            Not prepared for {ENGINE_NAMES[viewed]}: {state.notPrepared}.
          </p>
        )}

        {/* An extension's mode has none of the ai-assistant mode's stages: its one card below is its whole path. */}
        {!extensionOption && (
          <StagesSection repositoryId={repositoryId} entry={entry} viewed={viewed} refusal={refusal} onChanged={onChanged} />
        )}

        {opening && (
          <div className="space-y-1">
            <div className="flex items-center gap-2">
              <span className="text-xs font-medium text-neutral-700">First message for {ENGINE_NAMES[viewed]}</span>
              <CopyButton value={opening} label="Copy message" />
            </div>
            <Pre text={opening} />
          </div>
        )}

        {runbook && (
          <details className="rounded border border-neutral-200">
            <summary className="cursor-pointer px-2 py-1 text-xs font-medium text-neutral-700">
              Runbook for {ENGINE_NAMES[viewed]} <span className="font-mono font-normal text-neutral-500">{entry.runbook_path}</span>
            </summary>
            <div className="p-2">
              <MarkdownDocument text={runbook} testId="conversion-runbook" />
            </div>
          </details>
        )}
        {!extensionOption && entry.external_conversion && (
          <details className="rounded border border-neutral-200" data-testid="external-conversion-runbook">
            <summary className="cursor-pointer px-2 py-1 text-xs font-medium text-neutral-700">
              Runbook for {entry.external_conversion.name}
            </summary>
            <div className="p-2">
              <MarkdownDocument text={entry.external_conversion.runbook} />
            </div>
          </details>
        )}

        {/* Only the conversion's own mode: an extension's mode its one card; ai-assistant nothing of an extension; a
            "mixed" conversion (before modes) every input set's, as it always was. */}
        {extensionOption ? (
          <ExtensionModeCard repositoryId={repositoryId} entry={entry} refusal={refusal} onChanged={onChanged} />
        ) : entry.mode !== 'ai-assistant' ? (
          <ExtensionsSection repositoryId={repositoryId} entry={entry} refusal={refusal} onChanged={onChanged} />
        ) : null}

        {!extensionOption && <Instructions repositoryId={repositoryId} number={entry.number} engine={viewed} />}

        <div className="flex flex-wrap items-center gap-2">
          {verifiable && assistant === null ? (
            <button
              type="button"
              onClick={() => setAssistant(entry.assistant && entry.assistant in offered ? entry.assistant
                : viewed in offered && !extensionOption ? viewed : Object.keys(offered)[0])}
              disabled={verifyBusy || !!entry.verify_refusal || !!refusal}
              className="rounded border border-violet-300 bg-violet-50 px-2 py-1 text-xs font-medium text-violet-800 hover:bg-violet-100 disabled:opacity-50"
              title={refusal ?? entry.verify_refusal ?? `Verify conversion ${entry.number}, independent of the engine`}
            >
              Verify conversion {entry.number}
            </button>
          ) : null}
          {verifiable && assistant !== null && (
            <span className="flex flex-wrap items-center gap-2 text-xs text-neutral-700" data-testid="verify-assistant">
              <label className="flex items-center gap-1">
                Which assistant did the conversion?
                <select
                  value={assistant}
                  onChange={(e) => setAssistant(e.target.value)}
                  aria-label="Which assistant did the conversion"
                  className="rounded border border-neutral-300 px-1 py-0.5 text-xs"
                >
                  {Object.entries(offered).map(([value, name]) => (
                    <option key={value} value={value}>
                      {name}
                    </option>
                  ))}
                </select>
              </label>
              <button
                type="button"
                onClick={() => {
                  onVerify(entry.number, assistant)
                  setAssistant(null)
                }}
                disabled={verifyBusy}
                className="rounded border border-violet-300 bg-violet-50 px-2 py-1 text-xs font-medium text-violet-800 hover:bg-violet-100 disabled:opacity-50"
              >
                Verify
              </button>
              <button type="button" onClick={() => setAssistant(null)} className="text-neutral-500 hover:text-neutral-700">
                Cancel
              </button>
            </span>
          )}
          {entry.verify_refusal && (
            <span className="text-xs text-neutral-500">{verifiable ? 'Verify refuses now: ' : ''}{entry.verify_refusal}.</span>
          )}
          {onRemove && entry.superseded_by && entry.state === 'prepared' && (
            <button
              type="button"
              onClick={() => onRemove(entry)}
              disabled={!!refusal}
              title={refusal ?? `Delete conversion ${entry.number}'s worktree and branch; its record stays, marked removed`}
              className="rounded border border-red-300 px-2 py-1 text-xs font-medium text-red-700 hover:bg-red-50 disabled:opacity-50"
              data-testid="remove-conversion"
            >
              Remove conversion {entry.number}
            </button>
          )}
        </div>

        {entry.verification && (
          <div className="space-y-1 rounded border border-neutral-200 p-2">
            <div className="flex flex-wrap items-center gap-2">
              <span className={`rounded border px-1.5 py-0.5 text-xs font-semibold ${VERDICT_STYLE[entry.verification.verdict] ?? ''}`}>
                {entry.verification.verdict}
              </span>
              <span className="text-xs text-neutral-500">
                verified {when(entry.verification.verifiedAt)} at <span className="font-mono">{entry.verification.tip.slice(0, 8)}</span>
                {!entry.verification.current && ' — the branch has moved on since'}
              </span>
            </div>
            <LimitedList items={entry.verification.reasons} name={(r) => r} noun="reasons">
              {(visible) => (
                <ul className="list-disc pl-5 text-xs text-neutral-700">
                  {visible.map((r) => (
                    <li key={r}>{r}</li>
                  ))}
                </ul>
              )}
            </LimitedList>
            <details>
              <summary className="cursor-pointer text-xs font-medium text-violet-700">Open VERIFICATION.md</summary>
              <Pre text={entry.verification.markdown} />
            </details>
          </div>
        )}

        <div className="space-y-2 border-t border-neutral-100 pt-2">
          <p className="text-xs font-medium text-neutral-600">Package step — the plan</p>
          {entry.plan ? (
            <RepositoryConversionSection repositoryId={repositoryId} planId={entry.plan.id} refreshToken={refreshToken} />
          ) : (
            <p className="text-xs text-neutral-400">No package-step plan{step.skipped ? `: ${step.skipped}` : ''}.</p>
          )}
          <SupersededPlans
            repositoryId={repositoryId}
            plans={entry.superseded_plans}
            refreshToken={refreshToken}
            label={`superseded plan(s), from earlier preparations of conversion ${entry.number} that a refresh replaced`}
          />
        </div>
      </div>
    </details>
  )
}

/** `refusal`: why the signed-in person may not prepare or verify this repository's conversions (only its owner or an
 * admin, on the machine it was registered on), shown on the disabled buttons; null when they may. */
/** The conversion a link names (#conversion-<n>), or null. */
export function linkedConversion(hash: string): number | null {
  const m = /^#conversion-(\d+)$/.exec(hash)
  return m ? Number(m[1]) : null
}

export function ConversionsPanel({ repositoryId, refreshToken, refusal = null, toolchain = null }: {
  repositoryId: string
  refreshToken: number
  refusal?: string | null
  toolchain?: Toolchain | null
}) {
  const [data, setData] = useState<Conversions | null>(null)
  const [failed, setFailed] = useState(false)
  const [message, setMessage] = useState<string | null>(null)
  const [confirmNext, setConfirmNext] = useState(false)
  const [nextMode, setNextMode] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [showSuperseded, setShowSuperseded] = useState(false)
  const [removing, setRemoving] = useState<ConversionEntry | null>(null)
  const isAdmin = useIsAdmin()
  const me = useMyUserId()
  // A link to one conversion (#conversion-<n>, from the Scope tab's "Picked by owners"): opened, shown and scrolled to.
  const linked = linkedConversion(window.location.hash)

  const load = useCallback(() => {
    listConversions(repositoryId)
      .then((result) => {
        setData(result)
        setFailed(false)
      })
      .catch(() => setFailed(true))
  }, [repositoryId])

  useEffect(() => {
    load()
  }, [load, refreshToken])

  // Once per link: a reload every few seconds while a job runs does not scroll again.
  const shownLink = useRef<number | null>(null)
  const loaded = data !== null
  const linkedSuperseded = !!data?.conversions.some((c) => c.number === linked && c.superseded_by)
  useEffect(() => {
    if (linked === null || !loaded || shownLink.current === linked) return
    shownLink.current = linked
    if (linkedSuperseded) setShowSuperseded(true)
    const timer = setTimeout(() => document.querySelector(`[data-testid="conversion-${linked}"]`)?.scrollIntoView?.({ block: 'start' }), 0)
    return () => clearTimeout(timer)
  }, [linked, loaded, linkedSuperseded])

  const active = running(data?.discovery_job ?? null) || running(data?.preparation_job ?? null) || running(data?.verification_job ?? null)
  useEffect(() => {
    if (!active) return
    const timer = setInterval(load, 5000)
    return () => clearInterval(timer)
  }, [active, load])

  async function onVerify(number: number, assistant: string) {
    setBusy(true)
    setMessage(null)
    try {
      await verifyConversion(repositoryId, number, assistant)
      setMessage(`Verification of conversion ${number} started. It runs as a workflow job; its entry shows the verdict when it ends.`)
      load()
    } catch (err) {
      setMessage(err instanceof ApiError ? err.message : 'Could not start the verification.')
    } finally {
      setBusy(false)
    }
  }

  async function onStartNext() {
    setConfirmNext(false)
    setBusy(true)
    setMessage(null)
    try {
      await startNextConversion(repositoryId, (data?.modes ?? []).length > 1 ? nextMode : null)
      setMessage('Discovery started. When it ends, it prepares the next conversion.')
      load()
    } catch (err) {
      setMessage(err instanceof ApiError ? err.message : 'Could not start the next conversion.')
    } finally {
      setBusy(false)
    }
  }

  async function onRemove() {
    const entry = removing
    setRemoving(null)
    if (!entry) return
    setBusy(true)
    setMessage(null)
    try {
      await removeSupersededConversion(repositoryId, entry.number)
      setMessage(`Conversion ${entry.number} removed: its worktree and branch ${entry.branch} were deleted; its record stays, marked removed.`)
      load()
    } catch (err) {
      setMessage(err instanceof ApiError ? err.message : `Could not remove conversion ${entry.number}.`)
    } finally {
      setBusy(false)
    }
  }

  if (failed && !data) return <p className="text-sm text-red-600">Could not load the conversions.</p>
  if (!data) return <div className="h-16 animate-pulse rounded bg-neutral-100" />

  const last = data.last_prepare
  const next = data.next
  // Conversion modes (36-COPILOT-ENHANCED-CONVERSION Part Q): shown when configured; asked with several.
  const modesOn = (data.modes ?? []).length > 0
  const asksMode = (data.modes ?? []).length > 1
  // A scope change keeps the conversion it supersedes: the current ones first, the superseded ones listed apart. Each
  // is grouped by its owner and machine, the acting owner's on this machine first (app.repositories.owners).
  const current = grouped(data.conversions.filter((c) => !c.superseded_by), data.acting_owner)
  const superseded = grouped(data.conversions.filter((c) => !!c.superseded_by), data.acting_owner)
  // A conversion is its owner's, on its machine: they (or an admin) act on it there, even once no longer an owner.
  const entryRefusal = (entry: ConversionEntry): string | null => {
    if (entry.held_on) return `Conversion ${entry.number} is ${entry.held_on}: open it from the platform there to act on it.`
    if (me === null) return refusal                   // not signed in here (a component test): the repository's rule
    if (isAdmin || entry.owner_user_id === me) return null
    return `Conversion ${entry.number} is ${entry.owner_name ? `${entry.owner_name}'s` : 'another owner’s'}: only they or an admin may act on it.`
  }
  const heading = (entry: ConversionEntry, i: number, list: ConversionEntry[]) =>
    (data.conversions.some((c) => c.owner_user_id !== entry.owner_user_id || c.machine !== entry.machine)
      && (i === 0 || list[i - 1].owner_user_id !== entry.owner_user_id || list[i - 1].machine !== entry.machine)) ? (
      <p className="pt-1 text-xs font-medium text-neutral-600" data-testid="conversion-group">
        {groupLabel(entry)}
        {entry.held_on ? ` — read-only here, as that machine last published them${entry.published_at ? ` (${when(entry.published_at)})` : ''}` : ''}
      </p>
    ) : null
  const neverRun = data.superseded?.never_run ?? superseded.filter((c) => c.state === 'prepared').length
  const removed = data.superseded?.removed ?? superseded.filter((c) => c.state === 'removed').length
  // A removal acts on the worktree, which only the repository's machine has.
  const removable = !data.held && !busy && !running(data.discovery_job) && !running(data.preparation_job ?? null) && !running(data.verification_job)
  const from = next.starts_from ? next.starts_from.slice(0, 8) : 'the repository’s current commit'
  const subject = next.starts_from_subject ? ` (“${next.starts_from_subject}”)` : ''

  return (
    <div className="space-y-3 text-sm" data-testid="conversions">
      {data.held && (
        <p className="rounded border border-neutral-200 bg-neutral-50 px-2 py-1 text-xs text-neutral-600" data-testid="conversions-held">
          These conversions are {data.held.held_on}: shown as that machine last published them
          {data.held.as_of ? ` (${when(data.held.as_of)})` : ''}. Their worktrees and evidence stay there.
        </p>
      )}
      {running(data.discovery_job) && (
        <p className="rounded border border-sky-200 bg-sky-50 px-2 py-1 text-xs text-sky-800">
          Discovery is running; it prepares the conversion when it ends.
        </p>
      )}
      {running(data.preparation_job ?? null) && (
        <p className="rounded border border-sky-200 bg-sky-50 px-2 py-1 text-xs text-sky-800" data-testid="rescope-running">
          The scope changed: the next conversion is being prepared from the latest discovery results, without discovery running
          again.
        </p>
      )}
      {last && (last.status === 'failed' || last.status === 'kept') && (
        <PreparationNote tone={last.status === 'failed' ? 'failed' : 'kept'}
          label={`Last preparation (${when(last.at)})${last.status === 'kept' ? ' kept the conversion' : ' failed'}${
            last.status === 'failed' && data.conversions.length > 0 ? `; conversion ${data.conversions[0].number} below is older, as an earlier preparation left it` : ''}`}
          {...preparationProblem(last.message, last.details)} />
      )}
      {last && last.status !== 'failed' && last.warnings && (
        <PreparationNote tone="warning" label={`Last preparation (${when(last.at)})`}
          summary={last.warnings.summary} details={last.warnings.details} />
      )}
      {last && last.status !== 'failed' && last.incomplete && (
        <div data-testid="inputs-incomplete">
          <PreparationNote tone="warning" label={`Inputs incomplete (${when(last.at)})`}
            summary={last.incomplete.summary} details={last.incomplete.details} />
        </div>
      )}

      <div className="flex flex-wrap items-center gap-2">
        <button
          type="button"
          onClick={() => {
            const last = data.mode_choice?.mode
            setNextMode(last && (data.modes ?? []).some((m) => m.id === last) ? last : null)
            setConfirmNext(true)
          }}
          disabled={busy || running(data.discovery_job) || running(data.preparation_job ?? null) || !!refusal}
          title={refusal ?? undefined}
          className="rounded border border-neutral-300 px-2 py-1 text-xs font-medium text-neutral-700 hover:bg-neutral-50 disabled:opacity-50"
        >
          Start the next conversion
        </button>
        <span className="text-xs text-neutral-500">
          Conversion {next.number} would start from <span className="font-mono">{from}</span>
          {subject}, the commit discovery scans first.
        </span>
        {data.acting_owner && data.has_conversion_here === false && (
          <span className="text-xs text-neutral-500" data-testid="no-conversion-here">
            You have no conversion of this repository on this machine: a rescan, a scope change and Start the next
            conversion each run the full discovery on your clone and prepare the next number.
          </span>
        )}
      </div>
      <ToolchainNotice toolchain={toolchain} />
      {message && <p className="text-xs text-neutral-600">{message}</p>}

      <LimitedList
        items={current}
        name={(entry) => [`Conversion ${entry.number}`, entry.branch]}
        noun="conversions"
        empty={<p className="text-sm text-neutral-400">No conversion prepared yet. Discovery prepares one when it ends.</p>}
      >
        {(visible) => (
          <div className="space-y-2">
            {visible.map((entry, i) => (
              <div key={entry.number} className="space-y-2">
              {heading(entry, i, visible)}
              <ConversionCard
                repositoryId={repositoryId}
                entry={entry}
                refreshToken={refreshToken}
                defaultOpen={linked === null ? entry === current[0] : entry.number === linked}
                verifyBusy={busy || running(data.verification_job)}
                onVerify={onVerify}
                refusal={entryRefusal(entry)}
                assistants={data.assistants && Object.keys(data.assistants).length > 0 ? data.assistants : ENGINE_NAMES}
                onChanged={load}
                older={!entry.held_on && !!last && last.status === 'failed' && !!last.at && !!entry.prepared_at && new Date(entry.prepared_at) < new Date(last.at)}
                modesOn={modesOn}
              />
              </div>
            ))}
          </div>
        )}
      </LimitedList>

      {superseded.length > 0 && (
        <div className="space-y-2" data-testid="superseded-conversions">
          <button type="button" onClick={() => setShowSuperseded(!showSuperseded)} className="text-xs text-violet-700 hover:underline">
            {showSuperseded ? 'Hide' : 'Show'} {superseded.length} superseded conversion{superseded.length === 1 ? '' : 's'}
          </button>
          <span className="ml-2 text-xs text-neutral-500" data-testid="superseded-never-run">
            {neverRun} of them never run{removed > 0 ? `, ${removed} removed` : ''}. A scope change, a change of mode or a new
            conversion superseded each; each is kept as it was, with its branch, worktree, commits and mode, unless it was never run
            and someone removed it (its worktree and branch deleted, its record kept).
          </span>
          {showSuperseded && (
            <LimitedList items={superseded} name={(entry) => [`Conversion ${entry.number}`, entry.branch]} noun="conversions">
              {(visible) => (
                <div className="space-y-2 opacity-90">
                  {visible.map((entry, i) => (
                    <div key={entry.number} className="space-y-2">
                    {heading(entry, i, visible)}
                    <ConversionCard
                      repositoryId={repositoryId}
                      entry={entry}
                      refreshToken={refreshToken}
                      defaultOpen={entry.number === linked}
                      verifyBusy={busy || running(data.verification_job)}
                      onVerify={onVerify}
                      refusal={entryRefusal(entry)}
                      assistants={data.assistants && Object.keys(data.assistants).length > 0 ? data.assistants : ENGINE_NAMES}
                      onChanged={load}
                      onRemove={removable && !entry.held_on ? setRemoving : undefined}
                      modesOn={modesOn}
                    />
                    </div>
                  ))}
                </div>
              )}
            </LimitedList>
          )}
        </div>
      )}

      <SupersededPlans
        repositoryId={repositoryId}
        plans={data.other_plans}
        refreshToken={refreshToken}
        label="package-step plan(s) not tied to a conversion (from experiments)"
      />

      <ConfirmDialog
        open={confirmNext}
        title={`Start conversion ${next.number}?`}
        message={
          `Discovery scans the repository again, then prepares conversion ${next.number} on a new branch, ${next.branch}, ` +
          `starting from ${from}${subject}: the commit discovery scans. It gets fresh package changes, the agent's ` +
          `instructions and a runbook` +
          (modesOn ? `, in the conversion mode chosen below. The conversion before it is kept as it is, marked superseded` :
            '. No existing conversion is changed') +
          `, and no engine runs: you run the conversion yourself, from its runbook.`
        }
        confirmLabel={`Start conversion ${next.number}`}
        confirmDisabled={asksMode && !nextMode}
        onConfirm={onStartNext}
        onCancel={() => setConfirmNext(false)}
      >
        {asksMode && (
          <ModePicker modes={{ modes: data.modes ?? [], asks: true }} value={nextMode} onChange={setNextMode}
            name={`next-mode-${repositoryId}`} testId="next-conversion-mode" />
        )}
        {modesOn && !asksMode && (
          <p className="mt-2 text-xs text-neutral-500" data-testid="next-conversion-mode-fixed">
            Conversion mode: {(data.modes ?? [])[0]?.name}.
          </p>
        )}
      </ConfirmDialog>
      <ConfirmDialog
        open={removing !== null}
        title={`Remove conversion ${removing?.number}?`}
        message={
          `Deletes conversion ${removing?.number}'s worktree, ${removing?.worktree}, and its branch, ${removing?.branch}. ` +
          `It was superseded and never run, so no engine's work is lost. Its record and runbook stay, marked removed by you, ` +
          `and its number is not used again. This cannot be undone.`
        }
        confirmLabel={`Remove conversion ${removing?.number}`}
        destructive
        onConfirm={onRemove}
        onCancel={() => setRemoving(null)}
      />
    </div>
  )
}
