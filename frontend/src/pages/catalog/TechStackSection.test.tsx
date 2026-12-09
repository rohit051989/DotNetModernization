import { act, cleanup, fireEvent, render, screen, within } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { ToastProvider } from '../../components/Toast'
import type { CatalogItem, ItemResolution, TechStack, TechStackBinding } from '../../types/items'
import { StackResolutions } from './StackResolutions'
import { TechStackSection } from './TechStackSection'
import { showsStackChoice, useItemStacks } from './useItemStacks'

const api = vi.hoisted(() => ({
  listTechStacks: vi.fn(),
  listItemTechStacks: vi.fn(),
  putItemTechStack: vi.fn(),
  deleteItemTechStack: vi.fn(),
  restoreItemTechStack: vi.fn(),
  putResolutionVariant: vi.fn(),
  makeVariantDefault: vi.fn(),
  deleteResolutionVariant: vi.fn(),
  restoreResolutionVariant: vi.fn(),
}))
vi.mock('../../api/items', () => api)

const STACKS: TechStack[] = [
  { id: 'dotnet', display_name: '.NET', status: 'active', enabled: true },
  { id: 'npm', display_name: 'React / npm', status: 'planned', enabled: true },
]
const ITEM = { id: 'react-version-upgrade', edit_version: 4, deleted_at: null } as unknown as CatalogItem
const RESOLUTIONS = [
  { id: 'to-18', name: 'Upgrade to React 18', consumer_impact: 'low', effort: 'medium', target_description: null },
  { id: 'to-19', name: 'Upgrade to React 19', consumer_impact: 'medium', effort: 'high', target_description: null },
] as unknown as ItemResolution[]

function binding(overrides: Partial<TechStackBinding> = {}): TechStackBinding {
  return {
    item_id: ITEM.id, tech_stack_id: 'npm', detection: { match: { all: [{ id: 'v', signal: { name: 'REACT_VERSION' } }] } },
    engine_guidance: null, state: 'not_ready',
    state_reason: { blocking_signals: [{ signal: 'REACT_VERSION', reason_code: 'extractor_not_implemented', expected_extractor: 'NpmProjectExtractor' }] },
    status: 'active', deleted_at: null, deleted_by: null, edit_version: 2,
    variants: [{
      resolution_id: 'to-18', tech_stack_id: 'npm', item_id: ITEM.id, is_default: true, target_description: 'React 18',
      engine_guidance: null, effort: null, consumer_impact: null, linux_compatible: true,
      container_ready: true, status: 'active', deleted_at: null, deleted_by: null,
    }],
    signal_support: [{ signal_name: 'REACT_VERSION', tech_stack_id: 'npm', extractor_name: 'NpmProjectExtractor',
      state: 'not_ready', state_reason: null, introduced_in_version: '1.0.0' }],
    ...overrides,
  }
}

// What ItemDetail does around these parts: the stacks are read once, a dropdown at the top chooses one (it is not drawn
// while there is no choice), and the binding and the stack's resolutions follow the choice.
function Harness({ isMaster, isAdmin }: { isMaster: boolean; isAdmin: boolean }) {
  const view = useItemStacks(ITEM.id, isMaster, 0)
  const stackId = view.options.find((o) => o.id !== 'dotnet')?.id ?? 'dotnet'
  return (
    <>
      {showsStackChoice(view.options) && (
        <select aria-label="Tech stack" value={stackId} onChange={() => {}}>
          {view.options.map((o) => <option key={o.id} value={o.id}>{o.label}</option>)}
        </select>
      )}
      <TechStackSection item={ITEM} stackId={stackId} view={view} isMaster={isMaster} isAdmin={isAdmin} onChanged={() => {}} />
      {stackId !== 'dotnet' && (
        <StackResolutions item={ITEM} stackId={stackId} view={view} resolutions={RESOLUTIONS} canEdit={isMaster && isAdmin}
          onChanged={() => {}} />
      )}
    </>
  )
}

async function renderSection(options: { isAdmin?: boolean; isMaster?: boolean } = {}) {
  const view = render(
    <ToastProvider>
      <Harness isMaster={options.isMaster ?? true} isAdmin={options.isAdmin ?? true} />
    </ToastProvider>,
  )
  await act(async () => {})
  return view
}

