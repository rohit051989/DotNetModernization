/** A repository's conversion scope (36-COPILOT-ENHANCED-CONVERSION.md Part O): which of its projects its conversions
 * cover. The project is the unit; a solution is a shortcut for its projects. */

export interface ScopeProject {
  /** Relative to the repository: the project's identity in the scope. */
  path: string
  name: string
  /** The solutions that contain it. */
  solutions: string[]
  /** The projects it references. */
  dependsOn: string[]
  /** Work items found in it, counted as the work list counts them. */
  workItems: number
  excluded: boolean
  /** Discovered after the scope was saved: in scope by default. */
  new: boolean
  /** A test project, recognised by what it references (a test framework). */
  isTest?: boolean
}

export interface ScopeSolution {
  path: string
  name: string
  projects: string[]
}

export interface ConversionScope {
  /** Whose scope this is: each owner has their own (the reader's when they own the repository, else its first owner's). */
  owner?: { userId: string; name: string | null } | null
  /** 0 when no scope was ever saved: every project is in scope. */
  version: number
  saved: { by: string; on: string | null; at: string; reason: string | null } | null
  treatment: 'leave_untouched'
  solutions: ScopeSolution[]
  projects: ScopeProject[]
  /** Excluded at the last save, no longer in the repository: dropped out. */
  gone: string[]
  totals: { projects: number; kept: number; excluded: number; workItemsOutOfScope: number; new: number }
  /** What saving a changed scope does: prepares the next conversion, superseding the latest (kept); `refused`: why a
   * changed scope cannot be saved now, with the offer of a rescan, or null. */
  on_save: { prepares: number; supersedes: number | null; refused: string | null; note: string }
}

export interface ScopeSaved {
  version: number
  newlyExcluded: string[]
  reIncluded: string[]
  /** The same projects as the current scope: nothing saved, nothing created. */
  unchanged: boolean
  /** The conversion being prepared with this scope, and the one it supersedes. */
  conversion: number | null
  supersedes: number | null
  prepare_job_execution_id: string | null
  note: string
  /** Saved, with a consequence to know: test projects of kept projects left out (TESTS_LEFT_OUT). */
  warnings?: { code: string; message: string; projects: string[] }[]
}

/** One reason a selection cannot be saved, as the server and the editor both word it. */
export interface ScopeProblem {
  code: 'NOTHING_KEPT' | 'DEPENDENCY_EXCLUDED'
  message: string
  project?: string
  dependency?: string
  through?: string[]
}

/** What each owner has picked (the Scope tab's "Picked by owners"): every conversion of the repository, grouped by owner
 * and machine, from the database alone. */
export interface PickedConversion {
  number: number
  owner_user_id: string | null
  owner_name: string | null
  machine: string | null
  mode: string | null
  mode_name: string | null
  /** In plain words: prepared (not run), in progress, converted, verified (with its verdict), superseded (by which, and
   * why), removed; or not published yet. */
  status: { key: 'prepared' | 'in_progress' | 'converted' | 'verified' | 'superseded' | 'removed' | 'unpublished'; label: string; detail?: string | null; by?: number | null }
  /** An ai-assistant (or mixed) conversion's stages; [] for an extension's mode, whose card status is card_status. */
  stages: { stage: string; name: string; status: string }[]
  card_status: string | null
  verdict: string | null
  /** The projects in its scope, by path; excluded projects are not listed. */
  projects: string[]
  created_at: string | null
  /** When the platform last learned its status from its owner's machine. */
  as_of: string | null
}

export interface PickedByOwners {
  owners: { owner_user_id: string | null; owner_name: string | null; machine: string | null; conversions: PickedConversion[] }[]
  /** Each owner's current conversion (newest, neither superseded nor removed) and its projects: the tree's "picked by". */
  current: { owner_user_id: string; owner_name: string | null; number: number; projects: string[] }[]
  /** The signed-in person: the tree marks the other owners' picks. */
  viewer_user_id: string | null
}
