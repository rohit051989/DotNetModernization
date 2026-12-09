import { cleanup, fireEvent, render, screen, within } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import type { ItemResolution, PathCategoryOfItem } from '../../types/items'
import { CategoryResolutionBoxes } from './CategoryResolutionBoxes'

afterEach(cleanup)

function resolution(id: string, name: string): ItemResolution {
  return {
    id, item_id: 'hardcoded-windows-path', name, description: null, target_description: null, consumer_impact: 'none', effort: 'low',
    is_default: false, linux_compatible: true, container_ready: true, notes: null, status: 'active', deleted_at: null,
    created_at: '2026-11-01', updated_at: '2026-11-01',
  }
}

const RESOLUTIONS = [
  resolution('path-package-with-application', 'Package with the application'),
  resolution('path-mount-network-storage', 'Mount network or object storage'),
  resolution('path-container-logging', 'Write logs to the container console'),
]

const CATEGORIES: PathCategoryOfItem[] = [
  { id: 'FILE_READ', name: 'File Read', description: 'Static files.', recommendation: 'r',
    resolutions: ['path-package-with-application', 'path-mount-network-storage'], default_resolution: 'path-package-with-application' },
  { id: 'LOGGING', name: 'Logging', description: 'Log folders.', recommendation: 'r', resolutions: ['path-container-logging'] },
  { id: 'APP_RUNTIME', name: 'Application Run-time', description: 'Run time.', recommendation: 'r', decision_needed: false },
]

describe('CategoryResolutionBoxes', () => {
  it("groups the item's resolutions by category, one box each, with its default", () => {
    render(<CategoryResolutionBoxes categories={CATEGORIES} resolutions={RESOLUTIONS} />)
    const fileRead = screen.getByTestId('category-box-FILE_READ')
    expect(fileRead.textContent).toContain('Package with the application')
    expect(fileRead.textContent).toContain('Mount network or object storage')
    expect(fileRead.textContent).not.toContain('Write logs to the container console')
    expect(fileRead.textContent).toContain('default')
    const logging = screen.getByTestId('category-box-LOGGING')
    expect(logging.textContent).toContain('Write logs to the container console')
    expect(logging.textContent).not.toContain('Package with the application')
    expect(screen.getByTestId('category-box-APP_RUNTIME').textContent).toContain('No change needed')
    expect(screen.queryByText('Edit')).toBeNull()                      // not an admin: no Edit
  })

  it("gives an admin an Edit link on each resolution, in its category's box", () => {
    const onEdit = vi.fn()
    render(<CategoryResolutionBoxes categories={CATEGORIES} resolutions={RESOLUTIONS} onEdit={onEdit} />)
    fireEvent.click(within(screen.getByTestId('category-box-LOGGING')).getByText('Edit'))
    expect(onEdit).toHaveBeenCalledWith(RESOLUTIONS[2])
  })
})
