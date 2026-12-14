/**
 * T-57: guided new-site flow. API call order and payloads, skip paths, back/next keeping choices,
 * address errors, tier-limit message, partial-failure recovery without a second site, no publish.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react"
import { createMemoryRouter, RouterProvider, useParams } from "react-router-dom"
import type { Template } from "@/lib/api"
import type { ApiResult, TenantApi } from "@/lib/api-client"
import { TenantScopeContext } from "@/context/tenant-scope-context"
import { PALETTES } from "@/editor/style-presets"
import { PAGE_LAYOUTS, PATTERNS_BY_ID, placeholderIds, layoutBlocks, existingIds } from "@/patterns"
import { layoutPath, starterDoc } from "@/lib/new-site-setup"

const mocks = vi.hoisted(() => ({
  fetchTemplates: vi.fn(),
  validateSlug: vi.fn(),
  uploads: [] as string[],
}))

vi.mock("@/lib/api", async (orig) => ({
  ...(await orig<typeof import("@/lib/api")>()),
  getToken: async () => "t",
  fetchTemplates: mocks.fetchTemplates,
  validateSlug: mocks.validateSlug,
}))
vi.mock("@/patterns/placeholder-media", async (orig) => ({
  ...(await orig<typeof import("@/patterns/placeholder-media")>()),
  uploadPlaceholder: () => async (p: { id: string }) => {
    mocks.uploads.push(p.id)
    return { id: `media-${p.id}`, s3_key: `acme/s1/x-pattern-${p.id}` }
  },
}))

const { NewSiteFlow } = await import("@/pages/new-site-flow")

const TEMPLATES = [
  { slug: "business-generic", name: "Business", description: "For firms", tier_required: "FREE", base_renderer: "business-generic", published_version: 3 },
  { slug: "musician-band", name: "Band", description: "For bands", tier_required: "FREE", base_renderer: "musician-band", published_version: 2 },
] as unknown as Template[]

type Call = { path: string; method: string; body?: Record<string, unknown> }
type Handler = (c: Call) => ApiResult<unknown> | undefined

function fakeApi(handler: Handler = () => undefined) {
  const calls: Call[] = []
  const api = {
    tenantSlug: "acme",
    impersonate: false,
    request: vi.fn(async (path: string, opts: { method?: string; body?: Record<string, unknown> } = {}) => {
      const c = { path, method: opts.method ?? "GET", body: opts.body }
      calls.push(c)
      const custom = handler(c)
      if (custom) return custom
      if (path === "/api/tenant/sites" && c.method === "POST")
        return { ok: true, status: 201, data: { site: { id: "s1", name: c.body?.name, slug: c.body?.slug ?? "x", status: "draft", allowed_blocks: null } } }
      if (path === "/api/tenant/sites/s1" && c.method === "PUT") return { ok: true, status: 200, data: { site: { id: "s1" } } }
      if (path === "/api/tenant/sites/s1/pages" && c.method === "POST")
        return { ok: true, status: 201, data: { page: { path: c.body?.path } } }
      return { ok: false, status: 404, error: "not found" }
    }),
  }
  return { api: api as unknown as TenantApi, calls }
}

function Where() {
  const p = useParams()
  return <p data-testid="where">{JSON.stringify(p)}</p>
}

function renderFlow(api: TenantApi) {
  const onCancel = vi.fn()
  const router = createMemoryRouter(
    [
      { path: "/acme/sites", element: <NewSiteFlow onCancel={onCancel} /> },
      { path: "/acme/sites/:siteId/pages/:pagePath/edit", element: <Where /> },
      { path: "/acme/sites/:siteId/:sitePage", element: <Where /> },
    ],
    { initialEntries: ["/acme/sites"] }
  )
  render(
    <TenantScopeContext.Provider value={{ tenantSlug: "acme", isSuperadminImpersonating: false, basePath: "/acme", api }}>
      <RouterProvider router={router} />
    </TenantScopeContext.Provider>
  )
  return { router, onCancel }
}

const nameBox = () => screen.getByRole("textbox", { name: "Site name" })
const addressBox = () => screen.getByRole("textbox", { name: "Address" })
const nextBtn = () => screen.getByRole("button", { name: /^Next:/ })
const backBtn = () => screen.getByRole("button", { name: "Back" })
const writes = (calls: Call[]) => calls.filter((c) => c.method !== "GET")

async function fillName(name = "Riverside Bakery") {
  fireEvent.change(nameBox(), { target: { value: name } })
  await screen.findByText(/^Available:/, {}, { timeout: 2000 })
}

/** Name -> template (Band) -> look (Harbour + Editorial) -> pages (Classic home + About us) -> review. */
async function walkToReview({ look = true, about = true } = {}) {
  await fillName()
  fireEvent.click(nextBtn())
  fireEvent.click(await screen.findByRole("radio", { name: "Band template" }))
  fireEvent.click(nextBtn())
  if (look) {
    fireEvent.click(screen.getByRole("radio", { name: "Harbour palette" }))
    fireEvent.click(screen.getByRole("radio", { name: /^Editorial pairing/ }))
    fireEvent.click(nextBtn())
  } else {
    fireEvent.click(screen.getByRole("button", { name: "Skip, use template defaults" }))
  }
  await screen.findByRole("heading", { name: "Starter pages" })
  if (about) fireEvent.click(screen.getByRole("checkbox", { name: "About us (/about)" }))
  fireEvent.click(nextBtn())
  await screen.findByRole("heading", { name: "Ready to create" })
}

