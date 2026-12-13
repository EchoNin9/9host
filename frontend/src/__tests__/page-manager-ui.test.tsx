/**
 * T-56 Part 2: page manager UI. Reorder payloads (keyboard, drag, menu), Set as home, the custom-menu
 * note, delete with confirm, and the SEO panel (counts, limits, previews, "empty sends nothing").
 */
import { describe, expect, it, vi, beforeEach } from "vitest"
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react"
import { createMemoryRouter, RouterProvider } from "react-router-dom"

type Opts = { method?: string; body?: Record<string, unknown> }
const api = vi.hoisted(() => ({ request: vi.fn() }))
vi.mock("@/hooks/use-tenant", () => ({ useTenant: () => ({ tenantSlug: "acme", tenantBasePath: "/acme" }) }))
vi.mock("@/context/tenant-scope-context", () => ({ useTenantScope: () => ({ api }) }))
vi.mock("@/lib/api", async (orig) => ({ ...(await orig<object>()), getToken: async () => "t" }))

import { PagesEditor } from "@/components/content-editors/pages-editor"

// Radix menus and switches measure themselves; jsdom has no ResizeObserver.
globalThis.ResizeObserver ??= class {
  observe() {}
  unobserve() {}
  disconnect() {}
} as unknown as typeof ResizeObserver

const PAGES = [
  { path: "about", title: "About", status: "PUBLISHED", body: "" },
  { path: "contact", title: "Contact", status: "DRAFT", body: "" },
  { path: "team", title: "Team", status: "PUBLISHED", body: "", seo: { title: "Meet the team", noindex: true } },
]

let site: Record<string, unknown>
let pages: Record<string, unknown>[]

function setup(over: Record<string, unknown> = {}, pageList: Record<string, unknown>[] = PAGES) {
  site = { id: "s1", name: "Acme Bakery", slug: "acme", editor: "richtext", ...over }
  pages = pageList
  api.request.mockImplementation(async (path: string, opts?: Opts) => {
    const method = opts?.method ?? "GET"
    if (path === "/api/tenant/sites/s1" && method === "GET") return { ok: true, status: 200, data: { site } }
    if (path === "/api/tenant/sites/s1" && method === "PUT") {
      site = { ...site, ...opts!.body }
      return { ok: true, status: 200, data: { site } }
    }
    if (path === "/api/tenant/sites/s1/pages" && method === "GET") return { ok: true, status: 200, data: { pages } }
    if (path.startsWith("/api/tenant/sites/s1/pages/") && method === "PUT") {
      const p = pages.find((x) => path.endsWith(`/${x.path}`))!
      return { ok: true, status: 200, data: { page: { ...p, ...(opts!.body!.seo ? { seo: opts!.body!.seo } : {}) } } }
    }
    if (method === "DELETE") return { ok: true, status: 204, data: null }
    return { ok: true, status: 200, data: {} }
  })
  const router = createMemoryRouter(
    [
      { path: "/acme/sites/s1/edit", element: <PagesEditor siteId="s1" site={{ id: "s1", editor: site.editor } as never} /> },
      { path: "/acme/sites/s1/menu", element: <p>Menu editor</p> },
    ],
    { initialEntries: ["/acme/sites/s1/edit"] }
  )
  render(<RouterProvider router={router} />)
  return router
}

const rowOrder = () => screen.getAllByTestId(/^page-row-/).map((el) => el.dataset.testid!.replace("page-row-", ""))
const sitePuts = () =>
  api.request.mock.calls.filter(([p, o]) => p === "/api/tenant/sites/s1" && o?.method === "PUT").map(([, o]) => o.body)

async function openMenu(name: string) {
  const trigger = await screen.findByRole("button", { name: `More actions for ${name}` })
  fireEvent.keyDown(trigger, { key: "Enter" })
  return screen.findByRole("menu")
}

beforeEach(() => {
  api.request.mockReset()
  vi.unstubAllEnvs()
})

