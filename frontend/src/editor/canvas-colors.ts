/**
 * Derived colours for the editor canvas (ADR-0004 §1.2, §5.4 item 7).
 *
 * The canvas stylesheet (GET /api/templates/{slug}/css) carries every CSS module, sections included,
 * whose rules read --brand-tint, --brand-on-primary and --brand-primary-ink. Python emits those for a
 * published site in site_compiler._derived_colors; this mirrors it for the canvas:
 * effective colours from the site style, else legacy branding, then the template's DEFAULT_COLORS.
 *
 * DEFAULT_COLORS is not hard-coded here. Every renderer's canvas CSS declares the same values as
 * :root --template-primary/bg/text, so they are read from the loaded canvas stylesheet. The pinned
 * version's tokens are not available to the editor, and the canvas does not apply them either.
 */
import { fontFaceCss } from "./fonts"
import type { SectionFonts } from "./section-fonts"
import {
  TEMPLATE_PALETTE_CSS,
  cleanStyle,
  derivedColorsCss,
  effectiveColors,
  primaryInkCss,
  sectionFontsCss,
  siteStyleCss,
} from "./site-style"

export interface CanvasSiteColors {
  style?: unknown
  branding?: Record<string, unknown> | null
  /** The site's Python renderer (T-46b `base_renderer`), for the Site style palette rules. */
  renderer?: string | null
}

const KEYS = ["primary", "bg", "text"] as const

/** The template's default colours as the canvas stylesheet declares them; missing ones are left out. */
export function templateDefaultColors(doc: Document): Record<string, string> {
  const view = doc.defaultView
  if (!view) return {}
  const cs = view.getComputedStyle(doc.documentElement)
  const out: Record<string, string> = {}
  for (const k of KEYS) {
    const v = cs.getPropertyValue(`--template-${k}`).trim()
    if (v) out[k] = v
  }
  return out
}

/** The derived-colours block for the canvas, or "" when a colour cannot be resolved. */
export function canvasDerivedColorsCss(site: CanvasSiteColors | null, defaults: Record<string, string>): string {
  const style = cleanStyle(site?.style)
  const branding = site?.branding && typeof site.branding === "object" ? site.branding : null
  const eff = effectiveColors(style, branding, null, defaults)
  // A colour with no valid source comes back null: there is nothing true to emit, so emit nothing.
  if (!KEYS.every((k) => eff[k])) return ""
  return derivedColorsCss(eff)
}

/**
 * Everything the canvas adds after the template stylesheet, in style.css order (ADR-0004 §5.4
 * items 6-9): @font-face for the Site style fonts and every section font in the doc (§2.4), the
 * derived colours, the Site style rules plus the primary ink rules (T-60a, item 8) and the section
 * font rules (T-62). The primary ink's template part needs the site's renderer (T-46b base_renderer).
 */
export function canvasSiteCss(
  site: CanvasSiteColors | null,
  defaults: Record<string, string>,
  sections: SectionFonts = { heading: [], body: [] },
): string {
  const style = cleanStyle(site?.style)
  const branding = site?.branding && typeof site.branding === "object" ? site.branding : null
  const eff = effectiveColors(style, branding, null, defaults)
  const resolved = KEYS.every((k) => eff[k])
  const siteFonts = [style?.heading_font, style?.body_font].filter((k): k is string => !!k)
  const palette = (site?.renderer && TEMPLATE_PALETTE_CSS[site.renderer]) || ""
  return (
    fontFaceCss([...siteFonts, ...sections.heading, ...sections.body]) +
    (resolved
      ? derivedColorsCss(eff) + siteStyleCss(style, eff, null, palette) + primaryInkCss(style, eff, site?.renderer ?? null)
      : "") +
    sectionFontsCss(sections.heading, sections.body)
  )
}
