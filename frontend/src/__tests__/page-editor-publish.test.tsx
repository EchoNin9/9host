/**
 * JIN-193: the page editor's one save/publish model against a mocked API. Autosave only ("Saved ·
 * 12s ago"), a derived live badge, Publish / Unpublish that save the page status and then publish
 * the site now, the role and template gates, and the narrow-screen compact bar.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { act, fireEvent, render, screen, within } from "@testing-library/react"
import type { ComponentType } from "react"

const h = vi.hoisted(() => {
  // A tiny media environment: viewport width and pointer type. Answers `(max-width: Npx)`,
  // `(min-width: Npx)` and `(pointer: coarse|fine)`; anything else is false.
  const state = { width: 1440, coarse: false, role: "admin" as string }
  const matches = (query: string) => {
    const max = query.match(/^\(max-width: (\d+)px\)$/)
    if (max) return state.width <= +max[1]
    const min = query.match(/^\(min-width: (\d+)px\)$/)
    if (min) return state.width >= +min[1]
    if (query === "(pointer: coarse)") return state.coarse
    if (query === "(pointer: fine)") return !state.coarse
    return false
  }
  window.matchMedia = ((query: string) => ({
    matches: matches(query),
    media: query,
    addEventListener: () => {},
    removeEventListener: () => {},
  })) as unknown as typeof window.matchMedia
  return state
})

vi.mock("aws-amplify/auth", async (orig) => ({
  ...(await orig<object>()),
  fetchAuthSession: async () => ({ tokens: { accessToken: { toString: () => "cognito-jwt" } } }),
}))
vi.mock("@/hooks/use-auth", () => ({
  useAuth: () => ({ isAuthenticated: true, loading: false, isSiteUser: false, userDisplay: null }),
}))
vi.mock("@/hooks/use-admin-tenants", () => ({
  useAdminTenants: () => ({ isSuperadmin: false, loading: false, tenants: [], error: null, refetch: vi.fn() }),
}))
vi.mock("@/hooks/use-tenants", () => ({
  useTenants: () => ({ tenants: [{ slug: "acme", role: h.role }], loading: false, refetch: vi.fn() }),
}))

type PuckData = { root: { props: Record<string, unknown> }; content: { type: string; props: Record<string, unknown> }[] }
vi.mock("@puckeditor/core", () => ({
  Puck: ({ data, onChange, overrides }: {
    data: PuckData
    onChange: (d: PuckData) => void
    overrides: { headerActions: ComponentType }
  }) => {
    const Actions = overrides.headerActions
    return (
      <div>
        <div data-testid="puck">{data.content.map((b) => String(b.props.heading ?? b.type)).join(",")}</div>
        <button
          onClick={() => {
            const g = globalThis as { __edits?: number }
            g.__edits = (g.__edits ?? 0) + 1
            onChange({ ...data, content: [{ type: "Hero", props: { ...data.content[0]?.props, heading: `Edit ${g.__edits}` } }] })
          }}
        >
          Edit
        </button>
        <div data-testid="puck-header">
          <Actions />
        </div>
      </div>
    )
  },
}))

import App from "@/App"

const fetchMock = vi.fn()
let serverPage: Record<string, unknown> | null
let site: Record<string, unknown>
let clock = 0
/** Strictly increasing ISO timestamps, like the API's `_now()`. */
const tick = () => new Date(Date.UTC(2026, 11, 15, 12, 0, ++clock)).toISOString()
let putResponder: (body: Record<string, unknown>) => Promise<Response> | Response
let createResponder: (body: Record<string, unknown>) => Promise<Response> | Response
let publishResponder: () => Promise<Response> | Response

function json(body: unknown, status = 200) {
  return Promise.resolve(new Response(JSON.stringify(body), { status }))
}
function deferred() {
  let resolve!: () => void
  const p = new Promise<void>((r) => (resolve = r))
  return { p, resolve }
}
const calls = () =>
  fetchMock.mock.calls.map(([u, init]) => ({
    call: `${init?.method ?? "GET"} ${new URL(u).pathname}`,
    body: init?.body ? JSON.parse(String(init.body)) : null,
  }))
const writes = () => calls().filter((c) => !c.call.startsWith("GET "))

