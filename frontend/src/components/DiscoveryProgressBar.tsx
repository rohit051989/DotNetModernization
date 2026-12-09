import type { DashboardStepBrief } from '../types/dashboard'
import { isNotApplicable } from './stepStatus'

interface Segment {
  tone: string
  title: string
}

interface DiscoveryProgressBarProps {
  steps: DashboardStepBrief[]
  stepsTotal: number
  /** Deep-links to the execution's detail — 20-WORKFLOW-OBSERVABILITY-UI.md
   * Part C: "the discovery progress bar links to the latest execution
   * detail. Each segment tooltips with its step name and status." */
  onClick?: () => void
}

const SKIP_REASON_TITLES: Record<string, string> = {
  POLICY_DISABLED_GLOBAL: 'disabled globally',
  POLICY_DISABLED_ENGAGEMENT: 'disabled for this engagement',
  TIER_NOT_APPLICABLE: 'not applicable for this tier',
  UPSTREAM_SKIPPED: 'skipped — upstream step skipped',
  CASCADED_POLICY: 'skipped — cascaded from a disabled step',
}

function segmentFor(step: DashboardStepBrief): Segment {
  if (step.exit_status === 'SKIPPED') {
    const reason = step.skip_reason ? (SKIP_REASON_TITLES[step.skip_reason] ?? 'skipped') : 'skipped'
    return {
      tone: 'border border-dashed border-violet-400 bg-violet-50',
      title: `${step.display_name} — ${reason}`,
    }
  }
  if (step.batch_status === 'FAILED') {
    return { tone: 'bg-red-500', title: `${step.display_name} — failed` }
  }
  if (step.batch_status === 'WAITING') {
    return { tone: 'bg-amber-400', title: `${step.display_name} — waiting (paused until its answers are written)` }
  }
  if (step.batch_status === 'STARTED' || step.batch_status === 'STARTING') {
    return { tone: 'animate-pulse bg-amber-400', title: `${step.display_name} — running` }
  }
  if (step.exit_status === 'NOT_IMPLEMENTED') {
    return {
      tone: 'bg-[repeating-linear-gradient(45deg,#d4d4d4,#d4d4d4_3px,#e5e5e5_3px,#e5e5e5_6px)]',
      title: `${step.display_name} — not implemented yet`,
    }
  }
  if (step.exit_status === 'COMPLETED') {
    return { tone: 'bg-emerald-500', title: `${step.display_name} — completed` }
  }
  return { tone: 'bg-neutral-200', title: `${step.display_name} — ${step.batch_status.toLowerCase()}` }
}

/** One segment per lifecycle step, in flow order — completed green,
 * not-implemented grey hatched, failed red, running amber pulsing, waiting (paused) amber, pending
 * (not yet reached, no row at all) empty. At a glance it shows which steps
 * are real and which are stubs — see 16-DASHBOARD-SPEC.md Band 2. */
export function DiscoveryProgressBar({ steps: allSteps, stepsTotal: allTotal, onClick }: DiscoveryProgressBarProps) {
  // Steps that do not apply to the repository (a false `when:` condition) are left out, and out of the total.
  const steps = allSteps.filter((s) => !isNotApplicable(s))
  const stepsTotal = allTotal - (allSteps.length - steps.length)
  const pending = Math.max(0, stepsTotal - steps.length)
  const segments: Segment[] = [
    ...steps.map(segmentFor),
    ...Array.from({ length: pending }, () => ({ tone: 'bg-neutral-100', title: 'Pending' })),
  ]
  const completedCount = steps.filter((s) => s.exit_status === 'COMPLETED').length

  const Wrapper = onClick ? 'button' : 'div'
  return (
    <Wrapper
      type={onClick ? 'button' : undefined}
      onClick={onClick}
      className={`flex h-2 w-full min-w-[90px] gap-0.5 ${onClick ? 'cursor-pointer' : ''}`}
      role="img"
      aria-label={`${completedCount} of ${stepsTotal} steps complete`}
    >
      {segments.map((segment, index) => (
        <div key={index} title={segment.title} className={`h-full flex-1 rounded-sm ${segment.tone}`} />
      ))}
    </Wrapper>
  )
}
