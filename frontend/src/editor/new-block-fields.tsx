/**
 * Editor fields for the T-50 / T-51 blocks (T-52): visual pickers for every closed enum, a searchable
 * icon grid, a social-links list editor, and validated text inputs. Every control writes a closed
 * value, plain text, a media reference or a link, never markup. Limits come from new-block-spec.
 */
// Picker tables are data for puck-config, next to the components that draw them.
/* eslint-disable react-refresh/only-export-components */
import { useId, useMemo, useState, type ReactNode } from "react"
import { AlignCenter, AlignLeft, AlignRight, ArrowDown, ArrowUp, Plus, Search, Trash2 } from "lucide-react"
import { Input } from "@/components/ui/input"
import { Switch } from "@/components/ui/switch"
import { externalOk } from "@/editor/block-env"
import { ChoiceGroup, type Choice } from "@/editor/choice-group"
import { FEATURE_ICONS, pyStrip, SOCIAL_NETWORKS } from "@/editor/new-block-spec"

// --- thumbnail parts (decorative; the radio's aria-label carries the name) -----------------------

const PHOTO = "bg-gradient-to-br from-sky-400 via-teal-400 to-amber-300"
const pic = (cls = "") => <span className={`block rounded-[2px] ${PHOTO} ${cls}`} />
const line = (w: string, cls = "bg-current") => <span className={`block h-1 rounded-full ${cls} ${w}`} />
const COLS = { 1: "grid-cols-1", 2: "grid-cols-2", 3: "grid-cols-3", 4: "grid-cols-4" } as const

/** Glyph markup from the shipped icon tables (feature-icons.json / social-icons.json), not tenant data. */
const Glyph = ({ svg, className = "size-4" }: { svg: string; className?: string }) => (
  <span aria-hidden="true" className={`inline-flex shrink-0 [&>svg]:size-full ${className}`} dangerouslySetInnerHTML={{ __html: svg }} />
)

type PickerDef = { legend: string; choices: Choice<string>[]; cols: 2 | 3 | 4 | 5; size?: "sm" | "lg"; hint?: ReactNode }

const perRow = (n: 2 | 3 | 4, cell: ReactNode): Choice<string> => ({
  value: String(n),
  label: `${n} per row`,
  short: String(n),
  visual: (
    <span className={`grid w-4/5 gap-0.5 ${COLS[n]}`}>
      {Array.from({ length: n }, (_, i) => (
        <span key={i} className="flex flex-col items-center gap-0.5 rounded-[2px] border border-current/40 p-0.5">
          {cell}
        </span>
      ))}
    </span>
  ),
})
const featureCell = (
  <>
    <span className="block size-1.5 rounded-full bg-primary" />
    {line("w-full")}
  </>
)
const cardCell = (
  <>
    {pic("h-2 w-full")}
    {line("w-full")}
  </>
)

const quoteCard = (cls = "") => (
  <span className={`flex flex-col gap-0.5 rounded-[2px] border border-current/40 p-1 ${cls}`}>
    <span className="text-[10px] leading-none font-bold">“</span>
    {line("w-full")}
    {line("w-2/3", "bg-current opacity-50")}
  </span>
)

const imageText = (side: "left" | "right", align = "items-center") => (
  <span className={`flex w-4/5 gap-1.5 ${align} ${side === "right" ? "flex-row-reverse" : ""}`}>
    {pic("h-8 w-1/2")}
    <span className="flex flex-1 flex-col gap-0.5">
      {line("w-full")}
      {line("w-3/4", "bg-current opacity-50")}
    </span>
  </span>
)

const btn = (style: string) =>
  style === "primary" ? (
    <span className="block h-2.5 w-10 rounded-full bg-primary" />
  ) : style === "secondary" ? (
    <span className="block h-2.5 w-10 rounded-full bg-primary/20" />
  ) : (
    <span className="block h-2.5 w-10 rounded-full border-2 border-primary" />
  )

const iconRow = (labels: boolean) => (
  <span className="flex items-center gap-1.5">
    {SOCIAL_NETWORKS.slice(0, labels ? 2 : 3).map((n) => (
      <span key={n.key} className="flex items-center gap-0.5">
        <Glyph svg={n.svg} className="size-3" />
        {labels && line("w-3")}
      </span>
    ))}
  </span>
)

