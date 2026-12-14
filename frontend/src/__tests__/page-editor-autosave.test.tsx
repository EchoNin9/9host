/**
 * T-55: page editor autosave against a mocked API. Debounced draft save with the version
 * precondition, visible save state, conflict choice, never publishing, manual Save path.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { act, fireEvent, render, screen } from "@testing-library/react"
import type { ComponentType } from "react"

vi.hoisted(() => {
  window.matchMedia = ((query: string) => ({
    matches: false,
    media: query,
    addEventListener: () => {},
    removeEventListener: () => {},
  })) as unknown as typeof window.matchMedia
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
  useTenants: () => ({ tenants: [], loading: false, refetch: vi.fn() }),
}))

type PuckData = { root: { props: Record<string, unknown> }; content: { type: string; props: Record<string, unknown> }[] }
// Puck stub: shows the block headings, an "Edit" button that changes the first heading, and our header actions.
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
            onChange({ ...data, content: [{ ...data.content[0], props: { ...data.content[0].props, heading: `Edit ${g.__edits}` } }] })
          }}
        >
          Edit
        </button>
        <button
          onClick={() =>
            onChange({ ...data, content: [{ ...data.content[0], props: { ...data.content[0].props, section: { heading_font: "playfair-display" } } }] })
          }
        >
          Set hero font
        </button>
        <Actions />
      </div>
    )
  },
}))

import App from "@/App"

const fetchMock = vi.fn()
let serverPage: Record<string, unknown>
let putResponder: (body: Record<string, unknown>) => Promise<Response> | Response

function json(body: unknown, status = 200) {
  return Promise.resolve(new Response(JSON.stringify(body), { status }))
}
const writes = () =>
  fetchMock.mock.calls
    .filter(([, init]) => init?.method && init.method !== "GET")
    .map(([u, init]) => ({ call: `${init.method} ${new URL(u).pathname}`, body: init.body ? JSON.parse(String(init.body)) : null }))

beforeEach(() => {
  ;(globalThis as { __edits?: number }).__edits = 0
  vi.useFakeTimers({ shouldAdvanceTime: true })
  const site = { id: "s1", name: "Acme", slug: "acme", status: "draft", editor: "blocks", template_id: "business-generic" }
  serverPage = {
    path: "about",
    title: "About",
    status: "PUBLISHED",
    updated_at: "2026-12-09T10:00:00.000001+00:00",
    doc: { schema: 1, root: { props: { title: "About" } }, content: [{ type: "Hero", props: { heading: "Hello" } }] },
  }
  putResponder = (body) => {
    serverPage = { ...serverPage, ...body, updated_at: `v-${writes().length}` }
    return json({ page: serverPage })
  }
  fetchMock.mockReset()
  fetchMock.mockImplementation((url: string, init?: RequestInit) => {
    const path = new URL(url).pathname
    if (path === "/api/tenant/sites") return json({ sites: [site] })
    if (path === "/api/tenant/sites/s1/pages/about") {
      if (init?.method === "PUT") return putResponder(JSON.parse(String(init.body)))
      return json({ page: serverPage })
    }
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
}
const saveState = () => document.querySelector("[data-save-state]")?.getAttribute("data-save-state")
const statusText = () => screen.getAllByRole("status").find((n) => n.closest("[data-save-state]"))?.textContent
const advance = (ms: number) => act(() => vi.advanceTimersByTimeAsync(ms))

describe("page editor autosave", () => {
  it("saves the draft once, ~2 s after the last edit, with the version precondition and without the status", async () => {
    await openEditor()
    expect(saveState()).toBe("saved")
    fireEvent.click(screen.getByRole("button", { name: "Edit" }))
    fireEvent.click(screen.getByRole("button", { name: "Edit" }))
    expect(saveState()).toBe("unsaved")
    expect(statusText()).toBe("Unsaved changes")
    await advance(1900)
    expect(writes()).toEqual([])
    await advance(200)
    await advance(0)
    const w = writes()
    expect(w).toHaveLength(1)
    expect(w[0].call).toBe("PUT /api/tenant/sites/s1/pages/about")
    expect(w[0].body.if_updated_at).toBe("2026-12-09T10:00:00.000001+00:00")
    expect(w[0].body.doc.content[0].props.heading).toBe("Edit 2")
    // Autosave never changes the status, so it can never publish a page.
    expect(w[0].body).not.toHaveProperty("status")
    expect(saveState()).toBe("saved")
    expect(statusText()).toMatch(/^Saved /)

    // The next save is conditional on the version the server just returned.
    fireEvent.click(screen.getByRole("button", { name: "Edit" }))
    await advance(2100)
    await advance(0)
    expect(writes()[1].body.if_updated_at).toBe("v-1")
  })

  it("never calls a publish endpoint", async () => {
    await openEditor()
    for (let i = 0; i < 3; i++) {
      fireEvent.click(screen.getByRole("button", { name: "Edit" }))
      await advance(2100)
    }
    act(() => document.dispatchEvent(new Event("visibilitychange")))
    await advance(0)
    const urls = fetchMock.mock.calls.map(([u]) => new URL(u).pathname)
    expect(urls.filter((u) => /publish/.test(u))).toEqual([])
    expect(writes().every((w) => w.call === "PUT /api/tenant/sites/s1/pages/about")).toBe(true)
  })

  it("saves a section font change (T-62) as a draft, without publishing", async () => {
    await openEditor()
    fireEvent.click(screen.getByRole("button", { name: "Set hero font" }))
    await advance(2100)
    await advance(0)
    const w = writes()
    expect(w).toHaveLength(1)
    expect(w[0].call).toBe("PUT /api/tenant/sites/s1/pages/about")
    expect(w[0].body.doc.content[0].props.section).toEqual({ heading_font: "playfair-display" })
    expect(w[0].body).not.toHaveProperty("status")
    const urls = fetchMock.mock.calls.map(([u]) => new URL(u).pathname)
    expect(urls.filter((u) => /publish/.test(u))).toEqual([])
  })

  it("saves at once when the tab is hidden", async () => {
    await openEditor()
    fireEvent.click(screen.getByRole("button", { name: "Edit" }))
    Object.defineProperty(document, "visibilityState", { value: "hidden", configurable: true })
    act(() => document.dispatchEvent(new Event("visibilitychange")))
    await advance(0)
    expect(writes()).toHaveLength(1)
    Object.defineProperty(document, "visibilityState", { value: "visible", configurable: true })
  })

  it("manual Save shares the path and writes the chosen status", async () => {
    await openEditor()
    fireEvent.change(screen.getByRole("combobox", { name: "Page status" }), { target: { value: "DRAFT" } })
    expect(statusText()).toBe("Unsaved changes")
    fireEvent.click(screen.getByRole("button", { name: /^Save$/ }))
    await advance(0)
    await advance(0)
    const w = writes()
    expect(w).toHaveLength(1)
    expect(w[0].body.status).toBe("DRAFT")
    expect(w[0].body.if_updated_at).toBe("2026-12-09T10:00:00.000001+00:00")
    expect(saveState()).toBe("saved")
  })

  it("a failed save shows Save failed with Retry, retries, then shows Saved", async () => {
    let fail = true
    putResponder = (body) => (fail ? json({ error: "Internal error" }, 500) : json({ page: { ...serverPage, ...body, updated_at: "v2" } }))
    await openEditor()
    fireEvent.click(screen.getByRole("button", { name: "Edit" }))
    await advance(2100)
    await advance(0)
    expect(statusText()).toBe("Save failed")
    expect(screen.getByRole("button", { name: "Retry" })).toBeTruthy()
    fail = false
    fireEvent.click(screen.getByRole("button", { name: "Retry" }))
    await advance(0)
    await advance(0)
    expect(writes()).toHaveLength(2)
    expect(saveState()).toBe("saved")
  })

  it("a page deleted elsewhere: autosave 404 shows Save failed with a clear message and does not re-create it", async () => {
    putResponder = () => json({ error: "Page not found." }, 404)
    await openEditor()
    fireEvent.click(screen.getByRole("button", { name: "Edit" }))
    await advance(2100)
    await advance(0)
    expect(statusText()).toBe("Save failed")
    expect(screen.getByText(/This page was deleted in another tab or by someone else/)).toBeTruthy()
    // Not retried on its own, and never silently re-created with a POST.
    await advance(30000)
    expect(writes().map((w) => w.call)).toEqual(["PUT /api/tenant/sites/s1/pages/about"])
  })

  it("a network failure shows Offline", async () => {
    putResponder = () => Promise.reject(new TypeError("Failed to fetch"))
    await openEditor()
    fireEvent.click(screen.getByRole("button", { name: "Edit" }))
    await advance(2100)
    await advance(0)
    expect(statusText()).toBe("Offline, not saved")
  })

  describe("conflict (someone else saved first)", () => {
    async function toConflict() {
      putResponder = () => json({ error: "Page was changed elsewhere.", code: "conflict" }, 409)
      await openEditor()
      fireEvent.click(screen.getByRole("button", { name: "Edit" }))
      await advance(2100)
      await advance(0)
      await screen.findByText(/changed in another tab or by someone else/)
    }

    it("shows the choice and stops autosaving", async () => {
      await toConflict()
      expect(statusText()).toBe("Changed elsewhere")
      // JIN-187: "Overwrite with mine" is outline; Save stays the only primary.
      expect(screen.getByRole("button", { name: "Overwrite with mine" }).getAttribute("data-variant")).toBe("outline")
      expect([...document.querySelectorAll('[data-variant="default"]')].filter((el) => !el.closest('[role="dialog"]')).length).toBeLessThanOrEqual(1)
      fireEvent.click(screen.getByRole("button", { name: "Edit" }))
      await advance(60000)
      expect(writes()).toHaveLength(1)
      expect(screen.getByRole("button", { name: /^Save$/ }).hasAttribute("disabled")).toBe(true)
    })

    it("Reload theirs loads the server copy and drops mine", async () => {
      await toConflict()
      serverPage = { ...serverPage, updated_at: "theirs", doc: { schema: 1, root: { props: {} }, content: [{ type: "Hero", props: { heading: "Theirs" } }] } }
      fireEvent.click(screen.getByRole("button", { name: "Reload theirs" }))
      expect((await screen.findByTestId("puck")).textContent).toBe("Theirs")
      expect(saveState()).toBe("saved")
      expect(writes()).toHaveLength(1)
      // Autosave resumes on top of their version.
      putResponder = (body) => json({ page: { ...serverPage, ...body, updated_at: "after" } })
      fireEvent.click(screen.getByRole("button", { name: "Edit" }))
      await advance(2100)
      await advance(0)
      expect(writes()[1].body.if_updated_at).toBe("theirs")
    })

    it("Overwrite with mine re-bases on their version and saves mine", async () => {
      await toConflict()
      serverPage = { ...serverPage, updated_at: "theirs" }
      putResponder = (body) => json({ page: { ...serverPage, ...body, updated_at: "mine" } })
      fireEvent.click(screen.getByRole("button", { name: "Overwrite with mine" }))
      await advance(0)
      await advance(0)
      const w = writes()
      expect(w).toHaveLength(2)
      expect(w[1].body.if_updated_at).toBe("theirs")
      expect(w[1].body.doc.content[0].props.heading).toBe("Edit 1")
      expect(saveState()).toBe("saved")
      expect(screen.queryByText(/changed in another tab/)).toBeNull()
    })
  })
})
