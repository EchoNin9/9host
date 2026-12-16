/**
 * T-46c: SiteStylePage picks the preview's Python renderer from the site's read-only
 * `base_renderer` (T-46b) first, then the GET /api/templates lookup, then the template slug.
 * A tenant fork or a data-only / deprecated / above-tier template is not in the templates list,
 * so only base_renderer gives the preview the right default colours.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { cleanup, fireEvent, render, screen, within } from "@testing-library/react"
import { createMemoryRouter, RouterProvider } from "react-router-dom"
import type { Site, Template } from "@/lib/api"
import type { TenantApi } from "@/lib/api-client"
import { TenantScopeContext } from "@/context/tenant-scope-context"
import { TEMPLATE_DEFAULT_COLORS } from "@/editor/site-style"
import { styleCssHref } from "@/editor/style-form"

const api = vi.hoisted(() => ({
  fetchSite: vi.fn(),
  fetchTemplates: vi.fn(),
  updateSite: vi.fn(),
}))

vi.mock("@/lib/api", async (orig) => ({
  ...(await orig<typeof import("@/lib/api")>()),
  getToken: async () => "t",
  fetchSite: api.fetchSite,
  fetchTemplates: api.fetchTemplates,
  updateSite: api.updateSite,
}))
vi.mock("@/hooks/use-tenant-role", () => ({ useTenantRole: () => ({ role: "owner", canEdit: true }) }))
vi.mock("@/components/feature-gate", () => ({
  FeatureGate: ({ children }: { children: React.ReactNode }) => <>{children}</>,
}))

const { SiteStylePage } = await import("@/pages/site-style")
const { SiteSectionLayout } = await import("@/components/site-section-layout")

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
    [
      {
        element: <SiteSectionLayout />,
        children: [
          { path: "/:tenantSlug/sites/:siteId/style", element: <SiteStylePage /> },
          { path: "/:tenantSlug/sites/:siteId/menu", element: <p>menu page</p> },
        ],
      },
    ],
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

describe("SiteStylePage in the site sub-nav (JIN-192)", () => {
  it("a sub-nav click with unsaved changes opens the unsaved-changes guard", async () => {
    api.fetchSite.mockResolvedValue(site({ template_id: "business-generic" }))
    renderPage()
    const primary = await screen.findByRole("textbox", { name: "Primary" })
    fireEvent.change(primary, { target: { value: "#123456" } })
    expect(await screen.findByText("Unsaved changes")).toBeTruthy()

    const nav = screen.getByRole("navigation", { name: "Site sections" })
    fireEvent.click(within(within(nav).getByRole("list")).getByRole("link", { name: "Menu" }))
    const dialog = await screen.findByRole("alertdialog", { name: "Leave without saving?" })
    expect(screen.queryByText("menu page")).toBeNull()

    // Keep editing: stays on Style with the edit intact.
    fireEvent.click(within(dialog).getByRole("button", { name: "Keep editing" }))
    await vi.waitFor(() => expect(screen.queryByRole("alertdialog")).toBeNull())
    expect((screen.getByRole("textbox", { name: "Primary" }) as HTMLInputElement).value).toBe("#123456")

    // Leave: navigates.
    fireEvent.click(within(within(nav).getByRole("list")).getByRole("link", { name: "Menu" }))
    const again = await screen.findByRole("alertdialog", { name: "Leave without saving?" })
    fireEvent.click(within(again).getByRole("button", { name: "Leave without saving" }))
    expect(await screen.findByText("menu page")).toBeTruthy()
  })
})

describe("SiteStylePage preview (JIN-194)", () => {
  it("a fork with a pinned version links the template's versioned css (not base_renderer), at tablet width", async () => {
    const fork = site({ template_id: "acme-fork", base_renderer: "musician-band", template_version: 3 })
    api.fetchSite.mockResolvedValue(fork)
    renderPage()
    const frame = await screen.findByTitle("Preview of your site with this style")
    const doc = new DOMParser().parseFromString(frame.getAttribute("srcdoc")!, "text/html")
    const href = doc.querySelector('link[rel="stylesheet"]')!.getAttribute("href")
    expect(href).toBe(styleCssHref(fork))
    expect(href).toMatch(/\/api\/templates\/acme-fork\/css\?version=3$/)
    expect(href).not.toContain("musician-band")
    const group = screen.getByRole("radiogroup", { name: "Preview width" })
    expect((within(group).getByRole("radio", { name: "Tablet" }) as HTMLInputElement).checked).toBe(true)
  })
})

describe("SiteStylePage disabled Save explains itself (JIN-185)", () => {
  it("'No changes to save' only while nothing changed, never with the publish hint", async () => {
    api.fetchSite.mockResolvedValue(site({ template_id: "business-generic" }))
    api.updateSite.mockImplementation(async (_api: unknown, _t: unknown, _id: string, body: Partial<Site>) =>
      site({ template_id: "business-generic", ...body }),
    )
    renderPage()
    const primary = await screen.findByRole("textbox", { name: "Primary" })
    const saveBtn = screen.getByRole("button", { name: "Save style" }) as HTMLButtonElement
    const slot = () => saveBtn.parentElement!.querySelector('[aria-live="polite"]')!.textContent

    expect(saveBtn.disabled).toBe(true)
    expect(slot()).toBe("No changes to save")

    fireEvent.change(primary, { target: { value: "#123456" } })
    await vi.waitFor(() => expect(slot()).toBe("Unsaved changes"))
    expect(saveBtn.disabled).toBe(false)

    fireEvent.click(saveBtn)
    await vi.waitFor(() => expect(slot()).toBe("Saved. Publish to update the live site."))
    expect(saveBtn.disabled).toBe(true)
    expect(screen.queryByText("No changes to save")).toBeNull()
  })
})
