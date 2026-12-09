import { useEffect, useState } from 'react'
import { getStackToolchain, type StackToolchain } from '../../api/toolchain'

/** What this machine has to build the repository's React / npm projects: Node and npm, and the Node a project asks for. */
export function StackToolchainNotice({ repositoryId, stack }: { repositoryId: string; stack: string }) {
  const [result, setResult] = useState<StackToolchain | null>(null)
  useEffect(() => {
    let cancelled = false
    getStackToolchain(repositoryId, stack).then((r) => { if (!cancelled) setResult(r) }).catch(() => { if (!cancelled) setResult(null) })
    return () => { cancelled = true }
  }, [repositoryId, stack])
  if (!result) return null
  const tone = !result.checked ? 'border-neutral-200 bg-neutral-50 text-neutral-600'
    : result.ready ? 'border-teal-200 bg-teal-50 text-teal-800' : 'border-amber-200 bg-amber-50 text-amber-800'
  return (
    <div data-testid="stack-toolchain" className={`rounded border px-3 py-2 text-xs ${tone}`}>
      <p>
        <span className="font-medium">Node and npm: </span>
        {result.checked && result.machine ? `Node ${result.machine.node ?? 'missing'}, npm ${result.machine.npm ?? 'missing'}. ` : ''}
        {result.summary}
      </p>
      {result.needs.map((need) => (
        <p key={need.key} className="mt-0.5">{need.message} <span className="font-mono">{need.projects.join(', ')}</span></p>
      ))}
    </div>
  )
}
