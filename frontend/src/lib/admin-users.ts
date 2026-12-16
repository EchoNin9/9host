import type {
  AdminAccount,
  AdminMembership,
  AdminMembershipChanges,
  AdminSiteLogin,
  AdminUserItem,
  AdminUsersResponse,
} from "@/lib/api"

export interface GroupedAdminUsers {
  /** Platform admins (Cognito superadmin group) — shown above tenant groupings. */
  platformAdmins: AdminUserItem[]
  usersByTenant: Record<string, AdminUserItem[]>
  /** Cognito users with no tenant membership who are not platform admins. */
  orphaned: AdminUserItem[]
}

/**
 * Split GET /api/admin/users into platform admins / tenants / orphaned (T-20).
 * Platform admins never appear under orphaned, even if an older API still lists them there.
 */
export function groupAdminUsers(data: AdminUsersResponse | null): GroupedAdminUsers {
  const platformAdmins = [...(data?.platform_admins ?? [])]
  const adminSubs = new Set(platformAdmins.map((u) => u.sub).filter(Boolean))
  const orphaned: AdminUserItem[] = []
  for (const u of data?.orphaned ?? []) {
    if (u.is_superadmin || (u.sub && adminSubs.has(u.sub))) {
      if (!u.sub || !adminSubs.has(u.sub)) {
        platformAdmins.push(u)
        if (u.sub) adminSubs.add(u.sub)
      }
    } else {
      orphaned.push(u)
    }
  }
  return { platformAdmins, usersByTenant: data?.users_by_tenant ?? {}, orphaned }
}

// -----------------------------------------------------------------------------
// JIN-269: user-centric view + membership editing
// -----------------------------------------------------------------------------

export type AccountFilter = "all" | "platform_admins" | "orphaned" | "site_logins"

export const ASSIGNABLE_ROLES = ["admin", "manager", "member"] as const

/** One entry per Cognito account. Uses `accounts` from the API; derives it from the legacy shape otherwise. */
export function accountsFromResponse(data: AdminUsersResponse | null): AdminAccount[] {
  if (!data) return []
  if (data.accounts) return data.accounts
  const g = groupAdminUsers(data)
  const bySub = new Map<string, AdminAccount>()
  const get = (u: AdminUserItem) => {
    const sub = u.sub ?? ""
    let a = bySub.get(sub)
    if (!a) {
      a = { sub, email: u.email ?? "", name: u.name ?? "", is_superadmin: false, memberships: [], orphaned: false }
      bySub.set(sub, a)
    }
    return a
  }
  for (const u of g.platformAdmins) get(u).is_superadmin = true
  for (const [slug, users] of Object.entries(g.usersByTenant)) {
    for (const u of users) {
      if (u.type !== "cognito" || !u.sub) continue
      const a = get(u)
      if (u.is_superadmin) a.is_superadmin = true
      a.memberships.push({ tenant_slug: slug, tenant_name: slug, role: u.role ?? "member" })
    }
  }
  for (const u of g.orphaned) get(u).orphaned = true
  return [...bySub.values()]
}

export function siteLoginsFromResponse(data: AdminUsersResponse | null): AdminSiteLogin[] {
  if (!data) return []
  if (data.site_logins) return data.site_logins
  return Object.entries(data.users_by_tenant ?? {}).flatMap(([slug, users]) =>
    users
      .filter((u) => u.type === "tenant_user")
      .map((u) => ({ tenant_slug: slug, username: u.username ?? "", display_name: u.display_name ?? "", role: u.role ?? "member" }))
  )
}

export function accountLabel(a: AdminAccount): string {
  return a.name || a.email || a.sub
}

/** Search (name, email, tenant slug/name) + filter + A–Z / Z–A by label. */
export function filterAccounts(
  accounts: AdminAccount[],
  query: string,
  filter: AccountFilter,
  dir: "a-z" | "z-a" = "a-z"
): AdminAccount[] {
  const q = query.trim().toLowerCase()
  const out = accounts.filter((a) => {
    if (filter === "platform_admins" && !a.is_superadmin) return false
    if (filter === "orphaned" && !a.orphaned) return false
    if (!q) return true
    const hay = [a.name, a.email, a.sub, ...a.memberships.flatMap((m) => [m.tenant_slug, m.tenant_name ?? ""])]
    return hay.some((s) => s.toLowerCase().includes(q))
  })
  out.sort((x, y) => accountLabel(x).toLowerCase().localeCompare(accountLabel(y).toLowerCase()))
  return dir === "a-z" ? out : out.reverse()
}

export function filterSiteLogins(logins: AdminSiteLogin[], query: string, dir: "a-z" | "z-a" = "a-z"): AdminSiteLogin[] {
  const q = query.trim().toLowerCase()
  const out = logins.filter(
    (l) => !q || [l.username, l.display_name, l.tenant_slug].some((s) => s.toLowerCase().includes(q))
  )
  out.sort((x, y) => (x.display_name || x.username).toLowerCase().localeCompare((y.display_name || y.username).toLowerCase()))
  return dir === "a-z" ? out : out.reverse()
}

/**
 * Explicit set/remove operations between the saved memberships and the edited draft (M2: never a
 * full replace). Unchanged memberships are not sent, so their stored roles (incl. legacy ones) stay.
 * `name` is sent only when it changed.
 */
export function membershipChanges(
  original: AdminMembership[],
  draft: AdminMembership[],
  originalName: string,
  draftName: string
): AdminMembershipChanges | null {
  const before = new Map(original.map((m) => [m.tenant_slug, m.role]))
  const after = new Map(draft.map((m) => [m.tenant_slug, m.role]))
  const set = [...after]
    .filter(([slug, role]) => before.get(slug) !== role)
    .map(([tenant_slug, role]) => ({ tenant_slug, role }))
  const remove = [...before.keys()].filter((slug) => !after.has(slug))
  const name = draftName.trim()
  const changes: AdminMembershipChanges = { set, remove }
  if (name !== originalName.trim() && draft.length > 0) changes.name = name
  return set.length || remove.length || changes.name !== undefined ? changes : null
}
