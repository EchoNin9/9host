/**
 * Data for the Menu and Header & footer pages (T-49): the site (with its stored header / footer /
 * nav), its renderer for the style CSS, its pages and posts for link pickers, and a debounced
 * chrome-preview. Loading these pages only reads; the preview POST stores nothing.
 */
import { useEffect, useMemo, useRef, useState } from "react"
import { useTenantScope } from "@/context/tenant-scope-context"
import {
  fetchChromePreview,
  fetchContentPages,
  fetchContentPosts,
  fetchSiteResult,
  fetchTemplates,
  getToken,
  type ChromePreviewResponse,
  type Site,
  type SiteChromeBody,
} from "@/lib/api"
import { initialStyleForm, previewCss, styleCssHref } from "@/editor/style-form"
import type { PageRow, PostRow } from "@/editor/block-env"

export interface SiteSettingsData {
  site: Site
  renderer: string
  pages: PageRow[]
  posts: PostRow[]
}

/**
 * `data`: undefined while loading, null when the site doesn't exist (404). Any other failure is
 * `loadError` (with `retry`), so a network or permission problem doesn't read as "Site not found".
 */
export function useSiteSettings(siteId: string) {
  const { api } = useTenantScope()
  const [data, setData] = useState<SiteSettingsData | null | undefined>(undefined)
  const [loadError, setLoadError] = useState<string | null>(null)
  const [attempt, setAttempt] = useState(0)

  useEffect(() => {
    let cancelled = false
    void (async () => {
      const token = await getToken()
      const [res, pages, posts] = await Promise.all([
        fetchSiteResult(api, token, siteId).catch(() => null),
        fetchContentPages(api, token, siteId).catch(() => []),
        fetchContentPosts(api, token, siteId).catch(() => []),
      ])
      if (!res?.ok && res?.status !== 404) {
        if (!cancelled) setLoadError(res?.error || "Network error")
        return
      }
      const site = res.ok ? res.data.site : null
      // Renderer as on the Site style page (T-46c): base_renderer, else the templates list, else the slug.
      let r = site?.base_renderer || ""
      if (site && !r && site.template_id) {
        const slug = site.template_id
        const templates = await fetchTemplates(api, token).catch(() => [])
        r = templates.find((t) => t.slug === slug)?.base_renderer || slug
      }
      if (cancelled) return
      setLoadError(null)
      setData(
        site
          ? {
              site,
              renderer: r || "business-generic",
              pages: pages.map((p) => ({ path: p.path, title: p.title })),
              posts: posts.map((p) => ({ slug: p.slug, title: p.title })) as PostRow[],
            }
          : null,
      )
    })()
    return () => {
      cancelled = true
    }
  }, [api, siteId, attempt])

  const setSite = (site: Site) => setData((d) => (d ? { ...d, site } : d))
  const retry = () => {
    setLoadError(null)
    setAttempt((n) => n + 1)
  }
  return { data, setSite, loadError, retry }
}

/** The site's own CSS for the preview: canvas stylesheet + its style (or legacy branding). */
export function useSiteCss(data: SiteSettingsData | null | undefined) {
  return useMemo(() => {
    if (!data) return { cssHref: "", css: "" }
    const { site, renderer } = data
    const form = initialStyleForm({ style: site.style, branding: site.branding as Record<string, unknown> | null })
    const css = form.legacy
      ? previewCss(null, (site.branding as Record<string, unknown>) ?? null, renderer)
      : previewCss(form.style, null, renderer)
    return { cssHref: styleCssHref(site), css }
  }, [data])
}

export interface PreviewError {
  message: string
  path: string
}

/**
 * POST .../chrome-preview for `body`, 300 ms after it last changed (ADR-0004 §3.2). `body` null
 * pauses. A 400 comes back as `error` with Python's path; the last good preview stays shown.
 */
export function useChromePreview(siteId: string, body: SiteChromeBody | null, delay = 300) {
  const { api } = useTenantScope()
  const key = body === null ? null : JSON.stringify(body)
  const [state, setState] = useState<{
    data: ChromePreviewResponse | null
    error: PreviewError | null
    key: string | null
    dataKey: string | null
  }>({ data: null, error: null, key: null, dataKey: null })
  const seq = useRef(0)

  useEffect(() => {
    if (key === null) return
    const n = ++seq.current
    const t = setTimeout(async () => {
      const token = await getToken()
      const r = await fetchChromePreview(api, token, siteId, JSON.parse(key)).catch(() => null)
      if (n !== seq.current) return
      if (r?.ok) setState({ data: r.data, error: null, key, dataKey: key })
      else
        setState((s) => ({
          ...s,
          data: s.data,
          error: { message: r?.error ?? "Preview unavailable", path: (r && !r.ok && r.path) || "" },
          key,
        }))
    }, delay)
    return () => clearTimeout(t)
  }, [api, siteId, key, delay])

  return { data: state.data, error: state.error, loading: key !== null && key !== state.key, dataKey: state.dataKey }
}
