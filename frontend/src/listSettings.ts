/**
 * How many items a list shows before "Show more", and the size above which it gets a filter box (a list of this many
 * items or fewer has none). The backend's LIST_PAGE_SIZE (backend/.env, default 10): App reads it from /api/health once
 * the person is signed in, before any list is drawn, and calls setListPage. The default is the backend's own, so a list
 * drawn before that (or a backend that does not report it) still agrees with the server's default page.
 *
 * Read it with listPage() where it is used (inside a component or function), never into a module-level constant, or it
 * keeps the value it had when the module loaded.
 */
export const DEFAULT_LIST_PAGE = 10

let current = DEFAULT_LIST_PAGE

/** The list page size now in force. */
export function listPage(): number {
  return current
}

/** Sets the list page size from the backend's setting; a value that is not a whole number of 1 or more is ignored. */
export function setListPage(size: unknown): void {
  if (typeof size === 'number' && Number.isInteger(size) && size >= 1) current = size
}

/** Back to the default: for tests, which share one module between cases. */
export function resetListPage(): void {
  current = DEFAULT_LIST_PAGE
}
