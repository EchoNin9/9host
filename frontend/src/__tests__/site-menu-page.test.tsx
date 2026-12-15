/**
 * T-49: the Menu page. Payloads match the T-48 `nav` API; opening and leaving a site with no custom
 * nav sends no write; keyboard reordering works through the drag handles (accessible names) and is
 * announced; invalid URLs are caught before submit; server errors land on the right item; broken
 * items are flagged with a remove action.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react"
import { createMemoryRouter, RouterProvider } from "react-router-dom"
import type { Site } from "@/lib/api"
import type { TenantApi } from "@/lib/api-client"
import { TenantScopeContext } from "@/context/tenant-scope-context"
import type { NavPreviewEntry } from "@/editor/site-nav"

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

const { SiteMenuPage } = await import("@/pages/site-menu")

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

const entry = (label: string, href: string, source: "auto" | "listed", resolved = true, children: NavPreviewEntry[] = []): NavPreviewEntry => ({
  label,
  href,
  source,
  resolved,
  hidden: false,
  children,
})

const AUTO = [entry("About", "/about/", "auto"), entry("Team", "/team/", "auto"), entry("Blog", "/blog/", "auto")]

function preview(nav: NavPreviewEntry[]) {
  return {
    ok: true,
    status: 200,
    data: { header_html: '<header class="site-header site-header--classic"></header>', footer_html: '<footer class="site-footer site-footer--simple"></footer>', nav },
  }
}

function renderPage() {
  const router = createMemoryRouter(
    [
      { path: "/:tenantSlug/sites/:siteId/menu", element: <SiteMenuPage /> },
      { path: "/:tenantSlug/sites/:siteId/edit", element: <p>Site editor</p> },
    ],
    { initialEntries: ["/acme/sites/s1/menu"] },
  )
  const utils = render(
    <TenantScopeContext.Provider value={{ tenantSlug: "acme", isSuperadminImpersonating: false, basePath: "/acme", api: {} as TenantApi }}>
      <RouterProvider router={router} />
    </TenantScopeContext.Provider>,
  )
  return { ...utils, router }
}

beforeEach(() => {
  for (const f of Object.values(api)) f.mockReset()
  // the pages load through fetchSiteResult; tests set the site with fetchSite
  api.fetchSiteResult.mockImplementation(async () => {
    const s = await api.fetchSite()
    return s ? { ok: true, status: 200, data: { site: s } } : { ok: false, status: 404, error: "Site not found." }
  })
  api.fetchTemplates.mockResolvedValue([])
  api.fetchContentPages.mockResolvedValue([
    { path: "about", title: "About" },
    { path: "team", title: "Team" },
    { path: "contact", title: "Contact" },
  ])
  api.fetchContentPosts.mockResolvedValue([])
  api.fetchChromePreview.mockImplementation(async (_a, _t, _s, body: { nav: { items: { link?: { path?: string } }[] } | null }) => {
    if (!body.nav) return preview(AUTO)
    return preview(body.nav.items.map((i) => entry("x", `/${i.link?.path ?? ""}/`, "listed", i.link?.path !== "gone")))
  })
  api.saveSiteChrome.mockImplementation(async (_a, _t, _s, body) => ({ ok: true, status: 200, data: { site: site(body) } }))
})
afterEach(cleanup)

const primaries = () => [...document.querySelectorAll('[data-variant="default"]')].filter((el) => !el.closest('[role="dialog"]'))
const handle = (name: string) => screen.getByRole("button", { name: `Reorder ${name}` })
const labelInputs = () => screen.getAllByRole("textbox", { name: /^Label for / }) as HTMLInputElement[]

describe("site with the automatic menu", () => {
  it("shows the auto-nav, and opening then leaving writes nothing", async () => {
    api.fetchSite.mockResolvedValue(site())
    const { router } = renderPage()
    expect(await screen.findByText("Team")).toBeTruthy()
    expect(screen.getByRole("button", { name: "Customise menu" })).toBeTruthy()
    expect(api.fetchChromePreview).toHaveBeenCalledWith(expect.anything(), "t", "s1", { nav: null })
    await router.navigate("/acme/sites/s1/edit")
    expect(await screen.findByText("Site editor")).toBeTruthy()
    expect(api.saveSiteChrome).not.toHaveBeenCalled()
    expect(api.updateSite).not.toHaveBeenCalled()
  })

  it("Customise menu copies the auto-nav; saving sends exactly the T-48 nav shape", async () => {
    api.fetchSite.mockResolvedValue(site())
    renderPage()
    const customise = (await screen.findByRole("button", { name: "Customise menu" })) as HTMLButtonElement
    await waitFor(() => expect(customise.getAttribute("aria-disabled")).toBeNull()) // ready once the automatic menu has loaded
    // JIN-187: "Customise menu" sits next to "Save menu"; only one primary on the page.
    expect(customise.getAttribute("data-variant")).toBe("outline")
    expect(primaries().length).toBeLessThanOrEqual(1)
    fireEvent.click(customise)
    expect(labelInputs()).toHaveLength(3)
    expect(primaries().length).toBeLessThanOrEqual(1)
    fireEvent.click(screen.getByRole("button", { name: "Save menu" }))
    await waitFor(() => expect(api.saveSiteChrome).toHaveBeenCalledTimes(1))
    expect(api.saveSiteChrome.mock.calls[0][3]).toEqual({
      nav: {
        auto_add: true,
        items: [{ link: { kind: "page", path: "about" } }, { link: { kind: "page", path: "team" } }, { link: { kind: "blog" } }],
      },
    })
  })
})

describe("site with a custom menu", () => {
  const nav = {
    auto_add: true,
    items: [
      { link: { kind: "page", path: "about", url: "", new_tab: false } },
      { link: { kind: "page", path: "team", url: "", new_tab: false } },
      { label: "Shop", link: { kind: "external", path: "", url: "https://shop.example.com", new_tab: false } },
    ],
  }

  it("opening and leaving without changes writes nothing", async () => {
    api.fetchSite.mockResolvedValue(site({ nav }))
    const { router } = renderPage()
    await screen.findByRole("button", { name: "Reorder Shop" })
    await router.navigate("/acme/sites/s1/edit")
    await screen.findByText("Site editor")
    expect(api.saveSiteChrome).not.toHaveBeenCalled()
  })

  it("keyboard: arrows on a drag handle reorder, nest and un-nest, with announcements", async () => {
    api.fetchSite.mockResolvedValue(site({ nav }))
    renderPage()
    await screen.findByRole("button", { name: "Reorder Shop" })
    await waitFor(() => expect(handle("Team")).toBeTruthy())

    fireEvent.keyDown(handle("Shop"), { key: "ArrowUp" })
    expect(labelInputs().map((i) => i.getAttribute("aria-label"))).toEqual(["Label for About", "Label for Shop", "Label for Team"])
    expect(document.body.textContent).toContain("Shop moved up, position 2 of 3.")

    fireEvent.keyDown(handle("Shop"), { key: "ArrowRight" }) // into a dropdown under About
    expect(document.body.textContent).toContain("Shop moved into the About dropdown.")
    expect(handle("About dropdown")).toBeTruthy()
    // focus follows the moved item, so the keyboard user can keep going
    await waitFor(() => expect(document.activeElement).toBe(handle("Shop in the About dropdown")))
    // the dropdown heading can't go any deeper
    fireEvent.keyDown(handle("About dropdown"), { key: "ArrowRight" })

    fireEvent.click(screen.getByRole("button", { name: "Save menu" }))
    await waitFor(() => expect(api.saveSiteChrome).toHaveBeenCalledTimes(1))
    expect(api.saveSiteChrome.mock.calls[0][3].nav.items).toEqual([
      {
        label: "About",
        children: [
          { link: { kind: "page", path: "about" } },
          { label: "Shop", link: { kind: "external", url: "https://shop.example.com" } },
        ],
      },
      { link: { kind: "page", path: "team" } },
    ])
  })

  it("rename, hide, remove and un-nest from the row buttons", async () => {
    api.fetchSite.mockResolvedValue(site({ nav }))
    renderPage()
    await screen.findByRole("button", { name: "Reorder Shop" })
    fireEvent.change(screen.getByRole("textbox", { name: "Label for About" }), { target: { value: "Who we are" } })
    fireEvent.click(screen.getByRole("button", { name: "Hide Team" }))
    expect(document.body.textContent).toContain("Team hidden.")
    fireEvent.click(screen.getByRole("button", { name: "Remove Shop" }))
    fireEvent.click(screen.getByRole("button", { name: "Save menu" }))
    await waitFor(() => expect(api.saveSiteChrome).toHaveBeenCalledTimes(1))
    expect(api.saveSiteChrome.mock.calls[0][3]).toEqual({
      nav: {
        auto_add: true,
        items: [{ label: "Who we are", link: { kind: "page", path: "about" } }, { link: { kind: "page", path: "team" }, hidden: true }],
      },
    })
  })

  it("adds a web link; an invalid URL is caught before submit", async () => {
    api.fetchSite.mockResolvedValue(site({ nav }))
    renderPage()
    await screen.findByRole("button", { name: "Reorder Shop" })
    fireEvent.change(screen.getByLabelText("Add"), { target: { value: "external" } })
    fireEvent.change(screen.getByLabelText("Web address"), { target: { value: "https://tickets.example.com" } })
    fireEvent.change(screen.getByLabelText("Label"), { target: { value: "Tickets" } })
    fireEvent.click(screen.getByRole("button", { name: "Add to menu" }))
    const url = screen.getByRole("textbox", { name: "Web address for Tickets" })
    fireEvent.change(url, { target: { value: "javascript:alert(1)" } })
    expect(url.getAttribute("aria-invalid")).toBe("true")
    expect(screen.getByRole("textbox", { name: "Label for Tickets" }).getAttribute("aria-invalid")).toBeNull()
    expect(document.body.textContent).toContain("Use a full web address starting with https://")
    expect((screen.getByRole("button", { name: "Save menu" }) as HTMLButtonElement).disabled).toBe(true)
    fireEvent.change(url, { target: { value: "https://tickets.example.com" } })
    fireEvent.click(screen.getByRole("button", { name: "Save menu" }))
    await waitFor(() => expect(api.saveSiteChrome).toHaveBeenCalledTimes(1))
    expect(api.saveSiteChrome.mock.calls[0][3].nav.items.at(-1)).toEqual({
      label: "Tickets",
      link: { kind: "external", url: "https://tickets.example.com" },
    })
  })

  it("shows a server error against the item its path names", async () => {
    api.fetchSite.mockResolvedValue(site({ nav }))
    api.saveSiteChrome.mockResolvedValueOnce({ ok: false, status: 400, error: "longer than 60 characters", path: "nav.items[1].label" })
    renderPage()
    await screen.findByRole("button", { name: "Reorder Shop" })
    fireEvent.click(screen.getByRole("button", { name: "Hide About" }))
    fireEvent.click(screen.getByRole("button", { name: "Save menu" }))
    const team = await screen.findByRole("textbox", { name: "Label for Team" })
    await waitFor(() => expect(team.getAttribute("aria-invalid")).toBe("true"))
    const row = team.closest("li")!
    expect(within(row).getByText("longer than 60 characters")).toBeTruthy()
  })

  it("flags a link to a deleted page as broken, with a remove action", async () => {
    api.fetchSite.mockResolvedValue(site({ nav: { auto_add: true, items: [{ link: { kind: "page", path: "gone" } }, ...nav.items] } }))
    renderPage()
    expect(await screen.findByText(/Page deleted/)).toBeTruthy()
    const row = screen.getByText(/Page deleted/).closest("li")!
    fireEvent.click(within(row).getByRole("button", { name: /^Remove / }))
    // the badge doesn't move to the item that took its place, and focus goes to that item's handle
    expect(screen.queryByText(/Page deleted/)).toBeNull()
    await waitFor(() => expect(document.activeElement).toBe(handle("About")))
  })

  it("the add form forgets the page when the type changes (no post with a page's path)", async () => {
    api.fetchSite.mockResolvedValue(site({ nav }))
    renderPage()
    await screen.findByRole("button", { name: "Reorder Shop" })
    fireEvent.change(screen.getByLabelText("Page"), { target: { value: "contact" } })
    fireEvent.change(screen.getByLabelText("Add"), { target: { value: "post" } })
    fireEvent.change(screen.getByLabelText("Label"), { target: { value: "News" } })
    expect((screen.getByRole("button", { name: "Add to menu" }) as HTMLButtonElement).disabled).toBe(true)
  })

  it("Customise right after Reset waits for the automatic menu's own preview (no stale copy)", async () => {
    api.fetchSite.mockResolvedValue(site({ nav }))
    renderPage()
    await screen.findByRole("button", { name: "Reorder Shop" })
    await waitFor(() => expect(api.fetchChromePreview).toHaveBeenCalledTimes(1))
    fireEvent.click(screen.getByRole("button", { name: "Reset to automatic" }))
    const customise = await screen.findByRole("button", { name: "Customise menu" })
    // the custom menu's preview is still the latest response: Customise is not ready
    expect(customise.getAttribute("aria-disabled")).toBe("true")
    fireEvent.click(customise)
    expect(screen.queryByRole("button", { name: /^Reorder / })).toBeNull()
    await waitFor(() => expect(customise.getAttribute("aria-disabled")).toBeNull())
    fireEvent.click(customise)
    expect(labelInputs().map((i) => i.getAttribute("aria-label"))).toEqual(["Label for About", "Label for Team", "Label for Blog"])
  })

  it("Reset to automatic removes the custom nav (null)", async () => {
    api.fetchSite.mockResolvedValue(site({ nav }))
    renderPage()
    fireEvent.click(await screen.findByRole("button", { name: "Reset to automatic" }))
    expect(await screen.findByRole("button", { name: "Customise menu" })).toBeTruthy()
    fireEvent.click(screen.getByRole("button", { name: "Save menu" }))
    await waitFor(() => expect(api.saveSiteChrome).toHaveBeenCalledTimes(1))
    expect(api.saveSiteChrome.mock.calls[0][3]).toEqual({ nav: null })
  })

  it("an unrelated edit keeps new_tab on a stored page link (live site unchanged)", async () => {
    api.fetchSite.mockResolvedValue(
      site({ nav: { auto_add: true, items: [{ link: { kind: "page", path: "about", url: "", new_tab: true } }, ...nav.items.slice(1)] } }),
    )
    renderPage()
    await screen.findByRole("button", { name: "Reorder Shop" })
    expect((screen.getByRole("checkbox", { name: "Open About in a new tab" }) as HTMLInputElement).checked).toBe(true)
    fireEvent.change(screen.getByRole("textbox", { name: "Label for Team" }), { target: { value: "People" } })
    fireEvent.click(screen.getByRole("button", { name: "Save menu" }))
    await waitFor(() => expect(api.saveSiteChrome).toHaveBeenCalledTimes(1))
    expect(api.saveSiteChrome.mock.calls[0][3].nav.items[0]).toEqual({ link: { kind: "page", path: "about", new_tab: true } })
  })

  it("a failed load is not reported as a missing site, and can be retried", async () => {
    api.fetchSiteResult.mockResolvedValueOnce({ ok: false, status: 0, error: "Network error" })
    api.fetchSite.mockResolvedValue(site({ nav }))
    renderPage()
    expect(await screen.findByText("Couldn't load this site")).toBeTruthy()
    expect(screen.queryByText("Site not found")).toBeNull()
    fireEvent.click(screen.getByRole("button", { name: "Try again" }))
    expect(await screen.findByRole("button", { name: "Reorder Shop" })).toBeTruthy()
  })

  it("every drag handle has an accessible name", async () => {
    api.fetchSite.mockResolvedValue(site({ nav }))
    renderPage()
    await screen.findByRole("button", { name: "Reorder Shop" })
    const handles = document.querySelectorAll("[data-menu-handle]")
    expect(handles).toHaveLength(3)
    handles.forEach((h) => {
      expect(h.getAttribute("aria-label")).toMatch(/^Reorder \S/)
      expect(h.getAttribute("aria-describedby")).toBe("menu-handle-help")
    })
  })
})

describe("preview (JIN-194)", () => {
  it("opens at tablet width, cropped to the header and menu", async () => {
    api.fetchSite.mockResolvedValue(site())
    renderPage()
    const frame = await screen.findByTitle("Preview of your site's header and menu")
    const group = screen.getByRole("radiogroup", { name: "Preview width" })
    expect((within(group).getByRole("radio", { name: "Tablet" }) as HTMLInputElement).checked).toBe(true)
    expect((frame as HTMLIFrameElement).style.width).toBe("768px")
    fireEvent.click(within(group).getByRole("radio", { name: "Desktop" }))
    expect((frame as HTMLIFrameElement).style.width).toBe("1280px")
    const doc = new DOMParser().parseFromString(frame.getAttribute("srcdoc")!, "text/html")
    expect(doc.querySelector(".b-hero, footer.site-footer")).toBeNull()
  })
})
