import { cleanup, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it } from 'vitest'
import type { ProjectSummary } from '../../types/structure'
import { StackProjectCard } from './RepositoryStructureSection'

const PROJECT = {
  id: 'p1', repository_id: 'r1', name: 'sample-web', relative_path: 'web/package.json', extension: '.json', structural_type: 'unknown',
  project_format: 'package_json', language: 'typescript', framework_family: 'react', framework_version: '17.0.2',
  is_multi_targeting: false, solution_membership_count: 0, is_standalone: true, project_reference_count: 0,
  package_reference_count: 24, package_management_style: 'none', has_packages_config: false, parse_status: 'success',
} as unknown as ProjectSummary

function value(label: string): string {
  const term = screen.getByText(label)
  return term.nextElementSibling?.textContent ?? ''
}

afterEach(cleanup)

describe('StackProjectCard', () => {
  it('shows the framework, language, build tool and package manager with Node as labelled rows', () => {
    render(<StackProjectCard project={{ ...PROJECT, build_tool: { name: 'react-scripts', version: '4.0.3' }, package_manager: 'npm', node_version: '16' }} />)

    expect(screen.getByText('web/package.json')).toBeTruthy()
    expect(value('Framework')).toBe('React 17.0.2')
    expect(value('Language')).toBe('TypeScript')
    expect(value('Build tool')).toBe('react-scripts 4.0.3')
    expect(value('Package manager')).toBe('npm · Node 16')
    expect(value('Packages')).toBe('24')
  })

  it('shows a dash for what the scan did not find, never a guess', () => {
    render(<StackProjectCard project={{ ...PROJECT, framework_family: null, framework_version: null }} />)

    expect(value('Framework')).toBe('—')
    expect(value('Build tool')).toBe('—')
    expect(value('Package manager')).toBe('—')
  })

  it('shows the package manager alone when no Node version is declared', () => {
    render(<StackProjectCard project={{ ...PROJECT, package_manager: 'yarn', node_version: null }} />)

    expect(value('Package manager')).toBe('yarn')
  })
})
