/**
 * Site style mirror (ADR-0004 §1.2) of api/templates/colors.py and api/templates/site_style.py.
 *
 * Python output is the truth. This mirror only previews (the Style panel, T-46); it never writes CSS
 * that gets stored. The shared goldens api/tests/fixtures/site_style/*.json -> *.css are checked by
 * pytest and vitest, so any drift in the colour maths or the emitted text fails both suites.
 */
import fontCatalog from "./font-catalog.json"

export type Rgb = [number, number, number]
export type SiteStyle = Partial<Record<StyleKey, string>>
export type StyleKey = (typeof STYLE_KEYS)[number]
export interface EffectiveColors {
  primary: string
  bg: string
  text: string
}
export interface Palette {
  on_primary: string
  tint: string
  primary_ink: string
  surface: string
  border: string
  muted: string
  heading: string
}

const WHITE = "#ffffff"
const DARK_TEXT = "#111827"
const AA = 4.5

export const COLOR_KEYS = ["primary", "secondary", "accent", "bg", "text"] as const
export const FONT_KEYS = { heading_font: "heading", body_font: "body" } as const
export const ENUMS = {
  radius: ["default", "none", "sm", "md", "lg"],
  spacing: ["default", "compact", "normal", "relaxed"],
  button: ["solid", "outline", "pill", "soft"],
} as const
export const STYLE_KEYS = [...COLOR_KEYS, "heading_font", "body_font", "radius", "spacing", "button"] as const
const RADIUS: Record<string, string> = { none: "0", sm: "4px", md: "8px", lg: "16px" }
const SPACING: Record<string, string> = { compact: "0.75rem", normal: "1rem", relaxed: "1.375rem" }
const STYLE_COLOR_RE = /^#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{6})$/
const HEX_RE = /^#([0-9a-fA-F]{3,8})$/
const TOKEN_FONT_RE = /^(?=.{1,100}$)(?:[A-Za-z0-9 ,-]|'[A-Za-z0-9 ,-]+')+$/ // base_layout._FONT_RE (T-59a F-7)
const LEGACY_COLOR_KEYS = { primary: "primary_color", bg: "background_color", text: "text_color" } as const

interface CatalogFont {
  key: string
  family: string
  roles: string[]
  stack: string
}
const FONTS: Record<string, CatalogFont> = Object.fromEntries(
  (fontCatalog.fonts as CatalogFont[]).map((f) => [f.key, f]),
)

/** fonts.catalog.font_family_css: '"Family", <stack>', or the stack alone for system fonts. */
export function fontFamilyCss(font: CatalogFont): string {
  return font.family ? `"${font.family}", ${font.stack}` : font.stack
}

export function fontFor(key: unknown, role: "heading" | "body"): CatalogFont | null {
  const font = typeof key === "string" && Object.hasOwn(FONTS, key) ? FONTS[key] : null
  return font && font.roles.includes(role) ? font : null
}

// --- colour maths (api/templates/colors.py) -------------------------------------------------------

export function parseHex(value: unknown): Rgb | null {
  const m = typeof value === "string" ? HEX_RE.exec(value) : null
  if (!m) return null
  const d = m[1]
  if (d.length === 3 || d.length === 4) return [0, 1, 2].map((i) => parseInt(d[i] + d[i], 16)) as Rgb
  if (d.length === 6 || d.length === 8) return [0, 2, 4].map((i) => parseInt(d.slice(i, i + 2), 16)) as Rgb
  return null
}

export function toHex(rgb: Rgb | number[]): string {
  return "#" + rgb.map((c) => c.toString(16).padStart(2, "0")).join("")
}

export function normalizeHex(value: unknown): string | null {
  const rgb = parseHex(value)
  return rgb ? toHex(rgb) : null
}

function lin(v: number): number {
  const c = v / 255
  return c <= 0.04045 ? c / 12.92 : Math.pow((c + 0.055) / 1.055, 2.4)
}

export function luminance(color: string): number {
  const [r, g, b] = parseHex(color)!
  return 0.2126 * lin(r) + 0.7152 * lin(g) + 0.0722 * lin(b)
}

