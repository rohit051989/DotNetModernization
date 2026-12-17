import { useEffect, useState } from 'react'
import { ApiError } from '../../api/client'
import { addOwner, listUsers, removeOwner, type User } from '../../api/users'
import { useIsAdmin } from '../../auth/AuthContext'
import { ConfirmDialog } from '../../components/ConfirmDialog'
import { useToast } from '../../components/Toast'
import type { RepositoryOwnerEntry, RepositorySummary } from '../../types/repositories'

/** Who owns the repository (app.repositories.owners): each owner rescans it, saves their own scope and prepares their
 * own conversions, from their own clone on their own machine. An admin adds and removes owners here; removing the last
 * leaves it ownerless and read-only, and only then may an admin delete it. A removed owner keeps their conversions. */
export function RepositoryOwner({ repo, onChanged }: { repo: RepositorySummary; onChanged: () => void }) {
  const isAdmin = useIsAdmin()
  const { showToast } = useToast()
  const [users, setUsers] = useState<User[] | null>(null)
  const [adding, setAdding] = useState(false)
  const [removing, setRemoving] = useState<RepositoryOwnerEntry | null>(null)
  const owners = repo.owners ?? []
  const version = repo.owners_version ?? 0

  useEffect(() => {
    if (adding && users === null) listUsers().then(setUsers, () => setUsers([]))
  }, [adding, users])

  async function add(userId: string) {
    setAdding(false)
    if (!userId) return
    try {
      const result = await addOwner(repo.id, userId, version)
      showToast('success', result.note)
      onChanged()
    } catch (err) {
      showToast('error', err instanceof ApiError ? err.message : 'Could not add the owner.')
    }
  }

  async function remove() {
    const owner = removing
    setRemoving(null)
    if (!owner) return
    try {
      const result = await removeOwner(repo.id, owner.user_id, version)
      showToast('success', result.note)
      onChanged()
    } catch (err) {
      showToast('error', err instanceof ApiError ? err.message : 'Could not remove the owner.')
    }
  }

  const last = owners.length === 1
  return (
    <span className="inline-flex flex-wrap items-center gap-1 text-xs" data-testid="repository-owners">
      {owners.length === 0 && (
        <span className="rounded-full bg-amber-100 px-2 py-0.5 text-amber-800" title="Read-only until an admin adds an owner">
          No owner: read-only
        </span>
      )}
      {owners.map((o) => (
        <span key={o.user_id} className="inline-flex items-center gap-1 rounded-full bg-neutral-100 px-2 py-0.5 text-neutral-700"
          title={o.added_at ? `Owner since ${o.added_at.slice(0, 10)}${o.added_by ? `, added by ${o.added_by}` : ''}` : undefined}>
          Owner: {o.name ?? o.login ?? o.user_id}
          {isAdmin && (
            <button type="button" aria-label={`Remove ${o.name ?? o.login} as an owner`} onClick={() => setRemoving(o)}
              className="text-neutral-500 hover:text-red-700">
              ×
            </button>
          )}
        </span>
      ))}
      {isAdmin && !adding && (
        <button type="button" onClick={() => setAdding(true)} className="text-violet-700 hover:underline">
          Add owner
        </button>
      )}
      {isAdmin && adding && (
        <select autoFocus aria-label="Add an owner" defaultValue="" onChange={(e) => void add(e.target.value)}
          onBlur={() => setAdding(false)} className="rounded border border-neutral-300 px-1 py-0.5 text-xs">
          <option value="">Choose someone…</option>
          {(users ?? []).filter((u) => u.active && !owners.some((o) => o.user_id === u.id)).map((u) => (
            <option key={u.id} value={u.id}>
              {u.name} ({u.role})
            </option>
          ))}
        </select>
      )}
      <ConfirmDialog
        open={removing !== null}
        title={`Remove ${removing?.name ?? 'this owner'} as an owner?`}
        message={`${removing?.name ?? 'They'} can no longer rescan it, change their scope or start a conversion. Their ` +
          'conversions stay theirs: they can still open them, run their stages and verify them, from their machine.' +
          (last ? ' This is its last owner: the repository becomes read-only until an admin adds one, and only then can it be deleted.' : '')}
        confirmLabel="Remove owner"
        destructive
        onConfirm={() => void remove()}
        onCancel={() => setRemoving(null)}
      />
    </span>
  )
}
