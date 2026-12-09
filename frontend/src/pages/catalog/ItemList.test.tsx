import { act, cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { CatalogItem, TechStack } from '../../types/items'
import { ItemList } from './ItemList'

const api = vi.hoisted(() => ({ listCatalogItems: vi.fn(), listItemDecisions: vi.fn(), listTechStacks: vi.fn() }))
vi.mock('../../api/items', () => api)
vi.mock('../../auth/AuthContext', () => ({ useIsAdmin: () => false }))
vi.mock('./ItemForm', () => ({ ItemForm: () => null }))
vi.mock('./CatalogExportPanel', () => ({ CatalogExportPanel: () => null }))

const STACKS: TechStack[] = [
  { id: 'dotnet', display_name: '.NET', status: 'active', enabled: true },
  { id: 'npm', display_name: 'React / npm', status: 'planned', enabled: true },
]

function item(id: string, techStacks?: string[]): CatalogItem {
  return {
    id, name: `Item ${id}`, description: null, scope: 'application', category: 'framework', detection: { match: {} },
    excluded_roles: [], state: 'ready', state_reason: null, version: 1, edit_version: 1, owner_team: null, status: 'active',
    tech_stacks: techStacks, deleted_at: null, deleted_by: null, created_at: '', updated_at: '',
  } as unknown as CatalogItem
}

async function renderList() {
  render(<ItemList engagementId={null} selectedItemId="x" onSelectItem={() => {}} refreshToken={0} />)
  await act(async () => {})
}

describe('ItemList tech stacks', () => {
  beforeEach(() => {
    Object.values(api).forEach((fn) => fn.mockReset())
    api.listTechStacks.mockResolvedValue(STACKS)
    api.listItemDecisions.mockResolvedValue([])
  })
  afterEach(cleanup)

  it('shows nothing about tech stacks while no item is bound to one', async () => {
    api.listCatalogItems.mockResolvedValue([item('a'), item('b', [])])
    await renderList()
    expect(screen.getByText('Item a')).toBeTruthy()
    expect(screen.queryByLabelText('Tech stack')).toBeNull()
    expect(screen.queryByText('React / npm')).toBeNull()
  })

  it('labels a bound item and offers the filter', async () => {
    api.listCatalogItems.mockResolvedValue([item('a'), item('react-x', ['npm'])])
    await renderList()
    expect(screen.getAllByText('React / npm').length).toBeGreaterThan(0)
    expect(screen.getByLabelText('Tech stack')).toBeTruthy()
  })

  it('filters to the chosen stack, and .NET includes an item with no binding', async () => {
    api.listCatalogItems.mockResolvedValue([item('legacy'), item('react-x', ['npm'])])
    await renderList()
    fireEvent.change(screen.getByLabelText('Tech stack'), { target: { value: 'npm' } })
    expect(screen.queryByText('Item legacy')).toBeNull()
    expect(screen.getByText('Item react-x')).toBeTruthy()
    fireEvent.change(screen.getByLabelText('Tech stack'), { target: { value: 'dotnet' } })
    expect(screen.getByText('Item legacy')).toBeTruthy()
    expect(screen.queryByText('Item react-x')).toBeNull()
  })

  it('shows nothing about a stack that is not switched on', async () => {
    api.listTechStacks.mockResolvedValue([STACKS[0], { ...STACKS[1], enabled: false }])
    api.listCatalogItems.mockResolvedValue([item('react-x', ['npm'])])
    await renderList()
    expect(screen.queryByLabelText('Tech stack')).toBeNull()
  })
})