export function contrast(a: string, b: string): number {
  const la = luminance(a)
  const lb = luminance(b)
  const [hi, lo] = la >= lb ? [la, lb] : [lb, la]
  return (hi + 0.05) / (lo + 0.05)
}

function toOklab(color: string): [number, number, number] {
  const [r, g, b] = parseHex(color)!.map(lin)
  const l = Math.cbrt(0.4122214708 * r + 0.5363325363 * g + 0.0514459929 * b)
  const m = Math.cbrt(0.2119034982 * r + 0.6806995451 * g + 0.1073969566 * b)
  const s = Math.cbrt(0.0883024619 * r + 0.2817188376 * g + 0.6299787005 * b)
  return [
    0.2104542553 * l + 0.793617785 * m - 0.0040720468 * s,
    1.9779984951 * l - 2.428592205 * m + 0.4505937099 * s,
    0.0259040371 * l + 0.7827717662 * m - 0.808675766 * s,
  ]
}

function gamma(c: number): number {
  return c <= 0.0031308 ? 12.92 * c : 1.055 * Math.pow(c, 1 / 2.4) - 0.055
}

function fromOklab([L, a, b]: [number, number, number]): string {
  const l_ = L + 0.3963377774 * a + 0.2158037573 * b
  const m_ = L - 0.1055613458 * a - 0.0638541728 * b
  const s_ = L - 0.0894841775 * a - 1.291485548 * b
  const l = l_ * l_ * l_
  const m = m_ * m_ * m_
  const s = s_ * s_ * s_
  const rgb = [
    4.0767416621 * l - 3.3077115913 * m + 0.2309699292 * s,
    -1.2684380046 * l + 2.6097574011 * m - 0.3413193965 * s,
    -0.0041960863 * l - 0.7034186147 * m + 1.707614701 * s,
  ]
  return toHex(rgb.map((c) => Math.floor(Math.min(1, Math.max(0, gamma(c))) * 255 + 0.5)))
}

export function mix(a: string, b: string, t: number): string {
  if (t <= 0) return normalizeHex(a)!
  if (t >= 1) return normalizeHex(b)!
  const la = toOklab(a)
  const lb = toOklab(b)
  return fromOklab([0, 1, 2].map((i) => la[i] + (lb[i] - la[i]) * t) as [number, number, number])
}

export function onColor(primary: string): string {
  const white = contrast(WHITE, primary)
  if (white >= AA) return WHITE
  return white >= contrast(DARK_TEXT, primary) ? WHITE : DARK_TEXT
}

export function step(color: string, against: string[], text: string): string {
  for (let i = 0; i <= 10; i++) {
    const candidate = mix(color, text, i / 10)
    if (against.every((c) => contrast(candidate, c) >= AA)) return candidate
  }
  return normalizeHex(text)!
}

export function tint(bg: string, primary: string): string {
  return mix(bg, primary, luminance(bg) > 0.2 ? 0.08 : 0.14)
}

export function muted(bg: string, text: string): string {
  for (let k = 0; k < 7; k++) {
    const candidate = mix(bg, text, (70 + 5 * k) / 100)
    if (contrast(candidate, bg) >= AA) return candidate
  }
  return normalizeHex(text)!
}

export function derivePalette(primary: string, bg: string, text: string): Palette {
  const t = tint(bg, primary)
  return {
    on_primary: onColor(primary),
    tint: t,
    primary_ink: step(primary, [bg, t], text),
    surface: mix(bg, text, 0.04),
    border: mix(bg, text, 0.14),
    muted: muted(bg, text),
    heading: normalizeHex(text)!,
  }
}

// --- site style CSS (api/templates/site_style.py) ------------------------------------------------

const HEADING_SELECTORS =
  "h1,h2,h3,h4,h5,h6,.site-title,.page-title,.hero-title,.content h1,.content h2,.content h3," +
  ".content h4,.content h5,.content h6,.b-hero__heading"
