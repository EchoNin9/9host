/**
 * JIN-168: while billing is off the API grants custom_domains + media_gallery to every tier and says
 * so in GET /api/tenant (tier_defaults, required_tier, resolved_features). The frontend reads those
 * fields and only falls back to the client tier table when they are absent; it never mirrors the
 * billing rule itself.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { fireEvent, render, screen, within } from "@testing-library/react"
import { MemoryRouter } from "react-router-dom"

import type { TenantMetadata } from "@/lib/api"

const patchMock = vi.hoisted(() => vi.fn())
const metadata = vi.hoisted(() => ({ tenant: null as TenantMetadata | null }))

vi.mock("@/lib/api", async (orig) => ({
  ...(await orig<object>()),
  getToken: vi.fn(async () => "tok"),
  patchTenantModuleOverrides: patchMock,
}))
vi.mock("@/hooks/use-tenant-metadata", () => ({
  useTenantMetadata: () => ({ tenant: metadata.tenant, loading: false, error: null, refetch: vi.fn() }),
}))
vi.mock("@/hooks/use-tenant", () => ({
  useTenant: () => ({ tenantSlug: "acme", tenantBasePath: "/acme" }),
}))
vi.mock("@/context/tenant-scope-context", async (orig) => ({
  ...(await orig<object>()),
  useTenantScope: () => ({ tenantSlug: "acme", basePath: "/acme", embedded: false, api: {} }),
}))
vi.mock("@/hooks/use-tenant-role", () => ({ useTenantRole: () => ({ role: "admin", canEdit: true }) }))
vi.mock("@/hooks/use-sites", () => ({ useSites: () => ({ sites: [{ id: "s1", name: "Site" }], loading: false }) }))
vi.mock("@/hooks/use-domains", () => ({
  useDomains: () => ({ domains: [], loading: false, error: null, add: vi.fn(), remove: vi.fn(), activate: vi.fn(), polling: false }),
}))

import { TenantModules } from "@/pages/tenant-modules"
import { TenantDomains } from "@/pages/tenant-domains"
import { TenantTierProvider } from "@/contexts/tenant-tier-provider"
import { requiredTierFor, tierGrants } from "@/lib/feature-flags"

const KEYS = ["custom_domains", "advanced_analytics", "updates_blog", "events_shows", "media_gallery", "branding"]

/** A FREE tenant as GET /api/tenant returns it with billing off on the server. */
function freeTenantBillingOff(overrides: Record<string, boolean> = {}): TenantMetadata {
  const tier_defaults = {
    custom_domains: true, advanced_analytics: false, updates_blog: true,
    events_shows: true, media_gallery: true, branding: true,
  }
  return {
    tenant_slug: "acme",
    name: "Acme",
    tier: "FREE",
    owner_sub: "o",
    module_overrides: overrides,
    resolved_features: { ...tier_defaults, ...overrides },
    tier_defaults,
    required_tier: {
      custom_domains: "FREE", advanced_analytics: "PRO", updates_blog: "FREE",
      events_shows: "FREE", media_gallery: "FREE", branding: "FREE",
    },
  }
}

/** The same FREE tenant from an API that does not send tier_defaults / required_tier. */
function freeTenantLegacyPayload(): TenantMetadata {
  return {
    tenant_slug: "acme",
    name: "Acme",
    tier: "FREE",
    owner_sub: "o",
    module_overrides: {},
    resolved_features: {
      custom_domains: false, advanced_analytics: false, updates_blog: true,
      events_shows: true, media_gallery: false, branding: true,
    },
  }
}

function card(title: string): HTMLElement {
  const label = screen.getByText(title, { selector: "label" })
  return label.closest("[data-slot='card']") as HTMLElement
}

function renderModules() {
  return render(
    <MemoryRouter>
      <TenantModules />
    </MemoryRouter>
  )
}

function renderDomains() {
  return render(
    <MemoryRouter>
      <TenantTierProvider>
        <TenantDomains />
      </TenantTierProvider>
    </MemoryRouter>
  )
}

beforeEach(() => {
  patchMock.mockReset()
  patchMock.mockResolvedValue({})
})

afterEach(() => {
  vi.unstubAllEnvs()
})

