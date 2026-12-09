/**
 * Visual pickers for the T-53 block variants (ADR-0004 §6): layout thumbnails, height diagrams,
 * column grids, aspect shapes and tone swatches for Hero, Gallery, CallToAction, PostList and
 * EventList. Each picker writes a closed-enum / bounded value only, and writes nothing (removes the
 * key) when set back to the default, so untouched blocks keep the markup they had (variantForSave).
 */
// The picker tables are data for puck-config, next to the components that draw them.
/* eslint-disable react-refresh/only-export-components */
import type { ReactNode } from "react"
import { AlignCenter, AlignLeft, AlignRight } from "lucide-react"
import { Switch } from "@/components/ui/switch"
import { ChoiceGroup, type Choice } from "@/editor/choice-group"
import { VARIANT_SPECS, variantDefault, variantForSave } from "@/editor/variants"

// --- thumbnail parts (decorative; the radio's aria-label carries the name) --------------------

const PHOTO = "bg-gradient-to-br from-sky-400 via-teal-400 to-amber-300"
const pic = (cls = "") => <span className={`block rounded-[2px] ${PHOTO} ${cls}`} />
const line = (w: string, cls = "bg-current") => <span className={`block h-1 rounded-full ${cls} ${w}`} />
const button = (cls = "bg-primary") => <span className={`block h-1.5 w-4 rounded-full ${cls}`} />
const textStack = (align: "items-start" | "items-center" | "items-end" = "items-center") => (
  <span className={`flex flex-col gap-0.5 ${align}`}>
    {line("w-8")}
    {line("w-5", "bg-current opacity-50")}
    {button()}
  </span>
)

type Opt = { value: string; label: string; short?: string; visual: ReactNode }

const HERO_ALIGN: Opt[] = [
  { value: "left", label: "Left", visual: <AlignLeft className="size-4" /> },
  { value: "center", label: "Centre", visual: <AlignCenter className="size-4" /> },
  { value: "right", label: "Right", visual: <AlignRight className="size-4" /> },
]

const HERO_LAYOUT: Opt[] = [
  {
    value: "stacked",
    label: "Stacked",
    visual: (
      <span className="flex w-4/5 flex-col items-center gap-1">
        {pic("h-4 w-full")}
        {textStack()}
      </span>
    ),
  },
  {
    value: "split-left",
    label: "Image left",
    visual: (
      <span className="flex w-4/5 items-center gap-1.5">
        {pic("h-8 w-1/2")}
        {textStack("items-start")}
      </span>
    ),
  },
  {
    value: "split-right",
    label: "Image right",
    visual: (
      <span className="flex w-4/5 items-center gap-1.5">
        {textStack("items-start")}
        {pic("h-8 w-1/2")}
      </span>
    ),
  },
]

/** A browser frame with the hero band filling a share of the first screen. */
const HERO_HEIGHT: Opt[] = (
  [
    ["auto", "Fit content", "Auto", "h-[30%]"],
    ["medium", "Half screen", "Medium", "h-[50%]"],
    ["tall", "Three quarters", "Tall", "h-[75%]"],
    ["full", "Full screen", "Full", "h-full"],
  ] as const
).map(([value, label, short, h]) => ({
  value,
  label,
  short,
  visual: (
    <span className="flex h-full w-3/5 flex-col py-1">
      <span className="relative flex-1 overflow-hidden rounded-[2px] border border-current/40">
        <span className={`absolute inset-x-0 top-0 flex items-center justify-center bg-primary/25 ${h}`}>
          {line("w-1/2")}
        </span>
      </span>
    </span>
  ),
}))

