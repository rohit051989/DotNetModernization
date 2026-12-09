import { act, cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { localPages } from '../../components/PagedList'
import { initialTab } from './repositoryTabs'
import { SecurityView } from './SecurityView'

const data = vi.hoisted(() => ({
  overview: {
    by_signal: [{ key: 'DEBUG_ENABLED', count: 2 }, { key: 'SQL_INJECTION', count: 1 }],
    by_rule: [{ key: 'MPS006', count: 2 }, { key: 'CA2100', count: 1 }],
    files: 2,
    already_reported: 1,
    false_alarms: 1,
    not_finished: 1,
    rules: ['CA2100', 'MPS006'],
  },
  files: [
    {
      project: 'src/Web/Web.csproj',
      path: 'src/Web/Data.cs',
      findings: [
        { line: 44, endLine: null, column: 9, member: 'Web.Data.Find(string)', ruleId: 'CA2100', signal: 'SQL_INJECTION', severity: 'warning', message: 'Review if the query string passed to SqlCommand is vulnerable', library: false },
      ],
    },
    {
      project: 'src/Web/Web.csproj',
      path: 'src/Web/Web.config',
      findings: [
        { line: 28, endLine: null, column: 1, member: null, ruleId: 'MPS006', signal: 'DEBUG_ENABLED', severity: 'warning', message: 'Debugging is turned on', library: false },
      ],
    },
  ],
  dropped: [
    { project: 'src/Web/Web.csproj', path: 'src/Web/Settings.cs', line: 12, member: null, ruleId: 'MPS008', reason: 'already_reported', detail: "Already reported by the platform as 'Secret in code' (X), so not counted twice" },
    { project: 'src/Web/Web.csproj', path: 'src/Web/Edit.aspx.cs', line: 40, member: null, ruleId: 'CA3002', reason: 'false_alarm', detail: 'Written to TextBox.Text, which ASP.NET HTML-encodes when it renders the page. Not cross-site scripting' },
  ],
  notFinished: [{ path: 'src/Big/Big.csproj', reason: "Microsoft's security rules took longer than 500 s" }],
}))

vi.mock('../../api/results', () => ({
  getSecurityOverview: () => Promise.resolve(data.overview),
  securityFiles: () => localPages(data.files, (f) => f.path),
  securityDropped: () => localPages(data.dropped, (d) => [d.path, d.detail]),
  securityNotFinished: () => localPages(data.notFinished, (p) => p.path),
  getUnusedCodeOverview: () => Promise.resolve(null),
  unusedCodeFiles: () => localPages([], () => ''),
  codeAnalysisReportUrl: () => '/report.csv',
  unusedCodeProjects: () => localPages([], () => ''),
  unusedCodeDropped: () => localPages([], () => ''),
}))

afterEach(cleanup)

const head = { summary: { findingCount: 8, securityFindingCount: 3 }, passes: { unusedCode: true, security: true } }

describe('SecurityView', () => {
  it('sums up the vulnerabilities, lists them by file in plain words, the projects not finished, and what the platform already reports only on request', async () => {
    render(<SecurityView artifactId="a" head={head} localPath={null} />)

    expect(await screen.findByText('SQL built from input · 1')).toBeTruthy()
    expect(screen.getByRole('region', { name: 'Vulnerabilities summary' }).textContent).toContain('Vulnerabilities3')
    expect(screen.getByText('with at least one vulnerability')).toBeTruthy()
    expect(screen.getByText('2 debugging on · 1 SQL built from input')).toBeTruthy()
    // Each list loads a page of its own, after the counts.
    expect(await screen.findByText('Data.Find(string)')).toBeTruthy()
    expect(screen.getByText('src/Web/Web.config')).toBeTruthy()
    expect(screen.getAllByText('debugging on').length).toBeGreaterThan(0)
    expect(screen.getByText('page or configuration')).toBeTruthy()
    expect(await screen.findByText("Microsoft's security rules took longer than 500 s")).toBeTruthy()

    expect(screen.queryByText(/Secret in code/)).toBeNull()
    await act(async () => {
      fireEvent.click(screen.getByRole('checkbox'))
    })
    expect(await screen.findByText(/Secret in code/)).toBeTruthy()
    expect(screen.getByText(/Written to TextBox\.Text/)).toBeTruthy()
    expect(screen.getByText('1 false alarm dropped')).toBeTruthy()
  })

  it('says the pass did not run rather than showing an empty list', () => {
    render(<SecurityView artifactId="a" head={{ summary: {}, passes: { unusedCode: true, security: false } }} localPath={null} />)
    expect(screen.getByText(/The security pass did not run/)).toBeTruthy()
  })
})

describe('the renamed tab', () => {
  it('opens the tab from either address it has had', () => {
    expect(initialTab('repo', 'unused-code', '')).toBe('unused-code-and-vulnerability-analysis')
    expect(initialTab('repo', 'code-analysis', '')).toBe('unused-code-and-vulnerability-analysis')
    expect(initialTab('repo', 'unused-code-and-vulnerability-analysis', '')).toBe('unused-code-and-vulnerability-analysis')
  })
})
