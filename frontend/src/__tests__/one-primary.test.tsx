/**
 * JIN-187 (A2): one primary (`variant="default"`) button per surface. The template gallery's
 * "Use this template" is outline at rest and only the hovered/focused card's button turns primary;
 * the dashboard's empty-state CTA defers to the header "New site"; info notices are neutral.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react"
import { createMemoryRouter, MemoryRouter, RouterProvider } from "react-router-dom"
import type { Site, Template } from "@/lib/api"
import type { TenantApi } from "@/lib/api-client"
import { TenantScopeContext } from "@/context/tenant-scope-context"

const state = vi.hoisted(() => ({ sites: [] as unknown[], templates: [] as unknown[] }))
vi.mock("@/lib/api", async (orig) => ({
  ...(await orig<typeof import("@/lib/api")>()),
  getToken: async () => "t",
  fetchTemplates: async () => state.templates,
}))
vi.mock("@/hooks/use-sites", () => ({ useSites: () => ({ sites: state.sites, loading: false, update: vi.fn() }) }))
vi.mock("@/hooks/use-tenant-role", () => ({ useTenantRole: () => ({ role: "owner", canEdit: true }) }))
vi.mock("@/hooks/use-tenant-metadata", () => ({
  useTenantMetadata: () => ({ tenant: { tier: "PRO", name: "Acme" }, loading: false, error: null, refetch: vi.fn() }),
}))
vi.mock("@/hooks/use-tenant", () => ({
  useTenant: () => ({ tenantSlug: "acme", tenantBasePath: "/acme", getSwitchTenantUrl: (s: string) => `/${s}` }),
}))
vi.mock("@/hooks/use-tenants", () => ({
  useTenants: () => ({ tenants: [{ slug: "acme", name: "Acme", role: "admin" }], loading: false, refetch: vi.fn() }),
}))
vi.mock("@/hooks/use-domains", () => ({ useDomains: () => ({ domains: [] }) }))

const { SiteTemplateGallery } = await import("@/pages/site-template-gallery")
const { TenantDashboard } = await import("@/pages/tenant-dashboard")
const { Notice } = await import("@/components/page")

/** Primary buttons on the page surface (sheets and dialogs are their own surfaces). */
const primaries = () => [...document.querySelectorAll('[data-variant="default"]')].filter((el) => !el.closest('[role="dialog"]'))

const site = (extra: Partial<Site> = {}): Site => ({
  id: "s1",
  name: "Acme",
  slug: "acme",
  status: "DRAFT",
  template_id: "business-generic",
  created_at: "2026-01-01T00:00:00Z",
  updated_at: "2026-01-01T00:00:00Z",
  ...extra,
})
const tpl = (slug: string, name: string) =>
  ({ slug, name, description: `${name} template`, tier_required: "FREE", base_renderer: slug }) as unknown as Template

beforeEach(() => {
  state.sites = [site()]
  state.templates = [tpl("business-generic", "Business"), tpl("portfolio", "Portfolio"), tpl("musician-band", "Band")]
})
afterEach(cleanup)

async function renderGallery() {
  const router = createMemoryRouter([{ path: "/acme/sites/:siteId/template", element: <SiteTemplateGallery /> }], {
    initialEntries: ["/acme/sites/s1/template"],
  })
  render(
    <TenantScopeContext.Provider value={{ tenantSlug: "acme", isSuperadminImpersonating: false, basePath: "/acme", api: {} as TenantApi }}>
      <RouterProvider router={router} />
    </TenantScopeContext.Provider>,
  )
  await screen.findByRole("button", { name: "Use the Portfolio template" })
}
const chooseBtn = (name: string) => screen.getByRole("button", { name: `Use the ${name} template` })
const card = (name: string) => chooseBtn(name).closest("article")!

describe("template gallery: one primary at a time", () => {
  it("every 'Use this template' is outline at rest", async () => {
    await renderGallery()
    expect(primaries()).toHaveLength(0)
    for (const n of ["Business", "Portfolio", "Band"]) expect(chooseBtn(n).getAttribute("data-variant")).toBe("outline")
  })

  it("hovering a card makes exactly that one primary; hovering another moves it", async () => {
    await renderGallery()
    fireEvent.mouseEnter(card("Portfolio"))
    expect(primaries()).toEqual([chooseBtn("Portfolio")])
    fireEvent.mouseLeave(card("Portfolio"))
    fireEvent.mouseEnter(card("Band"))
    expect(primaries()).toEqual([chooseBtn("Band")])
    fireEvent.mouseLeave(card("Band"))
    expect(primaries()).toHaveLength(0)
  })

  it("keyboard focus does the same, and focus moving within the card keeps it", async () => {
    await renderGallery()
    act(() => chooseBtn("Band").focus())
    expect(primaries()).toEqual([chooseBtn("Band")])
    // blur to something inside the same card keeps it active
    fireEvent.blur(card("Band"), { relatedTarget: chooseBtn("Band") })
    expect(primaries()).toEqual([chooseBtn("Band")])
    act(() => chooseBtn("Portfolio").focus())
    expect(primaries()).toEqual([chooseBtn("Portfolio")])
    act(() => chooseBtn("Portfolio").blur())
    expect(primaries()).toHaveLength(0)
  })

  it("the current template's card is never primary", async () => {
    await renderGallery()
    fireEvent.mouseEnter(card("Business"))
    expect(chooseBtn("Business").getAttribute("data-variant")).toBe("outline")
    expect(primaries()).toHaveLength(0)
  })
})

describe("dashboard", () => {
  const renderDashboard = () =>
    render(
      <MemoryRouter>
        <TenantDashboard />
      </MemoryRouter>,
    )

  it("empty state: the header 'New site' is the only primary; 'Create a site' is outline", () => {
    state.sites = []
    renderDashboard()
    expect(screen.getByText("No sites yet")).toBeTruthy()
    const p = primaries()
    expect(p).toHaveLength(1)
    expect(p[0].textContent).toContain("New site")
    expect(screen.getByRole("link", { name: "Create a site" }).getAttribute("data-variant")).toBe("outline")
  })

  it("with sites: at most one primary", () => {
    renderDashboard()
    expect(primaries().length).toBeLessThanOrEqual(1)
  })
})

describe("Notice tone=info", () => {
  it("is neutral: no info colour classes, a muted icon", () => {
    render(<Notice tone="info">Heads up</Notice>)
    const n = screen.getByRole("status")
    expect(n.className).not.toMatch(/\binfo\b|-info\/|text-info|bg-info|border-info/)
    expect(n.className).toContain("bg-muted/40")
    expect(n.className).toContain("[&>svg]:text-muted-foreground")
  })
})