describe("page list", () => {
  it("shows pages in page_order with home and status badges", async () => {
    setup({ page_order: ["team", "about"], home_page: "about" })
    await screen.findByTestId("page-row-team")
    expect(rowOrder()).toEqual(["team", "about", "contact"])
    const about = screen.getByTestId("page-row-about")
    expect(within(about).getByText("Home")).toBeTruthy()
    expect(within(about).getByText("Published")).toBeTruthy()
    expect(within(about).getByText("/ · also /about/")).toBeTruthy()
    expect(within(screen.getByTestId("page-row-contact")).getByText("Draft")).toBeTruthy()
    expect(within(screen.getByTestId("page-row-team")).getByText("Hidden from search")).toBeTruthy()
  })

  it("keyboard reorder: Space picks up, arrows move, Space drops and saves the order", async () => {
    setup()
    const handle = await screen.findByRole("button", { name: "Reorder About" })
    act(() => handle.focus())
    fireEvent.keyDown(handle, { key: " " })
    fireEvent.keyDown(handle, { key: "ArrowDown" })
    fireEvent.keyDown(handle, { key: "ArrowDown" })
    expect(rowOrder()).toEqual(["contact", "team", "about"])
    expect(sitePuts()).toEqual([]) // nothing saved until dropped
    fireEvent.keyDown(handle, { key: " " })
    await waitFor(() => expect(sitePuts()).toEqual([{ page_order: ["contact", "team", "about"] }]))
    expect(await screen.findByText("Page order saved.")).toBeTruthy()
  })

  it("Escape cancels a keyboard move without saving", async () => {
    setup()
    const handle = await screen.findByRole("button", { name: "Reorder About" })
    fireEvent.keyDown(handle, { key: "Enter" })
    fireEvent.keyDown(handle, { key: "ArrowDown" })
    fireEvent.keyDown(handle, { key: "Escape" })
    expect(rowOrder()).toEqual(["about", "contact", "team"])
    expect(sitePuts()).toEqual([])
  })

  it("drag reorder saves the dropped order", async () => {
    setup()
    const handle = await screen.findByRole("button", { name: "Reorder Team" })
    fireEvent.dragStart(handle, { dataTransfer: { setData: () => {}, effectAllowed: "" } })
    fireEvent.dragOver(screen.getByTestId("page-row-about"))
    expect(rowOrder()).toEqual(["team", "about", "contact"])
    fireEvent.dragEnd(screen.getByRole("button", { name: "Reorder Team" }))
    await waitFor(() => expect(sitePuts()).toEqual([{ page_order: ["team", "about", "contact"] }]))
  })

  it("Move down from the actions menu saves the order", async () => {
    setup()
    const menu = await openMenu("Contact")
    fireEvent.click(within(menu).getByRole("menuitem", { name: "Move down" }))
    await waitFor(() => expect(sitePuts()).toEqual([{ page_order: ["about", "team", "contact"] }]))
  })

  it("a failed order save puts the old order back", async () => {
    setup()
    const base = api.request.getMockImplementation()!
    api.request.mockImplementation(async (path: string, opts?: Opts) =>
      opts?.method === "PUT" ? { ok: false, status: 400, error: "unknown page", path: "page_order[0]" } : base(path, opts)
    )
    const menu = await openMenu("Contact")
    fireEvent.click(within(menu).getByRole("menuitem", { name: "Move up" }))
    expect(await screen.findByText(/Could not save the page order/)).toBeTruthy()
    expect(rowOrder()).toEqual(["about", "contact", "team"])
  })

  it("Set as home sends home_page and shows the badge", async () => {
    setup()
    const menu = await openMenu("Team")
    fireEvent.click(within(menu).getByRole("menuitem", { name: "Set as home" }))
    await waitFor(() => expect(sitePuts()).toEqual([{ home_page: "team" }]))
    await waitFor(() => expect(within(screen.getByTestId("page-row-team")).getByText("Home")).toBeTruthy())
  })

  it("warns when the home page is a draft", async () => {
    setup({ home_page: "contact" })
    expect(await screen.findByText(/is set as home but is a draft/)).toBeTruthy()
  })

  it("block sites list _home; setting it as home clears the pointer", async () => {
    vi.stubEnv("VITE_ENABLE_BLOCK_EDITOR", "true")
    setup({ editor: "blocks", home_page: "about" }, [
      { path: "_home", title: "Welcome", status: "PUBLISHED", body: "", public_path: "welcome" },
      ...PAGES,
    ])
    const home = await screen.findByTestId("page-row-_home")
    expect(within(home).getByText("/welcome/")).toBeTruthy()
    const menu = await openMenu("Welcome")
    expect(within(menu).queryByRole("menuitem", { name: "Delete" })).toBeNull()
    fireEvent.click(within(menu).getByRole("menuitem", { name: "Set as home" }))
    await waitFor(() => expect(sitePuts()).toEqual([{ home_page: null }]))
  })

  it("custom menu: notes that order doesn't change it and links to the menu editor", async () => {
    const router = setup({ nav: { items: [{ link: { kind: "home" } }] } })
    const link = await screen.findByRole("link", { name: "Edit menu" })
    expect(screen.getByText(/custom menu, so the order here doesn’t change it/)).toBeTruthy()
    fireEvent.click(link)
    await screen.findByText("Menu editor")
    expect(router.state.location.pathname).toBe("/acme/sites/s1/menu")
  })

  it("no custom menu: no note", async () => {
    setup({ nav: { items: [] } })
    await screen.findByTestId("page-row-about")
    expect(screen.queryByRole("link", { name: "Edit menu" })).toBeNull()
  })

  it("delete asks first, then deletes", async () => {
    setup()
    const menu = await openMenu("Contact")
    fireEvent.click(within(menu).getByRole("menuitem", { name: "Delete" }))
    const dialog = await screen.findByRole("alertdialog")
    expect(within(dialog).getByText(/permanently deletes “Contact”/)).toBeTruthy()
    expect(api.request.mock.calls.some(([, o]) => o?.method === "DELETE")).toBe(false)
    fireEvent.click(within(dialog).getByRole("button", { name: "Delete" }))
    await waitFor(() =>
      expect(api.request.mock.calls.some(([p, o]) => o?.method === "DELETE" && p.endsWith("/pages/contact"))).toBe(true)
    )
  })
})