beforeEach(() => {
  mocks.fetchTemplates.mockReset().mockResolvedValue(TEMPLATES)
  mocks.validateSlug.mockReset().mockImplementation(async (_a, _t, slug: string) => ({ available: true, slug }))
  mocks.uploads.length = 0
})
afterEach(cleanup)

describe("guided new-site flow", () => {
  it("happy path: site, style, then draft pages, in order, then the editor on the home page", async () => {
    const { api, calls } = fakeApi()
    const { router } = renderFlow(api)
    await walkToReview()
    fireEvent.click(screen.getByRole("button", { name: "Create site" }))
    await waitFor(() => expect(router.state.location.pathname).toBe("/acme/sites/s1/pages/_home/edit"))

    const w = writes(calls)
    expect(w.map((c) => `${c.method} ${c.path}`)).toEqual([
      "POST /api/tenant/sites",
      "PUT /api/tenant/sites/s1",
      "POST /api/tenant/sites/s1/pages",
      "POST /api/tenant/sites/s1/pages",
    ])
    expect(w[0].body).toEqual({ name: "Riverside Bakery", slug: "riverside-bakery", status: "draft", template_id: "musician-band" })
    // ADR-0004 §1.1 keys only: the palette's five colours and two catalogue font keys, no preset id.
    expect(w[1].body).toEqual({
      style: { ...PALETTES.find((p) => p.id === "harbour")!.colors, heading_font: "playfair-display", body_font: "source-sans-3" },
    })
    const home = w[2].body as { path: string; status: string; title: string; doc: { schema: number; content: { props: Record<string, unknown> }[] } }
    expect(home).toMatchObject({ path: "_home", status: "DRAFT", title: "Home" })
    expect(home.doc.schema).toBe(1)
    expect(w[3].body).toMatchObject({ path: "about", status: "DRAFT", title: "About us" })
    // Sample images were added to the site's media and the docs point at them, not at placeholders.
    expect(mocks.uploads.length).toBeGreaterThan(0)
    expect(JSON.stringify(home.doc)).not.toContain('"placeholder-')
    expect(JSON.stringify(home.doc)).toContain('"media-placeholder-')
    // Nothing publishes.
    expect(calls.some((c) => /publish/.test(c.path))).toBe(false)
  })

  it("skip look and blank home: only the site is created, then the content editor", async () => {
    const { api, calls } = fakeApi()
    const { router } = renderFlow(api)
    await fillName()
    fireEvent.click(nextBtn())
    await screen.findByRole("radio", { name: "Business template" })
    fireEvent.click(nextBtn())
    fireEvent.click(screen.getByRole("button", { name: "Skip, use template defaults" }))
    await screen.findByRole("heading", { name: "Starter pages" })
    fireEvent.click(screen.getByRole("radio", { name: "Blank home page" }))
    fireEvent.click(nextBtn())
    expect(screen.getByText("Template defaults")).toBeTruthy()
    fireEvent.click(screen.getByRole("button", { name: "Create site" }))
    await waitFor(() => expect(router.state.location.pathname).toBe("/acme/sites/s1/edit"))
    expect(writes(calls).map((c) => `${c.method} ${c.path}`)).toEqual(["POST /api/tenant/sites"])
    expect(writes(calls)[0].body).toMatchObject({ template_id: "business-generic" })
  })

  it("skip look still creates the starter pages, without a style write", async () => {
    const { api, calls } = fakeApi()
    renderFlow(api)
    await walkToReview({ look: false })
    fireEvent.click(screen.getByRole("button", { name: "Create site" }))
    await waitFor(() => expect(writes(calls)).toHaveLength(3))
    expect(writes(calls).some((c) => c.method === "PUT")).toBe(false)
  })

  it("Skip setup, start blank: the old quick path (name and address only, then the template gallery)", async () => {
    const { api, calls } = fakeApi()
    const { router } = renderFlow(api)
    await fillName()
    fireEvent.click(screen.getByRole("button", { name: "Skip setup, start blank" }))
    await waitFor(() => expect(router.state.location.pathname).toBe("/acme/sites/s1/template"))
    expect(router.state.location.search).toBe("?new=1")
    expect(writes(calls)).toEqual([
      { path: "/api/tenant/sites", method: "POST", body: { name: "Riverside Bakery", slug: "riverside-bakery", status: "draft" } },
    ])
  })

  it("has at most one primary on every step (JIN-187)", async () => {
    const { api } = fakeApi()
    renderFlow(api)
    const primaries = () => [...document.querySelectorAll('[data-variant="default"]')].filter((el) => !el.closest('[role="dialog"]'))
    expect(primaries().length).toBeLessThanOrEqual(1)
    await fillName()
    expect(primaries().length).toBeLessThanOrEqual(1)
    fireEvent.click(nextBtn())
    await screen.findByRole("radio", { name: "Band template" })
    expect(primaries().length).toBeLessThanOrEqual(1)
    fireEvent.click(nextBtn())
    await screen.findByRole("radio", { name: "Harbour palette" })
    expect(primaries().length).toBeLessThanOrEqual(1)
    fireEvent.click(nextBtn())
    await screen.findByRole("heading", { name: "Starter pages" })
    expect(primaries().length).toBeLessThanOrEqual(1)
    fireEvent.click(nextBtn())
    await screen.findByRole("heading", { name: "Ready to create" })
    expect(primaries()).toHaveLength(1)
  })

  it("back and next keep every choice", async () => {
    const { api } = fakeApi()
    renderFlow(api)
    await walkToReview()
    fireEvent.click(backBtn())
    expect((screen.getByRole("checkbox", { name: "About us (/about)" }) as HTMLInputElement).checked).toBe(true)
    expect((screen.getByRole("radio", { name: "Classic home (home page)" }) as HTMLInputElement).checked).toBe(true)
    fireEvent.click(backBtn())
    expect((screen.getByRole("radio", { name: "Harbour palette" }) as HTMLInputElement).checked).toBe(true)
    expect((screen.getByRole("radio", { name: /^Editorial pairing/ }) as HTMLInputElement).checked).toBe(true)
    fireEvent.click(backBtn())
    expect((screen.getByRole("radio", { name: "Band template" }) as HTMLInputElement).checked).toBe(true)
    fireEvent.click(backBtn())
    expect((nameBox() as HTMLInputElement).value).toBe("Riverside Bakery")
    expect((addressBox() as HTMLInputElement).value).toBe("riverside-bakery")
    // And forward again to the same review.
    fireEvent.click(nextBtn())
    fireEvent.click(nextBtn())
    fireEvent.click(nextBtn())
    fireEvent.click(nextBtn())
    const review = await screen.findByRole("heading", { name: "Ready to create" })
    const section = review.closest("section")!
    expect(within(section).getByText("Band")).toBeTruthy()
    expect(within(section).getByText("Harbour, Editorial fonts")).toBeTruthy()
    expect(within(section).getByText("Home (Classic home), About us")).toBeTruthy()
  })

  it("shows address errors and blocks Next", async () => {
    mocks.validateSlug.mockImplementation(async (_a, _t, slug: string) => ({ available: false, slug }))
    const { api } = fakeApi()
    renderFlow(api)
    fireEvent.change(nameBox(), { target: { value: "Taken" } })
    expect(await screen.findByText(/already taken/, {}, { timeout: 2000 })).toBeTruthy()
    expect((nextBtn() as HTMLButtonElement).disabled).toBe(true)
    fireEvent.change(addressBox(), { target: { value: "Bad Address!" } })
    expect(await screen.findByText(/lowercase letters, numbers and hyphens only/)).toBeTruthy()
    expect((nextBtn() as HTMLButtonElement).disabled).toBe(true)
  })

  it("asks for a name before moving on", async () => {
    const { api } = fakeApi()
    renderFlow(api)
    fireEvent.click(nextBtn())
    expect(screen.getByText("Give the site a name.")).toBeTruthy()
    expect(screen.getByRole("heading", { name: "Name and address" })).toBeTruthy()
  })

  it("shows the API's tier-limit message unchanged and creates nothing else", async () => {
    const { api, calls } = fakeApi((c) =>
      c.path === "/api/tenant/sites" && c.method === "POST" ? { ok: false, status: 403, error: "Free tier allows 1 sites." } : undefined
    )
    renderFlow(api)
    await walkToReview()
    fireEvent.click(screen.getByRole("button", { name: "Create site" }))
    expect(await screen.findByText("Free tier allows 1 sites.")).toBeTruthy()
    expect(writes(calls).map((c) => c.path)).toEqual(["/api/tenant/sites"])
  })

  it("after a failed site create, a new attempt uses the choices as they are now", async () => {
    let refuse = true
    const { api, calls } = fakeApi((c) =>
      c.path === "/api/tenant/sites" && c.method === "POST" && refuse ? { ok: false, status: 409, error: "Slug is already taken." } : undefined
    )
    const { router } = renderFlow(api)
    await walkToReview()
    fireEvent.click(screen.getByRole("button", { name: "Create site" }))
    expect(await screen.findByText("Slug is already taken.")).toBeTruthy()
    fireEvent.click(screen.getByRole("button", { name: "Change starter pages" }))
    fireEvent.click(screen.getByRole("checkbox", { name: "About us (/about)" }))
    fireEvent.click(screen.getByRole("checkbox", { name: "Contact (/contact)" }))
    fireEvent.click(nextBtn())
    refuse = false
    fireEvent.click(await screen.findByRole("button", { name: "Create site" }))
    await waitFor(() => expect(router.state.location.pathname).toBe("/acme/sites/s1/pages/_home/edit"))
    const pages = calls.filter((c) => c.path.endsWith("/pages")).map((c) => c.body?.path)
    expect(pages).toEqual(["_home", "contact"])
  })

  it("partial failure: shows what was and wasn't set up; retry repeats only the missing parts, never the site", async () => {
    let failPage = true
    let failStyle = true
    const { api, calls } = fakeApi((c) => {
      if (c.method === "PUT" && failStyle) return { ok: false, status: 500, error: "Style save failed." }
      if (c.path.endsWith("/pages") && c.body?.path === "about" && failPage) return { ok: false, status: 500, error: "Internal error" }
      return undefined
    })
    const { router } = renderFlow(api)
    await walkToReview()
    fireEvent.click(screen.getByRole("button", { name: "Create site" }))
    expect(await screen.findByRole("heading", { name: "Your site was created, but some parts weren’t set up" })).toBeTruthy()
    const steps = screen.getByRole("list", { name: "Setup steps" })
    expect(within(steps).getByText("Style save failed.")).toBeTruthy()
    expect(within(steps).getByText("Internal error")).toBeTruthy()
    expect(within(steps).getAllByText("Done")).toHaveLength(2) // site + home page
    expect(router.state.location.pathname).toBe("/acme/sites")

    failPage = false
    failStyle = false
    const before = calls.length
    const uploadsBefore = mocks.uploads.length
    fireEvent.click(screen.getByRole("button", { name: "Retry the missing parts" }))
    await waitFor(() => expect(router.state.location.pathname).toBe("/acme/sites/s1/pages/_home/edit"))
    const retried = writes(calls.slice(before))
    expect(retried.map((c) => `${c.method} ${c.path} ${(c.body?.path as string) ?? ""}`.trim())).toEqual([
      "PUT /api/tenant/sites/s1",
      "POST /api/tenant/sites/s1/pages about",
    ])
    expect(calls.filter((c) => c.path === "/api/tenant/sites" && c.method === "POST")).toHaveLength(1)
    // Sample images the first run added are reused, not uploaded again.
    const aboutIds = placeholderIds(layoutBlocks(PAGE_LAYOUTS.find((l) => l.id === "about-us")!))
    const homeIds = placeholderIds(layoutBlocks(PAGE_LAYOUTS.find((l) => l.id === "home-classic")!))
    expect(mocks.uploads.slice(uploadsBefore).filter((id) => homeIds.includes(id) || aboutIds.includes(id))).toEqual([])
    expect(calls.some((c) => /publish/.test(c.path))).toBe(false)
  })

  it("a page that already exists on retry (409) counts as created", async () => {
    let first = true
    const { api, calls } = fakeApi((c) => {
      if (c.path.endsWith("/pages") && c.body?.path === "about") {
        if (first) {
          first = false
          return { ok: false, status: 502, error: "Gateway timeout" }
        }
        return { ok: false, status: 409, error: "Page path already exists." }
      }
      return undefined
    })
    const { router } = renderFlow(api)
    await walkToReview()
    fireEvent.click(screen.getByRole("button", { name: "Create site" }))
    fireEvent.click(await screen.findByRole("button", { name: "Retry the missing parts" }))
    await waitFor(() => expect(router.state.location.pathname).toBe("/acme/sites/s1/pages/_home/edit"))
    expect(calls.filter((c) => c.path === "/api/tenant/sites" && c.method === "POST")).toHaveLength(1)
  })

  it("layouts the pinned template version can't render are skipped, not failed", async () => {
    const { api, calls } = fakeApi((c) =>
      c.path === "/api/tenant/sites" && c.method === "POST"
        ? { ok: true, status: 201, data: { site: { id: "s1", name: "x", slug: "x", status: "draft", allowed_blocks: { Hero: true, RichText: true } } } }
        : undefined
    )
    renderFlow(api)
    await walkToReview()
    fireEvent.click(screen.getByRole("button", { name: "Create site" }))
    const steps = await screen.findByRole("list", { name: "Setup steps" })
    await waitFor(() => expect(within(steps).getAllByText("Skipped").length).toBeGreaterThanOrEqual(2))
    expect(calls.some((c) => c.path.endsWith("/pages"))).toBe(false)
    expect(screen.queryByRole("button", { name: "Retry the missing parts" })).toBeNull()
  })
})

