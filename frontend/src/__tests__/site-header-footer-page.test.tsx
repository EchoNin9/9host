/**
 * T-49: the Header and footer page. Payloads are the T-43 sparse overrides (only keys the owner set,
 * null to inherit); opening and leaving a site with no overrides sends no write; template defaults
 * are read from Python's inherited render; bad social URLs are caught before submit; social links
 * never inherit from the template (JIN-499).
 */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react"
import { createMemoryRouter, RouterProvider } from "react-router-dom"
import type { Site } from "@/lib/api"
import type { TenantApi } from "@/lib/api-client"
import { TenantScopeContext } from "@/context/tenant-scope-context"

const api = vi.hoisted(() => ({
  fetchSite: vi.fn(),
  fetchSiteResult: vi.fn(),
  fetchTemplates: vi.fn(),
  fetchContentPages: vi.fn(),
  fetchContentPosts: vi.fn(),
  fetchChromePreview: vi.fn(),
  saveSiteChrome: vi.fn(),
  updateSite: vi.fn(),
}))

vi.mock("@/lib/api", async (orig) => ({
  ...(await orig<typeof import("@/lib/api")>()),
  getToken: async () => "t",
  ...api,
}))
vi.mock("@/hooks/use-tenant-role", () => ({ useTenantRole: () => ({ role: "owner", canEdit: true }) }))

const { SiteHeaderFooterPage } = await import("@/pages/site-header-footer")

const site = (extra: Partial<Site> = {}): Site => ({
  id: "s1",
  name: "Acme",
  slug: "acme",
  status: "DRAFT",
  template_id: "business-generic",
  base_renderer: "business-generic",
  created_at: "2026-01-01T00:00:00Z",
  updated_at: "2026-01-01T00:00:00Z",
  ...extra,
})

// The template renders a centred, sticky header and a link-columns footer with a copyright line.
const INHERITED = {
  header_html:
    '<header class="site-header site-header--centered site-header--sticky">\n    <a class="site-brand" href="/"><span class="site-title">Acme</span></a>\n  </header>',
  footer_html: '<footer class="site-footer site-footer--columns">\n    <p class="site-footer__copy">&copy; 2026 Acme</p>\n  </footer>',
  nav: [],
}

function renderPage() {
  const router = createMemoryRouter(
    [
      { path: "/:tenantSlug/sites/:siteId/header-footer", element: <SiteHeaderFooterPage /> },
      { path: "/:tenantSlug/sites/:siteId/edit", element: <p>Site editor</p> },
    ],
    { initialEntries: ["/acme/sites/s1/header-footer"] },
  )
  render(
    <TenantScopeContext.Provider value={{ tenantSlug: "acme", isSuperadminImpersonating: false, basePath: "/acme", api: {} as TenantApi }}>
      <RouterProvider router={router} />
    </TenantScopeContext.Provider>,
  )
  return router
}

beforeEach(() => {
  for (const f of Object.values(api)) f.mockReset()
  // the pages load through fetchSiteResult; tests set the site with fetchSite
  api.fetchSiteResult.mockImplementation(async () => {
    const s = await api.fetchSite()
    return s ? { ok: true, status: 200, data: { site: s } } : { ok: false, status: 404, error: "Site not found." }
  })
  api.fetchTemplates.mockResolvedValue([])
  api.fetchContentPages.mockResolvedValue([{ path: "privacy", title: "Privacy" }])
  api.fetchContentPosts.mockResolvedValue([])
  api.fetchChromePreview.mockResolvedValue({ ok: true, status: 200, data: INHERITED })
  api.saveSiteChrome.mockImplementation(async (_a, _t, _s, body) => ({ ok: true, status: 200, data: { site: site(body) } }))
})
afterEach(cleanup)

const radio = (name: string) => screen.getByRole("radio", { name }) as HTMLInputElement
const save = () => fireEvent.click(screen.getByRole("button", { name: "Save" }))

