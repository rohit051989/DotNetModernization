import { act, cleanup, fireEvent, render, screen, within } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { RepositorySummary } from '../../types/repositories'
import { RepositoryList } from './RepositoryList'

const api = vi.hoisted(() => ({ listRepositories: vi.fn() }))
vi.mock('../../api/repositories', () => ({ listRepositories: api.listRepositories }))
vi.mock('../../api/dashboard', () => ({ getDashboardRepositories: () => Promise.resolve([]) }))
vi.mock('../../api/deletion', () => ({ deleteEngagementHard: vi.fn(), getEngagementDeletionPlan: vi.fn() }))
vi.mock('../../auth/AuthContext', () => ({ useIsAdmin: () => true, ADMIN_ONLY: 'Admins only' }))

function repo(name: string, techStacks?: string[] | null): RepositorySummary {
  return {
    id: name, engagement_id: 'e1', name, root_folder_name: name, slug: name, source_type: 'local_path', provider: null,
    tech_stacks: techStacks, criticality: 'medium', retirement_status: 'active', ingest_status: 'scanned',
    clone_url_verification: 'not_applicable', size_bytes: 1024, last_scanned_at: null,
  } as unknown as RepositorySummary
}

async function renderList() {
  render(
    <RepositoryList
      engagementId="e1" engagementName="Client A" visible selectedRepositoryId={null} onSelectRepository={() => {}}
      onNavigateToExecution={() => {}} refreshToken={0} onChanged={() => {}} onEngagementDeleted={() => {}}
    />,
  )
  await act(async () => {})
}

describe('RepositoryList tech stacks', () => {
  beforeEach(() => api.listRepositories.mockReset())
  afterEach(cleanup)

  it('shows nothing about tech stacks while every repository is .NET', async () => {
    api.listRepositories.mockResolvedValue([repo('orders'), repo('billing', ['dotnet'])])
    await renderList()
    expect(screen.getAllByText('orders').length).toBeGreaterThan(0)  // its name and its folder, which are alike here
    expect(within(screen.getByRole('table')).queryByText('React / npm')).toBeNull()
    expect(screen.queryByLabelText('Tech stack')).toBeNull()
  })

  it('labels a React repository and offers the tech stack filter', async () => {
    api.listRepositories.mockResolvedValue([repo('orders'), repo('shop-web', ['npm'])])
    await renderList()
    expect(within(screen.getByRole('table')).getByText('React / npm')).toBeTruthy()
    expect(screen.getByLabelText('Tech stack')).toBeTruthy()
  })

  it('asks the backend for the chosen tech stack', async () => {
    api.listRepositories.mockResolvedValue([repo('shop-web', ['npm'])])
    await renderList()
    fireEvent.change(screen.getByLabelText('Tech stack'), { target: { value: 'npm' } })
    await act(async () => {})
    expect(api.listRepositories).toHaveBeenLastCalledWith('e1', expect.objectContaining({ techStack: 'npm' }))
  })

  it('labels every stack of a mixed repository', async () => {
    api.listRepositories.mockResolvedValue([repo('portal', ['dotnet', 'npm'])])
    await renderList()
    const table = within(screen.getByRole('table'))
    expect(table.getByText('.NET')).toBeTruthy()
    expect(table.getByText('React / npm')).toBeTruthy()
  })
})
