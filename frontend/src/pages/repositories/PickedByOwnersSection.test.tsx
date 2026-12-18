import { act, cleanup, fireEvent, render, screen, within } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { ToastProvider } from '../../components/Toast'
import type { ConversionScope, PickedByOwners, PickedConversion } from '../../types/scope'

/** The Scope tab's "Picked by owners" (app.results.picked): a repository with two owners, Ann and Bob, each on their own
 * machine. Ann's conversion 1 was superseded by her 3, which is in progress; Bob's 2 is verified and his 4 is prepared,
 * with Lib left out. Read as Ann, then as Bob. */

const APP = 'src/App/App.csproj'
const LIB = 'src/Lib/Lib.csproj'
const TOOLS = 'src/Tools/Tools.csproj'

function scope(): ConversionScope {
  const project = (name: string, path: string) => ({ path, name, solutions: ['Shop.sln'], dependsOn: [], workItems: 0, excluded: false, new: false })
  return {
    version: 1, saved: null, treatment: 'leave_untouched',
    solutions: [{ path: 'Shop.sln', name: 'Shop', projects: [APP, LIB, TOOLS] }],
    projects: [project('App', APP), project('Lib', LIB), project('Tools', TOOLS)],
    gone: [], totals: { projects: 3, kept: 3, excluded: 0, workItemsOutOfScope: 0, new: 0 },
    on_save: { prepares: 5, supersedes: 4, refused: null, note: '' },
  }
}

function row(number: number, owner: string, machine: string, status: PickedConversion['status'], projects: string[],
  more: Partial<PickedConversion> = {}): PickedConversion {
  return {
    number, owner_user_id: owner === 'Ann' ? 'ann-id' : 'bob-id', owner_name: owner, machine, mode: 'ai-assistant',
    mode_name: 'AI assistant', status, verdict: null, projects, card_status: null,
    stages: [{ stage: 'review', name: 'Review', status: 'waiting' }, { stage: 'conversion', name: 'Conversion', status: 'waiting' }],
    created_at: `2026-12-1${number}T09:00:00Z`, as_of: owner === 'Ann' ? '2026-12-18T10:00:00Z' : '2026-12-18T11:00:00Z', ...more,
  }
}

function picked(viewer: 'ann-id' | 'bob-id'): PickedByOwners {
  return {
    owners: [
      { owner_user_id: 'ann-id', owner_name: 'Ann', machine: 'HOST-A', conversions: [
        row(3, 'Ann', 'HOST-A', { key: 'in_progress', label: 'in progress', detail: 'a stage started' }, [APP, LIB],
          { stages: [{ stage: 'review', name: 'Review', status: 'in_progress' }, { stage: 'conversion', name: 'Conversion', status: 'waiting' }] }),
        row(1, 'Ann', 'HOST-A', { key: 'superseded', label: 'superseded by conversion 3', detail: 'scope changed', by: 3 }, [APP, LIB, TOOLS]),
      ] },
      { owner_user_id: 'bob-id', owner_name: 'Bob', machine: 'HOST-B', conversions: [
        row(4, 'Bob', 'HOST-B', { key: 'prepared', label: 'prepared (not run)' }, [APP]),
        row(2, 'Bob', 'HOST-B', { key: 'verified', label: 'verified: pass' }, [APP, LIB], { verdict: 'pass' }),
      ] },
    ],
    current: [
      { owner_user_id: 'bob-id', owner_name: 'Bob', number: 4, projects: [APP] },
      { owner_user_id: 'ann-id', owner_name: 'Ann', number: 3, projects: [APP, LIB] },
    ],
    viewer_user_id: viewer,
  }
}

const server = vi.hoisted(() => ({ picked: null as unknown, save: vi.fn() }))
vi.mock('../../api/scope', () => ({
  getConversionScope: () => Promise.resolve(scope()),
  getPickedByOwners: () => Promise.resolve(server.picked),
  saveConversionScope: (...args: unknown[]) => server.save(...args),
}))
vi.mock('../../api/repositories', () => ({ rescanRepository: vi.fn() }))
vi.mock('../../api/conversion', () => ({
  listConversionModes: () => Promise.resolve({ modes: [], asks: false, last: null }),
}))

import { RepositoryScopeSection } from './RepositoryScopeSection'
import { linkedConversion } from './ConversionsPanel'

async function open(viewer: 'ann-id' | 'bob-id') {
  server.picked = picked(viewer)
  await act(async () => {
    render(
      <ToastProvider>
        <RepositoryScopeSection repositoryId="r" refreshToken={0} refusal={null} />
      </ToastProvider>,
    )
  })
}

const section = () => screen.getByTestId('picked-by-owners')
const marksOf = (path: string) => within(screen.getByTestId(`scope-project:${path}`)).queryAllByTestId('picked-by').map((m) => m.textContent)

