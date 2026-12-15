/**
 * Visual controls for the Site style panel (T-46). Every picker is a native radio group, so
 * arrow keys move between choices and screen readers announce the group. Every control writes
 * only a closed-enum value, a catalogue font key or a validated #rrggbb colour (ADR-0004 §1.1).
 */
import { useId, useState, type ReactNode } from "react"
import { Check, ChevronDown, RotateCcw } from "lucide-react"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { cn } from "@/lib/utils"
import { FONTS, fontFamilyCss, getFont, type CatalogFont, type FontRole } from "@/editor/fonts"
import { normalizeHex } from "@/editor/site-style"
import { PAIRINGS, PALETTES, type FontPairing, type StylePalette } from "@/editor/style-presets"
import { useFontSamples } from "./font-samples"

const HEX_INPUT_RE = /^#?(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{6})$/
const FULL_HEX_RE = /^#?[0-9a-fA-F]{6}$/

const TILE =
  "flex w-full flex-col overflow-hidden rounded-lg border border-input bg-card text-left transition-[border-color,box-shadow] " +
  "hover:border-foreground/40 peer-checked:border-primary peer-checked:ring-2 peer-checked:ring-primary/30 " +
  "peer-focus-visible:outline-2 peer-focus-visible:outline-offset-2 peer-focus-visible:outline-foreground " +
  "peer-disabled:cursor-not-allowed peer-disabled:opacity-60"

/** One radio option rendered as a visual tile; the input stays focusable for the keyboard. */
function Tile({
  name,
  value,
  checked,
  label,
  onSelect,
  children,
  className,
}: {
  name: string
  value: string
  checked: boolean
  label: string
  onSelect: () => void
  children: ReactNode
  className?: string
}) {
  return (
    <label className={cn("relative block min-w-0 cursor-pointer", className)}>
      <input
        type="radio"
        className="peer sr-only"
        name={name}
        value={value}
        aria-label={label}
        checked={checked}
        onChange={onSelect}
      />
      <span aria-hidden="true" className={TILE}>
        {children}
      </span>
      {checked && (
        <span
          aria-hidden="true"
          className="absolute top-1.5 right-1.5 flex size-5 items-center justify-center rounded-full bg-primary text-primary-foreground shadow-sm"
        >
          <Check className="size-3" />
        </span>
      )}
    </label>
  )
}

export function Group({
  label,
  hint,
  children,
  className,
}: {
  label: string
  hint?: ReactNode
  children: (labelId: string) => ReactNode
  className?: string
}) {
  const id = useId()
  return (
    <div className={cn("grid gap-2", className)}>
      <div className="space-y-0.5">
        <p id={id} className="text-sm font-medium text-foreground">
          {label}
        </p>
        {hint && <p className="text-xs text-muted-foreground">{hint}</p>}
      </div>
      {children(id)}
    </div>
  )
}

// --- palettes -------------------------------------------------------------------------------------

function PaletteSwatch({ palette }: { palette: StylePalette }) {
  const c = palette.colors
  return (
    <>
      <span className="flex h-14 items-end gap-1 p-2" style={{ background: c.bg }}>
        <span className="h-full flex-[2] rounded-sm" style={{ background: c.primary }} />
        <span className="h-3/4 flex-1 rounded-sm" style={{ background: c.secondary }} />
        <span className="h-1/2 flex-1 rounded-sm" style={{ background: c.accent }} />
        <span
          className="flex h-full flex-1 items-center justify-center rounded-sm text-[11px] font-semibold"
          style={{ color: c.text }}
        >
          Aa
        </span>
      </span>
      <span className="truncate border-t border-input px-2 py-1.5 text-xs font-medium text-foreground">{palette.name}</span>
    </>
  )
}

export function PalettePicker({ selected, onPick }: { selected: string | null; onPick: (p: StylePalette) => void }) {
  const name = useId()
  return (
    <Group label="Palettes" hint="One click sets all five colours. You can fine-tune them below.">
      {(labelId) => (
        <div role="radiogroup" aria-labelledby={labelId} className="grid grid-cols-2 gap-2 sm:grid-cols-3">
          {PALETTES.map((p) => (
            <Tile
              key={p.id}
              name={name}
              value={p.id}
              checked={selected === p.id}
              label={`${p.name} palette`}
              onSelect={() => onPick(p)}
            >
              <PaletteSwatch palette={p} />
            </Tile>
          ))}
        </div>
      )}
    </Group>
  )
}

// --- colours --------------------------------------------------------------------------------------

