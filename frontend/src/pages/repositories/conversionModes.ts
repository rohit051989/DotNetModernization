import { useEffect, useState } from 'react'
import { listConversionModes } from '../../api/conversion'
import type { ConversionModes } from '../../types/conversion'

/** Conversion modes (36-COPILOT-ENHANCED-CONVERSION Part Q, "Conversion modes"): with several configured, Register asks
 * for one and requires it, and a rescan, a scope change and "Start the next conversion" each ask, pre-selected with the
 * repository's last choice. With one, or none (the feature off), nothing asks. */

/** The modes configured, and a repository's last choice; null while loading. A failure to load reads as the feature
 * off: the server still refuses an action that needs a mode, saying so. */
export function useConversionModes(repositoryId?: string, reloadToken: unknown = 0): ConversionModes | null {
  const [modes, setModes] = useState<ConversionModes | null>(null)
  useEffect(() => {
    let live = true
    listConversionModes(repositoryId)
      .then((result) => {
        if (live) setModes(result)
      })
      .catch(() => {
        if (live) setModes({ modes: [], asks: false, last: null })
      })
    return () => {
      live = false
    }
  }, [repositoryId, reloadToken])
  return modes
}

/** The mode offered first: the repository's last choice while it is still configured, else none (a choice to make). */
export function preselected(modes: ConversionModes | null): string | null {
  const last = modes?.last?.mode
  return last && modes?.modes.some((m) => m.id === last) ? last : null
}
