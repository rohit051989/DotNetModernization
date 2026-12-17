import { useState } from 'react'
import { ApiError } from '../../api/client'
import { saveConversionOption } from '../../api/conversion'
import { ConfirmDialog } from '../../components/ConfirmDialog'
import type { ConversionOption, ConversionOptionChoice } from '../../types/conversion'

/** The repository's one conversion option (36-COPILOT-ENHANCED-CONVERSION Part Q, "One conversion option per
 * repository"): GitHub Copilot, Claude Code, or an enabled extension's, by its display name. Asked here once for a
 * repository with none (registered before options existed); its owner or an admin can change it, after a confirmation
 * that says what a change does. Rescan, Start the next conversion and a scope change never ask: they use it. */

function day(iso: string | null | undefined) {
  if (!iso) return 'an unknown date'
  const date = new Date(iso)
  return Number.isNaN(date.getTime()) ? iso.slice(0, 10) : date.toLocaleDateString()
}

export function ConversionOptionSection({
  repositoryId,
  choice,
  offered,
  refusal,
  jobRunning,
  nextNumber,
  currentNumber,
  onSaved,
}: {
  repositoryId: string
  choice: ConversionOptionChoice | null
  offered: ConversionOption[]
  /** Why the signed-in person may not change it (owner or admin, on the repository's machine); null when they may. */
  refusal: string | null
  /** A discovery or preparation of the repository is running: a change waits for it. */
  jobRunning: boolean
  nextNumber: number
  /** The latest current conversion, which a change supersedes; null when there is none. */
  currentNumber: number | null
  onSaved: (note: string) => void
}) {
  const [picked, setPicked] = useState<string | null>(null)
  const [changing, setChanging] = useState(false)
  const [confirming, setConfirming] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const nameOf = (id: string | null | undefined) => offered.find((o) => o.id === id)?.name ?? id ?? ''

  async function save(option: string) {
    setBusy(true)
    setError(null)
    try {
      const saved = await saveConversionOption(repositoryId, option, choice?.version ?? 0)
      setChanging(false)
      setPicked(null)
      onSaved(saved.note)
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Could not save the conversion option.')
    } finally {
      setBusy(false)
    }
  }

  const choices = (except: string | null) => (
    <fieldset className="flex flex-wrap gap-3" aria-label="Conversion option">
      {offered.filter((o) => o.id !== except).map((o) => (
        <label key={o.id} className="flex items-center gap-1 text-xs text-neutral-800">
          <input type="radio" name={`conversion-option-${repositoryId}`} value={o.id} checked={picked === o.id}
            onChange={() => setPicked(o.id)} disabled={!!refusal || busy} />
          {o.name}
        </label>
      ))}
    </fieldset>
  )

  if (choice === null) {
    return (
      <div className="space-y-2 rounded border border-amber-300 bg-amber-50 px-3 py-2 text-xs text-amber-900" data-testid="conversion-option-ask">
        <p className="font-medium">Choose this repository’s conversion option</p>
        <p>
          Until you choose, every conversion is prepared with every option’s inputs, as before. Once chosen, its conversions
          are prepared with that option’s inputs, runbook and review stage only. A rescan, Start the next conversion and a
          scope change use it and never ask again.
        </p>
        {choices(null)}
        <button type="button" onClick={() => picked && save(picked)} disabled={!picked || busy || !!refusal}
          title={refusal ?? undefined}
          className="rounded border border-amber-400 bg-white px-2 py-1 text-xs font-medium text-amber-900 hover:bg-amber-100 disabled:opacity-50">
          Save option
        </button>
        {error && <p className="text-red-700">{error}</p>}
      </div>
    )
  }

  const notHere = !offered.some((o) => o.id === choice.option)
  return (
    <div className="space-y-2 rounded border border-neutral-200 px-3 py-2 text-xs text-neutral-700" data-testid="conversion-option">
      <div className="flex flex-wrap items-center gap-2">
        <span>
          <span className="font-medium">Conversion option:</span>{' '}
          <span data-testid="conversion-option-name">{choice.name ?? nameOf(choice.option)}</span>
          <span className="text-neutral-500">
            {' '}· chosen by {choice.by ?? 'someone'} on {day(choice.at)}{choice.on ? ` from ${choice.on}` : ''}
          </span>
        </span>
        {!changing && (
          <button type="button" onClick={() => setChanging(true)} disabled={!!refusal || jobRunning || busy}
            title={refusal ?? (jobRunning ? 'A discovery or preparation of this repository is running: change the option once it ends.' : undefined)}
            className="rounded border border-neutral-300 px-2 py-0.5 text-xs font-medium text-neutral-700 hover:bg-neutral-50 disabled:opacity-50"
            data-testid="change-conversion-option">
            Change option
          </button>
        )}
      </div>
      {notHere && (
        <p className="text-amber-800">
          {choice.name ?? choice.option} is not enabled on this machine: its conversions are not prepared here until it is,
          or until the option is changed.
        </p>
      )}
      {changing && (
        <div className="space-y-2">
          {choices(choice.option)}
          <div className="flex gap-2">
            <button type="button" onClick={() => setConfirming(true)} disabled={!picked || busy || jobRunning || !!refusal}
              className="rounded border border-violet-300 bg-violet-50 px-2 py-1 text-xs font-medium text-violet-800 hover:bg-violet-100 disabled:opacity-50">
              Change to {picked ? nameOf(picked) : '…'}
            </button>
            <button type="button" onClick={() => { setChanging(false); setPicked(null) }} className="text-neutral-500 hover:text-neutral-700">
              Cancel
            </button>
          </div>
        </div>
      )}
      {error && <p className="text-red-700">{error}</p>}
      <ConfirmDialog
        open={confirming}
        title={`Change the conversion option to ${nameOf(picked)}?`}
        message={
          `Discovery scans the repository again, then prepares conversion ${nextNumber} with ${nameOf(picked)}’s inputs only, ` +
          (currentNumber !== null
            ? `whether or not conversion ${currentNumber} has been run. Conversion ${currentNumber} is kept exactly as it is, ` +
              `with the option it was prepared with, and marked superseded by conversion ${nextNumber}, option changed from ` +
              `${choice.name ?? nameOf(choice.option)} to ${nameOf(picked)}. If nobody ran it, you can remove it later.`
            : 'its first conversion.') +
          ' Every later conversion uses the new option.'
        }
        confirmLabel={`Change to ${nameOf(picked)}`}
        onConfirm={() => {
          setConfirming(false)
          if (picked) void save(picked)
        }}
        onCancel={() => setConfirming(false)}
      />
    </div>
  )
}
