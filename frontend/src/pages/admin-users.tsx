"use client"

import { useEffect, useMemo, useState, useSyncExternalStore } from "react"
import { Link } from "react-router-dom"
import { ArrowDownAZ, KeyRound, Pencil, Plus, Search, ShieldCheck, Trash2, UserRound, Users } from "lucide-react"

import {
  deleteAdminSiteLogin,
  deleteAdminUser,
  fetchAllTenants,
  fetchDeleteCheck,
  getToken,
  type DeleteCheck,
  loadAdminUsers,
  saveAdminUserMemberships,
  type AdminAccount,
  type AdminMembership,
  type AdminSiteLogin,
  type AdminTenant,
  type AdminUsersResponse,
} from "@/lib/api"
import {
  ASSIGNABLE_ROLES,
  accountLabel,
  accountsFromResponse,
  filterAccounts,
  filterSiteLogins,
  membershipChanges,
  siteLoginsFromResponse,
  type AccountFilter,
} from "@/lib/admin-users"
import { pendingDeletes } from "@/lib/pending-deletes"
import { useAuth } from "@/hooks/use-auth"
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from "@/components/ui/alert-dialog"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Card, CardContent } from "@/components/ui/card"
import { Input } from "@/components/ui/input"
import { NativeSelect } from "@/components/ui/native-select"
import { Sheet, SheetContent, SheetDescription, SheetFooter, SheetHeader, SheetTitle } from "@/components/ui/sheet"
import { Tabs, TabsList, TabsTrigger } from "@/components/ui/tabs"
import { EmptyState, FormField, LoadingState, Notice, Page, PageHeader } from "@/components/page"

type SortDir = "a-z" | "z-a"

type DeleteTarget = { kind: "account"; account: AdminAccount } | { kind: "site_login"; login: AdminSiteLogin }

const accountDeleteId = (sub: string) => `account:${sub}`
const loginDeleteId = (l: AdminSiteLogin) => `login:${l.tenant_slug}/${l.username}`

const FILTERS: { value: AccountFilter; label: string }[] = [
  { value: "all", label: "All" },
  { value: "platform_admins", label: "Platform admins" },
  { value: "orphaned", label: "Orphaned" },
  { value: "site_logins", label: "Site logins" },
]

