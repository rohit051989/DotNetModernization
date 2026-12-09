import { useEffect, useState } from 'react'
import { deleteItemTechStack, putItemTechStack, restoreItemTechStack } from '../../api/items'
import { ApiError } from '../../api/client'
import { ReadinessBadge } from '../../components/Badge'
import { smallButton } from '../../components/buttonClasses'
import { ConfirmDialog } from '../../components/ConfirmDialog'
import { inputClass } from '../../components/FormField'
import { useToast } from '../../components/Toast'
import type { CatalogItem, CatalogSignal, ItemDetection, TechStackBinding } from '../../types/items'
import { DetectionView } from './DetectionView'
import { stackName, type ItemStacks } from './useItemStacks'

interface TechStackSectionProps {
  item: CatalogItem
  /** The tech stack chosen in the item page's dropdown. */
  stackId: string
  view: ItemStacks
  isMaster: boolean
  isAdmin: boolean
  onChanged: () => void
  signals?: Map<string, CatalogSignal>
  onSelectSignal?: (name: string) => void
}

const EMPTY_DETECTION = '{\n  "match": {\n    "all": []\n  }\n}'

/** What blocks a binding, in words: the reason the platform computed, never typed by a person. */
function blockingLines(binding: TechStackBinding): string[] {
  const blocking = (binding.state_reason?.blocking_signals ?? []) as {
    signal: string
    reason_code: string
    expected_extractor?: string
  }[]
  return blocking.map((b) =>
    b.reason_code === 'signal_not_supported'
      ? `${b.signal}: this tech stack declares no support for it`
      : `${b.signal}: its extractor${b.expected_extractor ? ` (${b.expected_extractor})` : ''} is not implemented yet`,
  )
}

/**
 * An item's detection and readiness on the selected tech stack (docs/REACT-WIREFRAMES.html, screen 8): its binding, why it
 * is blocked, its signal support. The stack is chosen in the dropdown at the top of the item page (`useItemStacks`);
 * nothing is drawn for .NET, whose detection is the item's own. The stack's resolutions are `StackResolutions`.
 */
export function TechStackSection({
  item, stackId, view, isMaster, isAdmin, onChanged, signals, onSelectSignal,
}: TechStackSectionProps) {
  const { showToast } = useToast()
  const [editing, setEditing] = useState(false)
  const [confirmDelete, setConfirmDelete] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const { stacks, bindings } = view
  const binding = bindings.find((b) => b.tech_stack_id === stackId) ?? null

  useEffect(() => {
    setEditing(false)
    setError(null)
  }, [stackId])

  if (!view.ready || stackId === 'dotnet') return null

  async function run(action: () => Promise<unknown>, success: string) {
    setBusy(true)
    setError(null)
    try {
      await action()
      showToast('success', success)
      setEditing(false)
      setConfirmDelete(false)
      onChanged()
    } catch (err) {
      const message = err instanceof ApiError ? err.message : 'Could not save.'
      setError(message)
      showToast('error', message)
      setConfirmDelete(false)
    } finally {
      setBusy(false)
    }
  }

  const canEdit = isMaster && isAdmin && item.deleted_at === null
  const label = stackName(stacks, stackId)

  return (
    <section className="rounded border border-neutral-200 bg-white p-5" aria-label={`Detection on ${label}`}>
      <h3 className="mb-3 text-sm font-semibold uppercase tracking-wide text-neutral-500">Detection on {label}</h3>
      {error && <p className="mb-3 rounded bg-red-50 px-3 py-2 text-sm text-red-700">{error}</p>}

      {!binding && (
        <>
          <p className="text-sm text-neutral-500">
            This item has no detection for {label} yet, so it is never evaluated on its projects.
          </p>
          {canEdit && !editing && (
            <button type="button" onClick={() => setEditing(true)} className={`${smallButton} mt-3`}>
              Add a {label} binding
            </button>
          )}
        </>
      )}

      {(editing || (binding && binding.deleted_at === null)) && (
        <BindingEditor
          key={`${stackId}:${binding?.edit_version ?? 0}:${editing}`}
          stackLabel={label}
          binding={binding}
          editing={editing}
          canEdit={canEdit}
          busy={busy}
          signals={signals}
          onSelectSignal={onSelectSignal}
          onEdit={() => setEditing(true)}
          onCancel={() => setEditing(false)}
          onDelete={() => setConfirmDelete(true)}
          onSave={(detection, guidance) => run(
            () => putItemTechStack(item.id, stackId, { detection, engine_guidance: guidance }, binding?.edit_version ?? 0),
            'Binding saved.')}
        />
      )}

      {binding && binding.deleted_at !== null && (
        <div className="flex items-center justify-between rounded bg-red-50 px-3 py-2 text-sm text-red-700">
          <span>This binding is soft-deleted and hidden everywhere until restored.</span>
          {canEdit && (
            <button type="button" disabled={busy} className={smallButton}
              onClick={() => run(() => restoreItemTechStack(item.id, stackId), 'Binding restored.')}>
              Restore
            </button>
          )}
        </div>
      )}

      <ConfirmDialog
        open={confirmDelete}
        title="Delete binding"
        message={`Soft-delete the ${label} binding and its variants? The item's detection on other tech stacks is not touched. It can be restored.`}
        confirmLabel={busy ? 'Deleting…' : 'Delete'}
        destructive
        onConfirm={() => run(() => deleteItemTechStack(item.id, stackId), 'Binding deleted.')}
        onCancel={() => setConfirmDelete(false)}
      />
    </section>
  )
}

