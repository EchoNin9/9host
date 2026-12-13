/**
 * T-46c: SiteStylePage picks the preview's Python renderer from the site's read-only
 * `base_renderer` (T-46b) first, then the GET /api/templates lookup, then the template slug.
 * A tenant fork or a data-only / deprecated / above-tier template is not in the templates list,
 * so only base_renderer gives the preview the right default colours.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { cleanup, render, screen } from "@testing-library/react"
import { createMemoryRouter, RouterProvider } from "react-router-dom"
import type { Site, Template } from "@/lib/api"
import type { TenantApi } from "@/lib/api-client"
import { TenantScopeContext } from "@/context/tenant-scope-context"
import { TEMPLATE_DEFAULT_COLORS } from "@/editor/site-style"

const api = vi.hoisted(() => ({
  fetchSite: vi.fn(),
  fetchTemplates: vi.fn(),
}))

vi.mock("@/lib/api", async (orig) => ({
  ...(await orig<typeof import("@/lib/api")>()),
  getToken: async () => "t",
  fetchSite: api.fetchSite,
  fetchTemplates: api.fetchTemplates,
}))
vi.mock("@/hooks/use-tenant-role", () => ({ useTenantRole: () => ({ role: "owner", canEdit: true }) }))
vi.mock("@/components/feature-gate", () => ({
  FeatureGate: ({ children }: { children: React.ReactNode }) => <>{children}</>,
}))

const { SiteStylePage } = await import("@/pages/site-style")

const site = (extra: Partial<Site>): Site => ({
  id: "s1",
  name: "Acme",
  slug: "acme",
  status: "DRAFT",
  style: {},
  created_at: "2026-01-01T00:00:00Z",
  updated_at: "2026-01-01T00:00:00Z",
  ...extra,
})

const tpl = (slug: string, base_renderer: string) => ({ slug, base_renderer }) as unknown as Template

function renderPage() {
  const router = createMemoryRouter(
    [{ path: "/:tenantSlug/sites/:siteId/style", element: <SiteStylePage /> }],
    { initialEntries: ["/acme/sites/s1/style"] },
  )
  render(
    <TenantScopeContext.Provider
      value={{ tenantSlug: "acme", isSuperadminImpersonating: false, basePath: "/acme", api: {} as TenantApi }}
    >
      <RouterProvider router={router} />
    </TenantScopeContext.Provider>,
  )
}

/** The Primary hex field's placeholder is the effective colour when the site sets none. */
const primaryPlaceholder = async () =>
  ((await screen.findByRole("textbox", { name: "Primary" })) as HTMLInputElement).placeholder

beforeEach(() => {
  api.fetchSite.mockReset()
  api.fetchTemplates.mockReset()
  api.fetchTemplates.mockResolvedValue([tpl("business-generic", "business-generic")])
})
afterEach(cleanup)

describe("SiteStylePage renderer", () => {
  it("uses site.base_renderer when it differs from template_id and the template is not listed", async () => {
    api.fetchSite.mockResolvedValue(site({ template_id: "acme-fork", base_renderer: "musician-band" }))
    renderPage()
    expect(await primaryPlaceholder()).toBe(TEMPLATE_DEFAULT_COLORS["musician-band"].primary)
    // base_renderer is authoritative: no templates lookup needed.
    expect(api.fetchTemplates).not.toHaveBeenCalled()
  })

  it("without base_renderer (older API) falls back to the templates list", async () => {
    api.fetchSite.mockResolvedValue(site({ template_id: "band-data" }))
    api.fetchTemplates.mockResolvedValue([tpl("band-data", "personal-tech")])
    renderPage()
    expect(await primaryPlaceholder()).toBe(TEMPLATE_DEFAULT_COLORS["personal-tech"].primary)
  })

  it("then to the template slug", async () => {
    api.fetchSite.mockResolvedValue(site({ template_id: "professional-services" }))
    renderPage()
    expect(await primaryPlaceholder()).toBe(TEMPLATE_DEFAULT_COLORS["professional-services"].primary)
  })

  it("a site with no template uses the default renderer without a templates lookup", async () => {
    api.fetchSite.mockResolvedValue(site({}))
    renderPage()
    expect(await primaryPlaceholder()).toBe(TEMPLATE_DEFAULT_COLORS["business-generic"].primary)
    expect(api.fetchTemplates).not.toHaveBeenCalled()
  })
})
