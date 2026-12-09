import { describe, expect, it } from 'vitest'
import { projectLabel } from './RepositoryOutboundPanel'

describe('projectLabel', () => {
  it('names a React project by its folder, and a root package.json by the repository folder', () => {
    expect(projectLabel('web/package.json', 'C:\repos\shop')).toEqual({ label: 'web', path: 'web/package.json' })
    expect(projectLabel('apps/admin/package.json', null)).toEqual({ label: 'admin', path: 'apps/admin/package.json' })
    expect(projectLabel('package.json', 'C:\repos\shop')).toEqual({ label: 'shop (root)', path: 'package.json' })
    expect(projectLabel('package.json', null)).toEqual({ label: 'Repository root', path: 'package.json' })
  })

  it('leaves a .NET project as its path', () => {
    expect(projectLabel('src/Shop/Shop.csproj', 'C:\repos\shop')).toEqual({ label: 'src/Shop/Shop.csproj', path: null })
  })
})
