import { useEffect, useState } from 'react'
import { listEngagements } from '../../../api/catalog'
import { getCatalogItem, listItemDecisions, listResolutions, type DecisionScope } from '../../../api/items'
import { getPathCategoryDecisions } from '../../../api/paths'
import { ItemDecisionForm } from '../../catalog/ItemDecisionForm'
import type { Engagement } from '../../../types/catalog'
import type { CatalogItem, EngagementDecision, ItemResolution } from '../../../types/items'
import type { CategoryDecision, CategoryDecisions } from '../../../types/paths'

const STATUS_STYLE: Record<string, string> = {
  approved: 'border-teal-200 bg-teal-50 text-teal-800',
  in_review: 'border-amber-200 bg-amber-50 text-amber-800',
  pending: 'border-neutral-200 bg-neutral-50 text-neutral-600',
}

/** A decision's status, as the usual decision flow names it. */
export function DecisionStatus({ status }: { status: string | null | undefined }) {
  if (!status) return null
  return (
    <span className={`ml-1 whitespace-nowrap rounded border px-1 text-[10px] font-semibold ${STATUS_STYLE[status] ?? STATUS_STYLE.pending}`}>
      {status.replace('_', ' ')}
    </span>
  )
}

interface DecisionContext {
  item: CatalogItem
  engagement: Engagement
  resolutions: ItemResolution[]
}

/** What the usual decision form needs: the decision item, the engagement and the item's resolutions. */
async function loadContext(engagementId: string, itemId: string): Promise<DecisionContext> {
  const [item, engagements, resolutions] = await Promise.all([getCatalogItem(itemId), listEngagements(), listResolutions(itemId)])
  const engagement = engagements.find((e) => e.id === engagementId)
  if (!engagement) throw new Error(`Engagement ${engagementId} not found`)
  return { item, engagement, resolutions }
}

/** The live decision for a scope (a category, or one path of it), among the engagement's decisions per category. */
function liveFor(decisions: EngagementDecision[], itemId: string, scope: DecisionScope): EngagementDecision | null {
  return (
    decisions.find(
      (d) =>
        d.item_id === itemId &&
        d.status !== 'superseded' &&
        d.category === scope.category &&
        (d.path_file ?? undefined) === scope.pathFile &&
        (d.path_value ?? undefined) === scope.pathValue,
    ) ?? null
  )
}

/** Opens the usual decision form for a category, or for one path, of the decision item. */
export function useDecisionForm(engagementId: string | null, itemId: string | null, onSaved: () => void) {
  const [open, setOpen] = useState<{ scope: DecisionScope; context: DecisionContext; decision: EngagementDecision | null } | null>(null)
  const [error, setError] = useState<string | null>(null)

  async function start(scope: DecisionScope) {
    if (!engagementId || !itemId) return
    setError(null)
    try {
      const [context, decisions] = await Promise.all([loadContext(engagementId, itemId), listItemDecisions(engagementId, true)])
      setOpen({ scope, context, decision: liveFor(decisions, itemId, scope) })
    } catch (e) {
      setError((e as Error).message)
    }
  }

  const form = open ? (
    <ItemDecisionForm
      item={open.context.item}
      engagement={open.context.engagement}
      resolutions={open.context.resolutions}
      decision={open.decision}
      scope={open.scope}
      onClose={() => setOpen(null)}
      onSaved={() => {
        setOpen(null)
        onSaved()
      }}
    />
  ) : null
  return { start, form, error }
}

interface CategoryDecisionListProps {
  engagementId: string
  refreshToken: number
  /** Decision buttons (Catalog → the item, where decisions are recorded); without, display only (Discovery). */
  editable: boolean
  /** Only the categories this set holds (the repository's); all when absent. */
  only?: Set<string>
  /** Every category of the item, also those with no path yet (the catalog); else only those with paths. */
  all?: boolean
  /** Shows each decision as "category → resolution" (Catalog → the item; reviewer, 27 Nov). */
  arrow?: boolean
  onChanged?: () => void
}

/** One catalog item plus one category is one decision (38-PATH-CLASSIFICATION.md Part I): per category, the LLM's
 * recommended target decision, the engagement's recorded decision with its status and approver, and, where editable,
 * Record decision through the usual decision form. */
