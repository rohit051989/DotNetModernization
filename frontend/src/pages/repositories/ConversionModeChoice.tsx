import type { ConversionModes } from '../../types/conversion'

/** The conversion mode an action asks for: radios, one per configured mode (conversionModes.ts). */
export function ModePicker({
  modes,
  value,
  onChange,
  name,
  testId,
  disabled = false,
  hint,
}: {
  modes: ConversionModes
  value: string | null
  onChange: (mode: string) => void
  /** The radio group's name: unique on the page. */
  name: string
  testId: string
  disabled?: boolean
  /** What the choice does here, below the options. */
  hint?: string
}) {
  return (
    <fieldset className="mt-2 space-y-1" data-testid={testId}>
      <legend className="text-xs font-medium text-neutral-700">Conversion mode</legend>
      <div className="flex flex-wrap gap-3">
        {modes.modes.map((m) => (
          <label key={m.id} className="flex items-center gap-1 text-xs text-neutral-800">
            <input type="radio" name={name} value={m.id} checked={value === m.id} onChange={() => onChange(m.id)}
              disabled={disabled} />
            {m.name}
          </label>
        ))}
      </div>
      {hint && <p className="text-xs text-neutral-500">{hint}</p>}
    </fieldset>
  )
}
