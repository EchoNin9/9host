import { describe, it, expect, vi, beforeEach, afterEach } from "vitest"
import { renderHook, waitFor } from "@testing-library/react"

const session: { groups: unknown; token: string | null } = { groups: undefined, token: "cognito-jwt" }

vi.mock("aws-amplify/auth", async (orig) => ({
  ...(await orig<object>()),
  fetchAuthSession: async () =>
    session.token
      ? {
          tokens: {
            accessToken: {
              toString: () => session.token,
              payload: session.groups === undefined ? { sub: "u1" } : { sub: "u1", "cognito:groups": session.groups },
            },
          },
        }
      : { tokens: undefined },
}))

import { useAdminTenants } from "@/hooks/use-admin-tenants"
import { SITE_TOKEN_KEY } from "@/lib/api"

const fetchMock = vi.fn()
const adminCalls = () => fetchMock.mock.calls.filter(([url]) => String(url).includes("/api/admin/tenants"))

function json(status: number, body: unknown) {
  return new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } })
}

beforeEach(() => {
  fetchMock.mockReset()
  fetchMock.mockResolvedValue(json(200, { tenants: [{ slug: "acme", name: "Acme" }] }))
  vi.stubGlobal("fetch", fetchMock)
  vi.stubEnv("VITE_API_URL", "https://api.test")
  localStorage.clear()
  session.groups = undefined
  session.token = "cognito-jwt"
})

afterEach(() => {
  vi.unstubAllGlobals()
  vi.unstubAllEnvs()
  localStorage.clear()
})

async function settle() {
  const hook = renderHook(() => useAdminTenants())
  await waitFor(() => expect(hook.result.current.loading).toBe(false))
  return hook.result.current
}

describe("useAdminTenants: no 403 probe (JIN-185 F1)", () => {
  it("sends no request when the token has no cognito:groups claim", async () => {
    const r = await settle()
    expect(r).toMatchObject({ tenants: [], isSuperadmin: false, loading: false })
    expect(adminCalls()).toHaveLength(0)
  })

  it("sends no request when the groups do not include superadmin", async () => {
    session.groups = ["editors"]
    const r = await settle()
    expect(r.isSuperadmin).toBe(false)
    expect(adminCalls()).toHaveLength(0)
  })

  it("fetches once when the token claims superadmin", async () => {
    session.groups = ["superadmin"]
    const r = await settle()
    expect(adminCalls()).toHaveLength(1)
    expect(r.isSuperadmin).toBe(true)
    expect(r.tenants.map((t) => t.slug)).toEqual(["acme"])
  })

  it("matches the group case-insensitively", async () => {
    session.groups = ["SuperAdmin"]
    const r = await settle()
    expect(adminCalls()).toHaveLength(1)
    expect(r.isSuperadmin).toBe(true)
  })

  it("never probes for a TUSER site session", async () => {
    session.groups = ["superadmin"]
    localStorage.setItem(SITE_TOKEN_KEY, "tuser-jwt")
    const r = await settle()
    expect(r.isSuperadmin).toBe(false)
    expect(adminCalls()).toHaveLength(0)
  })

  it("sends no request when signed out (no token)", async () => {
    session.token = null
    const r = await settle()
    expect(r.isSuperadmin).toBe(false)
    expect(adminCalls()).toHaveLength(0)
  })

  it("keeps the 403 fallback when the claim is stale", async () => {
    session.groups = ["superadmin"]
    fetchMock.mockResolvedValue(json(403, { error: "Forbidden" }))
    const r = await settle()
    expect(adminCalls()).toHaveLength(1)
    expect(r).toMatchObject({ tenants: [], isSuperadmin: false })
  })
})