export function CategoryDecisionList({ engagementId, refreshToken, editable, only, all, arrow, onChanged }: CategoryDecisionListProps) {
  const [data, setData] = useState<CategoryDecisions | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [token, setToken] = useState(0)
  const decisionForm = useDecisionForm(engagementId, data?.itemId ?? null, () => {
    setToken((n) => n + 1)
    onChanged?.()
  })

  useEffect(() => {
    let live = true
    getPathCategoryDecisions(engagementId).then(
      (d) => live && setData(d),
      (e: Error) => live && setError(e.message),
    )
    return () => {
      live = false
    }
  }, [engagementId, refreshToken, token])

  if (error) return <p className="text-[11px] text-red-600">{error}</p>
  if (!data) return <p className="text-[11px] text-neutral-400">Loading…</p>
  const rows = data.categories.filter((c) => (only ? only.has(c.category) : all || c.paths > 0))
  if (rows.length === 0) return <p className="text-[11px] text-neutral-400">No categorised path yet.</p>

  return (
    <div className="space-y-1" data-testid="category-decisions">
      {(decisionForm.error) && <p className="text-[11px] text-red-600">{decisionForm.error}</p>}
      <table className="w-full table-fixed text-left text-xs">
        <colgroup>
          <col className="w-[18%]" />
          <col className="w-[32%]" />
          <col className="w-[34%]" />
          <col className="w-[16%]" />
        </colgroup>
        <thead className="text-neutral-400">
          <tr>
            <th className="py-1 pr-3 font-medium">Category</th>
            <th className="py-1 pr-3 font-medium">LLM suggests</th>
            <th className="py-1 pr-3 font-medium">Decision</th>
            <th className="py-1 font-medium">Approver</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => (
            <CategoryRow key={row.category} row={row} editable={editable} wholeEngagement={!!only} arrow={!!arrow} onRecord={decisionForm.start} />
          ))}
        </tbody>
      </table>
      {decisionForm.form}
    </div>
  )
}

/** wholeEngagement: the list sits under one project's row (the work list), so the count says it covers the whole
 * engagement, not only that project. */
function CategoryRow({ row, editable, wholeEngagement, arrow, onRecord }: {
  row: CategoryDecision
  editable: boolean
  wholeEngagement: boolean
  arrow: boolean
  onRecord: (scope: DecisionScope) => void
}) {
  const recommended = row.llmRecommendations[0]?.name ?? null
  return (
    <tr className="border-t border-neutral-100 align-top">
      <td className="py-1 pr-3 font-medium text-neutral-800" title={row.description}>
        {row.categoryName}
        <span className="block text-[11px] font-normal text-neutral-400">
          {row.paths} path{row.paths === 1 ? '' : 's'}
          {wholeEngagement && ' (all projects)'}
          {row.pathExceptions > 0 && `, ${row.pathExceptions} set per path`}
        </span>
      </td>
      <td className="py-1 pr-3 text-[11px] text-neutral-600" data-testid={`llm-recommendation-${row.category}`}>
        {row.llmRecommendations.length === 0
          ? '—'
          : row.llmRecommendations.map((r) => (
              <span key={r.resolutionId} className="block">
                {r.name}
                {row.llmRecommendations.length > 1 && (
                  <span className="text-neutral-400"> ({r.paths} path{r.paths === 1 ? '' : 's'})</span>
                )}
              </span>
            ))}
      </td>
      <td className="py-1 pr-3" data-testid={`category-decision-${row.category}`}>
        {row.resolutionName ? (
          <span className="font-medium text-neutral-800">
            {arrow && (
              <span className="font-normal text-neutral-500">
                {row.categoryName}
                <span className="mx-1 text-neutral-400">→</span>
              </span>
            )}
            {row.resolutionName}
            {row.source === 'default' && (
              <span className="ml-1 font-normal text-neutral-400" title="Decided by default: the one right answer for this category">
                · default
              </span>
            )}
          </span>
        ) : row.decisionNeeded === false ? (
          <span className="text-neutral-500" title="No choice to make: the paths stay as they are">No change needed</span>
        ) : (
          <span className="italic text-neutral-400">Not decided</span>
        )}
        <DecisionStatus status={row.status} />
        {editable && row.decisionNeeded !== false && (
          <button
            type="button"
            className="ml-2 text-[11px] font-medium text-violet-700 hover:underline"
            onClick={() => onRecord({ category: row.category, categoryName: row.categoryName, recommended, allowed: row.allowed, defaultResolution: row.defaultResolution })}
          >
            {row.source === 'category' ? 'Change' : 'Decision'}
          </button>
        )}
      </td>
      <td className="py-1 text-[11px] text-neutral-500">
        {row.approverName ? `${row.approverName}${row.approverRole ? `, ${row.approverRole}` : ''}` : '—'}
      </td>
    </tr>
  )
}

interface PathDecisionLinkProps {
  engagementId: string
  itemId: string
  filePath: string
  value: string
  category: string
  categoryName: string
  recommended?: string | null
  hasOwn: boolean
  onChanged?: () => void
}

/** Records (or edits) the decision for one path: an exception to its category's decision. */
export function PathDecisionLink({ engagementId, itemId, filePath, value, category, categoryName, recommended, hasOwn, onChanged }: PathDecisionLinkProps) {
  const decisionForm = useDecisionForm(engagementId, itemId, () => onChanged?.())
  return (
    <>
      <button
        type="button"
        className="font-sans text-[11px] text-violet-700 hover:underline"
        onClick={() => decisionForm.start({ category, categoryName, pathFile: filePath, pathValue: value, recommended })}
        title="A decision for this path only, an exception to its category's decision"
      >
        {hasOwn ? 'Change for this path' : 'Set for this path'}
      </button>
      {decisionForm.error && <span className="ml-1 text-[11px] text-red-600">{decisionForm.error}</span>}
      {decisionForm.form}
    </>
  )
}