/** Server side of a page save: stamps updated_at, and published_at the first time it is Published. */
function applySave(body: Record<string, unknown>) {
  const now = tick()
  const next: Record<string, unknown> = { ...(serverPage ?? { path: "about", title: "About", status: "DRAFT", published_at: null }), ...body, updated_at: now }
  delete next.if_updated_at
  if (next.status === "PUBLISHED" && !next.published_at) next.published_at = now
  serverPage = next
  return serverPage
}

beforeEach(() => {
  ;(globalThis as { __edits?: number }).__edits = 0
  h.width = 1440
  h.coarse = false
  h.role = "admin"
  clock = 0
  vi.useFakeTimers({ shouldAdvanceTime: true })
  site = { id: "s1", name: "Acme", slug: "acme", status: "draft", editor: "blocks", template_id: "business-generic", published_at: null }
  // A Draft page on a site that has never been published.
  serverPage = {
    path: "about",
    title: "About",
    status: "DRAFT",
    published_at: null,
    updated_at: tick(),
    doc: { schema: 1, root: { props: { title: "About" } }, content: [{ type: "Hero", props: { heading: "Hello" } }] },
  }
  putResponder = (body) => json({ page: applySave(body) })
  createResponder = (body) => json({ page: applySave(body) }, 201)
  publishResponder = () => {
    const published_at = tick()
    site = { ...site, status: "published", published_at, published_version: ((site.published_version as number) ?? 0) + 1, rolled_back_to: null }
    return json({ publish: { version: site.published_version, published_at, files_count: 3, is_default: true } })
  }
  fetchMock.mockReset()
  fetchMock.mockImplementation((url: string, init?: RequestInit) => {
    const path = new URL(url).pathname
    const method = init?.method ?? "GET"
    if (path === "/api/tenant/sites") return json({ sites: [site] })
    if (path === "/api/tenant/sites/s1") return json({ site })
    if (path === "/api/tenant/sites/s1/publish" && method === "POST") return publishResponder()
    if (path === "/api/tenant/sites/s1/pages/about") {
      if (method === "PUT") return putResponder(JSON.parse(String(init!.body)))
      return serverPage ? json({ page: serverPage }) : json({ error: "Page not found." }, 404)
    }
    if (path === "/api/tenant/sites/s1/pages" && method === "POST") return createResponder(JSON.parse(String(init!.body)))
    if (path.match(/\/api\/tenant\/sites\/s1\/(pages|posts|events|media)$/))
      return json({ pages: [{ path: "about", title: "About" }], posts: [], events: [], media: [] })
    return json({})
  })
  vi.stubGlobal("fetch", fetchMock)
  vi.stubEnv("VITE_API_URL", "https://api.test")
  vi.stubEnv("VITE_ENABLE_BLOCK_EDITOR", "true")
})

afterEach(() => {
  vi.useRealTimers()
  vi.unstubAllGlobals()
  vi.unstubAllEnvs()
})

async function openEditor() {
  window.history.pushState({}, "", `/acme/sites/s1/pages/about/edit`)
  render(<App />)
  await screen.findByTestId("puck")
  await advance(0)
}
const advance = (ms: number) => act(() => vi.advanceTimersByTimeAsync(ms))
const settle = async () => {
  for (let i = 0; i < 6; i++) await advance(0)
}
const saveStatus = () => screen.getAllByRole("status").find((n) => n.closest("[data-save-state]"))!
const badge = () => document.querySelector("[data-live-state]")!
const publishButton = () => screen.getByRole("button", { name: /^(Publish|Publishing…|Unpublishing…)$/ })

async function confirmPublish(label = "Publish now") {
  fireEvent.click(publishButton())
  const dialog = await screen.findByRole("alertdialog")
  fireEvent.click(within(dialog).getByRole("button", { name: label }))
}
async function openMore() {
  const trigger = screen.getByRole("button", { name: "More publish options" })
  fireEvent.pointerDown(trigger, { button: 0, ctrlKey: false, pointerType: "mouse" })
  return screen.findByRole("menuitem", { name: "Unpublish this page" })
}

