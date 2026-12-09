/** Phase boundaries by lifecycle_step_no — 17-LIFECYCLE-STEPS.md v2.8's four
 * section headers. Static and fixed: renumbering the register (42 steps since
 * path-classification took 8, unused-code-and-vulnerability-analysis 9 and path-category-llm 12) is a
 * "changing this file" event per that doc, not something derived at runtime. */
export interface Phase {
  name: string
  min: number
  max: number
}

export const PHASES: Phase[] = [
  { name: 'Phase 0 — Repository discovery', min: 1, max: 15 },
  { name: 'Phase 0b — Estate consolidation', min: 16, max: 18 },
  { name: 'Track A — Dev track (per application)', min: 19, max: 33 },
  { name: 'Track B — DevOps track (per wave)', min: 34, max: 42 },
]

export const UNASSIGNED_PHASE_NAME = 'Unassigned'

export function phaseForStep(lifecycleStepNo: number | null): string {
  if (lifecycleStepNo === null) return UNASSIGNED_PHASE_NAME
  const phase = PHASES.find((p) => lifecycleStepNo >= p.min && lifecycleStepNo <= p.max)
  return phase?.name ?? UNASSIGNED_PHASE_NAME
}
