import { EffortBadge, ImpactBadge } from '../../components/Badge'
import type { ItemResolution, PathCategoryOfItem } from '../../types/items'

interface CategoryResolutionBoxesProps {
  categories: PathCategoryOfItem[]
  /** The item's live resolutions. */
  resolutions: ItemResolution[]
  /** An admin's Edit link on each resolution (the master catalog); none when absent. */
  onEdit?: (resolution: ItemResolution) => void
}

/** An item decided per category (the hardcoded path): its resolutions grouped by category, one box per category, each
 * with the resolutions a decision for that category may choose and its default (reviewer, 27 Nov). */
export function CategoryResolutionBoxes({ categories, resolutions, onEdit }: CategoryResolutionBoxesProps) {
  const byId = new Map(resolutions.map((r) => [r.id, r]))
  return (
    <div className="grid grid-cols-1 gap-3 md:grid-cols-2 xl:grid-cols-3" data-testid="category-resolution-boxes">
      {categories.map((category) => {
        const allowed = (category.resolutions?.length ? category.resolutions.map((id) => byId.get(id)) : resolutions).filter(
          (r): r is ItemResolution => r !== undefined,
        )
        return (
          <div key={category.id} className="rounded-lg border border-neutral-200 p-3" data-testid={`category-box-${category.id}`}>
            <p className="text-sm font-semibold text-neutral-800">{category.name}</p>
            <p className="mb-2 mt-0.5 text-xs text-neutral-500">{category.description}</p>
            {category.decision_needed === false ? (
              <p className="rounded bg-neutral-100 px-2 py-1.5 text-xs text-neutral-500">No change needed: the paths stay as they are.</p>
            ) : allowed.length === 0 ? (
              <p className="text-xs text-neutral-400">No resolution yet.</p>
            ) : (
              <ul className="space-y-1.5">
                {allowed.map((r) => {
                  const isDefault = r.id === category.default_resolution
                  return (
                    <li
                      key={r.id}
                      className={`rounded border px-2 py-1.5 ${isDefault ? 'border-violet-300 bg-violet-50/60' : 'border-neutral-200 bg-neutral-50'}`}
                    >
                      <span className="text-xs font-medium text-neutral-800">{r.name}</span>
                      {isDefault && <span className="ml-1.5 text-[11px] font-semibold text-violet-700">default</span>}
                      {onEdit && (
                        <button
                          type="button"
                          onClick={() => onEdit(r)}
                          className="float-right text-[11px] font-medium text-violet-600 hover:text-violet-700"
                        >
                          Edit
                        </button>
                      )}
                      <span className="mt-1 flex flex-wrap gap-1">
                        <ImpactBadge impact={r.consumer_impact} />
                        <EffortBadge effort={r.effort} />
                      </span>
                    </li>
                  )
                })}
              </ul>
            )}
          </div>
        )
      })}
    </div>
  )
}
