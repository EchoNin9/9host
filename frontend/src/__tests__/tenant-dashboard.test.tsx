/**
 * JIN-185 F1: the overview's stat cards point at next steps (drafts to publish, domains to
 * check or connect) instead of repeating numbers, and the site list leads with recent activity.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { cleanup, render, screen, within } from "@testing-library/react"
import { MemoryRouter } from "react-router-dom"
import type { Domain, Site } from "@/lib/api"

vi.hoisted(() => {
  window.matchMedia = ((query: string) => ({
    matches: false,
    media: query,
    addEventListener: () => {},
    removeEventListener: () => {},
  })) as unknown as typeof window.matchMedia
})

const state = vi.hoisted(() => ({
  sites: [] as unknown[],
  sitesLoading: false,
  domains: [] as unknown[],
  domainsLoading: false,
  domainsError: null as string | null,
  canEdit: true,
}))

vi.mock("@/hooks/use-sites", () => ({ useSites: () => ({ sites: state.sites, loading: state.sitesLoading }) }))
vi.mock("@/hooks/use-domains", () => ({
  useDomains: () => ({ domains: state.domains, loading: state.domainsLoading, error: state.domainsError }),
}))
vi.mock("@/hooks/use-tenant-role", () => ({ useTenantRole: () => ({ canEdit: state.canEdit }) }))
vi.mock("@/hooks/use-tenant-metadata", () => ({
  useTenantMetadata: () => ({ tenant: { tier: "PRO", name: "Acme" }, loading: false, error: null, refetch: vi.fn() }),
}))
vi.mock("@/hooks/use-tenant", () => ({
  useTenant: () => ({ tenantSlug: "acme", tenantBasePath: "/acme", getSwitchTenantUrl: (s: string) => `/${s}` }),
}))
vi.mock("@/hooks/use-tenants", () => ({
  useTenants: () => ({ tenants: [{ slug: "acme", name: "Acme", role: "admin" }], loading: false, refetch: vi.fn() }),
}))

import { TenantDashboard } from "@/pages/tenant-dashboard"

const site = (id: string, extra: Partial<Site> = {}): Site => ({
  id,
  name: `Site ${id}`,
  slug: id,
  status: "DRAFT",
  created_at: "2026-01-01T00:00:00Z",
  updated_at: "2026-01-01T00:00:00Z",
  ...extra,
})
const domain = (name: string, extra: Partial<Domain> = {}) =>
  ({ domain: name, site_id: "a", status: "ACTIVE", ...extra }) as Domain

beforeEach(() => {
  state.sites = [site("a", { status: "published" })]
  state.sitesLoading = false
  state.domains = []
  state.domainsLoading = false
  state.domainsError = null
  state.canEdit = true
})
afterEach(cleanup)

const renderDashboard = () =>
  render(
    <MemoryRouter>
      <TenantDashboard />
    </MemoryRouter>
  )

/** The stat card whose eyebrow reads `label` (each card is one link). */
const card = (label: string) => screen.getByText(label, { selector: "p.eyebrow" }).closest("a")!

describe("overview stat cards", () => {
  it("has no Overview eyebrow and no Plan card", () => {
    renderDashboard()
    expect(screen.queryByText("Overview")).toBeNull()
    expect(screen.queryByText("Plan", { selector: "p.eyebrow" })).toBeNull()
  })

  it("Sites shows the total and how many are live", () => {
    state.sites = [site("a", { status: "published" }), site("b")]
    renderDashboard()
    expect(card("Sites").textContent).toContain("2")
    expect(card("Sites").textContent).toContain("1 live")
    expect(card("Sites").getAttribute("href")).toBe("/acme/sites")
  })

  it("hides the Drafts card when every site is live", () => {
    renderDashboard()
    expect(screen.queryByText("Drafts", { selector: "p.eyebrow" })).toBeNull()
  })

  it("one draft: links straight to its editor with a Publish cue", () => {
    state.sites = [site("a", { status: "published" }), site("d1")]
    renderDashboard()
    const c = card("Drafts")
    expect(c.textContent).toContain("1 draft not yet published")
    expect(c.textContent).toContain("Publish →")
    expect(c.getAttribute("href")).toBe("/acme/sites/d1/edit")
  })

  it("several drafts: links to the sites list", () => {
    state.sites = [site("d1"), site("d2"), site("d3")]
    renderDashboard()
    const c = card("Drafts")
    expect(c.textContent).toContain("3 drafts not yet published")
    expect(c.getAttribute("href")).toBe("/acme/sites")
  })

  it("viewers get no Publish or Connect cue", () => {
    state.canEdit = false
    state.sites = [site("d1")]
    renderDashboard()
    expect(card("Drafts").textContent).not.toContain("Publish")
    expect(card("Drafts").getAttribute("href")).toBe("/acme/sites")
    expect(card("Custom domains").textContent).toContain("none connected")
    expect(card("Custom domains").textContent).not.toContain("Connect one")
  })

  it("no domains: 'none connected' with a Connect cue for editors", () => {
    renderDashboard()
    const c = card("Custom domains")
    expect(c.textContent).toContain("none connected")
    expect(c.textContent).toContain("Connect one →")
    expect(c.getAttribute("href")).toBe("/acme/domains")
  })

  it("pending domains: count pending validation with a Check status cue", () => {
    state.domains = [
      domain("a.com"),
      domain("b.com", { status: "PENDING_VALIDATION" }),
      domain("c.com", { www_domain: "www.c.com", www_status: "PENDING_VALIDATION" }),
    ]
    renderDashboard()
    const c = card("Custom domains")
    expect(c.textContent).toContain("3")
    expect(c.textContent).toContain("2 pending validation · Check status →")
  })

  it("never claims 'none connected' while domains load or after an error", () => {
    state.domainsLoading = true
    const { unmount } = renderDashboard()
    expect(card("Custom domains").textContent).not.toContain("none connected")
    expect(within(card("Custom domains")).getByRole("status").textContent).toContain("Loading custom domains")
    unmount()

    state.domainsLoading = false
    state.domainsError = "boom"
    renderDashboard()
    expect(card("Custom domains").textContent).not.toContain("none connected")
    expect(card("Custom domains").textContent).toContain("Couldn't load domains")
  })

  it("no card nests an anchor inside another", () => {
    state.sites = [site("d1"), site("d2")]
    state.domains = [domain("b.com", { status: "PENDING_VALIDATION" })]
    renderDashboard()
    for (const label of ["Sites", "Drafts", "Custom domains"]) {
      expect(card(label).querySelector("a")).toBeNull()
    }
  })
})

describe("overview site list", () => {
  it("sorts by updated_at desc, falling back to created_at", () => {
    state.sites = [
      site("old", { created_at: "2026-01-01T00:00:00Z", updated_at: "2026-01-02T00:00:00Z" }),
      site("edited", { created_at: "2025-06-01T00:00:00Z", updated_at: "2026-03-01T00:00:00Z" }),
      site("new-no-update", { created_at: "2026-02-01T00:00:00Z", updated_at: "" }),
    ]
    renderDashboard()
    expect(screen.getByText("Recently changed or published first.")).toBeTruthy()
    const names = [...document.querySelectorAll("ul.divide-y > li p.font-medium")].map((p) => p.textContent)
    expect(names).toEqual(["Site edited", "Site new-no-update", "Site old"])
  })
})
