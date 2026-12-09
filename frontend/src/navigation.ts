import type { TabKey } from './components/TabBar'

/** A page deep in the UI asks the app to show a tab (App.tsx listens), as the access-request count asks the header to
 * refresh: tabs are app state, not routes. */
export const OPEN_TAB = 'platform:open-tab'

export function openTab(tab: TabKey) {
  window.dispatchEvent(new CustomEvent<TabKey>(OPEN_TAB, { detail: tab }))
}

/** A page asks the app to show one workflow execution (App.tsx listens): the Surface's "Run LLM category mapping"
 * opens the execution waiting at the LLM step, where the runbook is. */
export const OPEN_EXECUTION = 'platform:open-execution'

export function openExecution(executionId: string) {
  window.dispatchEvent(new CustomEvent<string>(OPEN_EXECUTION, { detail: executionId }))
}
