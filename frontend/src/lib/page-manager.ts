/**
 * Page manager (T-56 Part 2): pure helpers for page order, the home pointer and per-page SEO.
 * The API contract is api/page_manager.py and docs/API.md (site PUT `page_order` / `home_page`,
 * page PUT `seo`). Python validates; these keep the UI's view and payloads in step with it.
 */
import { HOME_PAGE_PATH } from "@/lib/link-targets"
import { siteLiveUrl } from "@/lib/site-format"

export const SEO_TITLE_MAX = 70
export const SEO_DESCRIPTION_MAX = 200
/** Roughly what a search result shows before it cuts the text off. */
export const SERP_TITLE_MAX = 60
export const SERP_DESCRIPTION_MAX = 160
/** A social card shows about two lines of description. */
export const SOCIAL_TITLE_MAX = 70
export const SOCIAL_DESCRIPTION_MAX = 110

export interface PageSeo {
  title?: string
  description?: string
  image?: { media_id: string }
  noindex?: boolean
}

interface PageLike {
  path: string
  title?: string
  public_path?: string
}

interface SiteLike {
  editor?: string
  home_page?: string | null
  nav?: Record<string, unknown> | null
}

/** Listed pages first in `page_order`, then the rest in path order (as the API arranges them). */
export function arrangePages<T extends PageLike>(pages: T[], order: string[] | null | undefined): T[] {
  const byPath = new Map(pages.map((p) => [p.path, p]))
  const listed: T[] = []
  const seen = new Set<string>()
  for (const path of order ?? []) {
    const page = byPath.get(path)
    if (page && !seen.has(path)) {
      listed.push(page)
      seen.add(path)
    }
  }
  const rest = pages.filter((p) => !seen.has(p.path)).sort((a, b) => (a.path < b.path ? -1 : a.path > b.path ? 1 : 0))
  return [...listed, ...rest]
}

/** `list` with the item at `from` moved to `to`; the same array when nothing moves. */
export function moveItem<T>(list: T[], from: number, to: number): T[] {
  if (from === to || from < 0 || to < 0 || from >= list.length || to >= list.length) return list
  const next = list.slice()
  const [item] = next.splice(from, 1)
  next.splice(to, 0, item)
  return next
}

export const orderPayload = (pages: PageLike[]) => ({ page_order: pages.map((p) => p.path) })

/** Stored path of the page served at `/`, or null when `/` is the site's page list (rich-text default). */
export function effectiveHome(site: SiteLike, pages: PageLike[]): string | null {
  const paths = new Set(pages.map((p) => p.path))
  if (site.home_page && paths.has(site.home_page)) return site.home_page
  if (site.editor === "blocks" && paths.has(HOME_PAGE_PATH)) return HOME_PAGE_PATH
  return null
}

/** Site PUT body for "Set as home": `_home` (the blocks default) and null clear the pointer. */
export const homePayload = (path: string | null) => ({
  home_page: path && path !== HOME_PAGE_PATH ? path : null,
})

export function hasCustomMenu(site: SiteLike | null | undefined): boolean {
  const items = (site?.nav as { items?: unknown } | null | undefined)?.items
  return Array.isArray(items) && items.length > 0
}

/** Single-line text as the API stores it: runs of whitespace collapse to one space. */
export const seoText = (value: string) => value.split(/\s+/).filter(Boolean).join(" ")

export const seoCount = (value: string, max: number) => {
  const length = seoText(value).length
  return { length, max, over: length > max }
}

export interface SeoForm {
  title: string
  description: string
  imageId: string | null
  noindex: boolean
}

export const emptySeoForm = (): SeoForm => ({ title: "", description: "", imageId: null, noindex: false })

export const seoFormFrom = (seo: PageSeo | null | undefined): SeoForm => ({
  title: seo?.title ?? "",
  description: seo?.description ?? "",
  imageId: seo?.image?.media_id ?? null,
  noindex: seo?.noindex === true,
})

function normalizedSeo(form: SeoForm): PageSeo | null {
  const out: PageSeo = {}
  const title = seoText(form.title)
  const description = seoText(form.description)
  if (title) out.title = title
  if (description) out.description = description
  if (form.imageId) out.image = { media_id: form.imageId }
  if (form.noindex) out.noindex = true
  return Object.keys(out).length ? out : null
}

const sameSeo = (a: PageSeo | null, b: PageSeo | null) =>
  JSON.stringify(normalizedSeo(seoFormFrom(a))) === JSON.stringify(normalizedSeo(seoFormFrom(b)))

/**
 * The page PUT `seo` value: undefined (leave the key out) when nothing changed, which includes an
 * empty panel on a page that has none; null to remove stored SEO; else only the fields that are set.
 */
export function seoPayload(form: SeoForm, stored: PageSeo | null | undefined): PageSeo | null | undefined {
  const next = normalizedSeo(form)
  if (sameSeo(next, stored ?? null)) return undefined
  return next
}

/** At most `max` characters: cut at the last word break that fits, then "…". */
export function truncate(text: string, max: number): string {
  if (text.length <= max) return text
  const room = text.slice(0, max - 1)
  // The cut already falls at the end of a word.
  if (text[max - 1] === " ") return `${room.trimEnd()}…`
  const space = room.lastIndexOf(" ")
  const cut = space > max / 2 ? room.slice(0, space) : room
  return `${cut.trimEnd()}…`
}

interface SiteNameLike {
  name?: string
  slug?: string
}

const hostOf = (site: SiteNameLike) => (siteLiveUrl({ slug: site.slug ?? "" }) ?? "https://your-site").replace(/^https:\/\//, "")

/** Public URL path of a page: a demoted `_home` lives at its `public_path`. */
export const publicPath = (page: PageLike) =>
  page.path === HOME_PAGE_PATH ? (page.public_path ?? "") : page.path

/** The `<title>` the renderer uses: the SEO title, else "Title — Site". */
export const seoTitle = (seoTitleValue: string, page: PageLike, site: SiteNameLike) =>
  seoText(seoTitleValue) || `${page.title || site.name || ""} — ${site.name ?? ""}`

export function serpPreview(
  form: Pick<SeoForm, "title" | "description">,
  page: PageLike,
  site: SiteNameLike,
  isHome: boolean
) {
  const host = hostOf(site)
  const path = isHome ? "" : publicPath(page)
  return {
    title: truncate(seoTitle(form.title, page, site), SERP_TITLE_MAX),
    url: path ? `${host} › ${path}` : host,
    description: truncate(seoText(form.description), SERP_DESCRIPTION_MAX),
  }
}

export function socialPreview(form: Pick<SeoForm, "title" | "description">, page: PageLike, site: SiteNameLike) {
  return {
    host: hostOf(site),
    title: truncate(seoTitle(form.title, page, site), SOCIAL_TITLE_MAX),
    description: truncate(seoText(form.description), SOCIAL_DESCRIPTION_MAX),
  }
}
