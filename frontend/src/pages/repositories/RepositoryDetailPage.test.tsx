import { act, cleanup, fireEvent, render, screen, within } from '@testing-library/react'
import { useEffect } from 'react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { getRepository } from '../../api/repositories'
import { ToastProvider } from '../../components/Toast'

// Each tab's content is a stand-in that counts how often it is mounted: a tab's content must load only when its tab is
// first opened, and stay loaded (hidden) after that.
const mounts = vi.hoisted(() => ({} as Record<string, number>))
function standIn(name: string) {
  return function StandIn() {
    useEffect(() => {
      mounts[name] = (mounts[name] ?? 0) + 1
    }, [])
    return <div data-testid={`content-${name}`}>{name}</div>
  }
}
vi.mock('./RepositorySurfaceSection', () => ({ RepositorySurfaceSection: standIn('surface') }))
vi.mock('./RepositoryStructureSection', () => ({ RepositoryStructureSection: standIn('projects') }))
vi.mock('./RepositoryImpactSection', () => ({ RepositoryImpactSection: standIn('impact') }))
vi.mock('./RepositoryTestsSection', () => ({ RepositoryTestsSection: standIn('tests') }))
vi.mock('./ConversionsPanel', () => ({ ConversionsPanel: standIn('conversion') }))
// The Scope tab's stand-in can make its draft unsaved, as ticking a box would, and shows how often it was discarded.
vi.mock('./RepositoryScopeSection', () => ({
  RepositoryScopeSection: ({ onDirtyChange, discardToken }: { onDirtyChange: (dirty: boolean) => void; discardToken: number }) => {
    useEffect(() => {
      mounts.scope = (mounts.scope ?? 0) + 1
    }, [])
    return (
      <div data-testid="content-scope">
        <button type="button" onClick={() => onDirtyChange(true)}>
          Untick a project
        </button>
        <span data-testid="discards">{discardToken}</span>
      </div>
    )
  },
}))
vi.mock('./UnusedCodeView', () => ({ UnusedCodeView: standIn('unused-code') }))
vi.mock('./SecurityView', () => ({ SecurityView: standIn('security') }))
vi.mock('./structure/StructureSection', () => ({ StructureSection: standIn('dependency-graph') }))
vi.mock('./StoredResultViews', () => ({
  StoredDependenciesView: standIn('dependencies'),
  StoredFingerprintView: standIn('fingerprint'),
  StoredWorkListView: standIn('work-list'),
}))
vi.mock('../workflow/artifacts/renderers', () => ({ formatBytes: (n: number) => `${n} B` }))

const artifacts = vi.hoisted(() => ({
  'item-occurrences': { data: { summary: { found: 28, possible_only_found: 0, not_checked: 0 } }, executionId: 'e', createdAt: '2026-10-23T00:00:00Z' },
  'entry-point-inventory': { data: { summary: { requestEntryPointCount: 54 } }, executionId: 'e', createdAt: '2026-10-23T00:00:00Z' },
  'dependency-assessment': {
    data: { summary: { packageCount: 77, countByOutcome: { upgrade_safe: 58, upgrade_breaking: 5 }, vulnerableCount: 2 } },
    executionId: 'e',
    createdAt: '2026-10-23T00:00:00Z',
  },
}))
const artifactReads = vi.hoisted(() => ({ refreshToken: 0 }))
vi.mock('./useLatestArtifacts', () => ({
  useLatestArtifacts: (_id: string, refreshToken: number) => {
    artifactReads.refreshToken = refreshToken
    return { artifacts, results: null, loading: false }
  },
}))
// What the backend says about ownership, for the signed-in person (app.auth.policy): set per test.
const ownership = vi.hoisted(() => ({ current: {} as Record<string, unknown> }))
const repositoryReads = vi.hoisted(() => ({ count: 0 }))
// The conversion modes configured (GET /api/conversion-modes), and the rescans asked for: set per test.
const modeState = vi.hoisted(() => ({ modes: [] as { id: string; name: string }[], last: null as null | { mode: string },
  rescans: [] as unknown[][] }))
