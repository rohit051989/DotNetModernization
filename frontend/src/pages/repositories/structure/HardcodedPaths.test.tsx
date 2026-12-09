import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import type { CategoryDecisions, HardcodedPath, HardcodedPathSummary, LlmStatus, LlmSync } from '../../../types/paths'

const DECISIONS: CategoryDecisions = {
  engagementId: 'e1',
  itemId: 'hardcoded-windows-path',
  options: [
    { id: 'path-package-with-application', name: 'Package with the application', description: null, targetDescription: null },
    { id: 'path-mount-network-storage', name: 'Mount network or object storage', description: null, targetDescription: null },
  ],
  categories: [
    { category: 'FILE_READ', categoryName: 'File Read', description: 'Static files.', resolutionId: 'path-package-with-application',
      resolutionName: 'Package with the application', source: 'category', status: 'approved', decisionId: 'd1', rationale: 'Read only',
      approverName: 'Avinash', approverRole: 'Architect', decisionDate: '2026-11-24', version: 2, paths: 4, pathExceptions: 1,
      allowed: ['path-package-with-application', 'path-mount-network-storage'], decisionNeeded: true,
      llmRecommendations: [{ resolutionId: 'path-package-with-application', name: 'Package with the application', paths: 4 }] },
  ],
}

const MAPPED: LlmStatus = {
  state: 'all-mapped', waiting: 0, mapped: 1, packId: null, engines: ['github-copilot'], folder: 'D:\\runs\\e1\\r1\\llm',
  answersFile: 'D:\\runs\\e1\\r1\\llm\\answers.json', answersPresent: false, runbooks: {}, prompt: null, lastImport: null,
  lastCheck: null, registeredHost: null,
}

const state = vi.hoisted(() => ({
  items: [] as HardcodedPath[],
  summary: { scanned: true, engagementId: 'e1', scannedAt: null, total: 0, byCategory: {}, byStatus: {} } as HardcodedPathSummary,
  llm: null as LlmStatus | null,
  sync: null as Partial<LlmSync> | 'forbidden' | null,
  syncCalls: 0,
}))
vi.mock('../../../api/paths', () => ({
  getHardcodedPathSummary: async () => state.summary,
  getPathCategories: async () => ({
    categories: [
      { id: 'FILE_READ', name: 'File Read', description: 'Static files.', recommendation: 'r' },
      { id: 'APP_RUNTIME', name: 'Application Run-time', description: 'Run time.', recommendation: 'r', decision_needed: false },
      { id: 'REVIEW', name: 'Review', description: 'Unclear.', recommendation: 'r' },
    ],
  }),
  hardcodedPathsPage: () => async () => ({ total: state.items.length, matching: state.items.length, offset: 0, items: state.items }),
  getPathCategoryDecisions: async () => DECISIONS,
  syncLlm: async () => {
    state.syncCalls += 1
    if (state.sync === 'forbidden') throw new Error('Only this repository\'s owner may do this.')
    return { result: 'unchanged', message: null, status: state.llm ?? MAPPED, ...(state.sync ?? {}) }
  },
  getLlmStatus: async () => state.llm ?? MAPPED,
}))

import { HardcodedPaths, HardcodedPathsSection } from './HardcodedPaths'
import { CategoryDecisionList } from './PathDecisions'

afterEach(() => {
  cleanup()
  state.llm = null
  state.sync = null
  state.syncCalls = 0
})

function path(over: Partial<HardcodedPath>): HardcodedPath {
  return {
    id: 'p1', sourceFile: 'src/Api/appsettings.json', line: 11, detectedPath: 'C:\\Accounts\\Content\\terms.pdf', pathType: 'WINDOWS_ABSOLUTE',
    pathTypeName: 'Windows absolute', category: 'FILE_READ', categoryName: 'File Read',
    actualUsage: 'PDF content loading (file read in FileContentMiddleware)', status: 'FAIL',
    recommendation: 'Validate resource packaging and use a configurable or application-relative location.', method: 'llm',
    codeLocations: [{ file: 'src/Api/Middleware/FileContentMiddleware.cs', line: 42, inClass: 'FileContentMiddleware', inMethod: 'InvokeAsync' }],
    targetDecision: { resolutionId: 'path-package-with-application', name: 'Package with the application', source: 'category', status: 'approved' },
    llmSuggestion: null, ...over,
  }
}

