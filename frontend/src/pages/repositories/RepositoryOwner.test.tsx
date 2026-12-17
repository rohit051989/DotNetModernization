// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'

// A repository's owners (app.repositories.owners): an admin adds and removes them, version-checked.
const server = vi.hoisted(() => ({ add: vi.fn(), remove: vi.fn() }))
vi.mock('../../api/users', () => ({
  listUsers: () => Promise.resolve([
    { id: 'u1', name: 'Alice', role: 'developer', active: true },
    { id: 'u2', name: 'Bob', role: 'developer', active: true },
  ]),
  addOwner: (...args: unknown[]) => server.add(...args),
  removeOwner: (...args: unknown[]) => server.remove(...args),
}))

import { ToastProvider } from '../../components/Toast'
import type { RepositorySummary } from '../../types/repositories'
import { RepositoryOwner } from './RepositoryOwner'

afterEach(cleanup)

const alice = { user_id: 'u1', name: 'Alice', login: 'alice', added_by: null, added_on: null, added_at: '2026-12-01T00:00:00Z' }

async function show(owners: (typeof alice)[], onChanged = () => {}) {
  const repo = { id: 'r', owners, owners_version: 3 } as unknown as RepositorySummary
  await act(async () => {
    render(
      <ToastProvider>
        <RepositoryOwner repo={repo} onChanged={onChanged} />
      </ToastProvider>,
    )
  })
}

describe('RepositoryOwner', () => {
  it('lists every owner, and an admin adds one not yet an owner, with the list version', async () => {
    server.add.mockResolvedValue({ note: 'Bob added as an owner.' })
    const changed = vi.fn()
    await show([alice], changed)
    expect(screen.getByText('Owner: Alice')).toBeTruthy()
    await act(async () => {
      fireEvent.click(screen.getByRole('button', { name: 'Add owner' }))
    })
    const picker = screen.getByLabelText('Add an owner') as HTMLSelectElement
    expect([...picker.options].map((o) => o.textContent)).toEqual(['Choose someone…', 'Bob (developer)'])   // not Alice again
    await act(async () => {
      fireEvent.change(picker, { target: { value: 'u2' } })
    })
    expect(server.add).toHaveBeenCalledWith('r', 'u2', 3)
    expect(changed).toHaveBeenCalled()
  })

  it('removing the last owner asks first, saying the repository becomes read-only', async () => {
    server.remove.mockResolvedValue({ note: 'Alice removed as an owner; it has no owner now: read-only until an admin adds one.' })
    await show([alice])
    await act(async () => {
      fireEvent.click(screen.getByRole('button', { name: 'Remove Alice as an owner' }))
    })
    expect(server.remove).not.toHaveBeenCalled()
    expect(screen.getByText(/Their conversions stay theirs/).textContent).toContain('This is its last owner: the repository becomes read-only')
    await act(async () => {
      fireEvent.click(screen.getByRole('button', { name: 'Remove owner' }))
    })
    expect(server.remove).toHaveBeenCalledWith('r', 'u1', 3)
  })

  it('a repository with no owner says it is read-only', async () => {
    await show([])
    expect(screen.getByText('No owner: read-only')).toBeTruthy()
  })
})