function AdminUsersPage() {
  const [data, setData] = useState<AdminUsersResponse | null>(null)
  const [tenants, setTenants] = useState<AdminTenant[]>([])
  const [loadError, setLoadError] = useState<string | null>(null)
  const [loading, setLoading] = useState(true)
  const [sortDir, setSortDir] = useState<SortDir>("a-z")
  const [query, setQuery] = useState("")
  const [filter, setFilter] = useState<AccountFilter>("all")
  const [editing, setEditing] = useState<AdminAccount | null>(null)
  const [deleting, setDeleting] = useState<DeleteTarget | null>(null)
  const { userId: mySub } = useAuth()
  // Rows waiting in the Undo window (or being deleted) are hidden at render time, so a reload
  // can't bring them back early and Undo simply shows them again.
  const deleteState = useSyncExternalStore(pendingDeletes.subscribe, pendingDeletes.getSnapshot)
  const hidden = useMemo(
    () => new Set([...deleteState.pending.map((p) => p.id), ...(deleteState.committing ? [deleteState.committing] : [])]),
    [deleteState]
  )

  const [reloadKey, setReloadKey] = useState(0)
  const reload = () => setReloadKey((k) => k + 1)

  useEffect(() => {
    const off = pendingDeletes.onSettled(() => setReloadKey((k) => k + 1))
    return () => {
      off()
    }
  }, [])

  useEffect(() => {
    let cancelled = false
    void (async () => {
      const token = await getToken()
      const [users, allTenants] = await Promise.all([loadAdminUsers(token), fetchAllTenants(token)])
      if (cancelled) return
      if (users.ok) {
        setData(users.data)
        setLoadError(null)
      } else {
        setLoadError(users.error)
      }
      setTenants(allTenants.tenants)
      setLoading(false)
    })()
    return () => {
      cancelled = true
    }
  }, [reloadKey])

  const accounts = useMemo(
    () => accountsFromResponse(data).filter((a) => !hidden.has(accountDeleteId(a.sub))),
    [data, hidden]
  )
  const siteLogins = useMemo(
    () => siteLoginsFromResponse(data).filter((l) => !hidden.has(loginDeleteId(l))),
    [data, hidden]
  )
  const counts = useMemo(
    () => ({
      all: accounts.length,
      platform_admins: accounts.filter((a) => a.is_superadmin).length,
      orphaned: accounts.filter((a) => a.orphaned).length,
      site_logins: siteLogins.length,
    }),
    [accounts, siteLogins]
  )
  const visibleAccounts = useMemo(
    () => (filter === "site_logins" ? [] : filterAccounts(accounts, query, filter, sortDir)),
    [accounts, query, filter, sortDir]
  )
  const visibleLogins = useMemo(
    () => (filter === "site_logins" ? filterSiteLogins(siteLogins, query, sortDir) : []),
    [siteLogins, query, filter, sortDir]
  )

  const header = (
    <PageHeader
      eyebrow="Platform"
      title="Users"
      description="Every account once, with the tenants it belongs to. Select a user to change their tenants and roles."
    />
  )

  if (loading) {
    return (
      <Page>
        {header}
        <LoadingState label="Loading users…" />
      </Page>
    )
  }

  return (
    <Page>
      {header}

      {loadError && (
        <Notice
          tone="danger"
          title="Couldn't load users"
          action={
            <Button variant="outline" size="sm" onClick={() => reload()}>
              Retry
            </Button>
          }
        >
          {loadError}
        </Notice>
      )}

      <div className="flex flex-col gap-3 lg:flex-row lg:items-center">
        <div className="relative flex-1">
          <Search className="pointer-events-none absolute top-1/2 left-3 size-4 -translate-y-1/2 text-muted-foreground" />
          <Input
            type="search"
            placeholder="Search name, email or tenant"
            aria-label="Search users"
            className="pl-9"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
          />
        </div>
        <div className="flex gap-2">
          {/* Tabs from sm up; a native select on phones so the four filters never wrap or scroll. */}
          <Tabs value={filter} onValueChange={(v) => setFilter(v as AccountFilter)} className="hidden sm:flex">
            <TabsList>
              {FILTERS.map((f) => (
                <TabsTrigger key={f.value} value={f.value}>
                  {f.label} · {counts[f.value]}
                </TabsTrigger>
              ))}
            </TabsList>
          </Tabs>
          <NativeSelect
            className="flex-1 sm:hidden"
            aria-label="Show"
            value={filter}
            onChange={(e) => setFilter(e.target.value as AccountFilter)}
          >
            {FILTERS.map((f) => (
              <option key={f.value} value={f.value}>
                {f.label} ({counts[f.value]})
              </option>
            ))}
          </NativeSelect>
        <Button
          variant="outline"
          onClick={() => setSortDir((d) => (d === "a-z" ? "z-a" : "a-z"))}
          aria-label={`Sort ${sortDir === "a-z" ? "Z to A" : "A to Z"}`}
        >
          <ArrowDownAZ className="size-4" />
          {sortDir === "a-z" ? "A–Z" : "Z–A"}
        </Button>
        </div>
      </div>

      {filter === "site_logins" ? (
        <SiteLoginList logins={visibleLogins} onDelete={(login) => setDeleting({ kind: "site_login", login })} />
      ) : visibleAccounts.length === 0 ? (
        <EmptyState
          icon={Users}
          title={query ? "No matching users" : filter === "orphaned" ? "No orphaned users" : "No users yet"}
          description={query ? "Try a different name, email or tenant." : undefined}
        />
      ) : (
        <Card className="gap-0 py-0">
          <CardContent className="divide-y p-0">
            {visibleAccounts.map((a) => (
              <AccountRow
                key={a.sub}
                account={a}
                onEdit={() => setEditing(a)}
                onDelete={a.sub === mySub ? undefined : () => setDeleting({ kind: "account", account: a })}
              />
            ))}
          </CardContent>
        </Card>
      )}

      <Sheet open={editing !== null} onOpenChange={(open) => !open && setEditing(null)}>
        <SheetContent className="w-full sm:max-w-lg">
          {editing && (
            <EditUserSheet
              key={editing.sub}
              account={editing}
              tenants={tenants}
              onClose={() => setEditing(null)}
              onSaved={() => {
                setEditing(null)
                reload()
              }}
              onDelete={
                editing.sub === mySub
                  ? undefined
                  : () => {
                      setDeleting({ kind: "account", account: editing })
                      setEditing(null)
                    }
              }
            />
          )}
        </SheetContent>
      </Sheet>

      <DeleteUserDialog target={deleting} onClose={() => setDeleting(null)} />
    </Page>
  )
}

