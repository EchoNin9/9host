/**
 * Wraps every site page (content editor, Style, Template, Menu, Header & footer) with the site
 * sub-nav (JIN-192 E1). Rendered once outside the pages, so the nav stays mounted across section
 * switches and shows in every loading, not-found, error and ModuleLocked state too.
 *
 * - Tenant: a pathless layout route in App.tsx (renders the <Outlet/>).
 * - Superadmin: AdministerTenantPage wraps SITE_PAGES[sitePage]() (pass `children`).
 *
 * Standalone, the strip takes the page's container, horizontal padding and top padding, and the
 * page below it gets a smaller top padding. Embedded in the superadmin console (which already pads
 * the page), it's just the nav above the page. Hidden on the new-site template step (`?new=1`).
 */
import { useContext, type ReactNode } from "react"
import { Outlet, useLocation } from "react-router-dom"

import { SiteSubNav } from "@/components/site-subnav"
import { TenantScopeContext } from "@/context/tenant-scope-context"
import { isNewSiteTemplateStep } from "@/lib/site-sections"

export function SiteSectionLayout({ children }: { children?: ReactNode }) {
  const embedded = useContext(TenantScopeContext)?.embedded ?? false
  const { pathname, search } = useLocation()
  const content = children ?? <Outlet />
  if (isNewSiteTemplateStep(pathname, search)) return <>{content}</>
  if (embedded)
    return (
      <>
        <SiteSubNav />
        {content}
      </>
    )
  return (
    <div
      // The page (TenantPage) is a direct child: it keeps PAGE_CLASSES but starts closer to the strip,
      // and every state (loading, not found, …) shares the strip's width so the edges line up.
      className="flex flex-1 flex-col *:data-[slot=tenant-page]:max-w-[100rem] *:data-[slot=tenant-page]:pt-4 lg:*:data-[slot=tenant-page]:pt-5"
    >
      {/* pb-1: the 44 px links don't sit flush on the page below, so their edge stays theirs to hit. */}
      <SiteSubNav className="mx-auto w-full max-w-[100rem] px-4 pt-6 pb-1 sm:px-6 lg:px-8 lg:pt-8" />
      {content}
    </div>
  )
}
