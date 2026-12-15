import { Link, useParams, useSearchParams, Navigate } from "react-router-dom"
import { useState } from "react"
import { ArrowUpRight, Eye, FileQuestion, Globe, History, MoreHorizontal, Upload } from "lucide-react"
import { useTenant } from "@/hooks/use-tenant"
import { useTenantScope } from "@/context/tenant-scope-context"
import { useTenantRole } from "@/hooks/use-tenant-role"
import { useSites } from "@/hooks/use-sites"
import { getToken, fetchDraftPublish, fetchDraftToken, publishSite, rollbackSite } from "@/lib/api"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu"
import { ConfirmDialog } from "@/components/confirm-dialog"
import { ModuleLocked } from "@/components/module-locked"
import { EmptyState, FormField, LoadingState, Notice } from "@/components/page"
import { SiteStatusBadge } from "@/components/status-badges"
import { siteLiveUrl } from "@/lib/site-format"
import { FeatureGate } from "@/components/feature-gate"
import { PagesEditor } from "@/components/content-editors/pages-editor"
import { PostsEditor } from "@/components/content-editors/posts-editor"
import { EventsEditor } from "@/components/content-editors/events-editor"
import { MediaEditor } from "@/components/content-editors/media-editor"
import { TenantPage, TenantPageHeader } from "@/components/tenant-page"
import { useSiteCrumb } from "@/context/site-crumb-context"
import { parseContentTab } from "@/lib/site-sections"

/**
 * Content editor (Task 2.90): the Pages, Posts, Events and Media sections of a site, picked by
 * `?tab` from the shared site sub-nav (JIN-192). Per-module editors (2.91–2.94). Publish, draft
 * preview and rollback (T-30) live in the header.
 */
