/**
 * JIN-272: www is optional on custom domains. The add form leaves "Also set up www" off by default,
 * always sends an explicit include_www, and ticks it (locked) when the typed domain starts with www.
 * Apex-only rows offer "Add www", which calls POST /api/tenant/domains/{domain}/www.
 */
import { beforeEach, describe, expect, it, vi } from "vitest"
import { fireEvent, render, screen, waitFor } from "@testing-library/react"
import { MemoryRouter } from "react-router-dom"

import type { Domain, TenantApi } from "@/lib/api"

const hook = vi.hoisted(() => ({
  domains: [] as Domain[],
  add: vi.fn(),
  addWww: vi.fn(),
}))

vi.mock("@/lib/api", async (orig) => ({
  ...(await orig<object>()),
  getToken: vi.fn(async () => "tok"),
}))
vi.mock("@/hooks/use-tenant-role", () => ({ useTenantRole: () => ({ role: "admin", canEdit: true }) }))
vi.mock("@/hooks/use-sites", () => ({ useSites: () => ({ sites: [{ id: "s1", name: "Band site" }], loading: false }) }))
vi.mock("@/hooks/use-domains", () => ({
  useDomains: () => ({
    domains: hook.domains, loading: false, error: null, add: hook.add, remove: vi.fn(),
    activate: vi.fn(), addWww: hook.addWww, polling: false,
  }),
}))
vi.mock("@/components/feature-gate", () => ({
  FeatureGate: ({ children }: { children: React.ReactNode }) => <>{children}</>,
}))

import { TenantDomains } from "@/pages/tenant-domains"
import { createDomain, enableDomainWww } from "@/lib/api"

// The Radix switch measures itself; jsdom has no ResizeObserver.
globalThis.ResizeObserver ??= class {
  observe() {}
  unobserve() {}
  disconnect() {}
} as unknown as typeof ResizeObserver

const apexOnly: Domain ={ domain: "myband.com", site_id: "s1", status: "ACTIVE", validation_records: [] }
const withWww: Domain = { ...apexOnly, domain: "both.com", www_domain: "www.both.com", www_status: "ACTIVE" }

function renderPage() {
  return render(
    <MemoryRouter>
      <TenantDomains />
    </MemoryRouter>
  )
}

function openForm() {
  fireEvent.click(screen.getAllByRole("button", { name: /Add domain/ })[0])
  return {
    input: screen.getByLabelText("Domain") as HTMLInputElement,
    www: screen.getByRole("switch", { name: /Also set up www\./ }),
  }
}

function fillAndSubmit(input: HTMLInputElement, value: string) {
  fireEvent.change(input, { target: { value } })
  fireEvent.change(screen.getByLabelText("Serves site"), { target: { value: "s1" } })
  fireEvent.submit(input.closest("form")!)
}

function openRowMenu(domain: string) {
  const trigger = screen.getByRole("button", { name: `More actions for ${domain}` })
  fireEvent.pointerDown(trigger, { button: 0, ctrlKey: false, pointerType: "mouse" })
}

beforeEach(() => {
  hook.domains = []
  hook.add.mockReset().mockImplementation(async (b: { domain: string }) => ({ ...apexOnly, domain: b.domain }))
  hook.addWww.mockReset().mockResolvedValue({ ...apexOnly, www_domain: "www.myband.com", www_status: "PENDING_VALIDATION" })
})

describe("add domain form", () => {
  it("leaves www off by default and sends include_www: false", async () => {
    renderPage()
    const { input, www } = openForm()
    expect(www.getAttribute("aria-checked")).toBe("false")
    expect(screen.getByText(/www uses a second hostname/)).toBeTruthy()
    fillAndSubmit(input, "MyBand.com")
    await waitFor(() => expect(hook.add).toHaveBeenCalled())
    expect(hook.add).toHaveBeenCalledWith({ domain: "myband.com", site_id: "s1", include_www: false })
  })

  it("sends include_www: true when the switch is turned on", async () => {
    renderPage()
    const { input, www } = openForm()
    fireEvent.change(input, { target: { value: "myband.com" } })
    expect(screen.getByRole("switch", { name: "Also set up www.myband.com" })).toBe(www)
    fireEvent.click(www)
    expect(www.getAttribute("aria-checked")).toBe("true")
    fillAndSubmit(input, "myband.com")
    await waitFor(() => expect(hook.add).toHaveBeenCalled())
    expect(hook.add).toHaveBeenCalledWith({ domain: "myband.com", site_id: "s1", include_www: true })
  })

  it("strips a typed www. from the label and ticks the switch", async () => {
    renderPage()
    const { input } = openForm()
    fireEvent.change(input, { target: { value: "www.myband.com" } })
    const www = screen.getByRole("switch", { name: "Also set up www.myband.com" })
    expect(www.getAttribute("aria-checked")).toBe("true")
    expect(screen.queryByText(/www\.www\./)).toBeNull()
    fillAndSubmit(input, "www.myband.com")
    await waitFor(() => expect(hook.add).toHaveBeenCalled())
    expect(hook.add).toHaveBeenCalledWith({ domain: "myband.com", site_id: "s1", include_www: true })
  })
})

describe("domain rows", () => {
  it("offers Add www only on apex-only rows and calls it", async () => {
    hook.domains = [apexOnly, withWww]
    renderPage()
    expect(screen.queryByText("+ www.myband.com")).toBeNull()
    expect(screen.getByText(/\+ www\.both\.com/)).toBeTruthy()

    openRowMenu("both.com")
    expect(screen.queryByRole("menuitem", { name: /Add www/ })).toBeNull()
    fireEvent.keyDown(document.activeElement ?? document.body, { key: "Escape" })

    openRowMenu("myband.com")
    fireEvent.click(await screen.findByRole("menuitem", { name: "Add www.myband.com" }))
    await waitFor(() => expect(hook.addWww).toHaveBeenCalledWith("myband.com"))
    expect(await screen.findByText("DNS Setup: myband.com")).toBeTruthy()  // shows the new www record
  })

  it("remove dialog only mentions www when the domain has it", async () => {
    hook.domains = [apexOnly]
    renderPage()
    openRowMenu("myband.com")
    fireEvent.click(await screen.findByRole("menuitem", { name: /Remove domain/ }))
    expect(await screen.findByText(/^The domain stops serving your site\./)).toBeTruthy()
  })
})

describe("api", () => {
  function fakeApi() {
    const request = vi.fn(async () => ({ ok: true, data: { domain: apexOnly, message: "ok" } }))
    return { api: { request, tenantSlug: "acme", impersonate: false } as unknown as TenantApi, request }
  }

  it("createDomain posts include_www", async () => {
    const { api, request } = fakeApi()
    await createDomain(api, "tok", { domain: "myband.com", site_id: "s1", include_www: false })
    expect(request).toHaveBeenCalledWith("/api/tenant/domains", {
      method: "POST", body: { domain: "myband.com", site_id: "s1", include_www: false }, token: "tok",
    })
  })

  it("enableDomainWww posts to the www endpoint", async () => {
    const { api, request } = fakeApi()
    const out = await enableDomainWww(api, "tok", "myband.com")
    expect(request).toHaveBeenCalledWith("/api/tenant/domains/myband.com/www", { method: "POST", token: "tok" })
    expect(out.domain).toEqual(apexOnly)
  })
})