describe('HardcodedPaths', () => {
  it('shows the fields for each path, and no detected path, recommendation, line number or status', async () => {
    state.summary = { engagementId: 'e1', scanned: true, scannedAt: null, total: 2, byCategory: { FILE_READ: 1, APP_RUNTIME: 1 }, byStatus: { FAIL: 1, PASS: 1 } }
    state.items = [
      path({}),
      path({ id: 'p2', sourceFile: 'src/Api/Swagger.cs', detectedPath: 'Path.Combine(AppContext.BaseDirectory, "a.xml")',
             pathType: 'BASE_DIRECTORY', pathTypeName: 'Application base directory', category: 'APP_RUNTIME',
             categoryName: 'Application Run-time', actualUsage: 'Application folder resolved at run time', status: 'PASS',
             recommendation: 'Resolved at run time: no change needed.' }),
    ]
    render(<HardcodedPaths repositoryId="r1" refreshToken={0} />)

    expect(await screen.findByText('PDF content loading (file read in FileContentMiddleware)')).toBeTruthy()
    for (const header of ['Source file', 'Path type', 'Usage', 'Category', 'Actual usage', 'Target decision', 'LLM Suggestion']) {
      expect(screen.getByText(header)).toBeTruthy()
    }
    expect(screen.queryByText('Detected path')).toBeNull()
    expect(screen.queryByText('File location')).toBeNull()
    expect(screen.queryByText('C:\\Accounts\\Content\\terms.pdf')).toBeNull()
    expect(screen.getByTestId('hardcoded-paths-scroll').querySelector('thead')?.className).toContain('sticky')
    expect(screen.queryByText('Line')).toBeNull()
    expect(screen.queryByText('Status')).toBeNull()
    expect(screen.getByText('PDF content loading (file read in FileContentMiddleware)')).toBeTruthy()
    expect(screen.queryByText('FAIL')).toBeNull()
    expect(screen.queryByText('Recommendation')).toBeNull()       // static best practice: not shown (reviewer, 27 Nov)
    expect(screen.queryByText('Validate resource packaging and use a configurable or application-relative location.')).toBeNull()
    expect(await screen.findByText('1 File Read')).toBeTruthy()
  })

  it('shows "Not categorised yet" and the button to the waiting LLM step until the LLM has run', async () => {
    state.summary = { engagementId: 'e1', scanned: true, scannedAt: null, total: 1, byCategory: { PENDING: 1 }, byStatus: { REVIEW: 1 } }
    state.items = [path({ category: 'PENDING', categoryName: 'Not categorised yet', method: 'pending', status: 'REVIEW',
                          recommendation: 'Run the LLM categorisation for this repository.' })]
    state.llm = { ...MAPPED, state: 'waiting', waiting: 1, mapped: 0, waitingExecutionId: 'x1' }
    render(<HardcodedPaths repositoryId="r1" refreshToken={0} />)
    await waitFor(() => expect(screen.getByTestId('llm-suggestion').textContent).toBe('Run LLM category mapping'))
    expect(screen.getByText('Not categorised yet')).toBeTruthy()
    expect(await screen.findByText('1 not categorised yet')).toBeTruthy()
  })

  it("shows the LLM's category, finding, explanation and recommended action", async () => {
    state.summary = { engagementId: 'e1', scanned: true, scannedAt: null, total: 1, byCategory: { FILE_READ: 1 }, byStatus: { FAIL: 1 } }
    state.items = [path({ method: 'llm', llmSuggestion: {
      finding: 'Terms PDF read by the content middleware', explanation: 'A drive letter does not exist in a Linux container.',
      recommendedAction: 'Package the file with the application and read it from a relative path.',
      recommendedTargetDecision: 'path-package-with-application', recommendedTargetDecisionName: 'Package with the application',
      targetDecisionReason: 'The PDF is only read.', categoryReason: 'The middleware only reads the PDF.', at: '2026-11-18T10:00:00Z' } })]
    render(<HardcodedPaths repositoryId="r1" refreshToken={0} />)
    const cell = await screen.findByTestId('llm-suggestion')
    expect(cell.textContent).toContain('Finding: Terms PDF read by the content middleware')
    expect(cell.textContent).toContain('Explanation: A drive letter does not exist in a Linux container.')
    expect(cell.textContent).toContain('Recommended Action: Package the file with the application and read it from a relative path.')
    expect(cell.textContent).toContain('Recommended Target Decision: Package with the application')
    expect(cell.textContent).not.toContain('why')
    expect(screen.getByTestId('path-category').getAttribute('title')).toBe('The middleware only reads the PDF.')
    expect(screen.getByText('Package with the application', { selector: 'span[title]' }).getAttribute('title')).toBe('The PDF is only read.')
    expect(screen.getAllByText('File Read').length).toBeGreaterThan(0)
  })

  it("links each path to its code, and shows its category's target decision", async () => {
    state.summary = { engagementId: 'e1', scanned: true, scannedAt: null, total: 1, byCategory: { FILE_READ: 1 }, byStatus: { FAIL: 1 } }
    state.items = [path({ method: 'llm' })]
    render(<HardcodedPaths repositoryId="r1" refreshToken={0} />)
    expect((await screen.findByTestId('path-source')).textContent).toBe('appsettings.json:11')
    expect(screen.getByTestId('code-locations').textContent).toBe('FileContentMiddleware.cs:42in FileContentMiddleware.InvokeAsync()')
    expect(screen.getByTestId('target-decision').textContent).toBe('Package with the applicationapproved')
  })

  it('says who uses a path the C# code does not name: IIS, or a library call', async () => {
    state.summary = { engagementId: 'e1', scanned: true, scannedAt: null, total: 1, byCategory: { SECRET_LOCATION: 1 }, byStatus: { FAIL: 1 } }
    state.items = [path({ sourceFile: 'src/Api/web.config', line: 15, codeLocations: [
      { file: 'src/Api/Program.cs', line: 45, inClass: 'Program', inMethod: 'CreateHostBuilder', usedBy: 'library: AddEnterpriseVaultSecrets()' }] })]
    render(<HardcodedPaths repositoryId="r1" refreshToken={0} />)
    expect((await screen.findByTestId('used-by')).textContent).toBe('used by library: AddEnterpriseVaultSecrets()')
    expect(screen.getByTestId('code-locations').textContent).toContain('Program.cs:45')
  })

  it('shows "Not decided" where the engagement has not decided the category', async () => {
    state.summary = { engagementId: 'e1', scanned: true, scannedAt: null, total: 1, byCategory: { PENDING: 1 }, byStatus: { REVIEW: 1 } }
    state.items = [path({ category: 'PENDING', categoryName: 'Not categorised yet', method: 'pending',
                          targetDecision: { resolutionId: null, name: null, source: 'none' } })]
    render(<HardcodedPaths repositoryId="r1" refreshToken={0} />)
    expect((await screen.findByTestId('target-decision')).textContent).toBe('Not decided')
  })

  it('shows "No change needed" for a category with no decision to make', async () => {
    state.summary = { engagementId: 'e1', scanned: true, scannedAt: null, total: 1, byCategory: { APP_RUNTIME: 1 }, byStatus: { PASS: 1 } }
    state.items = [path({ category: 'APP_RUNTIME', categoryName: 'Application Run-time', status: 'PASS',
                          targetDecision: { resolutionId: null, name: null, source: 'none' } })]
    render(<HardcodedPaths repositoryId="r1" refreshToken={0} />)
    expect(await screen.findByText('No change needed')).toBeTruthy()
    expect(screen.getByTestId('target-decision').textContent).toBe('No change needed')
  })

  it('shows a decision taken by default, with no one to choose', async () => {
    state.summary = { engagementId: 'e1', scanned: true, scannedAt: null, total: 1, byCategory: { FILE_READ: 1 }, byStatus: { FAIL: 1 } }
    state.items = [path({ targetDecision: { resolutionId: 'path-mount-network-storage', name: 'Mount network or object storage', source: 'default' } })]
    render(<HardcodedPaths repositoryId="r1" refreshToken={0} />)
    expect((await screen.findByTestId('target-decision')).textContent).toBe('Mount network or object storagedefault')
  })

  it("shows a path's own decision apart from its category's", async () => {
    state.summary = { engagementId: 'e1', scanned: true, scannedAt: null, total: 1, byCategory: { FILE_READ: 1 }, byStatus: { FAIL: 1 } }
    state.items = [path({ targetDecision: { resolutionId: 'path-retain-runtime', name: 'Retain: resolved at run time', source: 'path', status: 'pending' } })]
    render(<HardcodedPaths repositoryId="r1" refreshToken={0} />)
    expect((await screen.findByTestId('target-decision')).textContent).toBe('Retain: resolved at run timependingthis path only')
  })

  it('shows the decision per category in Discovery, display only: decisions are recorded in the work list', async () => {
    state.summary = { engagementId: 'e1', scanned: true, scannedAt: null, total: 1, byCategory: { FILE_READ: 1 }, byStatus: { FAIL: 1 } }
    state.items = [path({})]
    render(<HardcodedPaths repositoryId="r1" refreshToken={0} />)
    fireEvent.click(await screen.findByText(/Decision per category/))
    const decision = await screen.findByTestId('category-decision-FILE_READ')
    expect(decision.textContent).toBe('Package with the applicationapproved')
    expect(screen.getByText('Avinash, Architect')).toBeTruthy()
    expect(screen.getByText('4 paths, 1 set per path')).toBeTruthy()
    expect(screen.getByTestId('llm-recommendation-FILE_READ').textContent).toBe('Package with the application')
    expect(screen.queryByText('Decide')).toBeNull()
    expect(screen.queryByText('Change')).toBeNull()
    expect(screen.queryByText(/Work list/)).toBeNull()
  })

  it('is a Surface section titled Hardcoded paths, counting the paths the code uses', async () => {
    state.summary = { engagementId: 'e1', scanned: true, scannedAt: null, total: 2, byCategory: { FILE_READ: 2 }, byStatus: { FAIL: 2 } }
    state.items = [path({}), path({ id: 'p2', line: 12 })]
    render(<HardcodedPathsSection repositoryId="r1" refreshToken={0} />)
    expect(await screen.findByText('Hardcoded paths')).toBeTruthy()
    expect(await screen.findByText('2 paths used in the code')).toBeTruthy()
    expect((await screen.findAllByTestId('path-source')).length).toBe(2)
  })

  it('shows each decision as "category → resolution" in the catalog, and the resolution alone elsewhere', async () => {
    render(<CategoryDecisionList engagementId="e1" refreshToken={0} editable all arrow />)
    expect((await screen.findByTestId('category-decision-FILE_READ')).textContent).toContain('File Read→Package with the application')
    cleanup()
    render(<CategoryDecisionList engagementId="e1" refreshToken={0} editable={false} />)
    expect((await screen.findByTestId('category-decision-FILE_READ')).textContent).toBe('Package with the applicationapproved')
  })

  it('checks for answers when it opens, and says how many paths wait, with the button to the waiting execution', async () => {
    state.summary = { engagementId: 'e1', scanned: true, scannedAt: null, total: 2, byCategory: { PENDING: 2 }, byStatus: { REVIEW: 2 } }
    state.items = [path({ category: 'PENDING', categoryName: 'Not categorised yet', method: 'pending' })]
    state.llm = { ...MAPPED, state: 'waiting', waiting: 2, mapped: 0, waitingExecutionId: 'x1' }
    const opened = vi.fn()
    window.addEventListener('platform:open-execution', opened)
    render(<HardcodedPaths repositoryId="r1" refreshToken={0} />)
    const banner = await screen.findByTestId('llm-banner')
    expect(banner.textContent).toContain('2 paths not categorised yet')
    expect(banner.textContent).toContain('The workflow waits at the LLM step')
    expect(state.syncCalls).toBe(1)
    fireEvent.click(within(banner).getByText('Run LLM category mapping'))
    expect((opened.mock.calls[0][0] as CustomEvent).detail).toBe('x1')         // the execution waiting at the LLM step
    window.removeEventListener('platform:open-execution', opened)
  })

  it('shows no button when no execution waits at the LLM step', async () => {
    state.summary = { engagementId: 'e1', scanned: true, scannedAt: null, total: 1, byCategory: { PENDING: 1 }, byStatus: { REVIEW: 1 } }
    state.items = [path({ category: 'PENDING', categoryName: 'Not categorised yet', method: 'pending' })]
    state.llm = { ...MAPPED, state: 'waiting', waiting: 1, mapped: 0, waitingExecutionId: null }
    render(<HardcodedPaths repositoryId="r1" refreshToken={0} />)
    const banner = await screen.findByTestId('llm-banner')
    expect(banner.textContent).toContain('A rescan runs the LLM step.')
    expect(screen.queryByText('Run LLM category mapping')).toBeNull()
  })

  it('says when the answers were just read, by which engine and model', async () => {
    state.summary = { engagementId: 'e1', scanned: true, scannedAt: null, total: 1, byCategory: { FILE_READ: 1 }, byStatus: { FAIL: 1 } }
    state.items = [path({ method: 'llm' })]
    state.sync = { result: 'imported', message: 'Imported: 1 FILE_READ',
                   status: { ...MAPPED, lastImport: { engine: 'claude-code', model: 'claude-x' } } }
    render(<HardcodedPaths repositoryId="r1" refreshToken={0} />)
    expect((await screen.findByTestId('llm-banner')).textContent).toBe('LLM answers read: 1 FILE_READ (Claude Code, claude-x).')
  })

  it('shows why the answers were refused', async () => {
    state.summary = { engagementId: 'e1', scanned: true, scannedAt: null, total: 1, byCategory: { PENDING: 1 }, byStatus: { REVIEW: 1 } }
    state.items = [path({ category: 'PENDING', categoryName: 'Not categorised yet', method: 'pending' })]
    state.llm = { ...MAPPED, state: 'refused', waiting: 1, lastCheck: { ok: false, message: 'Not imported:\nanswer 1: category x' } }
    render(<HardcodedPaths repositoryId="r1" refreshToken={0} />)
    const banner = await screen.findByTestId('llm-banner')
    expect(banner.textContent).toContain('refused; nothing was recorded')
    expect(banner.textContent).toContain('answer 1: category x')
  })

  it('only reads where the mapping stands when this person may not check for answers', async () => {
    state.summary = { engagementId: 'e1', scanned: true, scannedAt: null, total: 1, byCategory: { PENDING: 1 }, byStatus: { REVIEW: 1 } }
    state.items = [path({ category: 'PENDING', categoryName: 'Not categorised yet', method: 'pending' })]
    state.sync = 'forbidden'
    state.llm = { ...MAPPED, state: 'waiting', waiting: 1, mapped: 0 }
    render(<HardcodedPaths repositoryId="r1" refreshToken={0} />)
    expect((await screen.findByTestId('llm-banner')).textContent).toContain('1 path not categorised yet')
  })

  it('says a repository not scanned yet needs a rescan', async () => {
    state.summary = { engagementId: 'e1', scanned: false, scannedAt: null, total: 0, byCategory: {}, byStatus: {} }
    state.items = []
    render(<HardcodedPaths repositoryId="r1" refreshToken={0} />)
    expect(await screen.findByText('Not scanned for hardcoded paths yet: rescan the repository.')).toBeTruthy()
  })

  it('says so when the repository holds no hardcoded path', async () => {
    state.summary = { engagementId: 'e1', scanned: true, scannedAt: null, total: 0, byCategory: {}, byStatus: {} }
    state.items = []
    render(<HardcodedPaths repositoryId="r1" refreshToken={0} />)
    expect(await screen.findByText('No hardcoded path was found in this repository.')).toBeTruthy()
  })
})
