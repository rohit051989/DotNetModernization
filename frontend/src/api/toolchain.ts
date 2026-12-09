import { api } from './client'
import type { Toolchain } from '../types/toolchain'

/** Whether the repository's machine has the runtimes and build tools its baseline needs: checked now on that machine,
 * else as it last found. */
export function getToolchain(repositoryId: string) {
  return api.get<Toolchain>(`/api/repositories/${encodeURIComponent(repositoryId)}/toolchain`)
}

export interface StackToolchain {
  checked: boolean
  ready: boolean | null
  summary: string
  needs: { key: string; message: string; projects: string[] }[]
  machine: { node: string | null; npm: string | null } | null
}

/** Whether this machine can build one other tech stack's projects of the repository (npm: Node and npm). */
export function getStackToolchain(repositoryId: string, techStack: string) {
  return api.get<StackToolchain>(`/api/repositories/${encodeURIComponent(repositoryId)}/stack-toolchain?tech_stack=${encodeURIComponent(techStack)}`)
}

/** Starts the build and test run of the repository's projects of one tech stack, on its machine (the owner's). */
export function startBaselineVerification(repositoryId: string, techStack: string, installScripts: boolean) {
  return api.post<{ job_execution_id: string }>(
    `/api/repositories/${encodeURIComponent(repositoryId)}/baseline-verification`,
    { tech_stack: techStack, install_scripts: installScripts },
  )
}
