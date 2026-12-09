import { useState } from 'react'
import { stackPackagesPage } from '../../api/results'
import { Badge, type BadgeTone } from '../../components/Badge'
import { PagedList } from '../../components/PagedList'

interface StackPackage {
  project: string
  package_id: string
  current_version: string | null
  recommended_version: string | null
  outcome: string
  outcome_reason: string | null
  deprecated: boolean
  deprecation_replacement: string | null
  latest_public_version: string | null
  feed_name: string | null
}

// An outcome with no entry (unknown, or one added later) is grey.
const OUTCOME_TONE: Record<string, BadgeTone> = {
  current: 'teal',
  upgrade_safe: 'sky',
  upgrade_breaking: 'amber',
}

/** One other tech stack's packages and what the assessment says of each (the .NET ones are the stored result's view). */
export function StackPackagesView({ repositoryId, stack, label, refreshToken }: { repositoryId: string; stack: string; label: string; refreshToken: number }) {
  const [changeOnly, setChangeOnly] = useState(true)
  return (
    <div data-testid={`stack-packages-${stack}`} className="space-y-1.5">
      <div className="flex items-center justify-between gap-2">
        <h4 className="text-xs font-semibold uppercase tracking-wide text-neutral-400">{label} packages</h4>
        <label className="flex items-center gap-1 text-xs text-neutral-500">
          <input type="checkbox" checked={changeOnly} onChange={(e) => setChangeOnly(e.target.checked)} /> Only those needing a change
        </label>
      </div>
      <PagedList<StackPackage>
        load={stackPackagesPage(repositoryId, stack, changeOnly ? true : undefined)}
        resetKey={`${repositoryId}|${refreshToken}|${stack}|${changeOnly}`}
        noun="packages"
        empty={<p className="text-sm text-neutral-400">{changeOnly ? 'No package needs a change.' : 'No packages found.'}</p>}
      >
        {(visible) => (
          <ul className="space-y-1 text-xs">
            {visible.map((p) => (
              <li key={`${p.project}|${p.package_id}`} className="rounded border border-neutral-100 px-2 py-1">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="font-mono font-medium text-neutral-800">{p.package_id}</span>
                  <span className="text-neutral-500">{p.current_version ?? '—'}{p.recommended_version ? ` → ${p.recommended_version}` : ''}</span>
                  <Badge tone={OUTCOME_TONE[p.outcome] ?? 'grey'}>{p.outcome.replaceAll('_', ' ')}</Badge>
                  {p.deprecated && (
                    <Badge tone="red">deprecated{p.deprecation_replacement ? ` · use ${p.deprecation_replacement}` : ''}</Badge>
                  )}
                </div>
                <p className="break-all font-mono text-neutral-400">{p.project}</p>
                {p.outcome_reason && <p className="text-neutral-500">{p.outcome_reason}</p>}
              </li>
            ))}
          </ul>
        )}
      </PagedList>
    </div>
  )
}
