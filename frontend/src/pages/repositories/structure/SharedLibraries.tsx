import { sharedLibrariesPage } from '../../../api/hierarchy'
import { PagedList } from '../../../components/PagedList'
import type { SharedLibrary } from '../../../types/hierarchy'
import { counted } from '../repositoryTabs'

interface SharedLibrariesProps {
  repositoryId: string
  refreshToken: number
}

/** The library projects two or more of the repository's projects use, most used first: the Dependency graph's
 * "referenced by N" as one list, so the shared code to make compatible before the projects that use it is found
 * without expanding the graph. */
export function SharedLibraries({ repositoryId, refreshToken }: SharedLibrariesProps) {
  return (
    <PagedList<SharedLibrary>
      load={sharedLibrariesPage(repositoryId)}
      resetKey={`${repositoryId}|${refreshToken}|shared-libraries`}
      noun="shared libraries"
      empty={<p className="text-sm text-neutral-400">No library is used by more than one project in this repository.</p>}
    >
      {(visible) => (
        <table className="w-full text-left text-xs">
          <thead className="text-neutral-400">
            <tr>
              <th className="py-1 pr-3 font-medium">Library</th>
              <th className="py-1 pr-3 font-medium">Target framework</th>
              <th className="py-1 font-medium">Used by</th>
            </tr>
          </thead>
          <tbody>
            {visible.map((library) => (
              <tr key={library.id} className="border-t border-neutral-100 align-top">
                <td className="py-1.5 pr-3">
                  <div className="font-medium text-neutral-800">
                    {library.name}
                    {library.legacy && <span className="ml-1.5 rounded bg-amber-50 px-1.5 py-0.5 text-amber-700">legacy</span>}
                  </div>
                  {library.path && <div className="break-all font-mono text-neutral-400">{library.path}</div>}
                </td>
                <td className="py-1.5 pr-3 font-mono text-neutral-600">{library.targetFrameworks.join(', ') || '—'}</td>
                <td className="py-1.5">
                  <span className="rounded bg-sky-50 px-1.5 py-0.5 font-medium text-sky-700">{counted(library.usedByCount, 'project')}</span>
                  <ul className="mt-1 space-y-0.5 break-all font-mono text-neutral-600">
                    {library.usedBy.map((user) => (
                      <li key={user.path ?? user.name} title={user.path ?? undefined}>{user.name}</li>
                    ))}
                  </ul>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </PagedList>
  )
}
