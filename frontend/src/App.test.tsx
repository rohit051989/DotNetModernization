import { act, cleanup, fireEvent, render, screen } from '@testing-library/react'
import type { ReactNode } from 'react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import App from './App'
import { listPage, resetListPage } from './listSettings'

const mocks = vi.hoisted(() => ({
  imports: { catalog: 0, repositories: 0, dashboard: 0, workflow: 0 },
  getExecution: vi.fn(),
  getRepository: vi.fn(),
  getHealth: vi.fn(),
}))

vi.mock('./auth/AuthContext', () => ({
  AuthProvider: ({ children }: { children: ReactNode }) => children,
  useAuth: () => ({ me: { id: 'user' }, setMe: vi.fn() }),
}))
vi.mock('./components/Toast', () => ({ ToastProvider: ({ children }: { children: ReactNode }) => children }))
vi.mock('./components/AppShell', () => ({
  AppShell: ({ children, onSelectTab }: { children: ReactNode; onSelectTab: (tab: string) => void }) => (
    <div>
      <button onClick={() => onSelectTab('catalog')}>Catalog tab</button>
      <button onClick={() => onSelectTab('dashboard')}>Dashboard tab</button>
      <button onClick={() => onSelectTab('repositories')}>Repositories tab</button>
      <button onClick={() => onSelectTab('users')}>Users tab</button>
      {children}
    </div>
  ),
}))
vi.mock('./api/catalog', () => ({
  listEngagements: () => Promise.resolve([{ id: 'engagement', client_name: 'Client A' }]),
  getHealth: mocks.getHealth,
}))
vi.mock('./api/workflow', () => ({ getExecution: mocks.getExecution }))
vi.mock('./api/repositories', () => ({ getRepository: mocks.getRepository }))
vi.mock('./pages/CatalogPage', () => {
  mocks.imports.catalog += 1
  return { CatalogPage: () => <div>Catalog page</div> }
})
vi.mock('./pages/RepositoriesPage', () => {
  mocks.imports.repositories += 1
  return { RepositoriesPage: () => <div>Repositories page</div> }
})
vi.mock('./pages/DashboardPage', () => {
  mocks.imports.dashboard += 1
  return { DashboardPage: () => <div>Dashboard page</div> }
})
vi.mock('./pages/WorkflowPage', () => {
  mocks.imports.workflow += 1
  return { WorkflowPage: () => <div>Workflow page</div> }
})
vi.mock('./pages/admin/UsersPage', () => {
  throw new Error('page download failed')
})

beforeEach(() => {
  mocks.getHealth.mockReset().mockResolvedValue({ status: 'ok', database: 'connected', version: 'test', list_page_size: 10 })
})

afterEach(() => {
  cleanup()
  resetListPage()
  window.sessionStorage.clear()
  window.history.replaceState({}, '', '/')
  mocks.getExecution.mockReset()
  mocks.getRepository.mockReset()
  vi.restoreAllMocks()
})

describe('on-demand pages', () => {
  it('resolves a deep-linked execution before loading its page, without loading the catalog', async () => {
    let resolve!: (value: object) => void
    mocks.getExecution.mockReturnValue(new Promise((done) => { resolve = done }))
    window.history.replaceState({}, '', '/workflow/executions/run-1')
    render(<App />)
    expect(screen.getByRole('status').textContent).toContain('Loading')
    expect(mocks.imports.catalog).toBe(0)
    expect(mocks.imports.workflow).toBe(0)
    await act(async () => { resolve({ parameters: { engagement_id: 'engagement' } }) })
    expect(await screen.findByText('Workflow page')).toBeTruthy()
    expect(mocks.imports.catalog).toBe(0)
    expect(mocks.imports.workflow).toBe(1)
  })

  it('resolves a deep-linked repository before loading its page', async () => {
    let resolve!: (value: object) => void
    mocks.getRepository.mockReturnValue(new Promise((done) => { resolve = done }))
    window.history.replaceState({}, '', '/repositories/repo-1')
    render(<App />)
    expect(screen.getByRole('status').textContent).toContain('Loading')
    expect(mocks.imports.catalog).toBe(0)
    expect(mocks.imports.repositories).toBe(0)
    await act(async () => { resolve({ engagement_id: 'engagement' }) })
    expect(await screen.findByText('Repositories page')).toBeTruthy()
    expect(mocks.imports.catalog).toBe(0)
  })

  it('still opens the workflow not-found view when an execution cannot be resolved', async () => {
    mocks.getExecution.mockRejectedValue(new Error('not found'))
    window.history.replaceState({}, '', '/workflow/executions/missing')
    render(<App />)
    expect(await screen.findByText('Workflow page')).toBeTruthy()
    expect(window.location.pathname).toBe('/workflow/executions/missing')
  })

  it('returns to the catalog when a repository deep link cannot be resolved', async () => {
    mocks.getRepository.mockRejectedValue(new Error('not found'))
    window.history.replaceState({}, '', '/repositories/missing')
    render(<App />)
    expect(await screen.findByText('Catalog page')).toBeTruthy()
    expect(window.location.pathname).toBe('/')
  })

  it('loads other pages when selected and reports a failed page load', async () => {
    window.sessionStorage.setItem('platform:view', JSON.stringify({ engagementId: 'engagement', tab: 'catalog' }))
    render(<App />)
    expect(await screen.findByText('Catalog page')).toBeTruthy()
    expect(mocks.imports.dashboard).toBe(0)
    fireEvent.click(screen.getByRole('button', { name: 'Dashboard tab' }))
    expect(await screen.findByText('Dashboard page')).toBeTruthy()
    expect(mocks.imports.dashboard).toBe(1)
    vi.spyOn(console, 'error').mockImplementation(() => {})
    fireEvent.click(screen.getByRole('button', { name: 'Users tab' }))
    expect((await screen.findByRole('alert')).textContent).toContain('Could not load this page')
    fireEvent.click(screen.getByRole('button', { name: 'Catalog tab' }))
    expect(await screen.findByText('Catalog page')).toBeTruthy()
  })
})

describe('the page size of lists', () => {
  it('is read from the backend before the first page is drawn', async () => {
    mocks.getHealth.mockResolvedValue({ status: 'ok', database: 'connected', version: 'test', list_page_size: 7 })
    window.sessionStorage.setItem('platform:view', JSON.stringify({ engagementId: 'engagement', tab: 'catalog' }))
    render(<App />)
    expect(screen.getByRole('status').textContent).toContain('Loading')
    expect(await screen.findByText('Catalog page')).toBeTruthy()
    expect(listPage()).toBe(7)
  })

  it('stays at the default of 10 when the backend does not report it', async () => {
    mocks.getHealth.mockResolvedValue({ status: 'ok', database: 'connected', version: 'old' })
    window.sessionStorage.setItem('platform:view', JSON.stringify({ engagementId: 'engagement', tab: 'catalog' }))
    render(<App />)
    expect(await screen.findByText('Catalog page')).toBeTruthy()
    expect(listPage()).toBe(10)
  })

  it('stays at the default of 10, and still opens the app, when the backend cannot be asked', async () => {
    mocks.getHealth.mockRejectedValue(new Error('unreachable'))
    window.sessionStorage.setItem('platform:view', JSON.stringify({ engagementId: 'engagement', tab: 'catalog' }))
    render(<App />)
    expect(await screen.findByText('Catalog page')).toBeTruthy()
    expect(listPage()).toBe(10)
  })
})