beforeEach(() => {
  window.history.replaceState({}, '', '/repositories/r/scope')
})

afterEach(() => {
  cleanup()
  vi.clearAllMocks()
})

describe('Picked by owners', () => {
  it('groups the conversions by owner and machine, each with its status, stages, verdict and as of', async () => {
    await open('ann-id')
    const groups = within(section()).getAllByTestId(/^picked-group:/).map((g) => g.dataset.testid)
    expect(groups).toEqual(['picked-group:Ann', 'picked-group:Bob'])
    const ann = within(section()).getByTestId('picked-group:Ann')
    expect(ann.textContent).toContain('on HOST-A')
    expect(within(ann).getAllByTestId(/^picked-row-/).map((r) => r.dataset.testid)).toEqual(['picked-row-3'])   // 1 hidden
    const status = (n: number) => within(screen.getByTestId(`picked-row-${n}`)).getByTestId('picked-status').textContent
    expect(status(3)).toBe('in progress')
    expect(status(4)).toBe('prepared (not run)')
    expect(status(2)).toBe('verified: pass')
    expect(within(screen.getByTestId('picked-row-3')).getByTestId('picked-stages').textContent).toContain('Review: in progress')
    expect(screen.getByTestId('picked-row-2').textContent).toContain('pass')
    expect(within(screen.getByTestId('picked-row-4')).getByTestId('picked-as-of').textContent)
      .toBe(new Date('2026-12-18T11:00:00Z').toLocaleString())
  })

  it('lists only the included projects, as a count that expands', async () => {
    await open('ann-id')
    const bob4 = screen.getByTestId('picked-row-4')
    expect(within(bob4).queryByTestId('picked-projects')).toBeNull()
    await act(async () => {
      fireEvent.click(within(bob4).getByRole('button', { name: '1 project' }))
    })
    expect(within(bob4).getByTestId('picked-projects').textContent).toBe(APP)                 // Lib, left out, is not listed
  })

  it('hides the superseded conversion until toggled, then says what superseded it and why', async () => {
    await open('ann-id')
    expect(screen.queryByTestId('picked-row-1')).toBeNull()
    await act(async () => {
      fireEvent.click(screen.getByTestId('picked-toggle'))
    })
    const one = screen.getByTestId('picked-row-1')
    expect(within(one).getByTestId('picked-status').textContent).toBe('superseded by conversion 3')
    expect(one.textContent).toContain('scope changed')
    expect(screen.getByTestId('picked-toggle').textContent).toBe('Hide 1 superseded or removed conversion')
  })

  it("marks the other owner's picked projects in the tree for each reader, and never stops a selection", async () => {
    await open('ann-id')
    expect(marksOf(APP)).toEqual(['picked by Bob in conversion 4'])
    expect(marksOf(LIB)).toEqual([])                                   // Ann's own pick is not marked for her
    expect(marksOf(TOOLS)).toEqual([])
    const box = screen.getByRole('checkbox', { name: 'Project App' }) as HTMLInputElement
    expect(box.disabled).toBe(false)
    await act(async () => {
      fireEvent.click(box)
    })
    expect(box.checked).toBe(false)                                    // information only
    cleanup()

    await open('bob-id')
    expect(marksOf(APP)).toEqual(['picked by Ann in conversion 3'])
    expect(marksOf(LIB)).toEqual(['picked by Ann in conversion 3'])
    expect(marksOf(TOOLS)).toEqual([])                                 // only in Ann's superseded 1
  })

  it('every owner who picked a project is named, when a third person reads it', async () => {
    server.picked = { ...picked('ann-id'), viewer_user_id: 'admin-id' }
    await act(async () => {
      render(<ToastProvider><RepositoryScopeSection repositoryId="r" refreshToken={0} refusal={null} /></ToastProvider>)
    })
    expect(marksOf(APP)).toEqual(['picked by Bob in conversion 4', 'picked by Ann in conversion 3'])
  })

  it('each row links to its conversion on the Conversion tab', async () => {
    await open('ann-id')
    const popped = vi.fn()
    window.addEventListener('popstate', popped)
    const link = screen.getByTestId('picked-link-4') as HTMLAnchorElement
    expect(link.getAttribute('href')).toBe('/repositories/r/conversion#conversion-4')
    await act(async () => {
      fireEvent.click(link)
    })
    window.removeEventListener('popstate', popped)
    expect(window.location.pathname).toBe('/repositories/r/conversion')
    expect(window.location.hash).toBe('#conversion-4')
    expect(popped).toHaveBeenCalledTimes(1)                            // the page follows the address to the tab
    expect(linkedConversion(window.location.hash)).toBe(4)             // and the Conversion tab opens conversion 4
    expect(linkedConversion('#something-else')).toBeNull()
  })
})
