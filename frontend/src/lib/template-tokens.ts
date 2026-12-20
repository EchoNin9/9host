/**
 * Template data helpers (ADR-0003 §5, T-32b; ADR-0004 §1.5, T-47). Pure: mirrors
 * api/templates/base_layout.py (TEMPLATE_TOKENS regexes, template_tokens_css),
 * api/template_schema.py (schema-2 token rules, preset paths) and api/templates/tokens_v2.py
 * so the admin editor validates exactly what the backend accepts.
 *
 * Every version saved from T-47 on is `tokens_schema: 2`: font tokens are font-catalogue keys
 * (heading or body role) and `accent` is a colour token.
 */
import { fontFaceCss, fontFamilyCss, fontsForRole, getFont, type CatalogFont, type FontRole } from "@/editor/fonts"

export const BASE_RENDERERS = [
  "business-generic",
  "musician-band",
  "personal-resume",
  "personal-tech",
  "professional-services",
  "writer-journal",
  "boutique-studio",
  "cafe-restaurant",
  "creative-portfolio",
  "saas-product",
] as const

export const TIERS = ["FREE", "PRO", "BUSINESS", "VIP"] as const
export const NAV_STYLES = ["default", "centered", "minimal"] as const

const COLOR_RE = /^#[0-9a-fA-F]{3,8}$/
// base_layout._FONT_RE: balanced, non-empty quotes (T-59a F-7)
const FONT_RE = /^(?=.{1,100}$)(?:[A-Za-z0-9 ,-]|'[A-Za-z0-9 ,-]+')+$/
const LENGTH_RE = /^\d{1,2}(\.\d{1,2})?(px|rem)$/

export type TokenKey =
  | "primary"
  | "secondary"
  | "bg"
  | "text"
  | "heading_font"
  | "body_font"
  | "radius"
  | "spacing"
  | "accent"
  | "muted"
  | "on_primary"
export type Tokens = Partial<Record<TokenKey, string>>

type TokenDef = {
  key: TokenKey
  label: string
  kind: "color" | "font" | "length"
  re: RegExp
  prop: string
  role?: FontRole
}

/**
 * Order matches TEMPLATE_TOKENS (so the emitted CSS matches byte for byte): accent, then the T-60b
 * muted / on_primary colours, are last. api/tests/fixtures/template_tokens_css.json pins both.
 */
export const TOKENS: TokenDef[] = [
  { key: "primary", label: "Primary", kind: "color", re: COLOR_RE, prop: "--template-primary" },
  { key: "secondary", label: "Secondary", kind: "color", re: COLOR_RE, prop: "--template-secondary" },
  { key: "bg", label: "Background", kind: "color", re: COLOR_RE, prop: "--template-bg" },
  { key: "text", label: "Text", kind: "color", re: COLOR_RE, prop: "--template-text" },
  { key: "heading_font", label: "Heading font", kind: "font", re: FONT_RE, prop: "--template-heading-font", role: "heading" },
  { key: "body_font", label: "Body font", kind: "font", re: FONT_RE, prop: "--template-body-font", role: "body" },
  { key: "radius", label: "Corner radius", kind: "length", re: LENGTH_RE, prop: "--template-radius" },
  { key: "spacing", label: "Spacing", kind: "length", re: LENGTH_RE, prop: "--template-spacing" },
  { key: "accent", label: "Accent", kind: "color", re: COLOR_RE, prop: "--template-accent" },
  { key: "muted", label: "Muted text", kind: "color", re: COLOR_RE, prop: "--template-muted" },
  { key: "on_primary", label: "Text on primary", kind: "color", re: COLOR_RE, prop: "--template-on-primary" },
]

/** Catalogue fonts offered for a font token (validate_font_key: the key must have the role). */
export function fontOptions(role: FontRole): CatalogFont[] {
  return fontsForRole(role)
}