vi.mock('../../api/repositories', () => ({
  getRepository: vi.fn(() => {
    repositoryReads.count += 1
    return Promise.resolve({
      ...ownership.current,
      id: 'r', name: 'shop', engagement_id: 'e', local_path: 'D:\\repos\\shop', source_type: 'local_path', clone_url: null, ingest_status: 'scanned',
      criticality: 'medium', clone_url_verification: 'verified', retirement_status: 'active', current_hosting_os: 'windows', target_hosting_os: 'linux',
      warnings: [], deleted_at: null, size_bytes: 1, file_count: 1,
      primary_languages: [], last_scanned_at: null, tags: [], technical_owner: null,
      ...ownership.current,
    })
  }),
  listRepositoryExecutions: () => Promise.resolve([{ id: 'x1', batch_status: 'COMPLETED', exit_status: 'COMPLETED', started_at: '2026-10-23T00:00:00Z', step_summary: { completed: 1, not_implemented: 0, total: 1 } }]),
  rescanRepository: (...args: unknown[]) => {
    modeState.rescans.push(args)
    return Promise.resolve({ job_execution_id: 'j' })
  },
  restoreRepository: vi.fn(),
  updateRepository: vi.fn(),
  verifyRepositoryPath: vi.fn(),
}))
vi.mock('../../api/conversion', () => ({
  listConversions: () => Promise.resolve({ conversions: [{ number: 1, branch: 'conversion/1', state: 'prepared' }], next: { number: 2 } }),
  listConversionModes: () => Promise.resolve({ modes: modeState.modes, asks: modeState.modes.length > 1,
    last: modeState.last ? { ...modeState.last, name: null, by: null, on: null, at: null } : null }),
}))
// How often the .NET-only summary reads were made: a React repository makes none.
const dotnetReads = vi.hoisted(() => ({ soap: 0 }))
vi.mock('../../api/results', () => ({
  getSoapSummary: () => {
    dotnetReads.soap += 1
    return Promise.reject(new Error('none'))
  },
  getCompatibilitySummary: () => Promise.reject(new Error('none')),
  // A React repository's counts: one project, three packages of which two need a change.
  projectsPage: () => () => Promise.resolve({ total: 1, matching: 1, offset: 0, items: [] }),
  stackPackagesPage: (_id: string, _stack: string, needsChange?: boolean) => () =>
    Promise.resolve({ total: needsChange ? 2 : 3, matching: 1, offset: 0, items: [] }),
  getStackCounts: () => Promise.resolve({ projects: 1, packages: 3, needs_change: 2 }),
}))
vi.mock('../../api/scope', () => ({
  getConversionScope: () => Promise.resolve({ totals: { projects: 170, kept: 158, excluded: 12, workItemsOutOfScope: 9, new: 0 } }),
}))
vi.mock('../../api/deletion', () => ({ deleteRepositoryHard: vi.fn(), getRepositoryDeletionPlan: vi.fn() }))
// Whether the repository's machine can build and test its baseline (Part P): set per test.
// The machine's Node and npm, for a React repository: set per test. `reads` counts the toolchain requests made.
const toolchain = vi.hoisted(() => ({
  current: null as Record<string, unknown> | null,
  stack: null as Record<string, unknown> | null,
  reads: { dotnet: 0, stack: 0 },
}))
vi.mock('../../api/toolchain', () => ({
  getToolchain: () => {
    toolchain.reads.dotnet += 1
    return toolchain.current ? Promise.resolve(toolchain.current) : Promise.reject(new Error('none'))
  },
  getStackToolchain: () => {
    toolchain.reads.stack += 1
    return toolchain.stack ? Promise.resolve(toolchain.stack) : Promise.reject(new Error('none'))
  },
  startBaselineVerification: vi.fn(),
}))

import { RepositoryDetailPage } from './RepositoryDetailPage'

async function open(path: string) {
  window.history.replaceState({}, '', path)
  // The app scrolls a container (AppShell's <main>), not the window: the page finds its nearest scrolling ancestor.
  render(
    <ToastProvider>
      <div data-testid="scroller" style={{ overflowY: 'auto' }}>
        <RepositoryDetailPage repositoryId="r" refreshToken={0} onBack={() => {}} onChanged={() => {}} onDeleted={() => {}} onNavigateToExecution={() => {}} />
      </div>
    </ToastProvider>,
  )
  await screen.findByRole('heading', { name: 'shop' })
  await act(async () => {})
}

