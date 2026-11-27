import { act, cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import type { ConversionEntry, ConversionStage } from '../../types/conversion'
import { StagesSection } from './StagesSection'

const api = vi.hoisted(() => ({ checkConversionStages: vi.fn(), skipConversionStage: vi.fn() }))
vi.mock('../../api/conversion', () => ({
  checkConversionStages: api.checkConversionStages,
  skipConversionStage: api.skipConversionStage,
}))

afterEach(() => {
  cleanup()
  vi.clearAllMocks()
})

function stage(name: ConversionStage['stage'], status: ConversionStage['status'], extra: Partial<ConversionStage> = {}): ConversionStage {
  const names = { review: 'Review', external: 'External preparation', conversion: 'Conversion' }
  return { stage: name, name: names[name], status, reason: null, details: [], evidence: {}, result: {}, version: 2,
           updatedBy: null, updatedAt: null, ...extra }
}

function entry(stages: ConversionStage[], current: ConversionEntry['current_stage'], runbooks: ConversionEntry['stage_runbooks'] = {}): ConversionEntry {
  return {
    number: 1, branch: 'conversion/1', state: 'prepared', baseline: 'e89bc6a1', baseline_from: null, scanned_at: null,
    head: null, commits_beyond_inputs: 0, uncommitted: [], worktree: 'D:/runs/wt', prepared_at: null,
    runbook_path: 'D:/runs/RUNBOOK.md', runbook: null, opening_message: null, package_step: {}, left_for_agent: {},
    verify_refusal: null, verification: null, verifying: false, plan: null, superseded_plans: [],
    stages, current_stage: current, stage_runbooks: runbooks,
  }
}

describe('the stages before the conversion', () => {
  it('shows each stage and only the current one’s runbook, for the assistant chosen; the conversion’s is held back', () => {
    render(<StagesSection repositoryId="r" viewed="claude-code" refusal={null} onChanged={() => {}}
      entry={entry([stage('review', 'in_progress'), stage('conversion', 'waiting')], 'review',
        { review: { 'github-copilot': 'COPILOT REVIEW', 'claude-code': 'CLAUDE REVIEW' } })} />)
    expect(screen.getByTestId('stage-review-status').textContent).toBe('in progress')
    expect(screen.getByTestId('stage-conversion-status').textContent).toBe('waiting')
    expect(screen.getByText('CLAUDE REVIEW')).toBeTruthy()
    expect(screen.queryByText('COPILOT REVIEW')).toBeNull()
    expect(screen.getByTestId('conversion-runbook-held')).toBeTruthy()
  })

  it('shows a refused stage’s reason and details, and the review’s findings and moves once completed', () => {
    render(<StagesSection repositoryId="r" viewed="github-copilot" refusal={null} onChanged={() => {}}
      entry={entry([
        stage('review', 'completed', { result: {
          reorders: [{ move: 'applying-a', before: 'applying-b', reason: 'why', outcome: 'accepted', rule: null },
                     { move: 'applying-c', after: 'applying-d', reason: 'no', outcome: 'rejected', rule: 'referenced projects first' }],
          findings: [{ summary: 'A finding', evidence: 'src/A.cs line 3', files: ['src/A.cs'] }], applied: true, accepted: 1, rejected: 1 } }),
        stage('external', 'refused', { reason: 'secret check: 1 finding(s) in the output', details: ['notes.md: aws key (line 1)'] }),
        stage('conversion', 'waiting'),
      ], 'external', { external: 'EXTERNAL RUNBOOK' })} />)
    expect(screen.getByTestId('review-findings').textContent).toContain('A finding')
    expect(screen.getByTestId('review-findings').textContent).toContain('src/A.cs line 3')
    expect(screen.getByTestId('review-moves').textContent).toContain('rejected, referenced projects first')
    expect(screen.getByText('secret check: 1 finding(s) in the output')).toBeTruthy()
    expect(screen.getByText('EXTERNAL RUNBOOK')).toBeTruthy()
  })

  it('Check result asks the platform; Skip sends the reason and the version shown', async () => {
    api.checkConversionStages.mockResolvedValue({ stages: [], current_stage: null })
    api.skipConversionStage.mockResolvedValue({ stages: [], current_stage: 'conversion' })
    const changed = vi.fn()
    render(<StagesSection repositoryId="r" viewed="github-copilot" refusal={null} onChanged={changed}
      entry={entry([stage('review', 'waiting'), stage('conversion', 'waiting')], 'review')} />)
    await act(async () => { fireEvent.click(screen.getByText('Check result')) })
    expect(api.checkConversionStages).toHaveBeenCalledWith('r', 1)
    await act(async () => { fireEvent.click(screen.getAllByText('Skip')[0]) })
    fireEvent.change(screen.getByLabelText('Why skip the review stage'), { target: { value: 'a small repository' } })
    await act(async () => { fireEvent.click(screen.getByText('Skip review')) })
    expect(api.skipConversionStage).toHaveBeenCalledWith('r', 1, 'review', 'a small repository', 2)
    expect(changed).toHaveBeenCalledTimes(2)
  })

  it('offers no Check result or Skip to someone who may not act on the repository', () => {
    render(<StagesSection repositoryId="r" viewed="github-copilot" refusal="Only its owner may do this." onChanged={() => {}}
      entry={entry([stage('review', 'waiting'), stage('conversion', 'waiting')], 'review')} />)
    expect((screen.getByText('Check result') as HTMLButtonElement).disabled).toBe(true)
    expect(screen.queryByText('Skip')).toBeNull()
  })
})