/** Swatch (native colour input) + hex entry. Only a valid hex is written; "" means template default. */
export function ColorField({
  label,
  hint,
  value,
  fallback,
  onChange,
}: {
  label: string
  hint: string
  value: string | undefined
  /** Effective colour shown when the site does not set one. */
  fallback: string
  onChange: (v: string | undefined) => void
}) {
  const id = useId()
  const [draft, setDraft] = useState(value ?? "")
  const [invalid, setInvalid] = useState(false)
  // Follow outside changes (palette, reset) without an effect: adjust state while rendering.
  const [shown, setShown] = useState(value)
  if (shown !== value) {
    setShown(value)
    setDraft(value ?? "")
    setInvalid(false)
  }

  const commit = (raw: string) => {
    const text = raw.trim()
    if (text === "") {
      setInvalid(false)
      onChange(undefined)
      return
    }
    if (!HEX_INPUT_RE.test(text)) {
      setInvalid(true)
      return
    }
    setInvalid(false)
    onChange(normalizeHex(text.startsWith("#") ? text : `#${text}`)!)
  }

  return (
    <div className="grid grid-cols-[auto_1fr_auto] items-center gap-x-3 gap-y-1">
      <label
        className="relative size-10 cursor-pointer overflow-hidden rounded-md pointer-coarse:size-11 border border-input shadow-xs focus-within:outline-2 focus-within:outline-offset-2 focus-within:outline-foreground"
        style={{ background: value ?? fallback }}
      >
        <input
          type="color"
          aria-label={`${label} colour swatch`}
          className="absolute inset-0 size-full cursor-pointer opacity-0"
          value={value ?? fallback}
          onChange={(e) => onChange(normalizeHex(e.target.value)!)}
        />
      </label>
      <div className="min-w-0">
        <label htmlFor={id} className="block text-sm font-medium text-foreground">
          {label}
        </label>
        <p className="truncate text-xs text-muted-foreground">{value ? hint : `Template default · ${hint}`}</p>
      </div>
      <div className="flex items-center gap-1">
        <Input
          id={id}
          value={draft}
          placeholder={fallback}
          spellCheck={false}
          autoComplete="off"
          maxLength={7}
          aria-invalid={invalid || undefined}
          aria-describedby={invalid ? `${id}-error` : undefined}
          className="h-9 w-[5.75rem] font-mono text-xs uppercase"
          onChange={(e) => {
            setDraft(e.target.value)
            // Live-apply only a complete #rrggbb: a 3-digit prefix of a longer value must not
            // expand (#1d4 -> #11dd44) mid-typing. Short forms apply on blur or Enter.
            if (FULL_HEX_RE.test(e.target.value.trim())) commit(e.target.value)
          }}
          onBlur={(e) => commit(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter") {
              e.preventDefault()
              commit((e.target as HTMLInputElement).value)
            }
          }}
        />
        <Button
          type="button"
          variant="ghost"
          size="icon-sm"
          disabled={!value}
          aria-label={`Use the template's ${label.toLowerCase()} colour`}
          title="Template default"
          onClick={() => onChange(undefined)}
        >
          <RotateCcw />
        </Button>
      </div>
      {invalid && (
        <p id={`${id}-error`} className="col-span-3 text-xs text-destructive">
          Use a hex colour such as #1d4ed8.
        </p>
      )}
    </div>
  )
}

// --- fonts ----------------------------------------------------------------------------------------

function face(key: string | undefined): React.CSSProperties | undefined {
  const css = key ? fontFamilyCss(key) : null
  return css ? { fontFamily: css } : undefined
}

export function PairingPicker({ selected, onPick }: { selected: string | null; onPick: (p: FontPairing) => void }) {
  const name = useId()
  useFontSamples(PAIRINGS.flatMap((p) => [p.heading_font, p.body_font]))
  return (
    <Group label="Font pairings" hint="A heading and a body font that work together.">
      {(labelId) => (
        <div role="radiogroup" aria-labelledby={labelId} className="grid grid-cols-1 gap-2 sm:grid-cols-2">
          {PAIRINGS.map((p) => (
            <Tile
              key={p.id}
              name={name}
              value={p.id}
              checked={selected === p.id}
              label={`${p.name} pairing: ${getFont(p.heading_font)?.name} and ${getFont(p.body_font)?.name}`}
              onSelect={() => onPick(p)}
            >
              <span className="flex flex-col gap-0.5 px-3 py-2.5">
                <span className="truncate pr-5 text-xl leading-tight text-foreground" style={face(p.heading_font)}>
                  {p.name}
                </span>
                <span className="line-clamp-1 text-sm text-muted-foreground" style={face(p.body_font)}>
                  {p.mood}
                </span>
                <span className="truncate pt-1 text-[11px] text-muted-foreground">
                  {getFont(p.heading_font)?.name} / {getFont(p.body_font)?.name}
                </span>
              </span>
            </Tile>
          ))}
        </div>
      )}
    </Group>
  )
}

const CATEGORY_LABEL: Record<CatalogFont["category"], string> = {
  sans: "Sans serif",
  serif: "Serif",
  display: "Display",
  mono: "Monospace",
  system: "System (no download)",
}
const CATEGORY_ORDER: CatalogFont["category"][] = ["sans", "serif", "display", "mono", "system"]

