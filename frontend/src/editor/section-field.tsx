/**
 * Puck field for the common `section` prop (ADR-0004 §5.3): a collapsible "Section" group of
 * visual pickers (background swatches, width and padding diagrams, alignment icons, the media
 * picker for a background image). Every control is a native radio group, so arrow keys move
 * between choices, and writes only closed-enum values: defaults are never written, and clearing
 * everything removes the prop (normalizeSection).
 */
import { useId, useState, type ReactNode } from "react"
import { AlignCenter, AlignLeft, AlignRight, ChevronRight, ImageIcon, RotateCcw, TriangleAlert, Type } from "lucide-react"
import { MediaPicker } from "@/editor/fields"
import { SECTION_FIELDS, normalizeSection, type Section, type SectionEnumKey } from "@/editor/section"
import type { MediaRef } from "@/editor/block-env"

type Choice<T extends string> = { value: T; label: string; short?: string; visual: ReactNode }
type Values<K extends SectionEnumKey> = (typeof SECTION_FIELDS)[K][number]

const GRID_COLS = { 3: "grid-cols-3", 4: "grid-cols-4", 5: "grid-cols-5" } as const

export const OVERLAY_WARNING = "Text contrast isn't guaranteed without an overlay"

function ChoiceGroup<T extends string>({
  legend,
  value,
  choices,
  onChange,
  cols,
}: {
  legend: string
  value: T
  choices: Choice<T>[]
  onChange: (v: T) => void
  cols: 3 | 4 | 5
}) {
  const name = useId()
  const legendId = `${name}-legend`
  return (
    <div className="grid gap-1.5">
      <p id={legendId} className="text-xs font-medium text-foreground">
        {legend}
      </p>
      <div
        role="radiogroup"
        aria-labelledby={legendId}
        className={`grid gap-1.5 ${GRID_COLS[cols]}`}
      >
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
              className="flex h-9 w-full items-center justify-center overflow-hidden rounded-md border border-input bg-background text-muted-foreground transition-colors hover:border-foreground/40 peer-checked:border-primary peer-checked:text-foreground peer-checked:ring-2 peer-checked:ring-primary/30 peer-focus-visible:outline-2 peer-focus-visible:outline-offset-2 peer-focus-visible:outline-foreground"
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
    </div>
  )
}

// --- visuals (decorative; the radio's aria-label carries the name) ---------------------------

const PHOTO = "bg-gradient-to-br from-sky-400 via-teal-400 to-amber-300"

const BG_CHOICES: Choice<Values<"bg">>[] = [
  {
    value: "none",
    label: "None",
    visual: <span className="h-px w-[140%] -rotate-[20deg] bg-muted-foreground/50" />,
  },
  { value: "tint", label: "Tint", visual: <span className="size-full bg-primary/15" /> },
  {
    value: "brand",
    label: "Brand colour",
    short: "Brand",
    visual: (
      <span className="flex size-full items-center justify-center bg-primary">
        <span className="h-1 w-1/2 rounded-full bg-primary-foreground/80" />
      </span>
    ),
  },
  {
    value: "image",
    label: "Image",
    visual: (
      <span className={`flex size-full items-center justify-center ${PHOTO}`}>
        <ImageIcon className="size-4 text-white drop-shadow" />
      </span>
    ),
  },
]

const OVERLAY_CHOICES: Choice<Values<"overlay">>[] = [
  { value: "dark", label: "Dark", tone: "bg-black/55", ink: "bg-white" },
  { value: "light", label: "Light", tone: "bg-white/60", ink: "bg-gray-900" },
  { value: "none", label: "None", tone: "", ink: "bg-white" },
].map(({ value, label, tone, ink }) => ({
  value: value as Values<"overlay">,
  label,
  visual: (
    <span className={`relative flex size-full items-center justify-center ${PHOTO}`}>
      {tone && <span className={`absolute inset-0 ${tone}`} />}
      <span className={`relative h-1 w-1/2 rounded-full ${ink}`} />
    </span>
  ),
}))

/** A page frame with the content bar at each width; `full` paints the band edge to edge. */
const WIDTH_CHOICES: Choice<Values<"width">>[] = (
  [
    ["default", "Default", "w-1/2", false],
    ["narrow", "Narrow", "w-1/3", false],
    ["wide", "Wide", "w-4/5", false],
    ["full", "Full width", "w-1/2", true],
  ] as const
).map(([value, label, bar, band]) => ({
  value,
  label,
  short: value === "full" ? "Full" : undefined,
  visual: (
    <span className="relative flex size-full items-center justify-center">
      {band && <span className="absolute inset-x-0 inset-y-1.5 bg-primary/20" />}
      <span className={`relative h-2.5 rounded-[2px] bg-current ${bar}`} />
    </span>
  ),
}))

/** A tinted band whose vertical padding grows around the content bar. */
const PADDING_CHOICES: Choice<Values<"padding">>[] = (
  [
    ["default", "Default", "Auto", "py-0"],
    ["sm", "Small", "S", "py-[2px]"],
    ["md", "Medium", "M", "py-[4px]"],
    ["lg", "Large", "L", "py-[6px]"],
    ["xl", "Extra large", "XL", "py-[8px]"],
  ] as const
).map(([value, label, short, pad]) => ({
  value,
  label,
  short,
  visual: (
    <span className={`flex w-4/5 items-center justify-center rounded-[2px] bg-primary/20 ${pad}`}>
      <span className="h-1.5 w-3/4 rounded-[1px] bg-current" />
    </span>
  ),
}))

