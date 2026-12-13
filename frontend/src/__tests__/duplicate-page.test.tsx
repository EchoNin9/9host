/**
 * T-55: duplicate a page. Same doc, "Copy of" title, a free path, draft status; a path taken
 * since the list loaded (409) moves on to the next free one.
 */
import { describe, expect, it, vi } from "vitest"
import type { TenantApi } from "@/lib/api-client"
import { copyTitle, duplicatePage, uniqueCopyPath } from "@/lib/duplicate-page"

const doc = {
  schema: 1,
  root: { props: { title: "About" } },
  content: [
    { type: "Hero", props: { heading: "Hi", section: { background: "tint" } } },
    { type: "RichText", props: { html: "<p>x</p>" } },
  ],
}

function mockApi(postStatuses: number[] = [201], page: Record<string, unknown> = { path: "about", title: "About", status: "PUBLISHED", body: "<p>x</p>", doc }) {
  const posts: Record<string, unknown>[] = []
  const request = vi.fn(async (_path: string, opts?: { method?: string; body?: unknown }) => {
    if (!opts?.method) return { ok: true as const, status: 200, data: { page } }
    posts.push(opts.body as Record<string, unknown>)
    const status = postStatuses.shift() ?? 201
    return status === 201
      ? { ok: true as const, status, data: { page: { ...(opts.body as object), status: "DRAFT" } } }
      : { ok: false as const, status, error: status === 409 ? "Page path already exists." : "Bad" }
  })
  return { api: { request } as unknown as TenantApi, request, posts }
}

describe("uniqueCopyPath", () => {
  it("picks the first free -copy path", () => {
    expect(uniqueCopyPath("about", ["about"])).toBe("about-copy")
    expect(uniqueCopyPath("about", ["about", "about-copy"])).toBe("about-copy-2")
    expect(uniqueCopyPath("about", ["about-copy", "about-copy-2", "about-copy-3"])).toBe("about-copy-4")
  })
  it("keeps paths valid for the API slug pattern", () => {
    const p = uniqueCopyPath("a".repeat(80), [])
    expect(p).toMatch(/^[a-z0-9][a-z0-9-]*[a-z0-9]$/)
    expect(p.length).toBeLessThanOrEqual(65)
  })
  it("copy title", () => {
    expect(copyTitle("About")).toBe("Copy of About")
    expect(copyTitle("  ")).toBe("Copy of Untitled")
  })
})

describe("duplicatePage", () => {
  it("POSTs a draft with the same doc, a Copy of title and a unique path", async () => {
    const { api, posts } = mockApi()
    const r = await duplicatePage(api, "s1", "about", ["about", "about-copy", "_home"])
    expect(r.ok).toBe(true)
    expect(posts).toHaveLength(1)
    const body = posts[0] as { path: string; title: string; status: string; doc: typeof doc }
    expect(body.path).toBe("about-copy-2")
    expect(body.title).toBe("Copy of About")
    expect(body.status).toBe("DRAFT")
    // Identical blocks; only the root title follows the new page title.
    expect(body.doc.content).toEqual(doc.content)
    expect(body.doc.schema).toBe(1)
    expect(body.doc.root.props.title).toBe("Copy of About")
    // The source doc is not mutated.
    expect(doc.root.props.title).toBe("About")
  })

  it("on a slug collision (409) tries the next free path", async () => {
    const { api, posts } = mockApi([409, 409, 201])
    const r = await duplicatePage(api, "s1", "about", ["about"])
    expect(r.ok).toBe(true)
    expect(posts.map((p) => p.path)).toEqual(["about-copy", "about-copy-2", "about-copy-3"])
  })

  it("copies a rich-text page's body when there is no doc", async () => {
    const { api, posts } = mockApi([201], { path: "faq", title: "FAQ", status: "DRAFT", body: "<p>q</p>" })
    await duplicatePage(api, "s1", "faq", ["faq"])
    expect(posts[0]).toEqual({ path: "faq-copy", title: "Copy of FAQ", status: "DRAFT", body: "<p>q</p>" })
  })

  it("reports other errors without retrying", async () => {
    const { api, posts } = mockApi([400])
    const r = await duplicatePage(api, "s1", "about", [])
    expect(r).toEqual({ ok: false, error: "Bad" })
    expect(posts).toHaveLength(1)
  })

  it("never calls a publish or nav endpoint", async () => {
    const { api, request } = mockApi()
    await duplicatePage(api, "s1", "about", [])
    expect(request.mock.calls.map(([p]) => p)).toEqual(["/api/tenant/sites/s1/pages/about", "/api/tenant/sites/s1/pages"])
  })
})

// --- Pages list: the Duplicate action ---
import { fireEvent, render, screen, waitFor } from "@testing-library/react"
import { createMemoryRouter, RouterProvider } from "react-router-dom"

const listApi = vi.hoisted(() => ({ request: vi.fn() }))
vi.mock("@/hooks/use-tenant", () => ({ useTenant: () => ({ tenantSlug: "acme", tenantBasePath: "/acme" }) }))
vi.mock("@/context/tenant-scope-context", () => ({ useTenantScope: () => ({ api: listApi }) }))
vi.mock("@/lib/api", async (orig) => ({
  ...(await orig<object>()),
  getToken: async () => "t",
  fetchContentPages: async () => [{ path: "about", title: "About", status: "PUBLISHED" }],
}))

import { PagesEditor } from "@/components/content-editors/pages-editor"

// The page list's actions menu (Radix) measures itself; jsdom has no ResizeObserver.
globalThis.ResizeObserver ??= class {
  observe() {}
  unobserve() {}
  disconnect() {}
} as unknown as typeof ResizeObserver

describe("pages list Duplicate", () => {
  it("creates the draft copy and opens it in the visual editor", async () => {
    vi.stubEnv("VITE_ENABLE_BLOCK_EDITOR", "true")
    listApi.request.mockImplementation(async (_p: string, opts?: { method?: string; body?: Record<string, unknown> }) =>
      opts?.method === "POST"
        ? { ok: true, status: 201, data: { page: { ...opts.body } } }
        : { ok: true, status: 200, data: { page: { path: "about", title: "About", status: "PUBLISHED", doc } } }
    )
    const router = createMemoryRouter(
      [
        { path: "/acme/sites/s1/edit", element: <PagesEditor siteId="s1" site={{ id: "s1", editor: "blocks" } as never} /> },
        { path: "/acme/sites/s1/pages/:p/edit", element: <p>Editor for copy</p> },
      ],
      { initialEntries: ["/acme/sites/s1/edit"] }
    )
    render(<RouterProvider router={router} />)
    fireEvent.keyDown(await screen.findByRole("button", { name: "More actions for About" }), { key: "Enter" })
    fireEvent.click(await screen.findByRole("menuitem", { name: "Duplicate as draft" }))
    await screen.findByText("Editor for copy")
    expect(router.state.location.pathname).toBe("/acme/sites/s1/pages/about-copy/edit")
    const post = listApi.request.mock.calls.find(([, o]) => o?.method === "POST")
    expect(post?.[1].body).toMatchObject({ path: "about-copy", title: "Copy of About", status: "DRAFT" })
    await waitFor(() => expect(listApi.request.mock.calls.every(([p]) => !/publish|nav/.test(p))).toBe(true))
    vi.unstubAllEnvs()
  })
})
