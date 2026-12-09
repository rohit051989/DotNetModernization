import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import type { LlmStatus, LlmSync } from '../../types/paths'

const BASE: LlmStatus = {
  state: 'waiting', waiting: 5, mapped: 0, packId: 'abc123',
  engines: ['github-copilot', 'claude-code'], folder: 'D:\\runs\\e1\\accountsapi\\llm',
  answersFile: 'D:\\runs\\e1\\accountsapi\\llm\\answers.json', answersPresent: false,
  runbooks: { 'github-copilot': '# Copilot runbook\nOpen this folder, and only this folder, in VS Code', 'claude-code': '# Claude Code runbook\ncd "copy" then claude' },
  prompt: 'Follow the skill hardcoded-path-category… Create answers.json', lastImport: null, lastCheck: null, registeredHost: null,
  waitingExecutionId: 'x1',
}

const state = vi.hoisted(() => ({
  status: null as LlmStatus | null,
  sync: null as LlmSync | null,
  prepared: null as LlmStatus | null,
  calls: [] as string[],
}))
vi.mock('../../api/paths', () => ({
  getLlmStatus: async () => state.status,
  syncLlm: async (id: string) => {
    state.calls.push(`sync ${id}`)
    return state.sync
  },
  prepareLlm: async (id: string) => {
    state.calls.push(`prepare ${id}`)
    return state.prepared
  },
}))

import { LlmStepPanel } from './LlmCategoryMapping'

afterEach(() => {
  cleanup()
  state.calls = []
})

describe('LlmStepPanel (the LLM step inside its execution)', () => {
  it('shows the runbook per engine, the prompt to copy and the answers file', async () => {
    state.status = BASE
    render(<LlmStepPanel repositoryId="r1" />)
    const panel = await screen.findByTestId('llm-step-panel')
    expect(panel.textContent).toContain('waiting for answers')
    expect(panel.textContent).toContain('5 waiting · 0 mapped')
    expect(panel.textContent).toContain('# Copilot runbook')
    expect(screen.getByText('Copy prompt')).toBeTruthy()
    expect(panel.textContent).toContain('answers.json')
    fireEvent.click(screen.getByText('Claude Code'))
    expect(panel.textContent).toContain('cd "copy" then claude')
    expect(panel.textContent).not.toContain('# Copilot runbook')
  })

  it('checks for answers and shows what happened: refused with every reason, then imported', async () => {
    state.status = BASE
    state.sync = { result: 'refused', message: 'Not imported:\nanswer 2: category x', status: { ...BASE, state: 'refused',
                   lastCheck: { ok: false, message: 'Not imported:\nanswer 2: category x' } } }
    render(<LlmStepPanel repositoryId="r1" />)
    fireEvent.click(await screen.findByRole('button', { name: 'Check for answers' }))
    expect((await screen.findByTestId('llm-refusal')).textContent).toContain('answer 2: category x')
    expect(screen.getByTestId('llm-step-panel').textContent).toContain('answers refused')
    expect(state.calls).toEqual(['sync r1'])

    state.sync = { result: 'imported', message: 'Imported: 5 FILE_READ', counts: { FILE_READ: 5 },
                   status: { ...BASE, state: 'all-mapped', waiting: 0, mapped: 5, runbooks: {}, prompt: null,
                             lastImport: { engine: 'github-copilot', model: 'gpt-x', at: '2026-12-01T10:00:00Z' } } }
    fireEvent.click(screen.getByRole('button', { name: 'Check for answers' }))
    expect((await screen.findByTestId('llm-check-outcome')).textContent).toBe('Imported: 5 FILE_READ')
    const panel = screen.getByTestId('llm-step-panel')
    expect(panel.textContent).toContain('all mapped')
    expect(panel.textContent).toContain('the workflow continues within a minute')
  })

  it('checking before the agent has written answers says nothing is wrong, and the button is explained', async () => {
    state.status = BASE
    state.sync = { result: 'no-answers', message: 'No answers.json in D:\\runs yet: run the runbook first.', status: BASE }
    render(<LlmStepPanel repositoryId="r1" />)
    expect((await screen.findByTestId('llm-check-help')).textContent).toContain('You do not need to click anything')
    fireEvent.click(screen.getByRole('button', { name: 'Check for answers' }))
    const outcome = await screen.findByTestId('llm-check-outcome')
    expect(outcome.textContent).toContain('No answers yet: nothing is wrong')
    expect(outcome.className).toContain('bg-amber-50')                       // not red: nothing failed
  })

  it('prepares the prompt for paths that wait without one', async () => {
    state.status = { ...BASE, state: 'not-prepared', runbooks: {}, prompt: null }
    state.prepared = { ...BASE }
    render(<LlmStepPanel repositoryId="r1" />)
    fireEvent.click(await screen.findByText('Prepare the prompt'))
    expect(await screen.findByText('Copy prompt')).toBeTruthy()
    expect(state.calls).toEqual(['prepare r1'])
  })

  it('says when no engine is allowed', async () => {
    state.status = { ...BASE, state: 'not-allowed', engines: [], runbooks: {}, prompt: null }
    render(<LlmStepPanel repositoryId="r1" />)
    expect((await screen.findByTestId('llm-step-panel')).textContent).toContain('allows neither GitHub Copilot nor Claude Code')
  })
})
