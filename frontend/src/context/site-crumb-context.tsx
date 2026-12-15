/* eslint-disable react-refresh/only-export-components */
/**
 * Site name for the breadcrumbs (JIN-192 E1). The shell header sits above the routed page, so a
 * site page reports its site once loaded with `useSiteCrumb(site)`; the layouts hold it in a
 * SiteCrumbProvider and the header builds `… / Sites / <Site name> / <Section>`.
 *
 * The stored value is never cleared on unmount: moving Style → Menu on the same site keeps the
 * name on screen (no blink). It is only shown while its siteId matches the URL's, so moving to
 * another site shows a skeleton instead of the previous site's name. A page that loaded and found
 * no site reports `null`, and the header then omits the site crumb.
 */
import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react"
import { useLocation, useParams } from "react-router-dom"

import type { Crumb } from "@/components/app-shell"
import { Skeleton } from "@/components/ui/skeleton"
import { matchSitePage } from "@/lib/site-sections"

interface SiteCrumbValue {
  siteId: string
  /** null: the page loaded and the site wasn't found or failed to load. */
  name: string | null
}

interface SiteCrumbContextValue {
  crumb: SiteCrumbValue | null
  setCrumb: (c: SiteCrumbValue) => void
}

/** Default: a no-op, so pages rendered without a layout (tests, harnesses) don't throw. */
const SiteCrumbContext = createContext<SiteCrumbContextValue>({ crumb: null, setCrumb: () => {} })

export function SiteCrumbProvider({ children }: { children: ReactNode }) {
  const [crumb, setCrumbState] = useState<SiteCrumbValue | null>(null)
  const setCrumb = useCallback(
    (c: SiteCrumbValue) =>
      setCrumbState((prev) => (prev && prev.siteId === c.siteId && prev.name === c.name ? prev : c)),
    [],
  )
  const value = useMemo<SiteCrumbContextValue>(() => ({ crumb, setCrumb }), [crumb, setCrumb])
  return <SiteCrumbContext.Provider value={value}>{children}</SiteCrumbContext.Provider>
}

/**
 * Report this page's site to the breadcrumbs: `undefined` while loading (nothing reported),
 * `null` when it loaded and wasn't found or failed, else the site.
 */
export function useSiteCrumb(site: { id: string; name: string } | null | undefined) {
  const { siteId = "" } = useParams<{ siteId: string }>()
  const { setCrumb } = useContext(SiteCrumbContext)
  const id = site === undefined ? undefined : site ? site.id : siteId
  const name = site ? site.name || site.id : null
  useEffect(() => {
    if (id) setCrumb({ siteId: id, name })
  }, [id, name, setCrumb])
}

/**
 * The site part of the trail for a site page: `<Site name>` (linking to its content editor) and
 * the section label. `<Site name>` is a skeleton until the page reports this site, and is left
 * out if the site wasn't found. Empty when the URL isn't a site page.
 */
export function useSiteTrail(base: string): Crumb[] {
  const { pathname, search } = useLocation()
  const { crumb } = useContext(SiteCrumbContext)
  const match = matchSitePage(pathname, search)
  if (!match) return []
  const section: Crumb = { label: match.section.label }
  if (crumb?.siteId !== match.siteId) {
    return [
      {
        label: (
          <>
            <Skeleton aria-hidden data-testid="site-crumb-skeleton" className="inline-block h-3.5 w-24 align-middle" />
            <span className="sr-only">Loading site</span>
          </>
        ),
        keepOnMobile: true,
      },
      section,
    ]
  }
  if (crumb.name === null) return [section]
  return [{ label: crumb.name, to: `${base}/sites/${match.siteId}/edit`, keepOnMobile: true }, section]
}
