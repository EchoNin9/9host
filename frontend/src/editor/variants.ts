/**
 * T-53 block variants (ADR-0004 §6; api/blocks/catalog.py BLOCKS). Every variant prop is a closed
 * enum, a boolean or a bounded integer whose default renders today's markup exactly.
 *
 * These props are kept out of BLOCK_DEFAULTS (Puck's defaultProps), so a block nobody has styled
 * never stores them: an existing doc opens and saves without gaining keys, and a picker that is set
 * back to the default removes its key (`variantForSave`).
 */

type P = Record<string, unknown>

export type VariantSpec =
  | { kind: "enum"; values: readonly string[] }
  | { kind: "int"; lo: number; hi: number; def: number }
  | { kind: "bool"; def: boolean }

const enumOf = (...values: string[]): VariantSpec => ({ kind: "enum", values })
const int = (lo: number, hi: number, def: number): VariantSpec => ({ kind: "int", lo, hi, def })
const bool = (def: boolean): VariantSpec => ({ kind: "bool", def })

/** Python's spec for each variant prop, in spec order (first enum value = default). */
export const VARIANT_SPECS: Record<string, Record<string, VariantSpec>> = {
  Hero: {
    align: enumOf("center", "left", "right"),
    layout: enumOf("stacked", "split-left", "split-right"),
    height: enumOf("auto", "medium", "tall", "full"),
  },
  Gallery: {
    columns: int(2, 5, 3),
    layout: enumOf("grid", "masonry"),
    captions: bool(false),
    aspect: enumOf("auto", "square", "landscape", "portrait"),
  },
  CallToAction: {
    layout: enumOf("centered", "split", "boxed"),
    tone: enumOf("default", "plain", "brand", "accent"),
  },
  PostList: {
    display: enumOf("list", "cards"),
    per_row: int(2, 4, 3),
    show_image: bool(false),
    show_date: bool(false),
    show_excerpt: bool(true),
  },
  EventList: {
    display: enumOf("list", "cards"),
    per_row: int(2, 4, 3),
    show_date: bool(true),
    show_venue: bool(true),
  },
}

/**
 * Props added by T-53 (stored only when set). Hero `align` and Gallery `columns` existed before T-53
 * and stay in BLOCK_DEFAULTS; Hero `cta2` is a {label, link} object like `cta`.
 */
export const VARIANT_KEYS: Record<string, readonly string[]> = {
  Hero: ["layout", "height", "cta2"],
  Gallery: ["layout", "captions", "aspect"],
  CallToAction: ["layout", "tone"],
  PostList: ["display", "per_row", "show_image", "show_date", "show_excerpt"],
  EventList: ["display", "per_row", "show_date", "show_venue"],
}

export function variantDefault(spec: VariantSpec): unknown {
  return spec.kind === "enum" ? spec.values[0] : spec.def
}

/** Python's validator for one prop: the normalized value, or undefined when Python would reject it. */
function check(spec: VariantSpec, value: unknown): unknown {
  if (value === undefined || value === null) return variantDefault(spec)
  if (spec.kind === "enum") return spec.values.includes(value as string) ? value : undefined
  if (spec.kind === "bool") return typeof value === "boolean" ? value : undefined
  return typeof value === "number" && Number.isInteger(value) && value >= spec.lo && value <= spec.hi ? value : undefined
}

/**
 * The variant props Python renders with, or null when Python's validate would reject the block
 * (render_doc then skips it). Applies the same cross-prop normalization as the BlockSpec `post`:
 * masonry keeps each image's own ratio (aspect -> auto); per_row is 3 unless display is cards.
 */
export function variantProps(type: string, raw: P): P | null {
  const specs = VARIANT_SPECS[type]
  if (!specs) return {}
  const out: P = {}
  for (const [key, spec] of Object.entries(specs)) {
    const v = check(spec, raw[key])
    if (v === undefined) return null
    out[key] = v
  }
  if (type === "Gallery" && out.layout === "masonry") out.aspect = "auto"
  if ((type === "PostList" || type === "EventList") && out.display !== "cards") out.per_row = 3
  return out
}

/** The value a picker writes: undefined (no key) for the default, so untouched blocks stay as they were. */
export function variantForSave(type: string, key: string, value: unknown): unknown {
  const spec = VARIANT_SPECS[type]?.[key]
  // Props that predate T-53 (Hero align, Gallery columns) are always stored, as before.
  if (!spec || !VARIANT_KEYS[type]?.includes(key)) return value
  return value === variantDefault(spec) ? undefined : value
}