interface BindingEditorProps {
  stackLabel: string
  binding: TechStackBinding | null
  editing: boolean
  canEdit: boolean
  busy: boolean
  signals?: Map<string, CatalogSignal>
  onSelectSignal?: (name: string) => void
  onEdit: () => void
  onCancel: () => void
  onDelete: () => void
  onSave: (detection: Record<string, unknown>, guidance: string | null) => void
}

function BindingEditor({
  stackLabel, binding, editing, canEdit, busy, signals, onSelectSignal, onEdit, onCancel, onDelete, onSave,
}: BindingEditorProps) {
  const [detectionText, setDetectionText] = useState(binding ? JSON.stringify(binding.detection, null, 2) : EMPTY_DETECTION)
  const [guidance, setGuidance] = useState(binding?.engine_guidance ?? '')
  const [problem, setProblem] = useState<string | null>(null)

  function submit() {
    let parsed: unknown
    try {
      parsed = JSON.parse(detectionText)
    } catch {
      setProblem('The detection is not valid JSON.')
      return
    }
    if (typeof parsed !== 'object' || parsed === null || Array.isArray(parsed)) {
      setProblem('The detection must be a JSON object with a "match" group.')
      return
    }
    setProblem(null)
    onSave(parsed as Record<string, unknown>, guidance.trim() === '' ? null : guidance)
  }

  if (editing) {
    return (
      <div className="space-y-3">
        <label className="block text-xs font-medium text-neutral-600">
          Detection on {stackLabel} (JSON; the same grammar as the item's detection)
          <textarea
            aria-label="Detection"
            value={detectionText}
            onChange={(event) => setDetectionText(event.target.value)}
            rows={10}
            className={`${inputClass(false)} mt-1 font-mono text-xs`}
          />
        </label>
        <label className="block text-xs font-medium text-neutral-600">
          Engine guidance
          <textarea aria-label="Engine guidance" value={guidance} onChange={(event) => setGuidance(event.target.value)}
            rows={3} className={`${inputClass(false)} mt-1`} />
        </label>
        {problem && <p className="text-sm text-red-600">{problem}</p>}
        <div className="flex gap-2">
          <button type="button" disabled={busy} onClick={submit}
            className="rounded bg-violet-600 px-3 py-1.5 text-sm font-medium text-white hover:bg-violet-700 disabled:opacity-50">
            {busy ? 'Saving…' : 'Save binding'}
          </button>
          <button type="button" onClick={onCancel} className={smallButton}>Cancel</button>
        </div>
      </div>
    )
  }
  if (!binding) return null
  const lines = blockingLines(binding)
  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <ReadinessBadge state={binding.state} />
          <span className="text-xs text-neutral-400">version {binding.edit_version}</span>
        </div>
        {canEdit && (
          <div className="flex gap-1.5">
            <button type="button" onClick={onEdit} className={smallButton}>Edit binding</button>
            <button type="button" onClick={onDelete} className="rounded border border-red-200 px-2 py-0.5 text-xs text-red-600 hover:bg-red-50">
              Delete binding
            </button>
          </div>
        )}
      </div>
      {lines.length > 0 && (
        <ul className="space-y-0.5 text-xs text-amber-700">
          {lines.map((line) => <li key={line}>{line}</li>)}
        </ul>
      )}
      <DetectionView detection={binding.detection as unknown as ItemDetection} signals={signals} onSelectSignal={onSelectSignal} />
      {binding.signal_support.length > 0 && (
        <table className="w-full text-left text-xs">
          <thead className="text-neutral-400">
            <tr className="border-b border-neutral-200">
              <th className="py-1 pr-3 font-medium">Signal</th>
              <th className="py-1 pr-3 font-medium">Extractor</th>
              <th className="py-1 pr-3 font-medium">Since</th>
              <th className="py-1 font-medium">State</th>
            </tr>
          </thead>
          <tbody>
            {binding.signal_support.map((support) => (
              <tr key={support.signal_name} className="border-b border-neutral-100">
                <td className="py-1 pr-3 font-mono">{support.signal_name}</td>
                <td className="py-1 pr-3 font-mono text-neutral-600">{support.extractor_name}</td>
                <td className="py-1 pr-3 text-neutral-600">{support.introduced_in_version}</td>
                <td className="py-1"><ReadinessBadge state={support.state} /></td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </div>
  )
}
