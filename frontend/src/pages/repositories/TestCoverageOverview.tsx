import { useEffect, useState } from 'react'
import { solutionMembers, solutionsPage, testCoverageProjects } from '../../api/results'
import type { PageLoader } from '../../components/PagedList'
import type { ProjectCoverage } from '../../types/tests'

/** The Tests tab's overview for executives: overall coverage, a pie per solution and per project, and test presence
 * by project. Coverage here = files with testable logic that have at least one test (test-coverage-assessment's
 * buckets); a project with no testable logic has no percentage. Overall and per solution = the average of the project
 * percentages. */

interface SolutionRow { id: string; name: string }
interface MemberRow { relative_path: string | null }

interface ProjectPct {
  path: string
  name: string
  has: number
  miss: number
  none: number
  files: number
  testable: number
  pct: number | null
}

interface SolutionPct { name: string; projects: ProjectPct[]; pct: number | null; testable: number }

const PIE = ['#257de0', '#f47230', '#00b894', '#f2a600', '#ee7fac', '#008a17', '#6a4ce2', '#ec4647']
const DARK_LABEL = new Set([3]) // the yellow slot takes dark text

async function all<T>(load: PageLoader<T>): Promise<T[]> {
  const out: T[] = []
  for (let offset = 0; ; offset += 500) {
    const page = await load('', offset, 500)
    out.push(...page.items)
    if (page.items.length === 0 || out.length >= page.matching) return out
  }
}

const shortName = (path: string) => path.split('/').pop()!.replace(/\.csproj$/, '')
const average = (values: number[]) => (values.length ? values.reduce((a, b) => a + b, 0) / values.length : null)
const r0 = (v: number) => Math.round(v)

function arcPath(cx: number, r: number, a0: number, a1: number) {
  const x0 = cx + r * Math.sin(a0), y0 = cx - r * Math.cos(a0), x1 = cx + r * Math.sin(a1), y1 = cx - r * Math.cos(a1)
  return `M${cx} ${cx}L${x0} ${y0}A${r} ${r} 0 ${a1 - a0 > Math.PI ? 1 : 0} 1 ${x1} ${y1}Z`
}

/** One pie: slice size = the item's share of testable files, the number on it = the item's coverage %. */
function Pie({ items }: { items: { name: string; weight: number; pct: number; detail: string }[] }) {
  const size = 180, cx = size / 2, r = cx - 2
  const total = items.reduce((a, i) => a + i.weight, 0) || 1
  let angle = 0
  return (
    <div className="flex flex-wrap items-center gap-5">
      <svg width={size} height={size} viewBox={`0 0 ${size} ${size}`} role="img"
        aria-label={items.map((i) => `${i.name} ${r0(i.pct)}%`).join(', ')}>
        {items.length === 1 ? (
          <g>
            <title>{`${items[0].name}: ${r0(items[0].pct)}% · ${items[0].detail}`}</title>
            <circle cx={cx} cy={cx} r={r} fill={PIE[0]} />
            <text x={cx} y={cx + 10} textAnchor="middle" fontSize="28" fontWeight="700" fill="#fff">{r0(items[0].pct)}%</text>
          </g>
        ) : (
          items.map((item, i) => {
            const a0 = angle, a1 = angle + (item.weight / total) * 2 * Math.PI
            angle = a1
            const mid = (a0 + a1) / 2, lr = r * 0.62
            return (
              <g key={item.name}>
                <title>{`${item.name}: ${r0(item.pct)}% · ${item.detail}`}</title>
                <path d={arcPath(cx, r, a0, a1)} fill={PIE[i % PIE.length]} stroke="#fff" strokeWidth="2" />
                {a1 - a0 > 0.45 && (
                  <text x={cx + lr * Math.sin(mid)} y={cx - lr * Math.cos(mid) + 4} textAnchor="middle" fontSize="12"
                    fontWeight="700" fill={DARK_LABEL.has(i % PIE.length) ? '#0b0b0b' : '#fff'}>{r0(item.pct)}%</text>
                )}
              </g>
            )
          })
        )}
      </svg>
      <ul className="min-w-[200px] space-y-1 text-xs">
        {items.map((item, i) => (
          <li key={item.name} className="grid grid-cols-[10px_minmax(0,1fr)_auto] items-center gap-2" title={item.detail}>
            <i className="h-2.5 w-2.5 rounded-sm" style={{ background: PIE[i % PIE.length] }} />
            <span className="truncate text-neutral-700">{item.name}</span>
            <b className="tabular-nums text-neutral-900">{r0(item.pct)}%</b>
          </li>
        ))}
      </ul>
    </div>
  )
}

