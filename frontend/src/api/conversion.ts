import { api, apiUrl } from './client'
import type { ConversionEngine } from '../types/catalog'
import type {
  ConversionInstruction,
  ConversionOption,
  ConversionRemoved,
  ConversionStage,
  Conversions,
  ExtensionCheck,
  OptionSaved,
  RepositoryConversion,
  StageName,
} from '../types/conversion'

/** The repository's conversion plan (the newest, or `planId`), its units in
 * order, and the test results before and after. 409 until a plan exists. */
export function getRepositoryConversion(repositoryId: string, planId?: string) {
  const query = planId ? `?plan_id=${encodeURIComponent(planId)}` : ''
  return api.get<RepositoryConversion>(`/api/repositories/${encodeURIComponent(repositoryId)}/conversion${query}`)
}

/** An evidence file's link: the server sends it only if it still has the recorded sha256. */
export function evidenceHref(url: string) {
  return apiUrl(url)
}

/** Every conversion of the repository, newest first, and where the next one would start. */
export function listConversions(repositoryId: string) {
  return api.get<Conversions>(`/api/repositories/${encodeURIComponent(repositoryId)}/conversions`)
}

/** The conversion's instruction files for one engine, with their text: GitHub Copilot's in .github/upgrades/skills,
 * Claude Code's in .claude/skills. */
export function listConversionInstructions(repositoryId: string, number: number, engine: ConversionEngine) {
  return api.get<ConversionInstruction[]>(
    `/api/repositories/${encodeURIComponent(repositoryId)}/conversions/${number}/instructions?engine=${encodeURIComponent(engine)}`,
  )
}

/** Starts the next conversion: discovery runs, then prepares a new conversion. */
export function startNextConversion(repositoryId: string) {
  return api.post<{ job_execution_id: string }>(`/api/repositories/${encodeURIComponent(repositoryId)}/conversions`)
}

/** Verifies a conversion that has been run, as a workflow job, saying which assistant did it (recorded in
 * conversion.json and VERIFICATION.md). 409, with the reason, when refused. */
export function verifyConversion(repositoryId: string, number: number, assistant: ConversionEngine | string) {
  return api.post<{ job_execution_id: string }>(
    `/api/repositories/${encodeURIComponent(repositoryId)}/conversions/${number}/verify`,
    { assistant },
  )
}

/** Removes a superseded conversion nobody ran: its worktree and branch are deleted, its record stays, marked removed.
 * `confirm` repeats its number: the server refuses a confirmation that names another. */
export function removeSupersededConversion(repositoryId: string, number: number) {
  return api.post<{ number: number; branch: string; worktree: string; removed: ConversionRemoved }>(
    `/api/repositories/${encodeURIComponent(repositoryId)}/conversions/${number}/removal`,
    { confirm: number },
  )
}

/** The conversion options this machine offers: GitHub Copilot, Claude Code, and an enabled extension's. */
export function listConversionOptions() {
  return api.get<ConversionOption[]>('/api/conversion-options')
}

/** Chooses or changes the repository's conversion option; `version` is the choice's as shown (0 when none was made).
 * A change runs discovery, which prepares the next conversion with the new option. */
export function saveConversionOption(repositoryId: string, option: string, version: number) {
  return api.put<OptionSaved>(`/api/repositories/${encodeURIComponent(repositoryId)}/conversion-option`, { option }, { version })
}

/** Check result: the platform reads each stage's evidence in the conversion's worktree and moves its status. */
export function checkConversionStages(repositoryId: string, number: number) {
  return api.post<{ stages: ConversionStage[]; current_stage: StageName | null }>(
    `/api/repositories/${encodeURIComponent(repositoryId)}/conversions/${number}/stages/check`,
  )
}

/** Check result of an installation-specific extension's path: its post-check of the conversion's worktree, recorded
 * with the conversion. */
export function checkConversionExtension(repositoryId: string, number: number, extensionId: string) {
  return api.post<ExtensionCheck>(
    `/api/repositories/${encodeURIComponent(repositoryId)}/conversions/${number}/extensions/${encodeURIComponent(extensionId)}/check`,
  )
}

/** Redact and keep: every secret in the external preparation's refused output is replaced by where it is, the output
 * is checked again and kept; `version` is the stage's as shown. */
export function redactExternalOutput(repositoryId: string, number: number, version: number) {
  return api.post<{ stages: ConversionStage[]; current_stage: StageName | null }>(
    `/api/repositories/${encodeURIComponent(repositoryId)}/conversions/${number}/stages/external/redact`,
    undefined,
    { version },
  )
}

/** The export of every review amendment with the platform fix it suggests, as CSV. */
export function reviewAmendmentsCsvHref() {
  return apiUrl('/api/review-amendments?format=csv')
}

/** Skips a stage, with a reason; `version` is the stage's as shown (a skip from a stale copy is refused). */
export function skipConversionStage(repositoryId: string, number: number, stage: StageName, reason: string, version: number) {
  return api.post<{ stages: ConversionStage[]; current_stage: StageName | null }>(
    `/api/repositories/${encodeURIComponent(repositoryId)}/conversions/${number}/stages/${stage}/skip`,
    { reason },
    { version },
  )
}
