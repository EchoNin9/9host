/**
 * Header and footer settings model (T-49, ADR-0004 §3.1). Pure.
 *
 * `site.header` / `site.footer` are sparse overrides: only the keys the owner set are stored, the
 * rest come from the pinned template version, except `footer.social`, which is site-only: the
 * template's social links never appear on a site (JIN-499). Python is the truth (api/site_chrome.py); the checks
 * below mirror `validate_site_header` / `validate_site_footer` and their messages, so a bad value is
 * caught before it is sent. Previews come from POST .../chrome-preview (no TypeScript chrome mirror).
 */
import { externalOk, type BlockLink } from "@/editor/block-env"
import { SOCIAL_NETWORKS, stripControls } from "@/editor/new-block-spec"

export const HEADER_LAYOUTS = ["classic", "centered", "minimal", "split"] as const
export const FOOTER_LAYOUTS = ["simple", "columns", "social"] as const
export type HeaderLayout = (typeof HEADER_LAYOUTS)[number]
export type FooterLayout = (typeof FOOTER_LAYOUTS)[number]

export const CHROME_LIMITS = {
  footerText: 500,
  footerLinks: 20,
  linkLabel: 100,
  columns: 4,
  columnHeading: 60,
  columnLinks: 8,
  social: 12,
} as const

export const SOCIAL_KEYS = SOCIAL_NETWORKS.map((n) => n.key)

export interface HeaderOverride {
  layout?: HeaderLayout
  sticky?: boolean
  show_logo?: boolean
  show_title?: boolean
}
export interface FooterLink {
  label: string
  link: BlockLink | null
}
export interface FooterColumn {
  heading: string
  links: FooterLink[]
}
export interface SocialLink {
  network: string
  url: string
}
export interface FooterOverride {
  layout?: FooterLayout
  text?: string
  links?: FooterLink[]
  columns?: FooterColumn[]
  social?: SocialLink[]
  show_copyright?: boolean
}

/** The built-in defaults (site_chrome.HEADER_DEFAULTS / FOOTER_DEFAULTS). */
export const HEADER_DEFAULTS = { layout: "classic", sticky: false, show_logo: true, show_title: true } as const
export const FOOTER_DEFAULTS = { layout: "simple", show_copyright: true } as const

const isObj = (v: unknown): v is Record<string, unknown> => typeof v === "object" && v !== null && !Array.isArray(v)

export function sparseLink(raw: unknown): BlockLink | null {
  if (!isObj(raw) || typeof raw.kind !== "string") return null
  const kind = raw.kind as BlockLink["kind"]
  const out: BlockLink =
    kind === "page" || kind === "post"
      ? { kind, path: typeof raw.path === "string" ? raw.path : "" }
      : kind === "external"
        ? { kind, url: typeof raw.url === "string" ? raw.url : "" }
        : { kind }
  // Kept on every kind, as Python stores and renders it (see site-nav cleanLink).
  if (raw.new_tab === true) out.new_tab = true
  return out
}

const linksFrom = (v: unknown): FooterLink[] =>
  Array.isArray(v)
    ? v.map((l) => ({ label: isObj(l) && typeof l.label === "string" ? l.label : "", link: isObj(l) ? sparseLink(l.link) : null }))
    : []

/** The stored header override, keeping only known keys with the right types. */
export function headerFrom(raw: unknown): HeaderOverride {
  const out: HeaderOverride = {}
  if (!isObj(raw)) return out
  if (HEADER_LAYOUTS.includes(raw.layout as HeaderLayout)) out.layout = raw.layout as HeaderLayout
  for (const k of ["sticky", "show_logo", "show_title"] as const) if (typeof raw[k] === "boolean") out[k] = raw[k] as boolean
  return out
}

export function footerFrom(raw: unknown): FooterOverride {
  const out: FooterOverride = {}
  if (!isObj(raw)) return out
  if (FOOTER_LAYOUTS.includes(raw.layout as FooterLayout)) out.layout = raw.layout as FooterLayout
  if (typeof raw.text === "string") out.text = raw.text
  if (Array.isArray(raw.links)) out.links = linksFrom(raw.links)
  if (Array.isArray(raw.columns))
    out.columns = raw.columns.map((c) => ({
      heading: isObj(c) && typeof c.heading === "string" ? c.heading : "",
      links: isObj(c) ? linksFrom(c.links) : [],
    }))
  if (Array.isArray(raw.social))
    out.social = raw.social.filter(isObj).map((s) => ({ network: String(s.network ?? ""), url: String(s.url ?? "") }))
  if (typeof raw.show_copyright === "boolean") out.show_copyright = raw.show_copyright
  return out
}

