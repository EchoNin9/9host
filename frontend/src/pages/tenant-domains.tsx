import { useState } from "react"
import { Globe, GlobeLock, Loader2, MoreHorizontal, Plus, Settings2, ShieldCheck, Trash2 } from "lucide-react"
import { Card } from "@/components/ui/card"
import { NativeSelect } from "@/components/ui/native-select"
import { ConfirmDialog } from "@/components/confirm-dialog"
import { ModuleLocked } from "@/components/module-locked"
import { EmptyState, FormField, LoadingState, Notice } from "@/components/page"
import { DomainStatusBadge } from "@/components/status-badges"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { Switch } from "@/components/ui/switch"
import {
  Sheet,
  SheetContent,
  SheetHeader,
  SheetTitle,
  SheetFooter,
  SheetDescription,
} from "@/components/ui/sheet"
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu"
import { FeatureGate } from "@/components/feature-gate"
import { DomainSetupGuideDialog } from "@/components/domain-setup-guide"
import { useTenantRole } from "@/hooks/use-tenant-role"
import { useDomains } from "@/hooks/use-domains"
import { useSites } from "@/hooks/use-sites"
import { isDomainPending, type CreateDomainBody, type Domain } from "@/lib/api"
import { TenantPage, TenantPageHeader } from "@/components/tenant-page"

function DomainForm({
  onSubmit,
  onClose,
  sites,
}: {
  onSubmit: (body: CreateDomainBody) => Promise<Domain>
  onClose: () => void
  sites: { id: string; name: string }[]
}) {
  const [domain, setDomain] = useState("")
  const [siteId, setSiteId] = useState("")
  const [wantWww, setWantWww] = useState(false)
  // JIN-272: www.<apex> is stored as the apex with www on (the API forces it), so show it that way.
  const typed = domain.trim().toLowerCase()
  const typedWww = typed.startsWith("www.")
  const apex = typedWww ? typed.slice("www.".length) : typed
  const includeWww = typedWww || wantWww
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!apex || !siteId) return
    setSaving(true)
    setError(null)
    try {
      await onSubmit({ domain: apex, site_id: siteId, include_www: includeWww })
      onClose()
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to add domain. Check format (e.g. example.com) or try again.")
    } finally {
      setSaving(false)
    }
  }

  return (
    <form onSubmit={handleSubmit} className="flex flex-col gap-5">
      <FormField label="Domain" htmlFor="domain" hint="The domain to serve, such as example.com or shop.example.com.">
        <Input
          id="domain"
          type="text"
          inputMode="url"
          autoCapitalize="none"
          spellCheck={false}
          value={domain}
          onChange={(e) => setDomain(e.target.value)}
          placeholder="example.com"
          className="font-mono"
          required
          autoFocus
        />
      </FormField>
      <FormField label="Serves site" htmlFor="site">
        <NativeSelect id="site" value={siteId} onChange={(e) => setSiteId(e.target.value)} required>
          <option value="">Select a site</option>
          {sites.map((s) => (
            <option key={s.id} value={s.id}>
              {s.name}
            </option>
          ))}
        </NativeSelect>
      </FormField>
      <div className="space-y-1.5">
        <div className="flex items-center gap-3">
          <Switch
            id="include-www"
            checked={includeWww}
            onCheckedChange={setWantWww}
            disabled={typedWww}
            aria-describedby="include-www-hint"
          />
          <Label htmlFor="include-www" className="peer-disabled:cursor-default peer-disabled:opacity-100">
            <span>
              Also set up <span className="font-mono">www.{apex || "example.com"}</span>
            </span>
          </Label>
        </div>
        <p id="include-www-hint" className="text-xs text-muted-foreground">
          {typedWww
            ? "You typed a www address, so we add the domain with its www."
            : "www uses a second hostname. Without it, www." + (apex || "example.com") +
              " won't load, so don't point a www CNAME at proxy.echonin9.com. You can add www later."}
        </p>
      </div>
      {error && <Notice tone="danger">{error}</Notice>}
      <SheetFooter>
        <Button type="button" variant="outline" onClick={onClose}>
          Cancel
        </Button>
        <Button type="submit" disabled={saving}>
          {saving ? "Adding…" : "Add domain"}
        </Button>
      </SheetFooter>
    </form>
  )
}

