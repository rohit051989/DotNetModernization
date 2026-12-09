import { useState } from 'react'
import { updateItemCategories } from '../../api/items'
import { ApiError } from '../../api/client'
import { Drawer } from '../../components/Drawer'
import type { CatalogItem, ItemResolution, PathCategoryOfItem } from '../../types/items'

const field = 'w-full rounded border border-neutral-300 px-2 py-1 text-xs'

/** An item's categories (38-PATH-CLASSIFICATION.md Part I): one item plus one category is one decision, so an
 * engagement decides per category. Shown when the item has categories; admins edit them in the master catalog. */
/** The options a category offers, by name: its own list, or every live option when it names none. */
function optionNames(category: PathCategoryOfItem, resolutions: ItemResolution[]): string[] {
  const live = resolutions.filter((r) => r.deleted_at === null && r.status === 'active')
  const own = category.resolutions ?? []
  return (own.length > 0 ? own.map((id) => live.find((r) => r.id === id)?.name ?? id) : live.map((r) => r.name))
}

export function ItemCategories({ item, resolutions, editable, onSaved }: {
  item: CatalogItem
  resolutions: ItemResolution[]
  editable: boolean
  onSaved: () => void
}) {
  const [editing, setEditing] = useState(false)
  const categories = item.categories ?? []
  if (categories.length === 0 && !editable) return null
  return (
    <section className="rounded border border-neutral-200 bg-white p-5" data-testid="item-categories">
      <div className="mb-1 flex items-center justify-between">
        <h3 className="text-sm font-semibold uppercase tracking-wide text-neutral-500">
          Categories <span className="font-normal normal-case text-neutral-400">· {categories.length}</span>
        </h3>
        {editable && (
          <button
            type="button"
            className="rounded border border-neutral-300 px-2 py-0.5 text-xs text-neutral-600 hover:bg-neutral-50"
            onClick={() => setEditing(true)}
          >
            Edit categories
          </button>
        )}
      </div>
      <p className="mb-3 text-xs text-neutral-400">
        One item plus one category is one decision: each engagement records a decision per category (and, where needed, for a
        single finding). The LLM maps each finding to one of these from its description.
      </p>
      {categories.length === 0 ? (
        <p className="text-sm text-neutral-400">No categories: the item has one decision per engagement.</p>
      ) : (
        <table className="w-full text-left text-xs">
          <thead className="text-neutral-400">
            <tr className="border-b border-neutral-200">
              <th className="py-1.5 pr-3 font-medium">Category</th>
              <th className="py-1.5 pr-3 font-medium">What it is</th>
              <th className="py-1.5 pr-3 font-medium">Recommendation</th>
              <th className="py-1.5 font-medium">Options</th>
            </tr>
          </thead>
          <tbody>
            {categories.map((c) => (
              <tr key={c.id} className="border-b border-neutral-100 align-top">
                <td className="py-1.5 pr-3">
                  <span className="font-medium text-neutral-800">{c.name}</span>
                  <span className="block font-mono text-[11px] text-neutral-400">{c.id}</span>
                </td>
                <td className="py-1.5 pr-3 text-neutral-600">{c.description}</td>
                <td className="py-1.5 pr-3 text-neutral-600">{c.recommendation}</td>
                <td className="py-1.5 text-neutral-700" data-testid={`category-options-${c.id}`}>
                  {c.decision_needed === false ? (
                    <span className="text-neutral-500">No decision needed</span>
                  ) : (
                    optionNames(c, resolutions).map((n) => (
                      <span key={n} className="block">
                        {n}
                        {c.default_resolution && resolutions.find((r) => r.id === c.default_resolution)?.name === n && (
                          <span className="text-neutral-400"> · default</span>
                        )}
                      </span>
                    ))
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {editing && (
        <CategoriesForm
          item={item}
          resolutions={resolutions}
          onClose={() => setEditing(false)}
          onSaved={() => {
            setEditing(false)
            onSaved()
          }}
        />
      )}
    </section>
  )
}

const EMPTY: PathCategoryOfItem = { id: '', name: '', description: '', recommendation: '' }

function CategoriesForm({ item, resolutions, onClose, onSaved }: {
  item: CatalogItem
  resolutions: ItemResolution[]
  onClose: () => void
  onSaved: () => void
}) {
  const live = resolutions.filter((r) => r.deleted_at === null && r.status === 'active')
  const [rows, setRows] = useState<PathCategoryOfItem[]>(() => (item.categories ?? []).map((c) => ({ ...c })))
  const [error, setError] = useState<string | null>(null)
  const [saving, setSaving] = useState(false)

  function update(index: number, key: keyof PathCategoryOfItem, value: string) {
    setRows((current) => current.map((r, i) => (i === index ? { ...r, [key]: key === 'id' ? value.toUpperCase() : value } : r)))
  }

  function toggleOption(index: number, id: string) {
    setRows((current) =>
      current.map((r, i) => {
        if (i !== index) return r
        const own = r.resolutions ?? []
        const next = own.includes(id) ? own.filter((x) => x !== id) : [...own, id]
        const kept = live.map((o) => o.id).filter((x) => next.includes(x))
        const keepsDefault = !r.default_resolution || kept.length === 0 || kept.includes(r.default_resolution)
        return { ...r, resolutions: kept, default_resolution: keepsDefault ? r.default_resolution : null }
      }),
    )
  }

  function setDefault(index: number, id: string | null) {
    setRows((current) => current.map((r, i) => (i === index ? { ...r, default_resolution: id } : r)))
  }

  function setDecisionNeeded(index: number, needed: boolean) {
    setRows((current) => current.map((r, i) => (i === index ? { ...r, decision_needed: needed } : r)))
  }

  function move(index: number, by: number) {
    setRows((current) => {
      const next = [...current]
      const [row] = next.splice(index, 1)
      next.splice(index + by, 0, row)
      return next
    })
  }

  async function save() {
    setSaving(true)
    setError(null)
    try {
      await updateItemCategories(item.id, rows.map((r) => ({ ...r, id: r.id.trim(), name: r.name.trim() })), item.edit_version)
      onSaved()
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Could not save the categories.')
    } finally {
      setSaving(false)
    }
  }

  return (
    <Drawer title={`Categories of ${item.name}`} onRequestClose={onClose} wide>
      <div className="flex h-full flex-col">
        <div className="flex-1 space-y-3 overflow-y-auto pb-4">
          <p className="text-xs text-neutral-500">
            Ids are upper case (e.g. LOG_LOCATION). A category an engagement has a live decision for cannot be removed.
          </p>
          {error && <p className="rounded bg-red-50 px-3 py-2 text-sm text-red-700">{error}</p>}
          {rows.map((row, index) => (
            <div key={index} className="space-y-1 rounded border border-neutral-200 p-2">
              <div className="flex gap-2">
                <input aria-label="Category id" className={`${field} w-48 font-mono`} placeholder="ID" value={row.id} onChange={(e) => update(index, 'id', e.target.value)} />
                <input aria-label="Category name" className={field} placeholder="Name" value={row.name} onChange={(e) => update(index, 'name', e.target.value)} />
                <button type="button" className="text-xs text-neutral-500 disabled:opacity-30" disabled={index === 0} onClick={() => move(index, -1)} aria-label="Move up">
                  ↑
                </button>
                <button type="button" className="text-xs text-neutral-500 disabled:opacity-30" disabled={index === rows.length - 1} onClick={() => move(index, 1)} aria-label="Move down">
                  ↓
                </button>
                <button type="button" className="text-xs text-red-600" onClick={() => setRows((r) => r.filter((_, i) => i !== index))}>
                  Remove
                </button>
              </div>
              <textarea aria-label="Category description" className={field} rows={2} placeholder="What it is (the LLM reads this)" value={row.description} onChange={(e) => update(index, 'description', e.target.value)} />
              <textarea aria-label="Category recommendation" className={field} rows={2} placeholder="Recommendation" value={row.recommendation} onChange={(e) => update(index, 'recommendation', e.target.value)} />
              <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-neutral-600">
                <span className="text-neutral-400">Options (none ticked: all):</span>
                {live.map((o) => (
                  <label key={o.id} className="inline-flex items-center gap-1">
                    <input
                      type="checkbox"
                      checked={(row.resolutions ?? []).includes(o.id)}
                      disabled={row.decision_needed === false}
                      onChange={() => toggleOption(index, o.id)}
                    />
                    {o.name}
                  </label>
                ))}
                <label className="inline-flex items-center gap-1 font-medium">
                  <input type="checkbox" checked={row.decision_needed === false} onChange={(e) => setDecisionNeeded(index, !e.target.checked)} />
                  No decision needed
                </label>
                <label className="inline-flex items-center gap-1">
                  <span className="text-neutral-400">Decided by default:</span>
                  <select
                    aria-label="Decided by default"
                    className="rounded border border-neutral-300 px-1 py-0.5 text-xs"
                    value={row.default_resolution ?? ''}
                    disabled={row.decision_needed === false}
                    onChange={(e) => setDefault(index, e.target.value || null)}
                  >
                    <option value="">— a person decides —</option>
                    {live
                      .filter((o) => (row.resolutions ?? []).length === 0 || (row.resolutions ?? []).includes(o.id))
                      .map((o) => (
                        <option key={o.id} value={o.id}>
                          {o.name}
                        </option>
                      ))}
                  </select>
                </label>
              </div>
            </div>
          ))}
          <button type="button" className="text-xs font-medium text-violet-700 hover:underline" onClick={() => setRows((r) => [...r, { ...EMPTY }])}>
            + Add category
          </button>
        </div>
        <div className="flex justify-end gap-2 border-t border-neutral-200 pt-3">
          <button type="button" className="rounded border border-neutral-300 px-3 py-1.5 text-sm text-neutral-700" onClick={onClose}>
            Cancel
          </button>
          <button type="button" className="rounded bg-violet-700 px-3 py-1.5 text-sm text-white disabled:opacity-50" disabled={saving} onClick={() => void save()}>
            {saving ? 'Saving…' : 'Save categories'}
          </button>
        </div>
      </div>
    </Drawer>
  )
}
