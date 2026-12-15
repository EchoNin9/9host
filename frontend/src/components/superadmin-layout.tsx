"use client"

import { Link, Navigate, Outlet, useLocation } from "react-router-dom"
import { ShieldAlert } from "lucide-react"

import { useAuth } from "@/hooks/use-auth"
import { useAdminTenants } from "@/hooks/use-admin-tenants"
import { SuperadminSidebar } from "@/components/superadmin-sidebar"
import { ShellHeader, type Crumb } from "@/components/app-shell"
import { AuthLayout, FullScreenLoading } from "@/components/auth-layout"
import { SidebarInset, SidebarProvider } from "@/components/ui/sidebar"
import { Button } from "@/components/ui/button"
import { SiteCrumbProvider, useSiteTrail } from "@/context/site-crumb-context"

const SECTION_LABELS: Record<string, string> = {
  tenants: "Tenants",
  users: "Users",
  templates: "Templates",
  edge: "Edge & domains",
}

/** The tenant console's own tabs (AdministerTenantPage); Settings is its index. */
const TENANT_TAB_LABELS: Record<string, string> = {
  sites: "Sites",
  domains: "Domains",
  users: "Users",
}

function useAdminCrumbs(): Crumb[] {
  const parts = useLocation().pathname.split("/").filter(Boolean).slice(1)
  const siteTrail = useSiteTrail(parts[0] === "tenants" && parts[1] ? `/admin/tenants/${parts[1]}` : "/admin")
  const crumbs: Crumb[] = [{ label: "Platform", to: "/admin" }]
  if (parts.length === 0) return [...crumbs, { label: "Dashboard" }]
  const section = SECTION_LABELS[parts[0]]
  if (section) crumbs.push({ label: section, to: `/admin/${parts[0]}` })
  if (parts[0] === "tenants" && parts[1]) {
    const base = `/admin/tenants/${parts[1]}`
    crumbs.push({ label: <span className="font-mono">{parts[1]}</span>, to: base })
    // A tenant console tab, and the site pages under Sites (JIN-192): … / Sites / <Site> / <Section>.
    const tab = TENANT_TAB_LABELS[parts[2]]
    if (tab) crumbs.push({ label: tab, to: `${base}/${parts[2]}` })
    if (parts[2] === "sites") crumbs.push(...siteTrail)
  }
  return crumbs
}

/** Reads the site crumb, so it renders inside SiteCrumbProvider. */
function SuperadminShellHeader() {
  return <ShellHeader crumbs={useAdminCrumbs()} />
}

/** Full-width work surfaces: the nav starts collapsed to icons there (T-58). */
const WIDE_ROUTES = /^\/admin\/templates\/[^/]+\/edit\/?$/

function SuperadminLayout() {
  const { isAuthenticated, loading: authLoading } = useAuth()
  const { loading, isSuperadmin } = useAdminTenants()
  const wide = WIDE_ROUTES.test(useLocation().pathname)

  if (authLoading || loading) return <FullScreenLoading />

  if (!isAuthenticated) {
    return <Navigate to="/login" replace />
  }

  if (!isSuperadmin) {
    return (
      <AuthLayout
        icon={ShieldAlert}
        title="Access denied"
        description="Superadmin access required. You do not have permission to view this page."
      >
        <Button asChild variant="outline" className="w-full">
          <Link to="/">Back to your tenants</Link>
        </Button>
      </AuthLayout>
    )
  }

  return (
    // Keyed so entering or leaving a wide route resets the nav to that route's default.
    <SidebarProvider key={wide ? "wide" : "default"} defaultOpen={!wide}>
      <SuperadminSidebar />
      <SidebarInset>
        <SiteCrumbProvider>
          <SuperadminShellHeader />
          <Outlet />
        </SiteCrumbProvider>
      </SidebarInset>
    </SidebarProvider>
  )
}

export { SuperadminLayout }
