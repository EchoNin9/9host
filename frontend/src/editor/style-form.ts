/**
 * Site style panel logic (T-46). Pure functions, so the panel stays a thin view.
 *
 * - Pre-fill from legacy `branding` before the first save (ADR-0004 §1.4).
 * - The PUT body for the T-41 API: `style` replaces the whole object; `logo_s3_key` stays in
 *   `branding`. A legacy site saved untouched sends nothing, so its output cannot change.
 * - Contrast warnings (warn, never block).
 * - Preview CSS: the same pieces, in the same order, as the published style.css slots 6–8
 *   (fonts, derived colours, site style + primary ink), all from the Python mirrors.
 */
import { fontFaceCss } from "./fonts"
import {
  COLOR_KEYS,
  TEMPLATE_DEFAULT_COLORS,
  TEMPLATE_PALETTE_CSS,
  cleanStyle,
  contrast,
  derivePalette,
  derivedColorsCss,
  effectiveColors,
  fontFor,
  normalizeHex,
  onColor,
  primaryInkCss,
  siteStyleCss,
  type SiteStyle,
} from "./site-style"
import fontCatalog from "./font-catalog.json"
import { templateCssUrl } from "@/lib/api-client"

export interface StyleForm {
  style: SiteStyle
  logo: string
}

export interface InitialStyleForm extends StyleForm {
  /** No `style` on the site yet: values were pre-filled from legacy branding. */
  legacy: boolean
  /** Legacy font_family that has no catalogue match (shown as a note). */
  unmatchedFont: string | null
}

export interface StyleSite {
  style?: unknown
  branding?: Record<string, unknown> | null
}

export interface StylePayload {
  style?: SiteStyle
  branding?: Record<string, string>
}

const AA = 4.5
const FALLBACK_RENDERER = "business-generic"
const LEGACY_COLORS = { primary_color: "primary", secondary_color: "secondary", background_color: "bg", text_color: "text" } as const
const SYSTEM_FONTS: Record<string, string> = { georgia: "system-serif", arial: "system-sans", helvetica: "system-sans" }
const FONT_BY_FAMILY: Record<string, string> = Object.fromEntries(
  (fontCatalog.fonts as { key: string; family: string }[]).filter((f) => f.family).map((f) => [f.family.toLowerCase(), f.key]),
)
// base_layout._COLOR_RE / _FONT_RE
const LEGACY_COLOR_RE = /^#[0-9a-fA-F]{3,8}$/
const LEGACY_FONT_RE = /^(?=.{1,100}$)(?:[A-Za-z0-9 ,-]|'[A-Za-z0-9 ,-]+')+$/ // balanced quotes (T-59a F-7)

function str(v: unknown): string {
  return typeof v === "string" ? v : ""
}

/** Legacy branding → style values (ADR-0004 §1.4). Alpha digits are dropped; bad values skipped. */
export function styleFromBranding(branding: Record<string, unknown> | null | undefined): {
  style: SiteStyle
  unmatchedFont: string | null
} {
  const style: SiteStyle = {}
  const b = branding ?? {}
  for (const [legacy, key] of Object.entries(LEGACY_COLORS)) {
    const raw = str(b[legacy])
    const hex = /^#(?:[0-9a-fA-F]{3,4}|[0-9a-fA-F]{6}|[0-9a-fA-F]{8})$/.test(raw) ? normalizeHex(raw) : null
    if (hex) style[key] = hex
  }
  const family = str(b.font_family).trim()
  let unmatchedFont: string | null = null
  if (family) {
    const lower = family.toLowerCase()
    const key = FONT_BY_FAMILY[lower] ?? SYSTEM_FONTS[lower]
    if (key && fontFor(key, "body")) style.body_font = key
    else unmatchedFont = family
  }
  return { style, unmatchedFont }
}

export function initialStyleForm(site: StyleSite): InitialStyleForm {
  const logo = str(site.branding?.logo_s3_key)
  const clean = cleanStyle(site.style)
  if (clean) return { style: clean, logo, legacy: false, unmatchedFont: null }
  const { style, unmatchedFont } = styleFromBranding(site.branding)
  return { style, logo, legacy: true, unmatchedFont }
}

/** Same stored values (after the API's normalization)? */
export function sameStyle(a: SiteStyle, b: SiteStyle): boolean {
  const ca = cleanStyle(a) ?? {}
  const cb = cleanStyle(b) ?? {}
  const keys = new Set([...Object.keys(ca), ...Object.keys(cb)]) as Set<keyof SiteStyle>
  return [...keys].every((k) => ca[k] === cb[k])
}

/**
 * PUT /api/tenant/sites/{id} body, or null when nothing changed. A style change writes the
 * whole clean style with a logo-only branding (the API refuses legacy colour/font on a styled
 * site). A logo-only change on a legacy site keeps its legacy colour and font.
 */