function DomainsContent() {
  const { canEdit } = useTenantRole()
  const { domains, loading, error, add, remove, activate, addWww, polling } = useDomains()
  const { sites } = useSites()
  const [sheetOpen, setSheetOpen] = useState(false)
  const [setupDomain, setSetupDomain] = useState<Domain | null>(null)
  const [activating, setActivating] = useState<string | null>(null)
  const [addingWww, setAddingWww] = useState<string | null>(null)
  const [activateError, setActivateError] = useState<string | null>(null)
  const [deleteTarget, setDeleteTarget] = useState<Domain | null>(null)

  const handleSubmit = async (body: CreateDomainBody) => {
    const result = await add(body)
    if (result) {
      setSheetOpen(false)
      setSetupDomain(result)
    }
    return result
  }


  const handleActivate = async (d: Domain) => {
    setActivating(d.domain)
    setActivateError(null)
    try {
      const result = await activate(d.domain)
      setSetupDomain({
        ...result.domain,
        validation_records: result.validation_records ?? result.domain.validation_records,
      })
    } catch (e) {
      setActivateError(
        e instanceof Error ? e.message : "Status check failed. Check DNS records and try again."
      )
    } finally {
      setActivating(null)
    }
  }

  const handleAddWww = async (d: Domain) => {
    setAddingWww(d.domain)
    setActivateError(null)
    try {
      setSetupDomain(await addWww(d.domain))  // show the new www CNAME to add
    } catch (e) {
      setActivateError(e instanceof Error ? e.message : `Could not add www.${d.domain}. Try again.`)
    } finally {
      setAddingWww(null)
    }
  }

  const handleSheetClose = () => {
    setSheetOpen(false)
  }

  const canActivate = isDomainPending

  const header = (
    <TenantPageHeader
      title="Domains"
      description={
        <>
          Serve a site from your own domain, with or without its www. Prove ownership with a TXT record, then
          point the domain at{" "}
          <span className="font-mono text-foreground">proxy.echonin9.com</span>.
        </>
      }
      actions={
        <>
          {polling && (
            <span className="inline-flex items-center gap-1.5 text-xs text-muted-foreground" role="status">
              <Loader2 className="size-3 animate-spin" aria-hidden />
              Checking status…
            </span>
          )}
          {canEdit && (
            <Button
              onClick={() => setSheetOpen(true)}
              disabled={sites.length === 0}
              title={sites.length === 0 ? "Create a site first" : undefined}
            >
              <Plus className="size-4" />
              Add domain
            </Button>
          )}
        </>
      }
    />
  )

  return (
    <>
      {header}

      {activateError && <Notice tone="danger">{activateError}</Notice>}

      {setupDomain && (
        <DomainSetupGuideDialog
          domain={setupDomain}
          open={!!setupDomain}
          onOpenChange={(open) => !open && setSetupDomain(null)}
        />
      )}

      <Sheet open={sheetOpen} onOpenChange={(open) => setSheetOpen(open)}>
        <SheetContent>
          <SheetHeader>
            <SheetTitle>Add custom domain</SheetTitle>
            <SheetDescription>Next, we show the DNS records to add at your registrar.</SheetDescription>
          </SheetHeader>
          <DomainForm onSubmit={handleSubmit} onClose={handleSheetClose} sites={sites} />
        </SheetContent>
      </Sheet>

      <ConfirmDialog
        open={!!deleteTarget}
        onOpenChange={(open) => !open && setDeleteTarget(null)}
        title={`Remove ${deleteTarget?.domain ?? "domain"}?`}
        description={
          (deleteTarget?.www_domain
            ? "The domain and its www stop serving your site. "
            : "The domain stops serving your site. ") +
          "Also delete its ALIAS/CNAME and _9host-verify TXT records at your DNS provider. Adding it again later needs a new TXT record."
        }
        confirmLabel="Remove domain"
        pendingLabel="Removing…"
        onConfirm={async () => {
          if (deleteTarget) await remove(deleteTarget.domain)
        }}
      />

      {loading ? (
        <LoadingState label="Loading domains…" rows={2} />
      ) : error ? (
        <Notice tone="danger">{error}</Notice>
      ) : domains.length === 0 ? (
        <EmptyState
          icon={GlobeLock}
          title="No custom domains yet"
          description={
            sites.length === 0
              ? "Create a site first, then point your domain at it."
              : "Add a domain you own and point it at one of your sites."
          }
          action={
            canEdit &&
            sites.length > 0 && (
              <Button variant="outline" onClick={() => setSheetOpen(true)}>
                <Plus className="size-4" />
                Add domain
              </Button>
            )
          }
        />
      ) : (
        <Card className="gap-0 py-0">
          <ul className="divide-y">
            {domains.map((d) => (
              <li key={d.domain} className="flex flex-wrap items-center gap-x-4 gap-y-2 px-5 py-4">
                <div className="min-w-0 flex-1">
                  <p className="truncate font-mono text-sm font-medium">{d.domain}</p>
                  {d.www_domain && (
                    <p className="truncate font-mono text-xs text-muted-foreground">
                      + {d.www_domain}{d.status === "ACTIVE" && d.www_status !== "ACTIVE" ? " (pending)" : ""}
                    </p>
                  )}
                  <p className="truncate text-xs text-muted-foreground">
                    Serves {sites.find((s) => s.id === d.site_id)?.name ?? d.site_id}
                  </p>
                </div>
                <DomainStatusBadge status={d.status} />
                {/* Wraps at 320 instead of pushing the page sideways. */}
                <div className="flex flex-wrap items-center gap-1 pointer-coarse:gap-x-2.5 pointer-coarse:gap-y-3.5">
                  {canEdit && canActivate(d) && (
                    <Button
                      variant="outline"
                      size="sm"
                      onClick={() => handleActivate(d)}
                      disabled={activating === d.domain}
                    >
                      {activating === d.domain ? (
                        <Loader2 className="size-4 animate-spin" aria-hidden />
                      ) : (
                        <ShieldCheck className="size-4" aria-hidden />
                      )}
                      {activating === d.domain ? "Checking…" : "Check status"}
                    </Button>
                  )}
                  <Button variant="ghost" size="sm" onClick={() => setSetupDomain(d)}>
                    <Settings2 className="size-4" />
                    DNS records
                  </Button>
                  {canEdit && (
                    <DropdownMenu>
                      <DropdownMenuTrigger asChild>
                        <Button variant="ghost" size="icon-sm">
                          <MoreHorizontal className="size-4" />
                          <span className="sr-only">More actions for {d.domain}</span>
                        </Button>
                      </DropdownMenuTrigger>
                      <DropdownMenuContent align="end">
                        {!d.www_domain && (
                          <DropdownMenuItem onSelect={() => void handleAddWww(d)} disabled={addingWww === d.domain}>
                            <Globe className="size-4" />
                            {addingWww === d.domain ? "Adding www…" : `Add www.${d.domain}`}
                          </DropdownMenuItem>
                        )}
                        <DropdownMenuItem variant="destructive" onSelect={() => setDeleteTarget(d)}>
                          <Trash2 className="size-4" />
                          Remove domain
                        </DropdownMenuItem>
                      </DropdownMenuContent>
                    </DropdownMenu>
                  )}
                </div>
              </li>
            ))}
          </ul>
        </Card>
      )}
    </>
  )
}

function DomainsLocked() {
  return (
    <>
      <TenantPageHeader title="Domains" description="Serve a site from your own domain." />
      <ModuleLocked feature="custom_domains" />
    </>
  )
}

/**
 * Access follows the tenant API (JIN-168): resolved_features.custom_domains, else tier_defaults,
 * else the client tier table. While billing is off the server grants custom domains to every tier.
 */
function TenantDomains() {
  return (
    <TenantPage>
      <FeatureGate feature="custom_domains" fallback={<DomainsLocked />}>
        <DomainsContent />
      </FeatureGate>
    </TenantPage>
  )
}

export { TenantDomains }
