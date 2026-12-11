import { act, cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import type { ConversionEntry, ConversionExtension } from '../../types/conversion'
import { ExtensionsSection } from './ExtensionsSection'

const api = vi.hoisted(() => ({ checkConversionExtension: vi.fn() }))
vi.mock('../../api/conversion', () => ({ checkConversionExtension: api.checkConversionExtension }))

afterEach(() => {
  cleanup()
  vi.clearAllMocks()
})

function entry(extensions?: ConversionExtension[]): ConversionEntry {
  return {
    number: 2, branch: 'conversion/2', state: 'prepared', baseline: 'e89bc6a1', baseline_from: null, scanned_at: null,
    head: null, commits_beyond_inputs: 0, uncommitted: [], worktree: 'D:/runs/wt', prepared_at: null,
    runbook_path: 'D:/runs/RUNBOOK.md', runbook: null, opening_message: null, package_step: {}, left_for_agent: {},
    verify_refusal: null, verification: null, verifying: false, plan: null, superseded_plans: [],
    stages: [], current_stage: 'review', stage_runbooks: {}, extensions,
  }
}

const EXTENSION: ConversionExtension = {
  id: 'sample-ext', name: 'Sample path', prepared: true, needsDecision: ['WI-05-applying-x'], runbook: 'SAMPLE RUNBOOK',
  check: {
    at: '2026-12-11T10:00:00+00:00', passed: false, goals: [{ file: 'g1', directory: 'd1', tasks: 3, checked: true }],
    problems: ['WI-03 is in no task: goal 1 is missing its task'],
    answers: [{ workItem: 'WI-05', change: 'Undecided thing', answer: 'Use the adapter (Pat Example)', how: 'unresolved' }],
  },
}

describe('an installation-specific extension’s path', () => {
  it('shows nothing on an installation without an extension', () => {
    const { container } = render(<ExtensionsSection repositoryId="r" entry={entry()} refusal={null} onChanged={() => {}} />)
    expect(container.textContent).toBe('')
  })

  it('offers its runbook whatever the stage, with its problems and the answers read back', () => {
    render(<ExtensionsSection repositoryId="r" entry={entry([EXTENSION])} refusal={null} onChanged={() => {}} />)
    expect(screen.getByText('SAMPLE RUNBOOK')).toBeTruthy()
    expect(screen.getByTestId('extension-check').textContent).toContain('Check found 1 problem(s)')
    expect(screen.getByTestId('extension-check').textContent).toContain('WI-03 is in no task')
    expect(screen.getByTestId('extension-answers').textContent).toContain('WI-05 Undecided thing: Use the adapter (Pat Example)')
    expect(screen.getByText(/Needs a design decision/).textContent).toContain('WI-05-applying-x')
  })

  it('Check result asks the platform to check again, then reloads', async () => {
    api.checkConversionExtension.mockResolvedValue({ passed: true, problems: [], answers: [], goals: [] })
    const onChanged = vi.fn()
    render(<ExtensionsSection repositoryId="r" entry={entry([EXTENSION])} refusal={null} onChanged={onChanged} />)
    await act(async () => { fireEvent.click(screen.getByText('Check result')) })
    expect(api.checkConversionExtension).toHaveBeenCalledWith('r', 2, 'sample-ext')
    expect(onChanged).toHaveBeenCalled()
  })

  it('says why it was not prepared', () => {
    render(<ExtensionsSection repositoryId="r" refusal={null} onChanged={() => {}}
      entry={entry([{ id: 'sample-ext', name: 'Sample path', prepared: false, notPrepared: 'the repository already has x', runbook: 'R' }])} />)
    expect(screen.getByTestId('extension-not-prepared').textContent).toBe('Not prepared for Sample path: the repository already has x.')
    expect(screen.queryByText('Check result')).toBeNull()
  })
})