function SiteContentEditor() {
  const { tenantSlug, tenantBasePath } = useTenant()
  const { api } = useTenantScope()
  const { siteId } = useParams<{ siteId: string }>()
  const { sites, loading, refetch } = useSites()
  const base = tenantBasePath || `/${tenantSlug}`
  const [previewLoading, setPreviewLoading] = useState(false)
  const [previewError, setPreviewError] = useState<string | null>(null)
  const [publishLoading, setPublishLoading] = useState(false)
  const [publishMessage, setPublishMessage] = useState<string | null>(null)
  const [publishError, setPublishError] = useState<string | null>(null)
  const [publishLiveUrl, setPublishLiveUrl] = useState<string | null>(null)
  const [rollbackOpen, setRollbackOpen] = useState(false)
  const [rollbackVersion, setRollbackVersion] = useState("")
  // The section comes from ?tab (posts, events, media; anything else is Pages). The site
  // sub-nav (SiteSectionLayout) links to it, so the panel follows the URL (JIN-192).
  const [searchParams] = useSearchParams()
  const tab = parseContentTab(searchParams)
  const { canEdit } = useTenantRole()

  const site = siteId ? sites.find((s) => s.id === siteId) : null
  useSiteCrumb(loading ? undefined : (site ?? null))

  const handlePreviewDraft = async () => {
    if (!tenantSlug || !siteId || !site?.slug) return
    setPreviewError(null)
    setPreviewLoading(true)
    try {
      const token = await getToken()
      if (!token) {
        setPreviewError("Not authenticated")
        return
      }
      await fetchDraftPublish(api, token, siteId)
      const data = await fetchDraftToken(api, token, siteId)
      if (data?.preview_url) {
        window.open(data.preview_url, "_blank", "noopener,noreferrer")
      } else {
        setPreviewError("Could not get preview URL")
      }
    } catch {
      setPreviewError("Preview failed")
    } finally {
      setPreviewLoading(false)
    }
  }

  const handlePublish = async () => {
    if (!tenantSlug || !siteId) return
    setPublishError(null)
    setPublishMessage(null)
    setPublishLiveUrl(null)
    setPublishLoading(true)
    try {
      const token = await getToken()
      if (!token) {
        setPublishError("Not authenticated")
        return
      }
      const result = await publishSite(api, token, siteId)
      if (result) {
        const liveUrl = site ? siteLiveUrl(site) : null
        setPublishMessage(
          liveUrl
            ? `Published v${result.version} (${result.files_count} files).`
            : `Published v${result.version} (${result.files_count} files). Changes may take a few minutes to appear globally.`
        )
        if (liveUrl) setPublishLiveUrl(liveUrl)
        void refetch()
      } else {
        setPublishError("Publish returned no result")
      }
    } catch (e) {
      setPublishError(e instanceof Error ? e.message : "Publish failed")
    } finally {
      setPublishLoading(false)
    }
  }

  const openRollback = () => {
    const current = site?.published_version ?? 0
    setRollbackVersion(current > 1 ? String(current - 1) : "1")
    setRollbackOpen(true)
  }

  const handleRollback = async (): Promise<boolean> => {
    const version = Number(rollbackVersion)
    if (!siteId || !Number.isInteger(version) || version < 1) return false
    setPublishError(null)
    setPublishMessage(null)
    setPublishLiveUrl(null)
    try {
      const token = await getToken()
      const result = await rollbackSite(api, token, siteId, version)
      setPublishMessage(`Rolled back: the live site now serves v${result.version}.`)
      if (site) setPublishLiveUrl(siteLiveUrl(site))
      void refetch()
    } catch (e) {
      setPublishError(e instanceof Error ? e.message : "Rollback failed")
    }
    return true
  }

  if (!tenantSlug || !siteId) {
    return <Navigate to={base ? `${base}/sites` : "/"} replace />
  }

  if (loading) {
    return (
      <TenantPage>
        <LoadingState label="Loading site…" />
      </TenantPage>
    )
  }

  if (!site) {
    return (
      <TenantPage>
        <EmptyState
          icon={FileQuestion}
          title="Site not found"
          description="It may have been deleted, or the link is out of date."
          action={
            <Button asChild variant="outline">
              <Link to={`${base}/sites`}>Back to sites</Link>
            </Button>
          }
        />
      </TenantPage>
    )
  }

  const liveUrl = siteLiveUrl(site)
  const hasTemplate = !!site.template_id
  const canRollback = canEdit && site.published_version != null

  return (
    <TenantPage className="max-w-[100rem]">
      <TenantPageHeader
        back={{ to: `${base}/sites`, label: "Sites" }}
        title={site.name}
        meta={<SiteStatusBadge site={site} />}
        description={
          <span className="flex flex-wrap items-center gap-x-4 gap-y-1">
            {liveUrl && site.status === "published" ? (
              <a
                href={liveUrl}
                target="_blank"
                rel="noopener noreferrer"
                className="inline-flex items-center gap-1 font-mono text-foreground underline-offset-4 hover:underline pointer-coarse:min-h-11"
              >
                {liveUrl.replace("https://", "")}
                <ArrowUpRight className="size-3.5" aria-hidden />
                <span className="sr-only">(opens in a new tab)</span>
              </a>
            ) : (
              <span className="font-mono">{site.slug ? `${site.slug}.echo9.net` : site.id}</span>
            )}
            {site.published_at && (
              <span>Last published {new Date(site.published_at).toLocaleString()}</span>
            )}
          </span>
        }
        actions={
          <>
            <Button
              variant="outline"
              onClick={handlePreviewDraft}
              disabled={previewLoading || !site.slug}
              title={!site.slug ? "Give the site a slug to preview drafts" : undefined}
            >
              <Eye className="size-4" />
              {previewLoading ? "Preparing…" : "Preview draft"}
            </Button>
            {canEdit && (
              <Button onClick={handlePublish} disabled={publishLoading || !hasTemplate}>
                <Upload className="size-4" />
                {publishLoading ? "Publishing…" : "Publish"}
              </Button>
            )}
            {canRollback && (
              <DropdownMenu>
                <DropdownMenuTrigger asChild>
                  <Button variant="outline" size="icon">
                    <MoreHorizontal className="size-4" />
                    <span className="sr-only">More publishing actions</span>
                  </Button>
                </DropdownMenuTrigger>
                <DropdownMenuContent align="end">
                  <DropdownMenuItem onSelect={openRollback}>
                    <History className="size-4" />
                    Roll back to an earlier version…
                  </DropdownMenuItem>
                </DropdownMenuContent>
              </DropdownMenu>
            )}
          </>
        }
      />

      {previewError && <Notice tone="danger">{previewError}</Notice>}
      {publishError && <Notice tone="danger" title="Publishing failed">{publishError}</Notice>}
      {publishMessage && (
        <Notice
          tone="success"
          title={publishMessage}
          action={
            publishLiveUrl && (
              <Button asChild variant="outline" size="sm">
                <a href={publishLiveUrl} target="_blank" rel="noopener noreferrer">
                  <Globe className="size-4" />
                  View live site
                </a>
              </Button>
            )
          }
        />
      )}
      {!hasTemplate && (
        <Notice
          tone="warning"
          title="Choose a template before publishing"
          action={
            <Button asChild variant="outline" size="sm">
              <Link to={`${base}/sites/${site.id}/template`}>Choose template</Link>
            </Button>
          }
        >
          The template decides your site’s look. Pick one from the template gallery.
        </Notice>
      )}

      <div className="min-w-0 flex-1">
        {tab === "posts" ? (
          <FeatureGate feature="updates_blog" fallback={<ModuleLocked feature="updates_blog" />}>
            <PostsEditor siteId={siteId!} />
          </FeatureGate>
        ) : tab === "events" ? (
          <FeatureGate feature="events_shows" fallback={<ModuleLocked feature="events_shows" />}>
            <EventsEditor siteId={siteId!} />
          </FeatureGate>
        ) : tab === "media" ? (
          <FeatureGate feature="media_gallery" fallback={<ModuleLocked feature="media_gallery" />}>
            <MediaEditor siteId={siteId!} />
          </FeatureGate>
        ) : (
          <PagesEditor siteId={siteId!} site={site} onSiteChanged={refetch} />
        )}
      </div>

      <ConfirmDialog
        open={rollbackOpen}
        onOpenChange={setRollbackOpen}
        title="Roll back the live site"
        description={
          <>
            The live site switches to an earlier published version. Your draft content is not changed, and the
            next Publish creates a new version. Currently live:{" "}
            <span className="font-mono text-foreground">v{site.published_version}</span>.
          </>
        }
        destructive={false}
        confirmLabel={`Roll back to v${rollbackVersion || "?"}`}
        pendingLabel="Rolling back…"
        confirmDisabled={!/^[1-9]\d*$/.test(rollbackVersion) || Number(rollbackVersion) === site.published_version}
        onConfirm={handleRollback}
      >
        <FormField label="Version" htmlFor="rollback-version" hint="Versions are numbered from 1 in publish order.">
          <Input
            id="rollback-version"
            type="number"
            inputMode="numeric"
            min={1}
            value={rollbackVersion}
            onChange={(e) => setRollbackVersion(e.target.value)}
            className="w-32 font-mono"
          />
        </FormField>
      </ConfirmDialog>
    </TenantPage>
  )
}

export { SiteContentEditor }