const RADIUS_SELECTORS = ".b-button,.b-cta,.b-hero__image,.b-image img,.b-gallery__img,.b-embed__frame"
const SPACE = "var(--brand-space, var(--template-spacing))"
const RHYTHM =
  `.b-hero{padding:calc(${SPACE} * 3) 1.5rem;margin-bottom:calc(${SPACE} * 2)}\n` +
  `.b-cta{padding:calc(${SPACE} * 2) 1.5rem;margin-bottom:calc(${SPACE} * 1.5)}\n` +
  `.b-richtext,.b-image,.b-gallery,.b-columns,.b-postlist,.b-eventlist,.b-linklist,.b-embed` +
  `{margin-bottom:calc(${SPACE} * 1.5)}\n` +
  `.b-columns{gap:calc(${SPACE} * 1.5)}\n` +
  `.b-gallery{gap:${SPACE}}\n` +
  `.b-divider{margin:calc(${SPACE} * 2) 0}\n`
const PRIMARY = "var(--brand-primary, var(--template-primary, #2563eb))"
const BUTTONS: Record<string, string> = {
  outline:
    `.b-button{background:transparent;color:var(--brand-primary-ink);border:2px solid ${PRIMARY};` +
    "padding:calc(0.65rem - 2px) calc(1.4rem - 2px)}\n",
  pill: ".b-button{border-radius:999px}\n",
  soft: ".b-button{background:var(--brand-tint);color:var(--brand-primary-ink)}\n",
}

function cleanValue(key: StyleKey, value: unknown): string | null {
  if (typeof value !== "string" || value === "") return null
  if ((COLOR_KEYS as readonly string[]).includes(key)) return STYLE_COLOR_RE.test(value) ? normalizeHex(value) : null
  if (key === "heading_font" || key === "body_font") return fontFor(value, FONT_KEYS[key]) ? value : null
  const choices = ENUMS[key as keyof typeof ENUMS] as readonly string[]
  return choices.slice(1).includes(value) ? value : null
}

/** Known, valid, non-default keys only; null when there is no style object. */
export function cleanStyle(style: unknown): SiteStyle | null {
  if (!style || typeof style !== "object" || Array.isArray(style)) return null
  const out: SiteStyle = {}
  for (const key of STYLE_KEYS) {
    const v = cleanValue(key, (style as Record<string, unknown>)[key])
    if (v !== null) out[key] = v
  }
  return out
}

function firstColor(...candidates: unknown[]): string | null {
  for (const c of candidates) {
    const h = normalizeHex(c)
    if (h !== null) return h
  }
  return null
}

export function effectiveColors(
  style: SiteStyle | null,
  legacyBranding: Record<string, unknown> | null,
  tokens: Record<string, unknown> | null,
  defaults: Record<string, string>,
): EffectiveColors {
  const legacy = style === null && legacyBranding ? legacyBranding : {}
  const tok = tokens ?? {}
  const pick = (key: "primary" | "bg" | "text") =>
    firstColor(style?.[key], legacy[LEGACY_COLOR_KEYS[key]], tok[key], defaults[key])!
  return { primary: pick("primary"), bg: pick("bg"), text: pick("text") }
}

export function wantsDerivedColors(style: SiteStyle | null): boolean {
  if (!style || Object.keys(style).length === 0) return false
  return COLOR_KEYS.some((k) => k in style) || style.button === "outline" || style.button === "soft"
}

export function derivedColorsCss(eff: EffectiveColors): string {
  const p = derivePalette(eff.primary, eff.bg, eff.text)
  return (
    "\n/* Derived colours (ADR-0004 §1.2) */\n" +
    `:root{--brand-on-primary:${p.on_primary};--brand-tint:${p.tint};--brand-primary-ink:${p.primary_ink}}\n`
  )
}

function tokenHeadingFont(tokens: Record<string, unknown> | null): boolean {
  const v = tokens?.heading_font
  return typeof v === "string" && TOKEN_FONT_RE.test(v)
}

