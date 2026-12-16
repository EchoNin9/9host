/**
 * JIN-269: deferred deletes — nothing is sent before the 60s deadline, Undo cancels, a page that
 * slept past the deadline cancels instead of deleting late, failures restore and stay visible,
 * commits run one at a time, and the Users page wires the dialog flags into the DELETE call.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react"
import { MemoryRouter } from "react-router-dom"

import { LATE_GRACE_MS, UNDO_WINDOW_MS, pendingDeletes, resetPendingDeletes } from "@/lib/pending-deletes"

const api = vi.hoisted(() => ({
  loadAdminUsers: vi.fn(),
  fetchAllTenants: vi.fn(),
  fetchDeleteCheck: vi.fn(),
  deleteAdminUser: vi.fn(),
  deleteAdminSiteLogin: vi.fn(),
}))

vi.mock("@/lib/api", async (orig) => ({
  ...(await orig<object>()),
  getToken: async () => "tok",
  ...api,
}))
vi.mock("@/hooks/use-auth", () => ({
  useAuth: () => ({ isAuthenticated: true, loading: false, userId: "me-1", isSiteUser: false, userDisplay: null }),
}))

import { AdminUsersPage } from "@/pages/admin-users"
import { PendingDeletesHost } from "@/components/pending-deletes-host"

beforeEach(() => {
  resetPendingDeletes()
  api.loadAdminUsers.mockReset().mockResolvedValue({
    ok: true,
    data: {
      platform_admins: [],
      users_by_tenant: {},
      orphaned: [],
      accounts: [
        { sub: "me-1", email: "me@x.test", name: "Me", is_superadmin: true, orphaned: false, memberships: [] },
        {
          sub: "owner-1",
          email: "o@acme.test",
          name: "Olive",
          is_superadmin: false,
          orphaned: false,
          memberships: [{ tenant_slug: "acme", role: "admin" }],
        },
      ],
      site_logins: [{ tenant_slug: "acme", username: "jane", display_name: "Jane", role: "member" }],
    },
  })
  api.fetchAllTenants.mockReset().mockResolvedValue({ tenants: [], isSuperadmin: true })
  api.fetchDeleteCheck.mockReset().mockResolvedValue({
    ok: true,
    data: {
      sub: "owner-1",
      is_self: false,
      cognito_exists: true,
      is_superadmin: false,
      memberships: [{ tenant_slug: "acme", role: "admin" }],
      owned_tenants: ["acme"],
      violations: [{ tenant_slug: "acme", reason: "owner" }],
    },
  })
  api.deleteAdminUser.mockReset().mockResolvedValue({ ok: true })
  api.deleteAdminSiteLogin.mockReset().mockResolvedValue({ ok: true })
})
afterEach(() => vi.useRealTimers())

describe("pendingDeletes store", () => {
  it("commits only after the deadline, and Undo cancels", async () => {
    const commit = vi.fn().mockResolvedValue({ ok: true })
    pendingDeletes.schedule({ id: "a", label: "A", commit }, 0)
    await pendingDeletes.tick(UNDO_WINDOW_MS - 1)
    expect(commit).not.toHaveBeenCalled()
    await pendingDeletes.tick(UNDO_WINDOW_MS)
    expect(commit).toHaveBeenCalledTimes(1)

    const other = vi.fn()
    pendingDeletes.schedule({ id: "b", label: "B", commit: other }, 0)
    pendingDeletes.undo("b")
    await pendingDeletes.tick(UNDO_WINDOW_MS + 1)
    expect(other).not.toHaveBeenCalled()
  })

  it("cancels instead of deleting late when the page slept past the deadline", async () => {
    const commit = vi.fn()
    pendingDeletes.schedule({ id: "a", label: "A", commit }, 0)
    await pendingDeletes.tick(UNDO_WINDOW_MS + LATE_GRACE_MS + 1)
    expect(commit).not.toHaveBeenCalled()
    expect(pendingDeletes.getSnapshot().notices[0].message).toMatch(/asleep/)
  })

  it("keeps a failure visible and settles listeners", async () => {
    const settled = vi.fn()
    const off = pendingDeletes.onSettled(settled)
    pendingDeletes.schedule({ id: "a", label: "A", commit: async () => ({ ok: false, error: "409 guard" }) }, 0)
    await pendingDeletes.tick(UNDO_WINDOW_MS)
    off()
    const n = pendingDeletes.getSnapshot().notices
    expect(n).toHaveLength(1)
    expect(n[0].tone).toBe("danger")
    expect(settled).toHaveBeenCalledTimes(1)
    expect(pendingDeletes.isPending("a")).toBe(false)
  })

  it("commits one at a time", async () => {
    let release!: () => void
    const first = vi.fn(() => new Promise<{ ok: boolean }>((r) => (release = () => r({ ok: true }))))
    const second = vi.fn().mockResolvedValue({ ok: true })
    pendingDeletes.schedule({ id: "a", label: "A", commit: first }, 0)
    pendingDeletes.schedule({ id: "b", label: "B", commit: second }, 0)
    const p = pendingDeletes.tick(UNDO_WINDOW_MS)
    await pendingDeletes.tick(UNDO_WINDOW_MS)
    expect(second).not.toHaveBeenCalled()
    release()
    await p
    await pendingDeletes.tick(UNDO_WINDOW_MS + 1)
    expect(second).toHaveBeenCalledTimes(1)
  })

  it("sign-out cancels everything still waiting", async () => {
    const commit = vi.fn()
    pendingDeletes.schedule({ id: "a", label: "A", commit }, 0)
    pendingDeletes.cancelAll("you signed out")
    await pendingDeletes.tick(UNDO_WINDOW_MS)
    expect(commit).not.toHaveBeenCalled()
  })
})

function renderPage() {
  return render(
    <MemoryRouter>
      <AdminUsersPage />
      <PendingDeletesHost />
    </MemoryRouter>
  )
}

describe("Users page delete flow", () => {
  it("has no delete action on your own row", async () => {
    renderPage()
    await screen.findByRole("button", { name: "Edit Olive" })
    expect(screen.queryByRole("button", { name: "Delete Me" })).toBeNull()
    expect(screen.getByRole("button", { name: "Delete Olive" })).toBeTruthy()
  })

  it("confirms with the guard checkbox, hides the row, and deletes after 60s unless undone", async () => {
    renderPage()
    fireEvent.click(await screen.findByRole("button", { name: "Delete Olive" }))
    const dialog = await screen.findByRole("alertdialog")
    const go = await within(dialog).findByRole("button", { name: "Delete in 1 minute" })
    expect((go as HTMLButtonElement).disabled).toBe(true)
    fireEvent.click(await within(dialog).findByRole("checkbox"))
    expect((go as HTMLButtonElement).disabled).toBe(false)

    vi.useFakeTimers({ shouldAdvanceTime: true })
    fireEvent.click(go)
    await waitFor(() => expect(screen.queryByRole("button", { name: "Edit Olive" })).toBeNull())
    expect(screen.getByText(/Deleting/)).toBeTruthy()

    // Undo brings the row back and nothing is sent.
    fireEvent.click(screen.getByRole("button", { name: "Undo" }))
    expect(await screen.findByRole("button", { name: "Edit Olive" })).toBeTruthy()
    await act(async () => {
      vi.advanceTimersByTime(UNDO_WINDOW_MS + 1000)
    })
    expect(api.deleteAdminUser).not.toHaveBeenCalled()

    // Schedule again and let it run out.
    fireEvent.click(screen.getByRole("button", { name: "Delete Olive" }))
    const again = await screen.findByRole("alertdialog")
    fireEvent.click(await within(again).findByRole("checkbox"))
    fireEvent.click(await within(again).findByRole("button", { name: "Delete in 1 minute" }))
    await act(async () => {
      vi.advanceTimersByTime(UNDO_WINDOW_MS + 1000)
    })
    await waitFor(() => expect(api.deleteAdminUser).toHaveBeenCalledTimes(1))
    expect(api.deleteAdminUser).toHaveBeenCalledWith("tok", "owner-1", { allowNoAdmin: true, confirmSuperadmin: false })
  })

  it("deletes a site login after the window", async () => {
    renderPage()
    await screen.findByRole("button", { name: "Edit Olive" })
    const tab = screen.getByRole("tab", { name: /Site logins/ })
    fireEvent.mouseDown(tab)
    fireEvent.click(tab)
    fireEvent.click(await screen.findByRole("button", { name: "Delete Jane (acme)" }))
    const dialog = await screen.findByRole("alertdialog")
    vi.useFakeTimers({ shouldAdvanceTime: true })
    fireEvent.click(within(dialog).getByRole("button", { name: "Delete in 1 minute" }))
    await act(async () => {
      vi.advanceTimersByTime(UNDO_WINDOW_MS + 1000)
    })
    await waitFor(() => expect(api.deleteAdminSiteLogin).toHaveBeenCalledWith("tok", "acme", "jane"))
  })
})
