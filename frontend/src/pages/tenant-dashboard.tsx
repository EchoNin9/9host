import { Fragment } from "react"
import { Link } from "react-router-dom"
import { ArrowUpRight, Check, Globe, Plus } from "lucide-react"

import { Button } from "@/components/ui/button"
import { Skeleton } from "@/components/ui/skeleton"
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card"
import { EmptyState, LoadingState } from "@/components/page"
import { TenantPage, TenantPageHeader } from "@/components/tenant-page"
import { SiteStatusBadge, TierBadge } from "@/components/status-badges"
import { siteLiveUrl } from "@/lib/site-format"
import { planUsageParts } from "@/lib/plan-usage"
import { isDomainPending, type Site } from "@/lib/api"
import { useTenant } from "@/hooks/use-tenant"
import { useTenants } from "@/hooks/use-tenants"
import { useTenantRole } from "@/hooks/use-tenant-role"
import { useSites } from "@/hooks/use-sites"
import { useDomains } from "@/hooks/use-domains"
import { useTenantMetadata } from "@/hooks/use-tenant-metadata"
import { cn } from "@/lib/utils"

function Stat({ label, value, detail, to, loading, className }: {
  label: string
  value: number | string
  detail?: React.ReactNode
  to?: string
  /** Value not known yet: a skeleton instead of a placeholder value (T-58). */
  loading?: boolean
  className?: string
}) {
  const body = (
    <>
      <p className="eyebrow">{label}</p>
      {loading ? (
        <p role="status" className="mt-2 flex h-9 items-center">
          <Skeleton aria-hidden className="h-7 w-16" />
          <span className="sr-only">Loading {label.toLowerCase()}</span>
        </p>
      ) : (
        <p className="tabular mt-2 text-3xl font-light tracking-tight text-foreground">{value}</p>
      )}
      {detail && !loading && <p className="mt-1 text-xs text-muted-foreground">{detail}</p>}
    </>
  )
  return to ? (
    <Link
      to={to}
      className={cn(
        "rounded-lg border bg-card p-4 shadow-card transition-colors hover:border-input hover:bg-accent/40",
        className
      )}
    >
      {body}
    </Link>
  ) : (
    <div className={cn("rounded-lg border bg-card p-4 shadow-card", className)}>{body}</div>
  )
}

/**
 * JIN-265: "2 of 10 sites · 1 of 10 domains · 120 MB of 1 GB", from `GET /api/tenant` only
 * (server counts + server caps). Hidden when the API sends no `limits`/`usage`.
 */
function PlanUsage({ to, loading, parts }: { to: string; loading: boolean; parts: string[] | null }) {
  if (!loading && !parts) return null
  return (
    <Link
      to={to}
      className="flex flex-wrap items-baseline gap-x-4 gap-y-1 rounded-lg border bg-card px-4 py-3 shadow-card transition-colors hover:border-input hover:bg-accent/40"
    >
      <p className="eyebrow">Plan usage</p>
      {loading ? (
        <p role="status" className="flex h-5 items-center">
          <Skeleton aria-hidden className="h-4 w-48" />
          <span className="sr-only">Loading plan usage</span>
        </p>
      ) : (
        <p className="tabular min-w-0 text-sm text-foreground">
          {/* Each part stays on one line; the line may wrap only at the separators. */}
          {parts!.map((part, i) => (
            <Fragment key={i}>
              {i > 0 && <span className="text-muted-foreground"> · </span>}
              <span className="whitespace-nowrap">{part}</span>
            </Fragment>
          ))}
        </p>
      )}
    </Link>
  )
}

/** Newest activity first: `updated_at`, falling back to `created_at`. */
const activityKey = (s: Pick<Site, "updated_at" | "created_at">) => s.updated_at || s.created_at || ""

/** The card's call to action, styled like a link inside the single card-wide <Link>; the "·" stays with it when the line wraps. */
function Cta({ children }: { children: React.ReactNode }) {
  return (
    <>
      {" "}
      <span className="whitespace-nowrap">
        · <span className="font-medium text-primary">{children}</span>
      </span>
    </>
  )
}

function Step({ done, title, children }: { done: boolean; title: string; children?: React.ReactNode }) {
  return (
    <li className="flex gap-3">
      <span
        className={cn(
          "mt-0.5 flex size-5 shrink-0 items-center justify-center rounded-full border text-[0.6875rem]",
          done ? "border-success bg-success text-background" : "border-input bg-card"
        )}
        aria-hidden
      >
        {done && <Check className="size-3" strokeWidth={3} />}
      </span>
      <div className="min-w-0 text-sm">
        <p className={cn("font-medium", done && "text-muted-foreground line-through decoration-muted-foreground/40")}>
          {title}
          <span className="sr-only">{done ? " (done)" : " (to do)"}</span>
        </p>
        {!done && children && <div className="mt-0.5 text-muted-foreground">{children}</div>}
      </div>
    </li>
  )
}

