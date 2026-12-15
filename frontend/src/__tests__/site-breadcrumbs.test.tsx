/**
 * JIN-192 (E1): full breadcrumbs on every site page.
 * Tenant: `acme / Sites / <Site name> / <Section>`. Superadmin: `Platform / Tenants / acme / Sites /
 * <Site name> / <Section>`, plus the tab crumb on /admin/tenants/acme/<tab>.
 * The site name comes from the page (useSiteCrumb) via the layout's SiteCrumbProvider: a skeleton
 * until the page reports this site, omitted if the site isn't found, never a stale name from
 * another site, and no blink when moving between sections of the same site.
 */
import { afterEach, describe, expect, it, vi } from "vitest"
import { act, cleanup, render, screen, within } from "@testing-library/react"
import { createMemoryRouter, Outlet, RouterProvider, useParams } from "react-router-dom"
import type { TenantApi } from "@/lib/api-client"
import { TenantScopeContext } from "@/context/tenant-scope-context"
import { useSiteCrumb } from "@/context/site-crumb-context"

vi.hoisted(() => {
  // jsdom has no matchMedia; the theme hook (imported by app-shell) reads it at import time.
  window.matchMedia = ((query: string) => ({
    matches: false,
    media: query,
    addEventListener: () => {},
    removeEventListener: () => {},
  })) as unknown as typeof window.matchMedia
})

/** What each stub page reports per site id: undefined = still loading, null = not found. */
const sites = vi.hoisted(() => ({ value: {} as Record<string, { id: string; name: string } | null | undefined> }))

vi.mock("@/hooks/use-mobile", () => ({ useIsMobile: () => false }))
vi.mock("@/hooks/use-tenant", () => ({ useTenant: () => ({ tenantSlug: "acme", tenantBasePath: "/acme" }) }))
vi.mock("@/hooks/use-impersonation", () => ({ useImpersonation: () => ({ clearImpersonate: vi.fn(), setImpersonate: vi.fn() }) }))
vi.mock("@/hooks/use-auth", () => ({ useAuth: () => ({ isAuthenticated: true, loading: false }) }))
vi.mock("@/hooks/use-admin-tenants", () => ({ useAdminTenants: () => ({ isSuperadmin: true, loading: false }) }))
vi.mock("@/contexts/tenant-tier-provider", () => ({
  TenantTierProvider: ({ children }: { children: React.ReactNode }) => <>{children}</>,
}))
vi.mock("@/components/tenant-admin-sidebar", () => ({ TenantAdminSidebar: () => null }))
vi.mock("@/components/superadmin-sidebar", () => ({ SuperadminSidebar: () => null }))

function StubSitePage() {
  const { siteId = "" } = useParams()
  useSiteCrumb(sites.value[siteId])
  return <p>site page</p>
}

const { TenantAdminLayout } = await import("@/components/tenant-admin-layout")
const { SuperadminLayout } = await import("@/components/superadmin-layout")

const PAGES = ["edit", "template", "style", "menu", "header-footer"]

function renderTenant(path: string) {
  const router = createMemoryRouter(
    [
      {
        path: "/acme",
        element: <TenantAdminLayout />,
        children: [
          { path: "sites", element: <p>sites list</p> },
          ...PAGES.map((p) => ({ path: `sites/:siteId/${p}`, element: <StubSitePage /> })),
        ],
      },
    ],
    { initialEntries: [path] },
  )
  render(
    <TenantScopeContext.Provider
      value={{ tenantSlug: "acme", isSuperadminImpersonating: false, basePath: "/acme", api: {} as TenantApi }}
    >
      <RouterProvider router={router} />
    </TenantScopeContext.Provider>,
  )
  return router
}

function renderAdmin(path: string) {
  const router = createMemoryRouter(
    [
      {
        path: "/admin",
        element: <SuperadminLayout />,
        children: [
          {
            path: "tenants",
            element: <Outlet />,
            children: [
              { path: ":slug/:tab", element: <p>tenant tab</p> },
              { path: ":slug/sites/:siteId/:sitePage", element: <StubSitePage /> },
            ],
          },
        ],
      },
    ],
    { initialEntries: [path] },
  )
  render(<RouterProvider router={router} />)
  return router
}

const trail = () => screen.getByRole("navigation", { name: "Breadcrumb" })
/** Crumb texts in order (separators are aria-hidden list items with "/"). */
const crumbTexts = () =>
  within(trail())
    .getAllByRole("listitem")
    .map((li) => li.textContent)

afterEach(() => {
  cleanup()
  sites.value = {}
})

