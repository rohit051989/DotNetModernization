import { act, cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { ToastProvider } from '../../components/Toast'
import type { Engagement } from '../../types/catalog'
import type { CatalogItem, EngagementDecision, ItemResolution, TechStack, TechStackBinding } from '../../types/items'
import { ItemDecisionPanel } from './ItemDecisionPanel'

const api = vi.hoisted(() => ({
  listItemDecisions: vi.fn(),
  supersedeItemDecision: vi.fn(),
}))
vi.mock('../../api/items', () => api)
// The form is its own component with its own tests; here only what the panel hands it matters.
vi.mock('./ItemDecisionForm', () => ({
  ItemDecisionForm: (props: { techStackId?: string | null; resolutions: { id: string }[] }) => (
    <div data-testid="form">{JSON.stringify({ scope: props.techStackId ?? null, offered: props.resolutions.map((r) => r.id) })}</div>
  ),
}))

const ENGAGEMENT = { id: 'e1', client_name: 'Client A' } as unknown as Engagement
const ITEM = { id: 'react-version-upgrade', name: 'React 16 or 17' } as unknown as CatalogItem
const RESOLUTIONS = [{ id: 'to-18', name: 'To 18' }, { id: 'to-19', name: 'To 19' }] as unknown as ItemResolution[]
const STACKS: TechStack[] = [
  { id: 'dotnet', display_name: '.NET', status: 'active', enabled: true },
  { id: 'npm', display_name: 'React / npm', status: 'planned', enabled: true },
]

function binding(variantIds: string[]): TechStackBinding {
  return {
    item_id: ITEM.id, tech_stack_id: 'npm', detection: {}, engine_guidance: null, state: 'ready',
    state_reason: null, status: 'active', deleted_at: null, deleted_by: null, edit_version: 1, signal_support: [],
    variants: variantIds.map((id) => ({
      resolution_id: id, tech_stack_id: 'npm', item_id: ITEM.id, is_default: id === variantIds[0], target_description: null,
      engine_guidance: null, effort: null, consumer_impact: null, linux_compatible: true,
      container_ready: true, status: 'active', deleted_at: null, deleted_by: null,
    })),
  }
}

function decision(over: Partial<EngagementDecision>): EngagementDecision {
  return {
    id: 'd1', engagement_id: 'e1', item_id: ITEM.id, item_name: ITEM.name, resolution_id: 'to-18', resolution_name: 'To 18',
    candidates_considered: null, rationale: null, forcing_perspective: null, forcing_rationale: null, evaluation_notes: null,
    approver_name: null, approver_role: null, decision_date: null, status: 'pending', warnings: [], created_at: '2026-12-02T00:00:00Z',
    updated_at: '2026-12-02T00:00:00Z', version: 1, ...over,
  } as EngagementDecision
}

// What the item page read once (useItemStacks) and hands the panel: set per test.
const view: { stacks: TechStack[]; bindings: TechStackBinding[] } = { stacks: STACKS, bindings: [] }

async function renderPanel(techStackId?: string) {
  render(
    <ToastProvider>
      <ItemDecisionPanel item={ITEM} engagement={ENGAGEMENT} resolutions={RESOLUTIONS} techStackId={techStackId}
        stackView={{ ...view }} refreshToken={0} onDecisionChanged={() => {}} />
    </ToastProvider>,
  )
  await act(async () => {})
}

describe('ItemDecisionPanel tech stack scope', () => {
  beforeEach(() => {
    Object.values(api).forEach((fn) => fn.mockReset())
    view.stacks = STACKS
    view.bindings = []
    api.listItemDecisions.mockResolvedValue([])
  })
  afterEach(cleanup)

  it('shows no scope choice for an item with no tech stack binding, and offers every resolution', async () => {
    await renderPanel()
    expect(screen.queryByRole('radio')).toBeNull()
    fireEvent.click(screen.getByRole('button', { name: 'Record decision' }))
    expect(screen.getByTestId('form').textContent).toBe(JSON.stringify({ scope: null, offered: ['to-18', 'to-19'] }))
  })

  it('has no scope choice of its own: the decision is for the stack selected at the item title', async () => {
    view.bindings = [binding(['to-18'])]
    await renderPanel('npm')
    expect(screen.queryByRole('radio')).toBeNull()
    expect(screen.queryByText(/Every tech stack this item covers/)).toBeNull()
  })

  it('records a decision for the selected stack with only the resolutions that stack has a variant for', async () => {
    view.bindings = [binding(['to-18'])]
    await renderPanel('npm')
    fireEvent.click(screen.getByRole('button', { name: 'Record decision' }))
    expect(screen.getByTestId('form').textContent).toBe(JSON.stringify({ scope: 'npm', offered: ['to-18'] }))
  })

  it('shows the decision of the selected stack only', async () => {
    view.bindings = [binding(['to-18', 'to-19'])]
    api.listItemDecisions.mockResolvedValue([decision({ id: 'stack', tech_stack_id: 'npm', resolution_name: 'To 18' })])
    await renderPanel('dotnet')
    expect(screen.getByRole('button', { name: 'Record decision' })).toBeTruthy()  // .NET has no decision of its own
    cleanup()
    await renderPanel('npm')
    expect(screen.getByRole('button', { name: 'Edit decision' })).toBeTruthy()
    expect(screen.getByText('To 18')).toBeTruthy()
  })

  it('still shows a decision made for every stack, and edits it as it is', async () => {
    view.bindings = [binding(['to-18'])]
    api.listItemDecisions.mockResolvedValue([decision({ id: 'all', tech_stack_id: null })])
    await renderPanel('npm')
    fireEvent.click(screen.getByRole('button', { name: 'Edit decision' }))
    expect(JSON.parse(screen.getByTestId('form').textContent ?? '{}').scope).toBeNull()
  })

  it('shows the history of a decision made for every stack with it', async () => {
    view.bindings = [binding(['to-18'])]
    api.listItemDecisions.mockResolvedValue([
      decision({ id: 'all', tech_stack_id: null }),
      decision({ id: 'old', tech_stack_id: null, status: 'superseded', resolution_name: 'To 19' }),
    ])
    await renderPanel('npm')
    expect(screen.getByRole('button', { name: 'Show decision history (1 superseded)' })).toBeTruthy()
  })

  it('shows nothing about tech stacks when the stack is not switched on', async () => {
    view.stacks = [STACKS[0], { ...STACKS[1], enabled: false }]
    view.bindings = [binding(['to-18'])]
    await renderPanel()
    expect(screen.queryByRole('radio')).toBeNull()
  })
})