/** Site style variables and rule sets; "" for null or {}. `style` must already be clean. */
export function siteStyleCss(
  style: SiteStyle | null,
  eff: EffectiveColors,
  tokens: Record<string, unknown> | null,
  paletteCss = "",
): string {
  if (!style || Object.keys(style).length === 0) return ""
  const v: string[] = []
  if (style.primary) v.push(`--brand-primary:${style.primary}`)
  if (style.secondary) v.push(`--brand-secondary:${style.secondary}`, "--template-secondary:var(--brand-secondary)")
  if (style.accent) v.push(`--brand-accent:${style.accent}`)
  const bgText = "bg" in style || "text" in style
  if (bgText) {
    for (const k of ["bg", "text"] as const) if (style[k]) v.push(`--brand-${k}:${style[k]}`)
    v.push(`--template-bg:${eff.bg}`, `--template-text:${eff.text}`)
    const p = derivePalette(eff.primary, eff.bg, eff.text)
    for (const k of ["surface", "border", "muted", "heading"] as const) v.push(`--template-${k}:${p[k]}`)
  }
  if (style.body_font) v.push(`--brand-font:${fontFamilyCss(fontFor(style.body_font, "body")!)}`)
  if (style.heading_font) v.push(`--brand-heading-font:${fontFamilyCss(fontFor(style.heading_font, "heading")!)}`)
  if (style.radius) v.push(`--brand-radius:${RADIUS[style.radius]}`)
  if (style.spacing) v.push(`--brand-space:${SPACING[style.spacing]}`)

  let css = "\n/* Site style (ADR-0004 §1.2) */\n"
  if (v.length) css += ":root{" + v.join(";") + "}\n"
  // The transparent .b-button--alt keeps its own colour; :where() keeps specificity (0,1,0) so the
  // section/CTA-tone .b-button overrides still win (mirror of api/templates/site_style.py).
  if (style.primary) css += ".b-button:not(:where(.b-button--alt)){color:var(--brand-on-primary)}\n"
  if (bgText) css += paletteCss
  if (style.heading_font) css += HEADING_SELECTORS + "{font-family:var(--brand-heading-font)}\n"
  else if (style.body_font && tokenHeadingFont(tokens)) css += "h1,h2,h3,h4{font-family:var(--template-heading-font)}\n"
  if (style.radius) css += RADIUS_SELECTORS + "{border-radius:var(--brand-radius, var(--template-radius))}\n"
  if (style.spacing) css += RHYTHM
  if (style.button && style.button in BUTTONS) css += BUTTONS[style.button]
  return css
}

// --- primary ink (api/templates/site_style.py primary_ink_css, T-60a, ADR-0004 §1.2) --------------

const INK_KEYS = ["primary", "bg", "text"] as const
/** Shared primary-as-text rules re-pointed to --brand-primary-ink (site_style.PRIMARY_INK_RULES). */
export const PRIMARY_INK_RULES =
  "a,.content a:not(:where(.b-button)),.b-postlist a,.b-linklist a,.b-button--alt{color:var(--brand-primary-ink)}\n"
/** `button: outline` border at 3:1 (site_style.OUTLINE_BORDER_RULE). */
export const OUTLINE_BORDER_RULE = ".b-button{border-color:var(--brand-primary-ink)}\n"

const MUSICIAN_HEADER_BG = "#000000"
const MUSICIAN_HEADER_LINK = "#aaa"
const MB_NAV = ".site-header .site-nav"

