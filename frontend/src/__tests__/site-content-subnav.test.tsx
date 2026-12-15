/**
 * JIN-183 (D-app): the content editor's section sub-nav. Under 640 px it's a 3-column grid of the
 * same tab triggers (2 columns under 360) instead of a sideways scroller; from 768 it's vertical.
 * Whatever the layout, there are six role=tab triggers and picking one switches the panel.
 * The "Last published" line has no literal leading "·" (items are separated by gap only).
 */
import { afterEach, describe, expect, it, vi } from "vitest"
import { cleanup, fireEvent, render, screen, within } from "@testing-library/react"
import { MemoryRouter, Route, Routes } from "react-router-dom"

const mobile = vi.hoisted(() => ({ value: true }))

vi.mock("@/hooks/use-tenant", () => ({ useTenant: () => ({ tenantSlug: "acme", tenantBasePath: "/acme" }) }))
vi.mock("@/context/tenant-scope-context", async (orig) => ({
  ...(await orig<typeof import("@/context/tenant-scope-context")>()),
  useTenantScope: () => ({ api: {} }),
}))
vi.mock("@/hooks/use-tenant-role", () => ({ useTenantRole: () => ({ canEdit: true }) }))
vi.mock("@/hooks/use-mobile", () => ({ useIsMobile: () => mobile.value }))
vi.mock("@/hooks/use-sites", () => ({
  useSites: () => ({
    loading: false,
    refetch: vi.fn(),
    sites: [
      {
        id: "s1",
        name: "Acme",
        slug: "acme",
        status: "published",
        template_id: "atelier",
        published_at: "2026-12-01T10:00:00Z",
      },
    ],
  }),
}))
vi.mock("@/components/feature-gate", () => ({
  FeatureGate: ({ children }: { children: React.ReactNode }) => <>{children}</>,
}))
vi.mock("@/components/content-editors/pages-editor", () => ({ PagesEditor: () => <p>pages panel</p> }))
vi.mock("@/components/content-editors/posts-editor", () => ({ PostsEditor: () => <p>posts panel</p> }))
vi.mock("@/components/content-editors/events-editor", () => ({ EventsEditor: () => <p>events panel</p> }))
vi.mock("@/components/content-editors/media-editor", () => ({ MediaEditor: () => <p>media panel</p> }))

const { SiteContentEditor } = await import("@/pages/site-content-editor")

function renderEditor() {
  render(
    <MemoryRouter initialEntries={["/acme/sites/s1/edit"]}>
      <Routes>
        <Route path="/acme/sites/:siteId/edit" element={<SiteContentEditor />} />
      </Routes>
    </MemoryRouter>,
  )
}

afterEach(() => {
  cleanup()
  mobile.value = true
})

describe("content editor sub-nav", () => {
  it("renders the six sections as role=tab triggers", () => {
    renderEditor()
    const list = screen.getByRole("tablist", { name: "Content sections" })
    const tabs = within(list).getAllByRole("tab")
    expect(tabs.map((t) => t.textContent)).toEqual(["Pages", "Posts", "Events", "Media", "Style", "Template"])
  })

  it("is a 3-column grid under 640 px (2 under 360) with 44 px cells and a filled active state", () => {
    renderEditor()
    const list = screen.getByRole("tablist", { name: "Content sections" })
    expect(list.className).toContain("max-sm:grid")
    expect(list.className).toContain("min-[360px]:max-sm:grid-cols-3")
    expect(list.className).toContain("max-[359.98px]:grid-cols-2")
    for (const t of within(list).getAllByRole("tab")) {
      expect(t.className).toContain("max-sm:min-h-11")
      expect(t.className).toContain("max-sm:data-[state=active]:bg-brand-muted!")
      expect(t.className).toContain("max-sm:after:hidden")
    }
  })

  it("selecting a tab switches the panel", () => {
    renderEditor()
    // Radix tabs activate on mousedown (primary button), as a tap does.
    const pick = (name: string) => fireEvent.mouseDown(screen.getByRole("tab", { name }), { button: 0 })
    expect(screen.getByText("pages panel")).toBeTruthy()
    pick("Posts")
    expect(screen.getByRole("tab", { name: "Posts" }).getAttribute("aria-selected")).toBe("true")
    expect(screen.getByText("posts panel")).toBeTruthy()
    expect(screen.queryByText("pages panel")).toBeNull()
    pick("Media")
    expect(screen.getByText("media panel")).toBeTruthy()
  })

  it("is vertical from 768 px (not mobile)", () => {
    mobile.value = false
    renderEditor()
    const list = screen.getByRole("tablist", { name: "Content sections" })
    expect(list.getAttribute("aria-orientation")).toBe("vertical")
  })

  it("the Last published line has no leading separator dot", () => {
    renderEditor()
    const line = screen.getByText(/Last published/)
    expect(line.textContent!.trim().startsWith("Last published")).toBe(true)
    expect(line.textContent).not.toContain("·")
  })
})
