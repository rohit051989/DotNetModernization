import { act, cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import type { ConversionEntry, ConversionExtension, ConversionStage, Conversions } from '../../types/conversion'
import { ConversionsPanel } from './ConversionsPanel'
import { resetEngineViewForTests } from './engineView'

/** The Conversion tab shows only the conversion's own mode (36-COPILOT-ENHANCED-CONVERSION "Conversion modes"): an
 * ai-assistant conversion nothing of an extension's mode, an extension's mode one card and nothing of ai-assistant's,
 * and a "mixed" conversion (before modes) everything, as before. */

const api = vi.hoisted(() => ({
  listConversions: vi.fn(), checkConversionExtension: vi.fn(), skipConversionStage: vi.fn(), checkConversionStages: vi.fn(),
}))
vi.mock('../../api/conversion', () => ({
  listConversions: api.listConversions,
  checkConversionExtension: api.checkConversionExtension,
  skipConversionStage: api.skipConversionStage,
  checkConversionStages: api.checkConversionStages,
  startNextConversion: vi.fn(),
  verifyConversion: vi.fn(),
  removeSupersededConversion: vi.fn(),
  listConversionInstructions: vi.fn().mockResolvedValue([]),
  redactExternalOutput: vi.fn(),
  reviewAmendmentsCsvHref: () => '/x.csv',
  getRepositoryConversion: vi.fn(),
  evidenceHref: (url: string) => url,
}))

afterEach(() => {
  cleanup()
  resetEngineViewForTests()
  window.localStorage.clear()
  vi.clearAllMocks()
})

function stage(name: 'review' | 'conversion', status: ConversionStage['status'], reason: string | null = null): ConversionStage {
  return { stage: name, name: name === 'review' ? 'Review' : 'Conversion', status, reason, details: [], evidence: {}, result: {},
    version: 3, updatedBy: null, updatedAt: null }
}

const ENGINE_RUNBOOK = '# Conversion runbook\n\n## A. GitHub Copilot\n\n| If | Then |\n|---|---|\n| a | b |\n\n```text\nCopilot first message\n```\n'
const EXTENSION_RUNBOOK = '## C. Extension X\n\n1. Mark the start:\n\n   ```powershell\n   New-Item STARTED\n   ```\n\n```text\nCreate the goals.\n```\n'

const EXTENSION: ConversionExtension = {
  id: 'extension-x', name: 'Extension X', prepared: true, needsDecision: [], runbook: EXTENSION_RUNBOOK,
  checkLabel: 'Check the goals', started: null, check: null,
}

const BASE: ConversionEntry = {
  number: 2, branch: 'conversion/2', state: 'prepared', baseline: 'e89bc6a1', baseline_from: null, scanned_at: null,
  head: null, commits_beyond_inputs: 0, uncommitted: [], worktree: 'D:/runs/wt', prepared_at: '2026-12-18T09:00:00Z',
  runbook_path: 'D:/runs/RUNBOOK.md', runbook: 'whole runbook', opening_message: 'Copilot first message', package_step: {},
  left_for_agent: {}, verify_refusal: null, verification: null, verifying: false, plan: null, superseded_plans: [],
}

const BOTH_ENGINES = {
  'github-copilot': { prepared: true, usable: true, opening: 'Copilot first message', runbook: ENGINE_RUNBOOK },
  'claude-code': { prepared: true, usable: true, opening: 'Claude first message', runbook: '## B. Claude Code\n\n```powershell\nclaude\n```\n' },
}

const AI_ASSISTANT: ConversionEntry = {
  ...BASE, mode: 'ai-assistant', mode_name: 'AI assistant', engines: BOTH_ENGINES,
  stages: [stage('review', 'skipped', 'not wanted'), stage('conversion', 'waiting')], current_stage: 'conversion',
  // Even were the server to send an extension's path with it, the tab shows none.
  extensions: [EXTENSION],
}

const EXTENSION_MODE: ConversionEntry = {
  ...BASE, mode: 'extension-x', mode_name: 'Extension X', opening_message: null, runbook: 'whole runbook, section C only',
  engines: {
    'github-copilot': { prepared: false, usable: false, notPrepared: "not this conversion's mode" },
    'claude-code': { prepared: false, usable: false, notPrepared: "not this conversion's mode" },
  },
  stages: [stage('review', 'skipped', "skipped by the platform: Extension X, this conversion's mode, has no stage before the conversion"),
    stage('conversion', 'waiting')],
  current_stage: 'conversion', extensions: [EXTENSION], assistants: { 'extension-x': 'Extension X' },
}

const MIXED: ConversionEntry = {
  ...BASE, mode: 'mixed', mode_name: 'mixed (every input set)', engines: BOTH_ENGINES,
  stages: [stage('review', 'skipped', 'not wanted'), stage('conversion', 'waiting')], current_stage: 'conversion',
  extensions: [EXTENSION],
}

async function shown(...entries: ConversionEntry[]) {
  const data: Conversions = {
    conversions: entries, other_plans: [], discovery_job: null, verification_job: null, held: null, last_prepare: null,
    next: { number: 3, branch: 'conversion/3', starts_from: null, starts_from_subject: null, last_scanned: null, last_scanned_at: null },
  }
  api.listConversions.mockResolvedValue(data)
  render(<ConversionsPanel repositoryId="r" refreshToken={0} />)
  await act(async () => {})
}

function reloadWith(entry: ConversionEntry) {
  api.listConversions.mockResolvedValue({
    conversions: [entry], other_plans: [], discovery_job: null, verification_job: null, held: null, last_prepare: null,
    next: { number: 3, branch: 'conversion/3', starts_from: null, starts_from_subject: null, last_scanned: null, last_scanned_at: null },
  })
}

const tab = () => screen.getByTestId('conversions')

describe('an ai-assistant conversion', () => {
  it('shows its stages and both engines’ sections, and no element of an extension’s mode anywhere', async () => {
    await shown(AI_ASSISTANT)
    expect(screen.getByTestId('conversion-stages')).toBeTruthy()
    expect(screen.getByLabelText("Which assistant's inputs and runbook to show")).toBeTruthy()
    expect(screen.getByText(/First message for GitHub Copilot/)).toBeTruthy()
    expect(screen.getByText(/Runbook for GitHub Copilot/)).toBeTruthy()
    expect(screen.getByTestId('instructions')).toBeTruthy()
    // Nothing of the extension: no card, no section, no runbook text, no button.
    expect(screen.queryByTestId('extension-mode-card')).toBeNull()
    expect(screen.queryByTestId('extension-extension-x')).toBeNull()
    expect(tab().textContent).not.toContain('Extension X')
    expect(tab().textContent).not.toContain('Create the goals')
    expect(screen.queryByRole('button', { name: 'Check the goals' })).toBeNull()
    expect(screen.getAllByTestId(/^stage-(review|conversion)$/).map((s) => s.dataset.testid)).toEqual(['stage-review', 'stage-conversion'])
  })

  it('renders its runbook as markdown: headings, the table and its code blocks, each with a copy button', async () => {
    await shown(AI_ASSISTANT)
    const runbook = screen.getByTestId('conversion-runbook')
    expect(runbook.querySelector('h2')?.textContent).toBe('Conversion runbook')
    expect(runbook.querySelector('h3')?.textContent).toBe('A. GitHub Copilot')
    expect(runbook.querySelectorAll('table td')).toHaveLength(2)
    expect(runbook.querySelector('[data-testid="markdown-code"] code')?.textContent).toBe('Copilot first message')
    expect(runbook.querySelector('[data-testid="markdown-code"] button[aria-label="Copy message"]')).toBeTruthy()
    expect(runbook.textContent).not.toContain('```')
  })
})

describe('a conversion of an extension’s mode', () => {
  it('shows one card and nothing of the ai-assistant mode', async () => {
    await shown(EXTENSION_MODE)
    expect(screen.getAllByTestId('extension-mode-card')).toHaveLength(1)
    expect(screen.getByTestId('extension-status').textContent).toBe('waiting')
    // No stage list, no review stage, no engine section, no engine choice, no instructions, no first message.
    expect(screen.queryByTestId('conversion-stages')).toBeNull()
    expect(screen.queryByTestId('stage-review')).toBeNull()
    expect(screen.queryByText(/Runbook for GitHub Copilot|Runbook for Claude Code|First message for/)).toBeNull()
    expect(screen.queryByLabelText("Which assistant's inputs and runbook to show")).toBeNull()
    expect(screen.queryByTestId('instructions')).toBeNull()
    expect(screen.queryByTestId('conversion-runbook')).toBeNull()
    expect(screen.queryByRole('button', { name: 'Check result' })).toBeNull()
    // Its runbook, as markdown, with a copy button on each block.
    const runbook = screen.getByTestId('extension-runbook')
    expect(runbook.querySelector('h3')?.textContent).toBe('C. Extension X')
    expect(runbook.querySelectorAll('[data-testid="markdown-code"] button')).toHaveLength(2)
    expect(screen.getAllByRole('button', { name: 'Check the goals' })).toHaveLength(1)
  })

  it('its check shows the result in the card: the problems found, then passed', async () => {
    await shown(EXTENSION_MODE)
    api.checkConversionExtension.mockResolvedValue({})
    reloadWith({ ...EXTENSION_MODE, extensions: [{ ...EXTENSION, started: '2026-12-18T09:05:00+00:00', check: {
      at: '2026-12-18T10:00:00+00:00', passed: false, goals: [{ file: 'g1', directory: 'd1', tasks: 2, checked: true }],
      problems: ['WI-03 is in no task'], answers: [] } }] })
    await act(async () => {
      fireEvent.click(screen.getByRole('button', { name: 'Check the goals' }))
    })
    expect(api.checkConversionExtension).toHaveBeenCalledWith('r', 2, 'extension-x')
    const card = screen.getByTestId('extension-mode-card')
    expect(screen.getByTestId('extension-status').textContent).toBe('checked, with problems')
    expect(card.querySelector('[data-testid="extension-check"]')?.textContent).toContain('Check found 1 problem(s)')
    expect(card.textContent).toContain('WI-03 is in no task')

    reloadWith({ ...EXTENSION_MODE, extensions: [{ ...EXTENSION, check: {
      at: '2026-12-18T11:00:00+00:00', passed: true, goals: [{ file: 'g1', directory: 'd1', tasks: 2, checked: true }],
      problems: [], answers: [] } }] })
    await act(async () => {
      fireEvent.click(screen.getByRole('button', { name: 'Check the goals' }))
    })
    expect(screen.getByTestId('extension-status').textContent).toBe('checked, passed')
    expect(screen.getByTestId('extension-mode-card').querySelector('[data-testid="extension-check"]')?.textContent).toContain('Check passed')
  })

  it('reads in progress once its path was started', async () => {
    await shown({ ...EXTENSION_MODE, extensions: [{ ...EXTENSION, started: '2026-12-18T09:05:00+00:00' }] })
    expect(screen.getByTestId('extension-status').textContent).toBe('in progress')
  })

  it('Skip, with a reason, finishes the workflow', async () => {
    await shown(EXTENSION_MODE)
    api.skipConversionStage.mockResolvedValue({})
    reloadWith({ ...EXTENSION_MODE, stages: [EXTENSION_MODE.stages![0], stage('conversion', 'skipped', 'done by hand')] })
    fireEvent.click(screen.getByTestId('extension-skip'))
    fireEvent.change(screen.getByLabelText('Why skip Extension X'), { target: { value: 'done by hand' } })
    await act(async () => {
      fireEvent.click(screen.getByRole('button', { name: 'Skip Extension X' }))
    })
    expect(api.skipConversionStage).toHaveBeenCalledWith('r', 2, 'conversion', 'done by hand', 3)
    expect(screen.getByTestId('extension-status').textContent).toBe('skipped')
    expect(screen.getByTestId('extension-skipped').textContent).toBe('Skipped: done by hand')
    expect(screen.queryByRole('button', { name: 'Check the goals' })).toBeNull()
    expect(screen.queryByTestId('extension-skip')).toBeNull()
  })
})

describe('a "mixed" conversion, from before modes', () => {
  it('keeps today’s view: its stages, both engines’ sections and the extension’s section with Check result', async () => {
    await shown(MIXED)
    expect(screen.getByTestId('conversion-stages')).toBeTruthy()
    expect(screen.getByLabelText("Which assistant's inputs and runbook to show")).toBeTruthy()
    expect(screen.getByText(/Runbook for GitHub Copilot/)).toBeTruthy()
    expect(screen.getByTestId('instructions')).toBeTruthy()
    const extension = screen.getByTestId('extension-extension-x')
    expect(extension.textContent).toContain('no review stage: available straight after preparation')
    expect(screen.getAllByRole('button', { name: 'Check result' })).toHaveLength(2)        // the stages' and the extension's
    expect(screen.queryByTestId('extension-mode-card')).toBeNull()
  })
})

describe('a link to one conversion (#conversion-<n>, from the Scope tab)', () => {
  it('opens that conversion, showing the superseded list when it is there', async () => {
    window.history.replaceState({}, '', '/repositories/r/conversion#conversion-2')
    try {
      await shown({ ...AI_ASSISTANT, number: 3, branch: 'conversion/3' },
        { ...AI_ASSISTANT, superseded_by: { number: 3, reason: 'scope changed' } as ConversionEntry['superseded_by'] })
      expect(screen.getByTestId('superseded-conversions').textContent).toContain('Hide 1 superseded conversion')
      expect((screen.getByTestId('conversion-2') as HTMLDetailsElement).open).toBe(true)
      expect((screen.getByTestId('conversion-3') as HTMLDetailsElement).open).toBe(false)
    } finally {
      window.history.replaceState({}, '', '/')
    }
  })
})
