/**
 * JIN-192 (E1): the shared site sub-nav. Eight links (Pages · Posts · Events · Media · Style ·
 * Template · Menu · Header & footer) built from the scope's basePath; the content editor's panel
 * follows `?tab` (an unknown tab is Pages). A container query picks the one-line row or the
 * "Site section: X" menu; both are rendered. The "Last published" line has no leading "·".
 */
import { afterEach, describe, expect, it, vi } from "vitest"
import { cleanup, fireEvent, render, screen, within } from "@testing-library/react"
import { MemoryRouter, Route, Routes } from "react-router-dom"

const scope = vi.hoisted(() => ({ basePath: "/acme", embedded: false }))

vi.mock("@/hooks/use-tenant", () => ({ useTenant: () => ({ tenantSlug: "acme", tenantBasePath: "/acme" }) }))
vi.mock("@/context/tenant-scope-context", async (orig) => {
  const actual = await orig<typeof import("@/context/tenant-scope-context")>()
  return { ...actual, useTenantScope: () => ({ api: {}, tenantSlug: "acme", isSuperadminImpersonating: false, ...scope }) }
})
vi.mock("@/hooks/use-tenant-role", () => ({ useTenantRole: () => ({ canEdit: true }) }))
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
const { SiteSectionLayout } = await import("@/components/site-section-layout")
const { SITE_SECTIONS, activeSection, parseContentTab } = await import("@/lib/site-sections")

const LABELS = ["Pages", "Posts", "Events", "Media", "Style", "Template", "Menu", "Header & footer"]
const HREFS = [
  "/acme/sites/s1/edit",
  "/acme/sites/s1/edit?tab=posts",
  "/acme/sites/s1/edit?tab=events",
  "/acme/sites/s1/edit?tab=media",
  "/acme/sites/s1/style",
  "/acme/sites/s1/template",
  "/acme/sites/s1/menu",
  "/acme/sites/s1/header-footer",
]

function renderEditor(url = "/acme/sites/s1/edit") {
  render(
    <MemoryRouter initialEntries={[url]}>
      <Routes>
        <Route element={<SiteSectionLayout />}>
          <Route path="/acme/sites/:siteId/edit" element={<SiteContentEditor />} />
          <Route path="/acme/sites/:siteId/style" element={<p>style page</p>} />
        </Route>
      </Routes>
    </MemoryRouter>,
  )
}

const nav = () => screen.getByRole("navigation", { name: "Site sections" })
/** The one-line row: the list inside the nav (the menu variant is a button until opened). */
const row = () => within(nav()).getByRole("list")

afterEach(() => {
  cleanup()
  scope.basePath = "/acme"
})

describe("site sections", () => {
  it("lists the eight sections in order", () => {
    expect(SITE_SECTIONS.map((s) => s.label)).toEqual(LABELS)
    expect(SITE_SECTIONS.map((s) => s.path("/acme", "s1"))).toEqual(HREFS)
  })

  it("an unknown or missing ?tab is Pages", () => {
    expect(parseContentTab("?tab=posts")).toBe("posts")
    expect(parseContentTab("?tab=branding")).toBe("pages")
    expect(parseContentTab("")).toBe("pages")
    expect(activeSection("/acme/sites/s1/edit", "?tab=nope")?.id).toBe("pages")
    expect(activeSection("/admin/tenants/acme/sites/s1/header-footer", "")?.id).toBe("header-footer")
    expect(activeSection("/acme/sites", "")).toBeNull()
    expect(activeSection("/acme/sites/s1/pages/about/edit", "")).toBeNull()
  })
})