function AccountRow({
  account,
  onEdit,
  onDelete,
}: {
  account: AdminAccount
  onEdit: () => void
  onDelete?: () => void
}) {
  const label = accountLabel(account)
  return (
    <div className="flex items-center hover:bg-muted/50">
      <button
        type="button"
        onClick={onEdit}
        className="flex min-w-0 flex-1 flex-wrap items-center gap-x-4 gap-y-2 py-3 pl-4 text-left focus-visible:bg-muted/50 focus-visible:outline-none"
        aria-label={`Edit ${label}`}
      >
      <div className="min-w-0 flex-1 basis-56">
        <p className="flex items-center gap-2 truncate text-sm font-medium">
          {label}
          {account.is_superadmin && (
            <Badge tone="danger" mono>
              <ShieldCheck aria-hidden />
              superadmin
            </Badge>
          )}
        </p>
        {account.email && account.email !== label && (
          <p className="truncate text-xs text-muted-foreground">{account.email}</p>
        )}
      </div>
      <div className="flex flex-wrap items-center gap-1.5">
        {account.memberships.length === 0 ? (
          account.orphaned ? (
            <Badge tone="warning">No tenant</Badge>
          ) : (
            <span className="text-xs text-muted-foreground">Platform only</span>
          )
        ) : (
          account.memberships.map((m) => (
            <Badge key={m.tenant_slug} tone={m.tenant_exists === false ? "danger" : "neutral"}>
              <span className="font-mono">{m.tenant_slug}</span>
              <span className="text-foreground/70">· {m.role}</span>
            </Badge>
          ))
        )}
      </div>
        <Pencil className="ml-auto size-4 shrink-0 text-muted-foreground" aria-hidden />
      </button>
      <div className="flex w-12 shrink-0 justify-center">
        {onDelete && (
          <Button variant="ghost" size="icon" aria-label={`Delete ${label}`} onClick={onDelete}>
            <Trash2 className="size-4" />
          </Button>
        )}
      </div>
    </div>
  )
}

function SiteLoginList({ logins, onDelete }: { logins: AdminSiteLogin[]; onDelete: (l: AdminSiteLogin) => void }) {
  if (logins.length === 0) {
    return <EmptyState icon={KeyRound} title="No site logins" />
  }
  return (
    <Card className="gap-0 py-0">
      <CardContent className="divide-y p-0">
        <p className="px-4 py-3 text-xs text-muted-foreground">
          Site logins are usernames that belong to one tenant. Edit them from that tenant&rsquo;s Users page; delete
          them here or there.
        </p>
        {logins.map((l) => (
          <div key={`${l.tenant_slug}/${l.username}`} className="flex flex-wrap items-center gap-x-4 gap-y-2 px-4 py-3">
            <div className="min-w-0 flex-1 basis-56">
              <p className="truncate text-sm font-medium">{l.display_name || l.username}</p>
              <p className="truncate font-mono text-xs text-muted-foreground">{l.username}</p>
            </div>
            <Badge>
              <span className="font-mono">{l.tenant_slug}</span>
              <span className="text-foreground/70">· {l.role}</span>
            </Badge>
            <Button variant="ghost" size="sm" asChild>
              <Link to={`/admin/tenants/${l.tenant_slug}`}>Administer</Link>
            </Button>
            <Button
              variant="ghost"
              size="icon"
              aria-label={`Delete ${l.display_name || l.username} (${l.tenant_slug})`}
              onClick={() => onDelete(l)}
            >
              <Trash2 className="size-4" />
            </Button>
          </div>
        ))}
      </CardContent>
    </Card>
  )
}

