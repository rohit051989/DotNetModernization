import { useState } from 'react'
import { deleteResolutionVariant, makeVariantDefault, putResolutionVariant, restoreResolutionVariant } from '../../api/items'
import { ApiError } from '../../api/client'
import { smallButton, smallPrimaryButton } from '../../components/buttonClasses'
import { inputClass } from '../../components/FormField'
import { useToast } from '../../components/Toast'
import type { CatalogItem, ItemResolution, TechStackVariant } from '../../types/items'
import { stackName, type ItemStacks } from './useItemStacks'

interface StackResolutionsProps {
  item: CatalogItem
  stackId: string
  view: ItemStacks
  /** The item's live resolutions: each can have one variant per tech stack. */
  resolutions: ItemResolution[]
  canEdit: boolean
  onChanged: () => void
  /** "Add resolution for <stack>": a new resolution, offered on this stack from the start. */
  onAdd?: () => void
}

/**
 * The item's resolutions on one tech stack, in place of the master list while that stack is selected
 * (docs/REACT-WIREFRAMES.html, screen 8): a resolution with no live variant for the stack is not offered for it.
 */
export function StackResolutions({ item, stackId, view, resolutions, canEdit, onChanged, onAdd }: StackResolutionsProps) {
  const { showToast } = useToast()
  const [variantFor, setVariantFor] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const binding = view.bindings.find((b) => b.tech_stack_id === stackId && b.deleted_at === null) ?? null
  const label = stackName(view.stacks, stackId)
  const variants = new Map<string, TechStackVariant>((binding?.variants ?? []).map((v) => [v.resolution_id, v]))
  const offered = resolutions.filter((r) => {
    const variant = variants.get(r.id)
    return variant !== undefined && variant.deleted_at === null
  }).length

  async function run(action: () => Promise<unknown>, success: string) {
    setBusy(true)
    setError(null)
    try {
      await action()
      showToast('success', success)
      setVariantFor(null)
      onChanged()
    } catch (err) {
      const message = err instanceof ApiError ? err.message : 'Could not save.'
      setError(message)
      showToast('error', message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <section className="rounded border border-neutral-200 bg-white p-5" aria-label={`Resolutions for ${label}`}>
      <h3 className="mb-3 text-sm font-semibold uppercase tracking-wide text-neutral-500">
        Resolutions for {label} <span className="font-normal normal-case text-neutral-400">· {offered}</span>
      </h3>
      {error && <p className="mb-3 rounded bg-red-50 px-3 py-2 text-sm text-red-700">{error}</p>}
      {!binding && <p className="text-sm text-neutral-400">The item has no {label} binding yet, so it offers no resolution for it.</p>}
      {binding && resolutions.length === 0 && <p className="text-sm text-neutral-400">The item has no resolutions yet.</p>}
      {binding && (
        <div className="space-y-2">
          {resolutions.map((resolution) => {
            const variant = variants.get(resolution.id)
            const live = variant && variant.deleted_at === null ? variant : undefined
            // A soft-deleted variant: the resolution is not offered for the stack until an admin restores it.
            const deleted = variant && variant.deleted_at !== null ? variant : undefined
            return (
              <div key={resolution.id} className="rounded border border-neutral-200 p-3">
                <div className="flex items-start justify-between gap-3">
                  <div>
                    <p className="text-sm font-medium text-neutral-900">
                      {resolution.name}
                      {live?.is_default && (
                        <span className="ml-2 rounded-full bg-violet-100 px-2 py-0.5 text-xs font-semibold text-violet-700">DEFAULT</span>
                      )}
                    </p>
                    {live ? (
                      <p className="mt-1 text-xs text-neutral-600">
                        {live.target_description ?? resolution.target_description ?? 'No target described.'}
                        {' · '}effort {live.effort ?? resolution.effort} · impact {live.consumer_impact ?? resolution.consumer_impact}
                      </p>
                    ) : deleted ? (
                      <p className="mt-1 text-xs text-red-700">
                        Its {label} variant is soft-deleted: this resolution is not offered for it until restored.
                      </p>
                    ) : (
                      <p className="mt-1 text-xs text-neutral-400">
                        No variant for {label}: this resolution is not offered for it.
                      </p>
                    )}
                  </div>
                  {canEdit && (
                    <div className="flex shrink-0 gap-1.5">
                      {deleted ? (
                        <button type="button" disabled={busy} className={smallButton}
                          onClick={() => run(() => restoreResolutionVariant(item.id, stackId, resolution.id), 'Variant restored.')}>
                          Restore
                        </button>
                      ) : (
                        <button type="button" className={smallButton} onClick={() => setVariantFor(resolution.id)}>
                          {live ? 'Edit' : 'Add variant'}
                        </button>
                      )}
                      {live && !live.is_default && live.status === 'active' && (
                        <button type="button" disabled={busy} className={smallButton}
                          onClick={() => run(() => makeVariantDefault(item.id, stackId, resolution.id), 'Default moved.')}>
                          Make default
                        </button>
                      )}
                      {live && (
                        <button type="button" disabled={busy} className={smallButton}
                          onClick={() => run(() => deleteResolutionVariant(item.id, stackId, resolution.id), 'Variant deleted.')}>
                          Delete
                        </button>
                      )}
                    </div>
                  )}
                </div>
                {variantFor === resolution.id && (
                  <VariantEditor
                    variant={live}
                    busy={busy}
                    onCancel={() => setVariantFor(null)}
                    onSave={(fields) => run(
                      () => putResolutionVariant(item.id, stackId, resolution.id, fields, item.edit_version),
                      'Variant saved.')}
                  />
                )}
              </div>
            )
          })}
        </div>
      )}
      {binding && canEdit && onAdd && (
        <button
          type="button"
          onClick={onAdd}
          className="mt-3 w-full rounded border border-dashed border-violet-300 py-2 text-sm font-medium text-violet-600 hover:border-violet-400 hover:bg-violet-50"
        >
          + Add resolution for {label}
        </button>
      )}
    </section>
  )
}

interface VariantEditorProps {
  variant: TechStackVariant | undefined
  busy: boolean
  onCancel: () => void
  onSave: (fields: {
    is_default: boolean
    target_description: string | null
    engine_guidance: string | null
  }) => void
}

function VariantEditor({ variant, busy, onCancel, onSave }: VariantEditorProps) {
  const [target, setTarget] = useState(variant?.target_description ?? '')
  const [guidance, setGuidance] = useState(variant?.engine_guidance ?? '')
  const [isDefault, setIsDefault] = useState(variant?.is_default ?? false)
  return (
    <div className="mt-3 space-y-2 border-t border-neutral-100 pt-3">
      <label className="block text-xs font-medium text-neutral-600">
        Target on this tech stack
        <input aria-label="Target" value={target} onChange={(event) => setTarget(event.target.value)} className={`${inputClass(false)} mt-1`} />
      </label>
      <label className="block text-xs font-medium text-neutral-600">
        Engine guidance for this tech stack
        <textarea aria-label="Variant engine guidance" value={guidance} onChange={(event) => setGuidance(event.target.value)}
          rows={3} className={`${inputClass(false)} mt-1`} />
      </label>
      <label className="flex items-center gap-2 text-xs text-neutral-600">
        <input type="checkbox" checked={isDefault} onChange={(event) => setIsDefault(event.target.checked)} />
        The default resolution on this tech stack
      </label>
      <div className="flex gap-2">
        <button type="button" disabled={busy}
          onClick={() => onSave({
            is_default: isDefault,
            target_description: target.trim() === '' ? null : target,
            engine_guidance: guidance.trim() === '' ? null : guidance,
          })}
          className={smallPrimaryButton}>
          {busy ? 'Saving…' : 'Save variant'}
        </button>
        <button type="button" onClick={onCancel} className={smallButton}>Cancel</button>
      </div>
    </div>
  )
}