const GRID_COLS_CLASS: Record<number, string> = { 2: "grid-cols-2", 3: "grid-cols-3", 4: "grid-cols-4", 5: "grid-cols-5" }
const tiles = (n: number) => (
  <span className={`grid w-4/5 gap-0.5 ${GRID_COLS_CLASS[n]}`}>
    {Array.from({ length: n * 2 }, (_, i) => (
      <span key={i} className={`block aspect-square rounded-[1px] ${PHOTO}`} />
    ))}
  </span>
)
const columnChoices = (lo: number, hi: number): Opt[] =>
  Array.from({ length: hi - lo + 1 }, (_, i) => lo + i).map((n) => ({
    value: String(n),
    label: `${n} per row`,
    short: String(n),
    visual: tiles(n),
  }))

const GALLERY_LAYOUT: Opt[] = [
  { value: "grid", label: "Grid", visual: tiles(3) },
  {
    value: "masonry",
    label: "Masonry",
    visual: (
      <span className="flex w-4/5 items-start gap-0.5">
        {[
          ["h-3", "h-5"],
          ["h-5", "h-2"],
          ["h-2", "h-4"],
        ].map((col, i) => (
          <span key={i} className="flex flex-1 flex-col gap-0.5">
            {col.map((h) => (
              <span key={h} className={`block w-full rounded-[2px] ${PHOTO} ${h}`} />
            ))}
          </span>
        ))}
      </span>
    ),
  },
]

const GALLERY_ASPECT: Opt[] = [
  {
    value: "auto",
    label: "Original shape",
    short: "Original",
    visual: (
      <span className="flex items-end gap-0.5">
        {pic("h-4 w-6")}
        {pic("h-6 w-4")}
      </span>
    ),
  },
  { value: "square", label: "Square", visual: pic("size-6") },
  { value: "landscape", label: "Landscape (4:3)", short: "Wide", visual: pic("h-6 w-8") },
  { value: "portrait", label: "Portrait (3:4)", short: "Tall", visual: pic("h-7 w-5") },
]

const CTA_LAYOUT: Opt[] = [
  { value: "centered", label: "Centred", visual: textStack() },
  {
    value: "split",
    label: "Side by side",
    short: "Split",
    visual: (
      <span className="flex w-4/5 items-center justify-between">
        <span className="flex flex-col gap-0.5">
          {line("w-8")}
          {line("w-5", "bg-current opacity-50")}
        </span>
        {button()}
      </span>
    ),
  },
  {
    value: "boxed",
    label: "Boxed",
    visual: <span className="rounded-[3px] border border-current/50 px-2 py-1 shadow-sm">{textStack()}</span>,
  },
]

/** Swatches show the band behind the text; accent is a top rule on the tint (as the CSS draws it). */
const CTA_TONE: Opt[] = [
  {
    value: "default",
    label: "Template default",
    short: "Default",
    visual: <span className="flex size-full items-center justify-center bg-muted">{line("w-1/2")}</span>,
  },
  {
    value: "plain",
    label: "Plain",
    visual: <span className="flex size-full items-center justify-center">{line("w-1/2")}</span>,
  },
  {
    value: "brand",
    label: "Brand colour",
    short: "Brand",
    visual: (
      <span className="flex size-full items-center justify-center bg-primary">
        {line("w-1/2", "bg-primary-foreground/80")}
      </span>
    ),
  },
  {
    value: "accent",
    label: "Accent",
    visual: (
      <span className="flex size-full items-center justify-center border-t-4 border-primary bg-primary/15">
        {line("w-1/2")}
      </span>
    ),
  },
]

const LIST_DISPLAY: Opt[] = [
  {
    value: "list",
    label: "List",
    visual: (
      <span className="flex w-3/5 flex-col gap-1">
        {line("w-full")}
        {line("w-4/5", "bg-current opacity-50")}
        {line("w-full")}
      </span>
    ),
  },
  {
    value: "cards",
    label: "Cards",
    visual: (
      <span className="grid w-4/5 grid-cols-3 gap-0.5">
        {[0, 1, 2].map((i) => (
          <span key={i} className="flex flex-col gap-0.5 rounded-[2px] border border-current/40 p-0.5">
            {pic("h-2 w-full")}
            {line("w-full")}
          </span>
        ))}
      </span>
    ),
  },
]

