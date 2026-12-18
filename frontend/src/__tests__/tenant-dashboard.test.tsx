/**
 * JIN-185 F1: the overview's stat cards point at next steps (drafts to publish, domains to
 * check or connect) instead of repeating numbers, and the site list leads with recent activity.
 * JIN-265: a "Plan usage" card built only from GET /api/tenant `limits` + `usage`.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { cleanup, render, screen, within } from "@testing-library/react"
import { MemoryRouter } from "react-router-dom"
import type { Domain, Site, TenantMetadata } from "@/lib/api"
import { formatBytes, planUsageParts } from "@/lib/plan-usage"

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
  tenant: null as unknown,
  tenantLoading: false,
}))

vi.mock("@/hooks/use-sites", () => ({ useSites: () => ({ sites: state.sites, loading: state.sitesLoading }) }))
vi.mock("@/hooks/use-domains", () => ({
  useDomains: () => ({ domains: state.domains, loading: state.domainsLoading, error: state.domainsError }),
}))
vi.mock("@/hooks/use-tenant-role", () => ({ useTenantRole: () => ({ canEdit: state.canEdit }) }))
vi.mock("@/hooks/use-tenant-metadata", () => ({
  useTenantMetadata: () => ({ tenant: state.tenant, loading: state.tenantLoading, error: null, refetch: vi.fn() }),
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
  state.tenant = { tier: "PRO", name: "Acme" }
  state.tenantLoading = false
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
  it("has no Overview eyebrow and no bare Plan card", () => {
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

const MB = 1024 * 1024
const GB = 1024 * MB

type TenantPlan = Partial<TenantMetadata> & Pick<TenantMetadata, "limits" | "usage">
const tenantWith = (tier: string, plan: TenantPlan, customDomains = true): TenantMetadata =>
  ({
    tenant_slug: "acme",
    name: "Acme",
    tier,
    owner_sub: "owner-1",
    resolved_features: { custom_domains: customDomains },
    ...plan,
  }) as TenantMetadata

const planCard = () => screen.queryByText("Plan usage", { selector: "p.eyebrow" })?.closest("a") ?? null

describe("overview plan usage card (JIN-265)", () => {
  it("FREE with custom domains: sites, domains and storage against the plan", () => {
    state.tenant = tenantWith("FREE", {
      limits: { max_sites: 3, max_domains: 3, storage_quota_bytes: 100 * MB },
      usage: { sites: 2, domains: 1, storage_bytes: 12 * MB },
    })
    renderDashboard()
    const c = planCard()!
    expect(c.textContent).toBe("Plan usage2 of 3 sites · 1 of 3 domains · 12 MB of 100 MB")
    expect(c.getAttribute("href")).toBe("/acme/modules")
  })

  it("PRO: the server's caps and counts, not the client's site/domain lists", () => {
    state.sites = [] // the card must not count from useSites/useDomains
    state.tenant = tenantWith("PRO", {
      limits: { max_sites: 10, max_domains: 10, storage_quota_bytes: GB },
      usage: { sites: 2, domains: 1, storage_bytes: 120 * MB },
    })
    renderDashboard()
    expect(planCard()!.textContent).toContain("2 of 10 sites · 1 of 10 domains · 120 MB of 1 GB")
  })

  it("VIP: null limits read as unlimited", () => {
    state.tenant = tenantWith("VIP", {
      limits: { max_sites: null, max_domains: null, storage_quota_bytes: 20 * GB },
      usage: { sites: 1, domains: 4, storage_bytes: 0 },
    })
    renderDashboard()
    expect(planCard()!.textContent).toBe("Plan usage1 site (unlimited) · 4 domains (unlimited) · 0 B of 20 GB")
  })

  it("custom_domains off: the domains part is hidden", () => {
    state.tenant = tenantWith(
      "FREE",
      {
        limits: { max_sites: 3, max_domains: 3, storage_quota_bytes: 100 * MB },
        usage: { sites: 1, domains: 0, storage_bytes: 0 },
      },
      false
    )
    renderDashboard()
    const text = planCard()!.textContent!
    expect(text).toContain("1 of 3 sites · 0 B of 100 MB")
    expect(text).not.toContain("domain")
  })

  it("older API without limits/usage: no card, and no client tier-table fallback", () => {
    state.tenant = { tier: "FREE", name: "Acme", resolved_features: { custom_domains: true } }
    renderDashboard()
    expect(planCard()).toBeNull()
    expect(screen.queryByText(/of 3 sites/)).toBeNull()
  })

  it("over the limit after a downgrade: numbers as-is", () => {
    state.tenant = tenantWith("PRO", {
      limits: { max_sites: 10, max_domains: 10, storage_quota_bytes: GB },
      usage: { sites: 12, domains: 11, storage_bytes: 1.5 * GB },
    })
    renderDashboard()
    const text = planCard()!.textContent!
    expect(text).toContain("12 of 10 sites · 11 of 10 domains · 1.5 GB of 1 GB")
    expect(text).not.toMatch(/-\d/)
  })

  it("shows a loading state while the tenant loads", () => {
    state.tenant = null
    state.tenantLoading = true
    renderDashboard()
    expect(within(planCard()!).getByRole("status").textContent).toContain("Loading plan usage")
  })
})

describe("planUsageParts", () => {
  it("an unlimited storage quota uses the same '(unlimited)' form", () => {
    const parts = planUsageParts(
      tenantWith("VIP", {
        limits: { max_sites: null, max_domains: null, storage_quota_bytes: null },
        usage: { sites: 2, domains: 1, storage_bytes: 1.5 * GB },
      })
    )
    expect(parts).toEqual(["2 sites (unlimited)", "1 domain (unlimited)", "1.5 GB (unlimited)"])
  })
})

describe("formatBytes", () => {
  it.each([
    [0, "0 B"],
    [512, "512 B"],
    [1536, "2 KB"],
    [120 * MB, "120 MB"],
    [100 * MB, "100 MB"],
    [1023.6 * MB, "1 GB"],
    [GB, "1 GB"],
    [1.25 * GB, "1.3 GB"],
    [20 * GB, "20 GB"],
  ])("%d bytes → %s", (bytes, expected) => {
    expect(formatBytes(bytes)).toBe(expected)
  })

  it("treats negative or non-finite input as 0 B", () => {
    expect(formatBytes(-5)).toBe("0 B")
    expect(formatBytes(Number.NaN)).toBe("0 B")
  })
})