export const NEW_PICKERS: Record<string, Record<string, PickerDef>> = {
  Features: { columns: { legend: "Features per row", choices: [perRow(2, featureCell), perRow(3, featureCell), perRow(4, featureCell)], cols: 3 } },
  CardGrid: { columns: { legend: "Cards per row", choices: [perRow(2, cardCell), perRow(3, cardCell), perRow(4, cardCell)], cols: 3 } },
  Testimonials: {
    layout: {
      legend: "Layout",
      cols: 2,
      size: "lg",
      choices: [
        { value: "grid", label: "Grid", visual: <span className="grid w-4/5 grid-cols-2 gap-1">{quoteCard()}{quoteCard()}</span> },
        { value: "single", label: "One large quote", short: "Single", visual: <span className="w-3/5">{quoteCard("border-0")}</span> },
      ],
    },
  },
  ImageText: {
    side: {
      legend: "Image side",
      cols: 2,
      size: "lg",
      choices: [
        { value: "left", label: "Image left", visual: imageText("left") },
        { value: "right", label: "Image right", visual: imageText("right") },
      ],
    },
    valign: {
      legend: "Text position",
      cols: 3,
      size: "lg",
      choices: [
        { value: "top", label: "Top", visual: imageText("left", "items-start") },
        { value: "center", label: "Middle", visual: imageText("left") },
        { value: "bottom", label: "Bottom", visual: imageText("left", "items-end") },
      ],
    },
  },
  ButtonGroup: {
    align: {
      legend: "Alignment",
      cols: 4,
      hint: "Auto follows the section alignment.",
      choices: [
        { value: "default", label: "Auto", visual: <span className="text-[11px] font-medium">Auto</span> },
        { value: "left", label: "Left", visual: <AlignLeft className="size-4" /> },
        { value: "center", label: "Centre", visual: <AlignCenter className="size-4" /> },
        { value: "right", label: "Right", visual: <AlignRight className="size-4" /> },
      ],
    },
  },
  Banner: {
    tone: {
      legend: "Style",
      cols: 3,
      choices: [
        {
          value: "info",
          label: "Notice",
          visual: <span className="flex size-full items-center justify-center border border-current/30 bg-muted">{line("w-1/2")}</span>,
        },
        {
          value: "brand",
          label: "Brand colour",
          short: "Brand",
          visual: (
            <span className="flex size-full items-center justify-center bg-primary">{line("w-1/2", "bg-primary-foreground/80")}</span>
          ),
        },
        {
          value: "accent",
          label: "Accent",
          visual: <span className="flex size-full items-center justify-center bg-primary/15">{line("w-1/2")}</span>,
        },
      ],
    },
  },
  SocialLinks: {
    style: {
      legend: "Show",
      cols: 2,
      choices: [
        { value: "icons", label: "Icons only", short: "Icons", visual: iconRow(false) },
        { value: "icons_labels", label: "Icons with names", short: "With names", visual: iconRow(true) },
      ],
    },
  },
}

const BUTTON_STYLE: PickerDef = {
  legend: "Style",
  cols: 3,
  choices: [
    { value: "primary", label: "Primary", visual: btn("primary") },
    { value: "secondary", label: "Secondary", visual: btn("secondary") },
    { value: "outline", label: "Outline", visual: btn("outline") },
  ],
}

function Picker({ def, value, onChange, numeric }: { def: PickerDef; value: unknown; onChange: (v: unknown) => void; numeric?: boolean }) {
  return (
    <ChoiceGroup
      legend={def.legend}
      value={String(value ?? def.choices[0].value)}
      choices={def.choices}
      onChange={(v) => onChange(numeric ? Number(v) : v)}
      cols={def.cols}
      size={def.size}
      hint={def.hint}
    />
  )
}

/** A closed-enum (or bounded integer) prop of a new block as a visual picker. */
export function NewBlockPicker({ type, prop, value, onChange }: { type: string; prop: string; value: unknown; onChange: (v: unknown) => void }) {
  const def = NEW_PICKERS[type][prop]
  const fallback = prop === "columns" ? "3" : def.choices[0].value
  return <Picker def={def} value={value ?? fallback} onChange={onChange} numeric={prop === "columns"} />
}

export function ButtonStylePicker({ value, onChange }: { value: unknown; onChange: (v: unknown) => void }) {
  return <Picker def={BUTTON_STYLE} value={value} onChange={onChange} />
}

