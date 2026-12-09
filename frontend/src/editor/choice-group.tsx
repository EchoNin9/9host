/**
 * A visual picker for one closed-enum prop: a native radio group (arrow keys move between choices,
 * each radio carries the accessible name) drawn as thumbnail tiles. Used by the section picker
 * (ADR-0004 §5.3) and the T-53 block variant pickers.
 */
import { useId, type ReactNode } from "react"

export type Choice<T extends string> = { value: T; label: string; short?: string; visual: ReactNode }

const GRID_COLS = { 2: "grid-cols-2", 3: "grid-cols-3", 4: "grid-cols-4", 5: "grid-cols-5" } as const
const TILE_HEIGHT = { sm: "h-9", lg: "h-14" } as const

export function ChoiceGroup<T extends string>({
  legend,
  value,
  choices,
  onChange,
  cols,
  size = "sm",
  hint,
}: {
  legend: string
  value: T
  choices: Choice<T>[]
  onChange: (v: T) => void
  cols: 2 | 3 | 4 | 5
  /** `lg` for layout thumbnails that need room to read. */
  size?: "sm" | "lg"
  hint?: ReactNode
}) {
  const name = useId()
  const legendId = `${name}-legend`
  return (
    <div className="grid gap-1.5">
      <p id={legendId} className="text-xs font-medium text-foreground">
        {legend}
      </p>
      <div role="radiogroup" aria-labelledby={legendId} className={`grid gap-1.5 ${GRID_COLS[cols]}`}>
        {choices.map((c) => (
          <label key={c.value} className="flex min-w-0 cursor-pointer flex-col items-center gap-1" title={c.label}>
            <input
              type="radio"
              className="peer sr-only"
              name={name}
              value={c.value}
              aria-label={c.label}
              checked={value === c.value}
              onChange={() => onChange(c.value)}
            />
            <span
              aria-hidden="true"
              className={`flex w-full items-center justify-center overflow-hidden rounded-md border border-input bg-background text-muted-foreground transition-colors hover:border-foreground/40 peer-checked:border-primary peer-checked:text-foreground peer-checked:ring-2 peer-checked:ring-primary/30 peer-focus-visible:outline-2 peer-focus-visible:outline-offset-2 peer-focus-visible:outline-foreground ${TILE_HEIGHT[size]}`}
            >
              {c.visual}
            </span>
            <span
              aria-hidden="true"
              className="w-full truncate text-center text-[11px] leading-tight text-muted-foreground peer-checked:font-medium peer-checked:text-foreground"
            >
              {c.short ?? c.label}
            </span>
          </label>
        ))}
      </div>
      {hint && <p className="text-xs text-muted-foreground">{hint}</p>}
    </div>
  )
}