describe("save status", () => {
  it("ticks 'Saved · Ns ago' without re-announcing, with the absolute time in the tooltip", async () => {
    await openEditor()
    fireEvent.click(screen.getByRole("button", { name: "Edit" }))
    await advance(2100)
    await settle()
    expect(saveStatus().textContent).toBe("Saved · just now")
    const ago = saveStatus().querySelector("[data-saved-ago]")!
    // The ticking part is hidden from the live region, so only "Saved" is announced.
    expect(ago.getAttribute("aria-hidden")).toBe("true")
    expect(saveStatus().getAttribute("title")).toMatch(/^Saved at /)
    await advance(12_500)
    expect(saveStatus().textContent).toBe("Saved · 12s ago")
    await advance(3 * 60_000)
    expect(saveStatus().textContent).toBe("Saved · 3m ago")
    await advance(2 * 3600_000)
    expect(saveStatus().textContent).toBe("Saved · 2h ago")
    // Still one save-status region.
    expect(document.querySelectorAll("[data-save-state] [role=status]")).toHaveLength(1)
  })
})

describe("live badge", () => {
  it("Draft · not on the live site for a draft page", async () => {
    await openEditor()
    expect(badge().textContent).toBe("Draft · not on the live site")
  })

  it("Published · not live yet when the site was never published", async () => {
    serverPage = { ...serverPage!, status: "PUBLISHED", published_at: serverPage!.updated_at }
    await openEditor()
    expect(badge().textContent).toBe("Published · not live yet")
  })

  it("Live when the site was published after the page's last save", async () => {
    serverPage = { ...serverPage!, status: "PUBLISHED", published_at: serverPage!.updated_at }
    site = { ...site, status: "published", published_at: tick(), published_version: 4 }
    await openEditor()
    expect(badge().textContent).toBe("Live")
  })

  it("Site rolled back to vN after a rollback", async () => {
    serverPage = { ...serverPage!, status: "PUBLISHED", published_at: serverPage!.updated_at }
    site = { ...site, status: "published", published_at: tick(), published_version: 2, rolled_back_to: 2 }
    await openEditor()
    expect(badge().textContent).toBe("Site rolled back to v2 · publish to update")
  })
})