export function Toggle({ label, value, onChange }: { label: string; value: unknown; onChange: (v: boolean) => void }) {
  return (
    <label className="flex cursor-pointer items-center justify-between gap-3 text-sm">
      <span>{label}</span>
      <Switch checked={value === true} aria-label={label} onCheckedChange={onChange} />
    </label>
  )
}

// --- feature icon: searchable grid ---------------------------------------------------------------

const NO_ICON = { key: "none", label: "No icon", svg: "" }

/** Searchable icon grid: a radio group (arrow keys move, the radio carries the icon's name). */
export function IconPicker({ value, onChange }: { value: string | undefined; onChange: (v: string) => void }) {
  const [q, setQ] = useState("")
  const name = useId()
  const current = value || "none"
  const shown = useMemo(() => {
    const needle = q.trim().toLowerCase()
    const all = [NO_ICON, ...FEATURE_ICONS]
    return needle ? all.filter((i) => i.label.toLowerCase().includes(needle) || i.key.includes(needle)) : all
  }, [q])
  const selected = [NO_ICON, ...FEATURE_ICONS].find((i) => i.key === current)
  return (
    <div className="grid gap-2">
      <p className="flex items-center gap-2 text-xs text-muted-foreground">
        Icon: {selected?.svg && <Glyph svg={selected.svg} />}
        <span className="font-medium text-foreground">{selected?.label ?? current}</span>
      </p>
      <div className="relative">
        <Search aria-hidden="true" className="pointer-events-none absolute top-1/2 left-2 size-3.5 -translate-y-1/2 text-muted-foreground" />
        <Input
          type="search"
          aria-label="Search icons"
          placeholder="Search icons"
          value={q}
          onChange={(e) => setQ(e.target.value)}
          className="h-8 pl-7 text-sm"
        />
      </div>
      <div role="radiogroup" aria-label="Icon" className="grid max-h-44 grid-cols-6 gap-1 overflow-y-auto p-0.5">
        {shown.map((i) => (
          <label key={i.key} title={i.label} className="cursor-pointer">
            <input
              type="radio"
              className="peer sr-only"
              name={name}
              value={i.key}
              aria-label={i.label}
              checked={current === i.key}
              onChange={() => onChange(i.key)}
            />
            <span
              aria-hidden="true"
              className="flex aspect-square items-center justify-center rounded-md border border-input bg-background text-muted-foreground transition-colors hover:border-foreground/40 peer-checked:border-primary peer-checked:text-foreground peer-checked:ring-2 peer-checked:ring-primary/30 peer-focus-visible:outline-2 peer-focus-visible:outline-offset-2 peer-focus-visible:outline-foreground"
            >
              {i.svg ? <Glyph svg={i.svg} /> : <span className="text-[10px]">None</span>}
            </span>
          </label>
        ))}
      </div>
      {!shown.length && <p className="text-xs text-muted-foreground">No icons match “{q}”.</p>}
    </div>
  )
}

// --- validated text -------------------------------------------------------------------------------

/**
 * A required text input (logo alt text). Says so up front and never writes an empty value: clearing
 * it keeps the last saved text (shown again on blur) and an error explains why.
 */
export function RequiredText({
  label,
  hint,
  value,
  onChange,
  maxLength,
  id,
}: {
  label: string
  hint: string
  value: string | undefined
  onChange: (v: string) => void
  maxLength: number
  id?: string
}) {
  const auto = useId()
  const inputId = id ?? auto
  const [draft, setDraft] = useState<string | null>(null)
  const shown = draft ?? value ?? ""
  const empty = !shown.trim()
  return (
    <div className="grid gap-1">
      <label htmlFor={inputId} className="text-xs font-medium">
        {label} <span className="text-destructive">(required)</span>
      </label>
      <Input
        id={inputId}
        required
        aria-invalid={empty}
        aria-describedby={`${inputId}-hint`}
        maxLength={maxLength}
        value={shown}
        onChange={(e) => {
          const v = e.target.value
          setDraft(v)
          if (v.trim()) onChange(v)
        }}
        onBlur={() => setDraft(null)}
      />
      <p id={`${inputId}-hint`} className={`text-xs ${empty ? "text-destructive" : "text-muted-foreground"}`}>
        {empty ? `This can’t be empty. ${hint}` : hint}
      </p>
    </div>
  )
}