describe("site with no header or footer override", () => {
  it("shows the template defaults read from Python's render, and opening then leaving writes nothing", async () => {
    api.fetchSite.mockResolvedValue(site())
    const router = renderPage()
    await waitFor(() => expect(radio("Centred").checked).toBe(true))
    expect(radio("Link columns").checked).toBe(true)
    expect(screen.getByText("Template default: Centred")).toBeTruthy()
    expect((screen.getByRole("switch", { name: "Sticky header" }) as HTMLButtonElement).getAttribute("aria-checked")).toBe("true")
    // one preview request: nothing overridden, so the current preview is the inherited one
    expect(api.fetchChromePreview).toHaveBeenCalledTimes(1)
    expect(api.fetchChromePreview).toHaveBeenCalledWith(expect.anything(), "t", "s1", { header: null, footer: null })
    await router.navigate("/acme/sites/s1/edit")
    await screen.findByText("Site editor")
    expect(api.saveSiteChrome).not.toHaveBeenCalled()
    expect(api.updateSite).not.toHaveBeenCalled()
  })

  it("picking a layout and turning sticky off sends only those header keys", async () => {
    api.fetchSite.mockResolvedValue(site())
    renderPage()
    await waitFor(() => expect(radio("Centred").checked).toBe(true))
    fireEvent.click(radio("Split"))
    fireEvent.click(screen.getByRole("switch", { name: "Sticky header" }))
    expect(screen.getAllByText("Custom").length).toBe(2)
    save()
    await waitFor(() => expect(api.saveSiteChrome).toHaveBeenCalledTimes(1))
    expect(api.saveSiteChrome.mock.calls[0][3]).toEqual({ header: { layout: "split", sticky: false } })
  })

  it("previews the unsaved settings through chrome-preview", async () => {
    api.fetchSite.mockResolvedValue(site())
    renderPage()
    await waitFor(() => expect(radio("Centred").checked).toBe(true))
    fireEvent.click(radio("Social"))
    await waitFor(() =>
      expect(api.fetchChromePreview).toHaveBeenCalledWith(expect.anything(), "t", "s1", { header: null, footer: { layout: "social" } }),
    )
  })

  it("social links: invalid URLs are caught before submit; valid ones are sent in the footer", async () => {
    api.fetchSite.mockResolvedValue(site())
    renderPage()
    await waitFor(() => expect(radio("Centred").checked).toBe(true))
    fireEvent.click(screen.getByRole("button", { name: "Add social link" }))
    const network = screen.getByRole("combobox", { name: "Network for social link 1" })
    fireEvent.change(network, { target: { value: "instagram" } })
    const url = screen.getByRole("textbox", { name: "Instagram address" })
    fireEvent.change(url, { target: { value: "http://instagram.com/acme" } })
    expect(url.getAttribute("aria-invalid")).toBe("true")
    expect(screen.getByText(/Use a full https:\/\/ address/)).toBeTruthy()
    expect((screen.getByRole("button", { name: "Save" }) as HTMLButtonElement).disabled).toBe(true)
    fireEvent.change(url, { target: { value: "https://instagram.com/acme" } })
    save()
    await waitFor(() => expect(api.saveSiteChrome).toHaveBeenCalledTimes(1))
    expect(api.saveSiteChrome.mock.calls[0][3]).toEqual({ footer: { social: [{ network: "instagram", url: "https://instagram.com/acme" }] } })
  })

  it("logo and site name can't both be turned off", async () => {
    api.fetchSite.mockResolvedValue(site({ branding: { logo_s3_key: "t/acme/logo.png" } }))
    api.fetchChromePreview.mockResolvedValue({
      ok: true,
      status: 200,
      data: { ...INHERITED, header_html: INHERITED.header_html.replace("<span", '<img class="site-logo" src="/l.png" alt=""><span') },
    })
    renderPage()
    await waitFor(() => expect(radio("Centred").checked).toBe(true))
    const logo = screen.getByRole("switch", { name: "Show logo" }) as HTMLButtonElement
    await waitFor(() => expect(logo.getAttribute("aria-checked")).toBe("true"))
    fireEvent.click(screen.getByRole("switch", { name: "Show site name" }))
    expect((screen.getByRole("switch", { name: "Show logo" }) as HTMLButtonElement).disabled).toBe(true)
  })
})

