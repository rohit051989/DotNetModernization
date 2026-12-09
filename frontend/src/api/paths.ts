import { api } from './client'
import { pages } from './results'
import type {
  CategoryDecisions,
  HardcodedPath,
  HardcodedPathSummary,
  LlmStatus,
  LlmSync,
  PathCategory,
} from '../types/paths'

function base(repositoryId: string) {
  return `/api/repositories/${encodeURIComponent(repositoryId)}/hardcoded-paths`
}

/** The path types, categories and statuses (backend/app/paths/path_categories.json). */
export function getPathCategories() {
  return api.get<{ categories: PathCategory[] }>('/api/path-categories')
}

/** Whether the repository was scanned for hardcoded paths, and how many of each category it holds. */
export function getHardcodedPathSummary(repositoryId: string) {
  return api.get<HardcodedPathSummary>(`${base(repositoryId)}/summary`)
}

/** The repository's hardcoded paths with their path type and category, a page at a time, by file and line. */
export const hardcodedPathsPage = (repositoryId: string) => pages<HardcodedPath>(base(repositoryId))

/** The decision for each category of hardcoded path in an engagement (one catalog item plus one category is one
 * decision): the engagement's choice (none until it chooses), and the resolutions it may choose from. */
export function getPathCategoryDecisions(engagementId: string) {
  return api.get<CategoryDecisions>(`/api/engagements/${encodeURIComponent(engagementId)}/path-category-decisions`)
}

/** Where the repository's LLM category mapping stands, with its runbooks and prompt. */
export function getLlmStatus(repositoryId: string) {
  return api.get<LlmStatus>(`${base(repositoryId)}/llm`)
}

/** Check for answers: reads the agent's answers.json when it is new (the owner's, on its own machine). */
export function syncLlm(repositoryId: string) {
  return api.post<LlmSync>(`${base(repositoryId)}/llm/sync`)
}

/** Prepares the LLM pack again, for the paths waiting now. */
export function prepareLlm(repositoryId: string) {
  return api.post<LlmStatus>(`${base(repositoryId)}/llm/prepare`)
}
