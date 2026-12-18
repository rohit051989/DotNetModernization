import { useState } from 'react'
import { repositoryPath } from '../../routing'
import type { PickedByOwners, PickedConversion } from '../../types/scope'
import { counted } from './repositoryTabs'

/** "Picked by owners" on the Scope tab: every conversion of the repository, one row each, grouped by owner and machine,
 * as the database has them (app.results.picked), so everyone sees them without the owner's machine. Superseded and
 * removed rows are hidden until shown. Each row links to its conversion on the Conversion tab. */

const STATUS_STYLE: Record<PickedConversion['status']['key'], string> = {
  prepared: 'bg-neutral-100 text-neutral-700',
  in_progress: 'bg-sky-100 text-sky-800',
  converted: 'bg-indigo-100 text-indigo-800',
  verified: 'bg-emerald-100 text-emerald-800',
  superseded: 'bg-neutral-100 text-neutral-500',
  removed: 'bg-neutral-100 text-neutral-500',
  unpublished: 'bg-amber-100 text-amber-800',
}

const HIDDEN = new Set(['superseded', 'removed'])

function when(value: string | null): string {
  return value ? new Date(value).toLocaleString() : '—'
}

/** Opens the conversion on the Conversion tab: the page follows the address, as for Back and Forward. */
export function conversionHref(repositoryId: string, number: number): string {
  return `${repositoryPath(repositoryId, 'conversion')}#conversion-${number}`
}

function ConversionLink({ repositoryId, number }: { repositoryId: string; number: number }) {
  const href = conversionHref(repositoryId, number)
  return (
    <a
      href={href}
      onClick={(event) => {
        if (event.metaKey || event.ctrlKey || event.shiftKey || event.button !== 0) return
        event.preventDefault()
        window.history.pushState({}, '', href)
        window.dispatchEvent(new PopStateEvent('popstate'))
      }}
      className="font-medium text-violet-700 hover:underline"
      data-testid={`picked-link-${number}`}
    >
      Conversion {number}
    </a>
  )
}

function Projects({ projects }: { projects: string[] }) {
  const [open, setOpen] = useState(false)
  if (projects.length === 0) return <span className="text-neutral-400">—</span>
  return (
    <span>
      <button type="button" onClick={() => setOpen(!open)} aria-expanded={open} className="text-violet-700 hover:underline">
        {counted(projects.length, 'project')}
      </button>
      {open && (
        <ul className="mt-1 space-y-0.5 font-mono text-[11px] text-neutral-700" data-testid="picked-projects">
          {projects.map((p) => <li key={p} className="break-all">{p}</li>)}
        </ul>
      )}
    </span>
  )
}

function Stages({ row }: { row: PickedConversion }) {
  if (row.card_status) return <span data-testid="picked-card-status">{row.card_status}</span>
  if (row.stages.length === 0) return <span className="text-neutral-400">—</span>
  return (
    <span className="flex flex-wrap gap-x-2" data-testid="picked-stages">
      {row.stages.map((s) => (
        <span key={s.stage}>
          {s.name}: {s.status.replace('_', ' ')}
        </span>
      ))}
    </span>
  )
}

export function PickedByOwnersSection({ repositoryId, picked, failed }: {
  repositoryId: string
  picked: PickedByOwners | null
  failed: string | null
}) {
  const [showHidden, setShowHidden] = useState(false)
  const all = picked?.owners.flatMap((g) => g.conversions) ?? []
  const hidden = all.filter((c) => HIDDEN.has(c.status.key)).length
  return (
    <section className="space-y-2 border-t border-neutral-200 pt-3" data-testid="picked-by-owners">
      <div className="flex flex-wrap items-baseline gap-x-3">
        <h3 className="text-sm font-semibold text-neutral-900">Picked by owners</h3>
        <span className="text-xs text-neutral-500">
          Each owner's conversions and the projects each includes, as the platform last learned them from the owner's
          machine. Information only: it never stops anyone selecting a project.
        </span>
      </div>
      {failed && <p className="text-xs text-red-600">{failed}</p>}
      {!failed && !picked && <p className="text-xs text-neutral-400">Loading…</p>}
      {picked && all.length === 0 && <p className="text-xs text-neutral-400">No conversion of this repository yet.</p>}
      {hidden > 0 && (
        <button type="button" onClick={() => setShowHidden(!showHidden)} className="text-xs text-violet-700 hover:underline"
          data-testid="picked-toggle">
          {showHidden ? 'Hide' : 'Show'} {counted(hidden, 'superseded or removed conversion')}
        </button>
      )}
      {picked?.owners.map((group) => {
        const rows = group.conversions.filter((c) => showHidden || !HIDDEN.has(c.status.key))
        if (rows.length === 0) return null
        return (
          <div key={`${group.owner_user_id}:${group.machine}`} className="space-y-1"
            data-testid={`picked-group:${group.owner_name ?? 'unknown'}`}>
            <p className="text-xs font-medium text-neutral-700">
              {group.owner_name ?? 'No owner recorded (prepared before it had one)'}
              {group.machine ? <span className="font-normal text-neutral-500"> on {group.machine}</span> : null}
            </p>
            <div className="overflow-x-auto">
              <table className="min-w-full text-left text-xs">
                <thead className="text-neutral-500">
                  <tr>
                    {['Conversion', 'Mode', 'Status', 'Stages', 'Verdict', 'Projects', 'Created', 'As of'].map((h) => (
                      <th key={h} className="px-2 py-1 font-medium">{h}</th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {rows.map((row) => (
                    <tr key={row.number} className="border-t border-neutral-100 align-top" data-testid={`picked-row-${row.number}`}>
                      <td className="px-2 py-1"><ConversionLink repositoryId={repositoryId} number={row.number} /></td>
                      <td className="px-2 py-1">{row.mode_name ?? row.mode ?? '—'}</td>
                      <td className="px-2 py-1">
                        <span className={`rounded px-1.5 ${STATUS_STYLE[row.status.key]}`} data-testid="picked-status">{row.status.label}</span>
                        {row.status.detail && <span className="block text-neutral-500">{row.status.detail}</span>}
                      </td>
                      <td className="px-2 py-1"><Stages row={row} /></td>
                      <td className="px-2 py-1">{row.verdict ?? '—'}</td>
                      <td className="px-2 py-1"><Projects projects={row.projects} /></td>
                      <td className="px-2 py-1 whitespace-nowrap">{when(row.created_at)}</td>
                      <td className="px-2 py-1 whitespace-nowrap" data-testid="picked-as-of">{when(row.as_of)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        )
      })}
    </section>
  )
}

/** {project path: ["picked by Bob in conversion 4", ...]}: what the scope tree shows beside each project included in
 * another owner's current conversion, every owner if several. The reader's own picks are not shown. */
export function pickedMarks(picked: PickedByOwners | null): Map<string, string[]> {
  const marks = new Map<string, string[]>()
  for (const c of picked?.current ?? []) {
    if (c.owner_user_id === picked?.viewer_user_id) continue
    for (const path of c.projects) {
      marks.set(path, [...(marks.get(path) ?? []), `picked by ${c.owner_name ?? 'another owner'} in conversion ${c.number}`])
    }
  }
  return marks
}
