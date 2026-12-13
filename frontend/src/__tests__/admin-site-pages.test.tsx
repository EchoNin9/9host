/**
 * T-49 (review): a superadmin reaches the site's Style, Template, Menu and Header-and-footer pages
 * under /admin/tenants/:slug/sites/:siteId/<page>, in the tenant's impersonating scope, so the links
 * the site editor builds from basePath resolve instead of falling through to no route.
 */
import { afterEach, describe, expect, it, vi } from "vitest"
import { cleanup, render, screen } from "@testing-library/react"
import { createMemoryRouter, RouterProvider } from "react-router-dom"
import { useTenantScope } from "@/context/tenant-scope-context"

vi.mock("@/hooks/use-admin-tenants", () => ({ useAdminTenants: () => ({ isSuperadmin: true, loading: false }) }))
vi.mock("@/hooks/use-impersonation", () => ({ useImpersonation: () => ({ setImpersonate: vi.fn() }) }))
vi.mock("@/contexts/tenant-tier-provider", () => ({ TenantTierProvider: ({ children }: { children: React.ReactNode }) => <>{children}</> }))
vi.mock("@/lib/api", async (orig) => ({
  ...(await orig<typeof import("@/lib/api")>()),
  getToken: async () => "t",
  fetchAdminTenant: async () => ({ slug: "acme", name: "Acme", tier: "PRO" }),
}))
function Probe({ name }: { name: string }) {
  const { basePath, isSuperadminImpersonating } = useTenantScope()
  return <p>{`${name} ${basePath} ${isSuperadminImpersonating}`}</p>
}
vi.mock("@/pages/site-content-editor", () => ({ SiteContentEditor: () => <Probe name="editor" /> }))
vi.mock("@/pages/site-style", () => ({ SiteStylePage: () => <Probe name="style" /> }))
vi.mock("@/pages/site-template-gallery", () => ({ SiteTemplateGallery: () => <Probe name="template" /> }))
vi.mock("@/pages/site-menu", () => ({ SiteMenuPage: () => <Probe name="menu" /> }))
vi.mock("@/pages/site-header-footer", () => ({ SiteHeaderFooterPage: () => <Probe name="header-footer" /> }))

const { AdministerTenantPage } = await import("@/pages/administer-tenant")

function renderAt(path: string) {
  const router = createMemoryRouter(
    [
      { path: "/admin/tenants/:slug/sites/:siteId/edit", element: <AdministerTenantPage /> },
      { path: "/admin/tenants/:slug/sites/:siteId/:sitePage", element: <AdministerTenantPage /> },
    ],
    { initialEntries: [path] },
  )
  render(<RouterProvider router={router} />)
  return router
}

afterEach(cleanup)

describe("superadmin site pages", () => {
  it.each(["edit", "style", "template", "menu", "header-footer"])("/admin/tenants/acme/sites/s1/%s renders that page", async (page) => {
    renderAt(`/admin/tenants/acme/sites/s1/${page}`)
    const expected = page === "edit" ? "editor" : page
    expect(await screen.findByText(`${expected} /admin/tenants/acme true`)).toBeTruthy()
  })

  it("an unknown site page goes back to the site editor", async () => {
    const router = renderAt("/admin/tenants/acme/sites/s1/nope")
    expect(await screen.findByText("editor /admin/tenants/acme true")).toBeTruthy()
    expect(router.state.location.pathname).toBe("/admin/tenants/acme/sites/s1/edit")
  })
})