function EditUserSheet({
  account,
  tenants,
  onClose,
  onSaved,
  onDelete,
}: {
  account: AdminAccount
  tenants: AdminTenant[]
  onClose: () => void
  onSaved: () => void
  onDelete?: () => void
}) {
  const [name, setName] = useState(account.name)
  const [draft, setDraft] = useState<AdminMembership[]>(account.memberships)
  const [addSlug, setAddSlug] = useState("")
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [guardMessage, setGuardMessage] = useState<string | null>(null)

  const tenantName = useMemo(() => new Map(tenants.map((t) => [t.slug, t.name])), [tenants])
  const assigned = new Set(draft.map((m) => m.tenant_slug))
  const addable = tenants.filter((t) => !assigned.has(t.slug)).sort((a, b) => a.slug.localeCompare(b.slug))
  const changes = membershipChanges(account.memberships, draft, account.name, name)
  const hasNoMembershipsAfter = draft.length === 0

  function setRole(slug: string, role: string) {
    setDraft((d) => d.map((m) => (m.tenant_slug === slug ? { ...m, role } : m)))
  }
  function remove(slug: string) {
    setDraft((d) => d.filter((m) => m.tenant_slug !== slug))
  }
  function add() {
    if (!addSlug) return
    setDraft((d) => [...d, { tenant_slug: addSlug, tenant_name: tenantName.get(addSlug) ?? addSlug, role: "member" }])
    setAddSlug("")
  }

  async function save(allowNoAdmin = false) {
    if (!changes) return
    setSaving(true)
    setError(null)
    const token = await getToken()
    const r = await saveAdminUserMemberships(token, account.sub, { ...changes, ...(allowNoAdmin ? { allow_no_admin: true } : {}) })
    setSaving(false)
    if (r.ok) {
      setGuardMessage(null)
      onSaved()
    } else if (r.code === "admin_guard" && !allowNoAdmin) {
      setGuardMessage(r.error)
    } else {
      setGuardMessage(null)
      setError(r.error)
    }
  }

  return (
    <>
      <SheetHeader>
        <SheetTitle className="flex items-center gap-2">
          <UserRound className="size-4" aria-hidden />
          {accountLabel(account)}
        </SheetTitle>
        <SheetDescription>
          {account.email}
          {account.is_superadmin && " · Platform admin (superadmin group)"}
        </SheetDescription>
        <p className="font-mono text-[0.6875rem] break-all text-muted-foreground">{account.sub}</p>
      </SheetHeader>

      <div className="flex-1 space-y-6 overflow-y-auto py-1">
        <FormField
          label="Display name"
          htmlFor="edit-user-name"
          hint={
            hasNoMembershipsAfter
              ? "The display name is stored on tenant memberships. Add a tenant to set it."
              : "Shown in every tenant this user belongs to. Their sign-in email does not change."
          }
        >
          <Input
            id="edit-user-name"
            value={name}
            maxLength={200}
            disabled={hasNoMembershipsAfter}
            onChange={(e) => setName(e.target.value)}
          />
        </FormField>

        <section className="space-y-3">
          <div>
            <h3 className="text-sm font-medium">Tenants</h3>
            <p className="text-xs text-muted-foreground">
              A user can belong to any number of tenants, with a separate role in each.
            </p>
          </div>

          {draft.length === 0 ? (
            <p className="rounded-md border border-dashed px-3 py-4 text-center text-sm text-muted-foreground">
              Not in any tenant.
            </p>
          ) : (
            <ul className="divide-y rounded-md border">
              {draft.map((m) => {
                const legacy = !(ASSIGNABLE_ROLES as readonly string[]).includes(m.role)
                return (
                  <li key={m.tenant_slug} className="flex items-center gap-2 px-3 py-2">
                    <div className="min-w-0 flex-1">
                      <p className="truncate font-mono text-sm">{m.tenant_slug}</p>
                      <p className="truncate text-xs text-muted-foreground">
                        {m.tenant_exists === false ? "Tenant no longer exists" : (tenantName.get(m.tenant_slug) ?? m.tenant_name)}
                      </p>
                    </div>
                    <NativeSelect
                      className="w-32"
                      aria-label={`Role in ${m.tenant_slug}`}
                      value={m.role}
                      onChange={(e) => setRole(m.tenant_slug, e.target.value)}
                    >
                      {legacy && <option value={m.role}>{m.role}</option>}
                      {ASSIGNABLE_ROLES.map((r) => (
                        <option key={r} value={r}>
                          {r}
                        </option>
                      ))}
                    </NativeSelect>
                    <Button
                      variant="ghost"
                      size="icon"
                      aria-label={`Remove from ${m.tenant_slug}`}
                      onClick={() => remove(m.tenant_slug)}
                    >
                      <Trash2 className="size-4" />
                    </Button>
                  </li>
                )
              })}
            </ul>
          )}

          <div className="flex items-end gap-2">
            <FormField label="Add to tenant" htmlFor="edit-user-add" className="flex-1">
              <NativeSelect id="edit-user-add" value={addSlug} onChange={(e) => setAddSlug(e.target.value)}>
                <option value="">{addable.length ? "Choose a tenant…" : "Already in every tenant"}</option>
                {addable.map((t) => (
                  <option key={t.slug} value={t.slug}>
                    {t.slug}
                    {t.name && t.name !== t.slug ? ` — ${t.name}` : ""}
                  </option>
                ))}
              </NativeSelect>
            </FormField>
            <Button variant="outline" onClick={add} disabled={!addSlug}>
              <Plus className="size-4" />
              Add
            </Button>
          </div>
        </section>

        {guardMessage && (
          <Notice
            tone="warning"
            title="This leaves a tenant without an admin"
            action={
              <Button size="sm" variant="outline" disabled={saving} onClick={() => void save(true)}>
                Save anyway
              </Button>
            }
          >
            {guardMessage}
          </Notice>
        )}
        {error && <Notice tone="danger" title="Couldn't save">{error}</Notice>}

        {onDelete && (
          <section className="space-y-2 rounded-md border border-danger/30 p-3">
            <h3 className="text-sm font-medium">Delete user</h3>
            <p className="text-xs text-muted-foreground">
              Removes their sign-in and every tenant membership. You get one minute to undo.
            </p>
            <Button variant="outline" size="sm" className="text-danger" onClick={onDelete}>
              <Trash2 className="size-4" />
              Delete user…
            </Button>
          </section>
        )}
      </div>

      <SheetFooter>
        <Button variant="outline" onClick={onClose} disabled={saving}>
          Cancel
        </Button>
        <Button onClick={() => void save()} disabled={!changes || saving}>
          {saving ? "Saving…" : "Save changes"}
        </Button>
      </SheetFooter>
    </>
  )
}


