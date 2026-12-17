import { useState } from 'react'

/** Two overlapping squares: the usual "copy" icon. */
function CopyIcon() {
  return (
    <svg aria-hidden="true" viewBox="0 0 16 16" width="12" height="12" fill="none" stroke="currentColor" strokeWidth="1.4">
      <rect x="5.5" y="5.5" width="8" height="8" rx="1.5" />
      <path d="M10.5 3.5v-.5A1.5 1.5 0 0 0 9 1.5H3A1.5 1.5 0 0 0 1.5 3v6A1.5 1.5 0 0 0 3 10.5h.5" />
    </svg>
  )
}

/** Copies `value` exactly. `icon`: the copy icon instead of the label (a code block's button), still named `label` for
 * screen readers. Either way it shows "Copied" for a moment after copying. */
export function CopyButton({ value, label = 'Copy', icon = false }: { value: string; label?: string; icon?: boolean }) {
  const [copied, setCopied] = useState(false)

  async function handleCopy() {
    try {
      await navigator.clipboard.writeText(value)
      setCopied(true)
      setTimeout(() => setCopied(false), 1500)
    } catch {
      // Clipboard access can be denied by the browser; nothing useful to do.
    }
  }

  if (icon) {
    return (
      <button
        type="button"
        onClick={handleCopy}
        aria-label={label}
        title={copied ? 'Copied' : label}
        className="flex items-center gap-1 rounded border border-neutral-200 bg-white px-1 py-0.5 text-[10px] font-medium text-neutral-500 hover:bg-neutral-50 hover:text-neutral-700"
      >
        <CopyIcon />
        {copied && <span>Copied</span>}
      </button>
    )
  }

  return (
    <button
      type="button"
      onClick={handleCopy}
      className="rounded border border-neutral-200 px-1.5 py-0.5 text-[10px] font-medium text-neutral-500 hover:bg-neutral-50"
      title={value}
    >
      {copied ? 'Copied' : label}
    </button>
  )
}