describe("modules page, FREE tenant, API grants the keys", () => {
  it("shows no pro+ badge or lock for custom domains and the gallery", () => {
    metadata.tenant = freeTenantBillingOff()
    renderModules()
    for (const title of ["Custom Domains", "Media Gallery"]) {
      const c = card(title)
      expect(within(c).queryByText("pro+")).toBeNull()
      expect(within(c).queryByText(/Part of the/)).toBeNull()
      expect(within(c).getByRole("switch").getAttribute("aria-checked")).toBe("true")
    }
    // advanced_analytics is not granted: still Pro+ and locked.
    const analytics = card("Advanced Analytics")
    expect(within(analytics).getByText("pro+")).toBeTruthy()
    expect(within(analytics).queryByRole("switch")).toBeNull()
    expect(within(analytics).getByText(/Part of the Pro tier/)).toBeTruthy()
  })

  it("the gallery switch can go off", async () => {
    metadata.tenant = freeTenantBillingOff()
    renderModules()
    fireEvent.click(within(card("Media Gallery")).getByRole("switch"))
    await vi.waitFor(() => expect(patchMock).toHaveBeenCalledWith({}, "tok", { media_gallery: false }))
  })

  it("a switched-off granted module keeps its switch and can go back on", async () => {
    metadata.tenant = freeTenantBillingOff({ media_gallery: false, custom_domains: false })
    renderModules()
    for (const [title, key] of [["Media Gallery", "media_gallery"], ["Custom Domains", "custom_domains"]] as const) {
      const c = card(title)
      expect(within(c).queryByText(/Part of the/)).toBeNull()
      const sw = within(c).getByRole("switch")
      expect(sw.getAttribute("aria-checked")).toBe("false")
      fireEvent.click(sw)
      await vi.waitFor(() => expect(patchMock).toHaveBeenCalledTimes(1))
      expect(patchMock.mock.calls[0][2][key]).toBe(true)
      patchMock.mockClear()
    }
  })

  it("with billing UI on, a granted module shows no upgrade prompt", () => {
    vi.stubEnv("VITE_ENABLE_BILLING", "true")
    metadata.tenant = freeTenantBillingOff({ media_gallery: false })
    renderModules()
    expect(within(card("Media Gallery")).queryByText("Upgrade plan")).toBeNull()
    expect(within(card("Media Gallery")).getByRole("switch")).toBeTruthy()
  })
})

describe("modules page fallback (tier fields absent)", () => {
  it("uses the client tier table: FREE sees pro+ and locks for both keys", () => {
    metadata.tenant = freeTenantLegacyPayload()
    renderModules()
    for (const title of ["Custom Domains", "Media Gallery"]) {
      const c = card(title)
      expect(within(c).getByText("pro+")).toBeTruthy()
      expect(within(c).queryByRole("switch")).toBeNull()
      expect(within(c).getByText(/Part of the Pro tier/)).toBeTruthy()
    }
    expect(within(card("Branding")).getByRole("switch")).toBeTruthy()
  })
})

describe("domains page, FREE tenant", () => {
  it("is open when the API grants custom domains", () => {
    metadata.tenant = freeTenantBillingOff()
    renderDomains()
    expect(screen.getAllByRole("button", { name: /Add domain/ }).length).toBeGreaterThan(0)
    expect(screen.queryByText(/is not enabled/)).toBeNull()
  })

  it("switched off: points at Modules, not at a tier", () => {
    metadata.tenant = freeTenantBillingOff({ custom_domains: false })
    renderDomains()
    expect(screen.getByText(/Custom domains is not enabled/i)).toBeTruthy()
    expect(screen.getByText(/Turn on Custom domains in Modules/i)).toBeTruthy()
    expect(screen.getByRole("link", { name: "Open Modules" })).toBeTruthy()
    expect(screen.queryByText(/Pro tier/)).toBeNull()
  })

  it("fallback without tier fields: locked as a Pro feature", () => {
    metadata.tenant = freeTenantLegacyPayload()
    renderDomains()
    expect(screen.getByText(/Custom domains is not enabled/i)).toBeTruthy()
    expect(screen.getByText(/part of the Pro tier/)).toBeTruthy()
    expect(screen.queryByRole("button", { name: /Add domain/ })).toBeNull()
  })
})

describe("tier fact helpers", () => {
  it("prefer the API and fall back to the client table", () => {
    const facts = freeTenantBillingOff()
    expect(requiredTierFor("media_gallery", facts)).toBe("free")
    expect(requiredTierFor("advanced_analytics", facts)).toBe("pro")
    expect(requiredTierFor("media_gallery", {})).toBe("pro")
    expect(requiredTierFor("media_gallery", { required_tier: { media_gallery: "bogus" } })).toBe("pro")
    expect(tierGrants("free", "custom_domains", facts)).toBe(true)
    expect(tierGrants("free", "custom_domains", null)).toBe(false)
    expect(tierGrants("vip", "custom_domains")).toBe(true)
    expect(KEYS.every((k) => typeof facts.tier_defaults?.[k] === "boolean")).toBe(true)
  })
})