/** Override with one key set (`undefined` removes the key, so it inherits again). */
export function withKey<T extends object, K extends keyof T>(o: T, key: K, value: T[K] | undefined): T {
  const next = { ...o }
  if (value === undefined) delete next[key]
  else next[key] = value
  return next
}

/** Body value for PUT / chrome-preview: the override, or null (inherit everything) when empty. */
export function overridePayload<T extends object>(o: T): T | null {
  return Object.keys(o).length ? o : null
}

/** Stable comparison of two overrides (key order and dense link defaults ignored). */
export function sameOverride(a: object, b: object): boolean {
  return canonical(a) === canonical(b)
}
function canonical(v: unknown): string {
  if (Array.isArray(v)) return `[${v.map(canonical).join(",")}]`
  if (isObj(v))
    return `{${Object.keys(v)
      .filter((k) => v[k] !== undefined)
      .sort()
      .map((k) => `${k}:${canonical(v[k])}`)
      .join(",")}}`
  return JSON.stringify(v)
}

// --- template defaults from the preview markup -----------------------------------------------------

export interface TemplateChrome {
  header: { layout: HeaderLayout; sticky: boolean; show_logo: boolean; show_title: boolean }
  footer: { layout: FooterLayout; show_copyright: boolean }
}

/**
 * The inherited layout and sticky setting, read from Python's own classes in a chrome-preview
 * rendered with `header: null, footer: null` (`site-header--{layout}`, `site-header--sticky`,
 * `site-footer--{layout}`). The site API doesn't expose the template version's values yet.
 * A `split` template with fewer than two menu items renders (and so reads) as `centered`. The logo
 * and title switches read from what is rendered: with no logo uploaded, `show_logo` reads as on and
 * the title always shows (render_header never leaves an empty home link).
 */
export function templateChromeFromHtml(headerHtml: string, footerHtml: string, hasLogo = false): TemplateChrome {
  const h = /class="site-header site-header--([a-z]+)( site-header--sticky)?"/.exec(headerHtml)
  const f = /class="site-footer site-footer--([a-z]+)"/.exec(footerHtml)
  const hl = h?.[1] as HeaderLayout | undefined
  const fl = f?.[1] as FooterLayout | undefined
  return {
    header: {
      layout: hl && HEADER_LAYOUTS.includes(hl) ? hl : "classic",
      sticky: !!h?.[2],
      show_logo: !hasLogo || headerHtml.includes('class="site-logo"'),
      show_title: !headerHtml || headerHtml.includes('class="site-title"'),
    },
    footer: {
      layout: fl && FOOTER_LAYOUTS.includes(fl) ? fl : "simple",
      show_copyright: !footerHtml || footerHtml.includes('class="site-footer__copy"'),
    },
  }
}

// --- validation (site_chrome.validate_site_header / validate_site_footer) -------------------------

export interface ChromeError {
  path: string
  message: string
}

const PATH_RE = /^[a-z0-9][a-z0-9_-]{0,99}$/
const pyLen = (s: string) => [...s].length

export function headerErrors(h: HeaderOverride): ChromeError[] {
  return h.show_logo === false && h.show_title === false ? [{ path: "header.show_title", message: "logo or title must be shown" }] : []
}

/** Footer link notes that Python accepts but that leave the link out of the rendered footer. */
export const NOT_SHOWN_NO_LABEL = "has no label, so it isn't shown"
export const NOT_SHOWN_NO_TARGET = "has nowhere to go, so it isn't shown"

function linkErrors(l: FooterLink, path: string, out: ChromeError[], warn: ChromeError[]) {
  if (pyLen(l.label) > CHROME_LIMITS.linkLabel) out.push({ path: `${path}.label`, message: `longer than ${CHROME_LIMITS.linkLabel} characters` })
  // Python stores a blank label or no link and drops that link when it renders: a note, not an error.
  else if (!l.label.trim()) warn.push({ path: `${path}.label`, message: NOT_SHOWN_NO_LABEL })
  const link = l.link
  if (!link) warn.push({ path: `${path}.link`, message: NOT_SHOWN_NO_TARGET })
  // core.link checks path and url after core.text has stripped control characters
  else if ((link.kind === "page" || link.kind === "post") && !PATH_RE.test(stripControls(link.path ?? "")))
    out.push({ path: `${path}.link.path`, message: "invalid path" })
  else if (link.kind === "external" && !externalOk(stripControls(link.url ?? "")))
    out.push({ path: `${path}.link.url`, message: "external links must be http(s):// or mailto:" })
}

export function socialUrlError(network: string, url: string): string | null {
  const scheme = network === "email" ? "mailto:" : "https://"
  if (pyLen(url) > 2048) return "longer than 2048 characters"
  const u = stripControls(url) // site_chrome._social: core.text strips, then the scheme and URL checks
  return u.toLowerCase().startsWith(scheme) && externalOk(u) ? null : `must be a valid ${scheme} URL`
}

