import { useState } from 'react'
import { ApiError } from '../../api/client'
import { baselineProjects } from '../../api/results'
import { startBaselineVerification } from '../../api/toolchain'
import { Badge, type BadgeTone } from '../../components/Badge'
import { smallPrimaryButton } from '../../components/buttonClasses'
import { PagedList } from '../../components/PagedList'
import { useToast } from '../../components/Toast'

interface StepResult { step: string; skipped: boolean; reason?: string; command?: string; exitCode?: number | null; seconds?: number; timedOut?: boolean; outputTail?: string }
interface ProjectResult {
  path: string
  status: 'passed' | 'failed' | 'blocked'
  steps: StepResult[]
  tests: { passed: number; failed: number; skipped: number; total: number } | null
  testRunner: string | null
}

const STATUS_TONE: Record<ProjectResult['status'], BadgeTone> = { passed: 'teal', failed: 'red', blocked: 'amber' }

/** The build and test run of a repository's projects of another tech stack (lifecycle step baseline-verification): started by
 * the repository's owner, on its machine, and read from the database by everyone. `summary` is the newest result's head. */
export function StackBaselinePanel({ repositoryId, stack, label, artifactId, summary, onStarted }: {
  repositoryId: string
  stack: string
  label: string
  artifactId: string | null
  summary: Record<string, unknown> | null
  onStarted: () => void
}) {
  const { showToast } = useToast()
  const [installScripts, setInstallScripts] = useState(false)
  const [starting, setStarting] = useState(false)

  async function start() {
    setStarting(true)
    try {
      await startBaselineVerification(repositoryId, stack, installScripts)
      showToast('success', 'Build and test run started. Its result appears here when it finishes.')
      onStarted()
    } catch (err) {
      showToast('error', err instanceof ApiError ? err.message : 'Could not start the run.')
    } finally {
      setStarting(false)
    }
  }

  const totals = (summary?.summary ?? null) as { projects: number; passed: number; failed: number; blocked: number; tests: { passed: number; failed: number } } | null
  return (
    <div data-testid={`stack-baseline-${stack}`} className="space-y-2">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h4 className="text-xs font-semibold uppercase tracking-wide text-neutral-400">{label} build and test</h4>
        <div className="flex items-center gap-3">
          <label className="flex items-center gap-1 text-xs text-neutral-500" title="Lets npm ci run the repository's install scripts">
            <input type="checkbox" checked={installScripts} onChange={(e) => setInstallScripts(e.target.checked)} /> Run install scripts
          </label>
          <button type="button" disabled={starting} onClick={start} className={smallPrimaryButton}>
            {starting ? 'Starting…' : 'Build and test'}
          </button>
        </div>
      </div>
      <p className="text-xs text-neutral-500">Runs the repository's own npm ci, build and test, on the machine it is registered on.</p>
      {totals && artifactId ? (
        <>
          <p className="text-xs text-neutral-700">
            {totals.projects} projects: {totals.passed} passed, {totals.failed} failed, {totals.blocked} blocked · tests {totals.tests.passed} passed, {totals.tests.failed} failed
          </p>
          <PagedList<ProjectResult> load={baselineProjects(artifactId)} resetKey={artifactId} noun="projects">
            {(visible) => (
              <ul className="space-y-1 text-xs">
                {visible.map((project) => (
                  <li key={project.path} className="rounded border border-neutral-100 px-2 py-1">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="break-all font-mono text-neutral-800">{project.path}</span>
                      <Badge tone={STATUS_TONE[project.status]}>{project.status}</Badge>
                      {project.tests && <span className="text-neutral-500">{project.tests.passed}/{project.tests.total} tests{project.testRunner ? ` (${project.testRunner})` : ''}</span>}
                    </div>
                    {project.steps.map((step) => (
                      <details key={step.step} className="mt-0.5 text-neutral-500">
                        <summary className="cursor-pointer">
                          {step.step}: {step.skipped ? `skipped, ${step.reason}` : step.timedOut ? 'timed out' : `exit ${step.exitCode} in ${step.seconds}s`}
                        </summary>
                        {step.outputTail && <pre className="mt-1 max-h-48 overflow-auto whitespace-pre-wrap rounded bg-neutral-50 p-2 font-mono">{step.outputTail}</pre>}
                      </details>
                    ))}
                  </li>
                ))}
              </ul>
            )}
          </PagedList>
        </>
      ) : (
        <p className="text-sm text-neutral-400">Not run yet.</p>
      )}
    </div>
  )
}