describe("site with overrides", () => {
  it("Use template default clears the override: the header is sent as null, the footer untouched", async () => {
    api.fetchSite.mockResolvedValue(site({ header: { layout: "minimal" }, footer: { text: "Made in Vancouver" } }))
    renderPage()
    await waitFor(() => expect(radio("Minimal").checked).toBe(true))
    fireEvent.click(screen.getAllByRole("button", { name: "Use template default" })[0])
    await waitFor(() => expect(radio("Centred").checked).toBe(true))
    save()
    await waitFor(() => expect(api.saveSiteChrome).toHaveBeenCalledTimes(1))
    expect(api.saveSiteChrome.mock.calls[0][3]).toEqual({ header: null })
  })

  it("a header-only save isn't blocked by footer notes; links Python accepts aren't errors", async () => {
    // Stored as Python allows: a footer link with no label (it just isn't rendered).
    api.fetchSite.mockResolvedValue(site({ footer: { links: [{ label: "", link: { kind: "page", path: "privacy", url: "", new_tab: true } }] } }))
    renderPage()
    await waitFor(() => expect(radio("Centred").checked).toBe(true))
    expect(screen.getByText("This link has no label, so it isn't shown.")).toBeTruthy()
    fireEvent.click(radio("Minimal"))
    save()
    await waitFor(() => expect(api.saveSiteChrome).toHaveBeenCalledTimes(1))
    expect(api.saveSiteChrome.mock.calls[0][3]).toEqual({ header: { layout: "minimal" } })
  })

  it("an unrelated footer edit keeps new_tab on a stored page link", async () => {
    api.fetchSite.mockResolvedValue(
      site({ footer: { text: "Hi", links: [{ label: "Privacy", link: { kind: "page", path: "privacy", url: "", new_tab: true } }] } }),
    )
    renderPage()
    await waitFor(() => expect(radio("Link columns").checked).toBe(true))
    expect((screen.getByRole("checkbox", { name: "Open link 1 in a new tab" }) as HTMLInputElement).checked).toBe(true)
    fireEvent.change(screen.getByLabelText("Footer text"), { target: { value: "Hello" } })
    save()
    await waitFor(() => expect(api.saveSiteChrome).toHaveBeenCalledTimes(1))
    expect(api.saveSiteChrome.mock.calls[0][3]).toEqual({
      footer: { text: "Hello", links: [{ label: "Privacy", link: { kind: "page", path: "privacy", new_tab: true } }] },
    })
  })

  it("blocks a save that would take the settings over 32 KB, before the request", async () => {
    // Stored settings just under the limit (padding stands in for a big style and menu): 10
    // characters of footer text fit, 400 take style + header + footer + nav over 32 KB.
    api.fetchSite.mockResolvedValue(site({ style: { primary: "#112233", pad: "x".repeat(32_400) } }))
    renderPage()
    await waitFor(() => expect(radio("Centred").checked).toBe(true))
    fireEvent.change(screen.getByLabelText("Footer text"), { target: { value: "x".repeat(10) } })
    expect((screen.getByRole("button", { name: "Save" }) as HTMLButtonElement).disabled).toBe(false)
    fireEvent.change(screen.getByLabelText("Footer text"), { target: { value: "x".repeat(400) } })
    expect((screen.getByRole("button", { name: "Save" }) as HTMLButtonElement).disabled).toBe(true)
    expect(screen.getByText(/Site settings larger than 32 KB/)).toBeTruthy()
    save()
    expect(api.saveSiteChrome).not.toHaveBeenCalled()
  })

  it("a server error is shown with its path", async () => {
    api.fetchSite.mockResolvedValue(site({ footer: { text: "x" } }))
    api.saveSiteChrome.mockResolvedValueOnce({ ok: false, status: 400, error: "unknown field", path: "footer.bogus" })
    renderPage()
    await waitFor(() => expect(radio("Link columns").checked).toBe(true))
    fireEvent.change(screen.getByLabelText("Footer text"), { target: { value: "Hello" } })
    save()
    expect(await screen.findByText("Could not save: unknown field (footer.bogus)")).toBeTruthy()
  })
})