/** Disclosure with one radio per catalogue font, each in its own face (loaded when opened). */
export function FontPicker({
  role,
  label,
  value,
  onChange,
  defaultLabel = "Template default",
}: {
  role: FontRole
  label: string
  value: string | undefined
  onChange: (key: string | undefined) => void
  /** Name of the first option, which clears the key ("Site default" on a section, T-62). */
  defaultLabel?: string
}) {
  const [open, setOpen] = useState(false)
  const name = useId()
  const panelId = `${name}-panel`
  const fonts = FONTS.filter((f) => f.roles.includes(role))
  useFontSamples(open ? fonts.map((f) => f.key) : value ? [value] : [])
  const current = value ? getFont(value) : undefined

  return (
    <div className="grid content-start gap-1.5">
      <p id={`${name}-label`} className="text-sm font-medium text-foreground">
        {label}
      </p>
      <button
        type="button"
        aria-expanded={open}
        aria-controls={panelId}
        aria-label={`${label}: ${current ? current.name : defaultLabel}`}
        onClick={() => setOpen((o) => !o)}
        className="flex h-11 w-full items-center justify-between gap-2 rounded-md border border-input bg-card px-3 text-left shadow-xs outline-none hover:border-foreground/40 focus-visible:ring-2 focus-visible:ring-ring/80 disabled:cursor-not-allowed disabled:opacity-60"
      >
        <span className="truncate text-base" style={face(value)}>
          {current ? current.name : defaultLabel}
        </span>
        <ChevronDown className={cn("size-4 shrink-0 text-muted-foreground transition-transform", open && "rotate-180")} aria-hidden />
      </button>
      {open && (
        <div
          id={panelId}
          role="radiogroup"
          aria-labelledby={`${name}-label`}
          className="max-h-80 overflow-y-auto rounded-md border border-input bg-card p-1.5"
        >
          <FontOption name={name} value="" checked={!value} label={defaultLabel} onSelect={() => onChange(undefined)}>
            <span className="text-sm text-muted-foreground">{defaultLabel}</span>
          </FontOption>
          {CATEGORY_ORDER.map((cat) => {
            const list = fonts.filter((f) => f.category === cat)
            if (!list.length) return null
            return (
              <div key={cat} className="pt-1.5">
                <p aria-hidden="true" className="px-2 pb-1 text-[11px] font-medium tracking-wide text-muted-foreground uppercase">
                  {CATEGORY_LABEL[cat]}
                </p>
                {list.map((f) => (
                  <FontOption
                    key={f.key}
                    name={name}
                    value={f.key}
                    checked={value === f.key}
                    label={f.name}
                    onSelect={() => onChange(f.key)}
                  >
                    <span className="truncate text-lg leading-snug" style={face(f.key)}>
                      {f.name}
                    </span>
                  </FontOption>
                ))}
              </div>
            )
          })}
        </div>
      )}
    </div>
  )
}

function FontOption({
  name,
  value,
  checked,
  label,
  onSelect,
  children,
}: {
  name: string
  value: string
  checked: boolean
  label: string
  onSelect: () => void
  children: ReactNode
}) {
  return (
    <label className="block cursor-pointer">
      <input type="radio" className="peer sr-only" name={name} value={value} aria-label={label} checked={checked} onChange={onSelect} />
      <span
        aria-hidden="true"
        className="flex min-h-10 items-center justify-between gap-2 rounded px-2 py-1 text-foreground hover:bg-accent peer-checked:bg-primary/10 peer-focus-visible:outline-2 peer-focus-visible:outline-offset-[-2px] peer-focus-visible:outline-foreground"
      >
        {children}
        {checked && <Check className="size-4 shrink-0 text-primary" />}
      </span>
    </label>
  )
}

// --- radius, spacing, buttons ----------------------------------------------------------------------

export type Option<T extends string> = { value: T; label: string; visual: ReactNode }

export function EnumPicker<T extends string>({
  label,
  hint,
  value,
  options,
  onChange,
  cols = "grid-cols-5",
}: {
  label: string
  hint?: string
  value: T
  options: Option<T>[]
  onChange: (v: T) => void
  cols?: string
}) {
  const name = useId()
  return (
    <Group label={label} hint={hint}>
      {(labelId) => (
        <div role="radiogroup" aria-labelledby={labelId} className={cn("grid gap-2 pointer-coarse:gap-1", cols)}>
          {options.map((o) => (
            <Tile key={o.value} name={name} value={o.value} checked={value === o.value} label={o.label} onSelect={() => onChange(o.value)}>
              <span className="flex h-14 items-center justify-center bg-muted/40 px-1">{o.visual}</span>
              <span className="truncate border-t border-input px-1.5 py-1 text-center text-[11px] font-medium text-foreground">
                {o.label}
              </span>
            </Tile>
          ))}
        </div>
      )}
    </Group>
  )
}