/** Each renderer's own primary_ink_css(eff) (api/templates/<renderer>.py); missing ones are "". */
export const TEMPLATE_PRIMARY_INK: Record<string, (eff: EffectiveColors) => string> = {
  "business-generic": () => ".site-nav a:hover,.posts-list a:hover{color:var(--brand-primary-ink)}\n",
  // The #000 header bar: resting text #aaa, current/hover the primary stepped toward white on #000.
  "musician-band": (eff) =>
    ".page-title,.page-nav a:hover,.posts-list a:hover{color:var(--brand-primary-ink)}\n" +
    `.site-header .site-menu__toggle,${MB_NAV} .site-nav__group > details > summary{color:${MUSICIAN_HEADER_LINK}}\n` +
    `${MB_NAV} > ul > li > a[aria-current="page"],${MB_NAV} > ul > li > a:hover,` +
    `${MB_NAV} .site-nav__group:has([aria-current="page"]) > details > summary` +
    `{color:${step(eff.primary, [MUSICIAN_HEADER_BG], "#ffffff")}}\n` +
    `${MB_NAV} .site-nav__group ul a{color:var(--template-text)}\n` +
    `${MB_NAV} .site-nav__group ul a[aria-current="page"],${MB_NAV} .site-nav__group ul a:hover` +
    "{color:var(--brand-primary-ink)}\n",
  "personal-resume": () => ".site-nav a:hover,.posts-list a{color:var(--brand-primary-ink)}\n",
  "personal-tech": () =>
    ".site-title,.site-nav a:hover,.page-title::before,.page-nav li a::before,.posts-list a" +
    "{color:var(--brand-primary-ink)}\n" +
    ".content a:not(:where(.b-button)){border-bottom-color:var(--brand-primary-ink)}\n",
  "professional-services": () => ".site-nav a:hover,.page-nav li a::before{color:var(--brand-primary-ink)}\n",
  "writer-journal": () => ".site-nav a:hover,.posts-list a:hover{color:var(--brand-primary-ink)}\n",
  "boutique-studio": () => ".site-nav a:hover,.posts-list a:hover{color:var(--brand-primary-ink)}\n",
  "cafe-restaurant": () => ".site-nav a:hover,.posts-list a:hover{color:var(--brand-primary-ink)}\n",
  "creative-portfolio": () => ".site-nav a:hover,.posts-list a:hover{color:var(--brand-primary-ink)}\n",
  "saas-product": () => ".site-nav a:hover,.posts-list a:hover{color:var(--brand-primary-ink)}\n",
}

/**
 * Style.css item 8, after siteStyleCss: "" unless the clean `style` sets primary, bg or text, or
 * `button: outline`, so sites that have not opted in are unchanged. `renderer` null or unknown adds
 * only the shared rules (Python's renderer=None).
 */
export function primaryInkCss(style: SiteStyle | null, eff: EffectiveColors, renderer: string | null): string {
  if (!style) return ""
  let css = ""
  if (INK_KEYS.some((k) => k in style)) {
    const own = renderer ? TEMPLATE_PRIMARY_INK[renderer] : undefined
    css += PRIMARY_INK_RULES + (own ? own(eff) : "")
  }
  if (style.button === "outline") css += OUTLINE_BORDER_RULE
  return css ? "\n/* Primary ink (T-60a, ADR-0004 §1.2) */\n" + css : ""
}

// --- section fonts CSS (api/templates/site_style.py section_fonts_css, ADR-0004 §5.4 slot 9) -------

const SECTION_HEADING_SELECTORS = HEADING_SELECTORS.split(",")
  .map((sel) => `.b-section[class*="b-section--hf-"] ${sel}`)
  .join(",")

/**
 * Per-section heading/body font rules (T-62), "" when no section sets a font. Custom properties
 * make a nested inner section win over its ancestor regardless of rule order. Unknown keys and
 * keys without the role are skipped (they never validate, so they never reach a class).
 */
export function sectionFontsCss(headingKeys: Iterable<string>, bodyKeys: Iterable<string>): string {
  const keys = (it: Iterable<string>, role: "heading" | "body") =>
    [...new Set(it)].filter((k) => fontFor(k, role)).sort()
  const heading = keys(headingKeys, "heading")
  const body = keys(bodyKeys, "body")
  if (!heading.length && !body.length) return ""
  let css = "\n/* Section fonts (ADR-0004 §5.4) */\n"
  for (const k of heading) css += `.b-section--hf-${k}{--section-heading-font:${fontFamilyCss(fontFor(k, "heading")!)}}\n`
  if (heading.length) css += SECTION_HEADING_SELECTORS + "{font-family:var(--section-heading-font)}\n"
  for (const k of body) css += `.b-section--bf-${k}{font-family:${fontFamilyCss(fontFor(k, "body")!)}}\n`
  return css
}

/**
 * Per-template data for the Style-panel preview: each renderer's DEFAULT_COLORS and palette_css()
 * (ADR-0004 §1.2). Checked against api/tests/fixtures/site_style_templates.json, which pytest checks
 * against the Python renderers.
 */
