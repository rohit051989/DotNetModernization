import { api, apiUrl } from './client'
import type { ConversionEngine } from '../types/catalog'
import type { ConversionStage, Conversions, RepositoryConversion, StageName } from '../types/conversion'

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

/** Check result: the platform reads each stage's evidence in the conversion's worktree and moves its status. */
export function checkConversionStages(repositoryId: string, number: number) {
  return api.post<{ stages: ConversionStage[]; current_stage: StageName | null }>(
    `/api/repositories/${encodeURIComponent(repositoryId)}/conversions/${number}/stages/check`,
  )
}

/** Skips a stage, with a reason; `version` is the stage's as shown (a skip from a stale copy is refused). */
export function skipConversionStage(repositoryId: string, number: number, stage: StageName, reason: string, version: number) {
  return api.post<{ stages: ConversionStage[]; current_stage: StageName | null }>(
    `/api/repositories/${encodeURIComponent(repositoryId)}/conversions/${number}/stages/${stage}/skip`,
    { reason },
    { version },
  )
}
