/** JIN-185 F1: the Sites list names templates the way the gallery does, not by slug. */
import { afterEach, describe, expect, it, vi } from "vitest"
import { cleanup, render, screen } from "@testing-library/react"
import { MemoryRouter } from "react-router-dom"
import type { Site } from "@/lib/api"
import type { TenantApi } from "@/lib/api-client"
import { TenantScopeContext } from "@/context/tenant-scope-context"
import { humanizeSlug } from "@/lib/site-format"

vi.hoisted(() => {
  window.matchMedia = ((query: string) => ({
    matches: false,
    media: query,
    addEventListener: () => {},
    removeEventListener: () => {},
  })) as unknown as typeof window.matchMedia
})

const fetchTemplates = vi.hoisted(() =>
  vi.fn(async () => [{ slug: "portfolio", name: "Portfolio", description: "", tier_required: "FREE" }])
)
vi.mock("@/lib/api", async (orig) => ({
  ...(await orig<typeof import("@/lib/api")>()),
  getToken: async () => "t",
  fetchTemplates,
}))
const site = (id: string, template_id?: string): Site => ({
  id,
  name: `Site ${id}`,
  slug: id,
  status: "DRAFT",
  template_id,
  created_at: "2026-01-01T00:00:00Z",
  updated_at: "2026-01-01T00:00:00Z",
})
vi.mock("@/hooks/use-sites", () => ({
  useSites: () => ({
    sites: [site("a", "portfolio"), site("b", "business-generic"), site("c", "acme_fork--musician-band"), site("d")],
    loading: false,
    error: null,
    update: vi.fn(),
    remove: vi.fn(),
  }),
}))
vi.mock("@/hooks/use-tenant-role", () => ({ useTenantRole: () => ({ role: "owner", canEdit: true }) }))
vi.mock("@/hooks/use-tenant", () => ({ useTenant: () => ({ tenantSlug: "acme", tenantBasePath: "/acme" }) }))

const { TenantSites } = await import("@/pages/tenant-sites")

afterEach(cleanup)

describe("template display names", () => {
  it("humanises slugs", () => {
    expect(humanizeSlug("business-generic")).toBe("Business generic")
    expect(humanizeSlug("acme_fork--musician-band")).toBe("Acme fork musician band")
  })

  it("shows catalogue names, humanised fallbacks, no mono slug badge, from one fetch", async () => {
    render(
      <TenantScopeContext.Provider
        value={{ tenantSlug: "acme", isSuperadminImpersonating: false, basePath: "/acme", api: {} as TenantApi }}
      >
        <MemoryRouter>
          <TenantSites />
        </MemoryRouter>
      </TenantScopeContext.Provider>
    )
    const named = await screen.findByText("Portfolio")
    expect(named.className).not.toContain("font-mono")
    // Not in /api/templates (deprecated, above-tier or a tenant fork): humanised.
    expect(screen.getByText("Business generic").className).not.toContain("font-mono")
    expect(screen.getByText("Acme fork musician band")).toBeTruthy()
    expect(screen.getByText("No template")).toBeTruthy()
    expect(screen.queryByText("business-generic")).toBeNull()
    expect(fetchTemplates).toHaveBeenCalledTimes(1)
  })
})