function DeleteUserDialog({ target, onClose }: { target: DeleteTarget | null; onClose: () => void }) {
  return (
    <AlertDialog open={target !== null} onOpenChange={(open) => !open && onClose()}>
      <AlertDialogContent>
        {target?.kind === "account" && (
          <DeleteAccountBody key={target.account.sub} account={target.account} onClose={onClose} />
        )}
        {target?.kind === "site_login" && <DeleteSiteLoginBody login={target.login} onClose={onClose} />}
      </AlertDialogContent>
    </AlertDialog>
  )
}

function DeleteAccountBody({ account, onClose }: { account: AdminAccount; onClose: () => void }) {
  const label = accountLabel(account)
  const [check, setCheck] = useState<DeleteCheck | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [allowNoAdmin, setAllowNoAdmin] = useState(false)
  const [confirmAdmin, setConfirmAdmin] = useState(false)

  useEffect(() => {
    let cancelled = false
    void (async () => {
      const r = await fetchDeleteCheck(await getToken(), account.sub)
      if (cancelled) return
      if (r.ok) setCheck(r.data)
      else setError(r.error)
    })()
    return () => {
      cancelled = true
    }
  }, [account.sub])

  const needsGuard = (check?.violations.length ?? 0) > 0
  const ready =
    check !== null && !check.is_self && (!needsGuard || allowNoAdmin) && (!check.is_superadmin || confirmAdmin)

  function confirm() {
    if (!check) return
    const flags = { allowNoAdmin: needsGuard && allowNoAdmin, confirmSuperadmin: check.is_superadmin && confirmAdmin }
    pendingDeletes.schedule({
      id: accountDeleteId(account.sub),
      label,
      // The token is fetched when the timer fires, not now: it may have refreshed in the meantime.
      commit: async () => deleteAdminUser(await getToken(), account.sub, flags),
    })
    onClose()
  }

  return (
    <>
      <AlertDialogHeader>
        <AlertDialogTitle>Delete {label}?</AlertDialogTitle>
        <AlertDialogDescription>
          This removes their sign-in and all tenant memberships. The delete happens one minute after you confirm, and
          you can undo it until then. The same email could sign up again later, as a new account with no access.
        </AlertDialogDescription>
      </AlertDialogHeader>

      {error && (
        <Notice tone="danger" title="Couldn't check this user">
          {error}
        </Notice>
      )}
      {!check && !error && <LoadingState rows={1} label="Checking…" />}
      {check && (
        <div className="space-y-3 text-sm">
          {check.is_self && <Notice tone="danger">You can&rsquo;t delete your own account.</Notice>}
          <p>
            {check.memberships.length === 0
              ? "Not a member of any tenant."
              : `Removed from: ${check.memberships.map((m) => `${m.tenant_slug} (${m.role})`).join(", ")}`}
          </p>
          {!check.cognito_exists && (
            <p className="text-muted-foreground">
              Their sign-in is already gone; only leftover memberships are removed.
            </p>
          )}
          {needsGuard && (
            <label className="flex items-start gap-2 rounded-md border border-warning/40 p-3">
              <input
                type="checkbox"
                className="mt-0.5"
                checked={allowNoAdmin}
                onChange={(e) => setAllowNoAdmin(e.target.checked)}
              />
              <span>
                Leave these tenants without an admin or owner:{" "}
                {check.violations
                  .map((v) => `${v.tenant_slug} (${v.reason === "owner" ? "owner" : "only admin"})`)
                  .join(", ")}
              </span>
            </label>
          )}
          {check.is_superadmin && (
            <label className="flex items-start gap-2 rounded-md border border-danger/40 p-3">
              <input
                type="checkbox"
                className="mt-0.5"
                checked={confirmAdmin}
                onChange={(e) => setConfirmAdmin(e.target.checked)}
              />
              <span>I understand this deletes a platform admin. Restoring superadmin needs the AWS console.</span>
            </label>
          )}
        </div>
      )}

      <AlertDialogFooter>
        <AlertDialogCancel>Cancel</AlertDialogCancel>
        <AlertDialogAction
          disabled={!ready}
          className="bg-danger text-white hover:bg-danger/90"
          onClick={(e) => {
            e.preventDefault()
            confirm()
          }}
        >
          Delete in 1 minute
        </AlertDialogAction>
      </AlertDialogFooter>
    </>
  )
}

function DeleteSiteLoginBody({ login, onClose }: { login: AdminSiteLogin; onClose: () => void }) {
  const label = `${login.display_name || login.username} (${login.tenant_slug})`
  function confirm() {
    pendingDeletes.schedule({
      id: loginDeleteId(login),
      label,
      commit: async () => deleteAdminSiteLogin(await getToken(), login.tenant_slug, login.username),
    })
    onClose()
  }
  return (
    <>
      <AlertDialogHeader>
        <AlertDialogTitle>Delete site login {login.username}?</AlertDialogTitle>
        <AlertDialogDescription>
          Removes the login <span className="font-mono">{login.username}</span> from {login.tenant_slug}, with its
          permissions. The delete happens one minute after you confirm, and you can undo it until then.
        </AlertDialogDescription>
      </AlertDialogHeader>
      <AlertDialogFooter>
        <AlertDialogCancel>Cancel</AlertDialogCancel>
        <AlertDialogAction
          className="bg-danger text-white hover:bg-danger/90"
          onClick={(e) => {
            e.preventDefault()
            confirm()
          }}
        >
          Delete in 1 minute
        </AlertDialogAction>
      </AlertDialogFooter>
    </>
  )
}

export { AdminUsersPage, EditUserSheet }
