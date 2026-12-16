/**
 * T-58: no loading flashes. While tenant metadata or the signed-in user is still loading the
 * shell must not claim a value it does not know yet: no "FREE" tier, no "Signed in" / "?".
 */
import { describe, expect, it, vi } from "vitest"
import { render, screen } from "@testing-library/react"
import { MemoryRouter } from "react-router-dom"

vi.hoisted(() => {
  window.matchMedia = ((query: string) => ({
    matches: false,
    media: query,
    addEventListener: () => {},
    removeEventListener: () => {},
  })) as unknown as typeof window.matchMedia
})

const metadata = { tenant: null as null | { tier: string; name: string }, loading: true }
vi.mock("@/hooks/use-tenant-metadata", () => ({
  useTenantMetadata: () => ({ ...metadata, error: null, refetch: vi.fn() }),
}))
vi.mock("@/hooks/use-tenant", () => ({
  useTenant: () => ({ tenantSlug: "acme", tenantBasePath: "/acme", getSwitchTenantUrl: (s: string) => `/${s}` }),
}))
vi.mock("@/hooks/use-tenants", () => ({
  useTenants: () => ({ tenants: [{ slug: "acme", name: "Acme", role: "admin" }], loading: false, refetch: vi.fn() }),
}))
vi.mock("@/hooks/use-tenant-role", () => ({ useTenantRole: () => ({ canEdit: true }) }))
vi.mock("@/hooks/use-sites", () => ({ useSites: () => ({ sites: [], loading: false }) }))
vi.mock("@/hooks/use-domains", () => ({ useDomains: () => ({ domains: [] }) }))
vi.mock("@/hooks/use-auth", () => ({
  useAuth: () => ({ isAuthenticated: true, loading: false, isSiteUser: false, userDisplay: "Ada" }),
}))

import { UserMenu } from "@/components/app-shell"
import { TenantSwitcher } from "@/components/tenant-switcher"
import { TierBadge } from "@/components/status-badges"
import { TenantTierProvider } from "@/contexts/tenant-tier-provider"
import { SidebarProvider } from "@/components/ui/sidebar"
import { TenantDashboard } from "@/pages/tenant-dashboard"

function inSidebar(node: React.ReactNode) {
  return render(
    <MemoryRouter>
      <SidebarProvider>{node}</SidebarProvider>
    </MemoryRouter>
  )
}

describe("user menu", () => {
  it("shows a skeleton, not 'Signed in' or '?', while the user is loading", () => {
    inSidebar(<UserMenu userDisplay={null} loading onSignOut={() => {}} />)
    const trigger = screen.getByRole("button")
    expect(trigger.textContent).not.toMatch(/Signed in/)
    expect(trigger.textContent).not.toContain("?")
    expect(trigger.getAttribute("aria-busy")).toBe("true")
    expect(screen.getByText("Loading account")).toBeTruthy()
  })

  it("shows the name and initials once known", () => {
    inSidebar(<UserMenu userDisplay="Ada Lovelace" onSignOut={() => {}} />)
    const trigger = screen.getByRole("button")
    expect(trigger.textContent).toContain("Ada Lovelace")
    expect(trigger.textContent).toContain("AL")
    expect(trigger.getAttribute("aria-busy")).toBeNull()
  })

  it("never shows '?' when the name is unknown after loading", () => {
    inSidebar(<UserMenu userDisplay={null} onSignOut={() => {}} />)
    const trigger = screen.getByRole("button")
    expect(trigger.textContent).toContain("Signed in")
    expect(trigger.textContent).not.toContain("?")
  })
})

describe("tier badge", () => {
  it("renders a skeleton instead of Free while loading", () => {
    render(<TierBadge loading />)
    expect(document.body.textContent).not.toMatch(/free/i)
    expect(screen.getByText("Loading plan")).toBeTruthy()
  })

  it("tenant switcher shows no FREE badge until tenant metadata arrives", () => {
    metadata.loading = true
    metadata.tenant = null
    const { unmount } = inSidebar(
      <TenantTierProvider>
        <TenantSwitcher />
      </TenantTierProvider>
    )
    expect(screen.getByText("Acme")).toBeTruthy()
    expect(document.body.textContent).not.toMatch(/free/i)
    expect(screen.getByText("Loading plan")).toBeTruthy()
    unmount()

    metadata.loading = false
    metadata.tenant = { tier: "PRO", name: "Acme" }
    inSidebar(
      <TenantTierProvider>
        <TenantSwitcher />
      </TenantTierProvider>
    )
    expect(screen.getByText("Pro")).toBeTruthy()
    expect(screen.queryByText("Loading plan")).toBeNull()
  })
})

describe("overview page", () => {
  it("shows no Free plan (badge or KPI) until tenant metadata arrives", () => {
    metadata.loading = true
    metadata.tenant = null
    const { unmount } = render(
      <MemoryRouter>
        <TenantDashboard />
      </MemoryRouter>
    )
    expect(document.body.textContent).not.toMatch(/free/i)
    expect(screen.getAllByText("Loading plan").length).toBeGreaterThan(0)
    unmount()

    metadata.loading = false
    metadata.tenant = { tier: "FREE", name: "Acme" }
    render(
      <MemoryRouter>
        <TenantDashboard />
      </MemoryRouter>
    )
    // JIN-185: the Plan KPI card is gone; the header badge is the one place the tier shows.
    expect(screen.getAllByText("Free").length).toBe(1)
  })
})
