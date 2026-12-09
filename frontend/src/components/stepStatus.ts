/** Skipped because the step's `when:` condition was false: it does not apply to this repository (its tech stack). */
export function isNotApplicable(step: { exit_status: string | null; skip_reason: string | null }): boolean {
  return step.exit_status === 'SKIPPED' && step.skip_reason === 'CONDITION_FALSE'
}
