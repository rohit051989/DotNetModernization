/** A tech stack's small label beside a row's name: a repository's stacks, a catalog item's stacks. */
export function StackChip({ label }: { label: string }) {
  return <span className="rounded bg-sky-50 px-1.5 py-0.5 text-[11px] font-medium text-sky-700">{label}</span>
}
