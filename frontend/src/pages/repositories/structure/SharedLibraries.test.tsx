import { cleanup, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import type { SharedLibrary } from '../../../types/hierarchy'

const loader = vi.hoisted(() => ({ items: [] as SharedLibrary[] }))
vi.mock('../../../api/hierarchy', () => ({
  sharedLibrariesPage: () => async () => ({ total: loader.items.length, matching: loader.items.length, offset: 0, items: loader.items }),
}))

import { SharedLibraries } from './SharedLibraries'

afterEach(cleanup)

describe('SharedLibraries', () => {
  it('lists each shared library with its framework and the projects that use it', async () => {
    loader.items = [
      {
        id: 'project:src/Models/Models.csproj', name: 'Models', path: 'src/Models/Models.csproj', targetFrameworks: ['net8.0'], legacy: false,
        usedByCount: 2, usedBy: [{ name: 'Api', path: 'src/Api/Api.csproj' }, { name: 'Worker', path: 'src/Worker/Worker.csproj' }],
      },
      {
        id: 'project:src/Common/Common.csproj', name: 'Common', path: 'src/Common/Common.csproj', targetFrameworks: [], legacy: true,
        usedByCount: 3, usedBy: [{ name: 'A', path: null }, { name: 'B', path: null }, { name: 'C', path: null }],
      },
    ]
    render(<SharedLibraries repositoryId="r1" refreshToken={0} />)

    expect(await screen.findByText('Models')).toBeTruthy()
    expect(screen.getByText('src/Models/Models.csproj')).toBeTruthy()
    expect(screen.getByText('net8.0')).toBeTruthy()
    expect(screen.getByText('2 projects')).toBeTruthy()
    expect(screen.getByText('Api')).toBeTruthy()
    expect(screen.getByText('Worker')).toBeTruthy()
    expect(screen.getByText('3 projects')).toBeTruthy()
    expect(screen.getByText('legacy')).toBeTruthy()
  })

  it('says so when no library is shared', async () => {
    loader.items = []
    render(<SharedLibraries repositoryId="r1" refreshToken={0} />)
    expect(await screen.findByText('No library is used by more than one project in this repository.')).toBeTruthy()
  })
})