export const TEMPLATE_DEFAULT_COLORS: Record<string, Record<string, string>> = {
  "business-generic": { primary: "#2563eb", secondary: "#3b82f6", bg: "#fafbfc", text: "#1f2937", surface: "#ffffff", border: "#e5e7eb", muted: "#6b7280", heading: "#1e3a5f" },
  "musician-band": { primary: "#e11d48", secondary: "#7c3aed", bg: "#0f0f0f", text: "#f5f5f5", surface: "#1a1a1a", border: "#333333", muted: "#a3a3a3", heading: "#f5f5f5" },
  "personal-resume": { primary: "#2563eb", secondary: "#0c4a6e", bg: "#fafafa", text: "#334155", surface: "#ffffff", border: "#e2e8f0", muted: "#64748b", heading: "#0f172a" },
  "personal-tech": { primary: "#58a6ff", secondary: "#3fb950", bg: "#0e1117", text: "#c9d1d9", surface: "#161b22", border: "#30363d", muted: "#8b949e", heading: "#c9d1d9" },
  "professional-services": { primary: "#0d9488", secondary: "#0f766e", bg: "#f8fafc", text: "#475569", surface: "#ffffff", border: "#e2e8f0", muted: "#94a3b8", heading: "#0f172a" },
  "writer-journal": { primary: "#8c2d19", secondary: "#44403c", bg: "#faf7f2", text: "#1c1917", surface: "#ffffff", border: "#e7e0d6", muted: "#57534e", heading: "#1c1917" },
  "boutique-studio": { primary: "#14532d", secondary: "#1f2937", bg: "#f7f6f2", text: "#141815", surface: "#ffffff", border: "#dfddd5", muted: "#4b5550", heading: "#141815" },
  "cafe-restaurant": { primary: "#9a3412", secondary: "#166534", bg: "#fdf8f3", text: "#292018", surface: "#ffffff", border: "#e8ddd1", muted: "#5c4d42", heading: "#292018" },
  "creative-portfolio": { primary: "#e5a93c", secondary: "#94a3b8", bg: "#111214", text: "#f3f4f6", surface: "#1a1c20", border: "#2e3138", muted: "#9ca3af", heading: "#ffffff" },
  "saas-product": { primary: "#4338ca", secondary: "#0369a1", bg: "#ffffff", text: "#0f172a", surface: "#f8fafc", border: "#e2e8f0", muted: "#475569", heading: "#0f172a" },
}

export const TEMPLATE_PALETTE_CSS: Record<string, string> = {
  "business-generic":
    ".content blockquote{background:var(--brand-tint);color:var(--template-text)}\n" +
    ".media-gallery figcaption{color:var(--template-muted)}\n" +
    ".site-footer{background:var(--template-surface)}\n",
  "musician-band":
    ".content{color:var(--template-text)}\n" +
    ".content h1,.content h2,.content h3,.content h4,.posts-list a,.events-list li strong{color:var(--template-heading)}\n" +
    ".content blockquote{color:var(--template-muted)}\n" +
    ".media-gallery figcaption{color:var(--template-muted);background:var(--template-surface)}\n" +
    ".site-footer{color:var(--template-muted);border-top-color:var(--template-border);background:var(--template-surface)}\n" +
    ".site-footer a{color:var(--template-muted)}\n",
  "personal-resume":
    ":root{--template-accent-light:var(--brand-tint)}\n",
  "personal-tech":
    ":root{--template-surface-hover:var(--template-surface)}\n" +
    ".hero-title,.page-title,.content h1,.content h2,.content h3,.content h4,.events-list li strong{color:var(--template-heading)}\n",
  "professional-services":
    ":root{--template-accent-light:var(--brand-tint)}\n" +
    ".hero{background:linear-gradient(135deg, #0f172a 0%, #1e3a5f 100%)}\n" +
    ".site-footer{background:#0f172a;color:#94a3b8}\n" +
    ".site-footer a{color:#94a3b8}\n",
  "writer-journal": "",
  "boutique-studio": "",
  "cafe-restaurant": "",
  "creative-portfolio": "",
  "saas-product": "",
}