describe("starter pages", () => {
  it("every layout maps to its own page path; home layouts to _home", () => {
    for (const l of PAGE_LAYOUTS) expect(layoutPath(l)).toBe(l.category === "home" ? "_home" : l.category)
    const others = PAGE_LAYOUTS.filter((l) => l.category !== "home").map(layoutPath)
    expect(new Set(others).size).toBe(others.length)
  })

  it("starter docs are the layout's sections with fresh ids and the site's media ids", () => {
    for (const l of PAGE_LAYOUTS) {
      const ids = placeholderIds(layoutBlocks(l))
      const doc = starterDoc(l, new Map(ids.map((id) => [id, `m-${id}`])))
      expect(doc.schema).toBe(1)
      expect(doc.root?.props).toEqual({ title: l.title, meta_description: l.meta_description })
      expect(doc.content.map((b) => b.type)).toEqual(l.sections.flatMap((s) => PATTERNS_BY_ID.get(s)!.doc.content.map((b) => b.type)))
      expect(placeholderIds(doc.content)).toEqual([])
      const fresh = existingIds(doc.content)
      for (const old of existingIds(layoutBlocks(l))) expect(fresh.has(old)).toBe(false)
    }
  })
})

describe("T-60: result screen", () => {
  it("stays on the result screen and explains when starter pages were skipped (no silent jump to the editor)", async () => {
    const { api } = fakeApi((c) =>
      c.path === "/api/tenant/sites" && c.method === "POST"
        ? { ok: true, status: 201, data: { site: { id: "s1", name: "x", slug: "x", status: "draft", allowed_blocks: { Hero: true, RichText: true } } } }
        : undefined
    )
    const { router } = renderFlow(api)
    await walkToReview()
    fireEvent.click(screen.getByRole("button", { name: "Create site" }))
    expect(await screen.findByRole("button", { name: "Open the editor" })).toBeTruthy()
    expect(router.state.location.pathname).toBe("/acme/sites")
    expect(screen.getByRole("heading", { name: "Your site is ready, but some starter pages weren’t added" })).toBeTruthy()
    expect(screen.getByText(/doesn.t support some of the blocks on those pages/)).toBeTruthy()
  })

  it("says it is still setting up while pages are being created", async () => {
    let release: () => void = () => {}
    const gate = new Promise<void>((r) => (release = r))
    const { api } = fakeApi()
    const request = api.request as unknown as ReturnType<typeof vi.fn>
    const inner = request.getMockImplementation() as (path: string, opts?: { method?: string }) => Promise<unknown>
    request.mockImplementation(async (path: string, opts: { method?: string } = {}) => {
      if (path.endsWith("/pages") && opts.method === "POST") await gate
      return inner(path, opts)
    })
    renderFlow(api)
    await walkToReview()
    fireEvent.click(screen.getByRole("button", { name: "Create site" }))
    expect(await screen.findByRole("heading", { name: "Setting up your site…" })).toBeTruthy()
    expect(screen.queryByRole("heading", { name: /^Your site is ready/ })).toBeNull()
    release()
  })

  it("choice grids and the review list use valid list markup (no li under a radiogroup, dl holds dt/dd groups)", async () => {
    const { api } = fakeApi()
    const { container } = { container: document.body }
    renderFlow(api)
    await fillName()
    fireEvent.click(nextBtn())
    await screen.findByRole("radio", { name: "Band template" })
    for (const g of container.querySelectorAll('[role="radiogroup"]')) expect(g.querySelector(":scope > li")).toBeNull()
    fireEvent.click(screen.getByRole("radio", { name: "Band template" }))
    fireEvent.click(nextBtn())
    fireEvent.click(screen.getByRole("button", { name: "Skip, use template defaults" }))
    await screen.findByRole("heading", { name: "Starter pages" })
    for (const g of container.querySelectorAll('[role="radiogroup"]')) expect(g.querySelector(":scope > li")).toBeNull()
    fireEvent.click(nextBtn())
    await screen.findByRole("heading", { name: "Ready to create" })
    const dl = container.querySelector("dl")!
    for (const child of dl.children) {
      expect(child.tagName).toBe("DIV")
      for (const c of child.children) expect(["DT", "DD"]).toContain(c.tagName)
    }
    expect(screen.getByRole("button", { name: "Change template" })).toBeTruthy()
  })
})