export function stylePayload(site: StyleSite, initial: InitialStyleForm, current: StyleForm): StylePayload | null {
  const styleChanged = !sameStyle(initial.style, current.style)
  const logoChanged = initial.logo !== current.logo
  if (!styleChanged && !logoChanged) return null
  const logoOnly: Record<string, string> = current.logo ? { logo_s3_key: current.logo } : {}
  if (styleChanged) return { style: cleanStyle(current.style) ?? {}, branding: logoOnly }
  if (!initial.legacy) return { branding: logoOnly }
  const branding: Record<string, string> = { ...logoOnly }
  for (const k of ["primary_color", "font_family"] as const) {
    const v = str(site.branding?.[k])
    if (v) branding[k] = v
  }
  return { branding }
}

export interface ContrastWarning {
  id: "text-bg" | "button"
  message: string
  ratio: number
}

function round(r: number): number {
  return Math.floor(r * 10) / 10
}

/** AA checks on the effective colours; empty for template defaults (no colour set). */
export function contrastWarnings(style: SiteStyle, defaults: Record<string, string>): ContrastWarning[] {
  if (!COLOR_KEYS.some((k) => style[k])) return []
  const eff = effectiveColors(style, null, null, defaults)
  const out: ContrastWarning[] = []
  const textBg = contrast(eff.text, eff.bg)
  if (textBg < AA)
    out.push({ id: "text-bg", ratio: textBg, message: `Text on background is ${round(textBg)}:1. Aim for at least 4.5:1 so everyone can read it.` })
  const soft = style.button === "outline" || style.button === "soft"
  const p = derivePalette(eff.primary, eff.bg, eff.text)
  const button = soft ? Math.min(contrast(p.primary_ink, eff.bg), contrast(p.primary_ink, p.tint)) : contrast(onColor(eff.primary), eff.primary)
  if (button < AA)
    out.push({
      id: "button",
      ratio: button,
      message: `Button text on your primary colour is ${round(button)}:1. Pick a darker or lighter primary to reach 4.5:1.`,
    })
  return out
}

/** Inner CSS of base_layout.branding_styles (the inline <style> legacy sites get after style.css). */
export function legacyBrandingCss(branding: Record<string, unknown> | null | undefined): string {
  if (!branding) return ""
  const ok = (k: string, re: RegExp) => {
    const v = branding[k]
    return typeof v === "string" && re.test(v) ? v : null
  }
  const parts: string[] = []
  for (const [k, prop] of [["primary_color", "--brand-primary"], ["secondary_color", "--brand-secondary"]] as const) {
    const v = ok(k, LEGACY_COLOR_RE)
    if (v) parts.push(`  ${prop}: ${v};`)
  }
  const font = ok("font_family", LEGACY_FONT_RE)
  if (font) parts.push(`  --brand-font: ${font}, sans-serif;`)
  for (const [k, prop] of [["background_color", "--brand-bg"], ["text_color", "--brand-text"]] as const) {
    const v = ok(k, LEGACY_COLOR_RE)
    if (v) parts.push(`  ${prop}: ${v};`)
  }
  return parts.length ? ":root {\n" + parts.join("\n") + "\n}\n" : ""
}

export function templateDefaults(renderer: string): Record<string, string> {
  return TEMPLATE_DEFAULT_COLORS[renderer] ?? TEMPLATE_DEFAULT_COLORS[FALLBACK_RENDERER]
}

/**
 * CSS appended after the template's canvas stylesheet in the preview. `style` null means the
 * site has no style yet (legacy branding path). The canvas stylesheet carries every CSS module,
 * so derived colours are always emitted, as on the editor canvas (published style.css emits
 * them only when a colour/button style or a sections/chrome module asks for them; the rules
 * that read them are module rules, so the visible result is the same).
 *
 * Known limit: the editor does not have the pinned template version's tokens (as on the
 * canvas), so effective colours resolve style -> renderer DEFAULT_COLORS. A site whose
 * version sets colour or schema-2 font tokens can differ in those inherited values.
 */
export function previewCss(style: SiteStyle | null, branding: Record<string, unknown> | null, renderer: string): string {
  const defaults = templateDefaults(renderer)
  if (style === null) return derivedColorsCss(effectiveColors(null, branding, null, defaults)) + legacyBrandingCss(branding)
  const clean = cleanStyle(style) ?? {}
  const eff = effectiveColors(clean, null, null, defaults)
  const fonts = [clean.heading_font, clean.body_font].filter((k): k is string => !!k)
  return (
    fontFaceCss(fonts) +
    derivedColorsCss(eff) +
    siteStyleCss(clean, eff, null, TEMPLATE_PALETTE_CSS[renderer] ?? "") +
    primaryInkCss(clean, eff, renderer)
  )
}

/** The canvas stylesheet for the preview: the site's template at its pinned version (T-47), as
 *  the page editor canvas loads it, so the preview carries the same token CSS the site publishes. */
export function styleCssHref(site: { template_id?: string | null; template_version?: number | null }): string {
  return templateCssUrl(site.template_id || "business-generic", site.template_version)
}
