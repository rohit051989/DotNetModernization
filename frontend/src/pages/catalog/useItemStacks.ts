import { useEffect, useMemo, useState } from 'react'
import { listItemTechStacks, listTechStacks } from '../../api/items'
import type { TechStack, TechStackBinding } from '../../types/items'

export interface StackOption {
  id: string
  label: string
}

export interface ItemStacks {
  /** False until the stacks and the item's bindings have been read. */
  ready: boolean
  stacks: TechStack[]
  bindings: TechStackBinding[]
  /** The tech stacks the item covers: .NET while the item has no binding, else its live bindings; on the master catalog
   * also the deleted ones, to restore. A stack the item has no binding for is never offered: a .NET item is not a React
   * item, and a common item is one that has a binding for each stack. */
  options: StackOption[]
}

export function stackName(stacks: TechStack[], id: string): string {
  return stacks.find((stack) => stack.id === id)?.display_name ?? id
}

/** The dropdown shows only when there is a choice: an item covers one stack (a .NET item, a React item), and the page
 * then names it without offering another. An item common to several stacks has several live bindings. */
export function showsStackChoice(options: StackOption[]): boolean {
  return options.length > 1
}

/** An item's tech stacks and bindings (docs/REACT-WIREFRAMES.html, screen 8): read once for the whole item page. */
export function useItemStacks(itemId: string, isMaster: boolean, refreshToken: number): ItemStacks {
  const [stacks, setStacks] = useState<TechStack[] | null>(null)
  const [bindings, setBindings] = useState<TechStackBinding[]>([])

  useEffect(() => {
    let live = true
    Promise.all([listTechStacks(), listItemTechStacks(itemId, isMaster)])
      .then(([stackRows, bindingRows]) => {
        if (!live) return
        setStacks(stackRows)
        setBindings(bindingRows)
      })
      .catch(() => {
        if (live) {
          setStacks([])
          setBindings([])
        }
      })
    return () => {
      live = false
    }
  }, [itemId, isMaster, refreshToken])

  const options = useMemo(() => {
    const known = stacks ?? []
    // Only the tech stacks that are switched on (ENABLED_TECH_STACKS); the list is empty only when it could not be read.
    const on = (b: TechStackBinding) => known.length === 0 || known.some((s) => s.id === b.tech_stack_id && s.enabled)
    const live = bindings.filter((b) => b.deleted_at === null && on(b))
    const deleted = bindings.filter((b) => b.deleted_at !== null && on(b))
    return [
      ...(live.length === 0 ? [{ id: 'dotnet', label: stackName(known, 'dotnet') }] : []),
      ...live.map((b) => ({ id: b.tech_stack_id, label: stackName(known, b.tech_stack_id) })),
      ...(isMaster ? deleted.map((b) => ({ id: b.tech_stack_id, label: `${stackName(known, b.tech_stack_id)} (deleted)` })) : []),
    ]
  }, [stacks, bindings, isMaster])

  return { ready: stacks !== null, stacks: stacks ?? [], bindings, options }
}
