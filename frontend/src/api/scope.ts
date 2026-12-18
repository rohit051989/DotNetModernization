import { api } from './client'
import type { ConversionScope, PickedByOwners, ScopeSaved } from '../types/scope'

/** The repository's conversion scope: its solutions and projects, which are excluded, and the totals. */
export function getConversionScope(repositoryId: string) {
  return api.get<ConversionScope>(`/api/repositories/${encodeURIComponent(repositoryId)}/scope`)
}

/** Saves the scope: every project left out, and why. Refused (422 SCOPE_INVALID) with every problem listed, or when
 * someone else saved first (409 STALE_COPY). `version`: the scope's version the edit was made on. `mode`: the conversion
 * mode the next conversion is prepared in, when modes are configured. */
export function saveConversionScope(repositoryId: string, excluded: string[], reason: string | null, version: number,
  mode?: string | null) {
  return api.put<ScopeSaved>(`/api/repositories/${encodeURIComponent(repositoryId)}/scope`,
    { excluded, reason, ...(mode ? { mode } : {}) }, { version })
}

/** What each owner has picked: every conversion of the repository by owner and machine, from the database. */
export function getPickedByOwners(repositoryId: string) {
  return api.get<PickedByOwners>(`/api/repositories/${encodeURIComponent(repositoryId)}/scope/picked`)
}
