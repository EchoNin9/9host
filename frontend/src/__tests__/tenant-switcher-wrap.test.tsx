/** JIN-185 F1: a long tenant name wraps to two lines and the switcher grows to fit it. */
import { afterEach, describe, expect, it, vi } from "vitest"
import { cleanup, render, screen } from "@testing-library/react"
import { MemoryRouter } from "react-router-dom"

vi.hoisted(() => {
  window.matchMedia = ((query: string) => ({
    matches: false,
    media: query,
    addEventListener: () => {},
    removeEventListener: () => {},
  })) as unknown as typeof window.matchMedia
})

const LONG = "Northern Lights Community Gardening Cooperative of Greater Example"
const auth = vi.hoisted(() => ({ isSiteUser: false }))
vi.mock("@/hooks/use-tenant", () => ({
  useTenant: () => ({ tenantSlug: "northern", tenantBasePath: "/northern", getSwitchTenantUrl: (s: string) => `/${s}` }),
}))
vi.mock("@/hooks/use-tenants", () => ({
  useTenants: () => ({ tenants: [{ slug: "northern", name: LONG, role: "admin" }], loading: false, refetch: vi.fn() }),
}))
vi.mock("@/hooks/use-auth", () => ({
  useAuth: () => ({ isAuthenticated: true, loading: false, isSiteUser: auth.isSiteUser, userDisplay: "Ada" }),
}))
vi.mock("@/hooks/use-tier", () => ({ useTierState: () => ({ tier: "PRO", loading: false }) }))

import { TenantSwitcher } from "@/components/tenant-switcher"
import { SidebarProvider } from "@/components/ui/sidebar"

afterEach(() => {
  cleanup()
  auth.isSiteUser = false
})

const renderSwitcher = () =>
  render(
    <MemoryRouter>
      <SidebarProvider>
        <TenantSwitcher />
      </SidebarProvider>
    </MemoryRouter>
  )

describe("tenant switcher name", () => {
  it("wraps to two lines (no truncate) and the button grows past h-12", () => {
    renderSwitcher()
    const name = screen.getByText(LONG)
    expect(name.className).toContain("line-clamp-2")
    expect(name.className).toContain("break-words")
    expect(name.className).not.toMatch(/\btruncate\b/)
    const button = name.closest("button")!
    expect(button.className).toMatch(/\bh-auto\b/)
    expect(button.className).toMatch(/\bmin-h-12\b/)
    expect(button.className).not.toMatch(/(^|\s)h-12(\s|$)/)
    // The tier chip stays beside the name.
    expect(button.textContent).toContain("Pro")
  })

  it("site users (no switcher menu) get the same wrapping label", () => {
    auth.isSiteUser = true
    renderSwitcher()
    const name = screen.getByText(LONG)
    expect(name.className).toContain("line-clamp-2")
    expect(name.closest("button")).toBeNull()
  })
})
