import { openExecution } from '../../navigation'
import type { FailedScan, WaitingScan } from '../../types/results'
import { TAB_STEPS, type TabSlug } from './repositoryTabs'

function when(at: string): string {
  return new Date(at).toLocaleString()
}

/** The page header's notice: the latest discovery run failed, at which step and when, with a link to the Activity tab.
 *  Also when the run completed but its conversion-preparation did not prepare (kind "preparation"). */
export function FailedScanBanner({ failed, onOpenActivity }: { failed: FailedScan; onOpenActivity: () => void }) {
  if (failed.kind === 'preparation') {
    return (
      <div className="rounded border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-800" data-testid="failed-scan">
        <p>
          The latest scan, on {when(failed.at)}, completed, but its{' '}
          <span className="font-mono text-xs">conversion-preparation</span> failed
          {failed.message ? `: ${failed.message}` : '.'}{' '}
          <button type="button" onClick={onOpenActivity} className="font-medium text-red-900 underline hover:no-underline">
            Open Activity
          </button>
        </p>
        <p className="mt-0.5 text-xs text-red-700">
          The Conversion tab shows the conversion an earlier preparation left, and says so. The next rescan prepares again.
        </p>
      </div>
    )
  }
  return (
    <div className="rounded border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-800" data-testid="failed-scan">
      <p>
        The latest scan, on {when(failed.at)},{' '}
        {failed.failed_step ? (
          <>
            failed at <span className="font-mono text-xs">{failed.failed_step}</span>
          </>
        ) : (
          <>ended {failed.status.toLowerCase()}</>
        )}
        {failed.message ? `: ${failed.message}` : '.'}{' '}
        <button type="button" onClick={onOpenActivity} className="font-medium text-red-900 underline hover:no-underline">
          Open Activity
        </button>
      </p>
      <p className="mt-0.5 text-xs text-red-700">
        Tabs fed by the steps it did not complete show an earlier scan's results, and say so. No conversion is prepared
        until a scan completes.
      </p>
    </div>
  )
}

/** The page header's notice while the latest discovery run is paused at a step that waits (the LLM category mapping):
 * amber, neither completed (green) nor failed (red), with a link to the execution, where the runbook is (2 Dec review). */
export function WaitingScanBanner({ waiting }: { waiting: WaitingScan }) {
  return (
    <div className="rounded border border-amber-300 bg-amber-50 px-3 py-2 text-sm text-amber-900" data-testid="waiting-scan">
      <p>
        <span className="mr-2 rounded-full border border-amber-300 bg-amber-100 px-2 py-0.5 text-xs font-medium">WAITING</span>
        The latest scan, started {when(waiting.since)}, is paused at{' '}
        <span className="font-mono text-xs">{waiting.step ?? 'a waiting step'}</span>
        {waiting.message ? `: ${waiting.message}` : '.'}{' '}
        <button type="button" onClick={() => openExecution(waiting.job_execution_id)} className="font-medium underline hover:no-underline">
          Open the execution
        </button>
      </p>
      <p className="mt-0.5 text-xs text-amber-800">
        It continues by itself once the answers are written. Until then, the steps after it (impact analysis, conversion
        preparation) show an earlier scan's results.
      </p>
    </div>
  )
}

/** On a tab whose results are older because the latest run failed: which, and from when. Nothing otherwise. */
export function OlderResultsNotice({ failed, tab }: { failed: FailedScan | null | undefined; tab: TabSlug }) {
  if (!failed) return null
  const older = (TAB_STEPS[tab] ?? []).filter((step) => step in failed.results_from)
  if (older.length === 0) return null
  const dates = older.map((step) => failed.results_from[step]).filter((d): d is string => !!d).sort()
  return (
    <p className="mb-2 rounded border border-amber-200 bg-amber-50 px-3 py-2 text-sm text-amber-800" data-testid="older-results">
      {dates.length > 0 ? (
        <>Older results, from the scan of {when(dates[0])}</>
      ) : (
        <>No results yet</>
      )}
      : the latest scan ({when(failed.at)}) did not complete {older.map((s, i) => (
        <span key={s}>
          {i > 0 && ', '}
          <span className="font-mono text-xs">{s}</span>
        </span>
      ))}
      .
    </p>
  )
}
