import { act, cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { StackPackagesView } from './StackPackagesView'

const calls = vi.hoisted(() => ({ needsChange: [] as Array<boolean | undefined> }))
vi.mock('../../api/results', () => ({
  stackPackagesPage: (_repo: string, _stack: string, needsChange?: boolean) => {
    calls.needsChange.push(needsChange)
    return async () => ({
      total: 1, matching: 1, offset: 0,
      items: [{
        project: 'web/package.json', package_id: 'enzyme', current_version: '3.11.0', recommended_version: null,
        outcome: 'unknown', outcome_reason: 'registry unreachable', deprecated: true,
        deprecation_replacement: '@testing-library/react', latest_public_version: null, feed_name: null,
      }],
    })
  },
}))

describe('StackPackagesView', () => {
  afterEach(cleanup)

  it('lists packages needing a change first and can widen to all', async () => {
    render(<StackPackagesView repositoryId="r1" stack="npm" label="React / npm" refreshToken={0} />)
    await act(async () => {})
    expect(screen.getByText('enzyme')).toBeTruthy()
    expect(screen.getByText(/use @testing-library\/react/)).toBeTruthy()
    expect(calls.needsChange[0]).toBe(true)
    fireEvent.click(screen.getByRole('checkbox'))
    await act(async () => {})
    expect(calls.needsChange.at(-1)).toBeUndefined()
  })
})