describe('TechStackSection', () => {
  beforeEach(() => {
    Object.values(api).forEach((fn) => fn.mockReset())
    api.listTechStacks.mockResolvedValue(STACKS)
    api.listItemTechStacks.mockResolvedValue([])
  })
  afterEach(cleanup)

  it('shows nothing while only .NET is in use', async () => {
    api.listTechStacks.mockResolvedValue([STACKS[0], { ...STACKS[1], enabled: false }])
    const { container } = await renderSection()
    expect(container.querySelector('section')).toBeNull()
  })

  it('never offers a React binding on a .NET item: the item covers .NET alone, with no choice of stack', async () => {
    const { container } = await renderSection()
    expect(screen.queryByRole('option', { name: /React/ })).toBeNull()
    expect(screen.queryByRole('combobox', { name: 'Tech stack' })).toBeNull()
    expect(container.querySelector('section')).toBeNull()
  })

  it('shows a developer nothing to add for a stack the item does not cover', async () => {
    const { container } = await renderSection({ isAdmin: false })
    expect(container.querySelector('section')).toBeNull()
  })

  it('shows only the selected stack: its readiness, why it is blocked, and its resolutions', async () => {
    api.listItemTechStacks.mockResolvedValue([binding()])
    await renderSection()
    // The binding's badge and its one signal-support row's.
    expect(screen.getAllByText('NOT READY', { selector: 'span' })).toHaveLength(2)
    expect(screen.getByText(/NpmProjectExtractor\) is not implemented yet/)).toBeTruthy()
    expect(screen.getByText('DEFAULT')).toBeTruthy()  // to-18 has a React variant and is its default
    expect(screen.getByText(/No variant for React \/ npm: this resolution is not offered for it/)).toBeTruthy()  // to-19
    expect(screen.queryByText(/Applies to/)).toBeNull()
  })

  it('lets a developer read the binding but not change it', async () => {
    api.listItemTechStacks.mockResolvedValue([binding()])
    await renderSection({ isAdmin: false })
    expect(screen.getByText('DEFAULT')).toBeTruthy()
    expect(screen.queryByRole('button', { name: 'Edit binding' })).toBeNull()
    expect(screen.queryByRole('button', { name: 'Add variant' })).toBeNull()
  })

  it('is read-only in an engagement view', async () => {
    api.listItemTechStacks.mockResolvedValue([binding()])
    await renderSection({ isMaster: false })
    expect(screen.getByText('DEFAULT')).toBeTruthy()
    expect(screen.queryByRole('button', { name: 'Edit binding' })).toBeNull()
  })

  it('saves an edited binding against the version it loaded', async () => {
    api.listItemTechStacks.mockResolvedValue([binding()])
    api.putItemTechStack.mockResolvedValue({ binding: binding(), warnings: [] })
    await renderSection()
    fireEvent.click(screen.getByRole('button', { name: 'Edit binding' }))
    fireEvent.change(screen.getByLabelText('Detection'), {
      target: { value: '{"match": {"all": [{"id": "x", "signal": {"name": "REACT_CRA_SCRIPTS"}}]}}' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Save binding' }))
    await act(async () => {})
    expect(api.putItemTechStack).toHaveBeenCalledWith(
      ITEM.id, 'npm', { detection: { match: { all: [{ id: 'x', signal: { name: 'REACT_CRA_SCRIPTS' } }] } }, engine_guidance: null }, 2)
  })

  it('does not save a detection that is not JSON', async () => {
    api.listItemTechStacks.mockResolvedValue([binding()])
    await renderSection()
    fireEvent.click(screen.getByRole('button', { name: 'Edit binding' }))
    fireEvent.change(screen.getByLabelText('Detection'), { target: { value: '{ not json' } })
    fireEvent.click(screen.getByRole('button', { name: 'Save binding' }))
    await act(async () => {})
    expect(screen.getByText('The detection is not valid JSON.')).toBeTruthy()
    expect(api.putItemTechStack).not.toHaveBeenCalled()
  })

  it('adds a variant for a resolution against the item version', async () => {
    api.listItemTechStacks.mockResolvedValue([binding()])
    api.putResolutionVariant.mockResolvedValue({})
    await renderSection()
    fireEvent.click(screen.getByRole('button', { name: 'Add variant' }))
    fireEvent.change(screen.getByLabelText('Target'), { target: { value: 'React 19' } })
    fireEvent.click(screen.getByRole('button', { name: 'Save variant' }))
    await act(async () => {})
    expect(api.putResolutionVariant).toHaveBeenCalledWith(
      ITEM.id, 'npm', 'to-19', { is_default: false, target_description: 'React 19', engine_guidance: null }, 4)
  })

  it('shows a soft-deleted variant as deleted, and lets an admin restore it', async () => {
    const deleted = binding()
    deleted.variants = [{ ...deleted.variants[0], deleted_at: '2026-12-02T00:00:00Z' }]
    api.listItemTechStacks.mockResolvedValue([deleted])
    api.restoreResolutionVariant.mockResolvedValue({})
    await renderSection()
    expect(screen.getByText(/Its React \/ npm variant is soft-deleted/)).toBeTruthy()
    expect(screen.queryByText('DEFAULT')).toBeNull()
    fireEvent.click(screen.getByRole('button', { name: 'Restore' }))
    await act(async () => {})
    expect(api.restoreResolutionVariant).toHaveBeenCalledWith(ITEM.id, 'npm', 'to-18')
  })

  it('offers a developer no restore of a soft-deleted variant', async () => {
    const deleted = binding()
    deleted.variants = [{ ...deleted.variants[0], deleted_at: '2026-12-02T00:00:00Z' }]
    api.listItemTechStacks.mockResolvedValue([deleted])
    await renderSection({ isAdmin: false })
    expect(screen.getByText(/Its React \/ npm variant is soft-deleted/)).toBeTruthy()
    expect(screen.queryByRole('button', { name: 'Restore' })).toBeNull()
  })

  it('shows a deleted binding as deleted and offers a restore', async () => {
    api.listItemTechStacks.mockResolvedValue([binding({ deleted_at: '2026-12-02T00:00:00Z' })])
    await renderSection()
    expect(screen.getByText(/soft-deleted and hidden everywhere/)).toBeTruthy()
    expect(within(screen.getByLabelText('Tech stack')).getByRole('option', { name: 'React / npm (deleted)' })).toBeTruthy()
    expect(screen.getByRole('button', { name: 'Restore' })).toBeTruthy()
  })
})
