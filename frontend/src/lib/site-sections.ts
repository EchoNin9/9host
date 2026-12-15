/**
 * The site sections (JIN-192 E1): one list for the site sub-nav, the breadcrumbs and the content
 * editor. Pages, Posts, Events and Media are the content editor (`edit`, `edit?tab=posts|events|media`);
 * the rest are their own routes. Order is the sub-nav order.
 */

export type ContentTab = "pages" | "posts" | "events" | "media"
export type SiteSectionId = ContentTab | "style" | "template" | "menu" | "header-footer"

export interface SiteSection {
  id: SiteSectionId
  label: string
  /** Link target under a tenant base path ("/acme" or "/admin/tenants/acme"). */
  path: (base: string, siteId: string) => string
}

const edit = (tab: ContentTab | null) => (base: string, siteId: string) =>
  `${base}/sites/${siteId}/edit${tab ? `?tab=${tab}` : ""}`
const page = (segment: string) => (base: string, siteId: string) => `${base}/sites/${siteId}/${segment}`

export const SITE_SECTIONS: readonly SiteSection[] = [
  { id: "pages", label: "Pages", path: edit(null) },
  { id: "posts", label: "Posts", path: edit("posts") },
  { id: "events", label: "Events", path: edit("events") },
  { id: "media", label: "Media", path: edit("media") },
  { id: "style", label: "Style", path: page("style") },
  { id: "template", label: "Template", path: page("template") },
  { id: "menu", label: "Menu", path: page("menu") },
  { id: "header-footer", label: "Header & footer", path: page("header-footer") },
]

/** The site page route segments (after `sites/:siteId/`). */
export const SITE_PAGE_SEGMENTS = ["edit", "template", "style", "menu", "header-footer"] as const

const CONTENT_TABS: readonly ContentTab[] = ["posts", "events", "media"]

/** The content editor's `?tab`: posts, events or media; anything else (or none) is Pages. */
export function parseContentTab(search: string | URLSearchParams): ContentTab {
  const value = (typeof search === "string" ? new URLSearchParams(search) : search).get("tab")
  return (CONTENT_TABS as readonly string[]).includes(value ?? "") ? (value as ContentTab) : "pages"
}

const SITE_PAGE_RE = new RegExp(`/sites/([^/]+)/(${SITE_PAGE_SEGMENTS.join("|")})/?$`)

/** `{ siteId, section }` for a site page URL, else null (the sites list, the Puck editor, …). */
export function matchSitePage(pathname: string, search: string): { siteId: string; section: SiteSection } | null {
  const m = SITE_PAGE_RE.exec(pathname)
  if (!m) return null
  const id: SiteSectionId = m[2] === "edit" ? parseContentTab(search) : (m[2] as SiteSectionId)
  return { siteId: decodeURIComponent(m[1]), section: SITE_SECTIONS.find((s) => s.id === id)! }
}

/** The active section for a URL, or null when it isn't a site page. */
export function activeSection(pathname: string, search: string): SiteSection | null {
  return matchSitePage(pathname, search)?.section ?? null
}

/** The new-site template step (`template?new=1`) keeps its own flow: no sub-nav there. */
export function isNewSiteTemplateStep(pathname: string, search: string): boolean {
  return /\/sites\/[^/]+\/template\/?$/.test(pathname) && new URLSearchParams(search).get("new") === "1"
}
