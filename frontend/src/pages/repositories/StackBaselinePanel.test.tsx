import { act, cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { StackBaselinePanel } from './StackBaselinePanel'

const api = vi.hoisted(() => ({ start: vi.fn(), toast: vi.fn() }))
vi.mock('../../api/toolchain', () => ({ startBaselineVerification: api.start }))
vi.mock('../../components/Toast', () => ({ useToast: () => ({ showToast: api.toast }) }))
vi.mock('../../api/results', () => ({
  baselineProjects: () => async () => ({
    total: 1, matching: 1, offset: 0,
    items: [{
      path: 'web/package.json', status: 'failed', testRunner: 'jest', tests: { passed: 1, failed: 2, skipped: 0, total: 3 },
      steps: [{ step: 'test', skipped: false, exitCode: 1, seconds: 4.2, timedOut: false, outputTail: 'boom' }],
    }],
  }),
}))

describe('StackBaselinePanel', () => {
  afterEach(() => { cleanup(); api.start.mockReset(); api.toast.mockReset() })

  it('says not run yet before a result exists, and starts a run without install scripts', async () => {
    api.start.mockResolvedValue({ job_execution_id: 'j1' })
    const started = vi.fn()
    render(<StackBaselinePanel repositoryId="r1" stack="npm" label="React / npm" artifactId={null} summary={null} onStarted={started} />)
    expect(screen.getByText('Not run yet.')).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: 'Build and test' }))
    await act(async () => {})
    expect(api.start).toHaveBeenCalledWith('r1', 'npm', false)
    expect(started).toHaveBeenCalled()
  })

  it('shows the totals and each project with its output', async () => {
    const summary = { summary: { projects: 1, passed: 0, failed: 1, blocked: 0, tests: { passed: 1, failed: 2 } } }
    render(<StackBaselinePanel repositoryId="r1" stack="npm" label="React / npm" artifactId="a1" summary={summary} onStarted={() => {}} />)
    await act(async () => {})
    expect(screen.getByText(/1 projects: 0 passed, 1 failed/)).toBeTruthy()
    expect(screen.getByText('web/package.json')).toBeTruthy()
    expect(screen.getByText('boom')).toBeTruthy()
  })
})
