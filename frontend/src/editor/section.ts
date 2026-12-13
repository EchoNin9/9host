/**
 * The common `section` block prop (ADR-0004 §5): mirrors validate_section and the class
 * list of _section_wrap in api/blocks/catalog.py. Closed enums only (first value = default)
 * plus a `{media_id}` reference; tenants never author classes or styles.
 */
import type { MediaRef } from "@/editor/block-env"
import { getFont, type FontRole } from "@/editor/fonts"

export const SECTION_FIELDS = {
  bg: ["none", "tint", "brand", "image"],
  overlay: ["dark", "light", "none"],
  width: ["default", "narrow", "wide", "full"],
  padding: ["default", "sm", "md", "lg", "xl"],
  align: ["default", "left", "center", "right"],
} as const

type Enums = typeof SECTION_FIELDS
export type SectionEnumKey = keyof Enums
export type Section = { -readonly [K in SectionEnumKey]?: Enums[K][number] } & {
  bg_image?: MediaRef
  /** Font-catalogue key with role `heading` (T-62); absent = the site's heading font. */
  heading_font?: string
  /** Font-catalogue key with role `body` (T-62); absent = the site's body font. */
  body_font?: string
}

/** Section font keys and the catalogue role each must have (fonts.catalog.validate_font_key). */
export const SECTION_FONT_KEYS = { heading_font: "heading", body_font: "body" } as const satisfies Record<string, FontRole>
export type SectionFontKey = keyof typeof SECTION_FONT_KEYS

const KEYS = new Set<string>([...Object.keys(SECTION_FIELDS), "bg_image", ...Object.keys(SECTION_FONT_KEYS)])
const isObject = (v: unknown): v is Record<string, unknown> => !!v && typeof v === "object" && !Array.isArray(v)

/** `{media_id}` -> normalized ref, null for none, undefined when invalid (mirrors core.media). */
function mediaRef(v: unknown): MediaRef | null | undefined {
  if (v === null || v === undefined) return null
  if (!isObject(v) || Object.keys(v).some((k) => k !== "media_id")) return undefined
  const id = v.media_id ?? ""
  if (typeof id !== "string" || id.length > 64) return undefined
  // core.text strip set (core._CTRL_RE, with the T-59a F-6 C1 and bidi controls)
  // eslint-disable-next-line no-control-regex
  const clean = id.replace(/[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\x80-\x9f\u202a-\u202e\u2066-\u2069]/g, "")
  return clean ? { media_id: clean } : null
}

/**
 * Normalized section (ADR-0004 §5.1): dependent fields dropped unless `bg` is `image`, then
 * defaults dropped. Returns `null` for "no section" and `undefined` for an invalid value
 * (Python raises; the renderer then leaves the block unwrapped).
 */
export function normalizeSection(value: unknown): Section | null | undefined {
  if (value === null || value === undefined) return null
  if (!isObject(value) || Object.keys(value).some((k) => !KEYS.has(k))) return undefined
  const out: Record<string, unknown> = {}
  for (const [key, choices] of Object.entries(SECTION_FIELDS) as [SectionEnumKey, readonly string[]][]) {
    const v = value[key]
    if (v === null || v === undefined) continue
    if (typeof v !== "string" || !choices.includes(v)) return undefined
    if (v !== choices[0]) out[key] = v
  }
  const image = mediaRef(value.bg_image)
  if (image === undefined) return undefined
  if (out.bg === "image") {
    if (!image) return undefined
    out.bg_image = image
  } else {
    delete out.overlay
  }
  for (const [key, role] of Object.entries(SECTION_FONT_KEYS)) {
    const v = value[key]
    if (v === null || v === undefined) continue
    if (typeof v !== "string" || !getFont(v)?.roles.includes(role)) return undefined
    out[key] = v
  }
  // Same key order as Python's normalized dict (the _section_obj field order).
  const ordered: Record<string, unknown> = {}
  for (const k of ["bg", "bg_image", "overlay", "width", "padding", "align", "heading_font", "body_font"])
    if (k in out) ordered[k] = out[k]
  return Object.keys(ordered).length ? (ordered as Section) : null
}

/**
 * Modifier classes for a normalized section, in §5.2 order (fonts last, T-62). `imageResolved` is false when the
 * background image is not in the site's media (renders as `bg = none`); `width` is ignored
 * inside Columns (depth > 1).
 */
export function sectionClasses(section: Section, depth: number, imageResolved: boolean): string[] {
  let bg: string = section.bg ?? "none"
  if (bg === "image" && !imageResolved) bg = "none"
  const classes: string[] = []
  if (bg !== "none") classes.push(`b-section--bg-${bg}`)
  if (bg === "image") classes.push(`b-section--overlay-${section.overlay ?? "dark"}`)
  for (const [key, prefix] of [["width", "w"], ["padding", "pad"], ["align", "align"]] as const) {
    if (key === "width" && depth > 1) continue
    const v = section[key] ?? "default"
    if (v !== "default") classes.push(`b-section--${prefix}-${v}`)
  }
  // Section fonts (T-62): after the align class, heading then body. Keys are [a-z0-9-] slugs.
  if (section.heading_font) classes.push(`b-section--hf-${section.heading_font}`)
  if (section.body_font) classes.push(`b-section--bf-${section.body_font}`)
  return classes
}

/**
 * Value to store for a section prop: the normalized object, `undefined` (no key) when nothing
 * non-default is left, or the raw value unchanged when invalid (the save path reports it).
 * Inside Columns a width is dropped first, since it renders as default there.
 */
export function sectionForSave(value: unknown, depth: number): unknown {
  let raw = value
  if (depth > 1 && isObject(raw) && "width" in raw) {
    raw = { ...raw }
    delete (raw as Record<string, unknown>).width
  }
  const norm = normalizeSection(raw)
  if (norm === undefined) return value
  return norm ?? undefined
}