const groups = () => within(screen.getByRole('tablist', { name: 'Tab groups' }))
const tabs = () => within(screen.getByRole('tablist', { name: 'Tabs' }))
const shown = () => screen.getAllByRole('tabpanel').filter((p) => !p.hidden).map((p) => p.getAttribute('aria-label'))

async function click(element: HTMLElement) {
  await act(async () => {
    fireEvent.click(element)
  })
}

async function back() {
  await act(async () => {
    window.history.back()
    await new Promise((resolve) => window.addEventListener('popstate', resolve, { once: true }))
  })
}

beforeEach(() => {
  window.localStorage.clear()
  window.sessionStorage.clear()
  for (const key of Object.keys(mounts)) delete mounts[key]
  repositoryReads.count = 0
  modeState.modes = []
  modeState.last = null
  modeState.rescans = []
})
afterEach(cleanup)

describe('RepositoryDetailPage tabs', () => {
  it('recovers from a failed status poll while the repository is still cloning', async () => {
    ownership.current = { ingest_status: 'cloning' }
    vi.useFakeTimers()
    try {
      window.history.replaceState({}, '', '/repositories/r')
      await act(async () => {
        render(<ToastProvider><RepositoryDetailPage repositoryId="r" refreshToken={0} onBack={() => {}} onChanged={() => {}}
          onDeleted={() => {}} onNavigateToExecution={() => {}} /></ToastProvider>)
      })
      expect(screen.getByRole('heading', { name: 'shop' })).toBeTruthy()
      vi.mocked(getRepository).mockRejectedValueOnce(new Error('Network unavailable'))
      await act(async () => { await vi.advanceTimersByTimeAsync(3000) })
      expect(screen.getByText('Could not load this repository.')).toBeTruthy()
      expect(screen.queryByRole('heading', { name: 'shop' })).toBeNull()

      await act(async () => { await vi.advanceTimersByTimeAsync(3000) })
      expect(screen.getByRole('heading', { name: 'shop' })).toBeTruthy()
      expect(screen.queryByText('Could not load this repository.')).toBeNull()
      expect(artifactReads.refreshToken).toBe(0)
    } finally {
      vi.useRealTimers()
      ownership.current = {}
    }
  })

  it('polls only the repository while cloning and refreshes the other data once cloning ends', async () => {
    ownership.current = { ingest_status: 'cloning' }
    vi.useFakeTimers()
    try {
      window.history.replaceState({}, '', '/repositories/r')
      await act(async () => {
        render(<ToastProvider><RepositoryDetailPage repositoryId="r" refreshToken={0} onBack={() => {}} onChanged={() => {}}
          onDeleted={() => {}} onNavigateToExecution={() => {}} /></ToastProvider>)
      })
      const before = repositoryReads.count
      await act(async () => { await vi.advanceTimersByTimeAsync(3000) })
      expect(repositoryReads.count).toBe(before + 1)
      expect(artifactReads.refreshToken).toBe(0)
      ownership.current = { ingest_status: 'scanned' }
      await act(async () => { await vi.advanceTimersByTimeAsync(3000) })
      expect(repositoryReads.count).toBe(before + 3)
      expect(artifactReads.refreshToken).toBe(1)
      await act(async () => { await vi.advanceTimersByTimeAsync(6000) })
      expect(repositoryReads.count).toBe(before + 3)
    } finally {
      vi.useRealTimers()
      ownership.current = {}
    }
  })

  it('someone else\'s repository is read-only, and every action says why', async () => {
    const why = "Only this repository's owner, Alice, or an admin may do this."
    ownership.current = { owner_name: 'Alice', owner_user_id: 'u1', registered_host: 'DEVBOX-A', can_act: false, cannot_act_reason: why, cannot_edit_reason: why,
      owners: [{ user_id: 'u1', name: 'Alice', login: 'alice', added_by: null, added_on: null, added_at: null }] }
    await open('/repositories/r')
    for (const name of ['Rescan', 'Verify path', 'Edit']) {
      const button = screen.getByRole('button', { name })
      expect(button.hasAttribute('disabled')).toBe(true)
      expect(button.getAttribute('title')).toBe(why)
    }
    // Deleting waits until it has no owner.
    expect(screen.getByRole('button', { name: 'Delete' }).getAttribute('title')).toContain('Remove every owner first')
    expect(screen.getByTestId('read-only-note').textContent).toBe(`Read-only for you: ${why}`)
    expect(screen.getByText('Owner: Alice')).toBeTruthy()
    ownership.current = {}
  })

  it('the owner\'s repository has every action enabled', async () => {
    ownership.current = { owner_name: 'Alice', owner_user_id: 'u1', registered_host: 'DEVBOX-A', can_act: true, cannot_act_reason: null, cannot_edit_reason: null }
    await open('/repositories/r')
    for (const name of ['Rescan', 'Verify path', 'Edit', 'Delete']) {
      expect(screen.getByRole('button', { name }).hasAttribute('disabled')).toBe(false)
    }
    expect(screen.queryByTestId('read-only-note')).toBeNull()
    expect(screen.queryByTestId('files-held-on')).toBeNull()
    ownership.current = {}
  })

  it('Rescan asks nothing with one conversion mode or none, and asks, pre-selected with the last choice, with several', async () => {
    ownership.current = { owner_name: 'Alice', owner_user_id: 'u1', registered_host: 'DEVBOX-A', can_act: true, cannot_act_reason: null, cannot_edit_reason: null }
    modeState.modes = [{ id: 'ai-assistant', name: 'AI assistant (GitHub Copilot and Claude Code)' }]
    await open('/repositories/r')
    await click(screen.getByRole('button', { name: 'Rescan' }))
    expect(screen.queryByTestId('rescan-conversion-mode')).toBeNull()
    expect(modeState.rescans).toEqual([['r', null]])
    cleanup()
    modeState.rescans = []
    modeState.modes = [...modeState.modes, { id: 'extension-x', name: 'Extension X' }]
    modeState.last = { mode: 'extension-x' }
    await open('/repositories/r')
    await click(screen.getByRole('button', { name: 'Rescan' }))
    const asked = screen.getByTestId('rescan-conversion-mode')
    expect((within(asked).getByLabelText('Extension X') as HTMLInputElement).checked).toBe(true)
    expect(modeState.rescans).toEqual([])                       // asks first
    await click(within(asked).getByLabelText('AI assistant (GitHub Copilot and Claude Code)'))
    await click(screen.getAllByRole('button', { name: 'Rescan' }).at(-1)!)
    expect(modeState.rescans).toEqual([['r', 'ai-assistant']])
    ownership.current = {}
  })

  it('a repository scanned on another machine says whose machine has its files', async () => {
    ownership.current = { owner_name: 'Alice', owner_user_id: 'u1', registered_host: 'DEVBOX-A', files_held_on: "on Alice's machine (DEVBOX-A)" }
    await open('/repositories/r')
    expect(screen.getByTestId('files-held-on').textContent).toContain("Scanned on Alice's machine (DEVBOX-A): its results are read from the database.")
    ownership.current = {}
  })

  it('a machine that cannot run the baseline says so in the header, before any conversion', async () => {
    toolchain.current = {
      checked: true, ready: false, summary: 'Baseline tests cannot run here: needs the .NET 8 runtime (x64)', missing: [],
      present: [], host: 'DEVBOX-A', checked_at: '2026-11-03T05:00:00+00:00', held_on: null,
    }
    await open('/repositories/r')
    expect(screen.getByTestId('toolchain-header').textContent).toBe('Baseline tests cannot run here: needs the .NET 8 runtime (x64).')
    cleanup()
    toolchain.current = { ...toolchain.current, ready: true, summary: 'Ready: this machine has what the baseline needs' }
    await open('/repositories/r')
    expect(screen.queryByTestId('toolchain-header')).toBeNull()
    toolchain.current = null
  })

  it('a React repository has only the tabs that apply to it, and a link to another opens Overview', async () => {
    ownership.current = { tech_stacks: ['npm'] }
    await open('/repositories/r')
    await click(groups().getByRole('tab', { name: 'Discovery' }))
    expect(tabs().getAllByRole('tab').map((t) => t.textContent)).toEqual(['Surface', 'Projects & fingerprint · 1 project', 'Dependencies · 2 packages to change', 'Dependency graph', 'Impact', 'Tests'])
    await click(groups().getByRole('tab', { name: 'Modernization' }))
    expect(tabs().getAllByRole('tab').map((t) => t.textContent)).toEqual(['Scope · 12 projects excluded', 'Work list · 28 work items', 'Conversion · ready'])
    // The Node and npm notice and the "Build and test" run are switched off for now (SHOW_REACT_BASELINE).
    expect(screen.queryByTestId('stack-baseline-npm')).toBeNull()
    expect(screen.queryByRole('button', { name: 'Build and test' })).toBeNull()
    cleanup()
    await open('/repositories/r/compatibility')
    expect(shown()).toEqual(['Overview'])
    expect(window.location.pathname).toBe('/repositories/r/overview')
    expect(screen.queryByText('Request entry points')).toBeNull()
    ownership.current = {}
  })

  it('a React repository shows no toolchain notice and no build and test run while the switch is off', async () => {
    ownership.current = { tech_stacks: ['npm'] }
    // Each notice would be shown if it were asked for: the .NET one says the machine is not ready, the npm one has a result.
    toolchain.current = {
      checked: true, ready: false, summary: 'Baseline tests cannot run here: needs the .NET 8 runtime (x64)', missing: [],
      present: [], host: 'DEVBOX-A', checked_at: '2026-11-03T05:00:00+00:00', held_on: null,
    }
    toolchain.stack = { checked: true, ready: false, summary: 'Node is missing', needs: [], machine: { node: null, npm: null } }
    toolchain.reads = { dotnet: 0, stack: 0 }
    dotnetReads.soap = 0
    await open('/repositories/r')
    expect(screen.queryByTestId('toolchain-header')).toBeNull()
    expect(screen.queryByTestId('toolchain-notice')).toBeNull()
    expect(screen.queryByTestId('stack-toolchain')).toBeNull()
    expect(screen.queryByTestId('stack-baseline-npm')).toBeNull()
    expect(screen.queryByRole('button', { name: 'Build and test' })).toBeNull()
    // Nothing is asked for the wrong stack, not even before the repository has loaded.
    expect(toolchain.reads).toEqual({ dotnet: 0, stack: 0 })
    expect(dotnetReads.soap).toBe(0)
    toolchain.current = null
    toolchain.stack = null
    ownership.current = {}
  })

  it('opens on Overview, alone in its group, with no second row, and names it in the address', async () => {
    await open('/repositories/r')
    expect(groups().getAllByRole('tab').map((t) => t.textContent)).toEqual(['Overview', 'Discovery', 'Modernization', 'Activity'])
    expect(screen.queryByRole('tablist', { name: 'Tabs' })).toBeNull()
    expect(shown()).toEqual(['Overview'])
    expect(window.location.pathname).toBe('/repositories/r/overview')
  })

  it('a group shows its tabs and opens its first; only the selected tab is shown', async () => {
    await open('/repositories/r')
    await click(groups().getByRole('tab', { name: 'Discovery' }))
    // A count says what it counts, or does not appear: Surface counts several things, so its label has none.
    expect(tabs().getAllByRole('tab').map((t) => t.textContent)).toEqual([
      'Surface', 'Compatibility', 'Projects & fingerprint', 'Dependencies · 63 packages to change', 'Unused code & vulnerabilities', 'Dependency graph', 'Impact',
      'Tests',
    ])
    expect(shown()).toEqual(['Surface'])
    expect(window.location.pathname).toBe('/repositories/r/surface')
    await click(groups().getByRole('tab', { name: 'Modernization' }))
    expect(tabs().getAllByRole('tab').map((t) => t.textContent)).toEqual([
      'Scope · 12 projects excluded', 'Work list · 28 work items', 'Conversion · ready',
    ])
    await click(groups().getByRole('tab', { name: 'Activity' }))
    expect(tabs().getAllByRole('tab').map((t) => t.textContent)).toEqual(['Executions · 1 run', 'Details'])
  })

  it('loads a tab only when it is first opened, and keeps it after that', async () => {
    await open('/repositories/r/surface')
    expect(mounts).toEqual({ surface: 1 })
    await click(tabs().getByRole('tab', { name: 'Tests' }))
    expect(mounts).toEqual({ surface: 1, tests: 1 })
    await click(tabs().getByRole('tab', { name: 'Surface' }))
    await click(tabs().getByRole('tab', { name: 'Tests' }))
    expect(mounts).toEqual({ surface: 1, tests: 1 })
    expect(shown()).toEqual(['Tests'])
  })

  it('each tab has its own address, and a link opens the repository on it', async () => {
    await open('/repositories/r/work-list')
    expect(shown()).toEqual(['Work list'])
    expect(groups().getByRole('tab', { name: 'Modernization' }).getAttribute('aria-selected')).toBe('true')
  })

  it('Back and Forward move between tabs', async () => {
    await open('/repositories/r/overview')
    await click(groups().getByRole('tab', { name: 'Discovery' }))
    await click(tabs().getByRole('tab', { name: 'Impact' }))
    expect(window.location.pathname).toBe('/repositories/r/impact')
    await back()
    expect(shown()).toEqual(['Surface'])
    await back()
    expect(shown()).toEqual(['Overview'])
    await act(async () => {
      window.history.forward()
      await new Promise((resolve) => window.addEventListener('popstate', resolve, { once: true }))
    })
    expect(shown()).toEqual(['Surface'])
  })

  it('an old link to a section opens its tab, and the address becomes the tab’s', async () => {
    await open('/repositories/r#repo-hierarchy')
    expect(shown()).toEqual(['Dependency graph'])
    expect(window.location.pathname + window.location.hash).toBe('/repositories/r/dependency-graph')
  })

  it('remembers each repository’s last tab', async () => {
    await open('/repositories/r/conversion')
    cleanup()
    await open('/repositories/r')
    expect(shown()).toEqual(['Conversion'])
    expect(window.location.pathname).toBe('/repositories/r/conversion')
  })

  it('each tab keeps its scroll position', async () => {
    await open('/repositories/r/surface')
    // jsdom does not keep a scroll position: give the container one.
    const page = screen.getByTestId('scroller')
    let top = 0
    Object.defineProperty(page, 'scrollTop', { configurable: true, get: () => top, set: (value: number) => (top = value) })
    page.scrollTop = 300
    await click(tabs().getByRole('tab', { name: 'Tests' }))
    expect(page.scrollTop).toBe(0)
    await click(tabs().getByRole('tab', { name: 'Surface' }))
    expect(page.scrollTop).toBe(300)
  })

  it('leaving the Scope tab with unsaved changes asks first, and discards them only when confirmed', async () => {
    await open('/repositories/r/scope')
    await click(screen.getByRole('button', { name: 'Untick a project' }))
    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(false)
    await click(tabs().getByRole('tab', { name: 'Work list · 28 work items' }))
    expect(confirm).toHaveBeenCalledWith('The scope has unsaved changes. Leave the Scope tab and discard them?')
    expect(shown()).toEqual(['Scope'])
    expect(screen.getByTestId('discards').textContent).toBe('0')
    confirm.mockReturnValue(true)
    await click(tabs().getByRole('tab', { name: 'Work list · 28 work items' }))
    expect(shown()).toEqual(['Work list'])
    expect(screen.getByTestId('discards').textContent).toBe('1')
    // Nothing unsaved any more: leaving again does not ask.
    confirm.mockClear()
    await click(tabs().getByRole('tab', { name: 'Scope · 12 projects excluded' }))
    await click(tabs().getByRole('tab', { name: 'Conversion · ready' }))
    expect(confirm).not.toHaveBeenCalled()
    confirm.mockRestore()
  })

  it('Overview’s key figures each open their tab', async () => {
    await open('/repositories/r')
    const figures = within(screen.getByRole('region', { name: 'Key figures' }))
    expect(figures.getByText('Work items').parentElement?.textContent).toContain('28')
    await click(figures.getByText('Dependencies needing change').closest('button')!)
    expect(shown()).toEqual(['Dependencies'])
    expect(window.location.pathname).toBe('/repositories/r/dependencies')
  })
})