function TenantDashboard() {
  const { tenantSlug, tenantBasePath } = useTenant()
  const base = tenantBasePath || `/${tenantSlug}`
  const { tenants } = useTenants()
  const { tenant, loading: tenantLoading } = useTenantMetadata()
  const { canEdit } = useTenantRole()
  const { sites, loading: sitesLoading } = useSites()
  const { domains, loading: domainsLoading, error: domainsError } = useDomains()

  const name = tenant?.name || tenants.find((t) => t.slug === tenantSlug)?.name || tenantSlug
  const live = sites.filter((s) => s.status === "published")
  const drafts = sites.filter((s) => s.status !== "published")
  const pendingDomains = domains.filter(isDomainPending).length
  const showDrafts = !sitesLoading && drafts.length > 0
  const hasTemplate = sites.some((s) => !!s.template_id)
  const showChecklist = !sitesLoading && live.length === 0

  return (
    <TenantPage>
      <TenantPageHeader
        title={name}
        meta={<TierBadge tier={tenant?.tier} loading={tenantLoading} />}
        description={
          <>
            Default address <span className="font-mono text-foreground">{tenantSlug}.echo9.net</span>
          </>
        }
        actions={
          canEdit && (
            <Button asChild>
              <Link to={`${base}/sites?new=1`}>
                <Plus className="size-4" />
                New site
              </Link>
            </Button>
          )
        }
      />

      <div className={cn("grid grid-cols-2 gap-3", showDrafts && "sm:grid-cols-3")}>
        <Stat
          label="Sites"
          value={sites.length}
          loading={sitesLoading}
          detail={`${live.length} live`}
          to={`${base}/sites`}
        />
        {showDrafts && (
          <Stat
            label="Drafts"
            value={drafts.length}
            detail={
              <>
                {drafts.length === 1 ? "1 draft" : `${drafts.length} drafts`} not yet published
                {canEdit && <Cta>Publish →</Cta>}
              </>
            }
            to={canEdit && drafts.length === 1 ? `${base}/sites/${drafts[0].id}/edit` : `${base}/sites`}
          />
        )}
        <Stat
          label="Custom domains"
          className={cn(showDrafts && "max-sm:col-span-2")}
          value={domainsError ? "—" : domains.length}
          loading={domainsLoading}
          detail={
            domainsError ? (
              "Couldn't load domains"
            ) : pendingDomains > 0 ? (
              <>
                {pendingDomains} pending validation
                <Cta>Check status →</Cta>
              </>
            ) : domains.length === 0 ? (
              <>
                none connected
                {canEdit && <Cta>Connect one →</Cta>}
              </>
            ) : (
              `${domains.length - pendingDomains} active`
            )
          }
          to={`${base}/domains`}
        />
      </div>

      <PlanUsage to={`${base}/modules`} loading={tenantLoading} parts={planUsageParts(tenant)} />

      <div className={cn("grid gap-6", showChecklist && "lg:grid-cols-[1fr_20rem]")}>
        <Card className="gap-0 py-0">
          <CardHeader className="flex flex-row items-center justify-between border-b py-4">
            <div>
              <CardTitle>Sites</CardTitle>
              <CardDescription>Recently changed or published first.</CardDescription>
            </div>
            <Button asChild variant="ghost" size="sm">
              <Link to={`${base}/sites`}>
                View all
                <ArrowUpRight className="size-4" />
              </Link>
            </Button>
          </CardHeader>
          <CardContent className="px-0">
            {sitesLoading ? (
              <LoadingState className="p-5" rows={2} label="Loading sites…" />
            ) : sites.length === 0 ? (
              <EmptyState
                className="m-5"
                icon={Globe}
                title="No sites yet"
                description="Create a site from a template, add pages, then publish it to the web."
                action={
                  canEdit && (
                    <Button asChild size="sm" variant="outline">
                      <Link to={`${base}/sites?new=1`}>Create a site</Link>
                    </Button>
                  )
                }
              />
            ) : (
              <ul className="divide-y">
                {[...sites]
                  .sort((a, b) => activityKey(b).localeCompare(activityKey(a)))
                  .slice(0, 6)
                  .map((site) => {
                    const url = siteLiveUrl(site)
                    return (
                      <li key={site.id} className="flex flex-wrap items-center gap-x-4 gap-y-2 px-5 py-3">
                        <div className="min-w-0 flex-1 max-sm:basis-full">
                          <p className="truncate font-medium">{site.name}</p>
                          {url && site.status === "published" ? (
                            <a
                              href={url}
                              target="_blank"
                              rel="noopener noreferrer"
                              className="truncate font-mono text-xs text-muted-foreground hover:text-foreground pointer-coarse:block pointer-coarse:py-3.5"
                            >
                              {url.replace("https://", "")}
                            </a>
                          ) : (
                            <p className="truncate font-mono text-xs text-muted-foreground">{site.slug || site.id}</p>
                          )}
                        </div>
                        <SiteStatusBadge site={site} />
                        {canEdit && (
                          <Button asChild variant="outline" size="sm">
                            <Link to={`${base}/sites/${site.id}/edit`}>Edit content</Link>
                          </Button>
                        )}
                      </li>
                    )
                  })}
              </ul>
            )}
          </CardContent>
        </Card>

        {showChecklist && (
          <Card>
            <CardHeader>
              <CardTitle>Get your first site live</CardTitle>
              <CardDescription>Four steps, about ten minutes.</CardDescription>
            </CardHeader>
            <CardContent>
              <ol className="space-y-4">
                <Step done={sites.length > 0} title="Create a site">
                  <Link to={`${base}/sites?new=1`} className="text-primary underline-offset-4 hover:underline">
                    New site
                  </Link>{" "}
                  — name it and pick a slug.
                </Step>
                <Step done={hasTemplate} title="Choose a template">
                  Pick one when creating the site, or in the editor’s Templates tab.
                </Step>
                <Step done={live.length > 0} title="Add content and publish">
                  Open the content editor, add pages, then press Publish.
                </Step>
                <Step done={domains.length > 0} title="Connect a custom domain">
                  Optional. Point your own domain at a published site.
                </Step>
              </ol>
            </CardContent>
          </Card>
        )}
      </div>
    </TenantPage>
  )
}

export { TenantDashboard }
