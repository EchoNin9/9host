/**
 * JIN-269: platform Users page — one row per account, filters, and the Edit user sheet that
 * assigns an orphan to several tenants, changes roles, removes tenants, and confirms the
 * last-admin guard. API calls are mocked at the lib/api seam.
 */
import { beforeEach, describe, expect, it, vi } from "vitest"
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react"
import { MemoryRouter } from "react-router-dom"

import type { AdminUsersResponse } from "@/lib/api"
import { accountsFromResponse, filterAccounts, membershipChanges } from "@/lib/admin-users"

const api = vi.hoisted(() => ({
  loadAdminUsers: vi.fn(),
  fetchAllTenants: vi.fn(),
  saveAdminUserMemberships: vi.fn(),
}))

vi.mock("@/lib/api", async (orig) => ({
  ...(await orig<object>()),
  getToken: async () => "tok",
  loadAdminUsers: api.loadAdminUsers,
  fetchAllTenants: api.fetchAllTenants,
  saveAdminUserMemberships: api.saveAdminUserMemberships,
}))

import { AdminUsersPage } from "@/pages/admin-users"

const DATA: AdminUsersResponse = {
  platform_admins: [],
  users_by_tenant: {},
  orphaned: [],
  accounts: [
    {
      sub: "owner-1",
      email: "o@acme.test",
      name: "Olive",
      is_superadmin: false,
      orphaned: false,
      memberships: [
        { tenant_slug: "acme", tenant_name: "Acme", role: "admin" },
        { tenant_slug: "beta", tenant_name: "Beta", role: "member" },
      ],
    },
    { sub: "orphan-1", email: "orphan@example.com", name: "", is_superadmin: false, orphaned: true, memberships: [] },
    { sub: "sub-adam", email: "adam@echo9.net", name: "", is_superadmin: true, orphaned: false, memberships: [] },
  ],
  site_logins: [{ tenant_slug: "acme", username: "jane", display_name: "Jane", role: "member" }],
}

const TENANTS = [
  { slug: "acme", name: "Acme", tier: "PRO" },
  { slug: "beta", name: "Beta", tier: "FREE" },
  { slug: "gamma", name: "Gamma", tier: "FREE" },
]

beforeEach(() => {
  api.loadAdminUsers.mockReset().mockResolvedValue({ ok: true, data: DATA })
  api.fetchAllTenants.mockReset().mockResolvedValue({ tenants: TENANTS, isSuperadmin: true })
  api.saveAdminUserMemberships.mockReset().mockResolvedValue({ ok: true, memberships: [] })
})

function renderPage() {
  return render(
    <MemoryRouter>
      <AdminUsersPage />
    </MemoryRouter>
  )
}

describe("admin users helpers", () => {
  it("diffs into explicit set/remove operations, skipping unchanged memberships", () => {
    const orig = [
      { tenant_slug: "acme", role: "admin" },
      { tenant_slug: "beta", role: "editor" },
      { tenant_slug: "old", role: "member" },
    ]
    const draft = [
      { tenant_slug: "acme", role: "manager" },
      { tenant_slug: "beta", role: "editor" },
      { tenant_slug: "gamma", role: "member" },
    ]
    expect(membershipChanges(orig, draft, "A", "A")).toEqual({
      set: [
        { tenant_slug: "acme", role: "manager" },
        { tenant_slug: "gamma", role: "member" },
      ],
      remove: ["old"],
    })
    expect(membershipChanges(orig, orig, "A", "A")).toBeNull()
    expect(membershipChanges(orig, orig, "A", " B ")).toEqual({ set: [], remove: [], name: "B" })
    // No name change is sent when the user ends up with no memberships (nowhere to store it).
    expect(membershipChanges(orig, [], "A", "B")).toEqual({ set: [], remove: ["acme", "beta", "old"] })
  })

  it("derives accounts from the legacy response and merges a user across tenants", () => {
    const accounts = accountsFromResponse({
      platform_admins: [{ type: "cognito", sub: "sub-adam", email: "adam@echo9.net", role: "superadmin", is_superadmin: true }],
      users_by_tenant: {
        acme: [{ type: "cognito", sub: "owner-1", email: "o@acme.test", role: "admin" }],
        beta: [
          { type: "cognito", sub: "owner-1", email: "o@acme.test", role: "member" },
          { type: "tenant_user", username: "jane", role: "member" },
        ],
      },
      orphaned: [{ type: "cognito", sub: "drift", email: "d@x.test", role: null }],
    })
    const owner = accounts.find((a) => a.sub === "owner-1")!
    expect(owner.memberships.map((m) => m.tenant_slug)).toEqual(["acme", "beta"])
    expect(accounts.find((a) => a.sub === "drift")!.orphaned).toBe(true)
    expect(accounts.find((a) => a.sub === "sub-adam")!.is_superadmin).toBe(true)
  })

  it("filters by search text (incl. tenant) and by group", () => {
    const all = DATA.accounts!
    expect(filterAccounts(all, "beta", "all").map((a) => a.sub)).toEqual(["owner-1"])
    expect(filterAccounts(all, "", "orphaned").map((a) => a.sub)).toEqual(["orphan-1"])
    expect(filterAccounts(all, "", "platform_admins").map((a) => a.sub)).toEqual(["sub-adam"])
  })
})

