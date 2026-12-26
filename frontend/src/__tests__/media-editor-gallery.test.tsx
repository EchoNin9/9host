/**
 * JIN-510 part 2: the media library's "Show in gallery" setting (API field `in_gallery`, JIN-552).
 * - The edit sheet has a switch; a missing `in_gallery` counts as on (the API default).
 * - Cards for excluded images say so, so the owner can see it without opening each one.
 * - A media PUT rewrites the whole item, so saves run one after another: a sheet save waits for an
 *   in-flight reorder instead of racing it (Capper, JIN-550).
 */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react"
import type { ContentMedia } from "@/lib/api"

const api = vi.hoisted(() => ({
  list: [] as ContentMedia[],
  update: vi.fn(),
}))

vi.mock("@/hooks/use-tenant", () => ({ useTenant: () => ({ tenantSlug: "acme", tenantBasePath: "/acme" }) }))
vi.mock("@/context/tenant-scope-context", async (orig) => {
  const actual = await orig<typeof import("@/context/tenant-scope-context")>()
  return { ...actual, useTenantScope: () => ({ api: {}, tenantSlug: "acme", basePath: "/acme", embedded: false }) }
})
vi.mock("@/lib/api", async (orig) => {
  const actual = await orig<typeof import("@/lib/api")>()
  return {
    ...actual,
    getToken: async () => "t",
    fetchContentMedia: async () => api.list.map((m) => ({ ...m })),
    fetchMediaPresignedUrl: async () => null,
    updateContentMedia: (...args: unknown[]) => api.update(...args),
  }
})

import { MediaEditor } from "@/components/content-editors/media-editor"

// The Radix switch measures itself; jsdom has no ResizeObserver.
globalThis.ResizeObserver ??= class {
  observe() {}
  unobserve() {}
  disconnect() {}
} as unknown as typeof ResizeObserver

const row = (id: string, sort: number, extra: Partial<ContentMedia> = {}): ContentMedia => ({
  id, s3_key: `k/${id}`, caption: `cap ${id}`, sort_order: sort, status: "PUBLISHED",
  created_at: "", updated_at: "", ...extra,
})

beforeEach(() => {
  api.list = [row("photo", 0, { in_gallery: true }), row("logo", 1, { in_gallery: false }), row("old", 2)]
  api.update.mockReset()
  api.update.mockImplementation(async (_a, _t, _s, id: string, body: object) => ({ ...row(id, 0), ...body }))
})
afterEach(cleanup)

const card = (caption: string) => screen.getByText(caption).closest("li") as HTMLElement

async function openSheet(caption: string) {
  fireEvent.click(within(card(caption)).getByRole("button", { name: "Edit" }))
  return screen.findByRole("switch", { name: /show in gallery/i })
}

describe("MediaEditor: show in gallery", () => {
  it("marks only excluded images on their cards", async () => {
    render(<MediaEditor siteId="s1" />)
    await screen.findByText("cap logo")
    expect(within(card("cap logo")).getByText("Hidden from gallery")).toBeTruthy()
    expect(within(card("cap photo")).queryByText("Hidden from gallery")).toBeNull()
    expect(within(card("cap old")).queryByText("Hidden from gallery")).toBeNull()
  })

  it("shows the current setting, treating a missing value as on", async () => {
    render(<MediaEditor siteId="s1" />)
    await screen.findByText("cap old")
    expect((await openSheet("cap old")).getAttribute("aria-checked")).toBe("true")
    cleanup()
    render(<MediaEditor siteId="s1" />)
    await screen.findByText("cap logo")
    expect((await openSheet("cap logo")).getAttribute("aria-checked")).toBe("false")
  })

  it("explains what is excluded and saves in_gallery with the rest of the form", async () => {
    render(<MediaEditor siteId="s1" />)
    await screen.findByText("cap photo")
    const sw = await openSheet("cap photo")
    const hint = document.getElementById(sw.getAttribute("aria-describedby") ?? "")
    expect(hint?.textContent).toMatch(/Gallery page/)
    expect(hint?.textContent).toMatch(/all images/i)
    fireEvent.click(sw)
    expect(sw.getAttribute("aria-checked")).toBe("false")
    fireEvent.click(screen.getByRole("button", { name: "Save" }))
    await waitFor(() => expect(api.update).toHaveBeenCalledTimes(1))
    expect(api.update.mock.calls[0][3]).toBe("photo")
    expect(api.update.mock.calls[0][4]).toEqual({ caption: "cap photo", status: "PUBLISHED", in_gallery: false })
  })

  it("waits for an in-flight reorder before saving the sheet", async () => {
    const pending: Array<() => void> = []
    api.update.mockImplementation((_a, _t, _s, id: string, body: object) =>
      new Promise((resolve) => pending.push(() => resolve({ ...row(id, 0), ...body }))))
    render(<MediaEditor siteId="s1" />)
    await screen.findByText("cap photo")
    fireEvent.click(within(card("cap photo")).getByRole("button", { name: "Move down" }))
    await waitFor(() => expect(api.update).toHaveBeenCalledTimes(2)) // the two sort_order PUTs
    fireEvent.click(await openSheet("cap logo"))
    fireEvent.click(screen.getByRole("button", { name: "Save" }))
    await act(async () => { await new Promise((r) => setTimeout(r, 20)) })
    expect(api.update).toHaveBeenCalledTimes(2) // sheet save is queued, not sent
    await act(async () => { pending.splice(0).forEach((f) => f()) })
    await waitFor(() => expect(api.update).toHaveBeenCalledTimes(3))
    expect(api.update.mock.calls[2][4]).toMatchObject({ in_gallery: true })
    await act(async () => { pending.splice(0).forEach((f) => f()) })
  })
})