describe("tenant site breadcrumbs", () => {
  const ACME = { id: "s1", name: "Acme Bakery" }

  it.each([
    ["edit", "Pages"],
    ["edit?tab=media", "Media"],
    ["edit?tab=posts", "Posts"],
    ["template", "Template"],
    ["style", "Style"],
    ["menu", "Menu"],
    ["header-footer", "Header & footer"],
  ])("/acme/sites/s1/%s → acme / Sites / Acme Bakery / %s", async (page, label) => {
    sites.value = { s1: ACME }
    renderTenant(`/acme/sites/s1/${page}`)
    await screen.findByText("Acme Bakery")
    expect(crumbTexts()).toEqual(["acme", "Sites", "Acme Bakery", label])
    // Site crumb links to the content editor; the section is the current page.
    expect(within(trail()).getByRole("link", { name: "Acme Bakery" }).getAttribute("href")).toBe("/acme/sites/s1/edit")
    expect(within(trail()).getByRole("link", { name: "Sites" }).getAttribute("href")).toBe("/acme/sites")
    expect(within(trail()).getByText(label).getAttribute("aria-current")).toBe("page")
  })

  it("keeps the site crumb and its separator on mobile, truncated", async () => {
    sites.value = { s1: ACME }
    renderTenant("/acme/sites/s1/style")
    const link = await within(trail()).findByRole("link", { name: "Acme Bakery" })
    const li = link.closest("li")!
    expect(li.className).not.toContain("hidden")
    expect(li.className).toContain("max-w-[10rem]")
    const items = within(trail()).getAllByRole("listitem", { hidden: true })
    // The separator right before the section crumb shows on mobile; the one before the site doesn't.
    const sepBeforeSection = items[items.length - 2]
    expect(sepBeforeSection.textContent).toBe("/")
    expect(sepBeforeSection.className).toMatch(/(^| )block( |$)/)
    expect(sepBeforeSection.className).not.toContain("hidden")
    const sepBeforeSite = items[items.indexOf(li) - 1]
    expect(sepBeforeSite.className).toContain("hidden sm:block")
    // The section label keeps its width; the site name is what truncates.
    expect(within(trail()).getByText("Style").closest("li")!.className).toContain("shrink-0")
    // "Sites" is hidden under 640.
    expect(within(trail()).getByRole("link", { name: "Sites" }).closest("li")!.className).toContain("hidden sm:block")
  })

  it("shows a skeleton while the site loads", () => {
    sites.value = { s1: undefined }
    renderTenant("/acme/sites/s1/menu")
    expect(screen.getByTestId("site-crumb-skeleton")).toBeTruthy()
    expect(crumbTexts()).toEqual(["acme", "Sites", "Loading site", "Menu"])
  })

  it("omits the site crumb when the site isn't found", async () => {
    sites.value = { s1: null }
    renderTenant("/acme/sites/s1/style")
    await vi.waitFor(() => expect(screen.queryByTestId("site-crumb-skeleton")).toBeNull())
    expect(crumbTexts()).toEqual(["acme", "Sites", "Style"])
  })

  it("never shows site A's name on site B", async () => {
    sites.value = { a: { id: "a", name: "Site A" }, b: undefined }
    const router = renderTenant("/acme/sites/a/style")
    await screen.findByText("Site A")
    await act(() => router.navigate("/acme/sites/b/style"))
    expect(screen.queryByText("Site A")).toBeNull()
    expect(screen.getByTestId("site-crumb-skeleton")).toBeTruthy()
  })

  it("doesn't blink when moving Style → Menu on the same site", async () => {
    sites.value = { s1: ACME }
    const router = renderTenant("/acme/sites/s1/style")
    await screen.findByText("Acme Bakery")
    // The next page is still loading: the stored name for s1 stays.
    sites.value = { s1: undefined }
    await act(() => router.navigate("/acme/sites/s1/menu"))
    expect(screen.queryByTestId("site-crumb-skeleton")).toBeNull()
    expect(crumbTexts()).toEqual(["acme", "Sites", "Acme Bakery", "Menu"])
  })

  it("the sites list is unchanged: acme / Sites", () => {
    renderTenant("/acme/sites")
    expect(crumbTexts()).toEqual(["acme", "Sites"])
  })
})

describe("superadmin site breadcrumbs", () => {
  it("Platform / Tenants / acme / Sites / <Site> / <Section>", async () => {
    sites.value = { s1: { id: "s1", name: "Acme Bakery" } }
    renderAdmin("/admin/tenants/acme/sites/s1/style")
    await screen.findByText("Acme Bakery")
    expect(crumbTexts()).toEqual(["Platform", "Tenants", "acme", "Sites", "Acme Bakery", "Style"])
    expect(within(trail()).getByRole("link", { name: "Sites" }).getAttribute("href")).toBe("/admin/tenants/acme/sites")
    expect(within(trail()).getByRole("link", { name: "Acme Bakery" }).getAttribute("href")).toBe(
      "/admin/tenants/acme/sites/s1/edit",
    )
  })

  it.each([
    ["sites", "Sites"],
    ["domains", "Domains"],
    ["users", "Users"],
  ])("a tenant tab gets its crumb: /admin/tenants/acme/%s", (tab, label) => {
    renderAdmin(`/admin/tenants/acme/${tab}`)
    expect(crumbTexts()).toEqual(["Platform", "Tenants", "acme", label])
  })
})