describe("Publish", () => {
  it("confirm saves the page as PUBLISHED with the version precondition, then publishes the site", async () => {
    await openEditor()
    const loadedVersion = serverPage!.updated_at
    fireEvent.click(publishButton())
    const dialog = await screen.findByRole("alertdialog")
    expect(dialog.textContent).toMatch(/Every other unpublished change on this site goes live too/)
    expect(dialog.textContent).toMatch(/This puts the site online for the first time/)
    fireEvent.click(within(dialog).getByRole("button", { name: "Publish now" }))
    await settle()
    expect(writes().map((w) => w.call)).toEqual(["PUT /api/tenant/sites/s1/pages/about", "POST /api/tenant/sites/s1/publish"])
    expect(writes()[0].body.status).toBe("PUBLISHED")
    expect(writes()[0].body.if_updated_at).toBe(loadedVersion)
    expect(badge().textContent).toBe("Live")
    const link = screen.getByRole("link", { name: "View the live site" })
    expect(link.getAttribute("href")).toBe("https://acme.echo9.net")
    // The editor was not remounted by a sites refetch.
    expect(calls().filter((c) => c.call === "GET /api/tenant/sites")).toHaveLength(1)
  })

  it("Cancel sends nothing", async () => {
    await openEditor()
    fireEvent.click(publishButton())
    const dialog = await screen.findByRole("alertdialog")
    fireEvent.click(within(dialog).getByRole("button", { name: "Cancel" }))
    await settle()
    expect(writes()).toEqual([])
  })

  it("does not say 'first time' when the site is already live", async () => {
    site = { ...site, status: "published", published_at: tick(), published_version: 1 }
    await openEditor()
    fireEvent.click(publishButton())
    const dialog = await screen.findByRole("alertdialog")
    expect(dialog.textContent).not.toMatch(/first time/)
  })

  it("a 409 on the save shows the conflict choice and never publishes", async () => {
    putResponder = () => json({ error: "Page was changed elsewhere.", code: "conflict" }, 409)
    await openEditor()
    await confirmPublish()
    await settle()
    expect(writes().map((w) => w.call)).toEqual(["PUT /api/tenant/sites/s1/pages/about"])
    expect(await screen.findByText(/changed in another tab or by someone else/)).toBeTruthy()
    // "Overwrite with mine" later never carries the publish status.
    serverPage = { ...serverPage!, updated_at: "2026-12-15T13:00:00.000Z" }
    putResponder = (body) => json({ page: applySave(body) })
    fireEvent.click(screen.getByRole("button", { name: "Overwrite with mine" }))
    await settle()
    expect(writes()).toHaveLength(2)
    expect(writes()[1].body).not.toHaveProperty("status")
    expect(writes().some((w) => /publish/.test(w.call))).toBe(false)
  })

  it.each([
    [403, "Only admins and managers can publish."],
    [500, "Internal error"],
  ])("a %i from publish after the save shows an error and re-reads the site", async (status, error) => {
    publishResponder = () => json({ error }, status)
    await openEditor()
    const siteReads = () => calls().filter((c) => c.call === "GET /api/tenant/sites/s1").length
    const before = siteReads()
    await confirmPublish()
    await settle()
    expect(writes().map((w) => w.call)).toEqual(["PUT /api/tenant/sites/s1/pages/about", "POST /api/tenant/sites/s1/publish"])
    const alert = screen.getAllByRole("alert").find((n) => /site was not published/.test(n.textContent ?? ""))
    expect(alert?.textContent).toContain(error)
    expect(siteReads()).toBe(before + 1)
    // The page is Published, the site isn't: the badge says so instead of claiming Live.
    expect(badge().textContent).toBe("Published · not live yet")
    expect(publishButton().textContent).toBe("Publish")
  })

  it("a new page whose create is in flight: the create stays DRAFT, then a PUBLISHED save, then publish (B2 race 1)", async () => {
    serverPage = null
    const createGate = deferred()
    let created = ""
    createResponder = async (body) => {
      await createGate.p
      const page = applySave(body)
      created = page.updated_at as string
      return json({ page }, 201)
    }
    await openEditor()
    fireEvent.click(screen.getByRole("button", { name: "Edit" }))
    await advance(2100)
    expect(writes().map((w) => w.call)).toEqual(["POST /api/tenant/sites/s1/pages"])
    await confirmPublish()
    await settle()
    createGate.resolve()
    await settle()
    const w = writes()
    expect(w.map((x) => x.call)).toEqual([
      "POST /api/tenant/sites/s1/pages",
      "PUT /api/tenant/sites/s1/pages/about",
      "POST /api/tenant/sites/s1/publish",
    ])
    expect(w[0].body.status).toBe("DRAFT")
    expect(w[1].body.status).toBe("PUBLISHED")
    // Conditional on the version the create returned.
    expect(w[1].body.if_updated_at).toBe(created)
    expect(badge().textContent).toBe("Live")
  })

  it("a failed publish save that later retries in the background writes no status (B2 race 2)", async () => {
    let fail = true
    putResponder = (body) => (fail ? json({ error: "Internal error" }, 500) : json({ page: applySave(body) }))
    await openEditor()
    await confirmPublish()
    await settle()
    expect(writes().map((w) => w.call)).toEqual(["PUT /api/tenant/sites/s1/pages/about"])
    expect(writes()[0].body.status).toBe("PUBLISHED")
    expect(saveStatus().textContent).toBe("Save failed")
    expect(screen.getByText("The page could not be saved, so nothing was published.")).toBeTruthy()
    fail = false
    await advance(2100) // first backoff
    await settle()
    expect(writes()).toHaveLength(2)
    expect(writes()[1].body).not.toHaveProperty("status")
    expect(writes().some((x) => /publish/.test(x.call))).toBe(false)
    expect(badge().textContent).toBe("Draft · not on the live site")
  })

  it("an edit during the site publish autosaves afterwards and the badge shows newer edits", async () => {
    const publishGate = deferred()
    const original = publishResponder
    publishResponder = async () => {
      await publishGate.p
      return original()
    }
    await openEditor()
    await confirmPublish()
    await settle()
    expect(writes().map((w) => w.call)).toEqual(["PUT /api/tenant/sites/s1/pages/about", "POST /api/tenant/sites/s1/publish"])
    expect(publishButton().textContent).toBe("Publishing…")
    fireEvent.click(screen.getByRole("button", { name: "Edit" }))
    publishGate.resolve()
    await settle()
    expect(badge().textContent).toBe("Live")
    await advance(2100)
    await settle()
    const w = writes()
    expect(w).toHaveLength(3)
    expect(w[2].call).toBe("PUT /api/tenant/sites/s1/pages/about")
    expect(w[2].body).not.toHaveProperty("status")
    expect(badge().textContent).toBe("Live · newer edits not published")
  })

  it("the leave guard holds while a publish is running", async () => {
    const publishGate = deferred()
    const original = publishResponder
    publishResponder = async () => {
      await publishGate.p
      return original()
    }
    await openEditor()
    await confirmPublish()
    await settle()
    expect(saveStatus().textContent).toMatch(/^Saved/)
    const during = new Event("beforeunload", { cancelable: true })
    window.dispatchEvent(during)
    expect(during.defaultPrevented).toBe(true)
    publishGate.resolve()
    await settle()
    const after = new Event("beforeunload", { cancelable: true })
    window.dispatchEvent(after)
    expect(after.defaultPrevented).toBe(false)
  })
})