/**
 * A list of short lines (pricing plan features) edited as one textarea, one item per line. An edit
 * that goes over the limits is kept on screen with an error and not saved until it fits, so a paste
 * or an extra Enter never silently drops a line or cuts one short.
 */
export function LinesField({
  value,
  onChange,
  max,
  maxLength,
  label,
}: {
  value: string[] | undefined
  onChange: (v: string[]) => void
  max: number
  maxLength: number
  label: string
}) {
  const id = useId()
  const saved = value ?? []
  const [draft, setDraft] = useState<string | null>(null)
  const textValue = draft ?? saved.join("\n")
  const lines = textValue === "" ? [] : textValue.split("\n")
  const long = lines.findIndex((l) => [...l].length > maxLength)
  const error =
    lines.length > max
      ? `Too many lines: ${lines.length} of ${max}. Remove ${lines.length - max} to save.`
      : long >= 0
        ? `Line ${long + 1} is longer than ${maxLength} characters. Shorten it to save.`
        : null
  return (
    <div className="grid gap-1">
      <label htmlFor={id} className="text-xs font-medium">
        {label}
      </label>
      <textarea
        id={id}
        rows={Math.min(Math.max(lines.length, 3), 8)}
        aria-describedby={`${id}-hint`}
        aria-invalid={!!error}
        className="w-full rounded-md border border-input bg-background px-3 py-2 text-sm aria-invalid:border-destructive"
        value={textValue}
        onChange={(e) => {
          const v = e.target.value
          const next = v === "" ? [] : v.split("\n")
          const fits = next.length <= max && next.every((l) => [...l].length <= maxLength)
          // Over the limits: keep the text on screen with an error, save nothing until it fits.
          setDraft(fits ? null : v)
          if (fits) onChange(next)
        }}
      />
      <p id={`${id}-hint`} className={`text-xs ${error ? "text-destructive" : "text-muted-foreground"}`}>
        {error ?? `One per line, up to ${max} (${lines.length}/${max}).`}
      </p>
    </div>
  )
}

// --- social links ---------------------------------------------------------------------------------

type Social = { network: string; url: string }

const placeholderFor = (network: string) =>
  network === "email" ? "mailto:hello@example.com" : `https://${network === "x" ? "x.com" : `${network}.com`}/yourname`

const schemeFor = (network: string) => (network === "email" ? "mailto:" : "https://")

/**
 * The backend's rule (catalog._social_link, the footer rule): https:// only, mailto: for email, with
 * its message. The editor also asks for something after the scheme, so a bare "https://" is flagged.
 */
export function socialUrlError(network: string, url: string): string | null {
  if (!pyStrip(url)) return "Add the address."
  const scheme = schemeFor(network)
  const filled = network === "email" ? /^mailto:\S+@\S+/i : /^https:\/\/[^/\s]+/i
  if (url.toLowerCase().startsWith(scheme) && externalOk(url) && filled.test(url)) return null
  return `Must be a valid ${scheme} URL, e.g. ${placeholderFor(network)}`
}