describe("SEO panel", () => {
  const pagePuts = () =>
    api.request.mock.calls.filter(([p, o]) => p.includes("/pages/") && o?.method === "PUT").map(([, o]) => o.body)

  async function openSeo(name: string) {
    fireEvent.click(await screen.findByRole("button", { name: `Search and social for ${name}` }))
    return screen.findByRole("dialog")
  }

  it("an untouched empty panel sends nothing", async () => {
    setup()
    const sheet = await openSeo("About")
    const save = within(sheet).getByRole("button", { name: "Save" })
    expect((save as HTMLButtonElement).disabled).toBe(true)
    fireEvent.submit(save.closest("form")!)
    expect(pagePuts()).toEqual([])
    // Typing only spaces is still empty.
    fireEvent.change(within(sheet).getByLabelText("Search title"), { target: { value: "   " } })
    expect((save as HTMLButtonElement).disabled).toBe(true)
  })

  it("live counts, limits and save payload", async () => {
    setup()
    const sheet = await openSeo("About")
    const title = within(sheet).getByLabelText("Search title")
    fireEvent.change(title, { target: { value: "About  our bakery" } })
    expect(within(sheet).getByText(/^16 \/ 70/)).toBeTruthy()
    fireEvent.change(title, { target: { value: "x".repeat(71) } })
    expect(within(sheet).getByText(/1 too many/)).toBeTruthy()
    expect((within(sheet).getByRole("button", { name: "Save" }) as HTMLButtonElement).disabled).toBe(true)
    fireEvent.change(title, { target: { value: "About  our bakery" } })
    fireEvent.change(within(sheet).getByLabelText("Description"), { target: { value: "x".repeat(201) } })
    expect(within(sheet).getByText(/^201 \/ 200/)).toBeTruthy()
    expect((within(sheet).getByRole("button", { name: "Save" }) as HTMLButtonElement).disabled).toBe(true)
    fireEvent.change(within(sheet).getByLabelText("Description"), { target: { value: "Fresh bread daily." } })
    fireEvent.click(within(sheet).getByRole("switch", { name: /Hide from search engines/ }))
    fireEvent.click(within(sheet).getByRole("button", { name: "Save" }))
    await waitFor(() =>
      expect(pagePuts()).toEqual([{ seo: { title: "About our bakery", description: "Fresh bread daily.", noindex: true } }])
    )
  })

  it("previews: falls back to Title — Site, and truncates long text", async () => {
    setup()
    const sheet = await openSeo("About")
    const serp = within(sheet).getByTestId("serp-preview")
    expect(within(serp).getByText("About — Acme Bakery")).toBeTruthy()
    expect(within(serp).getByText("acme.echo9.net › about")).toBeTruthy()
    fireEvent.change(within(sheet).getByLabelText("Search title"), { target: { value: "word ".repeat(14).trim() } })
    const shown = within(serp).getByText(/^word/).textContent!
    expect(shown.length).toBeLessThanOrEqual(60)
    expect(shown.endsWith("…")).toBe(true)
    const card = within(sheet).getByTestId("social-preview")
    expect(within(card).getByText("acme.echo9.net")).toBeTruthy()
  })

  it("clearing every field of stored SEO sends null", async () => {
    setup()
    const sheet = await openSeo("Team")
    fireEvent.change(within(sheet).getByLabelText("Search title"), { target: { value: "" } })
    fireEvent.click(within(sheet).getByRole("switch", { name: /Hide from search engines/ }))
    fireEvent.click(within(sheet).getByRole("button", { name: "Save" }))
    await waitFor(() => expect(pagePuts()).toEqual([{ seo: null }]))
  })

  it("a 400 shows the API error and path", async () => {
    setup()
    const base = api.request.getMockImplementation()!
    api.request.mockImplementation(async (path: string, opts?: Opts) =>
      path.includes("/pages/") && opts?.method === "PUT"
        ? { ok: false, status: 400, error: "unknown media", path: "seo.image.media_id" }
        : base(path, opts)
    )
    const sheet = await openSeo("About")
    fireEvent.change(within(sheet).getByLabelText("Search title"), { target: { value: "Hi" } })
    fireEvent.click(within(sheet).getByRole("button", { name: "Save" }))
    expect(await within(sheet).findByText("unknown media (seo.image.media_id)")).toBeTruthy()
  })
})