describe("Unpublish", () => {
  it("is only offered for a Published page", async () => {
    await openEditor()
    expect(screen.queryByRole("button", { name: "More publish options" })).toBeNull()
  })

  it("confirm saves the page as DRAFT, then publishes the site", async () => {
    serverPage = { ...serverPage!, status: "PUBLISHED", published_at: serverPage!.updated_at }
    site = { ...site, status: "published", published_at: tick(), published_version: 1 }
    await openEditor()
    expect(badge().textContent).toBe("Live")
    fireEvent.click(await openMore())
    const dialog = await screen.findByRole("alertdialog")
    expect(dialog.textContent).toMatch(/Unpublish this page\?/)
    expect(dialog.textContent).toMatch(/Every other unpublished change on this site goes live too/)
    fireEvent.click(within(dialog).getByRole("button", { name: "Unpublish now" }))
    await settle()
    const w = writes()
    expect(w.map((x) => x.call)).toEqual(["PUT /api/tenant/sites/s1/pages/about", "POST /api/tenant/sites/s1/publish"])
    expect(w[0].body.status).toBe("DRAFT")
    expect(badge().textContent).toBe("Draft · not on the live site")
    expect(screen.queryByRole("button", { name: "More publish options" })).toBeNull()
  })
})

describe("who can publish", () => {
  it.each(["member", "content-editor"])("a %s sees Publish aria-disabled with the reason, and clicking does nothing", async (role) => {
    h.role = role
    serverPage = { ...serverPage!, status: "PUBLISHED", published_at: serverPage!.updated_at }
    await openEditor()
    const btn = publishButton()
    expect(btn.getAttribute("aria-disabled")).toBe("true")
    // Focusable (not native disabled), so keyboard users reach it and hear why.
    expect(btn.hasAttribute("disabled")).toBe(false)
    const reason = document.getElementById(btn.getAttribute("aria-describedby")!)
    expect(reason?.textContent).toBe("Only admins and managers can publish")
    fireEvent.click(btn)
    await settle()
    expect(screen.queryByRole("alertdialog")).toBeNull()
    expect(writes()).toEqual([])
    // Unpublish is gated the same way: no More menu at all.
    expect(screen.queryByRole("button", { name: "More publish options" })).toBeNull()
  })

  it("a site with no template: Publish is aria-disabled with the reason", async () => {
    site = { ...site, template_id: undefined }
    await openEditor()
    const btn = publishButton()
    expect(btn.getAttribute("aria-disabled")).toBe("true")
    expect(document.getElementById(btn.getAttribute("aria-describedby")!)?.textContent).toBe(
      "Choose a template for this site before publishing"
    )
    fireEvent.click(btn)
    await settle()
    expect(screen.queryByRole("alertdialog")).toBeNull()
  })
})