describe("preview width (JIN-194)", () => {
  it("stays on desktop: the four header layouts only differ above 768 px", async () => {
    api.fetchSite.mockResolvedValue(site())
    renderPage()
    await waitFor(() => expect(radio("Centred").checked).toBe(true))
    const group = screen.getByRole("radiogroup", { name: "Preview width" })
    expect((within(group).getByRole("radio", { name: "Desktop" }) as HTMLInputElement).checked).toBe(true)
    // The full page: hero filler and footer, not the Menu page's header crop.
    const doc = new DOMParser().parseFromString(screen.getByTitle("Preview of your site's header and footer").getAttribute("srcdoc")!, "text/html")
    expect(doc.querySelector(".b-hero")).not.toBeNull()
  })
})

describe("social links are site-only (JIN-499)", () => {
  const HELPER = "Only the social links you add here appear on your site."
  const HINT = "Your footer uses the Social layout. Add social links to show icons."
  const SOCIAL_LAYOUT = { ...INHERITED, footer_html: INHERITED.footer_html.replace("site-footer--columns", "site-footer--social") }

  it("shows the helper text and no template-default control for social links, with or without links", async () => {
    api.fetchSite.mockResolvedValue(site())
    renderPage()
    await waitFor(() => expect(radio("Centred").checked).toBe(true))
    expect(screen.getByText(HELPER)).toBeTruthy()
    expect(screen.queryByText(/template's social links/)).toBeNull()
    fireEvent.click(screen.getByRole("button", { name: "Add social link" }))
    expect(screen.getByText(HELPER)).toBeTruthy()
    expect(screen.queryByRole("button", { name: /Use template default.* for social links/ })).toBeNull()
    // the other lists still inherit from the template
    expect(screen.queryByText(/template's footer links are used/)).toBeTruthy()
  })

  it("a stored social list has no Custom badge or reset; the Footer section reset stays", async () => {
    api.fetchSite.mockResolvedValue(site({ footer: { social: [{ network: "github", url: "https://github.com/acme" }] } }))
    renderPage()
    await waitFor(() => expect(radio("Link columns").checked).toBe(true))
    expect(screen.getByRole("textbox", { name: "GitHub address" })).toBeTruthy()
    expect(screen.queryByText("Custom")).toBeNull()
    expect(screen.queryByRole("button", { name: /Use template default.* for social links/ })).toBeNull()
    expect(screen.getAllByRole("button", { name: "Use template default" }).length).toBe(2) // Header and Footer sections
  })

  it("hints to add links when the effective footer layout is Social and the list is empty", async () => {
    api.fetchSite.mockResolvedValue(site())
    renderPage()
    await waitFor(() => expect(radio("Link columns").checked).toBe(true))
    expect(screen.queryByText(HINT)).toBeNull()
    fireEvent.click(radio("Social")) // the site's own layout
    expect(screen.getByText(HINT)).toBeTruthy()
    fireEvent.click(screen.getByRole("button", { name: "Add social link" }))
    expect(screen.queryByText(HINT)).toBeNull()
  })

  it("hints too when the Social layout comes from the template and the site has social: []", async () => {
    api.fetchChromePreview.mockResolvedValue({ ok: true, status: 200, data: SOCIAL_LAYOUT })
    api.fetchSite.mockResolvedValue(site({ footer: { social: [] } }))
    renderPage()
    await waitFor(() => expect(radio("Social").checked).toBe(true))
    expect(screen.getByText(HINT)).toBeTruthy()
  })
})