/** Error message for one token value, or null (empty = template default). */
export function tokenError(key: TokenKey, value: string | undefined): string | null {
  if (!value) return null
  const t = TOKENS.find((x) => x.key === key)
  if (!t) return "Unknown token"
  if (t.kind === "font") {
    const font = getFont(value)
    if (!font) return "Pick a font from the list"
    if (t.role && !font.roles.includes(t.role)) return `${font.name} is a heading-only font`
    return null
  }
  if (t.re.test(value)) return null
  if (t.kind === "color") return "Use a hex colour like #2563eb"
  return "Use a size like 8px or 1rem"
}

export function tokenErrors(tokens: Tokens): Partial<Record<TokenKey, string>> {
  const out: Partial<Record<TokenKey, string>> = {}
  for (const { key } of TOKENS) {
    const e = tokenError(key, tokens[key])
    if (e) out[key] = e
  }
  return out
}

/** Tokens without empty values (the backend drops them too). */
export function cleanTokens(tokens: Tokens): Tokens {
  const out: Tokens = {}
  for (const { key } of TOKENS) if (tokens[key]) out[key] = tokens[key]
  return out
}

/**
 * Preview CSS for unsaved schema-2 tokens in the admin editor canvas. Colour, length and accent
 * tokens are exactly base_layout.template_tokens_css (style.css item 3); font tokens resolve to
 * their catalogue family and stack (item 4's :root) with their @font-face from the SPA's
 * /fonts/{version}/. The template-specific item 4 rules (tokens_v2_css) come from the server: a
 * saved version previews them through GET /api/templates/{slug}/css?version=N.
 */
export function templateTokensCss(tokens: Tokens | null | undefined): string {
  if (!tokens || typeof tokens !== "object") return ""
  const props = TOKENS.filter(
    ({ key, kind, re }) => kind !== "font" && typeof tokens[key] === "string" && re.test(tokens[key]!)
  ).map(({ key, prop }) => `  ${prop}: ${tokens[key]};`)
  let css = props.length ? "\n/* Template tokens (ADR-0003 §5) */\n:root {\n" + props.join("\n") + "\n}\n" : ""
  const fonts = TOKENS.filter(({ key, kind }) => kind === "font" && !tokenError(key, tokens[key]) && tokens[key])
  if (fonts.length) {
    css +=
      "\n/* Template tokens, schema 2 (ADR-0004 §1.5) */\n:root{" +
      fonts.map(({ key, prop }) => `${prop}:${fontFamilyCss(tokens[key]!)}`).join(";") +
      "}\n" +
      fontFaceCss(fonts.map(({ key }) => tokens[key]!))
  }
  return css
}

/** `<input type="color">` only takes #rrggbb. */
export function toColorInput(value: string | undefined, fallback = "#000000"): string {
  if (!value || !COLOR_RE.test(value)) return fallback
  const v = value.slice(1)
  if (v.length === 3 || v.length === 4) return "#" + [...v.slice(0, 3)].map((c) => c + c).join("").toLowerCase()
  if (v.length >= 6) return "#" + v.slice(0, 6).toLowerCase()
  return fallback
}

// --- preset paths (template_schema.validate_page_presets) -------------------------------

export const HOME_PRESET = "_home"
const RESERVED_PAGE_PATHS = new Set([
  "admin", "api", "login", "signup", "auth", "signin", "signout", "logout", "register",
  "settings", "billing", "dashboard", "users", "sites", "domains", "modules", "analytics",
  "_next", "static", "assets",
])
const GENERATED_PATHS = new Set(["blog", "posts", "events", "gallery"])
/** Template slugs and page paths: lowercase alnum + hyphen. */
export const SLUG_RE = /^[a-z0-9][a-z0-9-]*[a-z0-9]$|^[a-z0-9]$/

export function presetPathError(path: string, existing: string[] = []): string | null {
  if (!path) return "Enter a page path"
  if (!SLUG_RE.test(path) || path.length > 64) return "Lowercase letters, numbers and hyphens (e.g. about-us)"
  if (RESERVED_PAGE_PATHS.has(path) || GENERATED_PATHS.has(path)) return `“${path}” is reserved`
  if (existing.includes(path)) return "That page already exists"
  return null
}

export const presetLabel = (path: string) =>
  path === HOME_PRESET ? "Home" : path.replace(/-/g, " ").replace(/^./, (c) => c.toUpperCase())