/** Source files per project: has tests, missing tests, no testable logic; most missing first. */
function Presence({ projects }: { projects: ProjectPct[] }) {
  const max = Math.max(5, ...projects.map((p) => p.files))
  const rows = [...projects].sort((a, b) => b.miss - a.miss || b.files - a.files)
  const parts = (p: ProjectPct) => [
    ['bg-[#257de0] text-white', 'Has tests', p.has],
    ['bg-[#dc3c3d] text-white', 'Missing tests', p.miss],
    ['bg-neutral-300 text-neutral-900', 'No testable logic', p.none],
  ] as const
  return (
    <div>
      {rows.map((p) => (
        <div key={p.path} className="my-2 grid grid-cols-[160px_minmax(0,1fr)_40px] items-center gap-3">
          <div className="min-w-0" title={p.path}>
            <div className="truncate text-xs text-neutral-800">{p.name}</div>
            <div className="text-[11px] text-neutral-400">{p.pct === null ? 'no logic to test' : `${r0(p.pct)}% coverage`}</div>
          </div>
          <div className="flex h-[18px] gap-0.5" style={{ width: `${(p.files / max) * 100}%` }}
            title={`${p.has} has tests · ${p.miss} missing tests · ${p.none} no testable logic`}>
            {parts(p).map(([cls, label, n]) => n > 0 && (
              <div key={label} className={`flex items-center overflow-hidden pl-1.5 text-[11px] font-semibold last:rounded-r ${cls}`}
                style={{ flex: `${n} 1 0` }}>{n / max > 0.07 ? n : ''}</div>
            ))}
          </div>
          <div className="text-right text-xs font-semibold tabular-nums">{p.files}</div>
        </div>
      ))}
      <div className="mt-2 flex flex-wrap gap-4 text-[11px] text-neutral-500">
        <span className="inline-flex items-center gap-1.5"><i className="h-2.5 w-2.5 rounded-sm bg-[#257de0]" />Has tests</span>
        <span className="inline-flex items-center gap-1.5"><i className="h-2.5 w-2.5 rounded-sm bg-[#dc3c3d]" />Missing tests</span>
        <span className="inline-flex items-center gap-1.5"><i className="h-2.5 w-2.5 rounded-sm bg-neutral-300" />No testable logic</span>
      </div>
    </div>
  )
}

export function TestCoverageOverview({ repositoryId, refreshToken }: { repositoryId: string; refreshToken: number }) {
  const [state, setState] = useState<'loading' | 'ready' | 'error'>('loading')
  const [projects, setProjects] = useState<ProjectPct[]>([])
  const [solutions, setSolutions] = useState<SolutionPct[]>([])

  useEffect(() => {
    let cancelled = false
    setState('loading')
    ;(async () => {
      const rows = await all(testCoverageProjects(repositoryId) as unknown as PageLoader<ProjectCoverage>)
      const projs: ProjectPct[] = rows.map((p) => {
        const testable = p.has_tests + p.missing_tests
        return {
          path: p.project_path, name: shortName(p.project_path), has: p.has_tests, miss: p.missing_tests,
          none: p.no_testable_logic, files: p.files, testable, pct: testable ? (p.has_tests * 100) / testable : null,
        }
      })
      const sols = await all(solutionsPage(repositoryId) as unknown as PageLoader<SolutionRow>)
      const solPcts: SolutionPct[] = []
      for (const s of sols) {
        const members = await all(solutionMembers(repositoryId, s.id) as unknown as PageLoader<MemberRow>)
        const paths = new Set(members.map((m) => m.relative_path).filter(Boolean))
        const scored = projs.filter((p) => paths.has(p.path) && p.pct !== null)
        solPcts.push({ name: s.name, projects: scored, pct: average(scored.map((p) => p.pct!)),
          testable: scored.reduce((a, p) => a + p.testable, 0) })
      }
      if (!cancelled) {
        setProjects(projs)
        setSolutions(solPcts.filter((s) => s.pct !== null))
        setState('ready')
      }
    })().catch(() => { if (!cancelled) setState('error') })
    return () => { cancelled = true }
  }, [repositoryId, refreshToken])

  if (state === 'loading') return <div className="h-24 animate-pulse rounded bg-neutral-100" />
  if (state === 'error') return <p className="text-sm text-red-600">Could not load the coverage overview.</p>

  const scored = projects.filter((p) => p.pct !== null)
  const overall = average(scored.map((p) => p.pct!))
  if (overall === null) return null

  return (
    <div className="space-y-3">
      <div className="rounded-lg border border-neutral-200 bg-white px-5 py-4">
        <div className="text-xs font-semibold text-neutral-500">Overall repository coverage</div>
        <div className="text-5xl font-bold tracking-tight text-neutral-900">{r0(overall)}%</div>
        <div className="mt-1 text-[11px] text-neutral-400">coverage = share of files with logic that have at least one test</div>
      </div>
      <div className="grid gap-3 lg:grid-cols-2">
        <div className="rounded-lg border border-neutral-200 bg-white px-5 py-4">
          <h4 className="text-sm font-semibold text-neutral-900">Coverage by solution</h4>
          <p className="mb-3 text-xs text-neutral-500">
            {solutions.length === 1 ? '1 solution in this repository' : `${solutions.length} solutions`} · average of its project percentages
          </p>
          {solutions.length ? (
            <Pie items={solutions.map((s) => ({ name: s.name, weight: s.testable, pct: s.pct!, detail: `${s.projects.length} projects` }))} />
          ) : <p className="text-xs text-neutral-400">No solution with testable projects.</p>}
          <p className="mt-3 text-[11px] text-neutral-400">Slice size = share of testable files; the number is that solution's coverage %.</p>
        </div>
        <div className="rounded-lg border border-neutral-200 bg-white px-5 py-4">
          <h4 className="text-sm font-semibold text-neutral-900">Coverage by project</h4>
          <p className="mb-3 text-xs text-neutral-500">Each source project's coverage %</p>
          <Pie items={[...scored].sort((a, b) => b.testable - a.testable)
            .map((p) => ({ name: p.name, weight: p.testable, pct: p.pct!, detail: `${p.has} of ${p.testable} files with tests` }))} />
          <p className="mt-3 text-[11px] text-neutral-400">Slice size = share of testable files; the number is that project's coverage %.</p>
        </div>
      </div>
      <div className="rounded-lg border border-neutral-200 bg-white px-5 py-4">
        <h4 className="text-sm font-semibold text-neutral-900">Test presence by project</h4>
        <p className="mb-2 text-xs text-neutral-500">Source files per project · most missing first</p>
        <Presence projects={projects} />
      </div>
    </div>
  )
}
