import { act, cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import type { Conversions, PrepareAttempt } from '../../types/conversion'
import type { Toolchain } from '../../types/toolchain'
import { ConversionsPanel, preparationProblem } from './ConversionsPanel'
import { resetEngineViewForTests } from './engineView'

const api = vi.hoisted(() => ({ listConversions: vi.fn(), verifyConversion: vi.fn(), listConversionInstructions: vi.fn(), removeSupersededConversion: vi.fn(), startNextConversion: vi.fn() }))
vi.mock('../../api/conversion', () => ({
  listConversions: api.listConversions,
  startNextConversion: api.startNextConversion,
  verifyConversion: api.verifyConversion,
  removeSupersededConversion: api.removeSupersededConversion,
  listConversionInstructions: api.listConversionInstructions,
  getRepositoryConversion: vi.fn(),
  evidenceHref: (url: string) => url,
}))

function conversions(last: PrepareAttempt): Conversions {
  return {
    conversions: [], other_plans: [], discovery_job: null, verification_job: null, held: null, last_prepare: last,
    next: { number: 1, branch: 'conversion/1', starts_from: null, starts_from_subject: null, last_scanned: null, last_scanned_at: null },
  }
}

async function show(last: PrepareAttempt) {
  api.listConversions.mockResolvedValue(conversions(last))
  render(<ConversionsPanel repositoryId="r" refreshToken={0} />)
  await act(async () => {})
}

afterEach(() => {
  cleanup()
  resetEngineViewForTests()
  window.localStorage.clear()
})

describe('the last preparation', () => {
  it('shows a refusal as a short summary, with the full list behind a details toggle', async () => {
    const details = Array.from({ length: 12 }, (_, i) => `.github/upgrades/skills/applying-${i}.md: repository value (the value of K${i} in deploy/SetParam.xml)`)
    await show({ at: null, status: 'failed', number: null, jobExecutionId: null, details,
      message: 'Refused, a generated input would still contain a secret value: 12 finding(s) in 12 file(s). Nothing was written.' })
    const note = screen.getByTestId('preparation-failed')
    expect(note.querySelector('p')?.textContent).toContain('12 finding(s) in 12 file(s)')
    const toggle = screen.getByText('details (12)')
    expect(note.querySelector('details')?.open).toBe(false)
    fireEvent.click(toggle)
    expect(note.querySelectorAll('li')).toHaveLength(12)
  })

  it('shows secret values named by reference as a warning, the preparation having completed', async () => {
    await show({ at: null, status: 'prepared', message: 'conversion 1 prepared', number: 1, jobExecutionId: null,
      warnings: { summary: '2 secret value(s) named by file, key and line instead of quoted, in 1 generated file(s)',
        details: ['.github/upgrades/skills/applying-move-to-secret.md: 2 reference(s)'] } })
    expect(screen.getByTestId('preparation-warning').textContent).toContain('2 secret value(s) named by file, key and line')
    expect(screen.queryByTestId('preparation-failed')).toBeNull()
  })

  it('says the inputs are incomplete, naming each change without an instruction', async () => {
    await show({ at: null, status: 'prepared', message: 'conversion 1 prepared', number: 1, jobExecutionId: null,
      incomplete: { summary: '2 change(s) have no instruction yet: the engine does not make them',
        details: ['SSIS package: C# worker (chosen) has no instruction yet; the engine is told not to change it',
          'Package management (Central Package Management): no instruction yet (missing guidance)'] } })
    const note = screen.getByTestId('inputs-incomplete')
    expect(note.textContent).toContain('Inputs incomplete')
    expect(note.textContent).toContain('2 change(s) have no instruction yet')
    expect(note.querySelectorAll('li')).toHaveLength(2)
    expect(note.textContent).toContain('SSIS package: C# worker (chosen) has no instruction yet')
  })

  it('a preparation with complete inputs says nothing about them', async () => {
    await show({ at: null, status: 'prepared', message: 'conversion 1 prepared', number: 1, jobExecutionId: null })
    expect(screen.queryByTestId('inputs-incomplete')).toBeNull()
  })
})

describe('beside Start the next conversion', () => {
  const notReady: Toolchain = {
    checked: true, ready: false, summary: 'Baseline tests cannot run here: needs the .NET 8 runtime (x64)', present: [],
    host: 'DEVBOX-A', checked_at: '2026-11-03T05:00:00+00:00', held_on: null,
    missing: [{ kind: 'runtime', label: 'the .NET 8 runtime (x64)', for: 'test', projects: ['tests/Shop.Tests/Shop.Tests.csproj'],
      detail: '`dotnet test` starts the test host from C:\\Tools\\dotnet (x64) only, which has .NET 10.0.7' }],
  }

  async function withToolchain(toolchain: Toolchain | null) {
    api.listConversions.mockResolvedValue(conversions({ at: null, status: 'prepared', message: 'conversion 1 prepared', number: 1, jobExecutionId: null }))
    render(<ConversionsPanel repositoryId="r" refreshToken={0} toolchain={toolchain} />)
    await act(async () => {})
  }

  it('a repository whose machine cannot run the baseline is told so plainly, with what is missing', async () => {
    await withToolchain(notReady)
    const notice = screen.getByTestId('toolchain-notice')
    expect(notice.querySelector('p')?.textContent).toBe('Baseline tests cannot run here: needs the .NET 8 runtime (x64).')
    expect(notice.textContent).toContain('A conversion prepared now gets no package step')
    expect(notice.textContent).toContain('the .NET 8 runtime (x64), for the tests of tests/Shop.Tests/Shop.Tests.csproj')
    expect(notice.textContent).toContain('which has .NET 10.0.7')
    // The button stays: a conversion still gets the agent's instructions.
    expect(screen.getByRole('button', { name: 'Start the next conversion' }).hasAttribute('disabled')).toBe(false)
  })

  it('a ready machine says so, and one on another machine says whose finding it is', async () => {
    await withToolchain({ ...notReady, ready: true, missing: [], summary: 'Ready: this machine has what the baseline needs to build and run its tests' })
    expect(screen.getByTestId('toolchain-notice').textContent).toBe('Ready: this machine has what the baseline needs to build and run its tests.')
    cleanup()
    await withToolchain({ ...notReady, held_on: "on Alice's machine (DEVBOX-A)" })
    expect(screen.getByTestId('toolchain-notice').querySelector('p')?.textContent).toContain('(as DEVBOX-A last found)')
  })
})

describe('preparationProblem', () => {
  it('summarises a long message recorded before the summary and the list were kept apart', () => {
    const old = 'SecretFound: .github/a.md: repository value (the value of X_Binding@value in d/SetParam.xml); '
      + '.github/b.md: repository value (the value of Cors_Domain_W@value in d/SetParam.xml); '
      + '.github/a.md: token (line 3)'
    expect(preparationProblem(old)).toEqual({
      summary: 'SecretFound: 3 finding(s) in 2 file(s)',
      details: [
        '.github/a.md: repository value (the value of X_Binding@value in d/SetParam.xml)',
        '.github/b.md: repository value (the value of Cors_Domain_W@value in d/SetParam.xml)',
        '.github/a.md: token (line 3)',
      ],
    })
    expect(preparationProblem('RuntimeError: one thing')).toEqual({ summary: 'RuntimeError: one thing', details: [] })
  })
})

describe('both engines', () => {
  const entry = {
    number: 1, branch: 'conversion/1', state: 'run' as const, baseline: 'e89bc6a1', baseline_from: null, scanned_at: null,
    head: null, commits_beyond_inputs: 2, uncommitted: [], worktree: 'D:/runs/wt', prepared_at: null, runbook_path: 'D:/runs/RUNBOOK.md',
    runbook: 'both', opening_message: 'copilot first message', package_step: {}, left_for_agent: {}, verify_refusal: null,
    verification: null, verifying: false, plan: null, superseded_plans: [],
    engines: {
      'github-copilot': { prepared: true, usable: true, opening: 'copilot first message', runbook: 'COPILOT RUNBOOK: open D:/runs/wt/in-scope.sln' },
      'claude-code': { prepared: true, usable: false, unsafe: 'not safe to use here: Claude Code would also read instruction files above the worktree, which are not the conversion’s: D:/runs/CLAUDE.md',
                       opening: 'claude first message', runbook: 'CLAUDE RUNBOOK: cd "D:/runs/wt"' },
    },
  }

  async function shown() {
    api.listConversions.mockResolvedValue({ ...conversions({ at: null, status: 'prepared', message: 'x', number: 1, jobExecutionId: null }), conversions: [entry] })
    render(<ConversionsPanel repositoryId="r" refreshToken={0} />)
    await act(async () => {})
  }

  it('lists the instruction files of the selected assistant when opened: Copilot from .github, Claude Code from .claude', async () => {
    api.listConversionInstructions.mockImplementation(async (_r: string, _n: number, engine: string) => engine === 'claude-code'
      ? [{ name: '.claude/skills/applying-path-mount-network-storage/SKILL.md',
           path: 'D:\\runs\\wt\\.claude\\skills\\applying-path-mount-network-storage\\SKILL.md',
           title: 'Mount network storage — Hardcoded path', text: '# Claude Code instruction', held_on: null }]
      : [{ name: '.github/upgrades/skills/applying-path-mount-network-storage.md',
           path: 'D:\\runs\\wt\\.github\\upgrades\\skills\\applying-path-mount-network-storage.md',
           title: 'Mount network storage — Hardcoded path',
           text: '# Mount network storage — Hardcoded path\n## Places with another decision: Log to the container\'s console (Log)', held_on: null }])
    await shown()
    expect(api.listConversionInstructions).not.toHaveBeenCalled()                // loaded only when opened
    const list = screen.getByTestId('instructions') as HTMLDetailsElement
    list.open = true
    await act(async () => {
      list.dispatchEvent(new Event('toggle'))
    })
    expect(api.listConversionInstructions).toHaveBeenCalledWith('r', 1, 'github-copilot')
    expect(list.textContent).toContain('Instructions for GitHub Copilot (1) .github/upgrades/skills')
    const file = screen.getByTestId('instruction-.github/upgrades/skills/applying-path-mount-network-storage.md')
    expect(file.textContent).toContain('Places with another decision: Log to the container')
    expect(screen.getByText('Open in VS Code').getAttribute('href')).toBe(
      'vscode://file/D:/runs/wt/.github/upgrades/skills/applying-path-mount-network-storage.md')

    // Claude Code selected: its own instructions, from .claude, not GitHub Copilot's (2 Dec review)
    await act(async () => {
      fireEvent.change(screen.getByLabelText("Which assistant's inputs and runbook to show"), { target: { value: 'claude-code' } })
    })
    expect(api.listConversionInstructions).toHaveBeenLastCalledWith('r', 1, 'claude-code')
    expect(list.textContent).toContain('Instructions for Claude Code (1) .claude/skills')
    expect(screen.getByTestId('instruction-.claude/skills/applying-path-mount-network-storage/SKILL.md').textContent)
      .toContain('Claude Code instruction')
    expect(screen.queryByTestId('instruction-.github/upgrades/skills/applying-path-mount-network-storage.md')).toBeNull()
  })

  it("a conversion on another machine shows its owner's published instructions, saying whose machine has the file", async () => {
    api.listConversionInstructions.mockResolvedValue([
      { name: '.github/upgrades/skills/applying-x.md', path: null, title: 'X — Y', text: '# X — Y\nthe instruction',
        held_on: 'DEVBOX-A (owner)' }])
    await shown()
    const list = screen.getByTestId('instructions') as HTMLDetailsElement
    list.open = true
    await act(async () => {
      list.dispatchEvent(new Event('toggle'))
    })
    const file = screen.getByTestId('instruction-.github/upgrades/skills/applying-x.md')
    expect(file.textContent).toContain('the instruction')
    expect(file.textContent).toContain('The file is on DEVBOX-A (owner)')
    expect(screen.queryByText('Open in VS Code')).toBeNull()
  })

  it('every conversion has both; the dropdown switches the first message and the runbook, remembered in this browser', async () => {
    await shown()
    expect(screen.getByTestId('conversion-engines').textContent).toContain('GitHub Copilot: prepared')
    expect(screen.getByTestId('conversion-engines').textContent).toContain('Claude Code: not safe to use here')
    expect(screen.getByText('copilot first message')).toBeTruthy()
    expect(screen.getByText('COPILOT RUNBOOK: open D:/runs/wt/in-scope.sln')).toBeTruthy()
    expect(screen.queryByTestId('engine-unsafe')).toBeNull()
    await act(async () => {
      fireEvent.change(screen.getByLabelText("Which assistant's inputs and runbook to show"), { target: { value: 'claude-code' } })
    })
    expect(screen.getByText('claude first message')).toBeTruthy()
    expect(screen.getByText('CLAUDE RUNBOOK: cd "D:/runs/wt"')).toBeTruthy()
    expect(screen.getByTestId('engine-unsafe').textContent).toContain('D:/runs/CLAUDE.md')
    expect(window.localStorage.getItem('conversion:engine-view')).toBe('claude-code')
    expect(screen.queryByTestId('engine-picker')).toBeNull()
  })

  it('Verify asks which assistant did the conversion, defaulting to the one shown, and sends it', async () => {
    window.localStorage.setItem('conversion:engine-view', 'claude-code')
    api.verifyConversion.mockResolvedValue({ job_execution_id: 'j' })
    await shown()
    await act(async () => {
      fireEvent.click(screen.getByText('Verify conversion 1'))
    })
    const asked = screen.getByLabelText('Which assistant did the conversion') as HTMLSelectElement
    expect(asked.value).toBe('claude-code')
    await act(async () => {
      fireEvent.change(asked, { target: { value: 'github-copilot' } })
    })
    await act(async () => {
      fireEvent.click(screen.getByText('Verify'))
    })
    expect(api.verifyConversion).toHaveBeenCalledWith('r', 1, 'github-copilot')
  })
})

describe('not run, kept, and one engine only', () => {
  const legacy = {
    number: 1, branch: 'conversion/1', state: 'prepared' as const, baseline: 'e89bc6a1', baseline_from: null, scanned_at: null,
    head: null, commits_beyond_inputs: 0, uncommitted: ['.goal-workflow.md'], untracked: ['.goal-workflow.md'], run_because: null,
    worktree: 'D:/runs/wt', prepared_at: null, runbook_path: 'D:/runs/RUNBOOK.md', runbook: 'copilot runbook',
    opening_message: 'copilot first message', package_step: {}, left_for_agent: {}, verify_refusal: null, verification: null,
    verifying: false, plan: null, superseded_plans: [],
    engines: {
      'github-copilot': { prepared: true, usable: true, opening: 'copilot first message', runbook: 'copilot runbook' },
      'claude-code': { prepared: false, usable: false, notPrepared: 'prepared for one engine only (GitHub Copilot), before every conversion got both engines’ inputs' },
    },
    one_engine: { engine: 'github-copilot' as const, missing: 'claude-code' as const,
      how: 'It has not been run, so its next preparation adds Claude Code’s inputs: rescan the repository.' },
  }

  it('a conversion prepared for one engine says so and how to add the other; an untracked file is listed, not counted', async () => {
    const last: PrepareAttempt = {
      at: null, status: 'kept', number: 1, jobExecutionId: null, keptBecause: 'collision', details: ['.claude/CLAUDE.md'],
      message: 'conversion 1 kept as it is: 1 untracked file(s) in its worktree sit where the new inputs would be written (.claude/CLAUDE.md). Move or delete them, or commit them on the branch, then rescan.',
    }
    api.listConversions.mockResolvedValue({ ...conversions(last), conversions: [legacy] })
    render(<ConversionsPanel repositoryId="r" refreshToken={0} />)
    await act(async () => {})
    expect(screen.getByTestId('one-engine').textContent).toBe(
      'Prepared for one engine only (GitHub Copilot). It has not been run, so its next preparation adds Claude Code’s inputs: rescan the repository.')
    expect(screen.getByTestId('conversion-untracked').textContent).toContain('1 untracked file(s) a person left (.goal-workflow.md)')
    expect(screen.queryByTestId('run-because')).toBeNull()
    const kept = screen.getByTestId('preparation-kept')
    expect(kept.querySelector('p')?.textContent).toContain('kept the conversion: conversion 1 kept as it is: 1 untracked file(s)')
    expect(kept.querySelectorAll('li')).toHaveLength(1)
    expect(kept.querySelector('li')?.textContent).toBe('.claude/CLAUDE.md')
  })

  it('a conversion prepared for both shows no one-engine note, and one that counts as run says why', async () => {
    api.listConversions.mockResolvedValue({
      ...conversions({ at: null, status: 'refreshed', message: 'x', number: 1, jobExecutionId: null }),
      conversions: [{ ...legacy, one_engine: null, state: 'run' as const, untracked: [],
        run_because: 'its worktree has uncommitted changes to 1 tracked file(s) (a.cs): commit them on the branch, or discard them' }],
    })
    render(<ConversionsPanel repositoryId="r" refreshToken={0} />)
    await act(async () => {})
    expect(screen.queryByTestId('one-engine')).toBeNull()
    expect(screen.getByTestId('run-because').textContent).toContain('uncommitted changes to 1 tracked file(s) (a.cs)')
    expect(screen.queryByTestId('preparation-kept')).toBeNull()
  })
})

describe('a failed preparation', () => {
  const earlier = {
    number: 1, branch: 'conversion/1', state: 'prepared' as const, baseline: 'e89bc6a1', baseline_from: null, scanned_at: null,
    head: null, commits_beyond_inputs: 0, uncommitted: [], untracked: [], run_because: null, worktree: 'D:/runs/wt',
    prepared_at: '2026-11-20T10:00:00Z', runbook_path: 'D:/runs/RUNBOOK.md', runbook: 'runbook', opening_message: 'first message',
    package_step: {}, left_for_agent: {}, verify_refusal: null, verification: null, verifying: false, plan: null,
    superseded_plans: [], one_engine: null,
    engines: { 'github-copilot': { prepared: true, usable: true, opening: 'first message', runbook: 'runbook' } },
  }

  it('shows its message and labels the conversion still shown as older', async () => {
    api.listConversions.mockResolvedValue({
      ...conversions({ at: '2026-11-23T22:00:00Z', status: 'failed', number: null, jobExecutionId: 'j2',
        message: 'ValueError: target v4.7 is not a .NET (5+) framework' }),
      conversions: [earlier],
    })
    render(<ConversionsPanel repositoryId="r" refreshToken={0} />)
    await act(async () => {})
    const note = screen.getByTestId('preparation-failed').textContent ?? ''
    expect(note).toContain('failed; conversion 1 below is older, as an earlier preparation left it')
    expect(note).toContain('target v4.7 is not a .NET (5+) framework')
    expect(screen.getByTestId('conversion-older').textContent).toBe('older: the last preparation failed')
  })

  it('a conversion prepared after a successful preparation is not labelled older', async () => {
    api.listConversions.mockResolvedValue({
      ...conversions({ at: '2026-11-23T22:00:00Z', status: 'refreshed', number: 1, jobExecutionId: 'j2', message: 'x' }),
      conversions: [{ ...earlier, prepared_at: '2026-11-23T22:00:00Z' }],
    })
    render(<ConversionsPanel repositoryId="r" refreshToken={0} />)
    await act(async () => {})
    expect(screen.queryByTestId('preparation-failed')).toBeNull()
    expect(screen.queryByTestId('conversion-older')).toBeNull()
  })
})

describe('a scope change', () => {
  const base = {
    branch: '', baseline: 'e89bc6a1', baseline_from: null, scanned_at: null, head: null, commits_beyond_inputs: 0, uncommitted: [],
    worktree: 'D:/runs/wt', prepared_at: '2026-12-16T09:00:00Z', runbook_path: 'D:/runs/RUNBOOK.md', runbook: 'r', opening_message: 'm',
    package_step: {}, left_for_agent: {}, verify_refusal: null, verification: null, verifying: false, plan: null,
    superseded_plans: [], one_engine: null,
    engines: { 'github-copilot': { prepared: true, usable: true, opening: 'first message', runbook: 'runbook' } },
  }
  const change = { version: 2, by: 'Ann (ann)', on: 'HOST-A', at: '2026-12-16T09:00:00+00:00', reason: 'pilot: App first', excluded: 1 }
  const supersededBy = (number: number) => ({ number, reason: 'scope changed', scopeVersion: 2, by: 'Ann (ann)', on: 'HOST-A', at: '2026-12-16T09:00:00+00:00' })

  it('shows the new conversion, says what created it, and lists the superseded ones with how many were never run', async () => {
    api.listConversions.mockResolvedValue({
      ...conversions({ at: '2026-12-16T09:00:00Z', status: 'prepared', number: 3, jobExecutionId: 'j3', message: 'x' }),
      conversions: [
        { ...base, number: 3, branch: 'conversion/3', state: 'prepared' as const, scope_change: { ...change, supersedes: 2 } },
        { ...base, number: 2, branch: 'conversion/2', state: 'run' as const, commits_beyond_inputs: 1, superseded_by: supersededBy(3) },
        { ...base, number: 1, branch: 'conversion/1', state: 'prepared' as const, superseded_by: supersededBy(2) },
      ],
      superseded: { count: 2, never_run: 1 },
      preparation_job: { job_execution_id: 'j3', batch_status: 'COMPLETED' },
    })
    render(<ConversionsPanel repositoryId="r" refreshToken={0} />)
    await act(async () => {})
    expect(screen.getByTestId('conversion-3')).toBeTruthy()
    expect(screen.queryByTestId('conversion-2')).toBeNull()                // listed apart, behind the toggle
    expect(screen.getByTestId('conversion-created-by').textContent).toContain(
      'a scope change: version 2, scope changed on 2026-12-16 by Ann (ann) (“pilot: App first”); supersedes conversion 2')
    expect(screen.getByTestId('superseded-never-run').textContent).toContain('1 of them never run')
    await act(async () => {
      fireEvent.click(screen.getByRole('button', { name: 'Show 2 superseded conversions' }))
    })
    expect(screen.getByTestId('conversion-2').querySelector('[data-testid="conversion-superseded"]')?.textContent)
      .toBe('superseded by conversion 3, scope changed on 2026-12-16 by Ann (ann)')
    expect(screen.getByTestId('conversion-1')).toBeTruthy()
    expect(screen.queryByTestId('rescope-running')).toBeNull()
  })

  it('says the next conversion is being prepared while the scope change runs, without discovery', async () => {
    api.listConversions.mockResolvedValue({
      ...conversions({ at: null, status: 'prepared', number: 1, jobExecutionId: null, message: 'x' }),
      preparation_job: { job_execution_id: 'j2', batch_status: 'STARTED' },
    })
    render(<ConversionsPanel repositoryId="r" refreshToken={0} />)
    await act(async () => {})
    expect(screen.getByTestId('rescope-running').textContent).toContain('without discovery running again')
    expect((screen.getByRole('button', { name: 'Start the next conversion' }) as HTMLButtonElement).disabled).toBe(true)
  })

  const removedMark = { by: 'Ann (ann)', on: 'HOST-A', at: '2026-12-16T10:00:00+00:00', worktree: 'D:/runs/1/wt', branch: 'conversion/1' }
  const threeConversions = (one: object) => ({
    ...conversions({ at: '2026-12-16T09:00:00Z', status: 'prepared', number: 3, jobExecutionId: 'j3', message: 'x' }),
    conversions: [
      { ...base, number: 3, branch: 'conversion/3', state: 'prepared' as const, scope_change: { ...change, supersedes: 2 } },
      { ...base, number: 2, branch: 'conversion/2', state: 'run' as const, commits_beyond_inputs: 1, superseded_by: supersededBy(3) },
      { ...base, number: 1, branch: 'conversion/1', worktree: 'D:/runs/1/wt', superseded_by: supersededBy(2), ...one },
    ],
  })

  async function showSuperseded(data: object, refusal: string | null = null) {
    api.listConversions.mockResolvedValue(data)
    render(<ConversionsPanel repositoryId="r" refreshToken={0} refusal={refusal} />)
    await act(async () => {})
    await act(async () => {
      fireEvent.click(screen.getByRole('button', { name: 'Show 2 superseded conversions' }))
    })
  }

  it('offers removal only for a superseded conversion nobody ran, and removes it after the confirmation', async () => {
    await showSuperseded({ ...threeConversions({ state: 'prepared' }), superseded: { count: 2, never_run: 1, removed: 0 } })
    expect(screen.getByTestId('conversion-3').querySelector('[data-testid="remove-conversion"]')).toBeNull()   // current
    expect(screen.getByTestId('conversion-2').querySelector('[data-testid="remove-conversion"]')).toBeNull()   // run
    api.removeSupersededConversion.mockResolvedValue({ number: 1, branch: 'conversion/1', worktree: 'D:/runs/1/wt', removed: removedMark })
    await act(async () => {
      fireEvent.click(screen.getByRole('button', { name: 'Remove conversion 1' }))
    })
    expect(api.removeSupersededConversion).not.toHaveBeenCalled()             // asks first
    expect(screen.getByText(/Deletes conversion 1's worktree, D:\/runs\/1\/wt, and its branch, conversion\/1/)).toBeTruthy()
    api.listConversions.mockResolvedValue({ ...threeConversions({ state: 'removed', removed: removedMark }), superseded: { count: 2, never_run: 0, removed: 1 } })
    await act(async () => {
      fireEvent.click(screen.getAllByRole('button', { name: 'Remove conversion 1' }).at(-1)!)
    })
    expect(api.removeSupersededConversion).toHaveBeenCalledWith('r', 1)
    expect(screen.getByText(/Conversion 1 removed: its worktree and branch conversion\/1 were deleted/)).toBeTruthy()
    expect(screen.getByTestId('superseded-never-run').textContent).toContain('0 of them never run, 1 removed')
    const one = screen.getByTestId('conversion-1')
    expect(one.querySelector('[data-testid="conversion-removed"]')?.textContent).toBe('removed on 2026-12-16 by Ann (ann)')
    expect(one.querySelector('[data-testid="conversion-removed-details"]')?.textContent).toContain('Its record and runbook are kept')
    expect(one.querySelector('[data-testid="remove-conversion"]')).toBeNull()
    expect(screen.queryByRole('button', { name: 'Verify conversion 1' })).toBeNull()
  })

  it('a person who may not act on the repository sees the removal disabled, saying why; another machine is not offered it', async () => {
    await showSuperseded(threeConversions({ state: 'prepared' }), 'Only this repository\'s owner, Ann, or an admin may do this.')
    const button = screen.getByRole('button', { name: 'Remove conversion 1' }) as HTMLButtonElement
    expect(button.disabled).toBe(true)
    expect(button.title).toContain("Only this repository's owner")
    cleanup()
    await showSuperseded({ ...threeConversions({ state: 'prepared' }), held: { held_on: "on Ann's machine, HOST-A", as_of: null } })
    expect(screen.queryByRole('button', { name: 'Remove conversion 1' })).toBeNull()
  })
})

describe('conversion modes', () => {
  const twoModes = [{ id: 'ai-assistant', name: 'AI assistant (GitHub Copilot and Claude Code)' }, { id: 'extension-x', name: 'Extension X' }]
  const base = {
    branch: '', baseline: 'e89bc6a1', baseline_from: null, scanned_at: null, head: null, commits_beyond_inputs: 0, uncommitted: [],
    worktree: 'D:/runs/wt', prepared_at: '2026-12-16T09:00:00Z', runbook_path: 'D:/runs/RUNBOOK.md', runbook: 'r', opening_message: 'm',
    package_step: {}, left_for_agent: {}, verify_refusal: null, verification: null, verifying: false, plan: null,
    superseded_plans: [], one_engine: null,
  }
  const bothEngines = {
    'github-copilot': { prepared: true, usable: true, opening: 'copilot first message', runbook: 'COPILOT RUNBOOK' },
    'claude-code': { prepared: true, usable: true, opening: 'claude first message', runbook: 'CLAUDE RUNBOOK' },
  }
  const aiAssistant = {
    ...base, mode: 'ai-assistant', mode_name: 'AI assistant (GitHub Copilot and Claude Code)', engines: bothEngines,
    assistants: { 'github-copilot': 'GitHub Copilot', 'claude-code': 'Claude Code' },
  }
  const extensionOnly = {
    ...base, mode: 'extension-x', mode_name: 'Extension X', assistants: { 'extension-x': 'Extension X' }, opening_message: null,
    own_claude_context: ['CLAUDE.md'],
    engines: {
      'github-copilot': { prepared: false, usable: false, notPrepared: "not this conversion's mode" },
      'claude-code': { prepared: false, usable: false, notPrepared: "not this conversion's mode" },
    },
  }

  async function shownWith(data: object, refusal: string | null = null) {
    api.listConversions.mockResolvedValue({ ...conversions({ at: null, status: 'prepared', message: 'x', number: 2, jobExecutionId: null }), ...data })
    render(<ConversionsPanel repositoryId="r" refreshToken={0} refusal={refusal} />)
    await act(async () => {})
  }

  it('with the feature off, nothing about modes shows: an earlier conversion is as before, and Start the next conversion asks nothing', async () => {
    const legacy = { ...base, number: 1, branch: 'conversion/1', state: 'run' as const, mode: 'mixed', mode_name: 'mixed (every input set)',
      engines: bothEngines }
    await shownWith({ modes: [], mode_choice: null, conversions: [legacy] })
    expect(screen.queryByTestId('conversion-mode-badge')).toBeNull()
    expect(screen.getByLabelText("Which assistant's inputs and runbook to show")).toBeTruthy()
    await act(async () => {
      fireEvent.click(screen.getByRole('button', { name: 'Start the next conversion' }))
    })
    expect(screen.queryByTestId('next-conversion-mode')).toBeNull()
    expect(screen.getByText(/No existing conversion is changed/)).toBeTruthy()
    await act(async () => {
      fireEvent.click(screen.getByRole('button', { name: 'Start conversion 1' }))
    })
    expect(api.startNextConversion).toHaveBeenCalledWith('r', null)
  })

  it('with one mode configured, Start the next conversion names it and asks nothing', async () => {
    api.startNextConversion.mockClear()
    await shownWith({ modes: [twoModes[0]], mode_choice: null, conversions: [{ ...aiAssistant, number: 1, branch: 'conversion/1', state: 'run' as const }] })
    expect(screen.getByTestId('conversion-mode-badge').textContent).toBe('AI assistant (GitHub Copilot and Claude Code)')
    await act(async () => {
      fireEvent.click(screen.getByRole('button', { name: 'Start the next conversion' }))
    })
    expect(screen.queryByTestId('next-conversion-mode')).toBeNull()
    expect(screen.getByTestId('next-conversion-mode-fixed').textContent).toContain('AI assistant')
    await act(async () => {
      fireEvent.click(screen.getByRole('button', { name: 'Start conversion 1' }))
    })
    expect(api.startNextConversion).toHaveBeenCalledWith('r', null)
  })

  it('with several, Start the next conversion asks, pre-selected with the last choice, and sends the one chosen', async () => {
    api.startNextConversion.mockClear()
    await shownWith({ modes: twoModes, mode_choice: { mode: 'ai-assistant', name: 'AI assistant', by: 'Ann (ann)', on: 'HOST-A', at: null },
      conversions: [{ ...aiAssistant, number: 1, branch: 'conversion/1', state: 'run' as const }] })
    await act(async () => {
      fireEvent.click(screen.getByRole('button', { name: 'Start the next conversion' }))
    })
    const asked = screen.getByTestId('next-conversion-mode')
    expect((asked.querySelector('input[value="ai-assistant"]') as HTMLInputElement).checked).toBe(true)
    expect(screen.getByText(/The conversion before it is kept as it is, marked superseded/)).toBeTruthy()
    fireEvent.click(screen.getByLabelText('Extension X'))
    await act(async () => {
      fireEvent.click(screen.getByRole('button', { name: 'Start conversion 1' }))
    })
    expect(api.startNextConversion).toHaveBeenCalledWith('r', 'extension-x')
  })

  it('with several and no last choice, the next conversion cannot start until one is chosen', async () => {
    await shownWith({ modes: twoModes, mode_choice: null, conversions: [] })
    await act(async () => {
      fireEvent.click(screen.getByRole('button', { name: 'Start the next conversion' }))
    })
    expect((screen.getByRole('button', { name: 'Start conversion 1' }) as HTMLButtonElement).disabled).toBe(true)
    fireEvent.click(screen.getByLabelText('AI assistant (GitHub Copilot and Claude Code)'))
    expect((screen.getByRole('button', { name: 'Start conversion 1' }) as HTMLButtonElement).disabled).toBe(false)
  })

  it('an ai-assistant conversion keeps both engines, the assistant picker and the choice at Verify', async () => {
    await shownWith({ modes: twoModes, conversions: [{ ...aiAssistant, number: 1, branch: 'conversion/1', state: 'run' as const, commits_beyond_inputs: 1 }] })
    expect(screen.getByLabelText("Which assistant's inputs and runbook to show")).toBeTruthy()
    expect(screen.getByTestId('conversion-engines').textContent).toContain('Claude Code: prepared')
    await act(async () => {
      fireEvent.click(screen.getByText('Verify conversion 1'))
    })
    const asked = screen.getByLabelText('Which assistant did the conversion') as HTMLSelectElement
    expect([...asked.options].map((o) => o.value)).toEqual(['github-copilot', 'claude-code'])
  })

  it("an extension's conversion shows only its section, warns about the repository's own CLAUDE.md, and names both modes when superseded", async () => {
    const superseded = { ...aiAssistant, number: 1, branch: 'conversion/1', state: 'run' as const,
      superseded_by: { number: 2, reason: 'mode changed', reasons: ['mode' as const],
        mode: { from: 'ai-assistant', fromName: 'AI assistant (GitHub Copilot and Claude Code)', to: 'extension-x', toName: 'Extension X',
          by: 'Ann (ann)', on: 'HOST-A', at: '2026-12-16T09:00:00+00:00' },
        by: 'Ann (ann)', on: 'HOST-A', at: '2026-12-16T09:00:00+00:00' } }
    const created = { ...extensionOnly, number: 2, branch: 'conversion/2', state: 'prepared' as const,
      mode_change: { from: 'ai-assistant', fromName: 'AI assistant (GitHub Copilot and Claude Code)', to: 'extension-x', toName: 'Extension X',
        by: 'Ann (ann)', on: 'HOST-A', at: '2026-12-16T09:00:00+00:00', supersedes: 1 } }
    await shownWith({ modes: twoModes, conversions: [created, superseded], superseded: { count: 1, never_run: 0, removed: 0 } })
    const two = screen.getByTestId('conversion-2')
    expect(two.querySelector('[data-testid="conversion-mode-badge"]')?.textContent).toBe('Extension X')
    expect(screen.getByTestId('conversion-prepared-with').textContent).toContain('Extension X only')
    expect(screen.getByTestId('conversion-prepared-with').textContent).toContain('no generated .claude/ or Copilot files')
    expect(screen.queryByTestId('instructions')).toBeNull()
    expect(screen.queryByLabelText("Which assistant's inputs and runbook to show")).toBeNull()
    expect(screen.getByTestId('own-claude-context').textContent).toContain('own CLAUDE.md: kept unchanged, and Claude Code reads it')
    expect(screen.getByTestId('conversion-created-by-mode').textContent).toContain(
      'mode changed from AI assistant (GitHub Copilot and Claude Code) to Extension X on 2026-12-16 by Ann (ann); supersedes conversion 1')
    await act(async () => {
      fireEvent.click(screen.getByRole('button', { name: 'Show 1 superseded conversion' }))
    })
    expect(screen.getByTestId('conversion-1').querySelector('[data-testid="conversion-superseded"]')?.textContent)
      .toBe('superseded by conversion 2, mode changed from AI assistant (GitHub Copilot and Claude Code) to Extension X on 2026-12-16 by Ann (ann)')
    expect(screen.getByTestId('conversion-1').querySelector('[data-testid="conversion-mode-badge"]')?.textContent)
      .toBe('AI assistant (GitHub Copilot and Claude Code)')
  })

  it("warns about the repository's own .claude/ folder too, not only its CLAUDE.md", async () => {
    const both = { ...extensionOnly, number: 1, branch: 'conversion/1', state: 'prepared' as const, own_claude_context: ['CLAUDE.md', '.claude/'] }
    await shownWith({ modes: twoModes, conversions: [both] })
    expect(screen.getByTestId('own-claude-context').textContent?.replace(/\s+/g, ' ')).toContain(
      'own CLAUDE.md and .claude/ folder (settings, commands, agents, skills): kept unchanged, and Claude Code reads them')
    cleanup()
    const folderOnly = { ...both, own_claude_context: ['.claude/'] }
    await shownWith({ modes: twoModes, conversions: [folderOnly] })
    expect(screen.getByTestId('own-claude-context').textContent?.replace(/\s+/g, ' ')).toContain(
      'own .claude/ folder (settings, commands, agents, skills): kept unchanged, and Claude Code reads it')
  })

  it('a conversion superseded by a scope change that also changed the mode, or by a new conversion, says so', async () => {
    const both = { ...aiAssistant, number: 1, branch: 'conversion/1', state: 'prepared' as const,
      superseded_by: { number: 2, reason: 'scope and mode changed', reasons: ['scope' as const, 'mode' as const], scopeVersion: 2,
        mode: { from: 'mixed', fromName: 'mixed (every input set)', to: 'ai-assistant', toName: 'AI assistant', by: null, on: null, at: '2026-12-16T09:00:00+00:00' },
        by: 'Ann (ann)', on: 'HOST-A', at: '2026-12-16T09:00:00+00:00' } }
    const started = { ...aiAssistant, number: 2, branch: 'conversion/2', state: 'run' as const,
      superseded_by: { number: 3, reason: 'new conversion started', reasons: ['started' as const], by: null, on: null, at: '2026-12-17T09:00:00+00:00' } }
    await shownWith({ modes: twoModes, conversions: [{ ...aiAssistant, number: 3, branch: 'conversion/3', state: 'prepared' as const }, started, both],
      superseded: { count: 2, never_run: 1, removed: 0 } })
    await act(async () => {
      fireEvent.click(screen.getByRole('button', { name: 'Show 2 superseded conversions' }))
    })
    expect(screen.getByTestId('conversion-1').querySelector('[data-testid="conversion-superseded"]')?.textContent)
      .toBe('superseded by conversion 2, scope changed on 2026-12-16 by Ann (ann) and mode changed from mixed (every input set) to AI assistant')
    expect(screen.getByTestId('conversion-2').querySelector('[data-testid="conversion-superseded"]')?.textContent)
      .toBe('superseded by conversion 3, a new conversion started on 2026-12-17')
  })
})

describe('several owners', () => {
  const base = {
    branch: '', baseline: 'e89bc6a1', baseline_from: null, scanned_at: null, head: null, commits_beyond_inputs: 1, uncommitted: [],
    worktree: 'D:/runs/wt', prepared_at: '2026-12-18T09:00:00Z', runbook_path: 'D:/runs/RUNBOOK.md', runbook: 'r', opening_message: 'm',
    package_step: {}, left_for_agent: {}, verify_refusal: null, verification: null, verifying: false, plan: null,
    superseded_plans: [], one_engine: null, state: 'run' as const,
  }

  it("groups conversions by owner and machine, the reader's first; another machine's are read-only", async () => {
    const anns = { ...base, number: 1, branch: 'conversion/1', owner_user_id: 'ann', owner_name: 'Ann', machine: 'HOST-A' }
    const bobs = { ...base, number: 2, branch: 'conversion/2', owner_user_id: 'bob', owner_name: 'Bob', machine: 'HOST-B',
      held_on: "on Bob's machine (HOST-B)", published_at: '2026-12-18T10:00:00Z' }
    api.listConversions.mockResolvedValue({ ...conversions({ at: null, status: 'prepared', message: 'x', number: 1, jobExecutionId: null }),
      conversions: [bobs, anns], acting_owner: 'ann', has_conversion_here: true })
    render(<ConversionsPanel repositoryId="r" refreshToken={0} />)
    await act(async () => {})
    const groups = screen.getAllByTestId('conversion-group').map((g) => g.textContent ?? '')
    expect(groups[0]).toBe("Ann's conversions on HOST-A")                    // the reader's first, though numbered lower
    expect(groups[1]).toContain("Bob's conversions on HOST-B — read-only here")
    const verifyBobs = screen.getByTestId('conversion-2').querySelector('button[title*="open it from the platform there"]')
    expect(verifyBobs).not.toBeNull()
  })

  it('with no conversion of the reader on this machine, says the next action runs the full discovery', async () => {
    api.listConversions.mockResolvedValue({ ...conversions({ at: null, status: 'prepared', message: 'x', number: 1, jobExecutionId: null }),
      conversions: [], acting_owner: 'dan', has_conversion_here: false })
    render(<ConversionsPanel repositoryId="r" refreshToken={0} />)
    await act(async () => {})
    expect(screen.getByTestId('no-conversion-here').textContent).toContain('each run the full discovery on your clone')
  })
})