describe("narrow screens", () => {
  /** The controls are in exactly one place: the compact bar or the Puck header, never both. */
  function expectControlsIn(where: "bar" | "header") {
    const bar = document.querySelector("[data-editor-compact-bar]") as HTMLElement | null
    const header = screen.getByTestId("puck-header")
    expect(within(header).getByRole("link", { name: "Back" })).toBeTruthy()
    const home = where === "bar" ? bar : header
    expect(home).toBeTruthy()
    expect(within(home!).getByRole("button", { name: "Publish" })).toBeTruthy()
    expect(within(home!).getByRole("button", { name: /^Preview$/ })).toBeTruthy()
    expect(within(home!).getByRole("button", { name: "More publish options" })).toBeTruthy()
    expect(home!.querySelector("[data-live-state]")).toBeTruthy()
    expect(home!.querySelector("[data-save-state]")).toBeTruthy()
    if (where === "bar") expect(within(header).queryByRole("button", { name: "Publish" })).toBeNull()
    else expect(bar).toBeNull()
    expect(screen.getAllByRole("button", { name: "Publish" })).toHaveLength(1)
    expect(screen.getAllByRole("button", { name: /^Preview$/ })).toHaveLength(1)
    expect(screen.getAllByRole("button", { name: "More publish options" })).toHaveLength(1)
    expect(document.querySelectorAll("[data-live-state]")).toHaveLength(1)
    expect(document.querySelectorAll("[data-save-state]")).toHaveLength(1)
    expect(document.querySelectorAll("[data-save-state] [role=status]")).toHaveLength(1)
  }

  // JIN-307: below 1280 px the controls are in the compact bar on any pointer. The Puck header
  // needs 771–1433 px on a fine pointer (981–1223 on a coarse one), depending on state.
  it.each([
    { width: 390, coarse: false, where: "bar", why: "narrow, fine" },
    { width: 637, coarse: false, where: "bar", why: "narrow, fine" },
    { width: 638, coarse: false, where: "bar", why: "fine, 638" },
    { width: 800, coarse: false, where: "bar", why: "fine, mid width" },
    { width: 1024, coarse: false, where: "bar", why: "fine, 1024" },
    { width: 1279, coarse: false, where: "bar", why: "fine boundary" },
    { width: 1280, coarse: false, where: "header", why: "fine, wide" },
    { width: 1440, coarse: false, where: "header", why: "desktop" },
    { width: 390, coarse: true, where: "bar", why: "narrow, coarse (phone)" },
    { width: 744, coarse: true, where: "bar", why: "coarse tablet portrait" },
    { width: 1024, coarse: true, where: "bar", why: "coarse tablet" },
    { width: 1279, coarse: true, where: "bar", why: "coarse boundary" },
    { width: 1280, coarse: true, where: "header", why: "coarse, wide" },
    { width: 1366, coarse: true, where: "header", why: "coarse, wide landscape" },
  ] as const)("$width px, $why: controls in the $where", async ({ width, coarse, where }) => {
    h.width = width
    h.coarse = coarse
    // A Published page, so the More menu (Unpublish) is offered too.
    serverPage = { ...serverPage, status: "PUBLISHED", published_at: serverPage!.updated_at }
    await openEditor()
    expectControlsIn(where)
  })

  // JIN-366: gated states (no permission, no template) need up to 1433 px of header on a fine
  // pointer, and more on a coarse one, so they keep the compact bar up to 1439 px. Publisher
  // states keep JIN-307's 1280 px switch.
  it.each([
    { gate: "member", width: 1279, coarse: false, where: "bar" },
    { gate: "member", width: 1280, coarse: false, where: "bar" },
    { gate: "member", width: 1366, coarse: false, where: "bar" },
    { gate: "member", width: 1366, coarse: true, where: "bar" },
    { gate: "member", width: 1439, coarse: false, where: "bar" },
    { gate: "member", width: 1440, coarse: false, where: "header" },
    { gate: "member", width: 1440, coarse: true, where: "header" },
    { gate: "no-template", width: 1366, coarse: false, where: "bar" },
    { gate: "no-template", width: 1439, coarse: true, where: "bar" },
    { gate: "no-template", width: 1440, coarse: false, where: "header" },
    { gate: "publisher", width: 1366, coarse: false, where: "header" },
    { gate: "publisher", width: 1366, coarse: true, where: "header" },
    { gate: "publisher", width: 1439, coarse: false, where: "header" },
  ] as const)("$gate at $width px (coarse: $coarse): controls in the $where", async ({ gate, width, coarse, where }) => {
    h.width = width
    h.coarse = coarse
    if (gate === "member") h.role = "member"
    if (gate === "no-template") site = { ...site, template_id: undefined }
    serverPage = { ...serverPage, status: "PUBLISHED", published_at: serverPage!.updated_at }
    await openEditor()
    const bar = document.querySelector("[data-editor-compact-bar]") as HTMLElement | null
    const header = screen.getByTestId("puck-header")
    const home = where === "bar" ? bar : header
    expect(home).toBeTruthy()
    expect(within(home!).getByRole("button", { name: "Publish" })).toBeTruthy()
    expect(within(home!).getByRole("button", { name: /^Preview$/ })).toBeTruthy()
    expect(home!.querySelector("[data-live-state]")).toBeTruthy()
    expect(home!.querySelector("[data-save-state]")).toBeTruthy()
    if (where === "bar") expect(within(header).queryByRole("button", { name: "Publish" })).toBeNull()
    else expect(bar).toBeNull()
    expect(screen.getAllByRole("button", { name: "Publish" })).toHaveLength(1)
    expect(document.querySelectorAll("[data-save-state]")).toHaveLength(1)
  })

  // JIN-307 let the bar's badge wrap from 640 px; JIN-366 lets it wrap at every width (it ran
  // under the buttons on phones). The header keeps it on one line.
  it.each([
    { width: 390, where: "bar", wraps: true },
    { width: 1024, where: "bar", wraps: true },
    { width: 1440, where: "header", wraps: false },
  ] as const)("live badge at $width px ($where) may wrap: $wraps", async ({ width, wraps }) => {
    h.width = width
    h.coarse = false
    site = { ...site, template_id: undefined }
    await openEditor()
    const badge = document.querySelector("[data-live-state]")!
    for (const c of ["min-w-0", "shrink", "whitespace-normal"]) expect(badge.classList.contains(c)).toBe(wraps)
    expect([...badge.classList].some((c) => c.startsWith("sm:"))).toBe(false)
    if (!wraps) expect(badge.classList.contains("whitespace-nowrap")).toBe(true)
  })

  // JIN-366: "Offline, not saved" + Retry could not wrap and ran under the buttons on phones.
  // In the bar the save status may wrap (label and Retry); the header keeps it on one line.
  it.each([
    { width: 390, where: "bar", wraps: true },
    { width: 1024, where: "bar", wraps: true },
    { width: 1440, where: "header", wraps: false },
  ] as const)("save status at $width px ($where) may wrap: $wraps", async ({ width, wraps }) => {
    h.width = width
    await openEditor()
    const box = document.querySelector("[data-save-state]")!
    const label = box.querySelector("[role=status]")!
    expect(box.classList.contains("flex-wrap")).toBe(wraps)
    expect(box.classList.contains("min-w-0")).toBe(wraps)
    expect(label.classList.contains("whitespace-normal")).toBe(wraps)
    expect(label.classList.contains("whitespace-nowrap")).toBe(!wraps)
  })

  // JIN-366: the gate reason in the header (gated states, from 1440 px): a definite 8.5rem width
  // that does not shrink, wrapping to two lines, instead of one nowrap line.
  it.each(["member", "no-template"] as const)("%s: the header reason has a fixed width and wraps", async (gate) => {
    if (gate === "member") h.role = "member"
    else site = { ...site, template_id: undefined }
    h.width = 1440
    await openEditor()
    const btn = within(screen.getByTestId("puck-header")).getByRole("button", { name: "Publish" })
    const reason = document.getElementById(btn.getAttribute("aria-describedby")!)!
    for (const c of ["w-[8.5rem]", "shrink-0", "whitespace-normal", "text-right", "leading-tight", "text-balance"])
      expect(reason.classList.contains(c)).toBe(true)
    expect(reason.classList.contains("whitespace-nowrap")).toBe(false)
  })

  // JIN-366: in the bar, below 640 px only, the reason wraps to the buttons' width.
  it("the compact-bar reason wraps to the buttons' width below 640 px only", async () => {
    h.role = "member"
    h.width = 390
    await openEditor()
    const bar = document.querySelector("[data-editor-compact-bar]") as HTMLElement
    const btn = within(bar).getByRole("button", { name: "Publish" })
    const reason = document.getElementById(btn.getAttribute("aria-describedby")!)!
    expect(bar.contains(reason)).toBe(true)
    for (const c of ["max-sm:w-0", "max-sm:min-w-full", "text-right"]) expect(reason.classList.contains(c)).toBe(true)
    // No unprefixed width rule: from 640 px it lays out as before.
    expect(reason.classList.contains("w-0")).toBe(false)
    expect(reason.classList.contains("w-[8.5rem]")).toBe(false)
  })
})