const ALIGN_CHOICES: Choice<Values<"align">>[] = [
  { value: "default", label: "Block default", short: "Auto", visual: <Type className="size-4" /> },
  { value: "left", label: "Left", visual: <AlignLeft className="size-4" /> },
  { value: "center", label: "Centre", visual: <AlignCenter className="size-4" /> },
  { value: "right", label: "Right", visual: <AlignRight className="size-4" /> },
]

function summarize(s: Section): string {
  const name = <K extends SectionEnumKey>(choices: Choice<string>[], v: Values<K> | undefined) =>
    choices.find((c) => c.value === v)?.short ?? choices.find((c) => c.value === v)?.label
  const parts = [
    s.bg && name(BG_CHOICES, s.bg),
    s.width && name(WIDTH_CHOICES, s.width),
    s.padding && `Padding ${name(PADDING_CHOICES, s.padding)}`,
    s.align && name(ALIGN_CHOICES, s.align),
  ].filter(Boolean)
  return parts.length ? parts.join(" · ") : "Not set"
}

export function SectionField({
  value,
  onChange,
  inColumns,
  defaultOpen,
}: {
  value: unknown
  onChange: (v: Section | undefined) => void
  /** Blocks inside Columns keep the column's width (ADR-0004 §5.1), so width is not offered. */
  inColumns: boolean
  defaultOpen?: boolean
}) {
  const panelId = useId()
  const norm = normalizeSection(value)
  const invalid = norm === undefined
  const s: Section = norm ?? {}
  const [open, setOpen] = useState(defaultOpen ?? !!norm)
  // Image chosen as background but no image picked yet: nothing is written until one is.
  const [pendingImage, setPendingImage] = useState(false)
  const bg = pendingImage && s.bg !== "image" ? "image" : (s.bg ?? "none")

  const emit = (next: Record<string, unknown>) => {
    const out = normalizeSection(next)
    if (out !== undefined) onChange(out ?? undefined)
  }
  const set = <K extends SectionEnumKey>(key: K, v: Values<K>) => emit({ ...s, [key]: v })

  const chooseBg = (v: Values<"bg">) => {
    if (v === "image" && !s.bg_image) {
      setPendingImage(true)
      return
    }
    setPendingImage(false)
    emit({ ...s, bg: v })
  }
  const chooseImage = (ref: MediaRef | null) => {
    if (ref) {
      setPendingImage(false)
      emit({ ...s, bg: "image", bg_image: ref })
    } else {
      setPendingImage(true)
      emit({ ...s, bg: "none" })
    }
  }

  return (
    <div className="rounded-md border border-border bg-background">
      <button
        type="button"
        aria-expanded={open}
        aria-controls={panelId}
        onClick={() => setOpen((o) => !o)}
        className="flex w-full items-center gap-2 rounded-md px-3 py-2 text-left text-sm font-medium hover:bg-muted/60 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-foreground"
      >
        <ChevronRight aria-hidden="true" className={`size-4 shrink-0 transition-transform ${open ? "rotate-90" : ""}`} />
        Section
        <span className="ml-auto min-w-0 truncate text-xs font-normal text-muted-foreground">
          {invalid ? "Unrecognised" : summarize(s)}
        </span>
      </button>
      {open && (
        <div id={panelId} className="grid gap-4 border-t border-border px-3 pt-3 pb-3">
          {invalid && (
            <p className="text-xs text-muted-foreground">
              This block has a section setting this editor doesn&rsquo;t recognise, so it shows without one. Reset to
              start again.
            </p>
          )}
          <ChoiceGroup legend="Background" value={bg} choices={BG_CHOICES} onChange={chooseBg} cols={4} />
          {bg === "image" && (
            <div className="grid gap-3 rounded-md bg-muted/40 p-2">
              <div className="grid gap-1.5">
                <p className="text-xs font-medium text-foreground">Background image</p>
                {!s.bg_image && <p className="text-xs text-muted-foreground">Choose an image to use it as the background.</p>}
                <MediaPicker value={s.bg_image} onChange={chooseImage} />
              </div>
              {s.bg_image && (
                <>
                  <ChoiceGroup
                    legend="Overlay"
                    value={s.overlay ?? "dark"}
                    choices={OVERLAY_CHOICES}
                    onChange={(v) => set("overlay", v)}
                    cols={3}
                  />
                  {s.overlay === "none" && (
                    <p className="flex items-start gap-1.5 text-xs text-amber-800 dark:text-amber-300">
                      <TriangleAlert aria-hidden="true" className="mt-px size-3.5 shrink-0" />
                      {OVERLAY_WARNING}
                    </p>
                  )}
                </>
              )}
            </div>
          )}
          {inColumns ? (
            <p className="text-xs text-muted-foreground">Width follows the column inside Columns.</p>
          ) : (
            <ChoiceGroup
              legend="Width"
              value={s.width ?? "default"}
              choices={WIDTH_CHOICES}
              onChange={(v) => set("width", v)}
              cols={4}
            />
          )}
          <ChoiceGroup
            legend="Padding"
            value={s.padding ?? "default"}
            choices={PADDING_CHOICES}
            onChange={(v) => set("padding", v)}
            cols={5}
          />
          <ChoiceGroup
            legend="Alignment"
            value={s.align ?? "default"}
            choices={ALIGN_CHOICES}
            onChange={(v) => set("align", v)}
            cols={4}
          />
          {(norm || invalid) && (
            <button
              type="button"
              onClick={() => {
                setPendingImage(false)
                onChange(undefined)
              }}
              className="inline-flex items-center gap-1.5 justify-self-start rounded-md px-2 py-1 text-xs text-muted-foreground hover:bg-muted hover:text-foreground focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-foreground"
            >
              <RotateCcw aria-hidden="true" className="size-3.5" />
              Reset section
            </button>
          )}
        </div>
      )}
    </div>
  )
}