/** What validate_site_footer rejects (same paths and messages). */
export function footerErrors(f: FooterOverride): ChromeError[] {
  return checkFooter(f).errors
}

/** Links Python accepts but leaves out of the footer (no label, or nowhere to go). */
export function footerWarnings(f: FooterOverride): ChromeError[] {
  return checkFooter(f).warnings
}

function checkFooter(f: FooterOverride): { errors: ChromeError[]; warnings: ChromeError[] } {
  const out: ChromeError[] = []
  const warn: ChromeError[] = []
  if (f.text !== undefined && pyLen(f.text) > CHROME_LIMITS.footerText)
    out.push({ path: "footer.text", message: `longer than ${CHROME_LIMITS.footerText} characters` })
  if (f.links) {
    if (f.links.length > CHROME_LIMITS.footerLinks) out.push({ path: "footer.links", message: `more than ${CHROME_LIMITS.footerLinks} items` })
    f.links.forEach((l, i) => linkErrors(l, `footer.links[${i}]`, out, warn))
  }
  if (f.columns) {
    if (f.columns.length > CHROME_LIMITS.columns) out.push({ path: "footer.columns", message: `more than ${CHROME_LIMITS.columns} items` })
    f.columns.forEach((c, i) => {
      const p = `footer.columns[${i}]`
      if (pyLen(c.heading) > CHROME_LIMITS.columnHeading)
        out.push({ path: `${p}.heading`, message: `longer than ${CHROME_LIMITS.columnHeading} characters` })
      if (c.links.length > CHROME_LIMITS.columnLinks) out.push({ path: `${p}.links`, message: `more than ${CHROME_LIMITS.columnLinks} items` })
      c.links.forEach((l, j) => linkErrors(l, `${p}.links[${j}]`, out, warn))
    })
  }
  if (f.social) {
    if (f.social.length > CHROME_LIMITS.social) out.push({ path: "footer.social", message: `more than ${CHROME_LIMITS.social} items` })
    const seen = new Set<string>()
    f.social.forEach((s, i) => {
      const p = `footer.social[${i}]`
      if (!SOCIAL_KEYS.includes(s.network)) out.push({ path: `${p}.network`, message: `must be one of ${SOCIAL_KEYS.join(", ")}` })
      else if (seen.has(s.network)) out.push({ path: `${p}.network`, message: "each network at most once" })
      seen.add(s.network)
      const e = socialUrlError(s.network, s.url)
      if (e) out.push({ path: `${p}.url`, message: e })
    })
  }
  return { errors: out, warnings: warn }
}

/** The footer as sent: links normalised to the sparse link shape (null links never reach here). */
export function footerPayload(f: FooterOverride): FooterOverride {
  const links = (ls: FooterLink[]) => ls.map((l) => ({ label: l.label, link: l.link }))
  const out: FooterOverride = { ...f }
  if (f.links) out.links = links(f.links)
  if (f.columns) out.columns = f.columns.map((c) => ({ heading: c.heading, links: links(c.links) }))
  if (f.social) out.social = f.social.map((s) => ({ network: s.network, url: s.url }))
  return out
}

// --- combined size (site_chrome.settings_size, ADR-0004 §7) ---------------------------------------

export const MAX_SITE_SETTINGS_BYTES = 32 * 1024
export const SETTINGS_TOO_LARGE = "Site settings larger than 32 KB"

const LINK_KEYS = new Set(["kind", "path", "url", "new_tab"])
/** Links as Python stores them (core.link fills every field), so the size matches what is stored. */
function denseLinks(v: unknown): unknown {
  if (Array.isArray(v)) return v.map(denseLinks)
  if (!isObj(v)) return v
  if (typeof v.kind === "string" && Object.keys(v).every((k) => LINK_KEYS.has(k)))
    return { kind: v.kind, path: v.path ?? "", url: v.url ?? "", new_tab: !!v.new_tab }
  return Object.fromEntries(Object.entries(v).filter(([, x]) => x !== undefined).map(([k, x]) => [k, denseLinks(x)]))
}

/**
 * UTF-8 size of the site's style + header + footer + nav as the API measures it after a save
 * (`settings_size`: compact JSON of the set ones). The PUT is refused above 32 KB, so the pages
 * check first and say which settings to trim.
 */
export function settingsBytes(settings: { style?: unknown; header?: unknown; footer?: unknown; nav?: unknown }): number {
  const set: Record<string, unknown> = {}
  for (const k of ["style", "header", "footer", "nav"] as const) if (settings[k] !== undefined && settings[k] !== null) set[k] = denseLinks(settings[k])
  return new TextEncoder().encode(JSON.stringify(set)).length
}
