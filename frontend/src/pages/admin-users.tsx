"use client"

import { useEffect, useMemo, useState } from "react"
import { Link } from "react-router-dom"
import { ArrowDownAZ, KeyRound, Pencil, Plus, Search, ShieldCheck, Trash2, UserRound, Users } from "lucide-react"

import {
  fetchAllTenants,
  getToken,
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
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Card, CardContent } from "@/components/ui/card"
import { Input } from "@/components/ui/input"
import { NativeSelect } from "@/components/ui/native-select"
import { Sheet, SheetContent, SheetDescription, SheetFooter, SheetHeader, SheetTitle } from "@/components/ui/sheet"
import { Tabs, TabsList, TabsTrigger } from "@/components/ui/tabs"
import { EmptyState, FormField, LoadingState, Notice, Page, PageHeader } from "@/components/page"

type SortDir = "a-z" | "z-a"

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

  const [reloadKey, setReloadKey] = useState(0)
  const reload = () => setReloadKey((k) => k + 1)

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

  const accounts = useMemo(() => accountsFromResponse(data), [data])
  const siteLogins = useMemo(() => siteLoginsFromResponse(data), [data])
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
        <SiteLoginList logins={visibleLogins} />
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
              <AccountRow key={a.sub} account={a} onEdit={() => setEditing(a)} />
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
            />
          )}
        </SheetContent>
      </Sheet>
    </Page>
  )
}

function AccountRow({ account, onEdit }: { account: AdminAccount; onEdit: () => void }) {
  const label = accountLabel(account)
  return (
    <button
      type="button"
      onClick={onEdit}
      className="flex w-full flex-wrap items-center gap-x-4 gap-y-2 px-4 py-3 text-left hover:bg-muted/50 focus-visible:bg-muted/50 focus-visible:outline-none"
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
  )
}

function SiteLoginList({ logins }: { logins: AdminSiteLogin[] }) {
  if (logins.length === 0) {
    return <EmptyState icon={KeyRound} title="No site logins" />
  }
  return (
    <Card className="gap-0 py-0">
      <CardContent className="divide-y p-0">
        <p className="px-4 py-3 text-xs text-muted-foreground">
          Site logins are usernames that belong to one tenant. Manage them from that tenant&rsquo;s Users page.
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
}: {
  account: AdminAccount
  tenants: AdminTenant[]
  onClose: () => void
  onSaved: () => void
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

export { AdminUsersPage, EditUserSheet }