describe("AdminUsersPage", () => {
  it("lists each account once with tenant chips", async () => {
    renderPage()
    const row = await screen.findByRole("button", { name: "Edit Olive" })
    expect(within(row).getByText("acme")).toBeTruthy()
    expect(within(row).getByText("beta")).toBeTruthy()
    expect(screen.getAllByRole("button", { name: /^Edit / })).toHaveLength(3)
    expect(within(screen.getByRole("button", { name: "Edit orphan@example.com" })).getByText("No tenant")).toBeTruthy()
  })

  it("shows an error instead of an empty list when loading fails", async () => {
    api.loadAdminUsers.mockResolvedValue({ ok: false, error: "Forbidden. Superadmin required." })
    renderPage()
    expect(await screen.findByText("Couldn't load users")).toBeTruthy()
    expect(screen.getByText("Forbidden. Superadmin required.")).toBeTruthy()
  })

  it("assigns an orphan to two tenants in one save", async () => {
    renderPage()
    fireEvent.click(await screen.findByRole("button", { name: "Edit orphan@example.com" }))
    const sheet = await screen.findByRole("dialog")
    const save = within(sheet).getByRole("button", { name: "Save changes" }) as HTMLButtonElement
    expect(save.disabled).toBe(true)
    expect((within(sheet).getByLabelText("Display name") as HTMLInputElement).disabled).toBe(true)

    const picker = within(sheet).getByLabelText("Add to tenant")
    fireEvent.change(picker, { target: { value: "beta" } })
    fireEvent.click(within(sheet).getByRole("button", { name: "Add" }))
    fireEvent.change(picker, { target: { value: "gamma" } })
    fireEvent.click(within(sheet).getByRole("button", { name: "Add" }))
    fireEvent.change(within(sheet).getByLabelText("Role in gamma"), { target: { value: "admin" } })

    fireEvent.click(save)
    await waitFor(() => expect(api.saveAdminUserMemberships).toHaveBeenCalledTimes(1))
    expect(api.saveAdminUserMemberships).toHaveBeenCalledWith("tok", "orphan-1", {
      set: [
        { tenant_slug: "beta", role: "member" },
        { tenant_slug: "gamma", role: "admin" },
      ],
      remove: [],
    })
    await waitFor(() => expect(api.loadAdminUsers).toHaveBeenCalledTimes(2))
  })

  it("asks for confirmation when the change removes a tenant's last admin", async () => {
    api.saveAdminUserMemberships
      .mockResolvedValueOnce({ ok: false, status: 409, code: "admin_guard", error: "acme (is its only admin)." })
      .mockResolvedValueOnce({ ok: true, memberships: [] })
    renderPage()
    fireEvent.click(await screen.findByRole("button", { name: "Edit Olive" }))
    const sheet = await screen.findByRole("dialog")
    fireEvent.click(within(sheet).getByRole("button", { name: "Remove from acme" }))
    fireEvent.click(within(sheet).getByRole("button", { name: "Save changes" }))

    fireEvent.click(await within(sheet).findByRole("button", { name: "Save anyway" }))
    await waitFor(() => expect(api.saveAdminUserMemberships).toHaveBeenCalledTimes(2))
    expect(api.saveAdminUserMemberships.mock.calls[0][2]).toEqual({ set: [], remove: ["acme"] })
    expect(api.saveAdminUserMemberships.mock.calls[1][2]).toEqual({ set: [], remove: ["acme"], allow_no_admin: true })
  })

  it("shows site logins under their own filter", async () => {
    renderPage()
    await screen.findByRole("button", { name: "Edit Olive" })
    const tab = screen.getByRole("tab", { name: /Site logins/ })
    fireEvent.mouseDown(tab)
    fireEvent.click(tab)
    expect(await screen.findByText("Jane")).toBeTruthy()
    expect(screen.getByRole("link", { name: "Administer" }).getAttribute("href")).toBe("/admin/tenants/acme")
  })
})