/** Social profile list: a network glyph picker and an address per row; add, remove, reorder. */
export function SocialLinksEditor({
  value,
  onChange,
  min,
  max,
}: {
  value: Social[] | undefined
  onChange: (v: Social[]) => void
  min: number
  max: number
}) {
  const links = value ?? []
  const base = useId()
  const used = new Set(links.map((l) => l.network))
  const free = SOCIAL_NETWORKS.filter((n) => !used.has(n.key))
  const set = (i: number, next: Social) => onChange(links.map((l, j) => (j === i ? next : l)))
  const move = (i: number, d: -1 | 1) => {
    const next = [...links]
    ;[next[i], next[i + d]] = [next[i + d], next[i]]
    onChange(next)
  }
  const pickNetwork = (i: number, network: string) => {
    const l = links[i]
    // Switching to or from email changes the scheme the address needs: start that address empty
    // (never a bare "https://" or "mailto:", which validates and would publish as a broken link).
    set(i, { network, url: schemeFor(network) === schemeFor(l.network) ? l.url : "" })
  }
  return (
    <div className="grid gap-2">
      <ul className="grid gap-2">
        {links.map((l, i) => {
          const err = socialUrlError(l.network, l.url)
          const name = SOCIAL_NETWORKS.find((n) => n.key === l.network)?.name ?? l.network
          const urlId = `${base}-url-${i}`
          return (
            <li key={`${l.network}-${i}`} className="grid gap-1.5 rounded-md border border-input p-2">
              <div className="flex items-center justify-between gap-2">
                <span className="text-xs font-medium">{name}</span>
                <span className="flex gap-0.5">
                  <IconBtn label={`Move ${name} up`} disabled={i === 0} onClick={() => move(i, -1)}>
                    <ArrowUp className="size-3.5" />
                  </IconBtn>
                  <IconBtn label={`Move ${name} down`} disabled={i === links.length - 1} onClick={() => move(i, 1)}>
                    <ArrowDown className="size-3.5" />
                  </IconBtn>
                  <IconBtn
                    label={`Remove ${name}`}
                    disabled={links.length <= min}
                    onClick={() => onChange(links.filter((_, j) => j !== i))}
                  >
                    <Trash2 className="size-3.5" />
                  </IconBtn>
                </span>
              </div>
              <NetworkGrid value={l.network} taken={used} onChange={(n) => pickNetwork(i, n)} label={`Network for link ${i + 1}`} />
              <label htmlFor={urlId} className="sr-only">
                {name} address
              </label>
              <Input
                id={urlId}
                inputMode="url"
                value={l.url}
                placeholder={placeholderFor(l.network)}
                aria-invalid={!!err}
                aria-describedby={err ? `${urlId}-err` : undefined}
                onChange={(e) => set(i, { ...l, url: e.target.value.trim() })}
                className="h-8 text-sm"
              />
              {err && (
                <p id={`${urlId}-err`} className="text-xs text-destructive">
                  {err}
                </p>
              )}
            </li>
          )
        })}
      </ul>
      <button
        type="button"
        disabled={links.length >= max || !free.length}
        // A new profile starts with no address, so it fails `required` until the address is filled in.
        onClick={() => onChange([...links, { network: free[0].key, url: "" }])}
        className="inline-flex items-center justify-center gap-1 rounded-md border border-dashed border-input px-2 py-1.5 text-xs font-medium hover:border-foreground/40 disabled:cursor-not-allowed disabled:opacity-50"
      >
        <Plus className="size-3.5" /> Add profile
      </button>
      <p className="text-xs text-muted-foreground">
        {links.length}/{max}
        {min ? `, at least ${min}` : ""}. Each network once; addresses start with https:// (email: mailto:).
      </p>
    </div>
  )
}

function IconBtn({ label, disabled, onClick, children }: { label: string; disabled?: boolean; onClick: () => void; children: ReactNode }) {
  return (
    <button
      type="button"
      aria-label={label}
      title={label}
      disabled={disabled}
      onClick={onClick}
      className="rounded p-1 text-muted-foreground hover:bg-muted hover:text-foreground focus-visible:outline-2 focus-visible:outline-foreground disabled:pointer-events-none disabled:opacity-30"
    >
      {children}
    </button>
  )
}

/** Network glyphs as a radio group; networks already used by another row are disabled. */
function NetworkGrid({ value, taken, onChange, label }: { value: string; taken: Set<string>; onChange: (n: string) => void; label: string }) {
  const name = useId()
  return (
    <div role="radiogroup" aria-label={label} className="grid grid-cols-7 gap-1">
      {SOCIAL_NETWORKS.map((n) => {
        const disabled = taken.has(n.key) && n.key !== value
        return (
          <label key={n.key} title={disabled ? `${n.name} (already added)` : n.name} className={disabled ? "cursor-not-allowed" : "cursor-pointer"}>
            <input
              type="radio"
              className="peer sr-only"
              name={name}
              value={n.key}
              aria-label={n.name}
              checked={value === n.key}
              disabled={disabled}
              onChange={() => onChange(n.key)}
            />
            <span
              aria-hidden="true"
              className="flex aspect-square items-center justify-center rounded border border-input text-muted-foreground peer-checked:border-primary peer-checked:text-foreground peer-checked:ring-2 peer-checked:ring-primary/30 peer-focus-visible:outline-2 peer-focus-visible:outline-foreground peer-disabled:opacity-30"
            >
              <Glyph svg={n.svg} className="size-3.5" />
            </span>
          </label>
        )
      })}
    </div>
  )
}
