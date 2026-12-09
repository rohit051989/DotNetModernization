import { fireEvent, render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import type { StepExecution } from '../../types/workflow'
import { StepTimeline } from './StepTimeline'

function step(name: string, over: Partial<StepExecution> = {}): StepExecution {
  return {
    step_execution_id: name, job_execution_id: 'j', step_name: name, lifecycle_step_no: null, display_name: name,
    owner_code: 'platform', step_version: '1', adapter_type: 'python', implementation_status: 'implemented', sequence: 1,
    partition_key: null, attempt: 1, batch_status: 'COMPLETED', exit_status: 'COMPLETED', exit_message: null,
    skip_reason: null, metrics: { read_count: 0, write_count: 0, skip_count: 0 } as StepExecution['metrics'],
    started_at: null, ended_at: null, duration_seconds: 1, diagnostics: [], inputs_resolved: [], outputs_produced: [],
    stdout_tail: null, stderr_tail: null, working_dir: null, carried_forward: false, progress: null, progress_at: null,
    ...over,
  }
}

const notApplicable = { batch_status: 'COMPLETED', exit_status: 'SKIPPED', skip_reason: 'CONDITION_FALSE' } as const

function renderTimeline(steps: StepExecution[]) {
  render(<StepTimeline steps={steps} artifactsById={{}} localPath={null} onViewArtifact={() => undefined} />)
}

describe('StepTimeline', () => {
  it('hides the steps that do not apply to the repository and says how many, with a way to show them', () => {
    renderTimeline([step('solution-discovery'), step('entry-point-inventory', notApplicable), step('impact-analysis', notApplicable)])

    expect(screen.getByText('solution-discovery')).toBeTruthy()
    expect(screen.queryByText('entry-point-inventory')).toBeNull()
    expect(screen.queryByText('impact-analysis')).toBeNull()
    expect(screen.getByText(/2 steps do not apply to this repository and are hidden/)).toBeTruthy()

    fireEvent.click(screen.getByRole('button', { name: 'Show them' }))
    expect(screen.getByText('entry-point-inventory')).toBeTruthy()
    expect(screen.getByText('impact-analysis')).toBeTruthy()
  })

  it('still lists a step skipped for another reason, and shows no note when every step applies', () => {
    renderTimeline([step('a'), step('b', { batch_status: 'COMPLETED', exit_status: 'SKIPPED', skip_reason: 'POLICY_DISABLED_GLOBAL' })])

    expect(screen.getByText('b')).toBeTruthy()
    expect(screen.queryByText(/hidden/)).toBeNull()
  })
})
