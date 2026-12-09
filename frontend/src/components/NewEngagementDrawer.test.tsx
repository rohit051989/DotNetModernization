import { act, cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { TechStack } from '../types/items'
import { NewEngagementDrawer } from './NewEngagementDrawer'

const api = vi.hoisted(() => ({ createEngagement: vi.fn(), listTechStacks: vi.fn() }))
vi.mock('../api/catalog', () => ({ createEngagement: api.createEngagement }))
vi.mock('../api/items', () => ({ listTechStacks: api.listTechStacks }))

const DOTNET: TechStack = { id: 'dotnet', display_name: '.NET', status: 'active', enabled: true, runtime: null }
const NPM: TechStack = { id: 'npm', display_name: 'React / npm', status: 'planned', enabled: true, runtime: 'node' }


describe('NewEngagementDrawer target runtimes', () => {
  beforeEach(() => {
    api.createEngagement.mockReset()
    api.listTechStacks.mockReset()
    api.createEngagement.mockResolvedValue({ id: 'client-a' })
  })
  afterEach(cleanup)

  it('has no runtime field while only .NET is in use', async () => {
    api.listTechStacks.mockResolvedValue([DOTNET, { ...NPM, enabled: false }])
    render(<NewEngagementDrawer onClose={() => {}} onCreated={() => {}} />)
    await act(async () => {})
    expect(screen.queryByLabelText(/target node version/i)).toBeNull()
  })

  it('offers an optional target version for a switched-on stack with a runtime', async () => {
    api.listTechStacks.mockResolvedValue([DOTNET, NPM])
    render(<NewEngagementDrawer onClose={() => {}} onCreated={() => {}} />)
    await act(async () => {})
    expect(screen.getByLabelText('React / npm target node version')).toBeTruthy()
  })

  it('sends the version it was given and leaves the field out when blank', async () => {
    api.listTechStacks.mockResolvedValue([DOTNET, NPM])
    const { container } = render(<NewEngagementDrawer onClose={() => {}} onCreated={() => {}} />)
    await act(async () => {})
    const [name] = Array.from(container.querySelectorAll('input'))
    fireEvent.change(name, { target: { value: 'Client A' } })
    const form = container.querySelector('form') as HTMLFormElement

    fireEvent.submit(form)
    await act(async () => {})
    expect(api.createEngagement.mock.calls[0][0]).not.toHaveProperty('target_runtimes')

    fireEvent.change(screen.getByLabelText('React / npm target node version'), { target: { value: ' 22 ' } })
    fireEvent.submit(form)
    await act(async () => {})
    expect(api.createEngagement.mock.calls[1][0].target_runtimes).toEqual({ node: '22' })
  })
})