const cardsPerRow = (lo: number, hi: number): Opt[] =>
  Array.from({ length: hi - lo + 1 }, (_, i) => lo + i).map((n) => ({
    value: String(n),
    label: `${n} cards per row`,
    short: String(n),
    visual: (
      <span className={`grid w-4/5 gap-0.5 ${GRID_COLS_CLASS[n]}`}>
        {Array.from({ length: n }, (_, i) => (
          <span key={i} className="block h-4 rounded-[2px] border border-current/50" />
        ))}
      </span>
    ),
  }))

// --- pickers ---------------------------------------------------------------------------------

type PickerDef = { legend: string; choices: Opt[]; cols: 2 | 3 | 4 | 5; size?: "sm" | "lg"; hint?: ReactNode }

/** The visual pickers, by block type and prop. Integer props use the number as the radio value. */
export const VARIANT_PICKERS: Record<string, Record<string, PickerDef>> = {
  Hero: {
    align: { legend: "Text alignment", choices: HERO_ALIGN, cols: 3 },
    layout: {
      legend: "Layout",
      choices: HERO_LAYOUT,
      cols: 3,
      size: "lg",
      hint: "Image left or right needs an image; without one the hero stays stacked.",
    },
    height: { legend: "Height", choices: HERO_HEIGHT, cols: 4, size: "lg" },
  },
  Gallery: {
    columns: { legend: "Images per row", choices: columnChoices(2, 5), cols: 4 },
    layout: { legend: "Layout", choices: GALLERY_LAYOUT, cols: 2, size: "lg" },
    aspect: { legend: "Image shape", choices: GALLERY_ASPECT, cols: 4, size: "lg" },
  },
  CallToAction: {
    layout: { legend: "Layout", choices: CTA_LAYOUT, cols: 3, size: "lg" },
    tone: { legend: "Background", choices: CTA_TONE, cols: 4 },
  },
  PostList: {
    display: { legend: "Display", choices: LIST_DISPLAY, cols: 2, size: "lg" },
    per_row: { legend: "Cards per row", choices: cardsPerRow(2, 4), cols: 3 },
  },
  EventList: {
    display: { legend: "Display", choices: LIST_DISPLAY, cols: 2, size: "lg" },
    per_row: { legend: "Cards per row", choices: cardsPerRow(2, 4), cols: 3 },
  },
}

/** Current value of a variant prop as the picker shows it (missing -> the spec default). */
function shown(type: string, key: string, value: unknown): unknown {
  const spec = VARIANT_SPECS[type]?.[key]
  return value === undefined || value === null ? (spec ? variantDefault(spec) : value) : value
}

export function VariantPicker({
  type,
  prop,
  value,
  onChange,
}: {
  type: string
  prop: string
  value: unknown
  onChange: (v: unknown) => void
}) {
  const def = VARIANT_PICKERS[type][prop]
  const numeric = VARIANT_SPECS[type]?.[prop]?.kind === "int"
  return (
    <ChoiceGroup
      legend={def.legend}
      value={String(shown(type, prop, value))}
      choices={def.choices as Choice<string>[]}
      onChange={(v) => onChange(variantForSave(type, prop, numeric ? Number(v) : v))}
      cols={def.cols}
      size={def.size}
      hint={def.hint}
    />
  )
}

/** A boolean variant (show date, captions…) as a labelled switch. */
export function VariantToggle({
  type,
  prop,
  label,
  value,
  onChange,
}: {
  type: string
  prop: string
  label: string
  value: unknown
  onChange: (v: unknown) => void
}) {
  const on = shown(type, prop, value) === true
  return (
    <label className="flex cursor-pointer items-center justify-between gap-3 text-sm">
      <span>{label}</span>
      <Switch checked={on} aria-label={label} onCheckedChange={(c) => onChange(variantForSave(type, prop, c))} />
    </label>
  )
}