describe("site sub-nav", () => {
  it("renders eight links in order with the right hrefs", () => {
    renderEditor()
    const links = within(row()).getAllByRole("link")
    expect(links.map((l) => l.textContent)).toEqual(LABELS)
    expect(links.map((l) => l.getAttribute("href"))).toEqual(HREFS)
    expect(within(row()).getByRole("link", { name: "Pages" }).getAttribute("aria-current")).toBe("page")
    expect(links.filter((l) => l.hasAttribute("aria-current"))).toHaveLength(1)
  })

  it("builds links from the scope's basePath (superadmin)", () => {
    scope.basePath = "/admin/tenants/acme"
    renderEditor()
    expect(within(row()).getByRole("link", { name: "Menu" }).getAttribute("href")).toBe("/admin/tenants/acme/sites/s1/menu")
  })

  it("?tab=posts renders the posts panel and marks Posts current", () => {
    renderEditor("/acme/sites/s1/edit?tab=posts")
    expect(screen.getByText("posts panel")).toBeTruthy()
    expect(screen.queryByText("pages panel")).toBeNull()
    expect(within(row()).getByRole("link", { name: "Posts" }).getAttribute("aria-current")).toBe("page")
    expect(within(row()).getByRole("link", { name: "Pages" }).hasAttribute("aria-current")).toBe(false)
  })

  it("an unknown tab shows Pages", () => {
    renderEditor("/acme/sites/s1/edit?tab=branding")
    expect(screen.getByText("pages panel")).toBeTruthy()
    expect(within(row()).getByRole("link", { name: "Pages" }).getAttribute("aria-current")).toBe("page")
  })

  it("clicking a section switches the panel, and the nav stays", () => {
    renderEditor()
    fireEvent.click(within(row()).getByRole("link", { name: "Media" }))
    expect(screen.getByText("media panel")).toBeTruthy()
    fireEvent.click(within(row()).getByRole("link", { name: "Style" }))
    expect(screen.getByText("style page")).toBeTruthy()
    expect(within(row()).getByRole("link", { name: "Style" }).getAttribute("aria-current")).toBe("page")
  })

  it("is subordinate: text links with no icons, 44 px on coarse pointers", () => {
    renderEditor()
    for (const l of within(row()).getAllByRole("link")) {
      expect(l.querySelector("svg")).toBeNull()
      expect(l.className).toContain("pointer-coarse:min-h-11")
    }
  })

  it("renders the row and the menu, and a container query shows one", () => {
    renderEditor()
    const wrapper = nav().parentElement!
    expect(wrapper.className).toContain("@container")
    expect(row().className).toMatch(/(^| )hidden( |$)/)
    expect(row().className).toMatch(/@min-\[\d+(\.\d+)?rem\]:flex/)
    expect(row().className).toContain("flex-nowrap")
    const trigger = within(nav()).getByRole("button", { name: "Site section: Pages" })
    expect(trigger.className).toContain("h-11")
    expect(trigger.parentElement!.className).toMatch(/@min-\[\d+(\.\d+)?rem\]:hidden/)
  })

  it("the menu lists the eight sections, the current one marked", async () => {
    renderEditor("/acme/sites/s1/edit?tab=events")
    const trigger = within(nav()).getByRole("button", { name: "Site section: Events" })
    fireEvent.pointerDown(trigger, { button: 0, ctrlKey: false, pointerType: "mouse" })
    const menu = await screen.findByRole("menu")
    const items = within(menu).getAllByRole("menuitem")
    expect(items.map((i) => i.textContent)).toEqual(LABELS)
    expect(items.map((i) => i.getAttribute("href"))).toEqual(HREFS)
    expect(within(menu).getByRole("menuitem", { name: "Events" }).getAttribute("aria-current")).toBe("page")
  })

  it("the content editor has no tabs, eyebrow or hub cards, and keeps its h1", () => {
    renderEditor()
    expect(screen.queryByRole("tablist")).toBeNull()
    expect(screen.queryByText("Content editor")).toBeNull()
    expect(screen.queryByText("Open site style")).toBeNull()
    expect(screen.getByRole("heading", { level: 1, name: "Acme" })).toBeTruthy()
  })

  it("the Last published line has no leading separator dot", () => {
    renderEditor()
    const line = screen.getByText(/Last published/)
    expect(line.textContent!.trim().startsWith("Last published")).toBe(true)
    expect(line.textContent).not.toContain("·")
  })
})
